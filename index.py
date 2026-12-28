"""The search index, written from scratch. Works like a small version of what Lucene does.

  - Everything lives in segments: files that are written once and never changed.
  - Changing something means: mark the old pieces dead, write the new ones to a new segment.
  - manifest.json says which segments count. It is swapped in one step, so a crash leaves
    either the old memory or the new one, never half of each.
  - Small segments are merged now and then, which also throws the dead pieces away.
"""
from __future__ import annotations

import json
import mmap
import os
import struct
import time
import zlib
from array import array
from bisect import bisect_left
from pathlib import Path

from text import words

MAGIC = b"PMEM1\n"
VERSION = 1             # raise this when the format or the way of cutting changes: everything is read again


# ---------- numbers in as few bytes as possible ----------
def put(n: int, out: bytearray):
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)


def _swap(path: Path, data: bytes):
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    for i in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:                 # Windows: somebody is reading it right now
            time.sleep(0.05)
    os.replace(tmp, path)


# ---------- writing ----------
def write_segment(path: Path, docs, terms, lengths, vectors=b""):
    """docs: list of dicts. terms: word -> postings bytes + count. lengths: words per title and per text."""
    order = sorted(terms)
    posts, p_at = bytearray(), array("Q", [0])
    for t in order:
        posts += terms[t]
        p_at.append(len(posts))
    blob, d_at = bytearray(), array("Q", [0])
    for d in docs:
        blob += zlib.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace"), 6)
        d_at.append(len(blob))
    parts = {"terms": "\n".join(order).encode(), "p_at": p_at.tobytes(), "posts": bytes(posts), "d_at": d_at.tobytes(), "docs": bytes(blob),
             "title_len": array("H", (min(a, 65535) for a, _ in lengths)).tobytes(), "text_len": array("H", (min(b, 65535) for _, b in lengths)).tobytes(),
             "vectors": vectors}
    where, at = {}, len(MAGIC)
    tmp = path.with_suffix(".part")
    with open(tmp, "wb") as f:
        f.write(MAGIC)
        for name, data in parts.items():
            pad = -at % 8
            f.write(b"\0" * pad)
            at += pad
            where[name] = [at, len(data), zlib.crc32(data)]
            f.write(data)
            at += len(data)
        foot = json.dumps({"n": len(docs), "parts": where}).encode()
        f.write(foot + struct.pack("<I", len(foot)))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def build(docs):
    """Turn pieces into postings: for each word, which pieces have it and how often."""
    terms, lengths = {}, []
    last = {}
    for i, d in enumerate(docs):
        a, b = words(d["n"] + " " + d["p"] + " " + d["k"].split(":")[-1]), words(d["x"])
        lengths.append((len(a), len(b)))
        count = {}
        for w in b:
            count[w] = count.get(w, 0) + 2              # even: text only
        for w in set(a):
            count[w] = count.get(w, 0) + 1              # odd: also in the title
        for w, c in count.items():
            buf = terms.get(w)
            if buf is None:
                buf = terms[w] = bytearray()
                put(i, buf)
            else:
                put(i - last[w], buf)
            last[w] = i
            put(c, buf)
    return terms, lengths


# ---------- reading ----------
class Segment:
    def __init__(self, path: Path, dead):
        with open(path, "rb") as f:
            self.map = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        if self.map[: len(MAGIC)] != MAGIC:
            raise ValueError(f"{path.name} is damaged")
        size = struct.unpack("<I", self.map[-4:])[0]
        foot = json.loads(self.map[-4 - size:-4])
        self.n, self.parts = foot["n"], foot["parts"]
        self.name = path.stem
        self.alive = bytearray(b"\1") * self.n
        for a, b in dead:
            self.alive[a:b] = bytes(b - a)
        self.title_len, self.text_len = self._numbers("title_len", "H"), self._numbers("text_len", "H")
        self.p_at, self.d_at = self._numbers("p_at", "Q"), self._numbers("d_at", "Q")
        self.terms = self._part("terms").decode().split("\n") if self.parts["terms"][1] else []

    def _part(self, name):
        at, size, _ = self.parts[name]
        return self.map[at:at + size]

    def _numbers(self, name, code):
        a = array(code)
        a.frombytes(self._part(name))
        return a

    def check(self):
        return all(zlib.crc32(self._part(n)) == crc for n, (_, _, crc) in self.parts.items())

    def raw(self, i):
        at = self.parts["posts"][0]
        return self.map[at + self.p_at[i]:at + self.p_at[i + 1]]

    def postings(self, word):
        """(piece number, times in the text, is it in the title) for every living piece."""
        i = bisect_left(self.terms, word)
        if i == len(self.terms) or self.terms[i] != word:
            return []
        return list(self._decode(self.raw(i)))

    def _decode(self, data):
        doc, at, end, alive = 0, 0, len(data), self.alive
        first = True
        while at < end:
            n = shift = 0
            while (b := data[at]) > 127:
                n |= (b & 127) << shift
                shift += 7
                at += 1
            n |= b << shift
            at += 1
            c = shift = 0
            while (b := data[at]) > 127:
                c |= (b & 127) << shift
                shift += 7
                at += 1
            c |= b << shift
            at += 1
            doc = n if first else doc + n
            first = False
            if alive[doc]:
                yield doc, c >> 1, c & 1

    def starting_with(self, prefix, most=12):
        i, out = bisect_left(self.terms, prefix), []
        while i < len(self.terms) and self.terms[i].startswith(prefix):
            out.append((self.p_at[i + 1] - self.p_at[i], self.terms[i]))
            i += 1
        return [t for _, t in sorted(out, reverse=True)[:most]]

    def doc(self, i):
        at = self.parts["docs"][0]
        return json.loads(zlib.decompress(self.map[at + self.d_at[i]:at + self.d_at[i + 1]]))

    def close(self):
        self.map.close()


