"""From a question to the ten best pieces.

  1. Words.    BM25F: rare words count more, long pieces count less, a word in the title counts extra.
  2. Meaning.  The pieces whose meaning is closest to the question's.
  3. Fusion.   The two lists are joined by place, not by score: being high in both wins.
  4. Sense.    Words standing close together, newer things, fewer copies of the same thing.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import meaning
from index import Reader
from text import STOP, WORD, LooksLike, read_glossary, stem, words

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"

K1, B_TEXT, B_TITLE, TITLE = 1.2, 0.6, 0.3, 2.5         # BM25F: how fast repeats stop helping, length, title weight
RRF, MEANING = 30, 0.6                                  # fusion: how much the very top counts, and the weight of meaning
NEAR, NEAR_WEIGHT, NEAR_MOST = 0.4, 0.4, 5              # words of similar meaning: how close, how much they count, how many
HINT = 1.15                                             # "in the video ..." pushes videos up a little
HINTS = {"video": {"video", "say", "said", "clip", "record", "minut", "moment"}, "git": {"commit", "push"}, "chat": {"chat", "told", "talk", "discuss", "ask"}}
SAME_PROJECT, INTRO = 0.3, 0.3                          # how much it helps to be from the project the question is about
KINDS = {"code", "doc", "git", "video", "chat", "note"}


@dataclass
class Query:
    text: str
    words: list = field(default_factory=list)           # [[(word, weight), ...], ...]  one list per word you typed
    phrases: list = field(default_factory=list)
    without: list = field(default_factory=list)
    kinds: set = field(default_factory=set)
    projects: list = field(default_factory=list)
    since: float = 0
    until: float = 0
    unknown: dict = field(default_factory=dict)         # words not in the memory -> what was used instead


@dataclass
class Hit:
    id: str
    score: float
    key: str
    project: str
    kind: str
    title: str
    line: int
    when: float
    text: str
    link: str
    marks: set                                          # words to highlight
    snippet: str = ""
    snippet_line: int = 0


def day(s, now=None):
    """yesterday, today, 7d, 2w, monday, 2026-12-20 -> a moment in time."""
    now = now or datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    s = s.lower()
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if s in ("today", "yesterday"):
        return (midnight - timedelta(days=s == "yesterday")).timestamp()
    if m := re.fullmatch(r"(\d+)([dwhm])", s):
        return (now - timedelta(hours=int(m[1]) * {"h": 1, "d": 24, "w": 168, "m": 720}[m[2]])).timestamp()
    for i, n in enumerate(names):
        if len(s) > 2 and n.startswith(s):
            return (midnight - timedelta(days=(now.weekday() - i) % 7)).timestamp()
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return 0


class Memory:
    def __init__(self, folder: Path = DATA, use_meaning=True):
        self.reader = Reader(folder)
        self.model = meaning.load() if use_meaning else None
        self.near = None
        self._totals()

    def refresh(self):
        if self.reader.fresh():
            self._totals()
            self.near = None

    def _totals(self):
        self.segments = self.reader.segments
        self.count = sum(sum(s.alive) for s in self.segments)
        a = b = 0
        for s in self.segments:
            if all(s.alive):
                a, b = a + sum(s.title_len), b + sum(s.text_len)
            else:
                a += sum(n for n, ok in zip(s.title_len, s.alive) if ok)
                b += sum(n for n, ok in zip(s.text_len, s.alive) if ok)
        self.avg_title, self.avg_text = max(1, a / max(1, self.count)), max(1, b / max(1, self.count))
        self.names = sorted({s_.split("/")[0] for s_ in self.reader.manifest["src"]})
        self.glossary = {**read_glossary(HERE.parent / "video-transcriber" / "glossary.txt"), **read_glossary(HERE / "glossary.txt")}
        self.matrix = self.vocab = self.intros = None

    # ---------- understanding the question ----------
    def _known(self, w):
        for s in self.segments:
            p = s.postings(w)
            if p:
                return True
        return False

    def understand(self, text, typing=False) -> Query:
        q = Query(text)

        def take(m):
            name, val = m[1].lower(), m[2]
            if name in ("in", "project"):
                q.projects.append(val.lower())
            elif name == "kind":
                q.kinds |= {k for k in KINDS if k.startswith(val.lower().rstrip("s"))}
            elif name in ("since", "after"):
                q.since = day(val)
            elif name in ("until", "before"):
                q.until = day(val)
            return " "
        text = re.sub(r"\b(in|project|kind|since|after|until|before):(\S+)", take, text)
        q.phrases = [p.strip().lower() for p in re.findall(r'"([^"]{2,})"', text)]
        q.without = [stem(w.lower()) for w in re.findall(r"(?:^|\s)-(\w{2,})", text)]
        text = re.sub(r"(?:^|\s)-\w{2,}", " ", text).replace('"', " ")
        q.text = " ".join(text.split())
        low = q.text.lower()

        raw = [m.group() for m in WORD.finditer(q.text)]
        useful = [w for w in raw if w.lower() not in STOP] or raw
        for i, w in enumerate(useful):
            base = stem(w.lower())
            choices = {base: 1.0}
            if not w.islower():
                for part in words(w)[1:]:
                    choices.setdefault(part, 0.5)
            last = typing and i == len(useful) - 1 and not text.endswith(" ")
            if last and len(base) > 1:                              # still typing this word
                for s in self.segments:
                    for t in s.starting_with(w.lower())[:6]:
                        choices.setdefault(t, 0.6)
            known = any(self._known(c) for c in choices)
            everyday = not known and self.model and self.model.tok.common(w.lower())
            if not known and not everyday and w.lower() not in self.glossary:       # a name, so probably misheard or mistyped
                if self.near is None:
                    self.near = LooksLike({t for s in self.segments for t in s.terms})
                like = self.near.find(base)
                if like:
                    q.unknown[w] = [t for t, _ in like]
                    choices.update(like)
            if not last:
                for t, sim in self._neighbours(w.lower() if everyday else base, NEAR - 0.12 * bool(everyday)):
                    choices.setdefault(t, NEAR_WEIGHT * sim * (1 + bool(everyday)))
            q.words.append(list(choices.items()))
        for a, b in zip(raw, raw[1:]):                              # "raft kv" -> raftkv, "wake word" -> wakeword
            both = stem((a + b).lower())
            if self._known(both):
                q.words.append([(both, 0.8)])
        for heard, meant in self.glossary.items():                  # your own list of misheard words
            if re.search(rf"\b{re.escape(heard)}\b", low):
                q.words.append([(w, 0.9) for w in words(meant)[:1]])
        return q

    def _neighbours(self, w, near=NEAR):
        """delay -> lag, latency.   money -> cash, fund.   Only words that are really in the memory."""
        if not self.model or w.isdigit() or len(w) < 3:
            return []
        np = self.model.np
        if self.vocab is None:
            seen = {}
            for s in self.segments:
                for i, t in enumerate(s.terms):
                    if 3 <= len(t) <= 14 and t.isascii() and t.isalpha():
                        seen[t] = seen.get(t, 0) + s.p_at[i + 1] - s.p_at[i]
            self.vocab = sorted(t for t, size in seen.items() if size > 3)          # skip words used only once
            self.vocab_table = np.stack([self.model.one(t) for t in self.vocab]) if self.vocab else np.zeros((0, self.model.dim))
        if not self.vocab:
            return []
        sim = self.vocab_table @ self.model.one(w)
        top = np.argsort(-sim)[:NEAR_MOST + 1]
        return [(self.vocab[i], float(sim[i])) for i in top if sim[i] > near and self.vocab[i] != w][:NEAR_MOST]

    # ---------- 1. words ----------
    def by_words(self, q: Query):
        scores, titles = {}, {}
        for choices in q.words:
            best = {}
            for w, weight in choices:
                found = [(si, s.postings(w)) for si, s in enumerate(self.segments)]
                n = sum(len(p) for _, p in found)
                if not n:
                    continue
                idf = math.log(1 + (self.count - n + 0.5) / (n + 0.5)) * weight
                for si, posts in found:
                    s = self.segments[si]
                    for doc, times, in_title in posts:
                        tf = times / (1 - B_TEXT + B_TEXT * s.text_len[doc] / self.avg_text)
                        if in_title:
                            tf += TITLE / (1 - B_TITLE + B_TITLE * s.title_len[doc] / self.avg_title)
                        v = idf * tf * (K1 + 1) / (tf + K1)
                        if v > best.get((si, doc), 0):
                            best[si, doc] = v
            for k, v in best.items():                               # several spellings of one word count once
                scores[k] = scores.get(k, 0) + v
                titles[k] = titles.get(k, 0) + 1
        need = len(q.words)
        for k in scores:                                            # pieces that have more of the words come first
            scores[k] *= 0.6 + 0.4 * titles[k] / need
        return scores

    # ---------- 2. meaning ----------
    def by_meaning(self, q: Query, most=150):
        if not self.model or not q.text:
            return {}
        np = self.model.np
        if self.matrix is None:
            rows, self.places = [], []
            for si, s in enumerate(self.segments):
                data = s._part("vectors")
                if len(data) == s.n * self.model.dim * 2 and s.n:
                    rows.append(np.frombuffer(data, np.float16).reshape(s.n, self.model.dim).astype(np.float32))
                    self.places += [(si, i) for i in range(s.n)]
            self.matrix = np.concatenate(rows) if rows else np.zeros((0, self.model.dim), np.float32)
            self.living = np.array([self.segments[si].alive[i] for si, i in self.places], bool)
        if not len(self.matrix):
            return {}
        sim = np.where(self.living, self.matrix @ self.model.one(q.text), -1)
        top = np.argpartition(-sim, min(most, len(sim) - 1))[:most]
        return {self.places[i]: float(sim[i]) for i in top if sim[i] > 0.05}

    # ---------- which project is this about ----------
    def project_of(self, k):
        if self.intros is None:
            self.owner, self.intros = {}, {}
            for key, (_, seg, a, b) in self.reader.manifest["src"].items():
                if a == b:
                    continue
                si = next(i for i, s in enumerate(self.segments) if s.name == seg)
                p = self.segments[si].doc(a)["p"]
                for i in range(a, b):
                    self.owner[si, i] = p
                if key.lower().endswith("readme.md") and (p not in self.intros or len(key) < len(self.intros[p][0])):
                    self.intros[p] = (key, (si, a))                 # how the project describes itself
        return self.owner.get(k, "")

    def which_project(self, q, total):
        """Two hints: which project has most of the good matches, and whose README opens with
        words like yours ("redis clone", "google docs"). They only nudge, they never decide."""
        if not total or q.projects:
            return {}
        mass = {}
        for k in sorted(total, key=lambda k: (-total[k], k))[:30]:
            p = self.project_of(k)
            mass[p] = mass.get(p, 0) + total[k]
        top = max(mass.values())
        out = {p: 1 + SAME_PROJECT * m / top for p, m in mass.items()}
        if self.model:
            np = self.model.np
            v = self.model.one(q.text)
            sims = {p: float(v @ np.frombuffer(self.segments[si]._part("vectors"), np.float16)[i * self.model.dim:(i + 1) * self.model.dim])
                    for p, (_, (si, i)) in self.intros.items() if self.segments[si].parts["vectors"][1]}
            if sims:
                hi, lo = max(sims.values()), sorted(sims.values())[len(sims) // 2]
                for p, x in sims.items():
                    if x > lo:
                        out[p] = out.get(p, 1) * (1 + INTRO * (x - lo) / (hi - lo + 1e-6))
        return out

    # ---------- 3 and 4 ----------
    def search(self, text, most=10, typing=False, per_source=2, now=None):
        q = self.understand(text, typing)
        a, b = self.by_words(q), self.by_meaning(q)
        filtered = bool(q.kinds or q.projects or q.since or q.until or q.without or q.phrases)
        deep = 1500 if filtered else 120
        total = {}
        for weight, scores in ((1.0, a), (MEANING, b)):
            for place, k in enumerate(sorted(scores, key=lambda k: (-scores[k], k))[:deep]):
                total[k] = total.get(k, 0) + weight / (RRF + place)
        about = self.which_project(q, total)
        for k in total:
            total[k] *= about.get(self.project_of(k), 1)
        if not q.text and filtered:                                 # only filters: newest first
            total = {(si, i): 1.0 for si, s in enumerate(self.segments) for i in range(s.n) if s.alive[i]}
        now = now or time.time()
        hits, looked = [], 0
        marks = {w for c in q.words for w, _ in c}
        for k in sorted(total, key=lambda k: (-total[k], k)):
            if looked >= (4000 if filtered else 80):
                break
            looked += 1
            d = self.segments[k[0]].doc(k[1])
            if not self._fits(d, q):
                continue
            hits.append(Hit(f"{self.segments[k[0]].name}:{k[1]}", total[k] * self._sense(d, q, now, k in a), d["k"], d["p"], d["t"], d["n"], d["l"], d["w"], d["x"], d["u"], marks))
        hits.sort(key=(lambda h: -h.when) if not q.text else (lambda h: (-h.score, h.key, h.line)))
        out, seen, texts = [], {}, set()
        for h in hits:
            body = hash(" ".join(h.text.split())[:600])
            if seen.get(h.key, 0) >= per_source or body in texts:
                continue
            seen[h.key] = seen.get(h.key, 0) + 1
            texts.add(body)
            h.snippet, h.snippet_line = snippet(h, marks)
            out.append(h)
            if len(out) >= most:
                break
        return out, q

    def _fits(self, d, q):
        if q.kinds and d["t"] not in q.kinds:
            return False
        if q.projects and not any(p in d["p"].lower().replace(" ", "-") or p in d["k"].lower() for p in q.projects):
            return False
        if (q.since and d["w"] < q.since) or (q.until and d["w"] >= q.until):
            return False
        low = (d["n"] + "\n" + d["x"]).lower()
        if any(p not in low for p in q.phrases):
            return False
        return not (q.without and set(q.without) & set(words(low)))

    def _sense(self, d, q, now, worded):
        s = HINT if HINTS.get(d["t"], set()) & {c[0][0] for c in q.words} else 1.0
        key = d["k"].lower()
        if key.endswith(".jsonl") or (key.endswith(".txt") and ("output" in key or "log" in key)):
            s *= 0.75
        if "/versions/" in key or "/old" in key:
            s *= 0.6
        if "/tests/" in key or "/test/" in key or "/eval/" in key:
            s *= 0.8
        if d["t"] in ("doc", "note"):
            s *= 1.08
        if d["w"]:
            s *= 1 + 0.12 * 0.5 ** (max(0, now - d["w"]) / (30 * 86400))
        if worded and len(q.words) > 1:                             # words close together belong together
            s *= 1 + 0.25 * closeness(words(d["n"] + "\n" + d["x"]), [[w for w, _ in c] for c in q.words])
        return s

    # ---------- reading more ----------
    def piece(self, id_):
        name, i = id_.rsplit(":", 1)
        s = next((s for s in self.segments if s.name == name), None)
        if s and 0 <= int(i) < s.n and s.alive[int(i)]:
            return s.doc(int(i))
        return None

    def whole(self, key):
        """Every piece of one file, chat or repo, in order."""
        v = self.reader.manifest["src"].get(key)
        if not v:
            return []
        s = next((s for s in self.segments if s.name == v[1]), None)
        return [(f"{s.name}:{i}", s.doc(i)) for i in range(v[2], v[3])] if s else []


def closeness(have, groups):
    """1 when every word of the question stands within a few words of the others, 0 when they are far apart."""
    of = {}
    for g, ws in enumerate(groups):
        for w in ws:
            of.setdefault(w, set()).add(g)
    spots = [(i, g) for i, w in enumerate(have) for g in of.get(w, ())]
    want = len({g for _, g in spots})
    if want < 2:
        return 0
    best, count, left = 10**9, {}, 0
    for i, g in spots:
        count[g] = count.get(g, 0) + 1
        while len(count) == want:
            best = min(best, i - spots[left][0] + 1)
            lg = spots[left][1]
            count[lg] -= 1
            if not count[lg]:
                del count[lg]
            left += 1
    return want / len(groups) * min(1, want * 2 / best)


def snippet(h, marks, size=3):
    lines = h.text.splitlines()
    if len(lines) <= size:
        return h.text, h.line
    score = [len(set(words(x)) & marks) for x in lines]
    at = max(range(len(lines)), key=lambda i: (sum(score[i:i + size]), -i))
    while at < len(lines) - 1 and not lines[at].strip():
        at += 1
    return "\n".join(lines[at:at + size]), h.line + at if h.line else 0
