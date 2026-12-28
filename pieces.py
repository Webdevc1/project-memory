"""Cutting files into pieces.

A search result should be the function, the section or the answer you wanted, not a whole
file. So each kind of file is cut where a person would cut it.
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass

BIG = 1600          # letters per piece, roughly one screen


@dataclass
class Piece:
    title: str              # what it is: a function, a heading, a moment in a video
    text: str
    line: int = 1           # where it starts in the file
    when: float = 0         # 0 means "same as the file"
    link: str = ""


def _split(lines, first, title, big=BIG):
    """Break a long stretch at blank lines or table rows, never in the middle of a line."""
    out, now, start, size = [], [], first, 0
    for i, line in enumerate(lines):
        if now and size + len(line) > big and (size > big * 0.6 or not line.strip() or line.startswith("|")):
            out.append(Piece(title, "\n".join(now), start))
            now, start, size = [], first + i, 0
        while len(line) > 2 * big:                              # one endless line
            out.append(Piece(title, line[:big], first + i))
            line = line[big:]
        now.append(line)
        size += len(line) + 1
    if "".join(now).strip():
        out.append(Piece(title, "\n".join(now), start))
    return out


def markdown(text):
    out, trail, block, start, fence = [], [], [], 1, False
    lines = text.splitlines()

    def close(end):
        if "".join(block).strip():
            out.extend(_split(block, start, " > ".join(t for _, t in trail)))

    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"(#{1,6})\s+(.*)", line)
        if m:
            close(i)
            level = len(m[1])
            trail = [t for t in trail if t[0] < level] + [(level, m[2].strip(" #"))]
            block, start = [line], i
        else:
            block.append(line)
    close(len(lines))
    return out


def python(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return code(text)
    lines, cuts = text.splitlines(), []

    def visit(nodes, inside):
        for n in nodes:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                first = min([n.lineno] + [d.lineno for d in n.decorator_list])
                name = f"{inside}{n.name}"
                body = sum(len(x) + 1 for x in lines[first - 1:n.end_lineno])
                if isinstance(n, ast.ClassDef) and body > BIG:
                    cuts.append((first, name))
                    visit(n.body, name + ".")
                    cuts.append((n.end_lineno + 1, ""))
                else:
                    cuts.append((first, name))
                    cuts.append((n.end_lineno + 1, inside.rstrip(".")))
    visit(tree.body, "")
    return _at(lines, cuts)


JS = re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?\s+([\w$]+)|class\s+([\w$]+)|(?:const|let|var)\s+([\w$]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[\w$]+)\s*=>)")
JS_METHOD = re.compile(r"^  (?:async\s+|static\s+|get\s+|set\s+)*([\w$]+)\s*\([^)]*\)\s*\{\s*$")
C_LIKE = re.compile(r"^(?!\s|#|//|/\*|\*|\}|else|if|for|while|return|using|typedef)[\w:<>,*&\s~]+?\b([\w~:]+)\s*\([^;]*$")
PS = re.compile(r"^\s*function\s+([\w-]+)", re.I)


def code(text, kind=".js"):
    lines, cuts, holder = text.splitlines(), [], ""
    for i, line in enumerate(lines, 1):
        if kind in (".c", ".cpp", ".h"):
            m = C_LIKE.match(line)
            if m:
                cuts.append((i, m[1]))
        elif kind == ".ps1":
            m = PS.match(line)
            if m:
                cuts.append((i, m[1]))
        else:
            m = JS.match(line)
            if m:
                name = m[1] or m[2] or m[3]
                holder = name if m[2] else ""
                cuts.append((i, name))
            elif holder and (m := JS_METHOD.match(line)) and m[1] not in ("if", "for", "while", "switch"):
                cuts.append((i, f"{holder}.{m[1]}"))
    return _at(lines, cuts)


def _at(lines, cuts):
    """Cut at the given lines. Small neighbours share a piece; big ones are split again."""
    named = {}
    for at, name in cuts:
        named[at] = name or named.get(at, "")
    marks = sorted(named.items())
    if not marks or marks[0][0] > 1:
        marks.insert(0, (1, ""))
    out = []
    for (at, name), nxt in zip(marks, [m[0] for m in marks[1:]] + [len(lines) + 1]):
        part = lines[at - 1:nxt - 1]
        size = sum(len(x) + 1 for x in part)
        if not "".join(part).strip():
            continue
        last = out[-1] if out else None
        if last and size + len(last.text) < BIG * 0.4 and at == last.line + last.text.count("\n") + 1:
            last.text += "\n" + "\n".join(part)
            last.title = ", ".join(x for x in (last.title, name) if x)[:120]
        else:
            out += _split(part, at, name)
    return out


STAMP = re.compile(r"(\d+):(\d\d):(\d\d)[,.]\d+\s*-->")


def subtitles(text):
    """About 25 seconds of talking per piece, titled with the moment it starts."""
    out, now, start_line, start_at, line_no = [], [], 1, None, 0
    rows = text.splitlines()

    def close():
        if now:
            m, s = divmod(start_at, 60)
            out.append(Piece(f"at {m}:{s:02d}", " ".join(now), start_line))
    t = 0
    for line_no, line in enumerate(rows, 1):
        m = STAMP.match(line)
        if m:
            t = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
            if start_at is None or t - start_at >= 25:
                close()
                now, start_at, start_line = [], t, line_no
        elif line.strip() and not line.strip().isdigit():
            now.append(line.strip())
    close()
    return out


def log_lines(text):
    """Work logs kept as one JSON object per line: join the readable parts."""
    lines = []
    for raw in text.splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict):
            lines.append(" | ".join(str(v) for v in row.values() if isinstance(v, (str, int, float)) and str(v))[:900])
    return _split(lines, 1, "")


def cut(text, suffix):
    if suffix == ".md":
        return markdown(text)
    if suffix in (".py", ".pyw"):
        return python(text)
    if suffix in (".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".c", ".cpp", ".h", ".ps1"):
        return code(text, suffix)
    if suffix == ".srt":
        return subtitles(text)
    if suffix == ".jsonl":
        return log_lines(text)
    return _split(text.splitlines(), 1, "")
