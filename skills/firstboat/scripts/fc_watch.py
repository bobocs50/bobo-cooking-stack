#!/usr/bin/env python3
"""fc_watch.py - sleep on the crew, exit when something needs firstboat.

Start it as a background command. It samples cheap signals for every task in
state `sent` or `working` in `.firstclaude/crew.md`, makes no model call, and
exits with one JSON line on stdout as soon as an event holds. The exit is the
wake-up: a background command that exits re-invokes the session that started it.

Exit codes:
   0  --once finished
   2  bad arguments
   3  refused: another watcher holds the lock for this repo
   4  error: .firstclaude/crew.md is missing, is not UTF-8 (a UTF-16 file, a Latin-1
     byte) or has no Tasks table, or a row in state sent or working has a slug outside
     the rule (letters, digits, . _ -, at most 64; listed under "refused"); the error
     says which. At the start and while it runs (a file that cannot be read, or has no
     Tasks table, READ_FAILS_MAX samples in a row; one failed read is tolerated);
     --once gives 4 for a refused row too, after its sample line
   5  superseded: another watcher took the lock over (--takeover); no event
  10  report         a report file appeared or a new commit is on the task branch
  11  stalled        a working task changed nothing for --stall minutes, outside a
                     wait it declared in .firstclaude/waits/<slug>.json
                     (stalled and long-running carry what a slow task is judged by:
                     minutes_since_dispatch from the task's first History line,
                     expected_minutes and past_expected from the brief's "Expected
                     minutes:" line, the crewmate's log lines and a fixed `check`
                     hint; a timeout names the tasks past their time under past_expected)
                     While the user is away, a task with an open or held decision in
                     decisions.md is silent: no stalled, long-running or never-started
                     and no past_expected until the return (fc_decisions.silent_tasks)
  12  gone           the recorded pid is dead and there is no report file newer than the
                     row's time and the brief's last dated section ("Fix sent back")
  13  never-started  a sent task changed nothing for --start-grace minutes
  14  no-tasks       no task is in state sent or working
  15  timeout        --max-minutes passed with nothing to report
  16  pr             the pull request in a `reported` row's PR cell was merged or closed,
                     or, while open, turned red, ran into a conflict or got changes requested
  17  dialog         the crewmate waits at a dialog only the user can answer: fc_dialog.py,
                     run by Claude Code's Notification hook, wrote .firstclaude/dialogs/<slug>.json
  18  long-running   a working task changes files but made no commit or report for
                     --long-running minutes (default 20); evidence: changed files, session lines
  19  low-memory     the machine has less free memory than the `low-memory` row of config.md
                     (GB, default 4; 0 = off); once per drop: again only after it was
                     LOW_MEMORY_REARM_GB above the threshold; no slugs; evidence: free_gb,
                     threshold_gb and a fixed `check` hint. The watcher stops nothing itself
  21  unread         a message in the crewmate's inbox (.firstclaude/crew-inbox/<slug>/, fb_send.py)
                     stays unhandled: rung up to the limit, or its session is busy or has ended
  22  doorbell       such a message is due another ring: evidence crewmate, record and doorbell,
                     the line firstboat sends to the crewmate with SendMessage (fb_inbox_watch.py)

  20  note           the wake queue holds a row nobody was shown yet that somebody else put there: a
                     note in the mailbox (fb_inbox.py), a secondmate's line, an outcome that could
                     not be reported. Fires once per row; evidence: the rows and the drain command.
                     Such a row also counts while no task is open, and --mailbox keeps the watcher
                     waiting for one then instead of ending with no-tasks
  23  check          a timer of fb_watch_ticks.py has something: an old open decision, an arrived
                     hold date, idle work, a usage warning; no slugs; evidence: lines (each is a
                     row in the wake queue already) and keys, the keys of those rows. Only with its files in firstboat's config/

The `pr` check runs `gh pr view <url> --json
state,mergeable,mergeStateStatus,statusCheckRollup,reviewDecision` at most once every
--pr-interval seconds per row. MERGED and CLOSED fire once each. While the pull
request is OPEN its health is `ok`, `red` (a check failed, was cancelled, timed out
or needs action), `conflict` (mergeable CONFLICTING or merge state DIRTY) or
`changes-requested`; pending checks count as ok. A bad health fires when the last
reading was ok, another bad kind, or none; the same kind staying bad fires once (the
firstboat's ruling: a rebase is not a test fix, so a new kind is a new wake-up), and
once more after the row's time changed (a fix was sent back and reported again); the
evidence then carries `state: OPEN`, `health` and `failed_checks` (at most 10 names).
Without gh, without a login or on any error it skips that row for the sample, never
fails, never fires and keeps the last health; a `timeout` names the rows whose last
reading failed under `prs_not_read`. The hidden option --gh-command, a
JSON list, replaces the `gh` command; only the tests use it, to inject a fake.

A `dialog` fires once per marker time, for a marker written after the task last went to
its crewmate (its History; a "started" booked later does not hide it), while the dialog still looks open: the transcript the marker names was last written
no later than DIALOG_SLACK_S seconds after the marker (an answered dialog lets the
session go on, and its transcript grows; that is observed, not documented). A
transcript that cannot be read cannot show the dialog answered, so it fires. The
evidence carries crewmate, type, message and minutes_waiting. A damaged marker is
ignored.

A wait a crewmate declared with fc_wait.py shows in three places: `--once` prints it
in the task's sample under `wait`, events.log gets one `wait` line when the watcher
first sees the declaration, and a `stalled` after a wait carries `wait_ended`. The
watcher never exits for a wait. A report (a commit or a report file) made after the
declaration ends the wait: the watcher removes the wait file.

Files it writes under <repo>/.firstclaude/ (it never writes anywhere else):
  events.log        one JSON line per event, appended
  wake-queue.tsv    one row per event that wakes firstboat, kept until it is acknowledged (fb_wake.py);
  wake-claims.json  with wake-queue.seq beside it. --takeover gives every shown row back.
  waits/<slug>.json removed when the task reports after declaring the wait
  watch-state.json  last sample and what was already reported, per task
  watch.lock        pid of the running watcher, removed on exit
  crew-inbox/<slug>/.ring-state, .busy-state, .escalated   how often a message was rung (fb_task_inbox.py)
  .steer-held.json, .steer-wedged   messages whose doorbell cannot be rung, and the alarm for them
  terminal-outcomes/, .inactive-outcome-reconcile
                    fc_inactive_reconcile.py, which each poll runs once; in a secondmate's home
                    they lie in its state/
  wake-told.json    the highest row number a `note` event has told, so that a row wakes once

--home <home> watches a secondmate's home, or the home of a firstboat that has secondmates, in place of a
repo: only the wake queue in <home>/.firstclaude/ (event note), until --max-minutes. Its lock is
home-watch.lock there, so it runs beside the watchers of the home's projects.

Standard library only. Runs on Windows, macOS and Linux.
"""

import argparse
import glob
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_text  # type: ignore[import-not-found]  # noqa: E402
import fb_afk_start  # type: ignore[import-not-found]  # noqa: E402
import fb_inbox_watch  # type: ignore[import-not-found]  # noqa: E402
import fb_wake  # type: ignore[import-not-found]  # noqa: E402
import fb_watch_ticks  # type: ignore[import-not-found]  # noqa: E402
import fc_decisions  # type: ignore[import-not-found]  # noqa: E402

