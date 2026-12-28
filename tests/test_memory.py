"""python tests/test_memory.py      everything that can be checked without a window. Takes about a minute."""
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import connect          # noqa: E402
import index            # noqa: E402
import loops            # noqa: E402
import meaning          # noqa: E402
import pieces           # noqa: E402
import private          # noqa: E402
import remember         # noqa: E402
import search           # noqa: E402
import sources          # noqa: E402

WORDS = "raft leader vote log snapshot disk crash game music voice captain whisper token cache queue retry limit score video caption wake sleep fast slow".split()
MODEL = meaning.load()


class World:
    """A pretend projects folder, with the memory inside it."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp())
        self.here = self.root / "project-memory"
        (self.here / "inbox").mkdir(parents=True)
        (self.here / "notes").mkdir()
        self.data = self.here / "data"

    def put(self, name, text, when=None):
        f = self.root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        if when:
            os.utime(f, (when, when))

    def update(self, **k):
        return remember.update(folder=self.data, here=self.here, cfg=k.pop("cfg", {}), model=k.pop("model", MODEL), **k)

    def memory(self):
        return search.Memory(self.data)

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


class Case(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def all(self):
        """Everything in the memory, without where it is stored."""
        m = self.w.memory()
        return sorted((d["k"], d["l"], d["n"], d["x"]) for s in m.segments for i in range(s.n) if s.alive[i] for d in [s.doc(i)])


class Keeping(Case):
    def test_changes_one_by_one_give_the_same_as_starting_over(self):
        rnd = random.Random(5)
        files = [f"p{i % 4}/f{i}.{'md' if i % 2 else 'py'}" for i in range(40)]
        stamp = time.time() - 100000
        for step in range(25):
            for f in rnd.sample(files, 6):
                stamp += 10
                if rnd.random() < 0.25 and (self.w.root / f).exists():
                    (self.w.root / f).unlink()
                else:
                    self.w.put(f, "# " + rnd.choice(WORDS) + "\n\n" + " ".join(rnd.choices(WORDS, k=rnd.randint(5, 400))), stamp)
            self.w.update()
        step_by_step, m = self.all(), self.w.memory()
        asked = [" ".join(rnd.sample(WORDS, 2)) for _ in range(40)]
        now = time.time()
        first = [[(h.key, h.line, round(h.score, 9)) for h in m.search(q, now=now)[0]] for q in asked]
        self.assertLess(len(m.segments), 12)                       # they were merged on the way
        m.reader.close()
        shutil.rmtree(self.w.data)
        self.w.update()
        self.assertEqual(step_by_step, self.all())
        m = self.w.memory()
        self.assertEqual(first, [[(h.key, h.line, round(h.score, 9)) for h in m.search(q, now=now)[0]] for q in asked])

    def test_a_folder_that_cannot_be_seen_is_not_forgotten(self):
        far = Path(tempfile.mkdtemp()) / "Far"
        far.mkdir()
        (far / "a.md").write_text("# Far\n\nthe lighthouse")
        cfg = {"more_folders": [str(far)]}
        self.w.update(cfg=cfg)
        self.assertTrue(self.w.memory().search("lighthouse")[0])
        moved = far.with_name("gone")
        far.rename(moved)
        self.w.update(cfg=cfg)
        self.assertTrue(self.w.memory().search("lighthouse")[0])
        moved.rename(far)
        (far / "a.md").unlink()
        self.w.update(cfg=cfg)
        self.assertFalse([h for h in self.w.memory().search("lighthouse")[0] if h.key.startswith("Far")])

    def test_only_one_writes(self):
        self.w.put("a/x.md", "hello")
        self.w.data.mkdir()
        with index.Lock(self.w.data):
            self.assertIsNone(self.w.update())
        self.assertEqual(self.w.update(), 0)

    def test_an_old_reader_keeps_working_while_things_change(self):
        self.w.put("a/x.md", "the yellow submarine", 1e9)
        self.w.update()
        m = self.w.memory()
        for i in range(12):
            self.w.put(f"a/n{i}.md", f"number {i}", 1e9 + i)
            self.w.update()
            self.assertEqual(m.search("submarine")[0][0].key, "a/x.md")
        m.refresh()
        self.assertEqual(m.count, 13)


class Crashing(Case):
    @unittest.skipIf(os.name == "nt", "uses kill -9")
    def test_killed_at_any_moment_it_is_never_broken(self):
        """100 times: change files, start writing, kill it somewhere in the middle, look at what is left."""
        rnd = random.Random(1)
        code = (f"import sys;sys.path.insert(0,{str(HERE)!r});import remember,index;from pathlib import Path\n"
                f"index.Writer.BATCH=5\nremember.meaning.load=lambda:None\nprint('go',flush=True)\nremember.update(folder=Path({str(self.w.data)!r}),here=Path({str(self.w.here)!r}),cfg={{}})")
        stamp, middle = time.time() - 1e6, 0
        for turn in range(100):
            for i in rnd.sample(range(60), 25):
                stamp += 5
                self.w.put(f"p/f{i}.md", f"# t{turn}\n\n" + " ".join(rnd.choices(WORDS, k=300)), stamp)
            p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
            p.stdout.readline()
            time.sleep(rnd.random() * 0.06)
            p.send_signal(signal.SIGKILL)
            p.wait()
            p.stdout.close()
            middle += (self.w.data / "writing.lock").exists()
            (self.w.data / "writing.lock").unlink(missing_ok=True)  # in real life: 90 seconds later
            m = self.w.memory()
            for s in m.segments:
                s.check()
                for i in range(s.n):
                    s.doc(i)
            m.search("raft leader")
            m.reader.close()
        self.assertGreater(middle, 30, "it was hardly ever killed while writing, so this proved little")
        self.w.update(model=None)
        want = {f"p/{f.name}": f.read_text() for f in (self.w.root / "p").iterdir()}
        got = {}
        for k, _, _, x in self.all():
            got[k] = got.get(k, "") + x
        self.assertEqual(set(want), set(got))
        for k in want:
            self.assertEqual("".join(want[k].split()), "".join(got[k].split()))


class Secrets(Case):
    def test_nothing_secret_is_stored(self):
        bad = ["sk-ant-api03-" + "Ab1" * 12, "gsk_" + "Zz9" * 12, "ghp_" + "a1B2" * 9, "AIza" + "Sy12" * 9, "hunter2hunter2X9", "S3cretPassw0rd!!"]
        self.w.put("bot/config.js", f"const key = '{bad[0]}';\nconst b = \"{bad[1]}\"\n// {bad[2]}\nmaps={bad[3]}\n")
        self.w.put("bot/README.md", f"# Setup\n\npassword: {bad[4]}\nhttps://me:{bad[5]}@site.com/x\n")
        for name in (".env", "api-key.txt", "settings.txt", "address-book.txt", "credentials.json", "my-secret.txt"):
            self.w.put(f"bot/{name}", "do not read: whalesong")
        self.w.put("bot/address-book.example.txt", "papa = narwhal")
        self.w.update()
        raw = b"".join(f.read_bytes() for f in self.w.data.iterdir())
        texts = "\n".join(x for *_, x in self.all())
        for b in bad + ["whalesong"]:
            self.assertNotIn(b, texts)
            self.assertNotIn(b.lower().encode(), raw.lower())
        self.assertIn("narwhal", texts)
        self.assertIn("[hidden]", texts)

    def test_normal_code_is_left_alone(self):
        for t in ("password = input('Password: ')", "token = tokens[i + 1]", "api_key = os.environ['GROQ_API_KEY']", "secret: string;", "def tokenize(self, text):", "password=getpass()"):
            self.assertEqual(private.clean(t), t)


class Chats(Case):
    def export(self, text, when, name="conversations.json"):
        chat = {"uuid": "11-22", "name": "Raft help", "updated_at": when, "chat_messages": [
            {"sender": "human", "created_at": when, "text": "", "content": [{"type": "text", "text": "how do i fix the election"}]},
            {"sender": "assistant", "created_at": when, "content": [{"type": "text", "text": text}, {"type": "tool_use", "name": "bash", "input": {}}]}]}
        f = self.w.here / "inbox" / f"data-{when[:10]}.zip"
        with zipfile.ZipFile(f, "w") as z:
            z.writestr(name, json.dumps([chat]))
        return f

    def test_an_export_is_read_and_the_newest_copy_wins(self):
        self.export("use a random timeout, says the walrus", "2026-12-01T10:00:00Z")
        self.w.update()
        h = self.w.memory().search("walrus")[0][0]
        self.assertEqual((h.kind, h.link), ("chat", "https://claude.ai/chat/11-22"))
        f = self.export("use pre-vote, says the octopus", "2026-12-09T10:00:00Z", "conversations-000.json")
        self.w.update()
        m = self.w.memory()
        self.assertTrue(m.search("octopus")[0])
        self.assertFalse([h for h in m.search("walrus")[0] if "walrus" in h.text])
        for z in (self.w.here / "inbox").glob("*.zip"):
            z.unlink()
        self.assertFalse(f.exists())
        self.w.update()                                             # taking the export away takes the chats away
        self.assertFalse(self.w.memory().search("octopus")[0])

    def test_a_broken_export_does_no_harm(self):
        (self.w.here / "inbox" / "x.zip").write_bytes(b"PK\x03\x04 not really")
        (self.w.here / "inbox" / "conversations.json").write_text('[{"uuid": 1')
        self.w.put("a/b.md", "still works")
        self.assertEqual(self.w.update(), 0)
        self.assertTrue(self.w.memory().search("works")[0])

    def test_code_tab_chats(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home)
        f = home / "C--The-5-Seas-raftkv" / "abc.jsonl"
        f.parent.mkdir()
        rows = [{"type": "user", "timestamp": "2026-12-01T10:00:00Z", "message": {"content": "why is the zeppelin slow"}},
                {"type": "assistant", "timestamp": "2026-12-01T10:00:05Z", "message": {"content": [{"type": "thinking", "thinking": "hidden thoughts"}, {"type": "text", "text": "Too much gas."}]}},
                {"type": "user", "timestamp": "2026-12-01T10:00:09Z", "message": {"content": [{"type": "tool_result", "content": "tool noise"}]}},
                {"type": "assistant", "isSidechain": True, "message": {"content": [{"type": "text", "text": "helper noise"}]}}]
        f.write_text("\n".join(map(json.dumps, rows)) + '\n{"type":"assistant","mess')          # cut off in the middle
        os.utime(f, (1.7e9, 1.7e9))
        self.w.update(cfg={"code_tab_chats": str(home)})
        h = self.w.memory().search("zeppelin")[0][0]
        self.assertIn("Too much gas", h.text)
        for x in ("hidden thoughts", "tool noise", "helper noise"):
            self.assertNotIn(x, h.text)


class Asking(Case):
    def setUp(self):
        super().setUp()
        self.w.put("raftkv/README.md", "# RaftKV\n\nA replicated store.\n\n## Elections\n\nEach server waits a random time so that two do not start a vote together.", time.time() - 40 * 86400)
        self.w.put("alcom-mate/ear.js", "// Alcom\nfunction isWakeWord(heard) {\n  return heard.startsWith('captain');\n}\n")
        self.w.put("alcom-mate/README.md", "# Alcom\n\nA desktop mate that listens.")
        self.w.update()
        self.m = self.w.memory()

    def keys(self, q):
        return [h.key for h in self.m.search(q)[0]]

    def test_misheard_names(self):
        for q in ("alkem", "alcolm", "raftkb elections"):
            self.assertTrue(self.keys(q), q)

    def test_words_joined_or_apart(self):
        self.assertEqual(self.keys("wake word")[0], "alcom-mate/ear.js")
        self.assertEqual(self.keys("raft kv")[0], "raftkv/README.md")

    def test_filters(self):
        self.assertEqual(set(self.keys("in:raftkv server")), {"raftkv/README.md"})
        self.assertEqual(set(self.keys("kind:code alcom")), {"alcom-mate/ear.js"})
        self.assertNotIn("raftkv/README.md", self.keys("since:7d server vote"))
        self.assertEqual(self.keys('"two do not start"'), ["raftkv/README.md"])
        self.assertNotIn("alcom-mate/ear.js", self.keys("alcom -captain"))

    def test_strange_questions_do_not_crash(self):
        for q in ("", " ", '"', "-", "in:", "kind:zzz x", "()[]*?\\", "a" * 5000, "नमस्ते", "🙂", "since:nonsense x", "the of and"):
            self.m.search(q)
            self.m.search(q, typing=True)

    def test_line_numbers_are_right(self):
        h = self.m.search("isWakeWord")[0][0]
        lines = (self.w.root / h.key).read_text().splitlines()
        self.assertIn("isWakeWord", lines[h.snippet_line - 1] + lines[h.snippet_line])


class StillOpen(Case):
    def test_the_newest_place_decides(self):
        self.w.put("a/README.md", "# A\n\n- [ ] add sound\n- [ ] add colour\n- [x] start\n", 1.7e9)
        self.w.put("a/TIMELINE.md", "# T\n\n- [x] add sound\n", 1.71e9)
        self.w.update()
        self.assertEqual([l.text for l in loops.still_open(self.w.memory())], ["add colour"])

    def test_ticking_is_remembered_and_changes_no_file(self):
        old, loops.TICKS = loops.TICKS, self.w.here / "ticks.json"
        self.addCleanup(setattr, loops, "TICKS", old)
        self.w.put("a/README.md", "- [ ] add sound\n", 1.7e9)
        before = (self.w.root / "a/README.md").read_bytes()
        self.w.update()
        l = loops.still_open(self.w.memory())[0]
        loops.tick(l, time.time())
        self.assertEqual(loops.still_open(self.w.memory()), [])
        loops.tick(l, time.time(), False)
        self.assertEqual(len(loops.still_open(self.w.memory())), 1)
        self.assertEqual(before, (self.w.root / "a/README.md").read_bytes())


class Connecting(Case):
    def test_other_settings_stay(self):
        f = self.w.root / "claude_desktop_config.json"
        f.write_text('\ufeff{"mcpServers": {"other": {"command": "x"}}, "preferences": {"theme": "dark"}}', encoding="utf-8")
        e = {"command": "py", "args": ["a"]}
        self.assertEqual(connect.change(f, e), "connected")
        d = json.loads(f.read_text(encoding="utf-8"))
        self.assertEqual((d["mcpServers"]["other"], d["preferences"], d["mcpServers"]["project-memory"]), ({"command": "x"}, {"theme": "dark"}, e))
        self.assertEqual(connect.change(f, e), "already connected")
        self.assertEqual(connect.change(f, None), "removed")
        self.assertNotIn("project-memory", json.loads(f.read_text(encoding="utf-8"))["mcpServers"])
        f.write_text("{ broken")
        self.assertIn("left alone", connect.change(f, e))
        self.assertEqual(f.read_text(), "{ broken")


if __name__ == "__main__":
    unittest.main(verbosity=1)
