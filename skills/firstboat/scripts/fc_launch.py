#!/usr/bin/env python3
"""fc_launch.py - start, check, stop and relaunch a firstclaude crewmate.

A crewmate is a visible Claude Code terminal running in the task's worktree.
Standard library only; Windows, macOS, Linux. Described in ../launch.md.

  python fc_launch.py spawn    --worktree <path> --slug <slug> --brief <path> [--name <n>] [--allow-once]
  python fc_launch.py status   --slug <slug>
  python fc_launch.py stop     --slug <slug> [--clear-pointer]
  python fc_launch.py relaunch --slug <slug> [--continue] [--allow-once]

Every subcommand prints one JSON line. State: <state dir>/pids/<slug>.json,
state dir = --state, default ./.firstclaude (run it from the repo root), or
<repo>/.firstclaude with --repo <repo root>, which works from any folder.

spawn also writes the crewmate's pointer file, <config dir>/firstclaude/crew/<name>.json
(fc_pointer.py), once the launch is confirmed: name, repo, slug, brief, worktree,
firstboat from the repo's crew.md, the time. Nobody writes it by hand.
relaunch keeps it. stop leaves it, because a stop may be followed by a relaunch;
stop --clear-pointer, passed at the task's end, removes it, also when the
record holds no pid (a launch that never checked in: nothing to stop, exit 0).
A stop of a launch still in flight (see below) writes a stop request, says so
("stop_requested": true, exit 0), and the wrapper ends at its check-in without
leaving a live session. The repo is the
folder that holds the state dir, so no pointer is written for a state dir that
is not named .firstclaude.

spawn keeps to "Launch up to <N>" of the crew file that applies:
the repo's own crew.md when it holds a Crew table (fc_init.py --crew local),
else the global <config dir>/firstclaude/crew.md (fc_crew.py set-cap). They
count the launched crewmates alive now from the pid records, pids/*.json: with
the repo's own cap in this state dir alone, with the global cap in this state
dir and in the .firstclaude/ of every registered project. The task's own slug
is not counted. A launch in flight counts too: a record written by spawn that
has no pid, no error and no end yet, requested less than 60 s ago (three times
the 20 s check-in); an older one without a pid no longer blocks. N of them
already is a refusal, exit 9, and the line names them. A pid record that cannot be
read is counted as alive, since whether it runs cannot be told, and is named under
"unreadable"; it never blocks a launch on its own. Without the line, or with N = 0, it refuses too, unless
--allow-once, which firstboat passes only on the user's word for this one
launch; --allow-once never passes a cap that is set.

relaunch replaces a session that was launched with permission: while the slug's
own session is alive or in flight it is not counted against the cap and not
refused at N = 0 or without the line. A slug whose session was stopped or died
counts like a spawn (exit 9 at the cap). Without a record it refuses, exit 5:
use spawn. Every
check that can refuse a launch runs before relaunch stops the live session,
so a refused relaunch leaves that session running.

At a confirmed launch spawn also writes the crewmate's row, Opened "launched",
into that crew file (fc_crew.py add); a row that is there keeps its other cells.
A failure there is a note in the result, "crew_note", not a failed launch.
Like the pointer, no row is written for a state dir not named .firstclaude.

Before a claude session starts, spawn registers its worktree and the repo's main
checkout as trusted in the user's own .claude.json (fc_claude_trust.py, from
firstmate), so that Claude Code's trust question does not hold the crewmate
before it reads its brief. A registration that is refused is a refused launch,
exit 10. relaunch registers before it stops the live session. A --command that
is not claude needs no trust, and a dry run registers nothing.

Exit codes:
  0  done (status: read the "state" field: alive, gone or unknown)
  2  bad input: missing worktree or brief, bad slug, refused permission mode
  3  no terminal could be opened; nothing was launched
  4  a terminal command ran but the session never checked in; launch unconfirmed
  5  no pid record for this slug
  6  stop failed, or the record holds no pid to stop
  7  the slug already has a live session or a launch in flight, is recorded with
     another worktree, or a newer launch took this one's place
  8  a crewmate of that name already holds another open task (the line names it),
     or its present pointer cannot be checked; nothing was launched
  9  the launch cap is reached, or there is none (no "Launch up to" line, or 0)
     and no --allow-once, or the repo's crew.md that would hold it cannot be read;
     nothing was launched
  10 the worktree could not be registered as trusted; nothing was launched

How the pid is obtained: the terminal does not run `claude` directly. It runs
this file's hidden `_run` subcommand, which reads the record, starts the
command as its child, and writes its own pid and the child's pid back. That
works the same in every terminal and needs no environment variables.

Every launch of a slug has a number ("launches" in its record, `_run --launch`).
A terminal that opens late starts nothing when its number is no longer the
current one, when a stop was asked meanwhile, or when another terminal of the
same launch checked in first. Check-in, stop and spawn take the record's lock
(fc_text.locked), so only one of them decides at a time.
"""

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_claude_trust  # type: ignore[import-not-found]  # noqa: E402
import fc_lease_lib  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_BAD_INPUT = 2
EXIT_NO_TERMINAL = 3
EXIT_UNCONFIRMED = 4
EXIT_NO_RECORD = 5
EXIT_STOP_FAILED = 6
EXIT_CONFLICT = 7
EXIT_POINTER = 8
EXIT_CAP = 9
EXIT_TRUST = 10

SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# bypassPermissions and dontAsk are never passed. auto is allowed because it is only
# ever the user's explicit choice for a launch, never the default.
ALLOWED_PERMISSION_MODES = ("manual", "plan", "acceptEdits", "auto")
# the aliases `claude --model` takes (claude --help); a launched crewmate starts on the model its brief names
MODELS = ("sonnet", "opus", "fable")
# the levels `claude --effort` takes (claude --help)
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MODEL_LINE = re.compile(r"^Model: (\S+)\s*$", re.M)
EFFORT_LINE = re.compile(r"^Effort: (\S+)\s*$", re.M)


