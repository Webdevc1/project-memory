"""Marks the search. 60 questions with known answers, asked the way they would really be said.

    python eval/run.py            the final mark, on the 30 questions never used for tuning
    python eval/run.py --tune     the other 30
"""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import search                                       # noqa: E402


def questions(tune):
    rows = [x.split(" | ") for x in (HERE / "questions.txt").read_text(encoding="utf-8").splitlines() if " | " in x and x[0] != "#"]
    return [(q.strip(), [tuple((a.strip() + "::").split("::")[:2]) for a in right.split(" ; ")]) for i, (q, right) in enumerate(rows) if (i % 2 == 0) == tune]


def good(h, right):
    return any(h.key.startswith(k) and (not t or t in h.text or t in h.title) for k, t in right)


def only(m, q):
    """Meaning alone, to see what it is worth without the words."""
    by_words, m.by_words = m.by_words, lambda q: {}
    try:
        return m.search(q)[0]
    finally:
        m.by_words = by_words


def mark(memory, qs, find=None, show=False):
    first = three = ten = rr = 0
    times = []
    for q, right in qs:
        t = time.perf_counter()
        hits = (find or (lambda q: memory.search(q)[0]))(q)
        times.append((time.perf_counter() - t) * 1000)
        place = next((i for i, h in enumerate(hits, 1) if good(h, right)), 0)
        first += place == 1
        three += 0 < place <= 3
        ten += place > 0
        rr += 1 / place if place else 0
        if show and not 0 < place <= 3:
            print(f"   {place or '-':>2}  {q}\n        got: " + " | ".join(f"{h.key} [{h.title[:30]}]" for h in hits[:3]))
    n = len(qs)
    times.sort()
    return f"first {first}/{n}   top three {three}/{n}   top ten {ten}/{n}   score {rr / n:.3f}   typical {times[n // 2]:.0f} ms, slowest {times[-1]:.0f} ms"


if __name__ == "__main__":
    folder = next((Path(a.split("=")[1]) for a in sys.argv if a.startswith("--data=")), search.DATA)
    m = search.Memory(folder)
    qs = questions("--tune" in sys.argv)
    m.search("warm up")
    print("words + meaning :", mark(m, qs, show="--show" in sys.argv))
    keep, m.model = m.model, None
    print("words only      :", mark(m, qs))
    m.model = keep
    print("meaning only    :", mark(m, qs, lambda q: only(m, q)))
