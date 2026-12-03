import ast
import os
import re
import struct
import wave
import zipfile
import zlib

TEXT_EXTS = {
    ".py", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".js", ".jsx", ".ts",
    ".tsx", ".json", ".md", ".txt", ".csv", ".html", ".htm", ".css", ".scss",
    ".sh", ".bash", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sql", ".xml",
    ".rs", ".go", ".java", ".kt", ".lua", ".rb", ".php", ".svg",
}


class MediaReader:

  def __init__(self, max_text_chars=6000, max_pixel_samples=40000):
    self.max_text_chars = max_text_chars
    self.max_pixel_samples = max_pixel_samples

  def inspect_path(self, path):
    p = os.path.abspath(path.strip().strip("'\""))
    if not os.path.exists(p):
      return {"ok": False, "error": f"File not found: {p}"}
    if os.path.isdir(p):
      return self._inspect_dir(p)

    size = os.path.getsize(p)
    ext = os.path.splitext(p)[1].lower()

    if ext == ".zip" or zipfile.is_zipfile(p):
      return self._inspect_zip(p, size)
    if ext == ".wav":
      return self._inspect_wav(p, size)
    if ext == ".bmp":
      return self._inspect_bmp(p, size)
    if ext in (".ppm", ".pgm"):
      return self._inspect_pnm(p, size)
    if ext == ".png":
      return self._inspect_png(p, size)
    if ext in (".jpg", ".jpeg"):
      return self._inspect_jpeg(p, size)
    if ext in (".mp4", ".mov", ".m4v", ".3gp"):
      return self._inspect_mp4(p, size)
    if ext in TEXT_EXTS or self._looks_like_text(p):
      return self._inspect_text_file(p, ext, size)

    return self._inspect_binary(p, ext, size)

  def _inspect_dir(self, folder):
    entries = []
    try:
      for name in sorted(os.listdir(folder))[:50]:
        full = os.path.join(folder, name)
        kind = "dir" if os.path.isdir(full) else "file"
        sz = os.path.getsize(full) if kind == "file" else 0
        entries.append(f"{name} ({kind}, {sz}B)")
    except PermissionError as e:
      return {"ok": False, "error": str(e)}
    summary = (
        f"Folder '{os.path.basename(folder)}' ({len(entries)} items): "
        + ", ".join(entries[:20])
    )
    return {"ok": True, "kind": "folder", "path": folder, "summary": summary}

  def _looks_like_text(self, path):
    try:
      with open(path, "rb") as f:
        sample = f.read(1024)
      if not sample:
        return True
      if b"\x00" in sample:
        return False
      printable = sum(1 for b in sample if 32 <= b <= 126 or b in (9, 10, 13))
      return (printable / len(sample)) > 0.85
    except OSError:
      return False

  def _inspect_text_file(self, path, ext, size):
    try:
      with open(path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    except OSError as e:
      return {"ok": False, "error": str(e)}

    lines = raw.splitlines()
    notes = [
        f"File '{os.path.basename(path)}' ({ext or 'text'}, {size} bytes,"
        f" {len(lines)} lines)"
    ]

    if ext == ".py":
      try:
        tree = ast.parse(raw)
        fns = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
        cls = [n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
        notes.append(
            f"Python AST valid | Classes: {cls[:8]} | Functions: {fns[:12]}"
        )
      except SyntaxError as se:
        notes.append(f"Python SyntaxError at line {se.lineno}: {se.msg}")

    elif ext in (".cpp", ".cc", ".cxx", ".c", ".h", ".hpp"):
      inc = re.findall(r"#include\s*[<\"][^>\"]+[>\"]", raw)
      sym = re.findall(
          r"\b(?:class|struct|void|int|float|double|bool|auto)\s+([A-Za-z_]\w*)\s*\(",
          raw,
      )
      if inc:
        notes.append(f"Includes: {inc[:10]}")
      if sym:
        notes.append(f"Symbols: {sym[:12]}")

    elif ext in (".js", ".jsx", ".ts", ".tsx"):
      fns = re.findall(
          r"(?:function\s+([A-Za-z_]\w*)|(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*(?:async\s*)?\()",
          raw,
      )
      names = [a or b for a, b in fns if a or b]
      if names:
        notes.append(f"JS/TS functions: {names[:12]}")

    snippet = raw[: self.max_text_chars]
    truncated = len(raw) > self.max_text_chars
    body = (
        "\n".join(notes)
        + f"\n--- Content{' (truncated)' if truncated else ''} ---\n{snippet}"
    )
    return {
        "ok": True,
        "kind": "code_or_text",
        "path": path,
        "lines": len(lines),
        "summary": body,
    }

  def _describe_rgb_stats(self, rgb_list, width, height, fmt_label, extra=""):
    if not rgb_list:
      return f"{fmt_label} image ({width}x{height}){extra}"
    step = max(1, len(rgb_list) // self.max_pixel_samples)
    sampled = rgb_list[::step]
    n = len(sampled)
    avg_r = sum(p[0] for p in sampled) / n
    avg_g = sum(p[1] for p in sampled) / n
    avg_b = sum(p[2] for p in sampled) / n
    luma = 0.2126 * avg_r + 0.7152 * avg_g + 0.0722 * avg_b
    tone = "dark" if luma < 65 else ("bright" if luma > 190 else "mid-tone")

    if avg_r > avg_g + 25 and avg_r > avg_b + 25:
      dominant = "warm/red-shifted"
    elif avg_b > avg_r + 25 and avg_b > avg_g + 15:
      dominant = "cool/blue-shifted"
    elif avg_g > avg_r + 20 and avg_g > avg_b + 20:
      dominant = "green-shifted"
    else:
      dominant = "balanced/neutral"

    deltas = [
        abs(
            (0.2126 * sampled[i][0] + 0.7152 * sampled[i][1] + 0.0722 * sampled[i][2])
            - (0.2126 * sampled[i - 1][0] + 0.7152 * sampled[i - 1][1] + 0.0722 * sampled[i - 1][2])
        )
        for i in range(1, n)
    ]
    edge_score = (sum(deltas) / len(deltas)) if deltas else 0.0
    detail = (
        "high contrast/edges"
        if edge_score > 28
        else ("moderate detail" if edge_score > 10 else "smooth/low-contrast")
    )

    return (
        f"{fmt_label} image ({width}x{height}, {tone}, {dominant}, {detail}; "
        f"avg RGB=({int(avg_r)}, {int(avg_g)}, {int(avg_b)}), luma={luma:.1f}){extra}"
    )

  def _inspect_bmp(self, path, size):
    try:
      with open(path, "rb") as f:
        hdr = f.read(54)
        if len(hdr) < 26 or hdr[:2] != b"BM":
          return self._inspect_binary(path, ".bmp", size)
        pixel_offset = struct.unpack("<I", hdr[10:14])[0]
        width, height = struct.unpack("<ii", hdr[18:26])
        bpp = struct.unpack("<H", hdr[28:30])[0] if len(hdr) >= 30 else 24
        w, h = abs(width), abs(height)
        rgb = []
        if bpp in (24, 32) and w > 0 and h > 0:
          f.seek(pixel_offset)
          bytes_per_px = bpp // 8
          row_stride = ((w * bytes_per_px + 3) // 4) * 4
          for _ in range(min(h, 400)):
            row = f.read(row_stride)
            if len(row) < w * bytes_per_px:
              break
            for x in range(0, min(w, 400) * bytes_per_px, bytes_per_px):
              b, g, r = row[x], row[x + 1], row[x + 2]
              rgb.append((r, g, b))
      summary = self._describe_rgb_stats(rgb, w, h, f"BMP-{bpp}bit", f", {size}B")
      return {
          "ok": True,
          "kind": "image",
          "path": path,
          "width": w,
          "height": h,
          "summary": summary,
      }
    except Exception as e:
      return {"ok": False, "error": str(e)}

  def _inspect_pnm(self, path, size):
    try:
      with open(path, "rb") as f:
        magic = f.readline().strip()
        tokens = []
        while len(tokens) < 3:
          line = f.readline()
          if not line:
            break
          line = line.split(b"#", 1)[0]
          tokens.extend(line.split())
        if len(tokens) < 3:
          return self._inspect_binary(path, os.path.splitext(path)[1], size)
        w, h, maxval = int(tokens[0]), int(tokens[1]), max(1, int(tokens[2]))
        scale = 255.0 / maxval
        rgb = []
        if magic == b"P3":
          vals = [int(x) * scale for x in f.read().split()]
          for i in range(0, len(vals) - 2, 3):
            rgb.append((vals[i], vals[i + 1], vals[i + 2]))
        elif magic == b"P6":
          raw = f.read(w * h * 3)
          for i in range(0, len(raw) - 2, 3):
            rgb.append((raw[i] * scale, raw[i + 1] * scale, raw[i + 2] * scale))
        elif magic in (b"P2", b"P5"):
          grays = (
              [int(x) * scale for x in f.read().split()]
              if magic == b"P2"
              else [b * scale for b in f.read(w * h)]
          )
          rgb = [(g, g, g) for g in grays]
      summary = self._describe_rgb_stats(
          rgb, w, h, f"PNM({magic.decode('ascii', 'ignore')})", f", {size}B"
      )
      return {
          "ok": True,
          "kind": "image",
          "path": path,
          "width": w,
          "height": h,
          "summary": summary,
      }
    except Exception as e:
      return {"ok": False, "error": str(e)}

  def _inspect_png(self, path, size):
    try:
      with open(path, "rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
          return self._inspect_binary(path, ".png", size)
        w = h = bit_depth = color_type = 0
        texts = []
        chunks = []
        while True:
          hdr = f.read(8)
          if len(hdr) < 8:
            break
          clen, ctype = struct.unpack(">I4s", hdr)
          chunks.append(ctype.decode("latin1", errors="replace"))
          cdata = f.read(clen)
          f.read(4)
          if ctype == b"IHDR" and len(cdata) >= 13:
            w, h, bit_depth, color_type = struct.unpack(">IIBB", cdata[:10])
          elif ctype == b"tEXt" and b"\x00" in cdata:
            k, v = cdata.split(b"\x00", 1)
            texts.append(
                f"{k.decode('latin1','ignore')}={v.decode('latin1','ignore')[:80]}"
            )
          elif ctype == b"zTXt" and b"\x00" in cdata:
            k, rest = cdata.split(b"\x00", 1)
            if len(rest) >= 2:
              try:
                dec = zlib.decompress(rest[1:]).decode("utf-8", "ignore")[:80]
                texts.append(f"{k.decode('latin1','ignore')}={dec}")
              except zlib.error:
                pass
          if ctype == b"IEND" or len(cdata) < clen:
            break
      extra = (
          f", {size}B, bit_depth={bit_depth}, color_type={color_type},"
          f" chunks={chunks[:8]}"
      )
      if texts:
        extra += f", meta=[{'; '.join(texts[:4])}]"
      return {
          "ok": True,
          "kind": "image",
          "path": path,
          "width": w,
          "height": h,
          "summary": f"PNG image ({w}x{h}{extra})",
      }
    except Exception as e:
      return {"ok": False, "error": str(e)}

  def _inspect_jpeg(self, path, size):
    try:
      with open(path, "rb") as f:
        if f.read(2) != b"\xff\xd8":
          return self._inspect_binary(path, ".jpg", size)
        w = h = precision = 0
        exif_strings = []
        while True:
          b = f.read(1)
          if not b:
            break
          if b != b"\xff":
            continue
          while True:
            marker = f.read(1)
            if not marker or marker != b"\xff":
              break
          if not marker:
            break
          m = marker[0]
          if m in (0xD8, 0xD9, 0x01) or (0xD0 <= m <= 0xD7):
            continue
          if m == 0xDA:
            break
          seg_len_b = f.read(2)
          if len(seg_len_b) < 2:
            break
          seg_len = struct.unpack(">H", seg_len_b)[0]
          seg = f.read(max(0, seg_len - 2))
          if m in (0xC0, 0xC1, 0xC2) and len(seg) >= 6:
            precision, h, w = struct.unpack(">BHH", seg[:5])
          elif m == 0xE1 and seg.startswith(b"Exif\x00\x00"):
            ascii_hits = re.findall(b"[ -~]{4,40}", seg[6:])
            exif_strings = [x.decode("ascii", "ignore") for x in ascii_hits[:6]]
      extra = f", {size}B, precision={precision}bit"
      if exif_strings:
        extra += f", exif_tags={exif_strings}"
      return {
          "ok": True,
          "kind": "image",
          "path": path,
          "width": w,
          "height": h,
          "summary": f"JPEG image ({w}x{h}{extra})",
      }
    except Exception as e:
      return {"ok": False, "error": str(e)}

  def _inspect_mp4(self, path, size):
    try:
      boxes = []
      duration_sec = None
      tracks = 0
      with open(path, "rb") as f:
        while f.tell() + 8 <= size:
          pos = f.tell()
          hdr = f.read(8)
          bsz, btype = struct.unpack(">I4s", hdr)
          if bsz == 1 and f.tell() + 8 <= size:
            bsz = struct.unpack(">Q", f.read(8))[0]
            hdr_len = 16
          elif bsz == 0:
            bsz = size - pos
            hdr_len = 8
          else:
            hdr_len = 8
          if bsz < hdr_len:
            break
          tname = btype.decode("latin1", errors="replace")
          boxes.append(tname)
          payload_len = min(bsz - hdr_len, 256 * 1024)
          payload = f.read(payload_len)
          if tname == "mvhd" and len(payload) >= 20:
            ver = payload[0]
            if ver == 0 and len(payload) >= 20:
              timescale, dur = struct.unpack(">II", payload[12:20])
              if timescale > 0:
                duration_sec = round(dur / timescale, 2)
            elif ver == 1 and len(payload) >= 32:
              timescale, dur = struct.unpack(">IQ", payload[20:32])
              if timescale > 0:
                duration_sec = round(dur / timescale, 2)
          if tname in ("moov", "trak", "mdia", "minf", "stbl"):
            if tname == "trak":
              tracks += 1
            f.seek(pos + hdr_len)
          else:
            f.seek(pos + bsz)

      dur_str = f"{duration_sec}s" if duration_sec is not None else "unknown"
      summary = (
          f"MP4/MOV container ({size}B, duration={dur_str}, tracks={tracks}, "
          f"top_boxes={boxes[:10]})"
      )
      return {
          "ok": True,
          "kind": "video",
          "path": path,
          "duration_sec": duration_sec,
          "summary": summary,
      }
    except Exception as e:
      return {"ok": False, "error": str(e)}

  def _inspect_wav(self, path, size):
    try:
      with wave.open(path, "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        fr = wf.getframerate()
        nf = wf.getnframes()
        dur = round(nf / fr, 2) if fr else 0.0
      summary = f"WAV audio ({size}B, {ch}ch, {sw*8}bit, {fr}Hz, {dur}s)"
      return {
          "ok": True,
          "kind": "audio",
          "path": path,
          "duration_sec": dur,
          "summary": summary,
      }
    except Exception as e:
      return {"ok": False, "error": str(e)}

  def _inspect_zip(self, path, size):
    try:
      with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        extracted_snippets = []
        for n in names[:5]:
          ext = os.path.splitext(n)[1].lower()
          if ext in TEXT_EXTS and not n.endswith("/"):
            try:
              txt = zf.read(n).decode("utf-8", errors="replace")[:500]
              extracted_snippets.append(f"[{n}]: {txt}")
            except Exception:
              pass
      summary = f"ZIP archive ({size}B, {len(names)} entries): {names[:15]}"
      if extracted_snippets:
        summary += "\n--- Extracted Text Samples ---\n" + "\n".join(
            extracted_snippets
        )
      return {
          "ok": True,
          "kind": "archive",
          "path": path,
          "entries": names,
          "summary": summary,
      }
    except Exception as e:
      return {"ok": False, "error": str(e)}

  def _inspect_binary(self, path, ext, size):
    with open(path, "rb") as f:
      head = f.read(16)
    strings = []
    try:
      with open(path, "rb") as f:
        raw = f.read(65536)
      strings = [
          s.decode("ascii", "ignore") for s in re.findall(b"[ -~]{5,36}", raw)
      ][:6]
    except OSError:
      pass
    summary = (
        f"Binary file '{os.path.basename(path)}' ({ext or 'bin'}, {size}B, "
        f"magic={head[:8].hex()})"
    )
    if strings:
      summary += f", strings={strings}"
    return {"ok": True, "kind": "binary", "path": path, "summary": summary}
