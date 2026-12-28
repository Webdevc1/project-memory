"""The few things the window asks Windows: one copy only, a shortcut that works everywhere, a dark title bar.
On anything else than Windows they simply do nothing."""
import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ON = sys.platform == "win32"
NAME = "The5Seas.ProjectMemory"
_event = None
if ON:
    from ctypes import wintypes as W
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32.CreateEventW.restype = W.HANDLE
    k32.CreateEventW.argtypes = [ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
    k32.SetEvent.argtypes = k32.CloseHandle.argtypes = [W.HANDLE]
    k32.GetCurrentProcess.restype = W.HANDLE
    k32.SetProcessWorkingSetSize.argtypes = [W.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
    k32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    u32.GetParent.argtypes, u32.GetParent.restype = [W.HWND], W.HWND


def first_copy() -> bool:
    """False when it is already running. Then the running one is told to show itself."""
    global _event
    if not ON:
        return True
    _event = k32.CreateEventW(None, False, False, NAME)
    if ctypes.get_last_error() == 183:                          # it existed already
        k32.SetEvent(_event)
        return False
    return True


def let_go():
    """Give the event back, so that a fresh copy of me can take over."""
    if _event:
        k32.CloseHandle(_event)


def rest():
    """Nothing to do for a while: let Windows use the memory for something else until I am needed."""
    if ON:
        k32.SetProcessWorkingSetSize(k32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))


def called() -> bool:
    """Did a second copy ask me to show myself?"""
    return bool(_event) and k32.WaitForSingleObject(_event, 0) == 0


def looks():
    if ON:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(NAME)
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (OSError, AttributeError):
            pass


def dark_title(root):
    if ON:
        try:
            yes = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(W.HWND(u32.GetParent(root.winfo_id())), 20, ctypes.byref(yes), 4)
        except (OSError, AttributeError):
            pass


def keys(text):
    """Ctrl+Alt+M -> (which held keys, which key)"""
    held, key = 0, 0
    for p in text.upper().replace(" ", "").split("+"):
        if p in ("ALT", "CTRL", "SHIFT", "WIN"):
            held |= {"ALT": 1, "CTRL": 2, "SHIFT": 4, "WIN": 8}[p]
        elif p == "SPACE":
            key = 0x20
        elif len(p) == 1 and p.isalnum():
            key = ord(p)
        elif p[:1] == "F" and p[1:].isdigit() and 1 <= int(p[1:]) <= 24:
            key = 0x6F + int(p[1:])
    return (held, key) if held and key else None


def shortcut(text, pressed, failed=lambda: None):
    """Calls pressed() whenever the shortcut is used, in any app."""
    want = keys(text)
    if not ON or not want:
        return

    def wait():
        for _ in range(20):                                 # an older copy of me may need a moment to let go of it
            if u32.RegisterHotKey(None, 1, want[0] | 0x4000, want[1]):      # 0x4000: holding it down counts once
                break
            time.sleep(0.25)
        else:
            failed()
            return
        msg = W.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:
                pressed()
    threading.Thread(target=wait, daemon=True).start()


def _code():
    for base in ("LOCALAPPDATA", "ProgramFiles"):
        for tail in ("Programs/Microsoft VS Code/Code.exe", "Microsoft VS Code/Code.exe"):
            p = Path(os.environ.get(base, "")) / tail
            if os.environ.get(base) and p.is_file():
                return str(p)
    return None


def show_file(path: Path, line=0):
    """Opens it to read, in VS Code or Notepad. A .bat is shown, never run."""
    if not path.is_file():
        return False
    code = _code() if ON else None
    if code:
        subprocess.Popen([code, "-g", f"{path}:{max(1, line)}"], close_fds=True)
    elif ON:
        subprocess.Popen(["notepad.exe", str(path)], close_fds=True)
    return True
