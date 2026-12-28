"""What to remember: your folders, git history, video transcripts, Claude chats and notes.

Each thing is a Source with a stamp. Same stamp as last time means nothing changed, so it is
not even opened. That is what makes an update take a second and not minutes.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import pieces
import private
from pieces import BIG, Piece

SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "env", "_to_delete", "dist", "build", "release", "weights", "models", "vendor", ".tools",
             ".pytest_cache", ".ruff_cache", ".mypy_cache", ".repopilot_cache", ".wrangler", ".idea", ".vs", "fonts", "voices", "scan_corpus", "scan_corpus_c",
             "scan_corpus_js", "trajectories", "recordings", "outbox", "logs", "sessions", "lib", "target", "obj", "site-packages"}
TEXT = {".md": "doc", ".txt": "doc", ".srt": "video", ".py": "code", ".pyw": "code", ".js": "code", ".mjs": "code", ".cjs": "code", ".ts": "code", ".tsx": "code",
        ".jsx": "code", ".c": "code", ".h": "code", ".cpp": "code", ".html": "code", ".css": "code", ".ps1": "code", ".bat": "code", ".sh": "code", ".sql": "code",
        ".json": "code", ".toml": "code", ".yaml": "code", ".yml": "code", ".ini": "code", ".jsonl": "doc", ".ipynb": "code"}
LIMIT = {".json": 25_000, ".jsonl": 300_000, ".html": 130_000, ".txt": 60_000, ".css": 60_000}
SKIP_FILES = {"package-lock.json", "words.json", "state.json", "undo.json", "lines.json", "license", "license.txt", "ofl.txt"}


@dataclass
class Source:
    key: str                                # where it lives, written the same way on every system
    stamp: str
    project: str
    kind: str                               # code, doc, git, video, chat, note
    when: float
    read: Callable[[], list[Piece]] = field(repr=False, default=list)


# ---------- files ----------
def _files(base: Path, label: str, repos: list):
    """Walks the folder once. Git repos met on the way go into repos."""
    top = [(base, label)]
    while top:
        folder, name = top.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            low = e.name.lower()
            key = f"{name}/{e.name}" if name else e.name
            if low == ".git":
                repos.append((folder, name))
                continue
            if e.is_dir(follow_symlinks=False):
                if low not in SKIP_DIRS and not low.endswith(".egg-info"):
                    top.append((Path(e.path), key))
                continue
            suffix = os.path.splitext(low)[1]
            if suffix not in TEXT or low in SKIP_FILES or low.endswith((".min.js", ".min.css", "_pip_log.txt")) or private.skip_file(low):
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            if 0 < st.st_size <= LIMIT.get(suffix, 400_000):
                yield key, Path(e.path), suffix, st


def _project(key):
    parts = key.split("/")
    if len(parts) > 2 and parts[0] == "small-projects":
        return parts[1]
    return parts[0] if len(parts) > 1 else "The 5 Seas"


PROGRESS = re.compile(r"\d+%\|.*\||\d+/\d+ \[\d+:\d+<|\r")                  # progress bars in saved terminal output


def _read_file(path: Path, suffix: str):
    raw = path.read_bytes()
    if b"\0" in raw[:4000]:
        return []
    text = raw.decode("utf-8-sig", "replace").replace("\r\n", "\n")
    lines = text.count("\n") + 1
    if suffix in (".js", ".css", ".html", ".json") and len(text) / lines > 400:        # squeezed or generated
        return []
    if suffix == ".ipynb":
        try:
            cells = json.loads(text)["cells"]
            text, suffix = "\n\n".join("".join(c["source"]) for c in cells), ".txt"
        except (ValueError, KeyError, TypeError):
            return []
    if suffix == ".txt":
        text = "\n".join(x for x in text.split("\n") if not PROGRESS.search(x))
    return pieces.cut(private.clean(text), suffix)


# ---------- git ----------
def _git_stamp(repo: Path):
    """Changes whenever a branch moves. Read from git's own small files, without starting git."""
    parts = []
    for f in (repo / ".git" / "HEAD", repo / ".git" / "packed-refs"):
        try:
            parts.append(f.read_text())
        except OSError:
            pass
    heads = repo / ".git" / "refs" / "heads"
    if heads.is_dir():
        for f in sorted(p for p in heads.rglob("*") if p.is_file()):
            parts.append(f.name + f.read_text().strip())
    return str(abs(hash_text("".join(parts))))


