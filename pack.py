import hashlib
import json
import os
import struct
import sys
import zlib

from net import LyraNet, Value

MAGIC = b"LYRA_MODEL_V1\x00\x00\x00"


class LyraPack:

  @staticmethod
  def export(net, mem, path="lyra.lyra"):
    layout = {}
    blob = bytearray()
    off = 0
    for name, mat in net.params.items():
      r, c = len(mat), len(mat[0])
      flat = [v.data for row in mat for v in row]
      pk = struct.pack(f"<{len(flat)}f", *flat)
      layout[name] = {"shape": [r, c], "off": off, "len": len(pk)}
      blob.extend(pk)
      off += len(pk)

    hdr = {
        "fmt": "LYRA-BIN-1.0",
        "d_model": net.d_model,
        "ctx_len": net.ctx_len,
        "vocab": net.tok.vocab,
        "merges": [[k[0], k[1], v] for k, v in net.tok.merges.items()],
        "tensors": layout,
        "mem": mem.export_public_nodes(),
    }
    hb = json.dumps(hdr).encode("utf-8")
    pay = struct.pack("<I", len(hb)) + hb + bytes(blob)
    comp = zlib.compress(pay, level=6)
    dig = hashlib.sha256(comp).digest()

    with open(path, "wb") as f:
      f.write(MAGIC)
      f.write(dig)
      f.write(comp)
    return path, round(os.path.getsize(path) / 1024, 2), dig.hex()[:16]

  @staticmethod
  def load(path="lyra.lyra"):
    with open(path, "rb") as f:
      if f.read(16) != MAGIC:
        raise ValueError("Invalid .lyra binary header.")
      stored = f.read(32)
      comp = f.read()

    if hashlib.sha256(comp).digest() != stored:
      raise RuntimeError("Corrupt .lyra binary (SHA-256 mismatch).")

    pay = zlib.decompress(comp)
    hlen = struct.unpack("<I", pay[:4])[0]
    hdr = json.loads(pay[4 : 4 + hlen].decode("utf-8"))
    tblob = pay[4 + hlen :]

    net = LyraNet(d_model=hdr["d_model"], ctx_len=hdr["ctx_len"])
    net.tok.vocab = {int(k): v for k, v in hdr["vocab"].items()}
    net.tok.inv = {v: int(k) for k, v in hdr["vocab"].items()}
    net.tok.merges = {(m[0], m[1]): m[2] for m in hdr["merges"]}
    net.vsize = len(net.tok.vocab)
    net.sha = stored.hex()[:16]

    for name, info in hdr["tensors"].items():
      r, c = info["shape"]
      o, l = info["off"], info["len"]
      fl = struct.unpack(f"<{r * c}f", tblob[o : o + l])
      net.params[name] = [
          [Value(fl[i * c + j]) for j in range(c)] for i in range(r)
      ]

    return net, hdr.get("mem", [])


if __name__ == "__main__":
  from mem import LambdaMem

  out_file = sys.argv[1] if len(sys.argv) > 1 else "lyra.lyra"
  corpus = (
      sys.argv[2]
      if len(sys.argv) > 2
      else (
          "Hello! I am Lyra, an independent AI built from scratch in pure Python. "
          "Aphex solves mathematics, Easoning verifies code and logic, "
          "Lambda manages enterprise memory graphs, and Media inspects files."
      )
  )
  mem = LambdaMem()
  net = LyraNet(d_model=16, ctx_len=16)
  print(net.train(corpus, epochs=4, max_lr=0.04))
  path, kb, sha = LyraPack.export(net, mem, out_file)
  print(f"Built {path} ({kb} KB) | SHA-256: {sha}")
  
