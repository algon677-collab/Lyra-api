import ast
import hashlib
import itertools
import os
import re
import signal
import subprocess
import sys
import tempfile
import time


class ASTAuditor(ast.NodeVisitor):

  def __init__(self):
    self.bad_mods = {
        "os", "sys", "subprocess", "shutil", "socket", "urllib", "http",
        "ctypes", "pickle", "marshal", "importlib", "pty", "fcntl", "resource",
        "signal", "multiprocessing", "threading", "pathlib", "io", "inspect",
    }
    self.bad_calls = {
        "eval", "exec", "open", "__import__", "compile", "getattr", "setattr",
        "delattr", "hasattr", "vars", "dir", "globals", "locals", "breakpoint",
        "input", "memoryview",
    }
    self.issues = []
    self.cx = 1
    self.funcs = []

  def visit_Import(self, n):
    for a in n.names:
      if a.name.split(".")[0] in self.bad_mods:
        self.issues.append(f"Blocked import '{a.name}'")
    self.generic_visit(n)

  def visit_ImportFrom(self, n):
    if n.module and n.module.split(".")[0] in self.bad_mods:
      self.issues.append(f"Blocked import '{n.module}'")
    self.generic_visit(n)

  def visit_Attribute(self, n):
    if n.attr.startswith("__") and n.attr.endswith("__"):
      self.issues.append(f"Blocked dunder attribute '.{n.attr}'")
    self.generic_visit(n)

  def visit_Name(self, n):
    if n.id.startswith("__") and n.id.endswith("__"):
      self.issues.append(f"Blocked dunder name '{n.id}'")
    self.generic_visit(n)

  def visit_Call(self, n):
    if isinstance(n.func, ast.Name) and n.func.id in self.bad_calls:
      self.issues.append(f"Blocked call '{n.func.id}()'")
    self.generic_visit(n)

  def visit_FunctionDef(self, n):
    self.funcs.append(n.name)
    self.generic_visit(n)

  def visit_If(self, n):
    self.cx += 1
    self.generic_visit(n)

  def visit_For(self, n):
    self.cx += 1
    self.generic_visit(n)

  def visit_While(self, n):
    self.cx += 1
    self.generic_visit(n)


