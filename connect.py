"""Tells the Claude app where this memory is. connect-claude.bat calls this.

The app keeps its list of tools in claude_desktop_config.json. This adds one entry and leaves
everything else in there as it was. The Store version of the app reads its own copy of that
file, so both places get the entry. --remove takes it out again."""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "project-memory"


def places():
    out = [Path(os.environ["APPDATA"]) / "Claude"]
    for p in sorted((Path(os.environ["LOCALAPPDATA"]) / "Packages").glob("Claude_*")):
        out.append(p / "LocalCache" / "Roaming" / "Claude")
    return out


def change(file: Path, entry):
    """Returns what happened, in words."""
    data, before = {}, None
    if file.exists():
        before = file.read_text(encoding="utf-8-sig")
        try:
            data = json.loads(before) if before.strip() else {}
        except ValueError:
            return "left alone, because it is not valid JSON"
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
            return "left alone, because it looks different from what I know"
    if entry is None:
        if NAME not in data.get("mcpServers", {}):
            return "nothing to remove"
        del data["mcpServers"][NAME]
    else:
        if data.get("mcpServers", {}).get(NAME) == entry:
            return "already connected"
        data.setdefault("mcpServers", {})[NAME] = entry
    file.parent.mkdir(parents=True, exist_ok=True)
    copy = file.with_name(file.name + ".before-memory")
    if before is not None and not copy.exists():
        copy.write_bytes(file.read_bytes())
    tmp = file.with_name(file.name + ".new")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))
    os.replace(tmp, file)
    return "removed" if entry is None else "connected"


def main():
    py = Path(sys.executable)
    py = py.with_name("python.exe") if py.name.lower() == "pythonw.exe" else py
    entry = None if "--remove" in sys.argv else {"command": str(py), "args": [str(HERE / "claude_tools.py")]}
    for folder in places():
        try:
            print(f"{folder}\n    {change(folder / 'claude_desktop_config.json', entry)}")
        except OSError as e:
            print(f"{folder}\n    could not be changed: {e}")
    print("\nNow start Claude again." + (" Then ask it:  search my project memory for the wake word" if entry else ""))


if __name__ == "__main__":
    main()
