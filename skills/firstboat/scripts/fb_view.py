#!/usr/bin/env python3
"""fb_view.py - open the live view of the boats: one window, one pane per running boat, the board below.

  python fb_view.py            the view the setting names. Without a setting: Python alone, in a new normal terminal window.
                               It needs nothing extra. One JSON line.
  python fb_view.py --set wezterm   the setting: from now on WezTerm (the nicer view, when installed). --set python: back.
  python fb_view.py --wezterm  WezTerm for this call only: opens the window, or brings the open one to the front
  python fb_view.py --plain    Python for this call only, although the setting says wezterm
  python fb_view.py --here     the Python view in the terminal this is typed into; q leaves

The setting `view` (python or wezterm) is in firstboat's state file, never in the project. A broken or unknown value means
python, and the JSON line says so under "setting". With wezterm set but not installed: python and a hint.
Its input line sends text only: the live view cannot answer a dialog of Claude. For that the owner opens a new terminal on the boat's
desktop (fb_boat.py view) or on Boat's own web page, and presses the key there. The terminal that shows Claude there already only looks.
A window of the other kind that is open already stays the only one: a call without --wezterm or --plain opens no second.

The view follows the boats by itself (../view/board.py, ../view/plain.py). It only reads: closing it stops no boat.
Its files are in <state folder>/view: view.json (the process of the open WezTerm window), glass.png, panes.txt (which
pane a key goes to), plain.json (the process of the Python view), wezterm.log, board.log.
Exit 2 when no window can be opened: the error names the line to type. Nothing is downloaded.
"""

import argparse
import contextlib
import glob
import json
import os
import shlex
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
import plain

WINDOWS = os.name == "nt"
EXE = ".exe" if WINDOWS else ""
FONT = "Hack Nerd Font"
MISSING = ("WezTerm is not installed. It is optional: https://wezterm.org/installation "
           "(Windows: winget install wez.wezterm, macOS: brew install --cask wezterm)")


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
    if sys.platform.startswith("linux"):   # no ps needed (a minimal container has none)
        try:
            after = fb_common.read_text("/proc/%d/stat" % pid).rpartition(")")[2].split()
            return None if after[0] == "Z" else "%s %s" % (after[19], fb_common.read_text("/proc/%d/comm" % pid).strip())
        except (OSError, IndexError):
            return None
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
               FIRSTBOAT_PANES=os.path.join(folder, "panes.txt"), FIRSTBOAT_FOCUS=os.path.join(folder, "focus.txt"))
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


# ---------------------------------------------------------------- without WezTerm

def line_to_type():
    """What the user types into any terminal to see the view there."""
    return '%s "%s" --here' % ("python" if WINDOWS else "python3", os.path.abspath(__file__).replace("\\", "/"))


def terminal_windows():
    """The ways to open a normal terminal window that runs the view, best first: (command, options for Popen).
    The state folder goes along as an argument: a terminal that is already running starts new windows with its own environment."""
    view_here = [sys.executable, "-X", "utf8", os.path.abspath(__file__), "--here", "--home", fb_common.home()]
    if WINDOWS:
        if shutil.which("wt"):   # for Windows Terminal a ; starts a second command
            yield [shutil.which("wt"), "-w", "new", "--maximized", "new-tab", "--title", "firstboat"] + [part.replace(";", "\\;") for part in view_here], {}
        yield view_here, {"creationflags": 0x10}   # CREATE_NEW_CONSOLE
    elif sys.platform == "darwin":
        script = shlex.join(view_here).replace("\\", "\\\\").replace('"', '\\"')
        yield ["osascript", "-e", 'tell application "Terminal" to do script "%s"' % script, "-e", 'tell application "Terminal" to activate'], {}
    elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        for name, option in (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("ptyxis", "--"), ("konsole", "-e"), ("xfce4-terminal", "-x"),
                             ("alacritty", "-e"), ("kitty", "--"), ("foot", "--"), ("xterm", "-e")):
            if shutil.which(name):
                yield [shutil.which(name), option] + view_here, {"start_new_session": True}


