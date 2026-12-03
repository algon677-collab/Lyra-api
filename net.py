import hashlib
import json
import math
import random


class Value:

  def __init__(self, data, _ch=(), _op=""):
    self.data = float(data)
    self.grad = 0.0
    self._bwd = lambda: None
    self._prev = set(_ch)

  def __add__(self, o):
    o = o if isinstance(o, Value) else Value(o)
    out = Value(self.data + o.data, (self, o), "+")

    def _b():
      self.grad += out.grad
      o.grad += out.grad

    out._bwd = _b
    return out

  def __mul__(self, o):
    o = o if isinstance(o, Value) else Value(o)
    out = Value(self.data * o.data, (self, o), "*")

    def _b():
      self.grad += o.data * out.grad
      o.grad += self.data * out.grad

    out._bwd = _b
    return out

  def __pow__(self, p):
    out = Value(self.data**p, (self,), "**")

    def _b():
      self.grad += (p * (self.data ** (p - 1))) * out.grad

    out._bwd = _b
    return out

  def exp(self):
    t = math.exp(min(20.0, max(-20.0, self.data)))
    out = Value(t, (self,), "exp")

    def _b():
      self.grad += t * out.grad

    out._bwd = _b
    return out

  def log(self):
    x = max(1e-12, self.data)
    out = Value(math.log(x), (self,), "log")

    def _b():
      self.grad += (1.0 / x) * out.grad

    out._bwd = _b
    return out

  def silu(self):
    x = min(20.0, max(-20.0, self.data))
    s = 1.0 / (1.0 + math.exp(-x))
    out = Value(self.data * s, (self,), "silu")

    def _b():
      self.grad += (s * (1.0 + self.data * (1.0 - s))) * out.grad

    out._bwd = _b
    return out

  def __neg__(self):
    return self * -1.0

  def __sub__(self, o):
    return self + (-o)

  def __truediv__(self, o):
    return self * (o**-1)

  def __radd__(self, o):
    return self + o

  def __rmul__(self, o):
    return self * o

  def backward(self):
    topo, vis = [], set()

    def dfs(v):
      if v not in vis:
        vis.add(v)
        for c in v._prev:
          dfs(c)
        topo.append(v)

    dfs(self)
    self.grad = 1.0
    for n in reversed(topo):
      n._bwd()


class BPE:

  def __init__(self):
    self.vocab = {}
    self.inv = {}
    self.merges = {}

  def train(self, text, num_merges=48):
    chars = sorted(set(text))
    self.vocab = {i: c for i, c in enumerate(chars)}
    self.inv = {c: i for i, c in enumerate(chars)}
    self.merges = {}
    ids = [self.inv[c] for c in text]
    nxt = len(chars)
    for _ in range(num_merges):
      if len(ids) < 2:
        break
      pairs = {}
      for i in range(len(ids) - 1):
        p = (ids[i], ids[i + 1])
        pairs[p] = pairs.get(p, 0) + 1
      best = max(pairs, key=pairs.get)
      if pairs[best] < 2:
        break
      self.merges[best] = nxt
      ms = self.vocab[best[0]] + self.vocab[best[1]]
      self.vocab[nxt] = ms
      self.inv[ms] = nxt
      nids, i = [], 0
      while i < len(ids):
        if i < len(ids) - 1 and (ids[i], ids[i + 1]) == best:
          nids.append(nxt)
          i += 2
        else:
          nids.append(ids[i])
          i += 1
      ids = nids
      nxt += 1

  def encode(self, text):
    ids = [self.inv[c] for c in text if c in self.inv]
    for p, nid in self.merges.items():
      nids, i = [], 0
      while i < len(ids):
        if i < len(ids) - 1 and (ids[i], ids[i + 1]) == p:
          nids.append(nid)
          i += 2
        else:
          nids.append(ids[i])
          i += 1
      ids = nids
    return ids

  def decode(self, ids):
    return "".join(self.vocab.get(i, "") for i in ids)


