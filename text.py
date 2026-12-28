"""Words. How text is cut into words, and how a badly heard word finds the right one.

You dictate, so "Varudo" has to find Warudo and "raft KV" has to find RaftKV.
"""
from __future__ import annotations

import re

WORD = re.compile(r"[^\W_]+(?:[\u0900-\u097F]+)?", re.UNICODE)
# ServeLLM -> Serve, LLM.   parseHTTPHeader -> parse, HTTP, Header.   v4 stays v4.
HUMP = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+|[^\W\d_a-zA-Z]+")

STOP = frozenset("""a about after again all also am an and any are as at be been before being but by can could did do does doing done for from
get got had has have he her him his how i if in into is it its just like made make me my no not of off on one or our out over really s she should
so some t than that the their them then there these they thing things this those to too up us used was we went were what when where which while who
why will with would you your yeah okay ok please dude bro brother s t d ll re ve""".split())


def stem(w: str) -> str:
    """Cut common endings, so 'crashes', 'crashed' and 'crashing' are one word. Deliberately small."""
    if len(w) < 4 or not w.isascii() or not w.isalpha():
        return w
    for end, put in (("ies", "y"), ("sses", "ss"), ("ches", "ch"), ("shes", "sh"), ("xes", "x"), ("ing", ""), ("ed", ""), ("s", "")):
        if w.endswith(end):
            if end == "s" and w[-2] in "su":                  # class, status
                return w
            base = w[: -len(end)] + put
            if end in ("ing", "ed"):
                if len(base) < 3 or not re.search("[aeiouy]", base):      # bring, red
                    return w
                if len(base) > 3 and base[-1] == base[-2] and base[-1] not in "lsz":
                    base = base[:-1]                              # stopped -> stop
            return base[:-1] if len(base) > 4 and base.endswith("e") else base
    return w[:-1] if len(w) > 4 and w.endswith("e") else w        # cache and caching both end as "cach"


def words(text: str) -> list[str]:
    """Every word, plus its parts when it is a joined name: ServeLLM gives servellm, serve, llm."""
    out = []
    for m in WORD.finditer(text):
        w = m.group()
        if len(w) > 40:                                      # hashes, base64
            continue
        out.append(stem(w.lower()))
        if not w.islower() and not w.isdigit():
            parts = HUMP.findall(w)
            if len(parts) > 1:
                out += [stem(p.lower()) for p in parts if len(p) > 1]
    return out


# ---------- sounds like ----------
_SAME = str.maketrans({"v": "w", "f": "w", "c": "k", "q": "k", "g": "k", "z": "s", "j": "s", "x": "k", "d": "t", "b": "p", "y": "i", "n": "m"})


def sound(w: str) -> str:
    """Two words that sound alike get the same key: warudo and varudo are both 'wrt'."""
    w = w.lower().replace("ph", "f").replace("ck", "k").replace("sh", "s").replace("ch", "k").replace("th", "t").translate(_SAME)
    out = ""
    for ch in w:
        if ch in "aeiouh" and out:
            continue
        ch = "a" if ch in "aeiou" else ch
        if not out or out[-1] != ch:
            out += ch
    return out


def distance(a: str, b: str, limit: int) -> int:
    """How many letters differ (insert, delete, replace, swap). Stops early once past the limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before, row = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            d = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                d = min(d, before[j - 2] + 1)
            new.append(d)
        if min(new) > limit:
            return limit + 1
        before, row = row, new
    return row[-1]


def _bits(w: str) -> int:
    n = 0
    for x, y in zip(" " + w, w + " "):
        n |= 1 << ((ord(x) * 31 + ord(y)) % 61)
    return n


class LooksLike:
    """Finds the known words closest to an unknown one. Two cheap checks throw out most
    of the dictionary, so the slow letter-by-letter comparison runs on a handful."""

    def __init__(self, vocabulary):
        self.all = [(w, _bits(w), sound(w)) for w in vocabulary if 3 < len(w) < 25 and not w.isdigit()]

    def find(self, w: str, most=4) -> list[tuple[str, float]]:
        if len(w) < 4 or w.isdigit():
            return []
        limit, bits, key = (1 if len(w) < 5 else 2 if len(w) < 9 else 3), _bits(w), sound(w)
        found = []
        for v, vb, vk in self.all:
            same = vk == key and len(key) > 1
            if not same and (bits & vb).bit_count() < len(w) - 2 * limit:
                continue
            d = distance(w, v, limit + 1 if same else limit)
            if d <= limit or (same and d <= limit + 1):
                found.append((d - 1.5 * same - 0.3 * (v[0] == w[0]), v))
        found.sort()
        return [(v, max(0.25, 0.75 - 0.15 * max(0.0, d))) for d, v in found[:most]]


# ---------- your own words ----------
def read_glossary(path) -> dict[str, str]:
    """Lines like:  serverless => ServeLLM"""
    out = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.split("#")[0]
        if "=>" in line:
            heard, meant = (x.strip() for x in line.split("=>", 1))
            if heard and meant:
                out[heard.lower()] = meant
    return out
