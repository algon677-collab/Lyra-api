import base64
import hashlib
import math
import os
import re
import struct

FONT_8X8 = {
    " ": [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
    "!": [0x18, 0x18, 0x18, 0x18, 0x18, 0x00, 0x18, 0x00],
    "-": [0x00, 0x00, 0x00, 0x7E, 0x00, 0x00, 0x00, 0x00],
    ".": [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x18],
    ":": [0x00, 0x18, 0x18, 0x00, 0x18, 0x18, 0x00, 0x00],
    "/": [0x06, 0x0C, 0x18, 0x30, 0x60, 0x00, 0x00, 0x00],
    "0": [0x3C, 0x66, 0x6E, 0x76, 0x66, 0x66, 0x3C, 0x00],
    "1": [0x18, 0x38, 0x18, 0x18, 0x18, 0x18, 0x7E, 0x00],
    "2": [0x3C, 0x66, 0x06, 0x1C, 0x30, 0x60, 0x7E, 0x00],
    "3": [0x3C, 0x66, 0x06, 0x1C, 0x06, 0x66, 0x3C, 0x00],
    "4": [0x0C, 0x1C, 0x3C, 0x6C, 0x7E, 0x0C, 0x0C, 0x00],
    "5": [0x7E, 0x60, 0x7C, 0x06, 0x06, 0x66, 0x3C, 0x00],
    "6": [0x3C, 0x60, 0x7C, 0x66, 0x66, 0x66, 0x3C, 0x00],
    "7": [0x7E, 0x66, 0x0C, 0x18, 0x18, 0x18, 0x18, 0x00],
    "8": [0x3C, 0x66, 0x66, 0x3C, 0x66, 0x66, 0x3C, 0x00],
    "9": [0x3C, 0x66, 0x66, 0x3E, 0x06, 0x0C, 0x38, 0x00],
    "A": [0x18, 0x3C, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x00],
    "B": [0x7C, 0x66, 0x66, 0x7C, 0x66, 0x66, 0x7C, 0x00],
    "C": [0x3C, 0x66, 0x60, 0x60, 0x60, 0x66, 0x3C, 0x00],
    "D": [0x78, 0x6C, 0x66, 0x66, 0x66, 0x6C, 0x78, 0x00],
    "E": [0x7E, 0x60, 0x60, 0x7C, 0x60, 0x60, 0x7E, 0x00],
    "F": [0x7E, 0x60, 0x60, 0x7C, 0x60, 0x60, 0x60, 0x00],
    "G": [0x3C, 0x66, 0x60, 0x6E, 0x66, 0x66, 0x3E, 0x00],
    "H": [0x66, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x66, 0x00],
    "I": [0x7E, 0x18, 0x18, 0x18, 0x18, 0x18, 0x7E, 0x00],
    "J": [0x1E, 0x0C, 0x0C, 0x0C, 0x6C, 0x6C, 0x38, 0x00],
    "K": [0x66, 0x6C, 0x78, 0x70, 0x78, 0x6C, 0x66, 0x00],
    "L": [0x60, 0x60, 0x60, 0x60, 0x60, 0x60, 0x7E, 0x00],
    "M": [0x63, 0x77, 0x7F, 0x6B, 0x63, 0x63, 0x63, 0x00],
    "N": [0x66, 0x76, 0x7E, 0x7E, 0x6E, 0x66, 0x66, 0x00],
    "O": [0x3C, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x00],
    "P": [0x7C, 0x66, 0x66, 0x7C, 0x60, 0x60, 0x60, 0x00],
    "Q": [0x3C, 0x66, 0x66, 0x66, 0x6A, 0x6C, 0x36, 0x00],
    "R": [0x7C, 0x66, 0x66, 0x7C, 0x6C, 0x66, 0x66, 0x00],
    "S": [0x3E, 0x60, 0x60, 0x3C, 0x06, 0x06, 0x7C, 0x00],
    "T": [0x7E, 0x18, 0x18, 0x18, 0x18, 0x18, 0x18, 0x00],
    "U": [0x66, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x00],
    "V": [0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x18, 0x00],
    "W": [0x63, 0x63, 0x63, 0x6B, 0x7F, 0x77, 0x63, 0x00],
    "X": [0x66, 0x66, 0x3C, 0x18, 0x3C, 0x66, 0x66, 0x00],
    "Y": [0x66, 0x66, 0x66, 0x3C, 0x18, 0x18, 0x18, 0x00],
    "Z": [0x7E, 0x06, 0x0C, 0x18, 0x30, 0x60, 0x7E, 0x00],
}


class ImageMaker:

  def __init__(self, out_dir="renders"):
    self.out_dir = out_dir

  def is_image_request(self, text):
    l = text.lower().strip()
    if l.startswith(("img:", "draw:", "image:", "render:")):
      return True
    return bool(
        re.search(
            r"\b(make|create|generate|draw|render)\s+(an?\s+)?(image|picture|art|graphic|diagram|wallpaper|icon)\b",
            l,
        )
    )

  def _clamp(self, v):
    return max(0, min(255, int(v)))

  def _parse_dims(self, text, default_w=512, default_h=320):
    m = re.search(r"\b(\d{2,4})\s*[x×]\s*(\d{2,4})\b", text.lower())
    if not m:
      return default_w, default_h
    w = max(64, min(1024, int(m.group(1))))
    h = max(64, min(1024, int(m.group(2))))
    return w, h

  def _pick_palette(self, text):
    l = text.lower()
    if any(k in l for k in ("fire", "amber", "gold", "sun", "warm", "black hole", "accretion")):
      return (255, 145, 35), (120, 28, 80), (14, 10, 24)
    if any(k in l for k in ("ocean", "blue", "cyan", "sky", "water", "neon")):
      return (45, 210, 255), (25, 70, 190), (8, 16, 36)
    if any(k in l for k in ("forest", "green", "matrix", "emerald", "nature")):
      return (60, 235, 130), (16, 95, 65), (8, 22, 16)
    if any(k in l for k in ("purple", "violet", "galaxy", "nebula", "space", "stars")):
      return (195, 110, 255), (75, 45, 175), (10, 8, 24)
    return (80, 200, 255), (170, 95, 255), (16, 22, 38)

  def _draw_text(self, buf, w, h, x0, y0, label, color, scale=2):
    upper = label.upper()[:36]
    cursor_x = x0
    for ch in upper:
      glyph = FONT_8X8.get(ch, FONT_8X8[" "])
      for row in range(8):
        bits = glyph[row]
        for col in range(8):
          if bits & (1 << (7 - col)):
            for sy in range(scale):
              py = y0 + row * scale + sy
              if 0 <= py < h:
                for sx in range(scale):
                  px = cursor_x + col * scale + sx
                  if 0 <= px < w:
                    buf[py][px] = color
      cursor_x += 8 * scale + scale

  def _render_buffer(self, prompt, w, h):
    l = prompt.lower()
    c1, c2, bg = self._pick_palette(l)
    buf = [[bg for _ in range(w)] for _ in range(h)]

    seed_bytes = hashlib.sha256(l.encode("utf-8")).digest()
    cx, cy = w * 0.5, h * 0.5
    max_r = math.hypot(cx, cy) or 1.0

    mode = "rings"
    if any(k in l for k in ("wave", "sine", "signal", "audio")):
      mode = "waves"
    elif any(k in l for k in ("grid", "checker", "tile", "matrix")):
      mode = "grid"
    elif any(k in l for k in ("bar", "chart", "graph", "stats")):
      mode = "bars"

    for y in range(h):
      ny = y / max(1, h - 1)
      for x in range(w):
        nx = x / max(1, w - 1)
        dx, dy = x - cx, y - cy
        dist = math.hypot(dx, dy) / max_r

        mix_t = max(0.0, min(1.0, 0.5 * nx + 0.5 * ny))
        r = bg[0] + (c2[0] - bg[0]) * mix_t * 0.45
        g = bg[1] + (c2[1] - bg[1]) * mix_t * 0.45
        b = bg[2] + (c2[2] - bg[2]) * mix_t * 0.45

        if mode == "waves":
          w1 = math.sin(nx * math.pi * 4.0 + ny * 2.0) * 0.5 + 0.5
          w2 = math.cos(nx * math.pi * 8.0 - ny * 5.0) * 0.5 + 0.5
          glow = (w1**2) * 0.65 + (w2**3) * 0.35
          r += c1[0] * glow * 0.75
          g += c1[1] * glow * 0.75
          b += c1[2] * glow * 0.75
        elif mode == "grid":
          cell = max(16, min(w, h) // 8)
          if (x % cell < 2) or (y % cell < 2):
            r, g, b = c1[0] * 0.85, c1[1] * 0.85, c1[2] * 0.85
          elif ((x // cell) + (y // cell)) % 2 == 0:
            r += c2[0] * 0.22
            g += c2[1] * 0.22
            b += c2[2] * 0.22
        elif mode == "bars":
          bar_count = 7
          bw = max(1, w // (bar_count * 2 + 1))
          idx = x // (bw * 2)
          if 0 <= idx < bar_count and (x % (bw * 2)) < bw:
            h_frac = 0.2 + 0.7 * ((seed_bytes[idx % len(seed_bytes)]) / 255.0)
            if y >= int(h * (1.0 - h_frac)):
              r, g, b = c1[0], c1[1], c1[2]
        else:
          ring = abs(math.sin(dist * math.pi * 5.0))
          pulse = math.exp(-((dist - 0.38) ** 2) / 0.03)
          if "black hole" in l and dist < 0.16:
            r, g, b = 2.0, 2.0, 4.0
          else:
            r += c1[0] * (pulse * 0.85 + (1.0 - ring) * 0.2)
            g += c1[1] * (pulse * 0.85 + (1.0 - ring) * 0.2)
            b += c1[2] * (pulse * 0.85 + (1.0 - ring) * 0.2)

        buf[y][x] = (self._clamp(r), self._clamp(g), self._clamp(b))

    for i in range(45):
      b0 = seed_bytes[(i * 3) % len(seed_bytes)]
      b1 = seed_bytes[(i * 3 + 1) % len(seed_bytes)]
      b2 = seed_bytes[(i * 3 + 2) % len(seed_bytes)]
      sx = int(((b0 * 131 + i * 73) % 997) / 997.0 * (w - 4)) + 2
      sy = int(((b1 * 197 + i * 41) % 991) / 991.0 * (h - 4)) + 2
      bright = 160 + (b2 % 96)
      for dy in range(-1, 2):
        for dx in range(-1, 2):
          px, py = sx + dx, sy + dy
          if 0 <= px < w and 0 <= py < h:
            factor = 1.0 if (dx == 0 and dy == 0) else 0.45
            prev = buf[py][px]
            buf[py][px] = (
                self._clamp(prev[0] + bright * factor * 0.5),
                self._clamp(prev[1] + bright * factor * 0.5),
                self._clamp(prev[2] + bright * factor * 0.6),
            )

    clean_title = re.sub(
        r"^(img:|draw:|image:|render:|make\s+(an?\s+)?(image|picture|art|graphic|diagram|wallpaper|icon)\s*(of|for)?\s*)",
        "",
        prompt.strip(),
        flags=re.IGNORECASE,
    ).strip()
    if clean_title:
      self._draw_text(
          buf, w, h, 14, max(12, h - 28), clean_title, (245, 248, 255), scale=2
      )

    return buf

  def _encode_bmp_bytes(self, buf):
    h = len(buf)
    w = len(buf[0]) if h else 0
    row_bytes = w * 3
    pad_bytes = (4 - (row_bytes % 4)) % 4
    stride = row_bytes + pad_bytes
    img_size = stride * h
    file_size = 54 + img_size

    file_hdr = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    info_hdr = struct.pack(
        "<IiiHHIIiiII",
        40,
        w,
        h,
        1,
        24,
        0,
        img_size,
        2835,
        2835,
        0,
        0,
    )

    pad = b"\x00" * pad_bytes
    rows_out = bytearray()
    for y in range(h - 1, -1, -1):
      row_arr = bytearray()
      for r, g, b in buf[y]:
        row_arr.extend((b, g, r))
      rows_out.extend(row_arr)
      if pad_bytes:
        rows_out.extend(pad)

    return file_hdr + info_hdr + bytes(rows_out)

  def generate(self, prompt):
    w, h = self._parse_dims(prompt)
    buf = self._render_buffer(prompt, w, h)
    bmp_bytes = self._encode_bmp_bytes(buf)

    os.makedirs(self.out_dir, exist_ok=True)
    digest = hashlib.sha256(f"{prompt}|{w}x{h}".encode("utf-8")).hexdigest()[:10]
    filename = f"lyra_{digest}.bmp"
    filepath = os.path.join(self.out_dir, filename)
    with open(filepath, "wb") as f:
      f.write(bmp_bytes)

    b64_uri = "data:image/bmp;base64," + base64.b64encode(bmp_bytes).decode(
        "ascii"
    )
    return {
        "ok": True,
        "path": filepath,
        "filename": filename,
        "width": w,
        "height": h,
        "bytes": len(bmp_bytes),
        "sha256": digest,
        "data_uri": b64_uri,
    }