def brief_model(brief, line=MODEL_LINE):
    """The model (with EFFORT_LINE: the effort) named in the brief's header, or None for a brief without one."""
    try:
        with open(brief, encoding="utf-8") as handle:
            found = line.search(handle.read(4000).split("\n## ", 1)[0])
    except OSError:
        return None
    return found.group(1) if found else None
# For a program other than claude (a test stand-in), a token holding any of these
# (case, quotes and carets ignored) is refused (from `claude --help` 2.1.339).
SKIPPING_TOKENS = (
    "dangerously-skip-permissions",
    "bypasspermissions",
    "dontask",
    "allowedtools",
    "allowed-tools",
    "permission-prompt-tool",
    "permission-prompts",
)
# No shell ever runs a command, so a token that only a shell would read is refused.
SHELL_CHARACTERS = set("|&<>^%$`")
# The only programs a command may start: claude, Python (tests), `cmd /c echo` (smoke tests).
PYTHON_NAMES = ("python", "python3", "py", "pythonw")
PROGRAM_SUFFIXES = ("", ".exe")
CLAUDE_SUFFIXES = ("", ".exe", ".cmd")
LINUX_TERMINALS = ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm")
CHECK_IN_SECONDS = 20.0
CONFIRM_SECONDS = 2.0
IN_FLIGHT_SECONDS = 60.0


class LaunchError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- pid record


def check_slug(slug):
    """Refuse a slug that is not one plain name: no path part, no line break (exit 2)."""
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise LaunchError(EXIT_BAD_INPUT, "bad slug %r: letters, digits, . _ - only" % slug)
    return slug


def record_path(state_dir, slug):
    """The pid record of a slug; every path into pids/ is built here, after the slug check."""
    return os.path.join(state_dir, "pids", check_slug(slug) + ".json")


def read_record(state_dir, slug):
    path = record_path(state_dir, slug)
    if not os.path.isfile(path):
        return None
    for _ in range(5):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            time.sleep(0.1)
    raise LaunchError(EXIT_NO_RECORD, "pid record is unreadable: " + path)


def write_record(state_dir, slug, record):
    path = record_path(state_dir, slug)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2)
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            if attempt == 9:
                raise
            time.sleep(0.1)


def update_record(state_dir, slug, changes):
    record = read_record(state_dir, slug) or {}
    record.update(changes)
    write_record(state_dir, slug, record)
    return record


@contextlib.contextmanager
def record_lock(state_dir, slug):
    """Hold the slug's pid record from a read to the write that depends on it. The wait outlasts a stale lock."""
    try:
        with fc_text.locked(record_path(state_dir, slug), wait=fc_text.LOCK_STALE + 5):
            yield
    except fc_text.LockBusy as error:
        raise LaunchError(EXIT_CONFLICT, str(error))


def update_launch(state_dir, slug, number, changes):
    """update_record for one launch: a record that belongs to a newer launch is left alone."""
    with record_lock(state_dir, slug):
        record = read_record(state_dir, slug) or {}
        if number is not None and record.get("launches") != number:
            return record
        return update_record(state_dir, slug, changes)


# ------------------------------------------------------------ process checks


def _kernel32():
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    return ctypes, wintypes, k32


