import ast
import cmath
from collections import Counter, defaultdict
from fractions import Fraction
import math
import re


class AphexMath:

  def __init__(self):
    self.vars = {
        "pi": math.pi,
        "e": math.e,
        "phi": (1 + math.sqrt(5)) / 2,
        "tau": 2 * math.pi,
        "ans": 0.0,
    }
    self.sfuncs = {
        "sqrt": math.sqrt,
        "cbrt": lambda x: math.copysign(abs(x) ** (1 / 3), x),
        "sin": lambda x: math.sin(math.radians(x)),
        "cos": lambda x: math.cos(math.radians(x)),
        "tan": lambda x: math.tan(math.radians(x)),
        "sin_rad": math.sin,
        "cos_rad": math.cos,
        "tan_rad": math.tan,
        "asin": lambda x: math.degrees(math.asin(x)),
        "acos": lambda x: math.degrees(math.acos(x)),
        "atan": lambda x: math.degrees(math.atan(x)),
        "log": math.log10,
        "ln": math.log,
        "exp": math.exp,
        "abs": abs,
        "floor": math.floor,
        "ceil": math.ceil,
        "fact": lambda x: math.factorial(int(x)),
        "norm_cdf": lambda z: 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))),
    }
    self.mfuncs = {
        "gcd": lambda a, b: math.gcd(int(a), int(b)),
        "lcm": lambda a, b: math.lcm(int(a), int(b)),
        "ncr": lambda n, r: math.comb(int(n), int(r)),
        "npr": lambda n, r: math.perm(int(n), int(r)),
        "pow": lambda a, b: a**b,
        "mod": lambda a, b: a % b,
        "hypot": lambda a, b: math.hypot(a, b),
        "log_base": lambda x, b: math.log(x, b),
    }

  def is_math(self, text):
    l = text.lower().strip()
    prefs = (
        "let ", "matrix:", "stats:", "ode:", "taylor ", "root ", "fft:",
        "ifft:", "nt:", "complex:", "sum ", "system:", "sym_diff ", "sym_int ",
        "antideriv ", "diff ", "derivative ", "integrate ", "integral ",
    )
    if l.startswith(prefs):
      return True
    has_ops = bool(re.search(r"[\d\)]\s*[\+\-\*\/\^\=]\s*[\d\(x]", l))
    has_fn = bool(
        re.search(
            r"\b(sqrt|cbrt|sin|cos|tan|log|ln|exp|fact|gcd|lcm|ncr|npr|norm_cdf|%)\b",
            l,
        )
    ) and bool(re.search(r"\d", l))
    has_alg = bool(re.search(r"\b\d*x\s*[\+\-\*\/\^\=]", l))
    return has_ops or has_fn or has_alg

  def _fmt(self, n):
    if abs(n) < 1e-11:
      return 0
    return int(round(n)) if abs(n - round(n)) < 1e-8 else round(n, 6)

  def norm(self, text):
    t = text.lower().strip("? ")
    t = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:\.\d+)?)", r"(\1/100)*\2", t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", t)
    reps = [
        (r"\b(what is|calculate|compute|solve|evaluate|find)\b", ""),
        (r"\bsquare root of\b", "sqrt"),
        (r"\bcube root of\b", "cbrt"),
        (r"\bplus\b", "+"),
        (r"\bminus\b", "-"),
        (r"\b(times|multiplied by|into)\b", "*"),
        (r"\bdivided by\b", "/"),
        (r"\b(to the power of|power)\b", "^"),
        (r"\bsquared\b", "^2"),
        (r"\bcubed\b", "^3"),
    ]
    for p, r in reps:
      t = re.sub(p, r, t)
    t = re.sub(r"(\d)([a-zA-Z\(])", r"\1*\2", t)
    t = re.sub(r"(\))(\d|[a-zA-Z\(])", r"\1*\2", t)
    return t.strip()

  def tok(self, expr):
    return re.findall(
        r"\d+(?:\.\d+)?|[a-zA-Z_]+|[\+\-\*\/\^\(\)=,]", expr.replace(" ", "")
    )

  def eval_toks(self, toks, env=None):
    loc = dict(self.vars)
    if env:
      loc.update(env)
    pos = 0

    def peek():
      return toks[pos] if pos < len(toks) else None

    def take():
      nonlocal pos
      t = toks[pos]
      pos += 1
      return t

    def expr():
      v = term()
      while peek() in ("+", "-"):
        op = take()
        r = term()
        v = v + r if op == "+" else v - r
      return v

    def term():
      v = power()
      while peek() in ("*", "/"):
        op = take()
        r = power()
        if op == "/":
          if r == 0:
            raise ZeroDivisionError("Division by zero.")
          v /= r
        else:
          v *= r
      return v

    def power():
      v = unary()
      if peek() == "^":
        take()
        v = v ** power()
      return v

    def unary():
      if peek() == "-":
        take()
        return -unary()
      if peek() == "+":
        take()
        return unary()
      return primary()

    def primary():
      t = peek()
      if t is None:
        raise ValueError("Unexpected end of expression.")
      if t == "(":
        take()
        v = expr()
        if peek() != ")":
          raise ValueError("Missing ')'")
        take()
        return v
      if re.match(r"^\d+(?:\.\d+)?$", t):
        take()
        return float(t)
      if t in loc:
        take()
        return float(loc[t])
      if t in self.sfuncs:
        fn = take()
        if peek() == "(":
          take()
          arg = expr()
          if peek() != ")":
            raise ValueError(f"Missing ')' after {fn}")
          take()
        else:
          arg = unary()
        return self.sfuncs[fn](arg)
      if t in self.mfuncs:
        fn = take()
        if peek() != "(":
          raise ValueError(f"Expected '(' after {fn}")
        take()
        args = [expr()]
        while peek() == ",":
          take()
          args.append(expr())
        if peek() != ")":
          raise ValueError(f"Missing ')' after {fn}")
        take()
        return self.mfuncs[fn](*args)
      raise ValueError(f"Unknown symbol: '{t}'")

    res = expr()
    if pos < len(toks):
      raise ValueError(f"Unexpected token: '{toks[pos]}'")
    return res

  def eval_str(self, s, env=None):
    return self.eval_toks(self.tok(self.norm(s)), env)

  def _poly_terms(self, s):
    cl = s.lower().replace(" ", "").replace("-", "+-")
    terms = defaultdict(Fraction)
    for raw in [t for t in cl.split("+") if t]:
      if "x" not in raw:
        try:
          terms[0] += Fraction(raw).limit_denominator(10000)
          continue
        except ValueError:
          return None
      m = re.match(r"^([+-]?\d*(?:\.\d+)?)\*?x(?:\^([+-]?\d+))?$", raw)
      if not m:
        return None
      cs, ps = m.group(1), m.group(2)
      c = (
          Fraction(1)
          if cs in ("", "+")
          else (
              Fraction(-1)
              if cs == "-"
              else Fraction(cs).limit_denominator(10000)
          )
      )
      terms[int(ps) if ps is not None else 1] += c
    return terms

  def _fmt_poly(self, td, add_c=False):
    parts = []
    for p in sorted(td.keys(), reverse=True):
      c = td[p]
      if c == 0:
        continue
      sgn = " + " if (c > 0 and parts) else (" - " if c < 0 else "")
      ac = abs(c)
      cd = (
          ""
          if (ac == 1 and p != 0)
          else (f"({ac})" if ac.denominator != 1 and p != 0 else str(ac))
      )
      if p == 0:
        parts.append(f"{sgn}{ac}")
      elif p == 1:
        parts.append(f"{sgn}{cd}x")
      else:
        parts.append(f"{sgn}{cd}x^{p}")
    out = "".join(parts).strip() or "0"
    return f"{out} + C" if add_c else out

  def sym_diff(self, s):
    t = self._poly_terms(s)
    if t is None:
      return None
    d = defaultdict(Fraction)
    for p, c in t.items():
      if p != 0:
        d[p - 1] += c * p
    return self._fmt_poly(d)

  def sym_int(self, s):
    t = self._poly_terms(s)
    if t is None:
      return None
    i = defaultdict(Fraction)
    for p, c in t.items():
      if p == -1:
        return None
      i[p + 1] += c / (p + 1)
    return self._fmt_poly(i, add_c=True)

  def _fft(self, x):
    N = len(x)
    if N <= 1:
      return x
    ev, od = self._fft(x[0::2]), self._fft(x[1::2])
    T = [cmath.exp(-2j * math.pi * k / N) * od[k] for k in range(N // 2)]
    return [ev[k] + T[k] for k in range(N // 2)] + [
        ev[k] - T[k] for k in range(N // 2)
    ]

  def _solve_fft(self, prompt):
    inv = prompt.lower().startswith("ifft:")
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", prompt)]
    if len(nums) < 2:
      return "Usage: fft: 1, 0, -1, 0"
    n2 = 1 << (len(nums) - 1).bit_length()
    pad = [complex(v, 0) for v in nums] + [0j] * (n2 - len(nums))
    if not inv:
      sp = self._fft(pad)
      lines = [f"FFT Spectrum (N={n2}):"]
      for k, z in enumerate(sp):
        r, im = self._fmt(z.real), self._fmt(z.imag)
        sgn = "+" if im >= 0 else "-"
        lines.append(
            f"  Bin {k}: {r} {sgn} {abs(im)}i | |X|={self._fmt(abs(z))} |"
            f" ∠={self._fmt(math.degrees(cmath.phase(z)))}°"
        )
      return "\n".join(lines)
    sig = [
        self._fmt(z.conjugate().real / n2)
        for z in self._fft([z.conjugate() for z in pad])
    ]
    return f"IFFT Reconstructed Signal: {sig}"

  def _is_prime(self, n):
    if n < 2:
      return False
    if n in (2, 3):
      return True
    if n % 2 == 0:
      return False
    r, d = 0, n - 1
    while d % 2 == 0:
      r += 1
      d //= 2
    for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
      if a >= n:
        break
      x = pow(a, d, n)
      if x in (1, n - 1):
        continue
      for _ in range(r - 1):
        x = pow(x, 2, n)
        if x == n - 1:
          break
      else:
        return False
    return True

  def _factors(self, n):
    f, d, tmp = Counter(), 2, abs(n)
    while d * d <= tmp:
      while tmp % d == 0:
        f[d] += 1
        tmp //= d
      d += 1 if d == 2 else 2
    if tmp > 1:
      f[tmp] += 1
    return f

  def _solve_nt(self, prompt):
    b = re.sub(r"^nt:\s*", "", prompt.lower().strip())
    nums = [int(x) for x in re.findall(r"-?\d+", b)]
    if b.startswith("factor ") and nums:
      fm = self._factors(nums[0])
      ex = " × ".join(
          f"{p}^{e}" if e > 1 else str(p) for p, e in sorted(fm.items())
      )
      return f"Prime Factorization of {nums[0]}: {ex}"
    if b.startswith("isprime ") and nums:
      return (
          f"{nums[0]} is"
          f" {'PRIME' if self._is_prime(nums[0]) else 'COMPOSITE'}."
      )
    if b.startswith("totient ") and nums:
      n = nums[0]
      phi = n
      for p in self._factors(n):
        phi = phi // p * (p - 1)
      self.vars["ans"] = float(phi)
      return f"Euler's Totient φ({n}) = {phi}"
    if b.startswith("modinv ") and len(nums) >= 2:
      inv = pow(nums[0], -1, nums[1])
      self.vars["ans"] = float(inv)
      return f"Modular Inverse: {nums[0]}⁻¹ ≡ {inv} (mod {nums[1]})"
    return "Usage: nt: factor 2520 | isprime 104729 | totient 36 | modinv 7 26"

  def _parse_mat(self, s):
    rows = re.findall(r"\[([^\[\]]+)\]", s.strip()[1:-1])
    m = [[float(x.strip()) for x in r.split(",")] for r in rows]
    if not m or len({len(r) for r in m}) != 1:
      raise ValueError("Invalid matrix.")
    return m

  def _fmt_mat(self, m):
    return "\n".join(
        "  [" + ", ".join(f"{self._fmt(v):>7}" for v in r) + "]" for r in m
    )

  def _det(self, A):
    n = len(A)
    if n != len(A[0]):
      raise ValueError("Square matrix required.")
    if n == 1:
      return A[0][0]
    if n == 2:
      return A[0][0] * A[1][1] - A[0][1] * A[1][0]
    return sum(
        ((-1) ** c) * A[0][c] * self._det([r[:c] + r[c + 1 :] for r in A[1:]])
        for c in range(n)
    )

  def _inv(self, A):
    n = len(A)
    if n != len(A[0]):
      raise ValueError("Square matrix required.")
    aug = [
        r[:] + [1.0 if i == j else 0.0 for j in range(n)]
        for i, r in enumerate(A)
    ]
    for i in range(n):
      piv = aug[i][i]
      if abs(piv) < 1e-12:
        raise ValueError("Singular matrix (det=0).")
      aug[i] = [x / piv for x in aug[i]]
      for r in range(n):
        if r != i:
          fac = aug[r][i]
          aug[r] = [aug[r][c] - fac * aug[i][c] for c in range(2 * n)]
    return [r[n:] for r in aug]

  def _solve_mat(self, prompt):
    b = re.sub(r"^matrix:\s*", "", prompt.lower()).strip()
    if b.startswith("det "):
      d = self._fmt(self._det(self._parse_mat(b[4:])))
      self.vars["ans"] = float(d)
      return f"det(A) = {d}"
    if b.startswith("inv "):
      return f"Matrix Inverse:\n{self._fmt_mat(self._inv(self._parse_mat(b[4:])))}"
    if b.startswith("trans "):
      A = self._parse_mat(b[6:])
      return f"Matrix Transpose:\n{self._fmt_mat([list(c) for c in zip(*A)])}"
    if b.startswith("eigen "):
      A = self._parse_mat(b[6:])
      if len(A) != 2 or len(A[0]) != 2:
        raise ValueError("2x2 matrix required for analytical eigenvalues.")
      tr, dt = A[0][0] + A[1][1], self._det(A)
      dc = tr**2 - 4 * dt
      if dc >= 0:
        l1 = self._fmt((tr + math.sqrt(dc)) / 2)
        l2 = self._fmt((tr - math.sqrt(dc)) / 2)
        return (
            f"Eigenvalues: λ₁ = {l1}, λ₂ = {l2} (Trace={self._fmt(tr)},"
            f" Det={self._fmt(dt)})"
        )
      rp, ip = self._fmt(tr / 2), self._fmt(math.sqrt(abs(dc)) / 2)
      return f"Eigenvalues: λ₁ = {rp} + {ip}i, λ₂ = {rp} - {ip}i"
    if " * " in b:
      ls, rs = b.split(" * ", 1)
      A, B = self._parse_mat(ls), self._parse_mat(rs)
      if len(A[0]) != len(B):
        raise ValueError("Dimension mismatch.")
      C = [
          [sum(A[i][k] * B[k][j] for k in range(len(B))) for j in range(len(B[0]))]
          for i in range(len(A))
      ]
      return f"Matrix Product:\n{self._fmt_mat(C)}"
    return "Usage: matrix: det [[1,2],[3,4]] | inv [[4,7],[2,6]] | eigen [[4,1],[2,3]]"

  def _solve_complex(self, prompt):
    ex = re.sub(r"^complex:\s*", "", prompt.lower().strip()).replace("^", "**")
    ex = re.sub(r"(\d+(?:\.\d+)?)\s*i\b", r"\1j", ex)
    ex = re.sub(r"\bi\b", "1j", ex)
    ex = re.sub(r"(\d)(\()", r"\1*\2", ex)
    ex = re.sub(r"(\))(\d|\()", r"\1*\2", ex)
    tree = ast.parse(ex, mode="eval")
    allowed = (
        ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name,
        ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow,
        ast.USub, ast.UAdd, ast.Load,
    )
    for node in ast.walk(tree):
      if not isinstance(node, allowed):
        raise ValueError("Unsafe syntax in complex expression.")
    env = {
        "sqrt": cmath.sqrt, "exp": cmath.exp, "sin": cmath.sin,
        "cos": cmath.cos, "ln": cmath.log, "pi": math.pi, "e": math.e,
    }
    z = complex(eval(compile(tree, "<c>", "eval"), {"__builtins__": None}, env))
    r, im = self._fmt(z.real), self._fmt(z.imag)
    sgn = "+" if im >= 0 else "-"
    return (
        f"{r} {sgn} {abs(im)}i  (Polar: {self._fmt(abs(z))} ∠"
        f" {self._fmt(math.degrees(cmath.phase(z)))}°)"
    )

  def solve(self, raw):
    l = raw.lower().strip()
    try:
      if l.startswith("let "):
        vp, valp = l[4:].split("=", 1)
        cv = self._fmt(self.eval_str(valp.strip()))
        self.vars[vp.strip()] = float(cv)
        return f"Stored {vp.strip()} = {cv}"

      if l.startswith(("fft:", "ifft:")):
        return self._solve_fft(raw)
      if l.startswith("nt:"):
        return self._solve_nt(raw)
      if l.startswith("matrix:"):
        return self._solve_mat(raw)
      if l.startswith("complex:"):
        return self._solve_complex(raw)

      if l.startswith("stats:"):
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", raw)]
        if len(nums) < 2:
          return "Usage: stats: 12, 15, 18, 22, 25"
        n, sn = len(nums), sorted(nums)
        mu = sum(nums) / n
        med = sn[n // 2] if n % 2 else (sn[n // 2 - 1] + sn[n // 2]) / 2
        pv = sum((x - mu) ** 2 for x in nums) / n
        sv = sum((x - mu) ** 2 for x in nums) / (n - 1)
        self.vars["ans"] = float(self._fmt(mu))
        return (
            f"Stats (n={n}): Mean={self._fmt(mu)}, Median={self._fmt(med)}, "
            f"Pop SD={self._fmt(math.sqrt(pv))}, Sample SD={self._fmt(math.sqrt(sv))}"
        )

      if l.startswith("sum "):
        m = re.match(
            r"^sum\s+(.+?)\s+from\s+([a-z])\s*=\s*(-?\d+)\s+to\s+(-?\d+)$", l
        )
        if not m:
          return "Usage: sum k^2 from k = 1 to 100"
        ex, var, a, b = m.group(1), m.group(2), int(m.group(3)), int(m.group(4))
        if b - a > 100000:
          raise ValueError("Range capped at 100,000 terms.")
        tot = self._fmt(sum(self.eval_str(ex, {var: k}) for k in range(a, b + 1)))
        self.vars["ans"] = float(tot)
        return f"∑({ex}) [{a}..{b}] = {tot}"

      if l.startswith("ode:"):
        m = re.match(
            r"^ode:\s*(?:dy/dx\s*=\s*)?(.+?),\s*y\(([-\d\.]+)\)\s*=\s*([-\d\.]+),\s*at\s*x\s*=\s*([-\d\.]+)$",
            l,
        )
        if not m:
          return "Usage: ode: dy/dx = x + y, y(0) = 1, at x = 2"
        rhs, x, y, xt = m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4))
        h = (xt - x) / 500.0
        for _ in range(500):
          k1 = h * self.eval_str(rhs, {"x": x, "y": y})
          k2 = h * self.eval_str(rhs, {"x": x + 0.5 * h, "y": y + 0.5 * k1})
          k3 = h * self.eval_str(rhs, {"x": x + 0.5 * h, "y": y + 0.5 * k2})
          k4 = h * self.eval_str(rhs, {"x": x + h, "y": y + k3})
          y += (k1 + 2 * k2 + 2 * k3 + k4) / 6.0
          x += h
        res = self._fmt(y)
        self.vars["ans"] = float(res)
        return f"RK4 ODE Solution: y({xt}) = {res}"

      if l.startswith("taylor "):
        m = re.match(r"^taylor\s+(.+?)(?:\s+order\s+(\d+))?$", l)
        ex, order = m.group(1), min(8, int(m.group(2))) if m.group(2) else 5
        h, parts = 0.05, []
        for n in range(order + 1):
          tot = sum(
              ((-1) ** k) * math.comb(n, k) * self.eval_str(ex, {"x": (n / 2 - k) * h})
              for k in range(n + 1)
          )
          c = self._fmt((tot / (h**n)) / math.factorial(n))
          if abs(c) < 1e-6:
            continue
          sgn = " + " if (c > 0 and parts) else (" - " if c < 0 else "")
          ac = abs(c)
          cd = "" if (ac == 1 and n != 0) else str(ac)
          parts.append(
              f"{sgn}{ac}"
              if n == 0
              else (f"{sgn}{cd}x" if n == 1 else f"{sgn}{cd}x^{n}")
          )
        return f"Taylor Series (Order {order}): f(x) ≈ {''.join(parts).strip() or '0'}"

      if l.startswith("root "):
        b = re.sub(r"^root\s+", "", l)
        x = 1.0
        if " guess " in b:
          b, gs = b.split(" guess ", 1)
          x = float(gs.strip())
        ex = f"({b.split('=')[0]}) - ({b.split('=')[1]})" if "=" in b else b
        for i in range(1, 101):
          fx = self.eval_str(ex, {"x": x})
          if abs(fx) < 1e-11:
            res = self._fmt(x)
            self.vars["ans"] = float(res)
            return f"Root converged in {i} steps: x = {res}"
          dfx = (
              self.eval_str(ex, {"x": x + 1e-7}) - self.eval_str(ex, {"x": x - 1e-7})
          ) / 2e-7
          if abs(dfx) < 1e-14:
            raise ValueError("Zero derivative.")
          x -= fx / dfx
        return f"Approximate Root: x ≈ {self._fmt(x)}"

      if l.startswith("system:"):
        e1, e2 = re.sub(r"^system:\s*", "", l).split(",")

        def cf(eq):
          lh, rh = eq.split("=")
          c = self.eval_str(lh, {"x": 0, "y": 0}) - self.eval_str(rh, {"x": 0, "y": 0})
          a = self.eval_str(lh, {"x": 1, "y": 0}) - self.eval_str(rh, {"x": 1, "y": 0}) - c
          b = self.eval_str(lh, {"x": 0, "y": 1}) - self.eval_str(rh, {"x": 0, "y": 1}) - c
          return a, b, -c

        a1, b1, d1 = cf(e1)
        a2, b2, d2 = cf(e2)
        det = a1 * b2 - a2 * b1
        if abs(det) < 1e-12:
          return "No unique solution (determinant = 0)."
        return f"x = {self._fmt((d1*b2-d2*b1)/det)}, y = {self._fmt((a1*d2-a2*d1)/det)}"

      if l.startswith(("sym_int ", "antideriv ")):
        ex = re.sub(r"^(sym_int|antideriv)\s+", "", l)
        r = self.sym_int(ex)
        return f"∫ ({ex}) dx = {r}" if r else "Use 'integrate <expr> from <a> to <b>' for non-polynomials."

      if l.startswith(("sym_diff ", "diff ", "derivative ")):
        b = re.sub(r"^(sym_diff|diff|derivative)\s+", "", l)
        if " at " not in b:
          r = self.sym_diff(b)
          return f"f'(x) = {r}" if r else "Usage: diff <expr> at x = <val>"
        ep, xp = b.split(" at ", 1)
        x0 = float(re.sub(r"^x\s*=\s*", "", xp.strip()))
        d = self._fmt(
            (self.eval_str(ep, {"x": x0 + 1e-6}) - self.eval_str(ep, {"x": x0 - 1e-6}))
            / 2e-6
        )
        self.vars["ans"] = float(d)
        return f"f'({x0}) = {d}"

      if l.startswith(("integrate ", "integral ")):
        m = re.match(
            r"^(?:integrate|integral)\s+(.+?)\s+from\s+([-\d\.]+)\s+to\s+([-\d\.]+)$",
            l,
        )
        if not m:
          return "Usage: integrate <expr> from <a> to <b>"
        ep, a, b = m.group(1), float(m.group(2)), float(m.group(3))
        h = (b - a) / 1000.0
        tot = self.eval_str(ep, {"x": a}) + self.eval_str(ep, {"x": b})
        for i in range(1, 1000):
          tot += (4 if i % 2 else 2) * self.eval_str(ep, {"x": a + i * h})
        area = self._fmt((h / 3.0) * tot)
        self.vars["ans"] = float(area)
        return f"∫ ({ep}) dx [{a}, {b}] = {area}"

      ex = self.norm(raw)
      toks = self.tok(ex)
      if not toks:
        return None

      if "=" in toks and "x" in toks:
        lh, rh = ex.split("=", 1)
        f0 = self.eval_str(lh, {"x": 0.0}) - self.eval_str(rh, {"x": 0.0})
        f1 = self.eval_str(lh, {"x": 1.0}) - self.eval_str(rh, {"x": 1.0})
        fm = self.eval_str(lh, {"x": -1.0}) - self.eval_str(rh, {"x": -1.0})
        c, a, b = f0, (f1 + fm - 2 * f0) / 2.0, (f1 - fm) / 2.0
        if abs(a) < 1e-9:
          if abs(b) < 1e-9:
            return "No unique solution for x."
          x = self._fmt(-c / b)
          self.vars["ans"] = float(x)
          return f"x = {x}"
        dc = b**2 - 4 * a * c
        if dc >= 0:
          r1 = self._fmt((-b + math.sqrt(dc)) / (2 * a))
          r2 = self._fmt((-b - math.sqrt(dc)) / (2 * a))
          return (
              f"x₁ = {r1}, x₂ = {r2} (Δ = {self._fmt(dc)})"
              if r1 != r2
              else f"x = {r1} (double root)"
          )
        rp, ip = self._fmt(-b / (2 * a)), self._fmt(math.sqrt(abs(dc)) / (2 * a))
        return f"x₁ = {rp} + {ip}i, x₂ = {rp} - {ip}i (Δ = {self._fmt(dc)})"

      val = self._fmt(self.eval_toks(toks))
      self.vars["ans"] = float(val)
      return f"{ex} = {val}"
    except Exception as e:
      return f"Math Error: {e}"
