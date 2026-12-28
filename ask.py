"""Search from a terminal, or from a Claude chat that can only run commands:

    python ask.py "why was the wake word changed"
    python ask.py --open [project]
    python ask.py --recent [7d]
    python ask.py --read raftkv/README.md
"""
import sys

import claude_tools as t

if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = sys.argv[1:]
    t.desk.checked = float("inf")                       # only look, do not update
    if not a:
        print(__doc__)
    elif a[0] == "--open":
        print(t.still_open(" ".join(a[1:])))
    elif a[0] == "--recent":
        print(t.recent_changes(*a[1:3]))
    elif a[0] == "--read":
        print(t.read_memory(place=a[1]))
    else:
        print(t.search_memory(" ".join(a)))
