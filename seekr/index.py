"""Inverted index with positional postings, BM25F ranking, phrase queries and a compact on-disk format."""
import json
import math
import re
import struct
import time
from collections import Counter, defaultdict

from .text import normalize, terms, tokens_with_offsets, TOKEN, STOPWORDS
from .stemmer import stem

MAGIC = b"SKR1"


# ---------- variable-length integer coding (LEB128) ----------

def encode_varints(nums):
    out = bytearray()
    for n in nums:
        while n >= 0x80:
            out.append((n & 0x7F) | 0x80)
            n >>= 7
        out.append(n)
    return bytes(out)


def decode_varints(buf):
    nums, n, shift = [], 0, 0
    for b in buf:
        n |= (b & 0x7F) << shift
        if b & 0x80:
            shift += 7
        else:
            nums.append(n); n = 0; shift = 0
    return nums


def levenshtein(a, b, limit=3):
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


# ---------- query parsing ----------

class Query:
    """A parsed query: OR of groups, each group = required terms, phrases, exclusions and title-only terms."""

    def __init__(self, text):
        self.text = text
        self.groups = []
        group = {"terms": [], "phrases": [], "exclude": [], "title": [], "raw": []}
        for m in re.finditer(r'(-?)(title:)?"([^"]*)"|(\S+)', text):
            if m.group(4) == "OR":
                if any(group[k] for k in ("terms", "phrases", "title")):
                    self.groups.append(group)
                group = {"terms": [], "phrases": [], "exclude": [], "title": [], "raw": []}
                continue
            neg = bool(m.group(1)) or (m.group(4) or "").startswith("-")
            in_title = bool(m.group(2)) or (m.group(4) or "").lstrip("-").startswith("title:")
            body = m.group(3) if m.group(3) is not None else m.group(4).lstrip("-")
            if body.startswith("title:"):
                body = body[6:]
            ts = terms(body)
            group["raw"] += [w for w in TOKEN.findall(normalize(body)) if w not in STOPWORDS]
            if not ts:
                continue
            if neg:
                group["exclude"] += ts
            elif m.group(3) is not None and len(ts) > 1:
                group["phrases"].append(ts)
            elif in_title:
                group["title"] += ts
            else:
                group["terms"] += ts
        if any(group[k] for k in ("terms", "phrases", "title")):
            self.groups.append(group)

    def positive_terms(self):
        out = []
        for g in self.groups:
            out += g["terms"] + g["title"] + [t for p in g["phrases"] for t in p]
        return list(dict.fromkeys(out))


# ---------- the index ----------