EXIT = {
    "report": 10,
    "stalled": 11,
    "gone": 12,
    "never-started": 13,
    "no-tasks": 14,
    "timeout": 15,
    "pr": 16,
    "dialog": 17,
    "long-running": 18,
    "low-memory": 19,
    "note": 20,
    "unread": 21,
    "doorbell": 22,
    "check": 23,
}
EXIT_LOCKED = 3
EXIT_ERROR = 4
EXIT_SUPERSEDED = 5
PRIORITY = ["dialog", "note", "report", "gone", "pr", "never-started", "unread", "stalled", "doorbell", "long-running", "low-memory"]
WATCHED_STATES = ("sent", "working")
# Rows that others put into the wake queue; every other kind is an event of a watcher, which wakes by its own exit.
MAIL_KINDS = ("note", "signal", "check")
TOLD = "wake-told.json"
PR_STATE = "reported"
PR_DONE = ("MERGED", "CLOSED")
PR_FIELDS = "state,mergeable,mergeStateStatus,statusCheckRollup,reviewDecision"
PR_HEALTHS = ("ok", "red", "conflict", "changes-requested")
CHECK_BAD = ("FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "ERROR")
FAILED_CHECKS_MAX = 10
READ_FAILS_MAX = 3  # failed reads of crew.md in a row that end the watch with exit 4
# A report file counts once it has not changed for this long: a file still being
# written would otherwise fire once half-written and again when finished.
REPORT_SETTLE_S = 2.0
DIALOG_SLACK_S = 2.0
GH_TIMEOUT_S = 10
NUMBER = (int, float)
SKIP_DIRS = {
    ".git",
    ".firstclaude",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".next",
    ".turbo",
    ".cache",
    "dist",
    "build",
    "target",
}
NO_WORKTREE = {"", "-", "none", "n/a"}
# A wait file whose "declared" time lies further ahead of the clock than this is broken.
WAIT_FUTURE_S = 300.0
# The longest a declared wait holds off `stalled`, in minutes, unless config.md has
# a `wait-cap` row. A longer wait is cut to it.
WAIT_CAP_MIN = 60.0
# GB of free memory below which low-memory fires (--low-memory, config.md), and how far
# above it the memory must recover before the next drop counts as a new one.
LOW_MEMORY_GB = 4.0
LOW_MEMORY_REARM_GB = 1.0
LOW_MEMORY_CHECK = "run fc_clean.py list, then stop what it names as left over from the crew's finished tasks (SKILL.md step 6.10)"
# Minutes a busy working task may go without a commit or report (--long-running, config.md).
LONG_RUNNING_MIN = 20.0


# ---------------------------------------------------------------- crew.md


# A task slug, checked with fullmatch before any path is built from it: a hand-edited
# row such as "../crew" would otherwise read files outside the task's own (review 2, #20).
SAFE_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class CrewUnreadable(Exception):
    """crew.md is there but is not UTF-8 text; the message says why (review 2, #18)."""


def read_crew_lines(crew_path):
    """The lines of crew.md, a UTF-8 BOM taken off (#19), split on \\n only.

    OSError passes through; a UTF-16 file or a byte that is not UTF-8 raises
    CrewUnreadable with a message that names the fix.
    """
    with open(crew_path, "rb") as fh:
        raw = fh.read()
    try:
        return list(fc_text.parse(fc_text.decode(raw, ".firstclaude/crew.md")).lines)
    except fc_text.NotUtf8 as error:
        raise CrewUnreadable(str(error))


def split_row(line):
    cells = line.strip().strip("|").split("|")
    return [c.strip().strip("`").strip() for c in cells]


def parse_tasks(crew_path):
    """Return the rows of the Tasks table as dicts keyed by lower-case header.

    Returns None when the file has no Tasks table. A heading after the table (# Backlog,
    # History, ## <slug>) ends it; the first Tasks table wins, a later one is ignored.
    """
    lines = read_crew_lines(crew_path)
    in_tasks = False
    header = None
    rows = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if header is not None:
                break
            in_tasks = stripped.lstrip("#").strip().lower() == "tasks"
            continue
        if not in_tasks or not stripped.startswith("|"):
            continue
        cells = split_row(stripped)
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        row = {}
        for i, name in enumerate(header):
            row[name] = cells[i] if i < len(cells) else ""
        if row.get("task"):
            rows.append(row)
    if header is None:
        return None
    return rows


def resolve_worktree(repo, cell):
    if cell.strip().lower() in NO_WORKTREE:
        return None
    path = os.path.expanduser(cell)
    if not os.path.isabs(path):
        path = os.path.join(repo, path)
    return os.path.normpath(path)


# ---------------------------------------------------------------- signals


def git(cwd, *args):
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        out = subprocess.run(
            ["git", "-C", cwd] + list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=60,
            creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.decode("utf-8", "replace")


def newest_mtime(root):
    newest = 0.0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames + [""]:
            try:
                m = os.stat(os.path.join(dirpath, name)).st_mtime
            except OSError:
                continue
            if m > newest:
                newest = m
    return round(newest, 3)


def pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        code = wintypes.DWORD()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_pid_record(fc_dir, slug):
    """The parts of fc_launch's pid record the watcher uses, or None without a record."""
    if not fc_text.whole(SAFE_SLUG, slug or ""):
        # A slug from a file is refused before it becomes a path (fixes-review).
        return None
    path = os.path.join(fc_dir, "pids", slug + ".json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        pid = int(data.get("pid"))
    except (TypeError, ValueError):
        pid = None
    return {
        "name": data.get("name") if isinstance(data.get("name"), str) else None,
        "pid": pid,
        "pid_token": data.get("pid_token"),
        "stop_requested": data.get("stop_requested"),
        "ended": data.get("ended"),
        "exit_code": data.get("exit_code"),
    }


def process_token(pid):
    """The process start time as fc_launch records it, or None when it cannot be read."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fc_launch

        return fc_launch.probe(pid)[1]
    except Exception:
        return None
    finally:
        sys.path.pop(0)


def task_pid_alive(pid, token):
    """Alive only if the pid runs and, when a token was recorded, is the same process."""
    if not pid_alive(pid):
        return False
    if token:
        current = process_token(pid)
        if current and current != token:
            return False
    return True


def wait_path(fc_dir, slug):
    return os.path.join(fc_dir, "waits", slug + ".json")


def config_cell(fc_dir, key):
    """The value cell of the `key` row of .firstclaude/config.md, or None."""
    if not fc_dir:
        return None
    try:
        with open(os.path.join(fc_dir, "config.md"), "r", encoding="utf-8-sig") as fh:
            lines = fh.read().split("\n")
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        if not line.strip().startswith("|"):
            continue
        cells = split_row(line)
        if len(cells) >= 2 and cells[0].lower() == key:
            return cells[1]
    return None


def config_minutes(fc_dir, key, default):
    """A positive number of minutes from config.md's `key` row, or the default."""
    cell = config_cell(fc_dir, key)
    if cell is None or not fc_text.whole(ASCII_NUMBER, cell):
        return default
    value = float(cell)
    return value if math.isfinite(value) and value > 0 else default


def low_memory_gb(fc_dir):
    """The `low-memory` row of .firstclaude/config.md in GB, 0 for off, or the default."""
    value = fc_text.number(config_cell(fc_dir, "low-memory") or "")
    return float(value) if value is not None and value >= 0 else LOW_MEMORY_GB


def free_memory_gb():
    """(free, total) memory of the machine in GB, or (None, None) when it cannot be read (macOS)."""
    if os.name == "nt":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in ("total", "free", "a", "b", "c", "d", "e")]

        status = Status()
        status.length = ctypes.sizeof(Status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None, None
        return round(status.free / 2.0**30, 1), round(status.total / 2.0**30, 1)
    try:
        with open("/proc/meminfo") as fh:
            kb = {line.split(":")[0]: int(line.split()[1]) for line in fh}
        return round(kb["MemAvailable"] / 2.0**20, 1), round(kb["MemTotal"] / 2.0**20, 1)
    except (OSError, KeyError, ValueError):
        return None, None


def low_memory(state, free, threshold):
    """The low-memory evidence on the first sample of a drop, else None. The drop is remembered
    in watch-state.json under `_memory`, so a restarted watcher does not fire it again."""
    book = state.get("_memory")
    low = isinstance(book, dict) and book.get("low") is True
    if threshold <= 0 or free is None:
        return None
    if free < threshold:
        state["_memory"] = {"low": True}
        return None if low else {"free_gb": free, "threshold_gb": threshold, "check": LOW_MEMORY_CHECK}
    if free >= threshold + LOW_MEMORY_REARM_GB:
        state["_memory"] = {"low": False}
    return None


def wait_cap_minutes(fc_dir):
    """The `wait-cap` row of .firstclaude/config.md in minutes, or the default."""
    return config_minutes(fc_dir, "wait-cap", WAIT_CAP_MIN)


def read_wait(fc_dir, slug, now):
    """Return (wait, broken) for the task's declared wait, as fc_wait.py writes it.

    wait is {"reason", "declared", "until", "capped"} with both times in epoch seconds,
    or None. "until" is never later than "declared" plus the cap (wait_cap_minutes);
    "capped" says that the file asked for more.
    No file: (None, False). A file that is not such a record (not JSON, a time that is
    no finite number, "until" not after "declared", "declared" in the future) is
    ignored: (None, True). A slug outside SAFE_SLUG is refused before any path is built:
    (None, True). It never raises.
    """
    if not fc_text.whole(SAFE_SLUG, slug or ""):
        return None, True
    try:
        with open(wait_path(fc_dir, slug), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None, False
    except (OSError, ValueError, RecursionError):
        return None, True
    if not isinstance(data, dict):
        return None, True
    declared, until = data.get("declared"), data.get("until")
    for value in (declared, until):
        if isinstance(value, bool) or not isinstance(value, NUMBER) or not math.isfinite(value):
            return None, True
    if until <= declared or declared > now + WAIT_FUTURE_S:
        return None, True
    reason = data.get("reason")
    if not isinstance(reason, str):
        reason = ""
    declared, until = float(declared), float(until)
    limit = declared + wait_cap_minutes(fc_dir) * 60.0
    return {"reason": reason, "declared": declared, "until": min(until, limit), "capped": until > limit}, False


def read_dialog(fc_dir, slug):
    """The task's dialog marker (fc_dialog.py) as a dict with a number "time", or None."""
    if not fc_text.whole(SAFE_SLUG, slug):
        return None
    try:
        with open(os.path.join(fc_dir, "dialogs", slug + ".json"), encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("time"), NUMBER) or isinstance(data.get("time"), bool):
        return None
    return data


def dialog_open(dialog):
    """False when the marker's transcript was written after the dialog (it was answered)."""
    path = dialog.get("transcript_path")
    if not isinstance(path, str) or not path:
        return True
    try:
        written = os.stat(path).st_mtime
    except OSError:
        return True
    return written <= dialog["time"] + DIALOG_SLACK_S


def describe_wait(wait, now):
    """A wait as --once and fc_wait.py status print it: times as text, minutes left."""
    return {
        "reason": wait["reason"],
        "declared": stamp(wait["declared"]),
        "until": stamp(wait["until"]),
        "capped": wait["capped"],
        "running": now < wait["until"],
        "minutes_left": max(0.0, minutes(wait["until"] - now)),
    }


def report_ends_wait(repo, sample, evidence):
    """True if the report in `evidence` was made after the task's wait was declared."""
    wait = sample.get("wait")
    if not wait:
        return False
    made = []
    if evidence.get("report_file") and sample.get("report_mtime") is not None:
        made.append(sample["report_mtime"])
    if evidence.get("new_commit"):
        text = git(repo, "log", "-1", "--format=%ct", evidence["new_commit"])
        try:
            made.append(float(text.strip()))
        except (AttributeError, ValueError):
            pass
    return bool(made) and max(made) >= wait["declared"]


# ASCII digits only: Python's strptime, int and float also take Arabic-Indic and other
# Unicode digits (fixes-review #9).
STAMP_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
ASCII_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def row_since(row):
    """The row's last state change from its Since (or Time) cell, local YYYY-MM-DD HH:MM, or None."""
    cell = (row.get("since") or row.get("time") or "").strip()
    if not fc_text.whole(STAMP_RE, cell):
        return None
    try:
        return time.mktime(time.strptime(cell, "%Y-%m-%d %H:%M"))
    except (ValueError, OverflowError):
        return None


# A sign younger than this makes a crewmate "alive" in fc_board --health.
ALIVE_S = 300.0


def fill_record(crewmate):
    """fc_fill.read_record for the crewmate, or None."""
    try:
        import fc_fill  # type: ignore[import-not-found]

        return fc_fill.read_record(crewmate)
    except Exception:
        return None


def branch_commit_time(repo, branch, since):
    """Committer time of the newest commit on the branch, when it is after since; else None."""
    out = git(repo, "log", "-1", "--format=%ct", "refs/heads/" + branch, "--")
    try:
        when = float(out.strip())
    except (AttributeError, ValueError):
        return None
    return when if since is None or when >= since else None


def dirty_entries(worktree):
    """The worktree's uncommitted files as (mtime or None, path, status), from git status."""
    out = git(worktree, "--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=all")
    items = (out or "").split("\0")
    found = []
    index = 0
    while index < len(items):
        entry = items[index]
        index += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            index += 1
        try:
            when = os.stat(os.path.join(worktree, entry[3:])).st_mtime
        except OSError:
            when = None
        found.append((when, entry[3:], entry[:2].strip()))
    return found


def dirty_newest(worktree, since):
    """The newest modification time among the worktree's uncommitted files after since, or None."""
    times = [when for when, _, _ in dirty_entries(worktree) if when is not None and (since is None or when >= since)]
    return max(times) if times else None


def signs_of_life(repo, fc_dir, row):
    """What firstboat's machine knows of a crewmate's life, never its screen.

    signs: epoch seconds or None for "fill" (its fill record's time), "commit" (the
    newest commit by anyone on the row's branch after the row's Since), "files" (the
    newest uncommitted file in the row's worktree after Since), "report" (its
    report file after Since) and "session" (its session transcript written after Since:
    a busy session, or one that messaged firstboat, writes it; a scout without a
    worktree has nothing else). A scout has no branch or worktree to read. newest is the
    youngest sign or None; fill is the fill record (context, tokens).
    """
    since = row_since(row)
    scout = row.get("kind", "").strip().lower() == "scout"
    worktree = None if scout else resolve_worktree(repo, row.get("worktree", ""))
    branch = "" if scout else row.get("branch", "").strip()
    record = fill_record(row.get("crewmate", "").strip())
    signs = {"fill": record["time"] if record else None, "commit": None, "files": None, "report": None, "session": None}
    if branch and branch.lower() not in NO_WORKTREE:
        signs["commit"] = branch_commit_time(repo, branch, since)
    exists = bool(worktree) and os.path.isdir(worktree)
    if exists:
        signs["files"] = dirty_newest(worktree, since)
    if fc_text.whole(SAFE_SLUG, row.get("task", "")):
        try:
            when = os.stat(os.path.join(fc_dir, "reports", row["task"] + ".md")).st_mtime
            if since is None or when >= since:
                signs["report"] = when
        except OSError:
            pass
    transcript = crewmate_transcript(row.get("crewmate", "").strip())
    if transcript:
        try:
            when = os.stat(transcript).st_mtime
            if since is None or when >= since:
                signs["session"] = when
        except OSError:
            pass
    present = [value for value in signs.values() if value is not None]
    return {"signs": signs, "newest": max(present) if present else None, "fill": record,
            "worktree": worktree, "worktree_exists": exists, "scout": scout}


def life_verdict(state, life, now, stall_s, wait=None):
    """alive, quiet, stalled, waiting or unknown, from the signs alone."""
    if wait and now < wait["until"]:
        return "waiting"
    if life["newest"] is None:
        return "unknown"
    age = now - life["newest"]
    if age < ALIVE_S:
        return "alive"
    if state == "working" and age >= stall_s:
        return "stalled"
    return "quiet"


def sign_ages(life, now):
    """Minutes since each sign, None for a sign that is missing."""
    ages = {}
    for key, value in life["signs"].items():
        ages[key] = minutes(now - value) if value is not None else None
    return ages


# Every start of an absolute path, overlapping, so a route such as /neetcode earlier on
# the line cannot swallow the real path; a candidate that is no file is dropped.
SHEET_PATH = re.compile(r"(?<![\w:/\\.])(?=((?:[A-Za-z]:[\\/]|/)[^\n\"'`<>|*?]*?\.(?:png|jpe?g|webp|gif)(?!\w)))", re.IGNORECASE)
# A report line that says the change shows nothing new on screen: no sheet is listed then,
# whatever images the brief or report name (2026-12-14: two shots of an unchanged
# screen opened on the user's laptop read as a broken restyle).
NO_SHEET = re.compile(r"\s*(?:[-*]\s*)?SHEET:\s*none\b", re.IGNORECASE)
# The heading fc_brief.py append writes: "## <words> (YYYY-MM-DD HH:MM)".
SECTION_TIME = re.compile(r"#+ .*\((\d{4}-\d{2}-\d{2} \d{2}:\d{2})\)\s*")


def brief_changed_at(fc_dir, slug):
    """When firstboat last appended a dated section to the task's brief ("Fix sent back"),
    or None. The heading has the minute only: the file's own time is taken when it lies in
    that minute, else the minute's end, so a report of that same minute is not read as newer."""
    if not fc_text.whole(SAFE_SLUG, slug or ""):
        return None
    path = os.path.join(fc_dir, "briefs", slug + ".md")
    try:
        written = os.stat(path).st_mtime
    except OSError:
        return None
    last = None
    for line in read_lines(path):
        heading = fc_text.whole(SECTION_TIME, line.strip())
        if not heading:
            continue
        try:
            when = time.mktime(time.strptime(heading.group(1), "%Y-%m-%d %H:%M"))
        except (ValueError, OverflowError):
            continue
        if when <= written:
            last = max(last or 0, when)
    if last is None:
        return None
    return min(written, last + 60)


def task_sheets(fc_dir, slug, since):
    """The images the task's brief or report names by absolute path and that were
    written after the row's Since and after the minute of the dated section that names
    them, so an owner's screenshot quoted in a later section is input, not a sheet:
    [[path, mtime]], sorted. The sheet a UI task makes is one of them. A report with a
    line "SHEET: none" lists none: its change is nothing the user sees."""
    found = {}
    for folder in ("briefs", "reports"):
        try:
            with open(os.path.join(fc_dir, folder, slug + ".md"), "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        if folder == "reports" and any(NO_SHEET.match(line) for line in text.split("\n")):
            return []
        floor = since or 0
        for line in text.split("\n"):
            heading = fc_text.whole(SECTION_TIME, line.strip())
            if heading:
                try:
                    floor = max(since or 0, time.mktime(time.strptime(heading.group(1), "%Y-%m-%d %H:%M")) + 60)
                except (ValueError, OverflowError):
                    pass
            for match in SHEET_PATH.finditer(line):
                path = os.path.normpath(match.group(1))
                try:
                    mtime = round(os.stat(path).st_mtime, 3)
                except (OSError, ValueError):
                    continue
                if mtime >= floor:
                    found[os.path.normcase(path)] = [path, mtime]
    return sorted(found.values())


def sheet_list(sheets, now):
    return [{"path": path, "mtime": stamp(mtime), "minutes_ago": minutes(max(0.0, now - mtime))} for path, mtime in sheets]


def sample_task(repo, fc_dir, row, now=None):
    slug = row["task"]
    wait, wait_broken = read_wait(fc_dir, slug, time.time() if now is None else now)
    worktree = resolve_worktree(repo, row.get("worktree", ""))
    branch = row.get("branch", "").strip()
    if row.get("kind", "").strip().lower() == "scout":
        # A scout reads; its Worktree cell may name the main checkout. Never sample it.
        worktree, branch = None, ""
    sample = {
        "slug": slug,
        "since": row_since(row),
        "kind": row.get("kind", ""),
        "crewmate": row.get("crewmate", ""),
        "state": row.get("state", "").lower(),
        "worktree": worktree,
        "worktree_exists": bool(worktree) and os.path.isdir(worktree),
        "branch": branch,
        "head": None,
        "branch_tip": None,
        "status_digest": None,
        "dirty_files": None,
        "newest_mtime": None,
        "report": False,
        "report_mtime": None,
        "pid": None,
        "pid_alive": None,
        "pid_stopped": False,
        "pid_ended": None,
        "pid_exit_code": None,
        "brief_changed": brief_changed_at(fc_dir, slug),
        "wait": wait,
        "wait_broken": wait_broken,
        "dialog": read_dialog(fc_dir, slug),
        "dialog_floor": dialog_floor(fc_dir, row),
        "sheets": task_sheets(fc_dir, slug, row_since(row)) if SAFE_SLUG.fullmatch(slug) else [],
    }
    try:
        sample["report_mtime"] = round(os.stat(os.path.join(fc_dir, "reports", slug + ".md")).st_mtime, 3)
        sample["report"] = True
    except OSError:
        pass
    record = read_pid_record(fc_dir, slug)
    if record is not None and record["name"] and sample["crewmate"].strip() not in (record["name"], "fc-" + slug):
        # the task was handed on: the process of the crewmate before says nothing about this one
        # (fc-<slug> is the cell of a launched crewmate until its "started" names it)
        record = None
    if record is not None:
        sample["pid"] = record["pid"]
        sample["pid_stopped"] = bool(record["stop_requested"])
        sample["pid_ended"] = record["ended"]
        sample["pid_exit_code"] = record["exit_code"]
    if record is not None and sample["pid"] is not None:
        sample["pid_alive"] = task_pid_alive(sample["pid"], record["pid_token"])
    if branch and branch.lower() not in NO_WORKTREE:
        tip = git(repo, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch)
        sample["branch_tip"] = tip.strip() if tip else None
    if sample["worktree_exists"]:
        head = git(worktree, "rev-parse", "HEAD")
        sample["head"] = head.strip() if head else None
        status = git(worktree, "--no-optional-locks", "status", "--porcelain")
        if status is not None:
            sample["status_digest"] = hashlib.sha1(status.encode("utf-8")).hexdigest()[:12]
            sample["dirty_files"] = len([ln for ln in status.splitlines() if ln.strip()])
        sample["newest_mtime"] = newest_mtime(worktree)
    if sample["pid"] is None and SAFE_SLUG.fullmatch(slug):
        sample["life"] = signs_of_life(repo, fc_dir, row)
    return sample


def signature(sample):
    keys = (
        "state",
        "head",
        "branch_tip",
        "status_digest",
        "newest_mtime",
        "report",
        "report_mtime",
        "pid",
        "pid_alive",
        "pid_stopped",
        "crewmate",
    )
    return [sample[k] for k in keys] + [sample.get("sheets") or []]


BASE_REFS = (
    "refs/remotes/origin/HEAD",
    "refs/remotes/origin/main",
    "refs/remotes/origin/master",
    "refs/heads/main",
    "refs/heads/master",
)
SAFE_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")


def fork_point(where, tip, candidates):
    """The merge base of tip with the candidate closest to it (fewest commits up to tip), or None."""
    best = None
    for ref in candidates:
        base = git(where, "merge-base", tip, ref)
        base = base.strip() if base else ""
        if not base:
            continue
        count = git(where, "rev-list", "--count", base + ".." + tip)
        try:
            n = int(count.strip())
        except (AttributeError, ValueError):
            continue
        if best is None or n < best[0]:
            best = (n, base)
    return best[1] if best else None


def base_commit(repo, sample, fc_dir=None):
    """The commit a task seen for the first time started from, read in its own worktree:
    the merge base of its tip with the nearest of config.md's `base`, the branch's
    upstream, origin's HEAD, main, master and firstboat's HEAD, moved up to the
    newest commit older than the row's Since. Else the tip itself (case_late_task_base).
    """
    tip = sample["branch_tip"] or sample["head"]
    if not tip:
        return None
    where = sample["worktree"] if sample.get("worktree_exists") else repo
    candidates = []
    base = config_cell(fc_dir, "base")
    if base and fc_text.whole(SAFE_REF, base):
        candidates += ["refs/remotes/origin/" + base, "refs/heads/" + base]
    branch = sample.get("branch") or ""
    if branch and fc_text.whole(SAFE_REF, branch):
        candidates.append("refs/heads/" + branch + "@{upstream}")
    candidates += list(BASE_REFS)
    mate_head = git(repo, "rev-parse", "--verify", "--quiet", "HEAD")
    if mate_head and mate_head.strip():
        candidates.append(mate_head.strip())
    fork = fork_point(where, tip, candidates)
    if fork is None:
        return tip
    since = sample.get("since")
    if since is not None and fork != tip:
        out = git(where, "log", "--format=%H %ct", fork + ".." + tip, "--")
        for line in (out or "").splitlines():
            parts = line.split()
            try:
                if len(parts) == 2 and float(parts[1]) < since:
                    return parts[0]
            except ValueError:
                continue
    return fork


# ---------------------------------------------------------------- events


def minutes(seconds):
    return round(seconds / 60.0, 2)


def evaluate(repo, sample, st, now, stall_s, grace_s, settle_s=REPORT_SETTLE_S, long_s=None, fc_dir=None):
    """Update the task's state entry and return the events that hold now."""
    events = []
    sig = signature(sample)
    if st.get("sig") != sig:
        if st.get("sig") is not None:
            st["last_change"] = now
            st["seen_change"] = now
            st["stalled_at"] = None
            st["stalled_n"] = 0
            st["never_at"] = None
            st["never_n"] = 0
        st["sig"] = sig
    quiet = now - st["last_change"]

    # A declared wait (fc_wait.py) holds off `stalled` until its "until" time; the
    # stall clock then starts from there, or from the moment the wait was cleared.
    wait = sample.get("wait")
    if wait:
        if st.get("wait_declared") != wait["declared"]:
            # A new declaration is a sign of life: the repeat count starts again.
            st["wait_declared"] = wait["declared"]
            st["stalled_at"] = None
            st["stalled_n"] = 0
        st["wait_until"] = wait["until"]
    elif st.get("wait_open"):
        st["wait_until"] = min(st.get("wait_until") or now, now)
    st["wait_open"] = bool(wait)

    evidence = {}
    tip = sample["branch_tip"] or sample["head"]
    if st.get("commit") is None:
        st["commit"] = base_commit(repo, sample, fc_dir)
    if tip and st.get("commit") and tip != st["commit"]:
        evidence["old_commit"] = st["commit"]
        evidence["new_commit"] = tip
        st["commit"] = tip
        progress(st, now)
    # A report file older than the row's last state change (a scout promoted to a ship,
    # a task sent back) is old news: it neither fires nor hides a stall. One already
    # announced does not hide a stall either; only a new, unannounced one does.
    fresh_report = False
    old_report = (
        sample["report"] and sample["since"] is not None and sample["report_mtime"] < sample["since"]
    )
    if sample["report"] and not old_report:
        if st.get("report_fired") and st.get("report_mtime") is None:
            st["report_mtime"] = sample["report_mtime"]
        settled = now - sample["report_mtime"] >= settle_s
        rested = now - (st.get("report_fired_at") or 0) >= settle_s
        if settled and rested and sample["report_mtime"] != st.get("report_mtime"):
            evidence["report_file"] = ".firstclaude/reports/%s.md" % sample["slug"]
            st["report_fired"] = True
            st["report_fired_at"] = now
            st["report_mtime"] = sample["report_mtime"]
            progress(st, now)
        fresh_report = sample["report_mtime"] != st.get("report_mtime")
    # A sheet the brief or report names fires on its own once it settled, and rides on
    # every report, so firstboat can show it in the same turn (2026-12-10).
    sheets = [sheet for sheet in sample.get("sheets") or [] if now - sheet[1] >= settle_s]
    fresh_sheet = any((st.get("sheets") or {}).get(path) != mtime for path, mtime in sheets)
    if sheets and (evidence or fresh_sheet):
        evidence["sheets"] = sheet_list(sheets, now)
        st["sheets"] = dict(sheets)
        if fresh_sheet:
            progress(st, now)
    if evidence:
        events.append(("report", evidence))

    dialog = sample.get("dialog")
    if dialog and st.get("dialog_time") != dialog["time"]:
        fresh = sample["dialog_floor"] is None or dialog["time"] >= sample["dialog_floor"]
        if fresh and dialog_open(dialog):
            st["dialog_time"] = dialog["time"]
            events.append(
                (
                    "dialog",
                    {
                        "crewmate": dialog.get("crewmate") or sample["crewmate"],
                        "type": dialog.get("type"),
                        "message": dialog.get("message"),
                        "minutes_waiting": minutes(max(0.0, now - dialog["time"])),
                    },
                )
            )

    dead = sample["pid"] is not None and sample["pid_alive"] is False
    if dead and (not st.get("dead_key") or st["dead_key"][0] != sample["pid"]):
        st["dead_key"] = [sample["pid"], sample["crewmate"]]
    # A dead pid silences stall checks only for the crewmate that had it: a task handed
    # to another crewmate, or relaunched under a new pid, is watched again.
    dead_here = dead and st.get("dead_key") == [sample["pid"], sample["crewmate"]]
    deliberate = dead and sample["pid_stopped"]
    # A report file older than the row (old_report), or than the brief's last dated section
    # (a fix sent back), is old news and does not stand in for the crewmate's end, so it
    # never silences `gone`.
    reported = sample["report"] and not old_report and sample["report_mtime"] > (sample.get("brief_changed") or 0)
    if dead and not deliberate and not reported and st.get("gone_pid") != sample["pid"]:
        st["gone_pid"] = sample["pid"]
        events.append(
            (
                "gone",
                {
                    "pid": sample["pid"],
                    "minutes_quiet": minutes(quiet),
                    "ended": sample["pid_ended"],
                    "exit_code": sample["pid_exit_code"],
                },
            )
        )

    if events or dead_here or fresh_report:
        return events
    quiet_events = quiet_checks(sample, st, now, stall_s, grace_s, quiet, wait)
    if not quiet_events and long_s:
        quiet_events = long_running(sample, st, now, stall_s, long_s, wait)
    for name, ev in quiet_events:
        if name in SLOW_EVENTS:
            ev.setdefault("log", crewmate_log(sample.get("crewmate", "")))
            ev.update(slow_facts(fc_dir, sample["slug"], now))
    return events + quiet_events


# What a slow task's wake-up tells firstboat to do (watch.md "A slow task").
SLOW_EVENTS = ("stalled", "long-running")
SLOW_CHECK = (
    "slow task: read the worktree and the log, name the bottleneck and remove it if it is yours, "
    'then restart the watcher (watch.md "A slow task")'
)
EXPECTED_RE = re.compile(r"Expected minutes: ([0-9]{1,4})(?![0-9])")
HISTORY_TIME = re.compile(r"- ([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2})(?![0-9])")


def read_lines(path):
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


# A History line that gives the task to a crewmate (fc_task.py): its first sending, or a
# return to work from another state. "sent -> working" is only the "started" of that crewmate.
HANDED = re.compile(r"- [0-9-]{10} [0-9:]{5} (?:sent to |(?:reported|orphaned|taken back) -> (?:sent|working)(?![a-z]))")


def history_of(fc_dir, slug):
    """The lines under the task's "## <slug>" heading in crew.md's History, stripped."""
    section = None
    found = []
    for line in read_lines(os.path.join(fc_dir, "crew.md")):
        text = line.strip()
        if text.startswith("# "):
            section = "history" if text[2:].strip().lower() == "history" else None
        elif section and text.startswith("## "):
            section = "task" if text[3:].strip() == slug else "history"
        elif section == "task":
            found.append(text)
    return found


def history_time(line):
    """The time a History line opens with, or None."""
    found = HISTORY_TIME.match(line)
    try:
        return time.mktime(time.strptime(found.group(1), "%Y-%m-%d %H:%M")) if found else None
    except (ValueError, OverflowError):
        return None


def dispatched_at(fc_dir, slug):
    """The time of the task's first History line in crew.md (its dispatch), or None."""
    return next((history_time(line) for line in history_of(fc_dir, slug) if HISTORY_TIME.match(line)), None)


def dialog_floor(fc_dir, row):
    """A dialog older than this is old news: the time the task last went to its crewmate, or
    the row's Since when that is earlier or History does not say. The Since alone is too late:
    a dialog raised just before firstboat books the row as working is still open."""
    since = row_since(row)
    handed = [history_time(line) for line in history_of(fc_dir, row.get("task", "")) if HANDED.match(line)]
    return since if since is None or not handed or handed[-1] is None else min(since, handed[-1])


def expected_minutes(fc_dir, slug):
    """The brief's header line `Expected minutes: <n>` (fc_brief.py new --expect-minutes), or None."""
    if not SAFE_SLUG.fullmatch(slug or ""):
        return None
    for line in read_lines(os.path.join(fc_dir, "briefs", slug + ".md")):
        if line.startswith("## "):
            break
        found = EXPECTED_RE.match(line)
        if found and int(found.group(1)) > 0:
            return int(found.group(1))
    return None


def slow_facts(fc_dir, slug, now):
    """What firstboat needs to judge slowness without another call: the fixed
    check hint, the minutes since the dispatch, and the time said at dispatch."""
    facts = {"check": SLOW_CHECK}
    if not fc_dir:
        return facts
    sent = dispatched_at(fc_dir, slug)
    if sent is not None and sent <= now:
        facts["minutes_since_dispatch"] = minutes(now - sent)
    expected = expected_minutes(fc_dir, slug)
    if expected is not None:
        facts["expected_minutes"] = expected
        if "minutes_since_dispatch" in facts:
            facts["past_expected"] = facts["minutes_since_dispatch"] > expected
    return facts


def quiet_checks(sample, st, now, stall_s, grace_s, quiet, wait):
    """never-started for a sent task, stalled for a working one; the events that hold now."""
    events = []
    if sample["state"] == "sent":
        since = now - (st.get("never_at") or st["last_change"])
        if since >= grace_s:
            st["never_at"] = now
            st["never_n"] = st.get("never_n", 0) + 1
            events.append(("never-started", {"minutes_quiet": minutes(quiet), "repeat": st["never_n"]}))
    elif sample["state"] == "working" and (sample.get("life") or {}).get("newest") is not None:
        # A crewmate without a pid record (one the user opened): its signs of life
        # decide. A change the watcher saw counts as one; a declared wait still wins.
        life = sample["life"]
        if wait and now < wait["until"]:
            return events
        if life["signs"]["report"] is not None and not sample["worktree"] and life["signs"]["report"] > (sample.get("brief_changed") or 0):
            # A scout that reported after its Since and after the brief's last dated section:
            # the next move is firstboat's.
            # A ship's announced report does not hide a stall (case_old_report).
            return events
        newest = max(life["newest"], st.get("seen_change") or 0)
        waited = st.get("wait_until") or 0
        if now - newest < stall_s:
            return events
        since = now - max(st.get("stalled_at") or 0, waited, newest)
        if since >= stall_s:
            st["stalled_at"] = now
            st["stalled_n"] = st.get("stalled_n", 0) + 1
            ev = {
                "minutes_quiet": minutes(now - newest),
                "repeat": st["stalled_n"],
                "head": sample["head"],
                "dirty_files": sample["dirty_files"],
                "signs": sign_ages(life, now),
            }
            if sample["worktree"] and not sample["worktree_exists"]:
                ev["worktree_missing"] = True
            if waited > newest:
                ev["wait_ended"] = stamp(waited)
            events.append(("stalled", ev))
    elif sample["state"] == "working" and sample["worktree"]:
        if wait and now < wait["until"]:
            return events
        waited = st.get("wait_until") or 0
        since = now - max(st.get("stalled_at") or st["last_change"], waited)
        if since >= stall_s:
            st["stalled_at"] = now
            st["stalled_n"] = st.get("stalled_n", 0) + 1
            ev = {
                "minutes_quiet": minutes(quiet),
                "repeat": st["stalled_n"],
                "head": sample["head"],
                "dirty_files": sample["dirty_files"],
            }
            if not sample["worktree_exists"]:
                ev["worktree_missing"] = True
            if waited > st["last_change"]:
                ev["wait_ended"] = stamp(waited)
            events.append(("stalled", ev))
    return events


def progress(st, now):
    """A new commit or report restarts the long-running clock."""
    st["progress_at"] = now
    st["long_n"] = 0


def long_running(sample, st, now, stall_s, long_s, wait):
    """A working task that changed something within stall_s but made no commit or report
    for long_s since its last one, its Since or its first sample; again every long_s.
    A running wait holds it off; `inspect` from the third time (firstmate's
    demand-deep-inspection)."""
    if sample["state"] != "working" or not sample["worktree"] or not long_s or long_s <= 0 or (wait and now < wait["until"]):
        return []
    since = sample.get("since") if (sample.get("since") or 0) <= now else None
    start = max(st.get("progress_at") or 0, st.get("first_seen") or now, since or 0)
    busy = st.get("seen_change") or 0
    signs = (sample.get("life") or {}).get("signs") or {}
    for key in ("files", "fill", "session"):
        if signs.get(key) is not None and signs[key] <= now:
            busy = max(busy, signs[key])
    last = st.get("long_at") or 0
    if not busy or now - busy >= stall_s or now - max(start, last, min(st.get("wait_until") or 0, now)) < long_s:
        return []
    st["long_n"] = (st.get("long_n") or 0) + 1 if last >= start else 1
    st["long_at"] = now
    ev = {
        "minutes_without_commit": minutes(now - start),
        "repeat": st["long_n"],
        "head": sample["head"],
        "dirty_files": sample["dirty_files"],
        "minutes_since_change": minutes(now - busy),
        "files": changed_files(sample["worktree"], now) if sample.get("worktree_exists") else [],
        "log": crewmate_log(sample.get("crewmate", "")),
    }
    if sample.get("sheets"):
        ev["sheets"] = sheet_list(sample["sheets"], now)
    if st["long_n"] >= 3:
        ev["inspect"] = True
    return [("long-running", ev)]


DIGEST_FILES = 10
DIGEST_LOG_LINES = 6
DIGEST_LINE_CHARS = 200
TRANSCRIPT_TAIL_BYTES = 256 * 1024


def changed_files(worktree, now):
    """Up to DIGEST_FILES uncommitted files, newest first: [{"path", "status", "minutes_ago"}]."""
    found = sorted(dirty_entries(worktree), key=lambda item: item[0] or 0, reverse=True)
    return [{"path": path, "status": status, "minutes_ago": minutes(max(0.0, now - when)) if when else None}
            for when, path, status in found[:DIGEST_FILES]]


SESSION_ID = re.compile(r"[A-Za-z0-9-]{1,80}")


def crewmate_transcript(crewmate):
    """The newest transcript of a Claude Code session named crewmate, or None: its
    <config dir>/sessions/*.json record names the session id, and the transcript is
    <config dir>/projects/*/<id>.jsonl (folders Claude Code does not document)."""
    if not fc_text.whole(SAFE_SLUG, crewmate or ""):
        return None
    try:
        import fc_fill  # type: ignore[import-not-found]

        base = fc_fill.config_dir()
    except Exception:
        return None
    paths = []
    for record in glob.glob(os.path.join(base, "sessions", "*.json")):
        data = load_json(record, None)
        sid = data.get("sessionId") if isinstance(data, dict) and data.get("name") == crewmate else None
        if isinstance(sid, str) and fc_text.whole(SESSION_ID, sid):
            paths += glob.glob(os.path.join(base, "projects", "*", sid + ".jsonl"))
    try:
        return max(paths, key=os.path.getmtime) if paths else None
    except OSError:
        return None


def session_written(crewmate):
    """When the crewmate's session last wrote its transcript, or None."""
    path = crewmate_transcript(crewmate.strip())
    try:
        return os.stat(path).st_mtime if path else None
    except OSError:
        return None


def one_line(text):
    text = " ".join(str(text).split())
    return text if len(text) <= DIGEST_LINE_CHARS else text[: DIGEST_LINE_CHARS - 3] + "..."


def crewmate_log(crewmate):
    """The newest lines of the crewmate's own session, oldest first: what it said and
    which tools it ran (a Bash call by its description). [] when none can be read."""
    path = crewmate_transcript(crewmate)
    if not path:
        return []
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - TRANSCRIPT_TAIL_BYTES))
            raw = fh.read()
    except OSError:
        return []
    lines = []
    for text in reversed(raw.decode("utf-8", "replace").split("\n")):
        if len(lines) >= DIGEST_LOG_LINES:
            break
        try:
            entry = json.loads(text)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("type") != "assistant":
            continue
        content = (entry.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for part in reversed(content):
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text" and str(part.get("text", "")).strip():
                lines.append(one_line(part["text"]))
            elif part.get("type") == "tool_use":
                args = part.get("input") if isinstance(part.get("input"), dict) else {}
                what = args.get("description") or args.get("command") or args.get("file_path") or args.get("pattern") or ""
                lines.append(one_line("%s: %s" % (part.get("name", "tool"), what)))
    lines = lines[:DIGEST_LOG_LINES]
    lines.reverse()
    return lines


def valid_entry(st):
    """A task entry the watcher can use; a damaged one is started afresh."""
    if not isinstance(st, dict) or not isinstance(st.get("last_change"), NUMBER):
        return False
    for key in ("stalled_at", "never_at", "report_fired_at", "report_mtime", "wait_until", "wait_declared", "dialog_time",
                "progress_at", "long_at"):
        if st.get(key) is not None and not isinstance(st.get(key), NUMBER):
            return False
    for key in ("stalled_n", "never_n", "long_n"):
        if st.get(key) is not None and not isinstance(st.get(key), int):
            return False
    if st.get("sheets") is not None and not isinstance(st.get("sheets"), dict):
        return False
    dead_key = st.get("dead_key")
    if dead_key is not None and not (isinstance(dead_key, list) and len(dead_key) == 2):
        return False
    return True


def new_entry(now):
    return {
        "sig": None,
        "first_seen": now,
        "last_change": now,
        "commit": None,
        "report_fired": False,
        "report_mtime": None,
        "gone_pid": None,
        "stalled_at": None,
        "stalled_n": 0,
        "never_at": None,
        "never_n": 0,
    }


# ---------------------------------------------------------------- files


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    for _ in range(5):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            time.sleep(0.05)
    os.replace(tmp, path)


def stamp(now):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))


def append_event(fc_dir, record):
    with open(os.path.join(fc_dir, "events.log"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")


# ---------------------------------------------------------------- lock


def lock_interval(data):
    """The interval a lock record names, or None when it is no positive finite number."""
    raw = data.get("interval") or 30
    if isinstance(raw, str) and not fc_text.whole(ASCII_NUMBER, raw):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def lock_holder(lock_path):
    """Return the lock's record if a live watcher holds it, else None.

    A record that is no JSON object, or whose interval is no number, is stale
    (review 2, #21)."""
    data = load_json(lock_path, None)
    if not isinstance(data, dict):
        return None
    interval = lock_interval(data)
    if interval is None:
        return None
    try:
        age = time.time() - os.stat(lock_path).st_mtime
    except OSError:
        return None
    limit = max(120.0, 5.0 * interval)
    if age > limit:
        return None
    if not pid_alive(data.get("pid")):
        return None
    return data


def create_lock(lock_path, record):
    """Create the lock with its content in one step; FileExistsError if it exists.

    The record is written to a temp file and hard-linked into place, so no other
    watcher can ever read the lock half-written and take it for stale.
    """
    tmp = "%s.%d.tmp" % (lock_path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    try:
        try:
            os.link(tmp, lock_path)
        except FileExistsError:
            raise
        except (OSError, AttributeError, NotImplementedError):
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(record, fh)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def acquire_lock(lock_path, interval, takeover):
    """Take the lock. Return None on success, else the live holder's record."""
    holder = None
    record = {"pid": os.getpid(), "started": stamp(time.time()), "interval": interval}
    for _ in range(5):
        try:
            create_lock(lock_path, record)
            return None
        except FileExistsError:
            judged = load_json(lock_path, None)
            holder = lock_holder(lock_path)
            if holder is not None and not takeover:
                return holder
            if load_json(lock_path, None) != judged:
                continue
            if not isinstance(judged, dict) or lock_interval(judged) is None:
                try:
                    append_event(os.path.dirname(lock_path), {
                        "event": "note", "time": stamp(time.time()),
                        "note": "watch.lock was damaged (no record or no number as its interval); taken as stale and replaced"})
                except OSError:
                    pass
            try:
                os.remove(lock_path)
            except OSError:
                time.sleep(0.1)
    return holder or {"pid": None}


def lock_is_mine(lock_path):
    data = load_json(lock_path, None)
    return isinstance(data, dict) and data.get("pid") == os.getpid()


def release_lock(lock_path):
    if lock_is_mine(lock_path):
        try:
            os.remove(lock_path)
        except OSError:
            pass


# ---------------------------------------------------------------- modes


def told_seq(fc_dir):
    data = load_json(os.path.join(fc_dir, TOLD), {})
    seq = data.get("seq") if isinstance(data, dict) else 0
    return seq if isinstance(seq, int) else 0


def mail(fc_dir):
    """The evidence of a `note` event: the rows others queued that no actor was shown and no watcher told, or None."""
    try:
        rows, claims = fb_wake.read_rows(fc_dir), fb_wake.read_claims(fc_dir)
    except fb_wake.FirstboatError:
        return None  # a damaged queue is told by the next drain
    told = told_seq(fc_dir)
    new = [row for row in rows if row["kind"] in MAIL_KINDS and row["seq"] > told and str(row["seq"]) not in claims]
    if not new:
        return None
    return {"rows": [{"seq": row["seq"], "kind": row["kind"], "key": row["key"], "payload": row["payload"][:300]} for row in new],
            "check": 'the line is only the doorbell: fb_wake.py drain --actor captain --dir "%s", then act on the record it names' % fc_dir}


def told(fc_dir, evidence):
    save_json(os.path.join(fc_dir, TOLD), {"seq": max(row["seq"] for row in evidence["rows"])})


def reconcile(repo):
    """Every poll: what the crewmates of a secondmate owe the parent channel, and old ends nobody acted on."""
    import fc_inactive_reconcile  # it uses this module, so not at the top
    fc_inactive_reconcile.quietly(repo)


def takeover(fc_dir):
    """Nobody heard the watcher before this one: its rows are shown again, and their notes wake again."""
    fb_wake.release(fc_dir)
    if told_seq(fc_dir):
        save_json(os.path.join(fc_dir, TOLD), {"seq": 0})


def read_watched(repo, fc_dir, errors=None):
    """Return (all rows, rows in a watched state), or (None, None) without a table.

    A crew.md that is not UTF-8 counts as no table; its reason goes into errors when
    a list is given. A watched row whose slug breaks SAFE_SLUG is left out (refused).
    """
    try:
        rows = parse_tasks(os.path.join(fc_dir, "crew.md"))
    except OSError:
        return None, None
    except CrewUnreadable as error:
        if errors is not None:
            errors.append(str(error))
        return None, None
    if rows is None:
        return None, None
    # A Copilot's row (Crewmate "copilot <name>", fb_copilot.py task; a Codex's "codex <name>") has no terminal to sample: fb_watch.py
    # watches it.
    watched = [r for r in rows if r.get("state", "").lower() in WATCHED_STATES and fc_text.whole(SAFE_SLUG, r.get("task", ""))
               and not r.get("crewmate", "").strip().lower().startswith(("copilot ", "codex "))]
    return rows, watched


def refused_slugs(rows):
    """Slugs of watched-state rows that break SAFE_SLUG: never sampled, never a path."""
    found = []
    for r in rows or []:
        if r.get("state", "").lower() in WATCHED_STATES and not fc_text.whole(SAFE_SLUG, r.get("task", "")):
            found.append(r.get("task", ""))
    return found


def refused_error(rows, repo):
    """The exit-4 line for watched rows whose slug breaks SAFE_SLUG (fixes-review #4)."""
    refused = refused_slugs(rows)
    return {
        "event": "error",
        "error": "task slug(s) %s in .firstclaude/crew.md break the slug rule (letters, digits, dot, dash, "
        "underscore, at most 64, starting with a letter or digit); rename the row" % ", ".join(repr(slug) for slug in refused),
        "refused": refused,
        "repo": repo,
    }


def pr_rows(rows):
    """Rows in state `reported` whose PR cell holds a URL."""
    found = []
    for r in rows or []:
        url = r.get("pr", "").strip()
        if r.get("state", "").lower() == PR_STATE and url.startswith(("https://", "http://")):
            found.append(r)
    return found


def gh_command(override=None):
    """The gh argv prefix: the --gh-command JSON list if given, else gh from PATH, else None."""
    if override is not None:
        if isinstance(override, list) and override and all(isinstance(a, str) for a in override):
            return override
        return None
    found = shutil.which("gh")
    return [found] if found else None


def pr_fields(url, gh_override=None):
    """The pull request's fields from gh as a dict, or None on any problem (no gh, no login, offline)."""
    prefix = gh_command(gh_override)
    if prefix is None:
        return None
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        out = subprocess.run(
            prefix + ["pr", "view", url, "--json", PR_FIELDS],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=GH_TIMEOUT_S,
            creationflags=flags,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        fields = json.loads(out.stdout.decode("utf-8", "replace"))
    except ValueError:
        return None
    if not isinstance(fields, dict) or not isinstance(fields.get("state"), str) or not fields["state"]:
        return None
    return fields


def health(fields):
    """(health, failed check names) of an open pull request's gh fields; pure.

    red: a check run concluded FAILURE, CANCELLED, TIMED_OUT, ACTION_REQUIRED or
    STARTUP_FAILURE, or a status context is FAILURE or ERROR. conflict: mergeable
    CONFLICTING or mergeStateStatus DIRTY. changes-requested: reviewDecision
    CHANGES_REQUESTED. Else ok; pending checks are ok. Red wins over conflict, conflict
    over changes-requested."""
    failed = []
    checks = fields.get("statusCheckRollup")
    if not isinstance(checks, list):
        checks = []
    for item in checks:
        if not isinstance(item, dict):
            continue
        verdict = item.get("conclusion") or item.get("state") or ""
        if str(verdict).upper() in CHECK_BAD:
            name = item.get("name") or item.get("context") or "?"
            if name not in failed:
                failed.append(str(name))
    if failed:
        return "red", failed[:FAILED_CHECKS_MAX]
    if str(fields.get("mergeable") or "").upper() == "CONFLICTING":
        return "conflict", []
    if str(fields.get("mergeStateStatus") or "").upper() == "DIRTY":
        return "conflict", []
    if str(fields.get("reviewDecision") or "").upper() == "CHANGES_REQUESTED":
        return "changes-requested", []
    return "ok", []


def valid_pr_entry(entry):
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("url"), str)
        and (entry.get("checked") is None or isinstance(entry.get("checked"), NUMBER))
        and (entry.get("fired") is None or isinstance(entry.get("fired"), str))
        and (entry.get("health") is None or entry.get("health") in PR_HEALTHS)
        and isinstance(entry.get("since", ""), str)
        and (
            entry.get("failed_checks") is None
            or (isinstance(entry.get("failed_checks"), list) and all(isinstance(n, str) for n in entry["failed_checks"]))
        )
    )


def check_prs(rows, state, now, pr_interval, gh_override=None, resets=None, touch=None):
    """Return {slug: evidence} for pull requests that were merged or closed, or that
    turned bad while open (red, conflict, changes-requested) after an ok reading, no
    reading or a bad reading of another kind."""
    fired = {}
    book = state.get("_pr")
    if not isinstance(book, dict):
        if book is not None and resets is not None:
            resets.append("_pr")
        book = {}
        state["_pr"] = book
    for row in rows:
        slug = row["task"]
        url = row["pr"].strip()
        entry = book.get(slug)
        if entry is not None and not valid_pr_entry(entry) and resets is not None:
            resets.append(slug)
        if not valid_pr_entry(entry) or entry.get("url") != url:
            entry = {"url": url, "checked": None, "fired": None}
            book[slug] = entry
        since = (row.get("since") or row.get("time") or "").strip()
        if entry.setdefault("since", since) != since:
            # the row was sent back for a fix and is reported again: a pull request still bad is news
            entry["since"] = since
            entry["health"] = None
        if entry["checked"] is not None and now - entry["checked"] < pr_interval:
            continue
        entry["checked"] = now
        fields = pr_fields(url, gh_override)
        if touch is not None:
            touch()
        entry["unread"] = fields is None
        if fields is None:
            continue
        current = fields["state"].upper()
        if current in PR_DONE:
            if entry.get("fired") != current:
                entry["fired"] = current
                fired[slug] = {"url": url, "state": current}
            continue
        if current != "OPEN":
            continue
        reading, failed = health(fields)
        before = entry.get("health")
        entry["health"] = reading
        entry["failed_checks"] = failed
        if reading != "ok" and reading != before:
            fired[slug] = {"url": url, "state": "OPEN", "health": reading, "failed_checks": failed}
    return fired


def unread_prs(rows, state):
    """Slugs of the watched pull requests whose last gh call gave nothing: no gh, no login, no network."""
    book = state.get("_pr") if isinstance(state, dict) else None
    if not isinstance(book, dict):
        return []
    return sorted(r["task"] for r in rows if isinstance(book.get(r["task"]), dict) and book[r["task"]].get("unread") is True)


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def once_prs(rows, state):
    """The watched pull requests with their last remembered health; --once calls no gh."""
    book = state.get("_pr") if isinstance(state, dict) else None
    if not isinstance(book, dict):
        book = {}
    listed = []
    for r in pr_rows(rows):
        url = r["pr"].strip()
        entry = book.get(r["task"])
        known = valid_pr_entry(entry) and entry.get("url") == url
        listed.append(
            {
                "slug": r["task"],
                "url": url,
                "health": entry.get("health") if known else None,
                "failed_checks": (entry.get("failed_checks") or []) if known else [],
            }
        )
    return listed


def run_once(repo, fc_dir, lock_path):
    errors = []
    rows, watched = read_watched(repo, fc_dir, errors)
    if rows is None:
        emit({"event": "error", "error": errors[0] if errors else "no Tasks table in .firstclaude/crew.md", "repo": repo})
        return EXIT_ERROR
    state = load_json(os.path.join(fc_dir, "watch-state.json"), {})
    now = time.time()
    tasks = []
    for row in watched:
        sample = sample_task(repo, fc_dir, row)
        st = state.get(sample["slug"])
        if valid_entry(st) and st.get("sig") == signature(sample):
            sample["minutes_quiet"] = minutes(now - st["last_change"])
        else:
            sample["minutes_quiet"] = 0.0
        if sample["wait"]:
            sample["wait"] = describe_wait(sample["wait"], now)
        tasks.append(sample)
    holder = lock_holder(lock_path)
    emit(
        {
            "event": "sample",
            "time": stamp(now),
            "repo": repo,
            "watcher_pid": holder.get("pid") if holder else None,
            "tasks": tasks,
            "refused": refused_slugs(rows),
            "prs": once_prs(rows, state),
        }
    )
    # A refused row is an error, as in the watcher (fixes-review #4).
    return EXIT_ERROR if refused_slugs(rows) else 0


def find_repo_upward(start):
    path = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(path, ".firstclaude", "crew.md")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def run_watch(args, repo, fc_dir, lock_path):
    errors = []
    rows, watched = read_watched(repo, fc_dir, errors)
    if rows is None:
        emit({"event": "error", "error": errors[0] if errors else "no Tasks table in .firstclaude/crew.md", "repo": repo})
        return EXIT_ERROR
    if refused_slugs(rows):
        emit(refused_error(rows, repo))
        return EXIT_ERROR
    holder = acquire_lock(lock_path, args.interval, args.takeover)
    if holder is not None:
        emit({"event": "locked", "pid": holder.get("pid"), "started": holder.get("started"), "repo": repo})
        return EXIT_LOCKED
    if args.takeover:
        takeover(fc_dir)

    state_path = os.path.join(fc_dir, "watch-state.json")
    # --test-clock: a fake clock for the tests; a sleep advances it at once.
    fake = [args.test_clock]

    def clock():
        return time.time() if fake[0] is None else fake[0]

    def pause(seconds):
        if fake[0] is None:
            time.sleep(seconds)
        else:
            fake[0] += seconds

    started = clock()
    stall_s = args.stall * 60.0
    grace_s = args.start_grace * 60.0
    max_s = args.max_minutes * 60.0
    settle_s = max(REPORT_SETTLE_S, args.interval)
    long_min = args.long_running if args.long_running is not None else config_minutes(fc_dir, "long-running", LONG_RUNNING_MIN)
    long_s = long_min * 60.0
    low_gb = args.low_memory if args.low_memory is not None else low_memory_gb(fc_dir)

    def slugs_of(name, found):
        return [] if name in ("low-memory", "note") else sorted(found)

    def touch_lock():
        try:
            os.utime(lock_path, None)
        except OSError:
            pass

    marks = []  # the unread messages told now: marked once they stand in the wake queue

    def steer_log(text):
        append_event(fc_dir, {"event": "steer", "time": stamp(clock()), "slugs": [], "evidence": {"text": text}, "watcher_pid": os.getpid()})

    def finish(now, primary, slugs, evidence, other):
        record = {
            "event": primary,
            "time": stamp(now),
            "slugs": slugs,
            "evidence": evidence,
            "watcher_pid": os.getpid(),
        }
        if other:
            record["other"] = other
        # the lines of a check are in the queue already: fb_watch_ticks.py has put each of them there
        parts = [] if primary == "check" else [{"event": primary, "slugs": slugs, "evidence": evidence}]
        for part in parts + list(other):
            if part["event"] == "note":
                continue  # its rows stand in the queue already
            fb_wake.append(fc_dir, part["event"], ",".join(part["slugs"]), json.dumps(part, sort_keys=True), now)
        for mark in marks:
            fb_inbox_watch.quietly(mark)
        emit(record)
        return EXIT[primary]

    read_fails = 0
    try:
        while True:
            if not lock_is_mine(lock_path):
                emit({"event": "superseded", "time": stamp(time.time())})
                return EXIT_SUPERSEDED
            now = clock()
            errors = []
            rows, watched = read_watched(repo, fc_dir, errors)
            # A crew.md that turned unreadable or holds a refused row: exit 4 at once,
            # as at the start, never a silent sample until the timeout (fixes-review #1, #4).
            problem = None
            if errors:
                problem = {"event": "error", "error": errors[0], "repo": repo}
            elif refused_slugs(rows):
                problem = refused_error(rows, repo)
            elif rows is None:
                # Gone or without a Tasks table: one failed read can be a save in progress.
                read_fails += 1
                if read_fails >= READ_FAILS_MAX:
                    reason = "is missing" if not os.path.isfile(os.path.join(fc_dir, "crew.md")) else "has no Tasks table"
                    problem = {"event": "error", "error": ".firstclaude/crew.md %s (%d reads in a row)" % (reason, read_fails), "repo": repo}
            else:
                read_fails = 0
            if problem is not None:
                problem["time"] = stamp(now)
                problem["watcher_pid"] = os.getpid()
                append_event(fc_dir, problem)
                emit(problem)
                return EXIT_ERROR
            open_prs = pr_rows(rows)
            if args.test_clock is None:
                reconcile(repo)
            letters = mail(fc_dir)
            if rows is not None and not watched and not open_prs and not letters and not args.mailbox and not fb_watch_ticks.crew_keep(repo):
                rec = {"event": "no-tasks", "time": stamp(now), "slugs": [], "evidence": {}}
                rec["watcher_pid"] = os.getpid()
                append_event(fc_dir, rec)
                return finish(now, "no-tasks", [], {}, [])

            fb_afk_start.tick()   # the escalations of an away session, when their batch is due
            silent = fc_decisions.silent_tasks(repo)
            fired = {}
            if watched or open_prs or letters:
                state = load_json(state_path, {})
                if not isinstance(state, dict):
                    state = {}
                resets = []
                done = check_prs(
                    open_prs, state, now, args.pr_interval, args.gh_command, resets, touch_lock
                )
                if done:
                    fired["pr"] = done
                for row in watched or []:
                    sample = sample_task(repo, fc_dir, row, now)
                    st = state.get(sample["slug"])
                    if not valid_entry(st):
                        if st is not None:
                            resets.append(sample["slug"])
                        st = new_entry(now)
                        state[sample["slug"]] = st
                    wait = sample["wait"]
                    if wait and st.get("wait_declared") != wait["declared"]:
                        # Not a wake-up: the declaration is only written down.
                        append_event(
                            fc_dir,
                            {
                                "event": "wait",
                                "time": stamp(now),
                                "slugs": [sample["slug"]],
                                "evidence": describe_wait(wait, now),
                                "watcher_pid": os.getpid(),
                            },
                        )
                    for name, evidence in evaluate(repo, sample, st, now, stall_s, grace_s, settle_s, long_s, fc_dir):
                        if name in ("stalled", "long-running", "never-started") and sample["slug"] in silent:
                            continue
                        if name == "report" and report_ends_wait(repo, sample, evidence):
                            try:
                                os.remove(wait_path(fc_dir, sample["slug"]))
                            except OSError:
                                pass
                            else:
                                evidence["wait_cleared"] = True
                                st["wait_until"] = min(st.get("wait_until") or now, now)
                                st["wait_open"] = False
                        fired.setdefault(name, {})[sample["slug"]] = evidence
                    steers, rung = fb_inbox_watch.check_laptop(
                        fc_dir, sample, lambda crewmate=sample["crewmate"]: session_written(crewmate), steer_log, now)
                    marks.extend(rung)
                    for name, evidence in steers:
                        fired.setdefault(name, {})[sample["slug"]] = evidence
                    touch_lock()
                fb_inbox_watch.raise_alarm(fc_dir, {row["task"] for row in watched or []}, steer_log, now)
                for slug in resets:
                    append_event(
                        fc_dir,
                        {
                            "event": "state-reset",
                            "time": stamp(now),
                            "slugs": [slug],
                            "evidence": {"reason": "damaged entry in watch-state.json, started afresh"},
                            "watcher_pid": os.getpid(),
                        },
                    )
                memory = low_memory(state, free_memory_gb()[0] if args.test_free_gb is None else args.test_free_gb, low_gb)
                if memory:
                    fired["low-memory"] = memory
                if letters:
                    fired["note"] = letters
                if fired and not lock_is_mine(lock_path):
                    emit({"event": "superseded", "time": stamp(time.time())})
                    return EXIT_SUPERSEDED
                for name in PRIORITY:
                    if name in fired:
                        append_event(
                            fc_dir,
                            {
                                "event": name,
                                "time": stamp(now),
                                "slugs": slugs_of(name, fired[name]),
                                "evidence": fired[name],
                                "watcher_pid": os.getpid(),
                            },
                        )
                save_json(state_path, state)
                if letters:
                    told(fc_dir, letters)
                if fired.get("pr") and args.test_clock is None:
                    reconcile(repo)  # a merge just seen goes up before this watcher ends

            if fired:
                fb_watch_ticks.something_happened(fc_dir)
                order = [n for n in PRIORITY if n in fired]
                other = [{"event": n, "slugs": slugs_of(n, fired[n]), "evidence": fired[n]} for n in order[1:]]
                return finish(now, order[0], slugs_of(order[0], fired[order[0]]), fired[order[0]], other)

            lines = fb_watch_ticks.crew(repo, now)
            if lines:
                found = fb_watch_ticks.evidence(fc_dir, lines)
                append_event(fc_dir, {"event": "check", "time": stamp(now), "slugs": [], "evidence": found, "watcher_pid": os.getpid()})
                after = mail(fc_dir)
                if after and all(row["kind"] == "check" for row in after["rows"]):
                    told(fc_dir, after)
                return finish(now, "check", [], found, [])

            if now - started >= max_s:
                slugs = sorted(r["task"] for r in (watched or []) + open_prs)
                evidence = {"minutes_watched": minutes(now - started)}
                late = sorted(r["task"] for r in watched or [] if r["task"] not in silent and slow_facts(fc_dir, r["task"], now).get("past_expected"))
                if late:
                    evidence["past_expected"] = late
                    evidence["check"] = SLOW_CHECK
                unread = unread_prs(open_prs, load_json(state_path, {}))
                if unread:
                    evidence["prs_not_read"] = unread
                rec = {"event": "timeout", "time": stamp(now), "slugs": slugs, "evidence": evidence}
                rec["watcher_pid"] = os.getpid()
                append_event(fc_dir, rec)
                return finish(now, "timeout", slugs, evidence, [])

            touch_lock()
            pause(args.interval)
    except KeyboardInterrupt:
        return 130
    finally:
        release_lock(lock_path)


def run_home(args, home):
    """Wait for a row in the home's own wake queue. One JSON line, as run_watch."""
    fc_dir = os.path.join(home, ".firstclaude")
    lock_path = os.path.join(fc_dir, "home-watch.lock")
    os.makedirs(fc_dir, exist_ok=True)
    holder = acquire_lock(lock_path, args.interval, args.takeover)
    if holder is not None:
        emit({"event": "locked", "pid": holder.get("pid"), "started": holder.get("started"), "home": home})
        return EXIT_LOCKED
    started = time.time()

    def finish(event, evidence):
        record = {"event": event, "time": stamp(time.time()), "slugs": [], "evidence": evidence, "home": home, "watcher_pid": os.getpid()}
        append_event(fc_dir, record)
        emit(record)
        return EXIT[event]

    try:
        if args.takeover:
            takeover(fc_dir)
        while True:
            if not lock_is_mine(lock_path):
                emit({"event": "superseded", "time": stamp(time.time())})
                return EXIT_SUPERSEDED
            if os.path.lexists(os.path.join(home, ".fc-secondmate-home")):
                reconcile(home)
            letters = mail(fc_dir)
            if letters:
                told(fc_dir, letters)
                return finish("note", letters)
            if time.time() - started >= args.max_minutes * 60.0:
                return finish("timeout", {"minutes_watched": minutes(time.time() - started)})
            os.utime(lock_path, None)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 130
    finally:
        release_lock(lock_path)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Watch the firstclaude crew without a model call. Exits with one JSON "
        "line and a distinct exit code when a task needs firstboat.",
        epilog="Exit codes: 0 once, 3 locked, 4 no crew.md, 5 superseded, 10 report, "
        "11 stalled, 12 gone, 13 never-started, 14 no-tasks, 15 timeout, 16 pr (merged, closed, or open and red/conflict/changes-requested), "
        "17 dialog, 18 long-running, 19 low-memory, 20 note, 21 unread, 22 doorbell, 23 check.",
    )
    parser.add_argument("--repo", default=os.getcwd(), help="repo that holds .firstclaude/ (default: cwd)")
    parser.add_argument("--interval", type=float, default=30.0, help="seconds between samples (default 30)")
    parser.add_argument("--stall", type=float, default=15.0, help="minutes without change on a working task (default 15)")
    parser.add_argument(
        "--long-running",
        type=float,
        default=None,
        help="minutes a busy working task may go without a commit or report (default: config.md long-running, else 20; 0 = off)",
    )
    parser.add_argument("--low-memory", type=float, default=None,
                        help="GB of free memory below which low-memory fires (default: config.md low-memory, else 4; 0 = off)")
    parser.add_argument("--test-free-gb", type=float, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--start-grace", type=float, default=5.0, help="minutes without change on a sent task (default 5)")
    parser.add_argument("--max-minutes", type=float, default=120.0, help="exit with timeout after this long (default 120)")
    parser.add_argument(
        "--pr-interval",
        type=float,
        default=120.0,
        help="seconds between gh checks of a reported row's pull request (default 120)",
    )
    parser.add_argument("--gh-command", type=json.loads, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--test-clock", type=float, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--once", action="store_true", help="print the current sample and exit; writes nothing")
    parser.add_argument("--mailbox", action="store_true", help="with no task open, wait for a note instead of ending with no-tasks")
    parser.add_argument("--home", help="watch the wake queue of this firstboat home and no repo")
    parser.add_argument("--takeover", action="store_true", help="replace a running watcher; the old one exits with 5")
    args = parser.parse_args(argv)

    if args.home:
        return run_home(args, os.path.abspath(args.home))
    repo = os.path.abspath(args.repo)
    fc_dir = os.path.join(repo, ".firstclaude")
    lock_path = os.path.join(fc_dir, "watch.lock")
    if not os.path.isfile(os.path.join(fc_dir, "crew.md")):
        emit({"event": "error", "error": ".firstclaude/crew.md not found", "repo": repo})
        return EXIT_ERROR
    if args.once:
        return run_once(repo, fc_dir, lock_path)
    return run_watch(args, repo, fc_dir, lock_path)


if __name__ == "__main__":
    sys.exit(main())
