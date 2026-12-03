from collections import defaultdict, deque
import datetime
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.parse
import urllib.request

from aphex import AphexMath
from draw import ImageMaker
from eason import Easoning
from guard import ProtectionGuard
from media import MediaReader
from mem import LambdaMem
from net import LyraNet
from omni import OmniParser
from pack import LyraPack
from tools import ToolBridge

MODEL_PATH = os.environ.get("LYRA_MODEL", "lyra.lyra")
KEYS_DB = os.environ.get("LYRA_KEYS_DB", "keys.db")
RPM_LIMIT = int(os.environ.get("LYRA_RPM", "60"))


class KeyVault:

  def __init__(self, db=KEYS_DB, rpm=RPM_LIMIT):
    self.conn = sqlite3.connect(db, check_same_thread=False)
    self.lock = threading.Lock()
    self.rpm = rpm
    self.buckets = defaultdict(deque)
    self._init()

  def _h(self, raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

  def _init(self):
    with self.lock:
      c = self.conn.cursor()
      c.execute("""
          CREATE TABLE IF NOT EXISTS api_keys (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              prefix TEXT NOT NULL,
              khash TEXT UNIQUE NOT NULL,
              app TEXT NOT NULL,
              role TEXT DEFAULT 'client',
              system_prompt TEXT DEFAULT '',
              active INTEGER DEFAULT 1,
              reqs INTEGER DEFAULT 0,
              created TEXT NOT NULL
          )
      """)
      cols = [r[1] for r in c.execute("PRAGMA table_info(api_keys)").fetchall()]
      if "system_prompt" not in cols:
        c.execute(
            "ALTER TABLE api_keys ADD COLUMN system_prompt TEXT DEFAULT ''"
        )
      self.conn.commit()

      c.execute("SELECT COUNT(*) FROM api_keys")
      if c.fetchone()[0] == 0:
        env_key = os.environ.get("LYRA_ADMIN_KEY", "").strip()
        raw = env_key if env_key else f"sk-lyra-{secrets.token_urlsafe(32)}"
        self._store(raw, "master-app", "admin", "")
        if not env_key:
          print("\n" + "=" * 62)
          print("  LYRA MASTER API KEY (SAVE NOW — SHOWN ONCE):")
          print(f"  {raw}")
          print("=" * 62 + "\n")

  def _store(self, raw, app, role, system_prompt=""):
    c = self.conn.cursor()
    c.execute(
        "INSERT INTO api_keys (prefix, khash, app, role, system_prompt, created)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            raw[:14] + "...",
            self._h(raw),
            app,
            role,
            system_prompt or "",
            datetime.datetime.now().isoformat(),
        ),
    )
    self.conn.commit()

  def mint(self, app, role="client", system_prompt=""):
    raw = f"sk-lyra-{secrets.token_urlsafe(32)}"
    with self.lock:
      self._store(raw, app, role, system_prompt)
    return raw

  def set_system_prompt(self, prefix, system_prompt):
    with self.lock:
      c = self.conn.cursor()
      c.execute(
          "UPDATE api_keys SET system_prompt=? WHERE prefix=?",
          (system_prompt or "", prefix),
      )
      n = c.rowcount
      self.conn.commit()
      return n > 0

  def revoke(self, prefix):
    with self.lock:
      c = self.conn.cursor()
      c.execute("UPDATE api_keys SET active=0 WHERE prefix=?", (prefix,))
      n = c.rowcount
      self.conn.commit()
      return n > 0

  def key_stats(self, key_id=None, is_admin=False):
    with self.lock:
      c = self.conn.cursor()
      if is_admin:
        c.execute(
            "SELECT id, prefix, app, role, active, reqs, created FROM api_keys"
            " ORDER BY id ASC"
        )
      else:
        c.execute(
            "SELECT id, prefix, app, role, active, reqs, created FROM api_keys"
            " WHERE id=?",
            (key_id,),
        )
      rows = c.fetchall()
    keys = [
        {
            "id": r[0],
            "prefix": r[1],
            "app": r[2],
            "role": r[3],
            "active": bool(r[4]),
            "requests": r[5],
            "created": r[6],
        }
        for r in rows
    ]
    return {
        "total_keys": len(keys),
        "total_requests": sum(k["requests"] for k in keys),
        "keys": keys,
    }

  def auth(self, header):
    if not header or not header.startswith("Bearer "):
      return False, 401, "Missing Authorization: Bearer <api_key> header."
    tok = header[7:].strip()
    kh = self._h(tok)
    with self.lock:
      c = self.conn.cursor()
      c.execute(
          "SELECT id, khash, app, role, system_prompt, active FROM api_keys"
          " WHERE khash=?",
          (kh,),
      )
      row = c.fetchone()
      if not row or not hmac.compare_digest(row[1], kh):
        return False, 401, "Invalid API key."
      kid, _, app, role, sys_p, act = row
      if not act:
        return False, 403, "API key revoked."
      now = time.time()
      bk = self.buckets[kid]
      while bk and now - bk[0] > 60.0:
        bk.popleft()
      if len(bk) >= self.rpm:
        return False, 429, f"Rate limit exceeded ({self.rpm}/min)."
      bk.append(now)
      c.execute("UPDATE api_keys SET reqs=reqs+1 WHERE id=?", (kid,))
      self.conn.commit()
      return True, 200, {
          "id": kid,
          "app": app,
          "role": role,
          "system_prompt": sys_p or "",
      }


