#!/usr/bin/env python3
"""fb_copilot_window.py - the first mate says something in a Copilot window the owner has open, live in that window.

Beside the Copilots fb_copilot.py starts itself: this one reaches a Copilot CLI session the owner has open in a terminal, by
its session id, as laptop.md does it with open Claude terminals. It goes through the firstboat extension of Copilot CLI
(copilot_window/extension.mjs), which runs inside the open session.

  python fb_copilot_window.py list                               the open windows that answer: session id, idle or busy
  python fb_copilot_window.py say SESSION_ID TEXT [--wait 120]   puts TEXT in the window as a user message, marked
                                                                 "[from the first mate]"; prints the answer to it only
  python fb_copilot_window.py answer SESSION_ID [--wait 0]       the answer to the last message, when say timed out
  python fb_copilot_window.py status                             installed or not, the folder, the windows
  python fb_copilot_window.py install [--yes]                    copies the extension into Copilot's extensions folder
  python fb_copilot_window.py remove                             deletes the files install put there, and nothing else

The answer of say and answer may quote documents Claude may not read: the first mate treats it as read --full of
fb_copilot.py. Only the answer to the first mate's own message comes back, nothing else of the conversation; when the owner
types in the window before the answer, it ends: {"state": "ended", "ended": "the owner typed in the window"}, no text.
Not done in --wait seconds: {"state": "working"}; answer gives it later. A second say while one waits is refused.

The extension listens on 127.0.0.1 with a secret key; the address and the key stand in <home>/copilot-windows/<session id>.json
(readable by the owner only) and are never printed. The window's permission prompts and settings stay the owner's: the
extension answers none and changes none.

Install: extensions of Copilot CLI are experimental. The owner turns them on himself and approves the launch himself.
firstboat never edits Copilot's settings, never turns extensions on and saves no approval. install without --yes changes
nothing and prints the command; the first mate passes --yes only after the owner said yes.

Exit codes: 0 ok, 2 bad input, 3 refused (wrong key, no --yes, a message waits), 4 a damaged file, 5 no window answers.
Python 3, standard library only; works on Windows and Linux.
"""

import argparse
import contextlib
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
from fb_common import BAD_INPUT, BAD_STATE, OK, REFUSED, UNREACHABLE, FirstboatError  # noqa: E402

WINDOWS = os.name == "nt"
SOURCE = os.path.join(HERE, "copilot_window", "extension.mjs")
FILES = ("extension.mjs",)            # what install puts in the folder, and all that remove takes away
SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
NOT_ON = ("No open Copilot window answers: the firstboat extension is not installed (fb_copilot_window.py install) or "
          "extensions are not turned on in Copilot, or the window was not started after the install.")
DEFAULT_WAIT = 120


def extensions_dir():
    """The firstboat folder among Copilot's user-level extensions (Copilot CLI 1.0.128): $COPILOT_HOME/extensions/firstboat when
    COPILOT_HOME is set, else ~/.copilot/extensions/firstboat; Copilot loads extension.mjs from it. FB_COPILOT_EXTENSIONS_DIR
    (tests) names it outright."""
    if os.environ.get("FB_COPILOT_EXTENSIONS_DIR"):
        return os.path.abspath(os.environ["FB_COPILOT_EXTENSIONS_DIR"])
    base = os.environ.get("COPILOT_HOME") or os.path.join(os.path.expanduser("~"), ".copilot")
    return os.path.abspath(os.path.join(base, "extensions", "firstboat"))


def windows_dir():
    return os.path.join(fb_common.home(), "copilot-windows")


def check_session(session):
    if not SESSION.fullmatch(session or ""):
        raise FirstboatError(BAD_INPUT, "not a session id: %r" % session)
    return session


def read_address(path):
    """The address file of a window; refused when others could read it (the key would not be secret)."""
    if not WINDOWS:
        info = os.stat(path)
        if info.st_mode & 0o077 or info.st_uid != os.getuid():
            raise FirstboatError(REFUSED, "%s can be read by others or is not the owner's: not used" % os.path.basename(path))
    try:
        line = json.loads(fb_common.read_text(path))
        if not isinstance(line, dict) or not all(key in line for key in ("host", "port", "key")):
            raise ValueError
    except ValueError:
        raise FirstboatError(BAD_STATE, "%s is damaged" % os.path.basename(path))
    return line


def drop_if_dead(path, line):
    """On Windows the CLI kills an extension at once and its address file (with its key) stays: a file whose port does not answer
    and whose process is gone is deleted. True when it went."""
    import fb_copilot
    pid = line.get("pid") if isinstance(line, dict) else None
    if isinstance(pid, int) and pid > 0 and not fb_copilot.alive(pid):
        with contextlib.suppress(OSError):
            os.remove(path)
            return True
    return False


def call(session, op, timeout=30, **fields):
    """One request to the extension in the window of session; its answer. UNREACHABLE when no window answers."""
    path = os.path.join(windows_dir(), check_session(session) + ".json")
    if not os.path.exists(path):
        raise FirstboatError(UNREACHABLE, NOT_ON if not glob.glob(os.path.join(windows_dir(), "*.json")) else
                             "No open Copilot window has the session %s (list shows those that answer)." % session)
    line = read_address(path)
    try:
        with socket.create_connection((line["host"], int(line["port"])), timeout=10) as sock:
            sock.settimeout(timeout)
            sock.sendall((json.dumps(dict(fields, key=line["key"], op=op)) + "\n").encode("utf-8"))
            raw = b""
            while not raw.endswith(b"\n"):
                piece = sock.recv(65536)
                if not piece:
                    break
                raw += piece
    except (OSError, ValueError) as error:
        dropped = drop_if_dead(path, line)
        raise FirstboatError(UNREACHABLE, "The Copilot window of %s does not answer (%s): it was closed, or Copilot ended the "
                                          "extension%s." % (session, type(error).__name__, "; its address file is deleted" if dropped else ""),
                             gone=True, dropped=dropped)
    try:
        reply = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise FirstboatError(UNREACHABLE, "The Copilot window of %s ended during the call." % session, gone=True)
    if not reply.get("ok"):
        raise FirstboatError(reply.get("code") or REFUSED, reply.get("error") or "refused",
                             **{k: v for k, v in reply.items() if k not in ("ok", "error", "code", "key")})
    reply.pop("key", None)
    return reply


