# Project memory

One search box over everything I've made: code, READMEs, git history, video transcripts, notes and Claude chats. I search it with **Ctrl+Alt+M**. Claude searches the same memory, so a new chat already knows what the old ones did.

Everything runs on this laptop, on the CPU, and pauses while the [keeper](../keeper) says a game is running.

## Start

| Do this | What happens |
|---|---|
| Double-click `run.bat` | The window opens. From then on Ctrl+Alt+M opens and hides it. |
| Double-click `start-at-sign-in.bat` | It is always there after signing in. `stop-at-sign-in.bat` undoes it. |
| Quit Claude, double-click `connect-claude.bat`, open Claude | Claude can search it too. `connect-claude.bat --remove` undoes it. |
| Put a claude.ai export ZIP in `inbox/` | The chats become searchable. How: `inbox/README.txt`. |

New and changed files are picked up within a minute.

## Searching

Just say it the way you'd say it: `why does alcom not hear me when music plays`. Misheard names are fine (`melvyn`, `rapa pilot`). For stubborn ones, add a line to `glossary.txt`.

| Type | To get |
|---|---|
| `in:raftkv election` | only that project |
| `kind:video combat` | only code, doc, git, video, chat or note |
| `since:7d`, `since:monday` | only newer things |
| `"exact words"`, `-without` | exactly this, not that |
| `+ buy a mic stand` | adds it to my list |

Enter opens the file at the right line, or the commit or chat in the browser. Ctrl+Enter copies the piece with its place, to paste into a chat. **Still open** collects every `- [ ]` from all READMEs, notes and chats. Ticking there never changes a file.

## How it works

```
sources.py   finds what changed          private.py   removes secrets before anything is stored
pieces.py    cuts files into pieces      text.py      words, stems, sound-alikes
index.py     the search index on disk    meaning.py   text -> 256 numbers
search.py    question -> ten best        loops.py     what is still open
memory.pyw   the window                  claude_tools.py   Claude's side (MCP)
```

**The index** is written from scratch and works like a small Lucene. Words point to lists of pieces, packed into as few bytes as possible. Files are never changed once written: an update adds a new file and marks old pieces as dead, and small files get merged. `manifest.json` is swapped in one step, so a crash leaves the old memory or the new one, never half of one.

**The ranking** joins two lists: words (BM25F) and meaning (the average of ready-made word vectors from [WordLlama](https://github.com/dleemiller/WordLlama), MIT). They are joined by place, not by score.

## How good is it?

60 questions, written the way I'd really ask, each with known right answers. 30 were for tuning. The other 30 were looked at only once, at the end:

| | right answer first | in the first three | in the first ten |
|---|---|---|---|
| Counting matching words per file | 10 of 30 | 22 | 28 |
| Words only (BM25F) | 16 | 26 | 28 |
| Meaning only | 9 | 19 | 25 |
| **Both, as used** | **15** | **27** | **28** |

So meaning adds only a little on top of good word search. With 30 questions, one more or less is luck. It earns its place when the words don't match at all, and it costs about 7 ms.

Other numbers: 4,900 pieces from 640 files read in about 6 seconds, a typical search takes 20 ms, a look for changes 10 ms. Killed 100 times in the middle of writing, the memory was never broken.

## What it doesn't do

- claude.ai chats need an export now and then. There is no way to read them live.
- It only stores text. Pictures, PDFs and recordings are skipped.
- Files with secrets (`.env`, `api-key.txt`, `settings.txt`, `address-book.txt`…) are never read, and things that look like keys are cut out of the others. That catches known shapes, not every possible password.
- What Claude finds here is sent to Claude, like anything else in a chat.

## Tests

`python tests/test_memory.py` (17 seconds) and `python eval/run.py` for the exam above.

## Explain it back

- [ ] Why are index files never changed after they're written?
- [ ] What exactly happens if the power goes out while it's saving?
- [ ] Why does a rare word count more than a common one? What does BM25F add for long files?
- [ ] Why join the two lists by place and not by adding up the scores?
- [ ] Why were 30 of the 60 questions kept hidden until the end?
- [ ] Meaning alone scores much lower than words alone. Why keep it?
- [ ] Why are secrets removed before storing and not when showing results?
- [ ] How does the window keep reading while the update writes?
- [ ] A folder is on a drive that isn't plugged in. Why aren't its files forgotten?
- [ ] Why does the update run in a separate process?