def open_terminal(record, wait=8):
    """Open the view in a terminal window. It counts as open when the view itself says so in `record`. Returns its process id."""
    for command, options in terminal_windows():
        try:
            child = subprocess.Popen(command, cwd=os.path.expanduser("~"), **dict({} if "creationflags" in options else {
                "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}, **options))
        except OSError:
            continue
        end = time.time() + wait
        while time.time() < end:
            if open_window(record):
                return open_window(record)
            if child.poll():
                break   # this terminal does not start: try the next one
            time.sleep(0.1)
        else:
            break       # it runs or handed over, but shows nothing: a second window would not help
    raise FirstboatError(BAD_INPUT, "no terminal window could be opened. Type this into any terminal to see the boats there: " + line_to_type())


def here(record):
    """The view in this terminal. While it runs, `record` says so to a second call."""
    fb_common.write_text(record, json.dumps({"pid": os.getpid(), "identity": identity(os.getpid())}) + "\n")
    try:
        plain.main()
    finally:
        with contextlib.suppress(OSError, ValueError, KeyError):
            if json.loads(fb_common.read_text(record))["pid"] == os.getpid():
                os.remove(record)


def plain_view(names, hint=""):
    record = os.path.join(fb_common.folder("view"), "plain.json")
    with fb_common.locked(record):
        pid = open_window(record)
        said = {"view": "open already in a terminal window" if pid else "opened in a terminal window", "boats": names, "pid": pid or open_terminal(record)}
    return dict(said, hint=hint) if hint else said


# ---------------------------------------------------------------- the setting

KINDS = ("python", "wezterm")


def view_setting(state):
    """(kind, complaint): what the setting says; python, and a complaint, when the value is none of KINDS."""
    value = state["settings"].get("view", "python")
    if value in KINDS:
        return value, ""
    return "python", "the setting view is %r, not python or wezterm: Python is used. Set it with fb_view.py --set wezterm or --set python" % (value,)


def set_view(value):
    with fb_common.change() as state:
        state["settings"]["view"] = value
    said = {"view_setting": value}
    if value == "wezterm":
        try:
            find_wezterm()
        except FirstboatError as missing:
            said["hint"] = "the setting is saved, but " + str(missing) + ". Until then the Python view opens"
    return said


# ---------------------------------------------------------------- one call

def view(way=None):
    """way: "python" or "wezterm" for this call only, or None for the setting."""
    state = fb_common.load()
    names = [boat["name"] for boat in boats.crew(state)]
    folder = fb_common.folder("view")
    record, front = os.path.join(folder, "view.json"), os.path.join(folder, "front")
    kind, complaint = view_setting(state)
    extra = {"setting": complaint} if complaint and not way else {}
    kind = way or kind
    if not way:   # a window of the other kind that is open stays the only one
        other = open_window(record) if kind == "python" else open_window(os.path.join(folder, "plain.json"))
        if other:
            extra["hint"] = "the view is set to %s, but a window of the other kind is open: close it, and the next call opens the set one" % kind
            kind = "wezterm" if kind == "python" else "python"
    if kind == "python":
        return dict(plain_view(names), **extra)
    with fb_common.locked(record):   # two calls at the same moment open one window
        pid = open_window(record)
        if pid:
            return dict({"view": "front" if bring_to_front(pid, front) else "open, but it did not come to the front", "boats": names, "pid": pid}, **extra)
        try:
            wezterm = find_wezterm()
        except FirstboatError as missing:
            return dict(plain_view(names), **dict(extra, hint=str(missing)))
        with contextlib.suppress(FileNotFoundError):
            os.remove(front)
        pid = start(wezterm, folder)
        fb_common.write_text(record, json.dumps({"pid": pid, "identity": identity(pid)}) + "\n")
    return dict({"view": "opened", "boats": names, "pid": pid}, **extra)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fb_view.py", description="Open the live view of the boats, or bring it to the front. "
                                     "Python alone is the standard; WezTerm only when the setting (--set wezterm) says so. "
                                     "The live view cannot answer a dialog of Claude: for that the owner opens a new terminal on the boat's desktop "
                                     "(fb_boat.py view) and presses the key there.")
    way = parser.add_mutually_exclusive_group()
    way.add_argument("--plain", action="store_true", help="Python in a normal terminal window, for this call, although the setting says wezterm")
    way.add_argument("--wezterm", action="store_true", help="WezTerm for this call only, although the setting says python")
    way.add_argument("--here", action="store_true", help="the Python view in this terminal; q leaves")
    way.add_argument("--set", choices=KINDS, metavar="python|wezterm", help="save which view opens from now on; python is the standard")
    parser.add_argument("--home", help="the state folder, when the environment does not name it")
    args = parser.parse_args(argv)
    if args.home:
        os.environ["FIRSTBOAT_HOME"] = args.home
    if args.here:
        here(os.path.join(fb_common.folder("view"), "plain.json"))
        return 0
    if args.set:
        fb_common.emit(dict({"ok": True}, **set_view(args.set)))
        return 0
    fb_common.emit(dict({"ok": True}, **view("wezterm" if args.wezterm else "python" if args.plain else None)))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
