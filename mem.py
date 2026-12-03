from collections import Counter, OrderedDict, defaultdict, deque
import datetime
import hashlib
import json
import math
import os
import re
import sqlite3
import threading

SCHEMA_VER = 6
CLEARANCE = {"public": 1, "internal": 2, "confidential": 3, "restricted": 4}


class LambdaMem:

  def __init__(self, db="lambda.db", cache_cap=256):
    self.db = db
    self.lock = threading.RLock()
    self.conn = sqlite3.connect(db, check_same_thread=False)
    self.conn.execute("PRAGMA journal_mode=WAL;")
    self.conn.execute("PRAGMA synchronous=NORMAL;")
    self.conn.execute("PRAGMA foreign_keys=ON;")

    self.tenant = "default_org"
    self.clearance = "confidential"
    self.scope = "global"
    self.auto_redact = True
    self.vec_dim = 64

    self.working = deque(maxlen=15)
    self.cache = OrderedDict()
    self.cache_cap = cache_cap
    self.last_id = None

    self.stop = {
        "the", "is", "a", "an", "and", "or", "of", "to", "in", "on", "for",
        "with", "what", "who", "how", "why", "when", "where", "tell", "me",
        "about", "define", "explain", "can", "you", "it", "this", "that",
        "are", "was", "were", "from", "by", "as", "at", "be", "which", "does",
    }
    self._init_db()

  def _init_db(self):
    with self.lock:
      c = self.conn.cursor()
      c.execute(
          "CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)"
      )
      c.execute(
          "INSERT OR IGNORE INTO meta (k, v) VALUES ('schema_ver', ?)",
          (str(SCHEMA_VER),),
      )
      c.execute("""
          CREATE TABLE IF NOT EXISTS nodes (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              tenant TEXT NOT NULL DEFAULT 'default_org',
              ns TEXT NOT NULL DEFAULT 'general',
              clr INTEGER NOT NULL DEFAULT 2,
              topic TEXT NOT NULL,
              content TEXT NOT NULL,
              chash TEXT NOT NULL,
              dlen INTEGER DEFAULT 1,
              vec TEXT NOT NULL,
              stab REAL DEFAULT 24.0,
              pr REAL DEFAULT 1.0,
              recalls INTEGER DEFAULT 1,
              created TEXT NOT NULL,
              last_rec TEXT NOT NULL,
              UNIQUE(tenant, ns, topic)
          )
      """)
      c.execute("""
          CREATE TABLE IF NOT EXISTS triples (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              nid INTEGER NOT NULL,
              tenant TEXT NOT NULL,
              ns TEXT NOT NULL,
              subj TEXT NOT NULL,
              pred TEXT NOT NULL,
              obj TEXT NOT NULL,
              v_from TEXT NOT NULL,
              v_until TEXT DEFAULT NULL,
              FOREIGN KEY (nid) REFERENCES nodes(id) ON DELETE CASCADE
          )
      """)
      c.execute("""
          CREATE TABLE IF NOT EXISTS audit (
              seq INTEGER PRIMARY KEY AUTOINCREMENT,
              ts TEXT NOT NULL,
              tenant TEXT NOT NULL,
              act TEXT NOT NULL,
              topic TEXT NOT NULL,
              det TEXT NOT NULL,
              prev_h TEXT NOT NULL,
              ent_h TEXT NOT NULL
          )
      """)
      c.execute("""
          CREATE TABLE IF NOT EXISTS edges (
              src INTEGER NOT NULL,
              dst INTEGER NOT NULL,
              w REAL DEFAULT 1.0,
              rel TEXT DEFAULT 'concept_bridge',
              PRIMARY KEY (src, dst),
              FOREIGN KEY (src) REFERENCES nodes(id) ON DELETE CASCADE,
              FOREIGN KEY (dst) REFERENCES nodes(id) ON DELETE CASCADE
          )
      """)
      c.execute("""
          CREATE TABLE IF NOT EXISTS inv_idx (
              tok TEXT NOT NULL,
              nid INTEGER NOT NULL,
              tf INTEGER NOT NULL,
              PRIMARY KEY (tok, nid),
              FOREIGN KEY (nid) REFERENCES nodes(id) ON DELETE CASCADE
          )
      """)
      c.execute("CREATE INDEX IF NOT EXISTS idx_tok ON inv_idx(tok);")
      c.execute("CREATE INDEX IF NOT EXISTS idx_tns ON nodes(tenant, ns);")
      c.execute("""
          CREATE TABLE IF NOT EXISTS episodes (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              ts TEXT NOT NULL,
              tenant TEXT NOT NULL,
              ns TEXT NOT NULL,
              etype TEXT NOT NULL,
              payload TEXT NOT NULL,
              nid INTEGER
          )
      """)
      self.conn.commit()

  def redact(self, text):
    if not self.auto_redact:
      return text, 0
    cnt = 0
    pats = [
        (r"\b(sk-[a-zA-Z0-9_-]{16,}|ghp_[a-zA-Z0-9]{20,}|AKIA[0-9A-Z]{16})\b", "[REDACTED_KEY]"),
        (r"(?i)(password|passwd|secret|token)\s*[:=]\s*['\"]?([^\s'\"]+)['\"]?", r"\1=[REDACTED]"),
        (r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b", "[REDACTED_EMAIL]"),
    ]
    out = text
    for p, r in pats:
      out, n = re.subn(p, r, out)
      cnt += n
    return out, cnt

  def _audit(self, cur, act, topic, det):
    ts = datetime.datetime.now().isoformat()
    cur.execute("SELECT ent_h FROM audit ORDER BY seq DESC LIMIT 1")
    row = cur.fetchone()
    prev_h = row[0] if row else "0" * 64
    raw = f"{ts}|{self.tenant}|{act}|{topic}|{det}|{prev_h}"
    ent_h = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    cur.execute(
        "INSERT INTO audit (ts, tenant, act, topic, det, prev_h, ent_h) VALUES"
        " (?, ?, ?, ?, ?, ?, ?)",
        (ts, self.tenant, act, topic, det, prev_h, ent_h),
    )

  def verify_audit(self):
    with self.lock:
      c = self.conn.cursor()
      c.execute(
          "SELECT seq, ts, tenant, act, topic, det, prev_h, ent_h FROM audit"
          " ORDER BY seq ASC"
      )
      rows = c.fetchall()
    if not rows:
      return True, "Audit chain empty (0 blocks)."
    exp = "0" * 64
    for seq, ts, t, act, top, det, ph, eh in rows:
      if ph != exp:
        return False, f"CHAIN BROKEN at block #{seq}."
      calc = hashlib.sha256(
          f"{ts}|{t}|{act}|{top}|{det}|{ph}".encode("utf-8")
      ).hexdigest()
      if calc != eh:
        return False, f"TAMPER DETECTED at block #{seq}."
      exp = eh
    return True, f"VERIFIED: {len(rows)} blocks intact."

  def _cput(self, nid, data):
    if nid in self.cache:
      self.cache.move_to_end(nid)
    self.cache[nid] = data
    if len(self.cache) > self.cache_cap:
      self.cache.popitem(last=False)

  def _cget(self, nid):
    if nid in self.cache:
      self.cache.move_to_end(nid)
      return self.cache[nid]
    return None

  def tokenize(self, text):
    return [
        w
        for w in re.findall(r"\b[a-zA-Z0-9_]{2,}\b", text.lower())
        if w not in self.stop
    ]

  def embed(self, text):
    clean = re.sub(r"[^a-z0-9\s]", "", text.lower())
    pad = f"  {clean}  "
    vec = [0.0] * self.vec_dim
    for i in range(len(pad) - 2):
      d = hashlib.blake2b(pad[i : i + 3].encode("utf-8"), digest_size=4).digest()
      vec[int.from_bytes(d, "little") % self.vec_dim] += 1.0
    norm = math.sqrt(sum(x * x for x in vec))
    return [round(x / norm, 5) for x in vec] if norm > 0 else vec

  def _triples(self, subj_def, text):
    out = []
    pats = [
        r"^(?P<s>.+?)\s+(?P<p>is a|is an|is the|is|are|was|were)\s+(?P<o>.+)$",
        r"^(?P<s>.+?)\s+(?P<p>has|have|contains|uses|creates|powers|orbits|causes)\s+(?P<o>.+)$",
        r"^(?P<s>.+?)\s+(?P<p>located in|part of|built from|powered by)\s+(?P<o>.+)$",
    ]
    for s in re.split(r"[.;\n]+", text):
      sc = s.strip()
      if len(sc.split()) < 3:
        continue
      hit = False
      for pat in pats:
        m = re.match(pat, sc, re.IGNORECASE)
        if m:
          sb = m.group("s").strip().lower()
          pr = m.group("p").strip().lower()
          ob = m.group("o").strip().lower()
          if sb in ("it", "this", "that", "they"):
            sb = subj_def.lower()
          out.append((sb[:60], pr[:30], ob[:100]))
          hit = True
          break
      if not hit and len(sc.split()) <= 12:
        out.append((subj_def.lower(), "described_as", sc.lower()))
    return out

  def retention(self, iso_ts, stab):
    try:
      hrs = max(
          0.0,
          (
              datetime.datetime.now() - datetime.datetime.fromisoformat(iso_ts)
          ).total_seconds()
          / 3600.0,
      )
      return math.exp(-hrs / max(stab, 1.0))
    except Exception:
      return 1.0

  def encode(self, topic, content, ns=None, clr="internal"):
    with self.lock:
      use_ns = (
          ns or ("general" if self.scope == "global" else self.scope)
      ).lower().strip()
      clr_v = CLEARANCE.get(clr.lower(), 2)
      clean_c, masked = self.redact(content.strip())
      chash = hashlib.sha256(clean_c.encode("utf-8")).hexdigest()[:16]
      now = datetime.datetime.now().isoformat()
      ctop = topic.lower().strip()

      toks = self.tokenize(f"{ctop} {ctop} {clean_c}")
      tf = Counter(toks)
      dlen = max(1, len(toks))
      vec = self.embed(f"{ctop} {clean_c}")

      cur = self.conn.cursor()
      cur.execute(
          """
          INSERT INTO nodes (tenant, ns, clr, topic, content, chash, dlen, vec, stab, recalls, created, last_rec)
          VALUES (?, ?, ?, ?, ?, ?, ?, ?, 24.0, 1, ?, ?)
          ON CONFLICT(tenant, ns, topic) DO UPDATE SET
              clr=excluded.clr, content=excluded.content, chash=excluded.chash,
              dlen=excluded.dlen, vec=excluded.vec, stab=nodes.stab*1.4,
              recalls=nodes.recalls+1, last_rec=excluded.last_rec
      """,
          (
              self.tenant,
              use_ns,
              clr_v,
              ctop,
              clean_c,
              chash,
              dlen,
              json.dumps(vec),
              now,
              now,
          ),
      )
      cur.execute(
          "SELECT id FROM nodes WHERE tenant=? AND ns=? AND topic=?",
          (self.tenant, use_ns, ctop),
      )
      nid = cur.fetchone()[0]

      conflicts = 0
      for sb, pr, ob in self._triples(ctop, clean_c):
        cur.execute(
            "SELECT id, obj FROM triples WHERE tenant=? AND ns=? AND subj=? AND"
            " pred=? AND v_until IS NULL AND obj!=?",
            (self.tenant, use_ns, sb, pr, ob),
        )
        for oid, old_o in cur.fetchall():
          conflicts += 1
          cur.execute("UPDATE triples SET v_until=? WHERE id=?", (now, oid))
          self._audit(cur, "SUPERSEDE", ctop, f"{sb} {pr}: '{old_o}'->'{ob}'")
        cur.execute(
            "INSERT INTO triples (nid, tenant, ns, subj, pred, obj, v_from)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (nid, self.tenant, use_ns, sb, pr, ob, now),
        )

      cur.execute("DELETE FROM inv_idx WHERE nid=?", (nid,))
      for t, f in tf.items():
        cur.execute(
            "INSERT INTO inv_idx (tok, nid, tf) VALUES (?, ?, ?)", (t, nid, f)
        )

      if tf:
        ph = ",".join("?" for _ in tf)
        cur.execute(
            f"SELECT i.nid, COUNT(i.tok) FROM inv_idx i JOIN nodes n ON"
            f" i.nid=n.id WHERE i.tok IN ({ph}) AND i.nid!=? AND n.tenant=?"
            " GROUP BY i.nid HAVING COUNT(i.tok)>=2",
            (*tf.keys(), nid, self.tenant),
        )
        for oid, sh in cur.fetchall():
          w = round(min(5.0, sh * 0.65), 2)
          for s, d in ((nid, oid), (oid, nid)):
            cur.execute(
                "INSERT INTO edges (src, dst, w, rel) VALUES (?, ?, ?,"
                " 'concept_bridge') ON CONFLICT(src, dst) DO UPDATE SET"
                " w=MAX(w, excluded.w)",
                (s, d, w),
            )

      self._audit(
          cur,
          "ENCODE",
          ctop,
          f"ns={use_ns}|clr={clr}|sha={chash}|masked={masked}",
      )
      self._cput(nid, {"vec": vec})
      self.last_id = nid
      self.working.append(
          {"ts": now, "ns": use_ns, "act": "ENCODE", "top": ctop}
      )
      cur.execute(
          "INSERT INTO episodes (ts, tenant, ns, etype, payload, nid) VALUES"
          " (?, ?, ?, 'ENCODE', ?, ?)",
          (now, self.tenant, use_ns, f"{ctop}: {clean_c[:90]}", nid),
      )
      self.conn.commit()
      return nid, use_ns, masked, conflicts

  def recall(self, query, ns=None, hops=2, decay=0.65):
    with self.lock:
      nsf = ns or (None if self.scope == "global" else self.scope)
      mclr = CLEARANCE.get(self.clearance.lower(), 2)
      qtoks = self.tokenize(query)
      if not qtoks:
        return None

      cur = self.conn.cursor()
      if nsf:
        cur.execute(
            "SELECT COUNT(*), AVG(dlen) FROM nodes WHERE tenant=? AND ns=? AND"
            " clr<=?",
            (self.tenant, nsf, mclr),
        )
      else:
        cur.execute(
            "SELECT COUNT(*), AVG(dlen) FROM nodes WHERE tenant=? AND clr<=?",
            (self.tenant, mclr),
        )
      tot, avg_dl = cur.fetchone()
      if not tot:
        return None
      avg_dl = avg_dl or 1.0

      k1, b = 1.5, 0.75
      bm25 = defaultdict(float)
      uq = list(set(qtoks))
      ph = ",".join("?" for _ in uq)
      if nsf:
        cur.execute(
            f"SELECT i.tok, i.nid, i.tf, n.dlen FROM inv_idx i JOIN nodes n ON"
            f" i.nid=n.id WHERE i.tok IN ({ph}) AND n.tenant=? AND n.ns=? AND"
            " n.clr<=?",
            (*uq, self.tenant, nsf, mclr),
        )
      else:
        cur.execute(
            f"SELECT i.tok, i.nid, i.tf, n.dlen FROM inv_idx i JOIN nodes n ON"
            f" i.nid=n.id WHERE i.tok IN ({ph}) AND n.tenant=? AND n.clr<=?",
            (*uq, self.tenant, mclr),
        )
      hits = cur.fetchall()
      df = Counter(t for t, _, _, _ in hits)
      for tok, nid, tf, dl in hits:
        idf = math.log(1.0 + (tot - df[tok] + 0.5) / (df[tok] + 0.5))
        bm25[nid] += idf * (
            (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * (dl / avg_dl)))
        )

      qvec = self.embed(query)
      vsc = {}
      if nsf:
        cur.execute(
            "SELECT id, topic, vec FROM nodes WHERE tenant=? AND ns=? AND clr<=?",
            (self.tenant, nsf, mclr),
        )
      else:
        cur.execute(
            "SELECT id, topic, vec FROM nodes WHERE tenant=? AND clr<=?",
            (self.tenant, mclr),
        )
      for nid, top, vj in cur.fetchall():
        c_ent = self._cget(nid)
        dvec = c_ent["vec"] if c_ent else json.loads(vj)
        sim = sum(a * b for a, b in zip(qvec, dvec))
        if top in query.lower():
          sim += 0.45
        if sim > 0.25:
          vsc[nid] = sim

      br = [n for n, _ in sorted(bm25.items(), key=lambda x: x[1], reverse=True)]
      vr = [n for n, _ in sorted(vsc.items(), key=lambda x: x[1], reverse=True)]
      cands = set(br) | set(vr)
      if not cands:
        return None

      act = defaultdict(float)
      for nid in cands:
        rb = 1.0 / (60.0 + br.index(nid) + 1) if nid in bm25 else 0.0
        rv = 1.0 / (60.0 + vr.index(nid) + 1) if nid in vsc else 0.0
        cur.execute("SELECT stab, pr, last_rec FROM nodes WHERE id=?", (nid,))
        st, pr, lr = cur.fetchone()
        ret = self.retention(lr, st)
        act[nid] = (rb + rv) * 45.0 * (0.75 + 0.25 * ret) * (0.85 + 0.15 * pr)

      front = dict(act)
      paths = {}
      for _ in range(hops):
        nxt = defaultdict(float)
        for sid, eng in front.items():
          if eng < 0.35:
            continue
          cur.execute(
              "SELECT g.dst, g.w, g.rel FROM edges g JOIN nodes n ON g.dst=n.id"
              " WHERE g.src=? AND n.tenant=? AND n.clr<=?",
              (sid, self.tenant, mclr),
          )
          for tid, w, rel in cur.fetchall():
            p = eng * decay * min(1.0, w / 2.5)
            if p > 0.2:
              nxt[tid] += p
              act[tid] += p
              if tid not in paths:
                cur.execute("SELECT topic FROM nodes WHERE id=?", (sid,))
                paths[tid] = f"via '{cur.fetchone()[0]}' ({rel})"
        front = nxt

      ranked = sorted(act.items(), key=lambda x: x[1], reverse=True)
      top_id, top_e = ranked[0]
      if top_id not in bm25 and vsc.get(top_id, 0) < 0.48:
        return None

      cur.execute(
          "SELECT ns, clr, topic, content, chash, stab, pr, last_rec FROM nodes"
          " WHERE id=?",
          (top_id,),
      )
      ns_o, clr_n, topic, content, chash, stab, pr, lr = cur.fetchone()
      clr_name = [k for k, v in CLEARANCE.items() if v == clr_n][0]
      ret = self.retention(lr, stab)

      cur.execute(
          "SELECT subj, pred, obj FROM triples WHERE nid=? AND v_until IS NULL"
          " LIMIT 4",
          (top_id,),
      )
      triples = [f"({s} -> {p} -> {o})" for s, p, o in cur.fetchall()]

      bridges = []
      for nid, eng in ranked[1:4]:
        if eng >= 0.35:
          cur.execute("SELECT ns, topic, content FROM nodes WHERE id=?", (nid,))
          bns, btop, bcon = cur.fetchone()
          bridges.append({
              "ns": bns,
              "topic": btop,
              "energy": round(eng, 2),
              "path": paths.get(nid, "co-activated"),
              "snippet": bcon[:85],
          })

      now = datetime.datetime.now().isoformat()
      cur.execute(
          "UPDATE nodes SET stab=?, recalls=recalls+1, last_rec=? WHERE id=?",
          (round(min(8760.0, stab * 1.35), 2), now, top_id),
      )
      self._audit(cur, "RECALL", topic, f"ns={ns_o}|q={query[:40]}")
      self.conn.commit()
      return {
          "ns": ns_o,
          "clr": clr_name.upper(),
          "topic": topic,
          "content": content,
          "sha": chash,
          "energy": round(top_e, 3),
          "pr": pr,
          "ret": f"{round(ret * 100, 1)}%",
          "triples": triples,
          "bridges": bridges,
      }

  def export_public_nodes(self):
    with self.lock:
      c = self.conn.cursor()
      c.execute("SELECT ns, topic, content FROM nodes WHERE clr <= 2")
      return [{"ns": r[0], "topic": r[1], "content": r[2]} for r in c.fetchall()]

  def inspect(self):
    with self.lock:
      c = self.conn.cursor()
      c.execute("SELECT COUNT(*) FROM nodes WHERE tenant=?", (self.tenant,))
      nc = c.fetchone()[0]
      c.execute("SELECT COUNT(*) FROM audit")
      ac = c.fetchone()[0]
    ok, msg = self.verify_audit()
    return (
        f"Lambda Enterprise Memory (Schema v{SCHEMA_VER})\n"
        f"• Tenant: {self.tenant} | Clearance: {self.clearance.upper()} | Nodes: {nc}\n"
        f"• Audit Chain ({ac} blocks): {msg}"
    )
