#!/usr/bin/env python3
"""fb_common.py - what every firstboat script shares: the state file, its lock, output, and the secret filter.

State lives on the laptop in one folder, <config dir>/firstboat (config dir: CLAUDE_CONFIG_DIR,
else ~/.claude; FIRSTBOAT_HOME names the folder itself), never in a project and never on a boat:

  state.json      settings, allowed projects, boats, tasks, decisions (one file, one lock)
  state.json.bak  the state before the last change
  briefs/         one brief per task          reports/   the reports fetched from the boats
  bundles/        git bundles in transit      events.log what the watcher saw

  with fb_common.change() as state:   # locked read, change, atomic write; an exception writes nothing
      state["boats"].append(...)
  state = fb_common.load()            # read only

A state file that cannot be read is refused (StateError), never read as empty: an empty list of boats
would let the maximum and the spending limit be broken. No network call belongs inside change().

The lock and the atomic write follow fc_text.py of ../../firstclaude. Python 3, standard library only.
"""

import contextlib
import json
import os
import re
import subprocess
import sys
import time

OK, BAD_INPUT, REFUSED, BAD_STATE, UNREACHABLE, LOCK_BUSY, RATE_LIMITED, MAX_REACHED, LIMIT_REACHED = 0, 2, 3, 4, 5, 6, 7, 8, 9

DEFAULT_SETTINGS = {
    "boat": "",              # path of the boat program; empty: BOAT_BIN, PATH, ~/.ascii/bin/boat(.exe)
    "max": 3,                # boats that may run at once
    "limit": 5.0,            # dollars in any 24 hours, worst case counted before a start
    "ttl": 3600,             # seconds until a boat stops by itself; the watcher renews it while the boat works
    "size": "large",
    "template": "firstboat",  # the saved snapshot every boat is copied from
    "mode": "auto",          # Claude's permission mode on a boat: auto or bypassPermissions
}
LISTS = ("boats", "tasks", "decisions")


class FirstboatError(Exception):
    """A refusal or failure with the exit code the script ends with; extra goes into the JSON line."""

    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code = code
        self.extra = extra


class StateError(FirstboatError):
    def __init__(self, message):
        super().__init__(BAD_STATE, message)


# ---------------------------------------------------------------- secrets

SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})"),
    re.compile(r"\bboat_[A-Za-z0-9_-]{12,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)(?<=://)[^\s/@:]+:[^\s/@]+(?=@)"),
    re.compile(r"(?i)https?://[^\s\"'<>]*(?:#|[?&](?:token|key|code|auth|access_token|sig)=)[^\s\"'<>]{8,}"),
]
SECRET_PAIR = re.compile(
    r"(?i)([\"']?[A-Za-z0-9_]*(?:viewerUrl|token|secret|password|passwd|api_?key|credential|authorization)[A-Za-z0-9_]*[\"']?\s*[:=]\s*)"
    r"(\"[^\"\n]{6,}\"|'[^'\n]{6,}'|[^\s\"',;}]{6,})")


def scrub(text):
    """text without anything that looks like a login. Applied to all output, logs and stored boat output."""
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[hidden]", text)
    return SECRET_PAIR.sub(lambda m: m.group(1) + "[hidden]", text)


def scrub_value(value):
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {key: scrub_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub_value(item) for item in value]
    return value


# ---------------------------------------------------------------- output

