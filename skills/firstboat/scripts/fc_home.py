#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fc_home.py - the operational home of a firstboat session, and the small tools every secondmate script shares.
From bin/fm-wake-lib.sh (locks), bin/fm-home-seed.sh (path checks), bin/fm-send.sh (the durable half) and the
FM_HOME header that every firstmate script repeats. No command of its own; it is imported.

A home is one folder with data/, state/, config/ and projects/. Which one a script works on:
  1. --home, 2. FC_HOME, 3. the nearest folder at or above the current one that holds .fc-secondmate-home,
  4. <Claude config dir>/firstclaude, the folder the main firstboat already keeps its registry in.
FC_DATA_OVERRIDE, FC_STATE_OVERRIDE and FC_CONFIG_OVERRIDE name one of the folders alone, as in firstmate.

fc_text.locked is not used for the locks here: it takes a lock over after 30 s, and a hand-over or a restart may
hold one longer. lock() asks instead whether the process that took it still lives (fc_launch.probe).

Python 3, standard library only.
"""

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_launch  # type: ignore[import-not-found]  # noqa: E402
import fc_projects  # type: ignore[import-not-found]  # noqa: E402

MARKER = ".fc-secondmate-home"
PARENT_MARKER = ".fc-secondmate-parent"
ID_RE = re.compile(r"[A-Za-z0-9._-]+")
FROM_FIRSTBOAT = "[fc-from-firstboat]\u2063"
FOLDERS = ("data", "state", "config", "projects")


class Refused(Exception):
    """Nothing was done; the message says why. code is the exit code."""

    def __init__(self, message, code=1):
        Exception.__init__(self, message)
        self.message = message
        self.code = code


def find_home(given=None):
    if given:
        return os.path.abspath(given)
    if os.environ.get("FC_HOME"):
        return os.path.abspath(os.environ["FC_HOME"])
    folder = os.getcwd()
    while True:
        if os.path.lexists(os.path.join(folder, MARKER)):
            return folder
        above = os.path.dirname(folder)
        if above == folder:
            return os.path.join(os.path.abspath(fc_projects.config_dir()), "firstclaude")
        folder = above


class Home(object):
    """The paths of one home. overrides=False for a home that is not the active one."""

    def __init__(self, path=None, overrides=True):
        self.path = find_home(path)

        def part(name):
            given = os.environ.get("FC_%s_OVERRIDE" % name.upper()) if overrides else None
            return os.path.abspath(given) if given else os.path.join(self.path, name)

        self.data, self.state, self.config = part("data"), part("state"), part("config")
        self.projects = os.path.join(self.path, "projects")
        self.registry = os.path.join(self.data, "secondmates.md")
        self.backlog = os.path.join(self.data, "backlog.md")

    def meta(self, task):
        return os.path.join(self.state, task + ".meta")

    def status(self, task):
        return os.path.join(self.state, task + ".status")


def valid_id(value):
    """A path-safe id: [A-Za-z0-9._-], no leading dot."""
    return isinstance(value, str) and bool(ID_RE.fullmatch(value)) and not value.startswith(".")


# ------------------------------------------------------------------- paths


def resolved(path):
    """The real absolute path, also of one that does not exist yet (canonical_path_for_check)."""
    return os.path.realpath(path)


def key(path):
    return os.path.normcase(resolved(path))


def same(a, b):
    return key(a) == key(b)


def is_ancestor(a, b):
    """True when a holds b (and is not b)."""
    a, b = key(a), key(b)
    return a != b and b.startswith(a.rstrip(os.sep) + os.sep)


def is_root(path):
    path = resolved(path)
    return os.path.dirname(path) == path


# ------------------------------------------------------------------- files


def regular(path):
    """A plain file, never a symlink."""
    return os.path.isfile(path) and not os.path.islink(path)


def read(path):
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as handle:
        return handle.read()


def lines(path):
    """The lines of a file split on a line feed only, without a carriage return at the end."""
    text = read(path)
    found = text.split("\n")
    if found and found[-1] == "":
        found.pop()
    return [line[:-1] if line.endswith("\r") else line for line in found]


def write(path, text, mode=None):
    """The whole file through a temp file beside it and one rename."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
            handle.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def append(path, line):
    with open(path, "a", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        handle.write(line + "\n")


def remove(path):
    """Remove a file; a missing one is fine, any other error passes through."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)


def get(path, name):
    """The last value of name= in a key=value file (fm_meta_get), "" when there is none."""
    if not regular(path):
        return ""
    value = ""
    for line in lines(path):
        if line.startswith(name + "="):
            value = line[len(name) + 1:]
    return value


def put(path, **values):
    """Rewrite the named keys of a key=value file, every other line kept."""
    kept = [line for line in (lines(path) if os.path.isfile(path) else []) if line.split("=", 1)[0] not in values]
    write(path, "\n".join(kept + ["%s=%s" % pair for pair in values.items()]) + "\n", 0o600)


def sha256(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


# ------------------------------------------------------------------- locks


class Busy(Refused):
    """Another live process holds the lock."""


HALF_WRITTEN = 5.0


def holder_gone(path):
    """True when the process that took the lock is proven gone. A lock without a readable pid counts as held while it is young."""
    try:
        words = read(path).split(" ", 1)
        age = time.time() - os.path.getmtime(path)
    except OSError:
        return False
    if not words[0].strip().isdigit():
        return age > HALF_WRITTEN
    alive, token = fc_launch.probe(int(words[0]))
    if alive is False:
        return True
    was = words[1].strip() if len(words) > 1 else ""
    return bool(alive and was and token and was != token)


def try_lock(path):
    """Take the lock file or return False at once."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for _ in range(3):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            if not holder_gone(path):
                return False
            aside = "%s.stale.%d" % (path, os.getpid())
            try:
                os.rename(path, aside)
            except OSError:
                continue
            if not holder_gone(aside):  # another process took it between the look and the rename: give it back
                with contextlib.suppress(OSError):
                    os.link(aside, path)
                remove(aside)
                return False
            remove(aside)
            continue
        with os.fdopen(handle, "w", encoding="utf-8") as opened:
            opened.write("%d %s\n" % (os.getpid(), fc_launch.probe(os.getpid())[1] or ""))
        return True
    return False


def unlock(path):
    with contextlib.suppress(OSError):
        os.remove(path)


@contextlib.contextmanager
def lock(path, wait=None):
    """Hold a lock file. wait: seconds until Busy; None waits as long as the holder lives, 0 asks once."""
    deadline = None if wait is None else time.time() + wait
    while not try_lock(path):
        if deadline is not None and time.time() >= deadline:
            raise Busy("%s is held by another process" % path)
        time.sleep(0.05)
    try:
        yield
    finally:
        unlock(path)


def registry_lock(state):
    return os.path.join(state, ".secondmate-registry.lock")


def handoff_lock(state, mate):
    return os.path.join(state, ".backlog-handoff-%s.lock" % mate)


def liveness_lock(state, mate):
    return os.path.join(state, ".secondmate-liveness-%s.lock" % mate)


# ----------------------------------------------------------------- sending


def mark(text):
    """The text with the from-firstboat marker in front, once."""
    return text if text.startswith(FROM_FIRSTBOAT) else FROM_FIRSTBOAT + text


def send(mate_home, text, request_id=None):
    """Put one message into the mate's own inbox and ring it there: fb_inbox.py note, run for the mate's home.

    fm-send.sh typed into a tmux pane; a laptop terminal takes no typing, so the durable inbox is the whole way.
    The note is saved and one wake appended in the mate's home, and request_id makes a second send of the same
    request the same note. Returns (sent, what it said)."""
    script = os.environ.get("FC_INBOX_SCRIPT") or os.path.join(HERE, "fb_inbox.py")
    if not os.path.isfile(script):
        return False, "fb_inbox.py is not installed beside the secondmate scripts"
    argv = [sys.executable, script, "note", "--repo", mate_home, "--source", "firstboat"] + (["--request-id", request_id] if request_id else []) + ["-"]
    env = {name: value for name, value in os.environ.items() if not (name.startswith("FC_") and name.endswith("_OVERRIDE"))}
    env.update(FC_HOME=mate_home, FIRSTBOAT_HOME=mate_home)
    try:
        done = subprocess.run(argv, input=text.encode("utf-8", "surrogateescape"), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=env, cwd=mate_home, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        return False, "fb_inbox.py could not run: %s" % error
    return done.returncode == 0, done.stdout.decode("utf-8", "replace").strip()


def first_line(text):
    """The first line that carries anything, one space between words, a leading error: taken off."""
    for line in text.splitlines():
        if line.strip():
            return " ".join(re.sub(r"^error: ", "", line.strip()).split())
    return ""


def queue_dir(home):
    """The folder of a home's own wake queue and mailbox: <home>/.firstclaude, where fb_inbox.py note --repo <home> puts them too."""
    return os.path.join(home, ".firstclaude")


def ring(home, name, payload):
    """Append one wake to the queue of the home that has to look: fb_wake.py append --kind signal --key <name>.

    Best effort, as firstmate's doorbell is: the status line is already on disk and a missed ring loses nothing."""
    script = os.environ.get("FC_WAKE_SCRIPT") or os.path.join(HERE, "fb_wake.py")
    if not os.path.isfile(script):
        return False
    env = {key_: value for key_, value in os.environ.items() if not (key_.startswith("FC_") and key_.endswith("_OVERRIDE"))}
    env.update(FC_HOME=home, FIRSTBOAT_HOME=home)
    try:
        return subprocess.run([sys.executable, script, "append", "--dir", queue_dir(home), "--kind", "signal", "--key", name, "--payload=" + payload], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ------------------------------------------------------------- command line


def emit(record):
    """One JSON line, as every script of this skill prints."""
    print(json.dumps(record, ensure_ascii=True), flush=True)


def run(call, *args, **kwargs):
    """Run a command and print its record; a refusal is {"ok": false, "error": ...} with its exit code."""
    try:
        record = call(*args, **kwargs)
    except Refused as error:
        emit({"ok": False, "error": error.message})
        return error.code
    except OSError as error:
        emit({"ok": False, "error": str(error)})
        return 1
    code = record.pop("exit", 0)
    emit(dict({"ok": code == 0}, **record))
    return code