class LyraCore:

  def __init__(self, guard=None):
    self.lock = threading.Lock()
    self.guard = guard or ProtectionGuard()
    self.mem = LambdaMem(db="lambda.db")
    self.aphex = AphexMath()
    self.eason = Easoning()
    self.media = MediaReader()
    self.omni = OmniParser()
    self.drawer = ImageMaker()
    self.tools = ToolBridge(self.aphex, self.eason, self.mem, self.drawer)

    if os.path.exists(MODEL_PATH):
      self.net, bundled = LyraPack.load(MODEL_PATH)
      for b in bundled:
        self.mem.encode(b["topic"], b["content"], ns=b["ns"])
    else:
      self.net = LyraNet(d_model=16, ctx_len=16)
      seed = (
          "Hello! I am Lyra, an independent AI built from scratch in pure Python. "
          "I solve mathematics with Aphex, verify code and logic with Easoning, "
          "inspect files and media, generate images, and remember knowledge via Lambda."
      )
      self.net.train(seed, epochs=18, max_lr=0.03)
      LyraPack.export(self.net, self.mem, MODEL_PATH)

  def _web(self, q):
    top = re.sub(
        r"^(what is|who is|tell me about|define|explain|search|where is|when was)\s+",
        "",
        q.lower().strip("? "),
    )
    if not top:
      return None
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(top.replace(' ', '_'))}"
    req = urllib.request.Request(url, headers={"User-Agent": "LyraAPI/1.0"})
    try:
      with urllib.request.urlopen(req, timeout=4) as resp:
        ex = json.loads(resp.read().decode("utf-8")).get("extract")
        if ex:
          self.mem.encode(top, ex, ns="web")
          return ex
    except Exception:
      pass
    return None

  def _extract_text(self, content):
    if isinstance(content, str):
      return content
    if isinstance(content, list):
      parts = []
      for p in content:
        if not isinstance(p, dict):
          continue
        ptype = p.get("type")
        if ptype == "text":
          parts.append(p.get("text", ""))
        elif ptype == "image_url":
          url = (p.get("image_url") or {}).get("url", "")
          if url.startswith("data:"):
            parsed_b64 = self.omni.handle_base64_payload(url)
            if parsed_b64:
              parts.append(parsed_b64)
          elif url:
            parts.append(f"file:{url}")
      return "\n".join(parts)
    return ""

  def _is_coherent_neural(self, text, prompt):
    if not text or len(text.strip()) < 4:
      return False
    printable = sum(1 for ch in text if 32 <= ord(ch) <= 126 or ch in "\n\t")
    if (printable / max(1, len(text))) < 0.85:
      return False
    if text.strip().lower() == prompt.strip().lower():
      return False
    return True

  def _apply_system_style(self, text, system_prompt):
    sp = (system_prompt or "").strip()
    if not sp:
      return text
    spl = sp.lower()
    out = text
    if any(k in spl for k in ("concise", "short", "brief", "one line", "1 line")):
      first_line = out.strip().splitlines()[0] if out.strip() else out
      if len(first_line) > 220:
        first_line = first_line[:217].rstrip() + "..."
      out = first_line
    if "bullet" in spl and "\n" not in out:
      sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", out) if s.strip()]
      if len(sents) > 1:
        out = "\n".join(f"- {s}" for s in sents)
    return out

  def latest_user_prompt(self, messages):
    um = [
        self._extract_text(m.get("content", ""))
        for m in (messages or [])
        if m.get("role") == "user"
    ]
    raw_p = um[-1].strip() if um else ""
    return self.guard.clamp_prompt(raw_p)

  def reply(self, messages, system_prompt="", temp=0.72, max_tok=120, seed=None):
    msg_sys = [
        self._extract_text(m.get("content", ""))
        for m in (messages or [])
        if m.get("role") == "system"
    ]
    effective_sys = " ".join(
        p for p in [system_prompt, *msg_sys] if p and p.strip()
    ).strip()

    prompt = self.latest_user_prompt(messages)
    l = prompt.lower()
    if not prompt:
      return self._apply_system_style("How can I help you today?", effective_sys)

    with self.lock:
      b64_res = self.omni.handle_base64_payload(prompt)
      if b64_res is not None:
        self.mem.encode("last_media", b64_res[:1200], ns="media")
        return self._apply_system_style(b64_res, effective_sys)

      if self.drawer.is_image_request(prompt):
        img = self.drawer.generate(prompt)
        summary = (
            f"Generated image '{img['filename']}' ({img['width']}x{img['height']},"
            f" {img['bytes']} bytes, sha256={img['sha256']})."
        )
        self.mem.encode(f"img:{img['filename']}", summary, ns="renders")
        return self._apply_system_style(
            f"{summary}\nURI: {img['data_uri']}", effective_sys
        )

      if l.startswith("file:"):
        safe_p, path_err = self.guard.safe_file_path(prompt[5:])
        if path_err:
          return self._apply_system_style(path_err, effective_sys)
        res = self.media.inspect_path(safe_p)
        if not res.get("ok"):
          return self._apply_system_style(
              f"File inspection error: {res.get('error')}", effective_sys
          )
        bname = os.path.basename(res["path"])
        self.mem.encode(f"file:{bname}", res["summary"][:1200], ns="files")
        return self._apply_system_style(res["summary"], effective_sys)

      struct_res = self.omni.parse_structured_data(prompt)
      if struct_res is not None:
        return self._apply_system_style(struct_res, effective_sys)

      conv_res = self.omni.convert_units(prompt)
      if conv_res is not None:
        self.aphex.vars["ans"] = float(
            re.findall(r"-?\d+(?:\.\d+)?", conv_res)[-1]
        )
        return self._apply_system_style(conv_res, effective_sys)

      if l in ("hi", "hello", "hey", "yo", "hi lyra", "hello lyra"):
        return self._apply_system_style(
            "Hey! I'm Lyra. Send math, code, logic, images/files, unit conversions, or questions.",
            effective_sys,
        )

      if l in ("who are you", "what are you", "who are you?", "what are you?"):
        base_id = (
            "I'm Lyra — a pure-Python neuro-symbolic engine with Lambda memory,"
            " Aphex math/CAS, Easoning code/logic verification, Media/Omni"
            " inspection, Image generation, and a Transformer core."
        )
        if effective_sys:
          base_id = f"{base_id} Active system instruction: {effective_sys}"
        return self._apply_system_style(base_id, effective_sys)

      if l.startswith("teach:"):
        try:
          t, info = prompt[6:].split("|", 1)
          self.mem.encode(t.strip(), info.strip())
          LyraPack.export(self.net, self.mem, MODEL_PATH)
          return self._apply_system_style(
              f"Saved '{t.strip()}' to Lambda memory and updated {MODEL_PATH}.",
              effective_sys,
          )
        except ValueError:
          return self._apply_system_style(
              "Format: teach: <topic> | <details>", effective_sys
          )

      if l.startswith("train:"):
        msg = self.net.train(prompt[6:].strip(), epochs=18, max_lr=0.03)
        LyraPack.export(self.net, self.mem, MODEL_PATH)
        return self._apply_system_style(
            f"Neural training complete ({msg}). Updated {MODEL_PATH}.",
            effective_sys,
        )

      if l in ("lambda", "memory", "inspect"):
        return self._apply_system_style(self.mem.inspect(), effective_sys)

      if self.eason.is_task(prompt):
        if l.startswith("sat:"):
          return self._apply_system_style(
              self.eason.solve_sat(prompt), effective_sys
          )
        if l.startswith("logic:"):
          return self._apply_system_style(
              self.eason.solve_logic(prompt), effective_sys
          )
        raw_code = self.eason.run(
            prompt,
            custom_code=prompt[4:].strip() if l.startswith("run:") else None,
            bench=l.startswith("bench:"),
        )
        return self._apply_system_style(raw_code, effective_sys)

      if self.aphex.is_math(prompt):
        ans = self.aphex.solve(prompt)
        if ans and not ans.startswith("Math Error"):
          return self._apply_system_style(ans, effective_sys)

      hit = self.mem.recall(prompt)
      if hit:
        return self._apply_system_style(hit["content"], effective_sys)

      if l.startswith((
          "what is", "who is", "define", "explain", "search", "where is", "when was",
      )):
        ex = self._web(prompt)
        if ex:
          return self._apply_system_style(ex, effective_sys)

      neural_seed = f"{effective_sys} {prompt}".strip() if effective_sys else prompt
      gen = self.net.generate(
          neural_seed, max_new=min(200, max_tok), temp=temp, seed=seed
      )
      if self._is_coherent_neural(gen, neural_seed):
        return self._apply_system_style(gen, effective_sys)

      return self._apply_system_style(
          "I don't have enough trained weights or stored memory on that topic"
          " yet. Teach me with `teach: <topic> | <facts>`, train me with"
          " `train: <text>`, or send math, code, unit conversions, images, or"
          " files/base64.",
          effective_sys,
      )