class Reader:
    """A steady view of the memory. fresh() moves on to a newer one if there is one."""

    def __init__(self, folder: Path):
        self.folder, self.mark, self.segments, self.manifest = folder, None, [], {"src": {}, "segs": []}
        self.fresh()

    def fresh(self) -> bool:
        f = self.folder / "manifest.json"
        for _ in range(20):
            try:
                st = f.stat()
                mark = (st.st_mtime_ns, st.st_size, st.st_ino)
                if mark == self.mark:
                    return False
                m = json.loads(f.read_text(encoding="utf-8"))
                old = {s.name: s for s in self.segments}
                new = []
                for s in m["segs"]:
                    keep = old.get(s["name"])
                    if keep:                                # same file, maybe more dead pieces
                        keep.alive = bytearray(b"\1") * keep.n
                        for a, b in s["dead"]:
                            keep.alive[a:b] = bytes(b - a)
                        new.append(keep)
                    else:
                        new.append(Segment(self.folder / (s["name"] + ".seg"), s["dead"]))
                for name in set(old) - {s.name for s in new}:
                    old[name].close()
                self.segments, self.manifest, self.mark = new, m, mark
                return True
            except FileNotFoundError:
                if not f.exists():
                    return False
                time.sleep(0.05)                            # it was replaced under our feet: look again
            except (PermissionError, ValueError):
                time.sleep(0.05)
        return False

    def close(self):
        for s in self.segments:
            s.close()
        self.segments, self.mark = [], None


# ---------- one writer at a time ----------
class Busy(Exception):
    pass


class Lock:
    """A file that says "I am writing". It carries a time, so a crashed writer does not block the next one for ever."""
    STALE = 90

    def __init__(self, folder: Path):
        self.path = folder / "writing.lock"
        self.me = f"{os.getpid()}-{time.time_ns()}"

    def __enter__(self):
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, self.me.encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime < self.STALE:
                        raise Busy
                    os.replace(self.path, self.path.with_suffix(".old"))
                except FileNotFoundError:
                    pass
            except PermissionError:
                raise Busy from None
        raise Busy

    def still_mine(self):
        try:
            if self.path.read_text() != self.me:
                raise Busy
            os.utime(self.path)
        except OSError:
            raise Busy from None

    def __exit__(self, *_):
        try:
            if self.path.read_text() == self.me:
                self.path.unlink()
        except OSError:
            pass