def hash_text(s: str) -> int:
    n = 1469598103934665603
    for b in s.encode("utf-8", "replace"):
        n = ((n ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFF
    return n


def _git(repo, *args):
    flags = {"creationflags": 0x08000000} if os.name == "nt" else {}           # no black window
    r = subprocess.run(["git", "-c", "safe.directory=*", "-c", "core.quotepath=false", "-C", str(repo), *args], capture_output=True, timeout=60, **flags)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def _commits(repo: Path):
    site = re.sub(r"\.git$", "", _git(repo, "remote", "get-url", "origin").strip())
    site = site if site.startswith("https://github.com/") else ""
    out = []
    for block in _git(repo, "log", "--branches", "-n", "3000", "--name-only", "--format=%x1e%H%x1f%ct%x1f%s%x1f%b%x1f").split("\x1e")[1:]:
        sha, when, subject, body, files = (block.split("\x1f") + [""] * 5)[:5]
        names = [f for f in files.strip().splitlines() if f]
        more = f"\n…and {len(names) - 25} more" if len(names) > 25 else ""
        body = "\n".join(x for x in body.strip().splitlines() if not x.startswith(("Co-Authored-By", "Claude-Session")))
        text = "\n".join(x for x in (subject, body, "Files: " + ", ".join(names[:25]) + more if names else "") if x)
        out.append(Piece(f"commit {sha[:7]}: {subject[:90]}", private.clean(text), when=float(when or 0), link=f"{site}/commit/{sha}" if site else ""))
    return out


# ---------- chats ----------
NOISE = re.compile(r"<(system-reminder|user_memory\w*|task-notification|command-\w+|local-command-\w+)>.*?</\1>", re.S)


def _turns(messages, link=""):
    """One piece per question with its answer. Long answers become several pieces."""
    out, ask, said, start = [], "", [], 0

    def close():
        body = "\n\n".join(said).strip()
        if not (ask or body):
            return
        head = f"You: {ask}\n\nClaude: " if ask else ""
        title = " ".join(ask.split())[:90]
        for i, p in enumerate(pieces._split((head + body).splitlines(), 1, title)):
            out.append(Piece(p.title, p.text, 0, start, link))
    for who, text, when in messages:
        text = private.clean(NOISE.sub("", text)).strip()
        if not text:
            continue
        if who == "you":
            close()
            ask, said, start = text[:3000], [], when
        else:
            said.append(text)
            start = start or when
    close()
    return out


def _iso(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _said(m):
    parts = [c.get("text") or "" for c in m.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]
    return "\n".join(p for p in parts if p) or m.get("text") or ""


def _export_files(inbox: Path):
    if not inbox.is_dir():
        return []
    return sorted(f for f in inbox.rglob("*") if f.is_file() and (f.suffix.lower() == ".zip" or f.name.lower().startswith("conversations")))


def exports_stamp(inbox: Path):
    return [f"{f.name}:{int(f.stat().st_mtime)}:{f.stat().st_size}" for f in _export_files(inbox)]


def _conversations(f: Path):
    def lists(raw):
        text = raw.decode("utf-8-sig", "replace").strip()
        try:
            data = json.loads(text)
        except ValueError:                                                      # one conversation per line
            data = [json.loads(x) for x in text.splitlines() if x.strip().startswith("{")]
        if isinstance(data, dict):
            data = data.get("conversations") or [data]
        return [c for c in data if isinstance(c, dict) and "chat_messages" in c]
    try:
        if f.suffix.lower() == ".zip":
            with zipfile.ZipFile(f) as z:
                for n in z.namelist():
                    if os.path.basename(n).lower().startswith("conversation") and n.lower().endswith((".json", ".jsonl")):
                        yield from lists(z.read(n))
        else:
            yield from lists(f.read_bytes())
    except (OSError, ValueError, zipfile.BadZipFile):
        return


def chats(inbox: Path):
    """Claude chats from the export you drop into the inbox folder. The newest copy of each chat wins."""
    best = {}
    for f in _export_files(inbox):
        for c in _conversations(f):
            old = best.get(c.get("uuid"))
            if not old or str(c.get("updated_at")) > str(old.get("updated_at")):
                best[c.get("uuid")] = c
    for uid, c in best.items():
        def read(c=c, uid=uid):
            link = f"https://claude.ai/chat/{uid}"
            msgs = [("you" if m.get("sender") == "human" else "claude", _said(m), _iso(m.get("created_at"))) for m in c["chat_messages"]]
            return _turns(msgs, link)
        name = re.sub(r"[/\\]", " ", c.get("name") or "Untitled chat")
        yield Source(f"chat:{uid}/{name}", str(c.get("updated_at")), "Claude chats", "chat", _iso(c.get("updated_at")), read)


def _session(path: Path):
    msgs = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"user"' not in line and '"assistant"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            m = row.get("message") or {}
            if row.get("type") not in ("user", "assistant") or row.get("isSidechain") or row.get("isMeta") or not isinstance(m, dict):
                continue
            c = m.get("content")
            text = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict) and x.get("type") == "text")
            if text.strip():
                msgs.append(("you" if row["type"] == "user" else "claude", text, _iso(row.get("timestamp"))))
    return _turns(msgs)


def sessions(home: Path, known, now):
    """Chats from the Code tab. Claude keeps those on your laptop, so they need no export."""
    for f in home.glob("*/*.jsonl"):
        try:
            st = f.stat()
        except OSError:
            continue
        key = f"session:{f.parent.name}/{f.stem}"
        old = known.get(key)
        if old and now - st.st_mtime < 120:                                     # still being written: wait until it is quiet
            yield Source(key, old, "", "chat", 0)
            continue
        yield Source(key, f"{int(st.st_mtime)}:{st.st_size}", f.parent.name.split("--")[-1].split("-")[-1] or "Code tab", "chat", st.st_mtime,
                     lambda f=f: _session(f))


# ---------- everything ----------
def scan(cfg, here: Path, known: dict[str, str], exports, now=None):
    """Returns (sources, hidden, exports). hidden: beginnings of keys that could not be looked at
    this time. A folder I cannot see is not an empty folder, so what I know about it stays."""
    now = now or time.time()
    out, hidden, seen_repos = [], [], []
    folders = [(here.parent, "")] + [(Path(os.path.expanduser(f)), Path(f).name) for f in cfg.get("more_folders", [])]
    for base, label in folders:
        if not base.is_dir():
            hidden += [f"{label}/", f"git:{label}/", f"git:{label}"]
            continue
        for key, path, suffix, st in _files(base, label, seen_repos):
            if key == f"{here.name}/glossary.txt" or key.startswith(tuple(f"{here.name}/{x}/" for x in ("inbox", "data", "eval", "tests", "model", "lib"))):
                continue
            kind = "note" if key.startswith(f"{here.name}/notes/") else TEXT[suffix]
            if kind == "doc" and suffix == ".txt" and path.with_suffix(".srt").exists():
                continue                                                        # the same words are in the subtitles, with times
            out.append(Source(key, f"{int(st.st_mtime)}:{st.st_size}", _project(key), kind, st.st_mtime, lambda p=path, s=suffix: _read_file(p, s)))
    for repo, name in seen_repos:
        out.append(Source(f"git:{name}", _git_stamp(repo), _project(name + "/x"), "git", 0, lambda r=repo: _commits(r)))
    inbox = here / "inbox"
    stamp = exports_stamp(inbox)
    if stamp == exports:
        hidden.append("chat:")                                                  # same export as last time: nothing to redo
    else:
        out += chats(inbox)
    home = Path(os.path.expanduser(cfg.get("code_tab_chats") or "~/.claude/projects"))
    if cfg.get("code_tab_chats") and home.is_dir():
        out += sessions(home, known, now)
    else:
        hidden.append("session:")
    return out, hidden, stamp
