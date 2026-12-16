#!/usr/bin/env python3
"""fb_view.py - open the live view of the boats: one WezTerm window, one pane per running boat, the board below.

  python fb_view.py    opens it, or brings the open one to the front. One JSON line.

The window follows the boats by itself (../view/board.py). It only reads: closing it stops no boat.
Its files are in <state folder>/view: view.json (the process of the open window), glass.png, panes.txt (which
pane a key goes to), wezterm.log, board.log.
Exit 2 when WezTerm is not there; nothing is downloaded.
"""

import argparse
import contextlib
import glob
import json
import os
import shutil
import subprocess
import sys
import time

import fb_common
from fb_common import BAD_INPUT, UNREACHABLE, FirstboatError

VIEW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "view")
sys.path.insert(0, VIEW)
import boat as boats
import glass

WINDOWS = os.name == "nt"
EXE = ".exe" if WINDOWS else ""
FONT = "Hack Nerd Font"
MISSING = ("WezTerm is not installed, so there is no live view; the boats run without it. Get it from https://wezterm.org/installation "
           "(Windows: winget install wez.wezterm, macOS: brew install --cask wezterm), then run this again")


# ---------------------------------------------------------------- what is installed

def wezterm_folders():
    """Where WezTerm may be, best first."""
    for name in ("wezterm-gui", "wezterm"):
        found = shutil.which(name)
        if found:
            yield os.path.dirname(os.path.abspath(found))
            yield os.path.dirname(os.path.realpath(found))
    if WINDOWS:
        for base, rest in (("LOCALAPPDATA", ("Programs", "WezTerm")), ("ProgramFiles", ("WezTerm",)), ("ProgramW6432", ("WezTerm",)),
                           ("ProgramFiles(x86)", ("WezTerm",))):
            if os.environ.get(base):
                yield os.path.join(os.environ[base], *rest)
    else:
        for folder in ("/Applications/WezTerm.app/Contents/MacOS", "~/Applications/WezTerm.app/Contents/MacOS", "/usr/bin", "/usr/local/bin",
                       "/opt/homebrew/bin", "~/.local/bin"):
            yield os.path.expanduser(folder)


def find_wezterm():
    """The folder that holds both programs of WezTerm: the window and the command line."""
    for folder in wezterm_folders():
        if all(os.path.isfile(os.path.join(folder, name + EXE)) for name in ("wezterm-gui", "wezterm")):
            return folder
    raise FirstboatError(BAD_INPUT, MISSING)


