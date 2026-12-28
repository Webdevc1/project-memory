"""Starts the search window without a black window. run.bat calls this.
--sign-in     also start it, hidden, every time you sign in to Windows
--no-sign-in  stop doing that"""
import importlib
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
AT_SIGN_IN = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/ProjectMemory.cmd"
pyw = Path(sys.executable).with_name("pythonw.exe")
pyw = pyw if pyw.exists() else Path(sys.executable)


def numpy_works():
    if str(HERE / "lib") not in sys.path:
        sys.path.append(str(HERE / "lib"))
    importlib.invalidate_caches()
    return subprocess.run([sys.executable, "-c", f"import sys; sys.path.append({str(HERE / 'lib')!r}); import numpy"], capture_output=True).returncode == 0


if "--no-sign-in" in sys.argv:
    AT_SIGN_IN.unlink(missing_ok=True)
    print("It no longer starts by itself.")
    sys.exit()
if not numpy_works():
    print("One time only: fetching numpy (about 15 MB) into the lib folder here…")
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--upgrade", "--disable-pip-version-check", "--target", str(HERE / "lib"), "numpy"])
    if not numpy_works():
        print("numpy could not be installed. The search still works, but only by words, not by meaning.")
if not (HERE / "model" / "l2_supercat_256.safetensors").exists():
    import get_model
    get_model.main()
if "--sign-in" in sys.argv:
    AT_SIGN_IN.parent.mkdir(parents=True, exist_ok=True)
    AT_SIGN_IN.write_text(f'@start "" "{pyw}" "{HERE / "memory.pyw"}" --hidden\n', encoding="utf-8")
    print("It now starts by itself when you sign in. Ctrl+Alt+M opens it.")
subprocess.Popen([str(pyw), str(HERE / "memory.pyw")], cwd=str(HERE), creationflags=0x8 | 0x200, close_fds=True)
print("Project memory is running. Ctrl+Alt+M opens it from anywhere.")