class LyraNet:

  def __init__(self, d_model=16, ctx_len=16):
    self.d_model = d_model
    self.ctx_len = ctx_len
    self.tok = BPE()
    self.params = {}
    self.vsize = 0
    self.sha = "init"

  def _mat(self, r, c, sc=0.12):
    return [[Value(random.gauss(0, sc)) for _ in range(c)] for _ in range(r)]

  def build(self, vsize):
    self.vsize = vsize
    d, h = self.d_model, self.d_model * 2
    self.params = {
        "emb": self._mat(vsize, d),
        "rn1": [[Value(1.0) for _ in range(d)]],
        "rn2": [[Value(1.0) for _ in range(d)]],
        "rnf": [[Value(1.0) for _ in range(d)]],
        "Wq": self._mat(d, d),
        "Wk": self._mat(d, d),
        "Wv": self._mat(d, d),
        "Wo": self._mat(d, d),
        "Wg": self._mat(d, h),
        "Wu": self._mat(d, h),
        "Wd": self._mat(h, d),
        "hd": self._mat(d, vsize),
    }

  def _all_p(self):
    return [v for m in self.params.values() for r in m for v in r]

  def _rms(self, x, g):
    d = len(x)
    ms = sum((v * v for v in x), Value(0.0)) * (1.0 / d)
    ir = (ms + 1e-6) ** -0.5
    return [x[i] * ir * g[i] for i in range(d)]

  def _rope(self, x, pos):
    d, out = len(x), []
    for i in range(0, d, 2):
      ang = pos / (10000.0 ** (i / d))
      ca, sa = math.cos(ang), math.sin(ang)
      out.append(x[i] * ca - x[i + 1] * sa)
      out.append(x[i] * sa + x[i + 1] * ca)
    return out

  def _lin(self, x, W):
    return [
        sum((x[i] * W[i][j] for i in range(len(x))), Value(0.0))
        for j in range(len(W[0]))
    ]

  def _sm(self, logits):
    mx = max(v.data for v in logits)
    ex = [(v - mx).exp() for v in logits]
    s = sum(ex, Value(0.0))
    return [e / s for e in ex]

  def _fwd_seq(self, tids):
    d, sc = self.d_model, 1.0 / math.sqrt(self.d_model)
    xs = [[self.params["emb"][t][j] for j in range(d)] for t in tids]
    n1 = [self._rms(x, self.params["rn1"][0]) for x in xs]
    Q = [self._rope(self._lin(x, self.params["Wq"]), t) for t, x in enumerate(n1)]
    K = [self._rope(self._lin(x, self.params["Wk"]), t) for t, x in enumerate(n1)]
    V = [self._lin(x, self.params["Wv"]) for x in n1]

    ares = []
    for t in range(len(tids)):
      w = self._sm([
          sum((Q[t][j] * K[s][j] for j in range(d)), Value(0.0)) * sc
          for s in range(t + 1)
      ])
      ctx = [Value(0.0) for _ in range(d)]
      for s, wt in enumerate(w):
        for j in range(d):
          ctx[j] = ctx[j] + wt * V[s][j]
      pr = self._lin(ctx, self.params["Wo"])
      ares.append([xs[t][j] + pr[j] for j in range(d)])

    out = []
    for t in range(len(tids)):
      n2 = self._rms(ares[t], self.params["rn2"][0])
      g = [v.silu() for v in self._lin(n2, self.params["Wg"])]
      u = self._lin(n2, self.params["Wu"])
      dn = self._lin([g[k] * u[k] for k in range(len(g))], self.params["Wd"])
      r2 = [ares[t][j] + dn[j] for j in range(d)]
      out.append(self._lin(self._rms(r2, self.params["rnf"][0]), self.params["hd"]))
    return out

  def _step_kv(self, tid, pos, kv):
    d, sc = self.d_model, 1.0 / math.sqrt(self.d_model)
    x = [self.params["emb"][tid][j] for j in range(d)]
    n1 = self._rms(x, self.params["rn1"][0])
    q = self._rope(self._lin(n1, self.params["Wq"]), pos)
    k = self._rope(self._lin(n1, self.params["Wk"]), pos)
    v = self._lin(n1, self.params["Wv"])
    kv["K"].append(k)
    kv["V"].append(v)

    w = self._sm([
        sum((q[j] * ks[j] for j in range(d)), Value(0.0)) * sc
        for ks in kv["K"]
    ])
    ctx = [Value(0.0) for _ in range(d)]
    for s, wt in enumerate(w):
      vs = kv["V"][s]
      for j in range(d):
        ctx[j] = ctx[j] + wt * vs[j]
    pr = self._lin(ctx, self.params["Wo"])
    ar = [x[j] + pr[j] for j in range(d)]

    n2 = self._rms(ar, self.params["rn2"][0])
    g = [val.silu() for val in self._lin(n2, self.params["Wg"])]
    u = self._lin(n2, self.params["Wu"])
    dn = self._lin([g[i] * u[i] for i in range(len(g))], self.params["Wd"])
    r2 = [ar[j] + dn[j] for j in range(d)]
    return self._lin(self._rms(r2, self.params["rnf"][0]), self.params["hd"])

  def train(self, text, epochs=18, max_lr=0.03, wd=0.01):
    self.tok.train(text, num_merges=48)
    self.build(len(self.tok.vocab))
    tids = self.tok.encode(text)
    if len(tids) < 5:
      return "Corpus too short."
    ps = self._all_p()
    m, v = [0.0] * len(ps), [0.0] * len(ps)
    step, stride = 0, max(1, self.ctx_len // 2)
    last_loss = 0.0

    for ep in range(1, epochs + 1):
      lr = max_lr * 0.5 * (1.0 + math.cos(math.pi * (ep - 1) / epochs))
      tloss, wins = 0.0, 0
      for st in range(0, len(tids) - 2, stride):
        ch = tids[st : st + self.ctx_len + 1]
        if len(ch) < 3:
          continue
        for p in ps:
          p.grad = 0.0
        lgs = self._fwd_seq(ch[:-1])
        loss = Value(0.0)
        for i, tgt in enumerate(ch[1:]):
          loss = loss - self._sm(lgs[i])[tgt].log()
        loss = loss * (1.0 / len(ch[1:]))
        loss.backward()
        tloss += loss.data
        wins += 1
        step += 1
        for i, p in enumerate(ps):
          g = max(-1.0, min(1.0, p.grad))
          m[i] = 0.9 * m[i] + 0.1 * g
          v[i] = 0.999 * v[i] + 0.001 * g * g
          mh = m[i] / (1.0 - 0.9**step)
          vh = v[i] / (1.0 - 0.999**step)
          p.data -= lr * (mh / (math.sqrt(vh) + 1e-8) + wd * p.data)
      last_loss = tloss / max(1, wins)

    raw = json.dumps(
        {k: [[round(x.data, 5) for x in r] for r in mat] for k, mat in self.params.items()},
        sort_keys=True,
    )
    self.sha = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return f"Trained {len(ps)} params | Loss: {last_loss:.3f} | PPL: {math.exp(min(15.0, last_loss)):.2f}"

  def generate(
      self,
      prompt="",
      max_new=65,
      temp=0.72,
      top_p=0.9,
      min_p=0.05,
      rep_pen=1.15,
      seed=None,
  ):
    if not self.params or not self.vsize:
      return "Neural core uninitialized."
    rng = random.Random(seed) if seed is not None else random
    pids = self.tok.encode(prompt) if prompt else [0]
    if not pids:
      pids = [0]

    kv = {"K": [], "V": []}
    logits = None
    for pos, tid in enumerate(pids[-self.ctx_len :]):
      logits = self._step_kv(tid, pos, kv)

    gen = list(pids)
    cpos = len(kv["K"])
    for _ in range(max_new):
      if cpos >= self.ctx_len:
        kv = {"K": [], "V": []}
        for idx, tid in enumerate(gen[-self.ctx_len :]):
          logits = self._step_kv(tid, idx, kv)
        cpos = len(kv["K"])

      rec = set(gen[-16:])
      adj = [
          (
              (lv.data / rep_pen if lv.data > 0 else lv.data * rep_pen)
              if i in rec
              else lv.data
          )
          / max(0.05, temp)
          for i, lv in enumerate(logits)
      ]
      mx = max(adj)
      ex = [math.exp(x - mx) for x in adj]
      sm = sum(ex)
      probs = [e / sm for e in ex]
      thr = min_p * max(probs)
      ip = sorted(
          [(i, p if p >= thr else 0.0) for i, p in enumerate(probs)],
          key=lambda x: x[1],
          reverse=True,
      )

      cum, nids, nwts = 0.0, [], []
      for i, p in ip:
        if p <= 0.0:
          continue
        nids.append(i)
        nwts.append(p)
        cum += p
        if cum >= top_p:
          break
      nid = rng.choices(nids, weights=nwts, k=1)[0]
      gen.append(nid)
      logits = self._step_kv(nid, cpos, kv)
      cpos += 1

    return self.tok.decode(gen)
