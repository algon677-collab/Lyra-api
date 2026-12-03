import base64
import csv
import io
import json
import os
import re
import tempfile

from media import MediaReader


class OmniParser:

  def __init__(self):
    self.media = MediaReader()

  def handle_base64_payload(self, text):
    m_uri = re.match(
        r"^data:([a-zA-Z0-9.+-]+/[a-zA-Z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$",
        text.strip(),
    )
    m_tag = re.match(
        r"^b64:([a-zA-Z0-9._-]+):([A-Za-z0-9+/=\s]+)$",
        text.strip(),
        re.IGNORECASE,
    )
    if not m_uri and not m_tag:
      return None

    if m_uri:
      mime, b64_str = m_uri.group(1).lower(), m_uri.group(2)
      ext_map = {
          "image/png": ".png",
          "image/jpeg": ".jpg",
          "image/jpg": ".jpg",
          "image/bmp": ".bmp",
          "video/mp4": ".mp4",
          "video/quicktime": ".mov",
          "audio/wav": ".wav",
          "application/zip": ".zip",
          "application/json": ".json",
          "text/plain": ".txt",
      }
      ext = ext_map.get(mime, ".bin")
    else:
      raw_tag, b64_str = m_tag.group(1).strip(), m_tag.group(2)
      ext = raw_tag if raw_tag.startswith(".") else f".{raw_tag}"

    try:
      cleaned = re.sub(r"\s+", "", b64_str)
      raw_bytes = base64.b64decode(cleaned, validate=True)
    except Exception as e:
      return f"Base64 decode error: {e}"

    tmp_path = None
    try:
      with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
        tf.write(raw_bytes)
        tmp_path = tf.name
      res = self.media.inspect_path(tmp_path)
      if not res.get("ok"):
        return f"Media inspection error: {res.get('error')}"
      return res["summary"]
    finally:
      if tmp_path and os.path.exists(tmp_path):
        os.remove(tmp_path)

  def convert_units(self, text):
    l = text.lower().strip("? ")
    m = re.match(
        r"^(?:convert\s+)?(-?\d+(?:\.\d+)?)\s*([a-zA-Z°]+)\s+(?:to|in|as)\s+([a-zA-Z°]+)$",
        l,
    )
    if not m:
      return None

    val = float(m.group(1))
    u_from = m.group(2).replace("°", "").lower()
    u_to = m.group(3).replace("°", "").lower()

    if u_from == u_to:
      return f"{val} {u_to}"

    if u_from in ("c", "f", "k") and u_to in ("c", "f", "k"):
      if u_from == "c":
        c = val
      elif u_from == "f":
        c = (val - 32.0) * 5.0 / 9.0
      else:
        c = val - 273.15

      if u_to == "c":
        out = c
      elif u_to == "f":
        out = c * 9.0 / 5.0 + 32.0
      else:
        out = c + 273.15
      return f"{val} {u_from.upper()} = {round(out, 4)} {u_to.upper()}"

    groups = [
        {"mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0, "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344},
        {"mg": 0.001, "g": 1.0, "kg": 1000.0, "lb": 453.59237, "lbs": 453.59237, "oz": 28.349523},
        {"b": 1.0, "kb": 1024.0, "mb": 1024.0**2, "gb": 1024.0**3, "tb": 1024.0**4},
        {"s": 1.0, "sec": 1.0, "min": 60.0, "hr": 3600.0, "h": 3600.0, "day": 86400.0, "days": 86400.0},
    ]
    for grp in groups:
      if u_from in grp and u_to in grp:
        conv = (val * grp[u_from]) / grp[u_to]
        return f"{val} {u_from} = {round(conv, 6)} {u_to}"

    return None

  def parse_structured_data(self, text):
    l = text.lower().strip()
    if l.startswith(("json:", "parse:")):
      raw = text.split(":", 1)[1].strip()
      try:
        parsed = json.loads(raw)
        pretty = json.dumps(parsed, indent=2)
        if len(pretty) > 2500:
          pretty = pretty[:2500] + "\n... (truncated)"
        kind = type(parsed).__name__
        count = len(parsed) if isinstance(parsed, (dict, list)) else 1
        return f"Valid JSON ({kind}, size={count}):\n```json\n{pretty}\n```"
      except json.JSONDecodeError as e:
        return f"Invalid JSON: {e}"

    if l.startswith("csv:"):
      raw = text.split(":", 1)[1].strip()
      rows = [r for r in csv.reader(io.StringIO(raw)) if r]
      if not rows:
        return "Empty CSV data."
      return (
          f"CSV parsed: {len(rows)} row(s), {len(rows[0])} column(s).\n"
          f"Header: {rows[0]}\nSample rows: {rows[1:5]}"
      )

    return None