class Easoning:

  def __init__(self, timeout=2.0, max_mb=64):
    self.timeout = timeout
    self.max_mb = max_mb

  def is_task(self, text):
    l = text.lower().strip()
    if l.startswith(("sat:", "logic:", "run:", "bench:")):
      return True
    return any(
        k in l
        for k in (
            "code", "python", "fibonacci", "prime", "sort", "binary search", "palindrome",
        )
    )

  def _sandbox(self, code):
    mb = self.max_mb * 1024 * 1024
    pre = (
        "try:\n"
        "    import resource as _r\n"
        f"    _r.setrlimit(_r.RLIMIT_AS, ({mb}, {mb}))\n"
        "    _r.setrlimit(_r.RLIMIT_CPU, (2, 2))\n"
        "    _r.setrlimit(_r.RLIMIT_FSIZE, (1048576, 1048576))\n"
        "    try: _r.setrlimit(_r.RLIMIT_NPROC, (0, 0))\n"
        "    except Exception: pass\n"
        "    del _r\n"
        "except ImportError:\n"
        "    pass\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as tf:
      tf.write(pre + code)
      path = tf.name

    t0 = time.perf_counter()
    try:
      proc = subprocess.Popen(
          [sys.executable, "-I", path],
          stdout=subprocess.PIPE,
          stderr=subprocess.PIPE,
          text=True,
          env={},
          start_new_session=True,
      )
      try:
        out, err = proc.communicate(timeout=self.timeout)
        ms = round((time.perf_counter() - t0) * 1000, 2)
        err = re.sub(
            r'File ".*?", line (\d+)',
            lambda m: f"Line {max(1, int(m.group(1)) - 11)}",
            err.strip(),
        )
        return {
            "ok": proc.returncode == 0,
            "out": out.strip()[:4000],
            "err": err[:1500],
            "ms": ms,
        }
      except subprocess.TimeoutExpired:
        try:
          os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
          proc.kill()
        return {
            "ok": False,
            "out": "",
            "err": f"Timeout ({self.timeout}s).",
            "ms": self.timeout * 1000,
        }
    finally:
      if os.path.exists(path):
        os.remove(path)

  def _repair(self, code, err):
    fixed, notes = code, []
    if "SyntaxError" in err:
      out_l = []
      for ln in fixed.splitlines():
        s = ln.rstrip()
        if re.match(r"^\s*(def|if|elif|else|for|while|try|except)\b.*[^:]$", s):
          out_l.append(s + ":")
          notes.append("Added missing ':'")
        else:
          out_l.append(ln)
      fixed = "\n".join(out_l)
      if fixed.count("(") > fixed.count(")"):
        diff = fixed.count("(") - fixed.count(")")
        fixed += ")" * diff
        notes.append(f"Closed {diff} ')'")
    if "ZeroDivisionError" in err:
      fixed = re.sub(
          r"(\S+)\s*/\s*(\S+)", r"(\1 / \2 if \2 != 0 else 0)", fixed, count=1
      )
      notes.append("Added zero-division guard")
    if "NameError" in err and any(k in code for k in ("sqrt", "sin", "cos", "log", "pi")):
      if "import math" not in fixed:
        fixed = "import math\n" + fixed
        notes.append("Injected 'import math'")
    return fixed, notes

  def _synth(self, prompt):
    l = prompt.lower()
    nums = [int(n) for n in re.findall(r"-?\d+", l)]
    n = nums[0] if nums else 12

    if "fibonacci" in l:
      code = (
          "def solve(n):\n"
          "    if n <= 0: return []\n"
          "    if n == 1: return [0]\n"
          "    s = [0, 1]\n"
          "    while len(s) < n: s.append(s[-1] + s[-2])\n"
          "    return s\n\n"
          f"print(solve({n}))"
      )
      return code, "assert solve(6) == [0, 1, 1, 2, 3, 5]\n", "solve(n)"

    if "prime" in l:
      code = (
          "def solve(lim):\n"
          "    if lim < 2: return []\n"
          "    s = [True] * (lim + 1)\n"
          "    s[0] = s[1] = False\n"
          "    for i in range(2, int(lim**0.5) + 1):\n"
          "        if s[i]:\n"
          "            for j in range(i * i, lim + 1, i): s[j] = False\n"
          "    return [i for i, p in enumerate(s) if p]\n\n"
          f"print(solve({n}))"
      )
      return code, "assert solve(10) == [2, 3, 5, 7]\n", "solve(n)"

    if "sort" in l and nums:
      code = (
          "def solve(a):\n"
          "    if len(a) <= 1: return a\n"
          "    m = len(a) // 2\n"
          "    L, R = solve(a[:m]), solve(a[m:])\n"
          "    r, i, j = [], 0, 0\n"
          "    while i < len(L) and j < len(R):\n"
          "        if L[i] <= R[j]: r.append(L[i]); i += 1\n"
          "        else: r.append(R[j]); j += 1\n"
          "    return r + L[i:] + R[j:]\n\n"
          f"print(solve({nums}))"
      )
      return code, "assert solve([4, 1, 3, 2]) == [1, 2, 3, 4]\n", "solve(list(range(n, 0, -1)))"

    if "binary search" in l:
      arr = sorted(nums[:-1]) if len(nums) >= 3 else [2, 5, 8, 12, 16, 23, 38]
      tgt = nums[-1] if len(nums) >= 3 else 16
      code = (
          "def solve(a, t):\n"
          "    lo, hi = 0, len(a) - 1\n"
          "    while lo <= hi:\n"
          "        m = (lo + hi) // 2\n"
          "        if a[m] == t: return m\n"
          "        elif a[m] < t: lo = m + 1\n"
          "        else: hi = m - 1\n"
          "    return -1\n\n"
          f"print(solve({arr}, {tgt}))"
      )
      return code, "assert solve([1, 3, 5, 7], 5) == 2\n", "solve(list(range(n)), n - 1)"

    if "palindrome" in l:
      w = re.findall(r'"([^"]+)"|\'([^\']+)\'', prompt)
      tgt = (w[0][0] or w[0][1]) if w else "racecar"
      code = (
          "def solve(t):\n"
          "    c = ''.join(ch.lower() for ch in t if ch.isalnum())\n"
          "    return c == c[::-1]\n\n"
          f"print(solve({repr(tgt)}))"
      )
      return code, "assert solve('RaceCar') is True\n", None

    code = (
        "def solve(n):\n"
        "    return {'n': n, 'sum': n*(n+1)//2, 'squares': n*(n+1)*(2*n+1)//6}\n\n"
        f"print(solve({n}))"
    )
    return code, "assert solve(3) == {'n': 3, 'sum': 6, 'squares': 14}\n", "solve(n)"

  def _big_o(self, func_code, call):
    h = (
        f"{func_code}\nimport time as _t\n_ts = []\n"
        "for n in (200, 1000, 5000):\n"
        f"    _s = _t.perf_counter()\n    for _ in range(10): {call}\n"
        "    _ts.append((_t.perf_counter() - _s) / 10)\n"
        "print(f'{_ts[1]:.8f},{_ts[2]:.8f}')\n"
    )
    res = self._sandbox(h)
    if not res["ok"] or not res["out"]:
      return None
    try:
      t1, t5 = [float(x) for x in res["out"].splitlines()[-1].split(",")]
      ratio = t5 / max(t1, 1e-9)
      if ratio < 1.6:
        return f"O(1) / O(log n) (5x scale ratio: {ratio:.2f}x)"
      if ratio < 6.8:
        return f"O(n) / O(n log n) (5x scale ratio: {ratio:.2f}x)"
      return f"O(n²) (5x scale ratio: {ratio:.2f}x)"
    except Exception:
      return None

  def run(self, prompt, custom_code=None, bench=False):
    if custom_code:
      code, tests, bcall = custom_code, "", None
    else:
      code, tests, bcall = self._synth(prompt)

    repairs = []
    try:
      tree = ast.parse(code)
    except SyntaxError as se:
      code, repairs = self._repair(code, f"SyntaxError: {se}")
      try:
        tree = ast.parse(code)
      except SyntaxError as se2:
        return f"Syntax Error: {se2}"

    aud = ASTAuditor()
    aud.visit(tree)
    if aud.issues:
      return "Security Audit Blocked Execution:\n" + "\n".join(
          f"• {x}" for x in aud.issues
      )

    res = self._sandbox(f"{code}\n\n{tests}")
    if not res["ok"]:
      fixed, notes = self._repair(code, res["err"])
      if notes:
        repairs.extend(notes)
        code = fixed
        res = self._sandbox(f"{code}\n\n{tests}")

    if not res["ok"]:
      return f"Execution Failed: {res['err']}"

    sha = hashlib.sha256(f"{code}|{res['out']}".encode()).hexdigest()[:12]
    meta = [f"Verified in {res['ms']} ms | Complexity: {aud.cx} | SHA256:{sha}"]
    if bench and bcall:
      clean_f = "\n".join(
          ln for ln in code.splitlines() if not ln.startswith("print(")
      )
      bo = self._big_o(clean_f, bcall)
      if bo:
        meta.append(f"Empirical Big-O: {bo}")
    if repairs:
      meta.append(f"Auto-Repairs: {', '.join(repairs)}")

    out_block = f"\nOutput: `{res['out']}`" if res["out"] else ""
    return f"```python\n{code}\n```{out_block}\n({' | '.join(meta)})"

  def solve_sat(self, formula):
    ex = re.sub(r"^sat:\s*", "", formula.strip(), flags=re.IGNORECASE)
    nm = re.sub(r"\bAND\b|&&|&", " and ", ex, flags=re.IGNORECASE)
    nm = re.sub(r"\bOR\b|\|\||\|", " or ", nm, flags=re.IGNORECASE)
    nm = re.sub(r"\bNOT\b|~|!", " not ", nm, flags=re.IGNORECASE)
    nm = re.sub(r"\bXOR\b|\^", " != ", nm, flags=re.IGNORECASE)
    nm = re.sub(r"->|=>", " <= ", nm)
    vs = sorted({
        t
        for t in re.findall(r"\b[A-Za-z_]\w*\b", nm)
        if t not in {"and", "or", "not", "True", "False"}
    })
    if not vs or len(vs) > 8:
      return "SAT requires 1–8 boolean variables."
    tree = ast.parse(nm, mode="eval")
    ok_nodes = (
        ast.Expression, ast.BoolOp, ast.UnaryOp, ast.Compare, ast.Name,
        ast.Constant, ast.And, ast.Or, ast.Not, ast.NotEq, ast.Eq, ast.LtE,
        ast.Load,
    )
    for n in ast.walk(tree):
      if not isinstance(n, ok_nodes):
        return "Disallowed syntax in SAT formula."
    comp = compile(tree, "<sat>", "eval")
    models = [
        dict(zip(vs, row))
        for row in itertools.product([False, True], repeat=len(vs))
        if bool(eval(comp, {"__builtins__": None}, dict(zip(vs, row))))
    ]
    tot = 1 << len(vs)
    verdict = (
        "TAUTOLOGY"
        if len(models) == tot
        else (f"SATISFIABLE ({len(models)}/{tot})" if models else "UNSATISFIABLE")
    )
    sample = "\n".join(
        "• {" + ", ".join(f"{k}={int(v)}" for k, v in m.items()) + "}"
        for m in models[:5]
    )
    return f"SAT Verdict: {verdict}\n{sample}" if sample else f"SAT Verdict: {verdict}"

  def solve_logic(self, prompt):
    body = re.sub(r"^logic:\s*", "", prompt.strip(), flags=re.IGNORECASE)
    clauses = [c.strip().rstrip(".") for c in re.split(r"[;\n]+", body) if c.strip()]
    univ, facts, imps, atoms = {}, {}, [], set()
    for c in clauses:
      cl = c.lower()
      if cl.startswith(("therefore", "prove", "what", "?")):
        continue
      m1 = re.match(r"^all\s+([a-z0-9_]+)\s+(?:are\s+)?(.+)$", cl)
      if m1:
        univ[m1.group(1).rstrip("s")] = m1.group(2).strip()
        continue
      m2 = re.match(r"^if\s+(.+?)\s+then\s+(.+)$", cl)
      if m2:
        imps.append((m2.group(1).strip(), m2.group(2).strip()))
        continue
      m3 = re.match(r"^([a-z0-9_]+)\s+is\s+(?:a|an\s+)?([a-z0-9_]+)$", cl)
      if m3:
        facts[m3.group(1)] = m3.group(2).rstrip("s")
      atoms.add(cl)

    out = []
    for ent, cat in facts.items():
      if cat in univ:
        out.append(f"Deduction: {ent} {univ[cat]}.")
    changed = True
    while changed:
      changed = False
      for a, b in imps:
        if a in atoms and b not in atoms:
          atoms.add(b)
          out.append(f"Deduction (Modus Ponens): {b}.")
          changed = True
    return "\n".join(out) if out else "No new logical deductions found."