# ---------------------------------------------------------------- the calls

def do_list(_args):
    windows, gone = [], []
    for path in sorted(glob.glob(os.path.join(windows_dir(), "*.json"))):
        session = os.path.basename(path)[:-len(".json")]
        try:
            hello = call(session, "hello", timeout=10)
            windows.append({"session": hello.get("session", session), "state": hello.get("state"), "waiting": hello.get("waiting")})
        except FirstboatError as error:
            if error.code != UNREACHABLE:
                raise
            if not error.extra.get("dropped"):
                gone.append(session)
    if not windows:
        raise FirstboatError(UNREACHABLE, NOT_ON, gone=gone) if gone else FirstboatError(UNREACHABLE, NOT_ON)
    record = {"ok": True, "windows": windows}
    if gone:
        record["gone"] = gone
        record["note"] = "gone: an address file whose window does not answer but whose process still lives; it is left as it is"
    fb_common.emit(record)
    return OK


def do_say(args):
    if not args.text.strip():
        raise FirstboatError(BAD_INPUT, "say needs a text")
    wait = max(0.0, float(args.wait))
    reply = call(args.session, "say", timeout=wait + 30, text=args.text, wait_seconds=wait)
    fb_common.emit(reply)
    return OK


def do_answer(args):
    wait = max(0.0, float(args.wait))
    fb_common.emit(call(args.session, "answer", timeout=wait + 30, wait_seconds=wait))
    return OK


def digest(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def installed():
    """{file: same as the one beside this script} of the files install puts in the folder and that are there."""
    found = {}
    for name in FILES:
        path = os.path.join(extensions_dir(), name)
        if os.path.isfile(path):
            found[name] = digest(path) == digest(os.path.join(HERE, "copilot_window", name))
    return found


def do_status(_args):
    found = installed()
    fb_common.emit({"ok": True, "installed": bool(found), "up_to_date": bool(found) and all(found.values()),
                    "folder": extensions_dir(), "windows": len(glob.glob(os.path.join(windows_dir(), "*.json"))),
                    "note": "Whether extensions are turned on in Copilot is the owner's to set and check; firstboat does not "
                            "read or change Copilot's settings."})
    return OK


def do_install(args):
    command = "%s %s install --yes" % (sys.executable, os.path.abspath(__file__))
    does = ("copies extension.mjs into %s (nothing else). Copilot's settings are not touched: extensions stay as the owner "
            "set them, and Copilot asks the owner to approve the launch. Undo: %s %s remove"
            % (extensions_dir(), sys.executable, os.path.abspath(__file__)))
    if not args.yes:
        raise FirstboatError(REFUSED, "Nothing installed: the owner runs this command or says yes to it.", command=command, does=does)
    os.makedirs(extensions_dir(), exist_ok=True)
    for name in FILES:
        shutil.copyfile(os.path.join(HERE, "copilot_window", name), os.path.join(extensions_dir(), name))
    fb_common.emit({"ok": True, "installed": list(FILES), "folder": extensions_dir(), "does": does,
                    "next": "The owner turns extensions on in Copilot himself if they are off, and opens a new Copilot window "
                            "(or resumes one): the extension starts there."})
    return OK


def do_remove(_args):
    removed = []
    for name in FILES:
        path = os.path.join(extensions_dir(), name)
        if os.path.isfile(path):
            os.remove(path)
            removed.append(name)
    with contextlib.suppress(OSError):
        os.rmdir(extensions_dir())    # only when empty: a file of someone else stays, and the folder with it
    fb_common.emit({"ok": True, "removed": removed, "folder": extensions_dir(), "folder_left": os.path.isdir(extensions_dir())})
    return OK


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fb_copilot_window.py", description="The first mate in an open Copilot window.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list").set_defaults(run=do_list)
    say = sub.add_parser("say")
    say.add_argument("session")
    say.add_argument("text")
    say.add_argument("--wait", type=float, default=DEFAULT_WAIT)
    say.set_defaults(run=do_say)
    answer = sub.add_parser("answer")
    answer.add_argument("session")
    answer.add_argument("--wait", type=float, default=0)
    answer.set_defaults(run=do_answer)
    sub.add_parser("status").set_defaults(run=do_status)
    install = sub.add_parser("install")
    install.add_argument("--yes", action="store_true", help="the owner said yes")
    install.set_defaults(run=do_install)
    sub.add_parser("remove").set_defaults(run=do_remove)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        if stop.code:
            fb_common.emit({"ok": False, "error": "bad arguments (see the top of fb_copilot_window.py)"})
            return BAD_INPUT
        return OK
    if args.command in ("say", "answer", "install", "remove"):
        fb_common.refuse_at_night("fb_copilot_window.py " + args.command)   # the owner's windows wait for /ahoy too
    return args.run(args)


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