def serve():
  guard = ProtectionGuard()
  vault = KeyVault()
  core = LyraCore(guard=guard)
  port = int(os.environ.get("PORT", "8000"))

  class H(BaseHTTPRequestHandler):

    def _cors(self):
      self.send_header("Access-Control-Allow-Origin", "*")
      self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
      self.send_header(
          "Access-Control-Allow-Headers", "Content-Type, Authorization"
      )

    def _json(self, code, obj):
      b = json.dumps(obj).encode("utf-8")
      self.send_response(code)
      self._cors()
      self.send_header("Content-Type", "application/json")
      self.send_header("Content-Length", str(len(b)))
      self.end_headers()
      self.wfile.write(b)

    def do_OPTIONS(self):
      self.send_response(204)
      self._cors()
      self.end_headers()

    def do_GET(self):
      route = self.path.split("?", 1)[0]
      ip = self.client_address[0] if self.client_address else "0.0.0.0"

      ip_ok, ip_code, ip_msg = guard.check_ip(ip)
      if not ip_ok:
        self._json(ip_code, {"error": {"message": ip_msg}})
        return

      if route == "/health":
        self._json(200, {"status": "ok", "model": "lyra-v1"})
        return

      ok, code, info = vault.auth(self.headers.get("Authorization"))
      guard.record_auth_result(ip, ok)
      if not ok:
        self._json(code, {"error": {"message": info}})
        return

      if route == "/v1/models":
        self._json(
            200,
            {
                "object": "list",
                "data": [
                    {"id": "lyra-v1", "object": "model", "owned_by": "lyra"}
                ],
            },
        )
        return

      if route == "/v1/stats":
        is_adm = info.get("role") == "admin"
        with core.lock:
          audit_ok, audit_msg = core.mem.verify_audit()
          c = core.mem.conn.cursor()
          c.execute("SELECT COUNT(*) FROM audit")
          audit_blocks = c.fetchone()[0]
          c.execute(
              "SELECT COUNT(*) FROM nodes WHERE tenant=?", (core.mem.tenant,)
          )
          mem_nodes = c.fetchone()[0]
        k_data = vault.key_stats(key_id=info.get("id"), is_admin=is_adm)
        self._json(
            200,
            {
                "model": "lyra-v1",
                "api_keys": k_data,
                "lambda_audit": {
                    "verified": audit_ok,
                    "status": audit_msg,
                    "blocks": audit_blocks,
                    "tenant": core.mem.tenant,
                    "memory_nodes": mem_nodes,
                },
            },
        )
        return

      if route.startswith("/v1/renders/"):
        fname = os.path.basename(route[len("/v1/renders/") :])
        fpath = os.path.join(core.drawer.out_dir, fname)
        if not fname or not os.path.isfile(fpath):
          self._json(404, {"error": {"message": "Render not found."}})
          return
        with open(fpath, "rb") as f:
          raw_img = f.read()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "image/bmp")
        self.send_header("Content-Length", str(len(raw_img)))
        self.end_headers()
        self.wfile.write(raw_img)
        return

      if route == "/v1/export":
        if info["role"] != "admin" or not os.path.exists(MODEL_PATH):
          self._json(
              403, {"error": {"message": "Admin key required or model missing."}}
          )
          return
        with open(MODEL_PATH, "rb") as f:
          data = f.read()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header(
            "Content-Disposition", f'attachment; filename="{MODEL_PATH}"'
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return

      self._json(404, {"error": {"message": "Not found."}})

    def do_POST(self):
      route = self.path.split("?", 1)[0]
      ip = self.client_address[0] if self.client_address else "0.0.0.0"

      ip_ok, ip_code, ip_msg = guard.check_ip(ip)
      if not ip_ok:
        self._json(ip_code, {"error": {"message": ip_msg}})
        return

      ok, code, info = vault.auth(self.headers.get("Authorization"))
      guard.record_auth_result(ip, ok)
      if not ok:
        self._json(code, {"error": {"message": info}})
        return

      len_ok, len_code, ln = guard.check_body_length(
          self.headers.get("Content-Length")
      )
      if not len_ok:
        self._json(len_code, {"error": {"message": ln}})
        return

      try:
        body = json.loads(self.rfile.read(ln).decode("utf-8") or "{}")
      except json.JSONDecodeError as e:
        self._json(400, {"error": {"message": f"Invalid JSON body: {e}"}})
        return

      if route == "/v1/keys":
        if info["role"] != "admin":
          self._json(403, {"error": {"message": "Admin key required."}})
          return
        app = body.get("app", "client-app")
        sys_p = body.get("system_prompt", "")
        self._json(
            201,
            {
                "app": app,
                "api_key": vault.mint(app, system_prompt=sys_p),
                "system_prompt": sys_p,
            },
        )
        return

      if route == "/v1/keys/system-prompt":
        if info["role"] != "admin":
          self._json(403, {"error": {"message": "Admin key required."}})
          return
        updated = vault.set_system_prompt(
            body.get("prefix", ""), body.get("system_prompt", "")
        )
        self._json(200, {"updated": updated})
        return

      if route == "/v1/keys/revoke":
        if info["role"] != "admin":
          self._json(403, {"error": {"message": "Admin key required."}})
          return
        self._json(200, {"revoked": vault.revoke(body.get("prefix", ""))})
        return

      if route == "/v1/memory/teach":
        t, c = body.get("topic", "").strip(), body.get("content", "").strip()
        if not t or not c:
          self._json(
              400,
              {"error": {"message": "Both 'topic' and 'content' required."}},
          )
          return
        with core.lock:
          nid, ns, masked, conf = core.mem.encode(t, c, ns=body.get("ns"))
          LyraPack.export(core.net, core.mem, MODEL_PATH)
        self._json(
            200,
            {
                "node_id": nid,
                "ns": ns,
                "redacted": masked,
                "conflicts": conf,
            },
        )
        return

      if route == "/v1/neural/train":
        if info["role"] != "admin":
          self._json(403, {"error": {"message": "Admin key required."}})
          return
        txt = body.get("corpus", "").strip()
        if len(txt) < 10:
          self._json(400, {"error": {"message": "Provide 'corpus' text."}})
          return
        with core.lock:
          msg = core.net.train(txt, epochs=int(body.get("epochs", 18)))
          path, kb, sha = LyraPack.export(core.net, core.mem, MODEL_PATH)
        self._json(
            200, {"status": msg, "binary": path, "kb": kb, "sha256": sha}
        )
        return

      if route == "/v1/chat/completions":
        msgs = body.get("messages", [])
        if not msgs and body.get("prompt"):
          msgs = [{"role": "user", "content": str(body.get("prompt"))}]
        req_sys = body.get("system_prompt", "")
        combined_sys = " ".join(
            p for p in [info.get("system_prompt", ""), req_sys] if p and p.strip()
        ).strip()

        stream = bool(body.get("stream", False))
        temp = float(body.get("temperature", 0.72))
        mtok = int(body.get("max_tokens", 120))
        seed = body.get("seed")
        tools = body.get("tools")
        tool_choice = body.get("tool_choice", "auto")
        resp_fmt = body.get("response_format")

        cid = f"chatcmpl-{secrets.token_hex(12)}"
        ts = int(time.time())
        latest_p = core.latest_user_prompt(msgs)
        calls = core.tools.select_tool_calls(latest_p, tools, tool_choice) if tools else []

        if calls:
          self._json(
              200,
              {
                  "id": cid,
                  "object": "chat.completion",
                  "created": ts,
                  "model": "lyra-v1",
                  "system_fingerprint": f"fp_{core.net.sha}",
                  "choices": [
                      {
                          "index": 0,
                          "message": {
                              "role": "assistant",
                              "content": None,
                              "tool_calls": calls,
                          },
                          "logprobs": None,
                          "finish_reason": "tool_calls",
                      }
                  ],
              },
          )
          return

        text = core.reply(
            msgs,
            system_prompt=combined_sys,
            temp=temp,
            max_tok=mtok,
            seed=seed,
        )
        if resp_fmt:
          text = core.tools.format_structured_output(text, resp_fmt)

        p_tok = sum(len(str(m.get("content", "")).split()) for m in msgs) + len(
            combined_sys.split()
        )
        c_tok = len(text.split())

        if not stream:
          self._json(
              200,
              {
                  "id": cid,
                  "object": "chat.completion",
                  "created": ts,
                  "model": "lyra-v1",
                  "system_fingerprint": f"fp_{core.net.sha}",
                  "choices": [
                      {
                          "index": 0,
                          "message": {"role": "assistant", "content": text},
                          "logprobs": None,
                          "finish_reason": "stop",
                      }
                  ],
                  "usage": {
                      "prompt_tokens": p_tok,
                      "completion_tokens": c_tok,
                      "total_tokens": p_tok + c_tok,
                  },
              },
          )
          return

        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        for tok in re.findall(r"\S+\s*|\n", text):
          ch = {
              "id": cid,
              "object": "chat.completion.chunk",
              "created": ts,
              "model": "lyra-v1",
              "system_fingerprint": f"fp_{core.net.sha}",
              "choices": [
                  {
                      "index": 0,
                      "delta": {"content": tok},
                      "logprobs": None,
                      "finish_reason": None,
                  }
              ],
          }
          try:
            self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode("utf-8"))
            self.wfile.flush()
            time.sleep(0.02)
          except BrokenPipeError:
            return

        end = {
            "id": cid,
            "object": "chat.completion.chunk",
            "created": ts,
            "model": "lyra-v1",
            "system_fingerprint": f"fp_{core.net.sha}",
            "choices": [
                {"index": 0, "delta": {}, "logprobs": None, "finish_reason": "stop"}
            ],
        }
        try:
          self.wfile.write(f"data: {json.dumps(end)}\n\n".encode("utf-8"))
          self.wfile.write(b"data: [DONE]\n\n")
          self.wfile.flush()
        except BrokenPipeError:
          pass
        return

      self._json(404, {"error": {"message": "Not found."}})

    def log_message(self, fmt, *args):
      print(f"[Lyra API] {self.address_string()} - {args[0]}")

  print(f"=== LYRA HEADLESS API GATEWAY LIVE ON PORT {port} ===")
  ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()


if __name__ == "__main__":
  serve()
