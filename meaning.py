"""Finding things by meaning, not only by word: "laptop is slow" should find "stutter".

Every word piece has a list of 256 numbers that says what it is about. The meaning of a text
is the average of its word pieces. That is far simpler than a big language model, but it needs
no GPU, 16 MB of memory, and about a millisecond per text. Your games never notice it.

The numbers come from WordLlama (MIT licence). get_model.py downloads them once.
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPACE = "\u2581"
JOINED = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|_|[^\w\s]")          # wakeWord -> wake Word, and signs are only noise here


class Tokenizer:
    """Byte-pair encoding: start from single letters and keep joining the pair with the best rank."""

    def __init__(self, file: Path):
        m = json.loads(file.read_text(encoding="utf-8"))["model"]
        self.vocab = m["vocab"]
        self.rank = {pair if isinstance(pair, str) else " ".join(pair): i for i, pair in enumerate(m["merges"])}        # "er s" -> how early they join
        self.seen = {}

    def word(self, w):
        got = self.seen.get(w)
        if got is None:
            parts = list(w)
            while len(parts) > 1:
                best = min((self.rank.get(f"{a} {b}", 1 << 30), i) for i, (a, b) in enumerate(zip(parts, parts[1:])))
                if best[0] == 1 << 30:
                    break
                i = best[1]
                parts[i:i + 2] = [parts[i] + parts[i + 1]]
            got = []
            for p in parts:
                n = self.vocab.get(p)
                got += [n] if n is not None else [self.vocab[f"<0x{b:02X}>"] for b in p.encode("utf-8", "replace")]
            if len(self.seen) < 200_000:
                self.seen[w] = got
        return got

    def ids(self, text):
        return [n for w in text.split() for n in self.word(SPACE + w)]        # spaces and line breaks mean nothing here

    def common(self, w):
        """Is it an everyday word? Those have a number of their own; names like Warudo fall apart into pieces."""
        return len(self.word(SPACE + w)) == 1


class Meaning:
    name = "wordllama-256"

    def __init__(self, folder: Path = HERE / "model"):
        try:
            import numpy as np
        except ImportError:                         # run.bat puts it here when your Python has none
            sys.path.append(str(HERE / "lib"))
            import numpy as np
        self.np = np
        file = folder / "l2_supercat_256.safetensors"
        with open(file, "rb") as f:
            size = struct.unpack("<Q", f.read(8))[0]
            shape = json.loads(f.read(size))["embedding.weight"]["shape"]
        self.table = np.memmap(file, dtype=np.float16, mode="r", offset=8 + size, shape=tuple(shape))
        self.tok = Tokenizer(folder / "l2_supercat_tokenizer_config.json")
        self.dim = shape[1]

    def one(self, text):
        np = self.np
        ids = self.tok.ids(JOINED.sub(" ", text[:4000]))
        if not ids:
            return np.zeros(self.dim, np.float32)
        v = self.table[ids].astype(np.float32).mean(axis=0)
        return v / (np.linalg.norm(v) or 1)

    def many(self, texts) -> bytes:
        return b"".join(self.one(t).astype(self.np.float16).tobytes() for t in texts)


def load():
    """The model, or None when it (or numpy) is not there. Then the search uses words only."""
    try:
        return Meaning()
    except (ImportError, OSError, ValueError, KeyError):
        return None
