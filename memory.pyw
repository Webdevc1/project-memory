"""The search window. Start it with run.bat, then Ctrl+Alt+M opens it from anywhere."""
import os
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import font as tkfont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import loops                # noqa: E402
import private              # noqa: E402
import remember             # noqa: E402
import search               # noqa: E402
import win                  # noqa: E402
from text import STOP, WORD, stem       # noqa: E402

BG, CARD, INK, SOFT, AMBER, PICK, LINE = "#0d0d0d", "#161616", "#f5f5f5", "#9a9a9a", "#ffb000", "#2b2413", "#2a2a2a"
KINDS = [("Everything", ""), ("Code", "code"), ("Docs", "doc"), ("Videos", "video"), ("Commits", "git"), ("Chats", "chat"), ("Notes", "note")]
EVERY, AWAY = 60, 300           # look for changes every minute; after five minutes hidden, give the memory back
MY_LIST = HERE / "notes" / "my-list.md"


def ago(t):
    d = time.time() - t
    if d < 90:
        return "just now"
    for size, name in ((86400 * 365, "year"), (86400 * 30, "month"), (86400 * 7, "week"), (86400, "day"), (3600, "hour"), (60, "minute")):
        if d >= size:
            n = int(d // size)
            return f"{n} {name}{'s' if n > 1 else ''} ago"


class Window:
    def __init__(self, root, cfg):
        self.root, self.cfg = root, cfg
        self.memory, self.hits, self.items, self.at, self.kind, self.mode = None, [], [], 0, "", "search"
        self.wait, self.note, self.shown, self.hidden_at = None, "", False, time.time()
        self.wake = threading.Event()               # the shortcut was pressed
        self.look = threading.Event()               # look for changes now
        self.new = threading.Event()                # the memory changed
        root.title("Project memory")
        root.configure(bg=BG)
        root.minsize(720, 420)
        fams = tkfont.families()
        fam = "Segoe UI" if "Segoe UI" in fams else "TkDefaultFont"
        mono = "Cascadia Mono" if "Cascadia Mono" in fams else "Consolas" if "Consolas" in fams else "TkFixedFont"
        f = self.f = lambda size, bold=False: (fam, size, "bold" if bold else "normal")

        box = tk.Frame(root, bg=BG, padx=16, pady=14)
        box.pack(fill="both", expand=True)
        self.typed = tk.StringVar()
        rim = tk.Frame(box, bg=CARD, highlightthickness=1, highlightbackground=AMBER, padx=12, pady=8)
        rim.pack(fill="x")
        self.entry = tk.Entry(rim, textvariable=self.typed, font=f(17), bg=CARD, fg=INK, insertbackground=AMBER, relief="flat", bd=0, highlightthickness=0,
                              selectbackground=AMBER, selectforeground=BG)
        self.entry.pack(fill="x")
        self.typed.trace_add("write", lambda *_: self.later())

        row = tk.Frame(box, bg=BG)
        row.pack(fill="x", pady=(10, 8))
        self.tabs = {}
        for name, kind in KINDS:
            self.tabs[kind] = self._tab(row, name, lambda k=kind: self.choose(k))
            self.tabs[kind].pack(side="left", padx=(0, 6))
        self.tabs["open"] = self._tab(row, "Still open", self.show_open)
        self.tabs["open"].pack(side="right")

        foot = tk.Frame(box, bg=BG)
        foot.pack(side="bottom", fill="x", pady=(8, 0))
        self.status = tk.Label(foot, bg=BG, fg=SOFT, font=f(9), anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        tk.Button(foot, text="Quit", command=self.quit, bg=BG, fg=SOFT, activebackground=LINE, activeforeground=INK, bd=0, font=f(9), cursor="hand2").pack(side="right")

        mid = tk.Frame(box, bg=BG)
        mid.pack(fill="both", expand=True)
        mid.grid_columnconfigure(0, weight=5, uniform="x")
        mid.grid_columnconfigure(1, weight=6, uniform="x")
        mid.grid_rowconfigure(0, weight=1)
        self.list = self._text(mid, f(11), "arrow")
        self.list.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.page = self._text(mid, (mono, 10), "xterm")
        self.page.grid(row=0, column=1, sticky="nsew")
        for t, font in ((self.list, f(11, True)), (self.page, f(12, True))):
            t.tag_configure("name", font=font, foreground=INK)
            t.tag_configure("soft", font=f(9), foreground=SOFT)
            t.tag_configure("mark", foreground=AMBER)
            t.tag_configure("done", foreground=SOFT, overstrike=True)
            t.tag_configure("pick", background=PICK)
        self.list.tag_configure("head", font=f(9, True), foreground=AMBER, spacing1=10)
        self.list.bind("<Button-1>", self.click)
        self.list.bind("<Double-Button-1>", lambda e: (self.click(e), self.open())[-1] if self.mode == "search" else "break")

        for key, do in (("<Escape>", self.hide), ("<Return>", self.enter), ("<Down>", lambda: self.move(1)), ("<Up>", lambda: self.move(-1)),
                        ("<Next>", lambda: self.page.yview_scroll(1, "pages")), ("<Prior>", lambda: self.page.yview_scroll(-1, "pages")), ("<Control-Return>", self.copy)):
            root.bind(key, lambda e, do=do: (do(), "break")[1])
        root.protocol("WM_DELETE_WINDOW", self.hide)
        w, h = min(1080, root.winfo_screenwidth() - 80), min(680, root.winfo_screenheight() - 120)
        self.place = f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}"
        self.place = next((a[5:] for a in sys.argv if re.fullmatch(r"--at=\d+x\d+[+-]-?\d+[+-]-?\d+", a)), self.place)
        root.geometry(self.place)
        root.after(50, lambda: win.dark_title(root))
        threading.Thread(target=self.keep_up, daemon=True).start()
        win.shortcut(cfg.get("hotkey", "Ctrl+Alt+M"), self.wake.set, lambda: setattr(self, "note", f"{cfg.get('hotkey')} is used by another app. Change it in config.json."))
        self.tick()

    # ---------- small parts ----------
    def _tab(self, parent, text, cmd):
        return tk.Button(parent, text=text, command=cmd, bg=CARD, fg=SOFT, activebackground=LINE, activeforeground=INK, bd=0, padx=11, pady=4, font=self.f(10), cursor="hand2", takefocus=0)

    def _text(self, parent, font, cursor):
        return tk.Text(parent, font=font, bg=CARD, fg=INK, relief="flat", bd=0, padx=14, pady=10, wrap="word", cursor=cursor, state="disabled", highlightthickness=0,
                       selectbackground=AMBER, selectforeground=BG, takefocus=0, width=10, height=5, spacing3=2)

    def _fill(self, t, parts):
        t.config(state="normal")
        t.delete("1.0", "end")
        for text, *tags in parts:
            t.insert("end", text, tags)
        t.config(state="disabled")

    # ---------- show and hide ----------
    def show(self):
        self.shown = True
        self.root.deiconify()
        self.root.geometry(self.place)
        self.root.lift()
        self.root.focus_force()
        self.entry.focus_set()
        self.entry.select_range(0, "end")
        self.look.set()
        self.run()
        self.root.after(30, lambda: self.get()._neighbours("ready"))        # so the first search is as quick as the rest

    def hide(self):
        if self.shown:
            self.place = self.root.geometry()               # come back where you left it
        self.shown, self.hidden_at = False, time.time()
        self.root.withdraw()

    def quit(self):
        self.root.destroy()

    def tick(self):
        if win.called():                                    # run.bat again: always show it
            self.show()
        elif self.wake.is_set():                            # the shortcut: show it, or hide it when it is in front
            self.hide() if self.shown and self.root.focus_displayof() else self.show()
        self.wake.clear()
        if self.new.is_set():
            self.new.clear()
            if self.shown:
                self.run(stay=True)
        if self.memory and not self.shown and time.time() - self.hidden_at > AWAY:
            return self.start_over()
        self.root.after(80 if self.shown else 120, self.tick)

    def start_over(self):
        """Python keeps the memory it once used. So after a search and five quiet minutes, a fresh, empty copy takes over."""
        self.memory.reader.close()
        win.let_go()
        subprocess.Popen([sys.executable, str(HERE / "memory.pyw"), "--hidden", f"--at={self.place}"], cwd=str(HERE), close_fds=True)
        self.root.destroy()

    # ---------- keeping up ----------
    def keep_up(self):
        while True:
            self.look.clear()
            if not remember.playing():
                try:
                    if remember.update_apart(lambda d, n: n > 20 and setattr(self, "note", f"Reading {d} of {n} files…")):
                        self.new.set()
                    self.note = "" if self.note.startswith(("Reading", "Could not")) else self.note
                except Exception as e:                      # try again in a minute; what is there still works
                    self.note = f"Could not look for changes: {type(e).__name__}: {e}"[:140]
            self.look.wait(EVERY)

    def get(self):
        if not self.memory:
            self.memory = search.Memory()
        self.memory.refresh()
        return self.memory

    # ---------- searching ----------
    def later(self):
        if self.wait:
            self.root.after_cancel(self.wait)
        self.wait = self.root.after(60, self.run)

    def choose(self, kind):
        self.kind, self.mode = kind, "search"
        self.run()

    def run(self, stay=False):
        self.wait = None
        for k, b in self.tabs.items():
            on = k == ("open" if self.mode == "open" else self.kind)
            b.config(bg=AMBER if on else CARD, fg=BG if on else SOFT)
        text = self.typed.get().strip()
        if text.startswith("+"):
            self.hits, self.items = [], []
            self._fill(self.list, [("Press Enter to add this to your list\n", "name"), (text[1:].strip() or "…", "soft")])
            self._fill(self.page, [("It goes to notes/my-list.md and shows up under Still open.", "soft")])
            return
        if self.mode == "open":
            return self.show_open(stay)
        m, t = self.get(), time.perf_counter()
        keep = self.hits[self.at].key if stay and self.hits else None
        query = self.typed.get() + (f" kind:{self.kind}" if self.kind else "")
        if text or self.kind:
            self.hits, q = m.search(query, 20, typing=True)
        else:
            self.hits, q = m.search("kind:git kind:chat kind:note", 20, per_source=1)      # nothing typed yet: the last thing in every project
            self.hits = self.hits or m.search("since:14d", 20, per_source=1)[0]
        took = (time.perf_counter() - t) * 1000
        self.at = next((i for i, h in enumerate(self.hits) if h.key == keep), 0)
        parts = []
        for w, instead in q.unknown.items():
            parts.append((f"“{w}” is not in there. Also looked for {', '.join(instead)}.\n", "soft"))
        for i, h in enumerate(self.hits):
            parts.append((f"{self.name(h)}\n", f"i{i}", "name"))
            line = self.one_line(h)
            parts.append((f"{h.project}  ·  {h.kind}  ·  {ago(h.when)}\n", f"i{i}", "soft"))
            if text:
                parts += [(x, f"i{i}", *(["mark"] if on else [])) for x, on in self.marked(line, h.marks)] + [("\n", f"i{i}")]
            parts.append(("\n", "soft"))
        if not self.hits:
            parts.append(("Nothing found. Fewer words often help.\n" if m.count else "Reading your projects for the first time. This takes a minute or two.\n", "soft"))
        self._fill(self.list, parts)
        self.pick()
        n = len(m.reader.manifest["src"])
        self.say(f"{m.count:,} pieces from {n:,} files, commits and chats" + (f"  ·  {took:.0f} ms" if text else "  ·  newest first"))

    def say(self, text):
        keys = "" if self.mode == "open" else "Enter opens, Ctrl+Enter copies, "
        self.status.config(text=self.note or text + f"  ·  {keys}Esc hides, {self.cfg.get('hotkey', '')} brings it back")

    @staticmethod
    def name(h):
        if h.key.startswith(("git:", "chat:", "session:")):
            return h.title or h.key
        if h.kind == "video":
            return f"{Path(h.key).stem}  {h.title}"
        return h.key.split("/", 1)[-1] + (f"  {h.title.split(' > ')[-1]}" if h.title else "")

    def one_line(self, h, most=120):
        """About two lines from the piece, starting near the first word that matched."""
        text = " ".join(re.sub(r"[|*`#]+|^\s*-+", " ", h.snippet or h.text).split())
        at = 0
        for part, on in self.marked(text, h.marks):
            if on:
                break
            at += len(part)
        start = text.rfind(" ", 0, max(0, at - 30)) + 1 if at > 60 and at < len(text) else 0
        end = text.rfind(" ", start, start + most) if len(text) > start + most else len(text)
        return ("… " if start else "") + text[start:max(end, start + 20)]

    @staticmethod
    def marked(text, marks):
        out, last = [], 0
        for m in WORD.finditer(text):
            w = m.group().lower()
            if w not in STOP and (stem(w) in marks or w in marks):
                out += [(text[last:m.start()], False), (m.group(), True)]
                last = m.end()
        return out + [(text[last:], False)]

    def pick(self):
        self.list.tag_remove("pick", "1.0", "end")
        if self.mode == "open":
            return self.pick_loop()
        if not self.hits:
            return self._fill(self.page, [])
        h = self.hits[self.at]
        r = self.list.tag_ranges(f"i{self.at}")
        if r:
            self.list.tag_add("pick", r[0], r[-1])
            self.list.see(r[-1])
            self.list.see(r[0])
        parts = [(f"{self.name(h)}\n", "name"), (f"{h.key}{f':{h.line}' if h.line else ''}  ·  {time.strftime('%d %b %Y, %H:%M', time.localtime(h.when))}\n\n", "soft")]
        parts += [(x, *(["mark"] if on else [])) for x, on in self.marked(h.text, h.marks)]
        self._fill(self.page, parts)
        i = self.page.tag_nextrange("mark", "3.0")
        if i:
            self.page.see(i[0])

    def click(self, e):
        if self.mode == "open":
            return self.click_loop(e)
        for t in self.list.tag_names(self.list.index(f"@{e.x},{e.y}")):
            if t[0] == "i" and t[1:].isdigit():
                self.at = int(t[1:])
                self.pick()
        self.entry.focus_set()
        return "break"

    def move(self, by):
        n = len(self.items if self.mode == "open" else self.hits)
        if n:
            self.at = max(0, min(n - 1, self.at + by))
            self.pick()

    def enter(self):
        text = self.typed.get().strip()
        if text.startswith("+"):
            self.add(text[1:].strip())
        elif self.mode == "open":
            self.toggle(self.at)
        else:
            self.open()

    # ---------- opening ----------
    def path_of(self, key):
        """Where the file is. Only real files inside your folders."""
        for base, label in [(HERE.parent, "")] + [(Path(os.path.expanduser(f)), Path(f).name) for f in self.cfg.get("more_folders", [])]:
            if not label or key.startswith(label + "/"):
                p = (base / (key[len(label) + 1:] if label else key)).resolve()
                if p.is_file() and p.is_relative_to(base.resolve()):
                    return p

    def open(self):
        if not self.hits:
            return
        h = self.hits[self.at]
        self.goto(h.key, h.snippet_line or h.line, h.link)

    def goto(self, key, line, link):
        if link.startswith("https://"):
            webbrowser.open(link)
        elif key.startswith(("git:", "chat:", "session:")):
            self.status.config(text="This one has no page to open. The whole text is on the right.")
            return
        else:
            p = self.path_of(key)
            if not p or not win.show_file(p, line):
                self.status.config(text="That file is gone or was moved.")
                return
        self.hide()

    def copy(self):
        """To paste into a chat."""
        if self.hits and self.mode == "search":
            h = self.hits[self.at]
            self.root.clipboard_clear()
            self.root.clipboard_append(f"From {h.key}{f':{h.line}' if h.line else ''}\n\n{h.text}\n")
            self.status.config(text="Copied, with its place. Paste it anywhere.")

    # ---------- still open ----------
    def show_open(self, stay=False):
        self.mode = "open"
        for k, b in self.tabs.items():
            b.config(bg=AMBER if k == "open" else CARD, fg=BG if k == "open" else SOFT)
        want = [w for w in re.findall(r"\w+", self.typed.get().lower())]
        self.items = [[l, False] for l in loops.still_open(self.get()) if all(w in f"{l.project} {l.text}".lower() for w in want)]
        self.at = min(self.at if stay else 0, max(0, len(self.items) - 1))
        self.draw_loops()

    def draw_loops(self):
        parts, last = [], None
        for i, (l, done) in enumerate(self.items):
            head = "To explain back, no hurry" if l.learn else l.project
            if (head, l.project) != last:
                parts.append((head + (f": {l.project}" if l.learn else "") + "\n", "head"))
                last = (head, l.project)
            parts.append((f"{'☑' if done else '☐'}  {l.text}\n", f"i{i}", *(["done"] if done else [])))
        self._fill(self.list, parts or [("Nothing open. Type + and something to add it here.", "soft")])
        self.pick()
        jobs = sum(not l.learn for l, _ in self.items)
        self.say(f"{jobs} open" + (f", {len(self.items) - jobs} to explain back" if jobs != len(self.items) else "") + "  ·  Enter or a click on the box ticks it")

    def pick_loop(self):
        if not self.items:
            return self._fill(self.page, [("Boxes like  - [ ] this  in your READMEs, notes and chats show up here.\n\nTo add one, type  + buy a mic stand  above and press Enter.", "soft")])
        l, _ = self.items[self.at]
        r = self.list.tag_ranges(f"i{self.at}")
        if r:
            self.list.tag_add("pick", r[0], r[-1])
            self.list.see(r[0])
        self._fill(self.page, [(l.text + "\n", "name"), (f"{l.key}{f':{l.line}' if l.line else ''}  ·  {ago(l.when)}\n\n", "soft"),
                               ("Enter ticks it. Ticking here never changes your files.", "soft")])

    def click_loop(self, e):
        for t in self.list.tag_names(self.list.index(f"@{e.x},{e.y}")):
            if t[0] == "i" and t[1:].isdigit():
                self.at = int(t[1:])
                on_box = int(self.list.index(f"@{e.x},{e.y}").split(".")[1]) <= 1
                self.toggle(self.at) if on_box else self.pick()
        self.entry.focus_set()
        return "break"

    def toggle(self, i):
        if self.items:
            item = self.items[i]
            item[1] = not item[1]
            loops.tick(item[0], time.time(), item[1])
            self.draw_loops()

    def add(self, text):
        if text:
            MY_LIST.parent.mkdir(exist_ok=True)
            new = not MY_LIST.exists()
            with open(MY_LIST, "a", encoding="utf-8", newline="\n") as h:
                h.write(("# My list\n\n" if new else "") + f"- [ ] {private.clean(' '.join(text.split()))}\n")
            self.look.set()
            self.mode = "open"
            self.typed.set("")


def main():
    if not win.first_copy():
        return
    win.looks()
    root = tk.Tk()
    ico = HERE / "memory.ico"
    if ico.exists() and win.ON:
        root.iconbitmap(default=str(ico))
    w = Window(root, remember.config())
    if "--hidden" in sys.argv:
        w.hide()
        root.after(3000, win.rest)
    else:
        w.show()
    root.mainloop()


if __name__ == "__main__":
    main()