def find_font(wezterm):
    """(found, folder): the folder is named only when it lies beside WezTerm; the system's fonts WezTerm finds itself."""
    for folder in (os.path.join(wezterm, "fonts"), os.path.join(wezterm, "firstboat", "fonts")):
        if glob.glob(os.path.join(glob.escape(folder), "HackNerdFont-Regular.*")):
            return True, folder
    if WINDOWS:
        system = [os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts"),
                  os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    else:
        system = [os.path.expanduser(path) for path in ("~/Library/Fonts", "/Library/Fonts", "~/.local/share/fonts", "~/.fonts",
                                                        "/usr/share/fonts", "/usr/local/share/fonts")]
    return any(glob.glob(os.path.join(glob.escape(folder), "**", "HackNerdFont-Regular.*"), recursive=True) for folder in system), ""


def background(out):
    """The path of the computed background, or "" for the plain one: no wallpaper, no Pillow, an unreadable picture."""
    try:
        source = glass.wallpaper()
        if source:
            glass.make(source, out)
            return out
    except Exception:   # decoration only: whatever Pillow raises, the view opens without it
        pass
    return ""


# ---------------------------------------------------------------- the open window

def identity(pid):
    """Program and start time of a running process, or None. A number used again by another program gives another identity."""
    if not WINDOWS:
        done = subprocess.run(["ps", "-o", "stat=,lstart=,comm=", "-p", str(pid)], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
        words = done.stdout.split()
        return " ".join(words[1:]) if words and not words[0].startswith("Z") else None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, wintypes.DWORD(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    handle = wintypes.HANDLE(handle)
    try:
        code, size, name = wintypes.DWORD(), wintypes.DWORD(32768), ctypes.create_unicode_buffer(32768)
        times = [wintypes.FILETIME() for _ in range(4)]
        known = (kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259   # 259: still running
                 and kernel.GetProcessTimes(handle, *[ctypes.byref(value) for value in times])
                 and kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)))
        return "%s %d" % (os.path.basename(name.value).lower(), (times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) if known else None
    finally:
        kernel.CloseHandle(handle)


def open_window(record):
    """The process id of the window that this file opened and that is still there, or None."""
    try:
        saved = json.loads(fb_common.read_text(record))
        pid, who = int(saved["pid"]), saved["identity"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pid if who and identity(pid) == who else None


def restore(pid):
    """Windows: a minimised window comes back in its old size. Elsewhere asking for the focus does that."""
    if not WINDOWS:
        return
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32")

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        owner, window = wintypes.DWORD(), wintypes.HWND(window)
        user.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(window) and user.IsIconic(window):
            user.ShowWindowAsync(window, 9)   # SW_RESTORE
        return True

    user.EnumWindows(look, 0)


def in_front(pid):
    """Is the window the one the user types into? Only Windows says so; elsewhere the window's own word counts."""
    if not WINDOWS:
        return True
    import ctypes
    from ctypes import wintypes
    user, owner = ctypes.WinDLL("user32"), wintypes.DWORD()
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId(wintypes.HWND(user.GetForegroundWindow()), ctypes.byref(owner))
    return owner.value == pid


def bring_to_front(pid, front, wait=5):
    """The window looks for this file twice a second, asks for the focus and takes it away. False when it did not come."""
    restore(pid)
    fb_common.write_text(front, "front")
    end = time.time() + wait
    while time.time() < end:
        if not os.path.exists(front) and in_front(pid):
            return True
        time.sleep(0.1)
    with contextlib.suppress(OSError):
        os.remove(front)
    return False


# ---------------------------------------------------------------- open

def environment(wezterm, folder):
    font, font_folder = find_font(wezterm)
    env = {key: value for key, value in os.environ.items() if not key.startswith("WEZTERM_")}   # the caller may sit in a WezTerm itself
    env.update(PYTHONUTF8="1", FIRSTBOAT_HOME=fb_common.home(), FIRSTBOAT_PYTHON=sys.executable, FIRSTBOAT_WEZTERM=os.path.join(wezterm, "wezterm" + EXE),
               FIRSTBOAT_BOARD=os.path.join(VIEW, "board.py"), FIRSTBOAT_FONT=FONT if font else "", FIRSTBOAT_FONT_DIR=font_folder,
               FIRSTBOAT_GLASS=background(os.path.join(folder, "glass.png")), FIRSTBOAT_FRONT=os.path.join(folder, "front"),
               FIRSTBOAT_PANES=os.path.join(folder, "panes.txt"))
    return env


def start(wezterm, folder):
    """Start the window on its own, so that it outlives this call. Returns its process id."""
    command = [os.path.join(wezterm, "wezterm-gui" + EXE), "--config-file", os.path.join(VIEW, "boats.lua"), "start", "--always-new-process"]
    apart = {"creationflags": 0x8 | 0x200} if WINDOWS else {"start_new_session": True}   # DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP
    path = os.path.join(folder, "wezterm.log")
    with open(path, "w", encoding="utf-8") as log:
        child = subprocess.Popen(command, env=environment(wezterm, folder), cwd=os.path.expanduser("~"), stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, **apart)
    try:
        code = child.wait(2)
    except subprocess.TimeoutExpired:
        child.returncode = 0   # it goes on without us: no warning about a child left running
        return child.pid
    raise FirstboatError(UNREACHABLE, "the window closed at once (exit code %s); see %s" % (code, path))


def view():
    names = [boat["name"] for boat in boats.crew(fb_common.load())]
    folder = fb_common.folder("view")
    record, front = os.path.join(folder, "view.json"), os.path.join(folder, "front")
    with fb_common.locked(record):   # two calls at the same moment open one window
        pid = open_window(record)
        if pid:
            return {"view": "front" if bring_to_front(pid, front) else "open, but it did not come to the front", "boats": names, "pid": pid}
        wezterm = find_wezterm()
        with contextlib.suppress(FileNotFoundError):
            os.remove(front)
        pid = start(wezterm, folder)
        fb_common.write_text(record, json.dumps({"pid": pid, "identity": identity(pid)}) + "\n")
    return {"view": "opened", "boats": names, "pid": pid}


def main(argv=None):
    argparse.ArgumentParser(prog="fb_view.py", description="Open the live view of the boats, or bring it to the front.").parse_args(argv)
    fb_common.emit(dict({"ok": True}, **view()))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
