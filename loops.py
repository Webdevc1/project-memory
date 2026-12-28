"""What is still open: every unticked box in your READMEs, notes and chats.

The same line can stand in several places. The newest place decides whether it is done.
Your project files are never changed: what you tick here is kept in ticks.json.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
TICKS = HERE / "ticks.json"
BOX = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+\[([ xX])\]\s+(.+?)\s*$")


@dataclass
class Loop:
    text: str
    project: str
    key: str
    line: int
    when: float
    link: str = ""
    learn: bool = False                 # a question to explain back, not a job


def _same(project, text):
    return project.lower() + "|" + " ".join(re.findall(r"\w+", text.lower()))[:120]


def ticks():
    try:
        return json.loads(TICKS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def tick(loop: Loop, now: float, done=True):
    t = ticks()
    if done:
        t[_same(loop.project, loop.text)] = now
    else:
        t.pop(_same(loop.project, loop.text), None)
    tmp = TICKS.with_suffix(".tmp")
    tmp.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(TICKS)


def still_open(memory, project="") -> list[Loop]:
    newest, last_list = {}, {}
    for s in memory.segments:
        for i in range(s.n):
            if not s.alive[i]:
                continue
            d = s.doc(i)
            if d["t"] not in ("doc", "note", "chat") or "[" not in d["x"] or "/versions/" in d["k"] or "/tests/" in d["k"]:
                continue
            found = [(n, BOX.match(x)) for n, x in enumerate(d["x"].splitlines())]
            found = [(n, m) for n, m in found if m]
            if not found:
                continue
            if d["t"] == "chat":                                    # a chat repeats its list: only the last one counts
                old = last_list.get(d["k"])
                if old and old[0] > d["w"]:
                    continue
                if not old or old[0] < d["w"]:
                    last_list[d["k"]] = (d["w"], [])
                last_list[d["k"]][1].extend((d, n, m) for n, m in found)
            else:
                for n, m in found:
                    _take(newest, d, n, m)
    for _, items in last_list.values():
        for d, n, m in items:
            _take(newest, d, n, m)
    done = ticks()
    out = [l for ticked, l in newest.values() if not ticked and done.get(_same(l.project, l.text), 0) < l.when]
    if project:
        out = [l for l in out if project.lower() in l.project.lower().replace(" ", "-")]
    return sorted(out, key=lambda l: (l.learn, -l.when, l.key, l.line))


def _take(newest, d, n, m):
    text = re.sub(r"\*\*|__|`", "", m[2])
    project = "My list" if d["k"].endswith("/notes/my-list.md") else d["p"]
    l = Loop(text, project, d["k"], d["l"] + n if d["l"] else 0, d["w"], d["u"], "explain" in d["n"].lower())
    k = _same(project, text)
    if k not in newest or newest[k][1].when <= l.when:
        newest[k] = (m[1] != " ", l)
