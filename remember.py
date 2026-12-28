"""Brings the memory up to date. Used by the window, by Claude's connection and from a terminal:

    python remember.py            update what changed
    python remember.py --all      read everything again
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import meaning
import sources
from index import Busy, Lock, Writer

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"


def config():
    try:
        return json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def playing():
    """While a game runs, the keeper says so. Then this can wait."""
    try:
        s = json.loads((HERE.parent / "keeper" / "state.json").read_text(encoding="utf-8"))
        return s.get("mode") == "play" and time.time() * 1000 - s["at"] < 15000
    except (OSError, ValueError, KeyError):
        return False


def update(folder=DATA, here=HERE, cfg=None, seconds=None, tell=lambda d, t: None, model=None):
    """Returns how many files are still waiting, or None when someone else is already at it."""
    model = model or meaning.load()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with Lock(folder) as lock:
            w = Writer(folder, model.many if model else None, model.name if model else "")
            found, hidden, exports = sources.scan(cfg if cfg is not None else config(), here, w.known(), w.m.get("exports"))
            return w.update(found, hidden, exports, lock, time.monotonic() + seconds if seconds else None, tell)
    except Busy:
        return None


def waiting(here=HERE):
    """A quick look, without loading the word model: is there anything new to read?"""
    try:
        m = json.loads((here / "data" / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    known = {k: v[0] for k, v in m["src"].items()}
    found, hidden, exports = sources.scan(config(), here, known, m.get("exports"))
    now = {s.key for s in found}
    return exports != m.get("exports") or any(known.get(s.key) != s.stamp for s in found) or any(k not in now and not any(k.startswith(h) for h in hidden) for k in known)


def update_apart(tell=lambda d, n: None):
    """Update in a separate, short-lived, low-priority Python. When it ends, all its memory is free again,
    and closing the window (or Claude) in the middle does not stop it."""
    if not waiting():
        return False
    quiet = {"creationflags": 0x08000000 | 0x4000} if sys.platform == "win32" else {}           # no black window, below normal priority
    p = subprocess.Popen([sys.executable, str(HERE / "remember.py"), "--lines"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, **quiet)
    for line in p.stdout:
        d, n = map(int, line.split())
        tell(d, n)
    p.stdout.close()
    if p.wait():
        raise RuntimeError("the update stopped half way")
    return True


if __name__ == "__main__":
    if "--lines" in sys.argv:                                       # started by update_apart
        def tell(d, n):
            try:
                print(d, n, flush=True)
            except OSError:                                         # the window was closed: finish the work anyway
                pass
        update(tell=tell)
        try:
            sys.stdout.close()
        except OSError:
            pass
        os._exit(0)
    if "--all" in sys.argv:
        (DATA / "manifest.json").unlink(missing_ok=True)
    limit = next((float(a.split("=")[1]) for a in sys.argv if a.startswith("--seconds=")), None)
    t = time.time()
    left = update(seconds=limit, tell=lambda d, n: print(f"\r  {d} of {n} read", end="", flush=True))
    print(f"\nDone in {time.time() - t:.1f} s." if left == 0 else "\nSomething else is updating it right now." if left is None else f"\n{left} still to read. Run it again.")