def _windows_probe(pid):
    """(alive, token) for a Windows pid; alive is True, False or None."""
    try:
        ctypes, wintypes, k32 = _kernel32()
    except Exception:
        return None, None
    handle = k32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # no such process
            return False, None
        if error == 5:  # access denied: it exists, it is not ours
            return True, None
        return None, None
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None, None
        times = [wintypes.FILETIME() for _ in range(4)]
        token = None
        if k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            token = "%d.%d" % (times[0].dwHighDateTime, times[0].dwLowDateTime)
        return code.value == 259, token  # 259 = STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def _posix_probe(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False, None
    except PermissionError:
        return True, None
    except OSError:
        return None, None
    token = None
    try:
        out = subprocess.run(
            ["ps", "-o", "stat=,lstart=", "-p", str(int(pid))],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
        if out:
            if out.split()[0].startswith("Z"):  # a zombie is a process that ended
                return False, None
            token = " ".join(out.split()[1:])
    except (OSError, subprocess.SubprocessError):
        pass
    return True, token


def probe(pid):
    """(alive, token). The token is the process start time: it tells a reused pid apart."""
    if os.name == "nt":
        return _windows_probe(pid)
    return _posix_probe(pid)


def state_of(record):
    """alive, gone or unknown for a pid record."""
    if record.get("ended"):
        return "gone"
    pid = record.get("pid")
    if not pid:
        return "unknown"
    alive, token = probe(pid)
    if alive is None:
        return "unknown"
    if not alive:
        return "gone"
    if record.get("pid_token") and token and record["pid_token"] != token:
        return "gone"  # the number now belongs to some other process
    return "alive"


def _posix_tree(pid):
    found = []
    try:
        out = subprocess.run(
            ["pgrep", "-P", str(int(pid))], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    for line in out.split():
        if line.isdigit():
            found.extend(_posix_tree(int(line)))
    found.append(int(pid))
    return found


def kill_tree(pid, force=False):
    """End a process and everything it started. Returns a short description."""
    if os.name == "nt":
        done = subprocess.run(
            ["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, text=True
        )
        return "taskkill /T /F -> %d" % done.returncode
    sig = signal.SIGKILL if force else signal.SIGTERM
    pids = _posix_tree(pid)
    for one in pids:
        try:
            os.kill(one, sig)
        except OSError:
            pass
    return "%s -> %d processes" % (sig.name, len(pids))


def wait_ended(state_dir, slug, seconds):
    """The record if its session ends within the given seconds, else None."""
    deadline = time.time() + seconds
    while True:
        current = read_record(state_dir, slug) or {}
        if current.get("ended"):
            return current
        if time.time() >= deadline:
            return None
        time.sleep(0.2)


def wait_gone(record, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if state_of(record) == "gone":
            return True
        time.sleep(0.2)
    return state_of(record) == "gone"


# ------------------------------------------------------------------ pointer


def pointer_module():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import fc_pointer  # type: ignore[import-not-found]

    return fc_pointer


def pointer_repo(state_dir):
    """The repo a pointer names: the folder holding the state dir, when that is named .firstclaude."""
    state_dir = os.path.abspath(state_dir)
    if os.path.basename(state_dir) != ".firstclaude" or not os.path.isdir(os.path.dirname(state_dir)):
        return None
    return os.path.dirname(state_dir)


def clear_pointer(state_dir, slug, record):
    """Remove the pointer of the record's crewmate if it names this task. Returns (cleared, note)."""
    repo = pointer_repo(state_dir)
    name = record.get("name") or "fc-" + slug
    if repo is None:
        return False, "the state dir is not a .firstclaude folder; no pointer belongs to it"
    try:
        done = pointer_module().clear(name, slug, repo)
    except Exception as error:
        return False, getattr(error, "message", str(error))
    return bool(done.get("cleared")), done.get("note")


def crew_modules():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import fc_crew  # type: ignore[import-not-found]
    import fc_fill  # type: ignore[import-not-found]

    return fc_crew, fc_fill


def alive_launched(state_dir, slug, every_project):
    """Names of the launched crewmates alive now, from the pid records; the slug itself left out."""
    _, fill = crew_modules()
    folders = [os.path.abspath(state_dir)]
    if every_project:
        for project in fill.registered_projects():
            folder = os.path.join(project["path"], ".firstclaude")
            if not any(fill.same_path(folder, seen) for seen in folders if os.path.exists(seen)) and folder not in folders:
                folders.append(folder)
    alive = []
    for folder in folders:
        pids = os.path.join(folder, "pids")
        try:
            names = sorted(os.listdir(pids))
        except OSError:
            continue
        for file_name in names:
            if not file_name.endswith(".json"):
                continue
            other = file_name[:-5]
            if not SLUG_RE.fullmatch(other):
                continue
            if other == slug and fill.same_path(folder, state_dir):
                continue
            try:
                record = read_record(folder, other)
            except LaunchError:
                # it cannot be told whether it runs: counted as alive, the safe side, and named
                alive.append("fc-%s (%s, record unreadable: %s)" % (other, other, record_path(folder, other)))
                continue
            if record and state_of(record) == "alive":
                alive.append("%s (%s)" % (record.get("name") or "fc-" + other, other))
            elif record and in_flight(record):
                alive.append("%s (%s, launching)" % (record.get("name") or "fc-" + other, other))
    return alive


def in_flight(record):
    """A launch written but not checked in yet: no pid, no error, no end, requested under IN_FLIGHT_SECONDS ago."""
    if record.get("pid") or record.get("error") or record.get("ended"):
        return False
    try:
        requested = time.mktime(time.strptime(record.get("requested") or "", "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return False
    return 0 <= time.time() - requested < IN_FLIGHT_SECONDS


def check_cap(state_dir, slug, allow_once=False):
    """Raise EXIT_CAP when this launch would pass "Launch up to N"; returns what was counted."""
    crew, fill = crew_modules()
    repo = pointer_repo(state_dir)
    try:
        path = crew.applies_to(repo)
    except crew.CrewError as error:
        raise LaunchError(EXIT_CAP, "the cap cannot be told: %s; nothing was launched" % error.message)
    cap = fill.launch_cap(path)
    local = not fill.same_path(path, fill.global_crew_path())
    alive = alive_launched(state_dir, slug, every_project=not local)
    counted = {"cap": cap, "cap_file": path, "alive": len(alive)}
    unreadable = [item for item in alive if "record unreadable" in item]
    if unreadable:
        counted["unreadable"] = unreadable
    if cap <= 0:
        if allow_once:
            return dict(counted, allowed_once=True)
        raise LaunchError(
            EXIT_CAP,
            "no launch cap: %s has no \"Launch up to N\" line, or N is 0; ask the user how many terminals "
            "may be opened (fc_crew.py set-cap), or pass --allow-once on the user's word for this launch; "
            "nothing was launched" % path,
        )
    if len(alive) >= cap:
        raise LaunchError(
            EXIT_CAP,
            "launch cap reached: %d launched crewmate%s alive (%s), Launch up to %d in %s; nothing was launched"
            % (len(alive), "" if len(alive) == 1 else "s", ", ".join(alive), cap, path),
        )
    return counted


def write_crew_row(state_dir, name):
    """The launched crewmate's row in the crew file that applies. Returns (path, note)."""
    repo = pointer_repo(state_dir)
    if repo is None:
        return None, "no Crew row written: the state dir is not a .firstclaude folder"
    try:
        crew, _ = crew_modules()
        path = crew.applies_to(repo)
        crew.add(name, opened="launched", path=path)
        return path, None
    except Exception as error:
        return None, "the Crew row could not be written: %s" % getattr(error, "message", error)


# ------------------------------------------------------- command construction


def build_prompt(brief, worktree, relaunch=False):
    """The crewmate's first prompt. Plain words only: it travels through a command line."""
    text = (
        "You are a crewmate in a firstclaude crew. Read the brief at %s and follow it. "
        "Work only in this worktree: %s, except the one report file your brief names. "
        "When you have read the brief, leave the word "
        "started in the mailbox of the firstboat named in it, with the command the brief gives." % (brief, worktree)
    )
    if relaunch:
        text += (
            " This task was already in progress and you are a relaunched session: before "
            "anything else read git log and git status in this worktree, keep every commit "
            "and every uncommitted change you find, and continue from there instead of "
            "starting over."
        )
    return text


def build_claude_argv(claude, name, prompt, permission_mode=None, continue_session=False, model=None, effort=None):
    """argv for the Claude Code session. Flags as in `claude --help` 2.1.339."""
    if permission_mode is not None and permission_mode not in ALLOWED_PERMISSION_MODES:
        raise LaunchError(
            EXIT_BAD_INPUT,
            "permission mode %r is refused; allowed: %s"
            % (permission_mode, ", ".join(ALLOWED_PERMISSION_MODES)),
        )
    if model is not None and model not in MODELS:
        raise LaunchError(EXIT_BAD_INPUT, "model %r is refused; allowed: %s" % (model, ", ".join(MODELS)))
    if effort is not None and effort not in EFFORTS:
        raise LaunchError(EXIT_BAD_INPUT, "effort %r is refused; allowed: %s" % (effort, ", ".join(EFFORTS)))
    argv = [claude, "--name", name]
    if permission_mode:
        argv += ["--permission-mode", permission_mode]
    if model:
        argv += ["--model", model]
    if effort:
        argv += ["--effort", effort]
    if continue_session:
        argv.append("--continue")
    argv.append(prompt)
    return argv


def refuse(message):
    raise LaunchError(EXIT_BAD_INPUT, "refused: " + message)


def validate_name(name):
    """A session name is a slug: letters, digits, . _ -, never starting with a dash."""
    if not isinstance(name, str) or not SLUG_RE.fullmatch(name):
        refuse("bad session name %r: letters, digits, . _ - only, not starting with -" % (name,))


def parse_command(command):
    """Split a command override into argv without a shell (quotes removed)."""
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    if os.name == "nt":
        lexer.escape = ""
    try:
        argv = list(lexer)
    except ValueError as error:
        refuse("command override cannot be split: %s" % error)
    if not argv:
        refuse("command override is empty")
    return argv


def program_kind(program):
    """claude, python, cmd or None, from the program's file name."""
    stem, suffix = os.path.splitext(os.path.basename(program).lower())
    if stem == "claude" and suffix in CLAUDE_SUFFIXES:
        return "claude"
    if suffix in PROGRAM_SUFFIXES and stem in PYTHON_NAMES:
        return "python"
    if os.path.normcase(os.path.abspath(program)) == os.path.normcase(sys.executable):
        return "python"
    if stem == "cmd" and suffix in PROGRAM_SUFFIXES:
        return "cmd"
    return None


def check_claude_flags(argv):
    """Only what build_claude_argv writes: --name, --permission-mode, --model, --effort, --continue, the prompt."""
    i = 1
    while i < len(argv):
        token = argv[i]
        if token in ("--name", "--permission-mode", "--model", "--effort"):
            if i + 1 >= len(argv):
                refuse("%s needs a value" % token)
            value = argv[i + 1]
            if token == "--name":
                validate_name(value)
            elif token == "--model":
                if value not in MODELS:
                    refuse("model %r; allowed: %s" % (value, ", ".join(MODELS)))
            elif token == "--effort":
                if value not in EFFORTS:
                    refuse("effort %r; allowed: %s" % (value, ", ".join(EFFORTS)))
            elif value not in ALLOWED_PERMISSION_MODES:
                refuse("permission mode %r; allowed: %s" % (value, ", ".join(ALLOWED_PERMISSION_MODES)))
            i += 2
        elif token == "--continue":
            i += 1
        elif token.startswith("-"):
            refuse("claude flag %r is not one the launcher passes" % token)
        elif i == len(argv) - 1:
            i += 1
        else:
            refuse("unexpected claude argument %r" % token)


def check_argv(argv):
    """Refuse an argv that could start a session that approves its own actions.

    It runs in `spawn` and again in `_run`, right before the process starts.
    """
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        refuse("the command is not a list of strings")
    kind = program_kind(argv[0])
    if kind is None:
        refuse("program %r is not claude, python or cmd /c echo" % argv[0])
    if kind == "cmd" and [a.lower() for a in argv[1:3]] != ["/c", "echo"]:
        refuse("cmd is allowed only as cmd /c echo")
    for token in argv[1:]:
        if SHELL_CHARACTERS & set(token):
            refuse("token %r needs a shell, and none is used" % token)
        if kind != "claude":
            plain = token.replace('"', "").replace("'", "").replace("^", "").lower()
            for word in SKIPPING_TOKENS:
                if word in plain:
                    refuse("token %r skips permission prompts" % token)
    if kind == "claude":
        check_claude_flags(argv)


def build_inner_argv(python, script, state_dir, slug, number=None):
    """What the new terminal runs: this file's check-in wrapper. No user text in it."""
    inner = [python, script, "_run", "--state", state_dir, "--slug", slug]
    return inner if number is None else inner + ["--launch", str(number)]


def find_terminals(platform, which, env, exists=os.path.lexists):
    """Ordered list of (terminal name, executable) usable on this platform."""
    found = []
    if platform.startswith("win"):
        wt = which("wt") or which("wt.exe")
        if not wt and env.get("LOCALAPPDATA"):
            alias = os.path.join(env["LOCALAPPDATA"], "Microsoft", "WindowsApps", "wt.exe")
            if exists(alias):
                wt = alias
        if wt:
            found.append(("windows-terminal", wt))
        found.append(("console-window", None))
    elif platform == "darwin":
        osascript = which("osascript")
        if osascript:
            found.append(("terminal-app", osascript))
    else:
        if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
            for name in LINUX_TERMINALS:
                exe = which(name)
                if exe:
                    found.append((name, exe))
    return found


def _applescript_string(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_terminal_argv(terminal, exe, inner, worktree, title):
    """argv that opens the terminal. None for console-window (opened with a creation flag)."""
    if terminal == "windows-terminal":
        return [exe, "-w", "0", "new-tab", "--title", title, "-d", worktree] + inner
    if terminal == "console-window":
        return None
    if terminal == "terminal-app":
        line = "cd %s && exec %s" % (shlex.quote(worktree), shlex.join(inner))
        return [
            exe,
            "-e",
            'tell application "Terminal" to do script ' + _applescript_string(line),
            "-e",
            'tell application "Terminal" to activate',
        ]
    if terminal == "gnome-terminal":
        return [exe, "--working-directory", worktree, "--title", title, "--"] + inner
    if terminal == "konsole":
        return [exe, "--workdir", worktree, "-e"] + inner
    if terminal == "xterm":
        return [exe, "-T", title, "-e"] + inner
    if terminal == "x-terminal-emulator":
        return [exe, "-e"] + inner
    raise LaunchError(EXIT_NO_TERMINAL, "unknown terminal: " + terminal)


def open_terminal(terminal, argv, inner, worktree):
    """Run the terminal command. Returns None when it started, else the reason it did not."""
    try:
        if terminal == "console-window":
            subprocess.Popen(
                inner, cwd=worktree, creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True
            )
            return None
        if terminal in ("windows-terminal", "terminal-app"):
            done = subprocess.run(argv, cwd=worktree, capture_output=True, text=True, timeout=30)
            if done.returncode != 0:
                return "exit %d: %s" % (done.returncode, (done.stderr or done.stdout).strip()[:200])
            return None
        subprocess.Popen(
            argv,
            cwd=worktree,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return None
    except (OSError, subprocess.SubprocessError) as error:
        return "%s: %s" % (type(error).__name__, error)


# ------------------------------------------------------------------- actions


def register_trust(worktree, repo):
    """Pre-register the worktree a claude session starts in; refuse a launch that would wait at the trust question.
    Returns [worktree, main checkout] as registered."""
    try:
        # without a repo the worktree names its own project: its main checkout is found from it
        return list(fc_claude_trust.register("worktree", worktree, repo or worktree))
    except fc_claude_trust.Refused as error:
        raise LaunchError(
            EXIT_TRUST,
            "could not pre-register Claude workspace trust for %s; refusing to launch a claude worker that would wedge "
            "on the trust dialog: %s; nothing was launched" % (worktree, error),
        )


def written_after_launch(result, state_dir, repo, name, slug, brief, worktree):
    """Write the crewmate's pointer and Crew row and say so in result; a failure is a note, never a refusal."""
    result["pointer"] = None
    if repo is None:
        result["pointer_note"] = "no pointer written: the state dir is not a .firstclaude folder"
    else:
        try:
            pointer_module().write(name, repo, slug, brief, worktree)
            result["pointer"] = pointer_module().pointer_path(name)
        except OSError as error:
            result["pointer_note"] = "the pointer could not be written: %s" % error
    result["crew_row"], crew_note = write_crew_row(state_dir, name)
    if crew_note:
        result["crew_note"] = crew_note
    return result


def check_free(record, slug, replaces=False):
    """Refuse a spawn while the slug's session lives or a launch of it is in flight (one asked to stop is not)."""
    if not record:
        return
    if state_of(record) == "alive":
        raise LaunchError(EXIT_CONFLICT, "slug %s already has a live session (pid %s)" % (slug, record["pid"]))
    if in_flight(record) and not record.get("stop_requested") and not replaces:
        raise LaunchError(EXIT_CONFLICT, "a launch of slug %s is in flight (requested %s); wait for its check-in, or stop it first" % (slug, record.get("requested")))


def spawn(
    state_dir,
    slug,
    worktree,
    brief,
    name=None,
    permission_mode=None,
    command=None,
    relaunch=False,
    continue_session=False,
    platform=None,
    which=shutil.which,
    env=None,
    opener=open_terminal,
    check_in_seconds=CHECK_IN_SECONDS,
    confirm_seconds=CONFIRM_SECONDS,
    allow_once=False,
    preflight=False,
    replaces=False,
    dry_run=False,
):
    """Open a terminal running the crewmate. preflight=True runs every check that can
    refuse, opens nothing and writes nothing but the worktree's trust; relaunch calls it
    before it stops anything.
    dry_run=True runs every check, writes the pointer and the Crew row as a launch does,
    and returns the exact command and terminal command it would have started; it opens
    no terminal, starts no session and writes no pid record.
    replaces=True (relaunch, when the slug's own session was alive or in flight before
    it stopped anything) takes the place of that session, so the cap is not asked again."""
    platform = platform or sys.platform
    env = os.environ if env is None else env
    check_slug(slug)
    state_dir = os.path.abspath(state_dir)
    worktree = os.path.abspath(worktree)
    brief = os.path.abspath(brief)
    if not os.path.isdir(worktree):
        raise LaunchError(EXIT_BAD_INPUT, "worktree does not exist: " + worktree)
    if not os.path.isfile(brief):
        raise LaunchError(EXIT_BAD_INPUT, "brief does not exist: " + brief)
    if name is not None:
        validate_name(name)
    if command:
        check_argv(parse_command(command))

    old = read_record(state_dir, slug)
    if old:
        if os.path.normcase(old.get("worktree", worktree)) != os.path.normcase(worktree):
            raise LaunchError(
                EXIT_CONFLICT,
                "slug %s is recorded with worktree %s; one task has one worktree"
                % (slug, old.get("worktree")),
            )
        if not preflight and not (dry_run and replaces):
            check_free(old, slug, replaces)

    name = name or "fc-" + slug
    repo = pointer_repo(state_dir)
    if repo is not None:
        pointers = pointer_module()
        try:
            pointers.check(name, repo, slug)
        except pointers.PointerError as error:
            raise LaunchError(EXIT_POINTER, error.message + "; nothing was launched")
    if relaunch and replaces:
        counted = {"replaces": slug}
    else:
        counted = check_cap(state_dir, slug, allow_once)
    if command:
        argv, shown = None, command
    else:
        claude = which("claude") or "claude"
        prompt = build_prompt(brief, worktree, relaunch=relaunch)
        argv = build_claude_argv(claude, name, prompt, permission_mode, continue_session, brief_model(brief), brief_model(brief, EFFORT_LINE))
        check_argv(argv)
        shown = argv

    terminals = find_terminals(platform, which, env)
    if not terminals:
        raise LaunchError(
            EXIT_NO_TERMINAL, "no terminal found on %s; nothing was launched" % platform
        )
    trusted = None
    if not dry_run and program_kind((argv or parse_command(command))[0]) == "claude":
        trusted = register_trust(worktree, repo)
    if preflight:
        return {"preflight": True, "slug": slug, "cap": counted}

    number = (old or {}).get("launches", 0) + 1
    inner = build_inner_argv(sys.executable, os.path.abspath(__file__), state_dir, slug, number)
    if dry_run:
        terminal, exe = terminals[0]
        result = {
            "launched": False,
            "dry_run": True,
            "slug": slug,
            "terminal": terminal,
            "terminal_command": build_terminal_argv(terminal, exe, inner, worktree, name),
            "name": name,
            "worktree": worktree,
            "command": shown,
            "record": None,
            "cap": counted,
            "note": "a dry run: nothing was started and no pid record was written; the pointer and the Crew row are written as at a launch",
        }
        return written_after_launch(result, state_dir, repo, name, slug, brief, worktree)
    record = {
        "slug": slug,
        "worktree": worktree,
        "brief": brief,
        "name": name,
        "permission_mode": permission_mode,
        "argv": argv,
        "command": command,
        "relaunch": bool(relaunch),
        "platform": platform,
        "terminal": None,
        "requested": now(),
        "launches": number,
        # a new terminal may not inherit it, and the session must read the store the trust was written to
        "claude_config_dir": os.environ.get("CLAUDE_CONFIG_DIR") or None,
        "pid": None,
        "child_pid": None,
    }

    def superseded():
        return LaunchError(EXIT_CONFLICT, "a newer launch of slug %s took this one's place; this one starts nothing" % slug)

    failures = []
    for index, (terminal, exe) in enumerate(terminals):
        record["terminal"] = terminal
        record["terminal_command"] = build_terminal_argv(terminal, exe, inner, worktree, name)
        with record_lock(state_dir, slug):
            current = read_record(state_dir, slug) or {}
            if index == 0:
                # asked again under the lock: another spawn may have come since the first look
                check_free(current, slug, replaces)
                if current.get("launches", 0) + 1 != number:
                    raise superseded()
            elif current.get("launches") != number:
                raise superseded()
            # a terminal reported as failed may have opened after all: never a second one then
            opened = index > 0 and bool(current.get("pid"))
            if not opened:
                write_record(state_dir, slug, dict(record, stop_requested=current.get("stop_requested") if index else None))
        problem = None if opened else opener(terminal, record["terminal_command"], inner, worktree)
        if problem:
            failures.append("%s: %s" % (terminal, problem))
            continue
        # The terminal command ran. Only the wrapper's check-in proves a session exists.
        deadline = time.time() + check_in_seconds
        while time.time() < deadline:
            current = read_record(state_dir, slug) or {}
            if current.get("launches") != number:
                raise superseded()
            if current.get("error"):
                raise LaunchError(
                    EXIT_UNCONFIRMED, "%s opened but: %s" % (terminal, current["error"])
                )
            if current.get("pid"):
                # A session that ends at once (a refused flag, a bad mode) is no launch.
                ended = wait_ended(state_dir, slug, confirm_seconds)
                if ended is not None:
                    raise LaunchError(
                        EXIT_UNCONFIRMED,
                        "%s opened, but the session ended at once (exit code %s); nothing runs"
                        % (terminal, ended.get("exit_code")),
                    )
                result = {
                    "launched": True,
                    "slug": slug,
                    "terminal": terminal,
                    "pid": current["pid"],
                    "child_pid": current.get("child_pid"),
                    "name": name,
                    "worktree": worktree,
                    "command": shown,
                    "record": record_path(state_dir, slug),
                    "pointer": None,
                    "cap": counted,
                    "trusted": trusted,
                }
                return written_after_launch(result, state_dir, repo, name, slug, brief, worktree)
            time.sleep(0.25)
        update_launch(state_dir, slug, number, {"error": "no check-in within %gs" % check_in_seconds})
        raise LaunchError(
            EXIT_UNCONFIRMED,
            "%s was started but the session did not check in within %gs; launch unconfirmed, "
            "look at the screen before trying again" % (terminal, check_in_seconds),
        )
    update_launch(state_dir, slug, number, {"terminal": None, "error": "; ".join(failures)})
    raise LaunchError(
        EXIT_NO_TERMINAL, "no terminal could be opened; nothing was launched: " + "; ".join(failures)
    )


def status(state_dir, slug):
    record = read_record(state_dir, slug)
    if not record:
        raise LaunchError(EXIT_NO_RECORD, "no pid record for slug " + slug)
    return {
        "slug": slug,
        "state": state_of(record),
        "pid": record.get("pid"),
        "child_pid": record.get("child_pid"),
        "terminal": record.get("terminal"),
        "worktree": record.get("worktree"),
        "started": record.get("started"),
        "ended": record.get("ended"),
    }


def stop(state_dir, slug, clear=False):
    """End the session. clear=True (the task is over) also removes the crewmate's pointer."""
    record = read_record(state_dir, slug)
    if not record:
        raise LaunchError(EXIT_NO_RECORD, "no pid record for slug %s; nothing to stop" % slug)

    def with_pointer(result):
        if clear:
            result["pointer_cleared"], note = clear_pointer(state_dir, slug, record)
            if note:
                result["pointer_note"] = note
        return result

    if not record.get("pid") and not record.get("ended"):
        # nothing checked in: leave the stop request a terminal that opens late will find
        with record_lock(state_dir, slug):
            record = read_record(state_dir, slug) or record
            if not record.get("pid") and not record.get("ended"):
                record = update_record(state_dir, slug, {"stop_requested": now()})
    state = state_of(record)
    if state == "gone":
        return with_pointer({"slug": slug, "stopped": False, "state": "gone", "note": "was already gone"})
    if state == "unknown" and in_flight(record):
        return with_pointer({"slug": slug, "stopped": False, "stop_requested": True, "state": "launching",
                             "note": "the launch has not checked in yet; a stop request is written, and at check-in the session ends before it starts"})
    if state == "unknown" and clear and not record.get("pid"):
        return with_pointer({"slug": slug, "stopped": False, "stop_requested": True, "state": "unknown",
                             "note": "the launch never checked in, so there was nothing to stop; a stop request is written, and a terminal that still opens starts nothing"})
    if state == "unknown":
        raise LaunchError(
            EXIT_STOP_FAILED,
            "slug %s has no usable pid on record; close that terminal by hand" % slug,
        )
    record = update_record(state_dir, slug, {"stop_requested": now()})
    steps = []
    # The session first: the wrapper then ends on its own with exit 0 and the tab closes.
    if record.get("child_pid"):
        steps.append("session: " + kill_tree(record["child_pid"]))
    if not wait_gone(record, 5):
        steps.append("wrapper: " + kill_tree(record["pid"], force=True))
        wait_gone(record, 5)
    final = state_of(record)
    if final != "gone":
        # The mark would read a later real death as deliberate; take it back.
        update_record(state_dir, slug, {"stop_requested": None, "stop_failed": now()})
        raise LaunchError(
            EXIT_STOP_FAILED, "pid %s is still %s after %s" % (record["pid"], final, steps)
        )
    update_record(state_dir, slug, {"ended": now(), "stopped_by": "fc_launch stop"})
    return with_pointer({"slug": slug, "stopped": True, "state": "gone", "pid": record["pid"], "steps": steps})


def relaunch(state_dir, slug, continue_session=False, **spawn_options):
    record = read_record(state_dir, slug)
    if not record:
        raise LaunchError(EXIT_NO_RECORD, "no pid record for slug %s; use spawn" % slug)
    replay = dict(
        name=record.get("name"),
        permission_mode=record.get("permission_mode"),
        command=record.get("command"),
        relaunch=True,
        continue_session=continue_session,
    )
    # only a session alive or in flight now is replaced outside the cap; a stopped or dead one counts like a spawn
    live = state_of(record) == "alive"
    replay["replaces"] = live or in_flight(record)
    # every refusal comes before the stop, so a refused relaunch leaves the session running
    spawn(state_dir, slug, record.get("worktree", ""), record.get("brief", ""), preflight=True, **dict(spawn_options, **replay))
    if spawn_options.get("dry_run"):
        result = spawn(state_dir, slug, record["worktree"], record["brief"], **dict(spawn_options, **replay))
        result["would_stop"] = live
        return result
    stopped = None
    if live:
        stopped = stop(state_dir, slug)
    result = spawn(state_dir, slug, record["worktree"], record["brief"], **dict(spawn_options, **replay))
    result["relaunched"] = True
    result["stopped_first"] = bool(stopped and stopped.get("stopped"))
    return result


def wrapper_argv(record):
    """The argv `_run` starts, checked again: the record may have changed since spawn."""
    if record.get("command"):
        argv = parse_command(record["command"])
    else:
        argv = record.get("argv")
    check_argv(argv)
    return argv


def run_wrapper(state_dir, slug, pause=15, number=None):
    """Runs inside the new terminal: start the session, record the pids, wait for it.

    The check and the start happen under the record's lock, so a stop, a newer
    launch or a second terminal comes either before them (nothing starts) or
    after them (it finds the pid)."""
    child = None
    problem, code = None, 0
    with record_lock(state_dir, slug):
        record = read_record(state_dir, slug)
        if not record:
            print("fc_launch: no record for " + slug)
            return 1
        if number is not None and record.get("launches") != number:
            print("fc_launch: a newer launch took the place of this one; nothing started")
            return 0
        if record.get("stop_requested"):
            update_record(state_dir, slug, {"ended": now(), "stopped_by": "fc_launch stop before check-in"})
            print("fc_launch: a stop was asked before this session started; nothing started")
            return 0
        if number is not None and record.get("pid"):
            print("fc_launch: another terminal already checked in for this launch; nothing started")
            return 0
        # A handler that does nothing: Ctrl-C belongs to the session, not to this wrapper.
        signal.signal(signal.SIGINT, lambda number, frame: None)
        try:
            argv = wrapper_argv(record)
            os.chdir(record["worktree"])
            env = dict(os.environ)
            if record.get("claude_config_dir"):
                env["CLAUDE_CONFIG_DIR"] = record["claude_config_dir"]
            child = subprocess.Popen(argv, shell=False, env=env)
        except LaunchError as error:
            problem, code = error.message, EXIT_BAD_INPUT
            print("fc_launch: nothing started, " + problem)
        except OSError as error:
            problem, code = "could not start the session: %s" % error, 1
            print("fc_launch: " + problem)
        if child is None:
            update_record(state_dir, slug, {"error": problem, "ended": now()})
        else:
            update_record(
                state_dir,
                slug,
                {
                    "pid": os.getpid(),
                    "pid_token": probe(os.getpid())[1],
                    "child_pid": child.pid,
                    "started": now(),
                    "ended": None,
                    "error": None,
                },
            )
    if child is None:
        time.sleep(pause)
        return code
    code = child.wait()
    after = update_launch(state_dir, slug, number, {"ended": now(), "exit_code": code})
    return 0 if after.get("stop_requested") else code


# ----------------------------------------------------------------------- cli


def build_parser():
    parser = argparse.ArgumentParser(
        prog="fc_launch.py",
        description="Start, check, stop and relaunch a firstclaude crewmate terminal.",
        epilog="Exit codes: 0 done, 2 bad input, 3 no terminal, 4 launch unconfirmed, "
        "5 no pid record, 6 stop failed, 7 slug conflict, 8 the crewmate holds another open task, "
        "9 launch cap reached or none set, 10 the worktree could not be registered as trusted.",
    )
    sub = parser.add_subparsers(
        dest="action", required=True, metavar="{spawn,status,stop,relaunch}"
    )

    def common(p):
        p.add_argument("--slug", required=True, help="the task's slug")
        p.add_argument("--state", default=".firstclaude", help="state folder (default ./.firstclaude)")
        p.add_argument("--repo", help="the repo root; the state folder is then <repo>/.firstclaude, from any folder")

    p = sub.add_parser("spawn", help="open a new terminal running claude in the worktree")
    common(p)
    p.add_argument("--worktree", required=True, help="the task's existing worktree")
    p.add_argument("--brief", required=True, help="the task's brief file")
    p.add_argument("--name", help="session name (default fc-<slug>)")
    p.add_argument(
        "--permission-mode",
        help="only on the user's word; one of: " + ", ".join(ALLOWED_PERMISSION_MODES),
    )
    p.add_argument(
        "--command",
        default=os.environ.get("FC_LAUNCH_COMMAND"),
        help="run this command instead of the built claude command, in a real terminal "
        "window all the same; use --dry-run for a launch that opens none (also FC_LAUNCH_COMMAND). It runs without a shell and is refused with "
        "exit 2 unless its program is claude (only --name, --permission-mode, --continue and "
        "the prompt), python, or cmd /c echo, and no token holds | & < > ^ %% $ or `",
    )

    p.add_argument(
        "--allow-once",
        action="store_true",
        help="no launch cap is set: launch this one anyway; only on the user's word",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="every check, the cap, and the pointer and Crew row writes, then report the exact "
        "command it would start; opens no terminal and writes no pid record",
    )

    p = sub.add_parser("status", help="alive, gone or unknown from the recorded pid")
    common(p)
    p = sub.add_parser("stop", help="end the recorded process tree")
    common(p)
    p.add_argument(
        "--clear-pointer",
        action="store_true",
        help="the task is over: also remove the crewmate's pointer file (never for a stop before a relaunch)",
    )
    p = sub.add_parser("relaunch", help="stop if alive, then spawn again in the same worktree")
    common(p)
    p.add_argument(
        "--continue",
        dest="continue_session",
        action="store_true",
        help="pass claude --continue (resume the worktree's last conversation)",
    )
    p.add_argument(
        "--allow-once",
        action="store_true",
        help="no launch cap is set: relaunch anyway; only on the user's word",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="every check and the writes of a relaunch, without stopping the session or opening a terminal",
    )
    p = sub.add_parser("_run")
    common(p)
    p.add_argument("--launch", type=int, help="the number of the launch this terminal belongs to")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if getattr(args, "repo", None):
        args.state = os.path.join(os.path.abspath(args.repo), ".firstclaude")
    if args.action == "_run":
        fc_lease_lib.forget_the_host()
        if not SLUG_RE.fullmatch(args.slug):
            print("fc_launch: bad slug %r; nothing started" % args.slug)
            return EXIT_BAD_INPUT
        return run_wrapper(args.state, args.slug, number=args.launch)
    refused = fc_lease_lib.refused_command("fc_launch.py", args.action, os.path.abspath(args.state), args.slug)
    if refused:
        return refused
    try:
        check_slug(args.slug)
        if args.action == "spawn":
            result = spawn(
                args.state,
                args.slug,
                args.worktree,
                args.brief,
                name=args.name,
                permission_mode=args.permission_mode,
                command=args.command,
                allow_once=args.allow_once,
                dry_run=args.dry_run,
            )
        elif args.action == "status":
            result = status(args.state, args.slug)
        elif args.action == "stop":
            result = stop(args.state, args.slug, clear=args.clear_pointer)
        else:
            result = relaunch(args.state, args.slug, continue_session=args.continue_session, allow_once=args.allow_once, dry_run=args.dry_run)
    except LaunchError as error:
        failed = {"launched": False} if args.action in ("spawn", "relaunch") else {}
        failed.update({"slug": args.slug, "error": error.message, "exit": error.code})
        print(json.dumps(failed))
        return error.code
    print(json.dumps(result))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
