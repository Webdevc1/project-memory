"""Fetches the small word model (16 MB) into model/. Only needed on a new computer: it is not on GitHub.

It is WordLlama by Lee Miller, MIT licence, taken out of its package on PyPI. The checksums make
sure it is exactly the file this was tested with."""
import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "model"
FROM = "https://files.pythonhosted.org/packages/bc/3d/4917a64f871b1c7404ff62653cac905279b6c422986720e98ff58c654342/wordllama-0.4.0.post1-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"
FILES = {"l2_supercat_256.safetensors": "64b47a2dc493cb8e85944076601189739852d7b64e0e1eedcb1937a251cd9fd5",
         "l2_supercat_tokenizer_config.json": "93248f2a9ec36c7b35f700a033d5f36228aae48db61aee31007fa49062cdeb68"}


def main():
    try:
        print("Fetching the word model (16 MB)…")
        with urllib.request.urlopen(FROM, timeout=60) as r:
            package = zipfile.ZipFile(io.BytesIO(r.read()))
        FOLDER.mkdir(exist_ok=True)
        for name, want in FILES.items():
            data = package.read(next(n for n in package.namelist() if n.endswith("/" + name)))
            if hashlib.sha256(data).hexdigest() != want:
                raise ValueError(f"{name} is not the file I expected")
            (FOLDER / name).write_bytes(data)
        print("Done.")
    except (OSError, ValueError, StopIteration, zipfile.BadZipFile) as e:
        print(f"Could not fetch it ({e}). The search still works, but only by words, not by meaning.")


if __name__ == "__main__":
    main()
