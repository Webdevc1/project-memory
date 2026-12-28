"""What Alcom can ask the project memory. He sends one JSON line and reads one back."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def find(words):
    import search
    memory = search.Memory()
    if not memory.count:
        return {"ok": False, "say": "The project memory hasn't read your projects yet. Run its run.bat once."}
    hits, _ = memory.search(words, 5)
    if not hits:
        return {"ok": True, "say": f"I found nothing about {words}."}
    h = hits[0]
    name = h.key.split("/")[-1].split("\\")[-1]
    place = f"line {h.line} of {name}" if h.kind == "code" and h.line else name
    more = len({x.key for x in hits}) - 1
    return {"ok": True, "say": f"Best hit: {place}, in {h.project}." + (f" And {more} more place{'s' * (more > 1)}." if more else ""), "result": "\n".join(f"{x.key}:{x.line} {x.snippet[:200]}" for x in hits)}


if __name__ == "__main__":
    m = json.loads(sys.stdin.readline())
    try:
        r = find(m.get("args", {}).get("words", ""))
    except Exception as e:
        r = {"ok": False, "say": f"The project memory had a problem: {e}"}
    print(json.dumps({"result": r.get("say", ""), "proof": "yes", **r}))