class Index:
    def __init__(self):
        self.docs = []              # {"title", "path", "text"}
        self.body_len = []
        self.title_len = []
        self.postings = {}          # term -> encoded bytes (body field, positional)
        self.title_postings = {}    # term -> {doc: tf}
        self.surface = Counter()    # unstemmed words, for spelling suggestions
        self._cache = {}
        self._building = defaultdict(list)  # term -> [(doc, [positions])]

    # building
    def add(self, title, text, path=""):
        doc = len(self.docs)
        self.docs.append({"title": title, "path": path, "text": text})
        positions = defaultdict(list)
        n = 0
        for i, (t, _, _) in enumerate(tokens_with_offsets(text)):
            positions[t].append(i)
            n += 1
        self.body_len.append(n)
        for t, ps in positions.items():
            self._building[t].append((doc, ps))
        tt = Counter(terms(title))
        self.title_len.append(sum(tt.values()))
        for t, c in tt.items():
            self.title_postings.setdefault(t, {})[doc] = c
        for w in TOKEN.findall(normalize(title + " " + text)):
            if w not in STOPWORDS and w.isalpha() and 2 < len(w) < 25:
                self.surface[w] += 1
        return doc

    def finish(self):
        """Encode postings: doc gaps, term frequency and position gaps, all as varints."""
        for t, plist in self._building.items():
            nums, last = [len(plist)], 0
            for doc, ps in plist:
                nums += [doc - last, len(ps)]
                last = doc
                prev = 0
                for p in ps:
                    nums.append(p - prev); prev = p
            self.postings[t] = encode_varints(nums)
        self._building.clear()
        self._cache.clear()
        self.avg_body = sum(self.body_len) / max(1, len(self.body_len))
        self.avg_title = sum(self.title_len) / max(1, len(self.title_len))
        return self

    def postings_for(self, term):
        """Decoded postings: {doc: [positions]}."""
        if term in self._cache:
            return self._cache[term]
        raw = self.postings.get(term)
        out = {}
        if raw:
            nums = decode_varints(raw)
            k, doc = 1, 0
            for _ in range(nums[0]):
                doc += nums[k]; tf = nums[k + 1]; k += 2
                ps, p = [], 0
                for g in nums[k:k + tf]:
                    p += g; ps.append(p)
                k += tf
                out[doc] = ps
        if len(self._cache) > 5000:
            self._cache.clear()
        self._cache[term] = out
        return out

    # persistence
    def save(self, path):
        blob = bytearray()
        vocab = {}
        for t, enc in self.postings.items():
            vocab[t] = [len(blob), len(enc)]
            blob += enc
        header = json.dumps({
            "docs": self.docs, "body_len": self.body_len, "title_len": self.title_len, "vocab": vocab,
            "title_postings": {t: {str(d): c for d, c in m.items()} for t, m in self.title_postings.items()},
            "surface": dict(self.surface.most_common(50000)),
        }, separators=(",", ":")).encode()
        with open(path, "wb") as f:
            f.write(MAGIC + struct.pack("<Q", len(header)) + header + bytes(blob))

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            data = f.read()
        if data[:4] != MAGIC:
            raise ValueError("not a seekr index file")
        (hlen,) = struct.unpack("<Q", data[4:12])
        h = json.loads(data[12:12 + hlen])
        blob = data[12 + hlen:]
        idx = cls()
        idx.docs, idx.body_len, idx.title_len = h["docs"], h["body_len"], h["title_len"]
        idx.postings = {t: blob[o:o + n] for t, (o, n) in h["vocab"].items()}
        idx.title_postings = {t: {int(d): c for d, c in m.items()} for t, m in h["title_postings"].items()}
        idx.surface = Counter(h["surface"])
        return idx.finish()

    # searching
    def idf(self, df):
        N = len(self.docs)
        return math.log(1 + (N - df + 0.5) / (df + 0.5))

    def _bm25(self, tf, length, avg, k1=1.2, b=0.75):
        return tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / avg))

    @staticmethod
    def _phrase_match(lists):
        """True if the position lists contain consecutive positions p, p+1, p+2, ..."""
        first = set(lists[0])
        for p in first:
            if all((p + i) in set(lists[i]) for i in range(1, len(lists))):
                return True
        return False

    def _group_docs(self, g):
        sets = []
        for t in g["terms"]:
            sets.append(set(self.postings_for(t)) | set(self.title_postings.get(t, {})))
        for t in g["title"]:
            sets.append(set(self.title_postings.get(t, {})))
        for ph in g["phrases"]:
            plists = [self.postings_for(t) for t in ph]
            common = set.intersection(*(set(p) for p in plists)) if plists else set()
            sets.append({d for d in common if self._phrase_match([p[d] for p in plists])})
        if not sets:
            return set()
        docs = set.intersection(*sets)
        for t in g["exclude"]:
            docs -= set(self.postings_for(t)) | set(self.title_postings.get(t, {}))
        return docs

    def score(self, doc, qterms, title_boost=2.5):
        s = 0.0
        for t in qterms:
            body = self.postings_for(t)
            title = self.title_postings.get(t, {})
            df = len(set(body) | set(title))
            if not df:
                continue
            w = self.idf(df)
            if doc in body:
                s += w * self._bm25(len(body[doc]), self.body_len[doc], self.avg_body)
            if doc in title:
                s += title_boost * w * self._bm25(title[doc], self.title_len[doc], self.avg_title or 1)
        return s

    def search(self, text, k=10):
        t0 = time.perf_counter()
        q = Query(text)
        qterms = q.positive_terms()
        docs, partial = set(), False
        for g in q.groups:
            docs |= self._group_docs(g)
        if not docs and qterms:
            # Nothing matches every term: fall back to documents matching any term, ranked by score.
            partial = True
            for t in qterms:
                docs |= set(self.postings_for(t)) | set(self.title_postings.get(t, {}))
            for g in q.groups:
                for t in g["exclude"]:
                    docs -= set(self.postings_for(t))
        ranked = sorted(((self.score(d, qterms), d) for d in docs), key=lambda x: (-x[0], x[1]))
        results = [{"doc": d, "score": round(s, 4), "title": self.docs[d]["title"], "path": self.docs[d]["path"],
                    "snippet": self.snippet(d, qterms)} for s, d in ranked[:k]]
        return {"query": text, "total": len(docs), "partial": partial, "results": results,
                "suggestion": self.suggest(q), "ms": round((time.perf_counter() - t0) * 1000, 2)}

    def snippet(self, doc, qterms, width=28):
        text = self.docs[doc]["text"]
        toks = list(tokens_with_offsets(text))
        if not toks:
            return text[:200]
        wanted = set(qterms)
        hits = [i for i, (t, _, _) in enumerate(toks) if t in wanted]
        if not hits:
            return text[:200].strip() + ("…" if len(text) > 200 else "")
        best, best_i = -1, hits[0]
        for i in hits:  # window starting at each hit; prefer windows covering more distinct terms
            covered = {toks[j][0] for j in range(i, min(len(toks), i + width)) if toks[j][0] in wanted}
            if len(covered) > best:
                best, best_i = len(covered), i
        start_tok = max(0, best_i - 4)
        end_tok = min(len(toks) - 1, start_tok + width)
        norm = normalize(text)
        a, b = toks[start_tok][1], toks[end_tok][2]
        out, pos = [], a
        for t, s, e in toks[start_tok:end_tok + 1]:
            if t in wanted:
                out.append(text[pos:s] if len(norm) == len(text) else norm[pos:s])
                out.append("[[" + (text[s:e] if len(norm) == len(text) else norm[s:e]) + "]]")
                pos = e
        out.append(text[pos:b] if len(norm) == len(text) else norm[pos:b])
        return ("…" if a > 0 else "") + "".join(out).replace("\n", " ").strip() + ("…" if b < len(text) else "")

    def suggest(self, q):
        """'Did you mean' for words that are rare or missing, using edit distance over the vocabulary."""
        changed, words = False, []
        for g in q.groups:
            for w in g["raw"]:
                if self.surface.get(w, 0) >= 2 or not w.isalpha() or len(w) < 4:
                    words.append(w); continue
                best, bestd = None, 3
                for cand, freq in self.surface.items():
                    if cand[0] != w[0] or abs(len(cand) - len(w)) > 2 or freq < 3:
                        continue
                    d = levenshtein(w, cand, 2)
                    if d < bestd or (d == bestd and best and freq > self.surface[best]):
                        best, bestd = cand, d
                if best and best != w and stem(best) in self.postings:
                    words.append(best); changed = True
                else:
                    words.append(w)
        return " ".join(words) if changed else None