def utf8_output():
    """Never crash on a cp1252 console: write UTF-8, and a character that cannot be written as a ?."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")


def emit(record):
    """One JSON line, ASCII only, scrubbed."""
    sys.stdout.write(json.dumps(scrub_value(record), ensure_ascii=True, sort_keys=False) + "\n")
    sys.stdout.flush()


def run_main(function, argv=None):
    """The main of every script: function(argv) returns an exit code; an error becomes one JSON line."""
    utf8_output()
    try:
        return function(argv)
    except FirstboatError as error:
        record = {"ok": False, "error": str(error)}
        record.update(error.extra)
        emit(record)
        return error.code
    except OSError as error:
        emit({"ok": False, "error": "%s: %s" % (type(error).__name__, error)})
        return BAD_STATE


# ---------------------------------------------------------------- files

def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def home():
    return os.path.abspath(os.environ.get("FIRSTBOAT_HOME") or os.path.join(config_dir(), "firstboat"))


def folder(name):
    path = os.path.join(home(), name)
    os.makedirs(path, exist_ok=True)
    return path


def state_path():
    return os.path.join(home(), "state.json")


def retry_permission(action, seconds=2.0):
    """Windows refuses a rename or a remove while another process has the file open: try again for a moment."""
    deadline = time.time() + seconds
    while True:
        try:
            return action()
        except PermissionError:
            if time.time() >= deadline:
                raise
            time.sleep(0.02)


def write_text(path, text):
    """UTF-8, \\n endings, a temp file beside it and one rename."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), time.monotonic_ns())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        retry_permission(lambda: os.replace(tmp, path))
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def read_text(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        return handle.read()


LOCK_WAIT = 15.0
LOCK_STALE = 30.0


@contextlib.contextmanager
def locked(path, wait=LOCK_WAIT, stale=LOCK_STALE):
    """Hold <path>.lock (an exclusive create). A lock older than `stale` belongs to a dead process and is taken over."""
    lock = path + ".lock"
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    mine = "%d %d" % (os.getpid(), time.monotonic_ns())
    deadline = time.time() + wait
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            try:
                age = time.time() - os.path.getmtime(lock)
            except OSError:
                age = 0
            if age > stale:
                aside = "%s.stale.%s" % (lock, mine.replace(" ", "."))
                with contextlib.suppress(OSError):
                    os.rename(lock, aside)
                    if time.time() - os.path.getmtime(aside) <= stale:
                        os.rename(aside, lock)   # another process had just replaced it: give it back
                    else:
                        os.remove(aside)
                        continue
            if time.time() >= deadline:
                raise FirstboatError(LOCK_BUSY, "%s is held by another firstboat script; nothing was changed, run it again" % path)
            time.sleep(0.03)
            continue
        with os.fdopen(handle, "w") as out:
            out.write(mine)
        break
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            if read_text(lock) == mine:
                retry_permission(lambda: os.remove(lock))


def empty_state():
    return {"version": 1, "settings": dict(DEFAULT_SETTINGS), "projects": {}, "boats": [], "tasks": [], "decisions": []}


def load():
    """The state; a missing file is a fresh start, a damaged one is refused."""
    path = state_path()
    try:
        text = retry_permission(lambda: read_text(path))
    except FileNotFoundError:
        if os.path.exists(path + ".bak"):
            raise StateError("%s is gone but %s.bak is there: copy it back, or boats may run uncounted" % (path, path))
        return empty_state()
    except UnicodeDecodeError:
        raise StateError("%s is not UTF-8; the last good state is %s.bak" % (path, path))
    try:
        state = json.loads(text)
    except ValueError as error:
        raise StateError("%s cannot be read (%s); the last good state is %s.bak" % (path, error, path))
    if (not isinstance(state, dict) or state.get("version") != 1 or not isinstance(state.get("projects"), dict)
            or not isinstance(state.get("settings"), dict)
            or any(not isinstance(state.get(key), list) or any(not isinstance(row, dict) for row in state[key]) for key in LISTS)):
        raise StateError("%s does not have the shape of a firstboat state; the last good state is %s.bak" % (path, path))
    state["settings"] = dict(DEFAULT_SETTINGS, **state["settings"])
    return state


@contextlib.contextmanager
def change():
    """Read, change and write the state under its lock. An exception inside writes nothing."""
    path = state_path()
    with locked(path):
        state = load()
        yield state
        if os.path.exists(path):
            write_text(path + ".bak", read_text(path))
        write_text(path, json.dumps(state, ensure_ascii=False, indent=1) + "\n")


def log_event(record):
    """Append one scrubbed JSON line to events.log."""
    path = os.path.join(folder(""), "events.log")
    line = json.dumps(scrub_value(dict({"time": stamp()}, **record)), ensure_ascii=True)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")


# ---------------------------------------------------------------- small helpers

SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def check_slug(slug):
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        raise FirstboatError(BAD_INPUT, "a task name is 1 to 40 of a-z, 0-9 and -, starting with a letter or digit: %r" % (slug,))
    return slug


def find_task(state, slug):
    for task in state["tasks"]:
        if task["slug"] == slug:
            return task
    raise FirstboatError(BAD_INPUT, "no task named %s" % slug)


def find_boat(state, name):
    """The newest boat of that name that is not over."""
    for boat in reversed(state["boats"]):
        if boat["name"] == name and boat["state"] not in ("deleted", "gone"):
            return boat
    raise FirstboatError(REFUSED, "%s is not a boat this skill started (or it is already deleted); it is left alone" % name)


def task_boat(state, slug):
    """The boat that holds this task and is not over, or None."""
    for boat in reversed(state["boats"]):
        if boat.get("task") == slug and boat["state"] not in ("deleted", "gone"):
            return boat
    return None


def add_history(task, line):
    task.setdefault("history", []).append("%s %s" % (stamp(), scrub(" ".join(str(line).split()))))


def stamp(when=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when))


def git(repo, *args, timeout=300, check=True):
    """Run git in repo without prompts or hooks. Returns stripped stdout, or the CompletedProcess with check=False."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    command = ["git", "-c", "core.hooksPath=" + os.devnull, "-C", repo] + list(args)
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, env=env,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise FirstboatError(BAD_INPUT, "git is not installed, or the folder is missing: %s" % repo)
    except subprocess.TimeoutExpired:
        raise FirstboatError(BAD_INPUT, "git %s took longer than %d s" % (args[0], timeout))
    if not check:
        return done
    if done.returncode != 0:
        raise FirstboatError(BAD_INPUT, "git %s failed in %s: %s" % (args[0], repo, scrub(done.stderr.strip()[-600:])))
    return done.stdout.strip()
