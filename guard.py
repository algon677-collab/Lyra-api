from collections import defaultdict, deque
import os
import time

MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_PROMPT_CHARS = 16000


class ProtectionGuard:

  def __init__(self, max_fails=10, window_sec=300.0, lock_sec=120.0):
    self.max_fails = max_fails
    self.window_sec = window_sec
    self.lock_sec = lock_sec
    self.fails = defaultdict(deque)
    self.locked_until = {}

  def check_ip(self, ip):
    now = time.time()
    until = self.locked_until.get(ip, 0.0)
    if now < until:
      rem = int(until - now) + 1
      return False, 429, f"Too many failed auth attempts. Retry in {rem}s."
    return True, 200, ""

  def record_auth_result(self, ip, ok):
    now = time.time()
    if ok:
      self.fails.pop(ip, None)
      self.locked_until.pop(ip, None)
      return
    q = self.fails[ip]
    while q and now - q[0] > self.window_sec:
      q.popleft()
    q.append(now)
    if len(q) >= self.max_fails:
      self.locked_until[ip] = now + self.lock_sec
      q.clear()

  def check_body_length(self, content_length_header):
    try:
      ln = int(content_length_header or "0")
    except ValueError:
      return False, 400, "Invalid Content-Length header."
    if ln < 0:
      return False, 400, "Negative Content-Length."
    if ln > MAX_BODY_BYTES:
      return False, 413, f"Request body exceeds {MAX_BODY_BYTES} bytes."
    return True, 200, ln

  def safe_file_path(self, raw_path):
    base = os.path.realpath(os.getcwd())
    cleaned = raw_path.strip().strip("'\"")
    if not cleaned:
      return None, "Empty file path."
    candidate = (
        cleaned
        if os.path.isabs(cleaned)
        else os.path.join(base, cleaned)
    )
    real_target = os.path.realpath(candidate)
    if os.path.commonpath([base, real_target]) != base:
      return None, "Access denied: path outside project directory."
    return real_target, None

  def clamp_prompt(self, prompt):
    if len(prompt) > MAX_PROMPT_CHARS:
      return prompt[:MAX_PROMPT_CHARS]
    return prompt