class Writer:
    BATCH = 400             # pieces per step. After each step the work so far is safe.

    def __init__(self, folder: Path, embed=None, model=""):
        self.folder, self.embed, self.model = folder, embed, model
        folder.mkdir(parents=True, exist_ok=True)
        self.m = {"v": VERSION, "gen": 0, "model": model, "segs": [], "src": {}, "exports": None}
        try:
            m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            if m.get("v") == VERSION and (not model or m.get("model") == model):
                self.m = m
        except (OSError, ValueError):
            pass

    def known(self):
        return {k: v[0] for k, v in self.m["src"].items()}

    def _bury(self, key):
        old = self.m["src"].pop(key, None)
        if old and old[2] < old[3]:
            next(s for s in self.m["segs"] if s["name"] == old[1])["dead"].append([old[2], old[3]])

    def _commit(self):
        self.m["segs"] = [s for s in self.m["segs"] if sum(b - a for a, b in s["dead"]) < s["docs"]]
        self.m["gen"] += 1
        self.m["at"] = time.time()
        _swap(self.folder / "manifest.json", json.dumps(self.m, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace"))

    def update(self, sources, hidden, exports, lock=None, until=None, tell=lambda done, total: None):
        """Bring the memory up to date. Returns how many sources are still waiting (0 = done)."""
        now = {s.key for s in sources}
        gone = [k for k in self.m["src"] if k not in now and not any(k.startswith(h) for h in hidden)]
        have = self.known()
        todo = [s for s in sources if have.get(s.key) != s.stamp]
        batch, total, done = [], len(todo), 0
        changed = bool(gone)
        for k in gone:
            self._bury(k)
        for s in todo:
            try:
                got = s.read()
            except OSError:                                     # locked or just deleted: next time
                done += 1
                continue
            batch.append((s, got))
            done += 1
            if sum(len(g) for _, g in batch) >= self.BATCH:
                if lock:
                    lock.still_mine()
                self._add(batch)
                batch, changed = [], False
                tell(done, total)
                if until and time.monotonic() > until:
                    return total - done
        if not todo or done == total:
            changed |= self.m.get("exports") != exports
            self.m["exports"] = exports
        if batch or changed:
            if lock:
                lock.still_mine()
            self._add(batch)
        self._merge(lock)
        self._sweep()
        tell(total, total)
        return 0

    def _add(self, batch):
        docs = []
        for s, got in batch:
            self._bury(s.key)
            at = len(docs)
            docs += [{"k": s.key, "p": s.project, "t": s.kind, "n": p.title, "l": p.line, "w": p.when or s.when, "x": p.text, "u": p.link} for p in got]
            self.m["src"][s.key] = [s.stamp, "", at, len(docs)]
        if docs:
            name = f"s{self.m['gen'] + 1:06d}-{os.getpid()}"
            terms, lengths = build(docs)
            vec = self.embed([f"{d['p']} {d['n']}\n{d['x']}" for d in docs]) if self.embed else b""
            write_segment(self.folder / f"{name}.seg", docs, terms, lengths, vec)
            self.m["segs"].append({"name": name, "docs": len(docs), "dead": []})
            for s, _ in batch:
                self.m["src"][s.key][1] = name
        self._commit()

    # ---------- merging ----------
    def _merge(self, lock):
        """Keep few segments. Four of about the same size become one, and one that is mostly dead is rewritten."""
        while True:
            tiers = {}
            for s in self.m["segs"]:
                live = s["docs"] - sum(b - a for a, b in s["dead"])
                if live < s["docs"] * 0.6:
                    tiers[-1] = [s]
                    break
                tiers.setdefault(max(live, 64).bit_length() // 2, []).append(s)
            pick = next((v for k, v in sorted(tiers.items()) if k == -1 or len(v) >= 4), None)
            if not pick:
                return
            if lock:
                lock.still_mine()
            self._join(pick)

    def _join(self, pick):
        segs = [Segment(self.folder / (s["name"] + ".seg"), s["dead"]) for s in pick]
        docs, lengths, vec, move, terms, last = [], [], [], {}, {}, {}
        width = 0
        for s in segs:
            new = array("q", [-1]) * s.n
            size = s.parts["vectors"][1] // s.n if s.n else 0
            width = size or width
            data = s._part("vectors")
            for i in range(s.n):
                if s.alive[i]:
                    new[i] = len(docs)
                    docs.append(s.doc(i))
                    lengths.append((s.title_len[i], s.text_len[i]))
                    vec.append(data[i * size:(i + 1) * size])
            move[s.name] = new
            for i, t in enumerate(s.terms):
                buf = terms.get(t)
                for doc, count, title in s._decode(s.raw(i)):
                    if buf is None:
                        buf = terms[t] = bytearray()
                        put(new[doc], buf)
                    else:
                        put(new[doc] - last[t], buf)
                    last[t] = new[doc]
                    put(count << 1 | title, buf)
        name = f"s{self.m['gen'] + 1:06d}-{os.getpid()}"
        write_segment(self.folder / f"{name}.seg", docs, terms, lengths, b"".join(vec) if width else b"")
        for key, v in self.m["src"].items():
            if v[1] in move and v[2] < v[3]:
                n = v[3] - v[2]
                v[2] = move[v[1]][v[2]]
                v[1], v[3] = name, v[2] + n
        names = set(move)
        self.m["segs"] = [s for s in self.m["segs"] if s["name"] not in names] + [{"name": name, "docs": len(docs), "dead": []}]
        for s in segs:
            s.close()
        self._commit()

    def _sweep(self):
        """Remove files no manifest points to. Wait a minute first: another window may still be reading them."""
        keep = {s["name"] for s in self.m["segs"]}
        for f in self.folder.iterdir():
            if (f.suffix in (".seg", ".part") and f.stem not in keep) or f.suffix in (".tmp", ".old"):
                try:
                    if time.time() - f.stat().st_mtime > 60:
                        f.unlink()
                except OSError:                                 # Windows keeps files that are in use
                    pass
