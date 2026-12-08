#!/usr/bin/env python3
"""fc_launch.py - start, check, stop and relaunch a firstclaude crewmate.

A crewmate is a visible Claude Code terminal running in the task's worktree.
Standard library only; Windows, macOS, Linux. Described in ../launch.md.

  python fc_launch.py spawn    --worktree <path> --slug <slug> --brief <path> [--name <n>]
  python fc_launch.py status   --slug <slug>
  python fc_launch.py stop     --slug <slug>
  python fc_launch.py relaunch --slug <slug> [--continue]

Every subcommand prints one JSON line. State: <state dir>/pids/<slug>.json,
state dir = --state, default ./.firstclaude (run it from the repo root).

Exit codes:
  0  done (status: read the "state" field: alive, gone or unknown)
  2  bad input: missing worktree or brief, bad slug, refused permission mode
  3  no terminal could be opened; nothing was launched
  4  a terminal command ran but the session never checked in; launch unconfirmed
  5  no pid record for this slug
  6  stop failed, or the record holds no pid to stop
  7  the slug already has a live session, or is recorded with another worktree

How the pid is obtained: the terminal does not run `claude` directly. It runs
this file's hidden `_run` subcommand, which reads the record, starts the
command as its child, and writes its own pid and the child's pid back. That
works the same in every terminal and needs no environment variables.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

EXIT_OK = 0
EXIT_BAD_INPUT = 2
EXIT_NO_TERMINAL = 3
EXIT_UNCONFIRMED = 4
EXIT_NO_RECORD = 5
EXIT_STOP_FAILED = 6
EXIT_CONFLICT = 7

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# bypassPermissions and dontAsk are never passed. auto is allowed because it is only
# ever the user's explicit choice for a launch, never the default.
ALLOWED_PERMISSION_MODES = ("manual", "plan", "acceptEdits", "auto")
# A --command override holding any of these (case ignored) is refused: each one lets
# actions run without the user approving them (from `claude --help` 2.1.339).
SKIPPING_TOKENS = (
    "dangerously-skip-permissions",
    "bypasspermissions",
    "dontask",
    "allowedtools",
    "allowed-tools",
    "permission-prompt-tool",
)
LINUX_TERMINALS = ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm")
CHECK_IN_SECONDS = 20.0


class LaunchError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- pid record


def record_path(state_dir, slug):
    return os.path.join(state_dir, "pids", slug + ".json")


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


def wait_gone(record, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if state_of(record) == "gone":
            return True
        time.sleep(0.2)
    return state_of(record) == "gone"


# ------------------------------------------------------- command construction


def build_prompt(brief, worktree, relaunch=False):
    """The crewmate's first prompt. Plain words only: it travels through a command line."""
    text = (
        "You are a crewmate in a firstclaude crew. Read the brief at %s and follow it. "
        "Work only in this worktree: %s, except the one report file your brief names. "
        "When you have read the brief, send the word "
        "started to the first mate named in it." % (brief, worktree)
    )
    if relaunch:
        text += (
            " This task was already in progress and you are a relaunched session: before "
            "anything else read git log and git status in this worktree, keep every commit "
            "and every uncommitted change you find, and continue from there instead of "
            "starting over."
        )
    return text


def build_claude_argv(claude, name, prompt, permission_mode=None, continue_session=False):
    """argv for the Claude Code session. Flags as in `claude --help` 2.1.339."""
    if permission_mode is not None and permission_mode not in ALLOWED_PERMISSION_MODES:
        raise LaunchError(
            EXIT_BAD_INPUT,
            "permission mode %r is refused; allowed: %s"
            % (permission_mode, ", ".join(ALLOWED_PERMISSION_MODES)),
        )
    argv = [claude, "--name", name]
    if permission_mode:
        argv += ["--permission-mode", permission_mode]
    if continue_session:
        argv.append("--continue")
    argv.append(prompt)
    return argv


def check_command(command):
    """Refuse a command override that would skip permission prompts."""
    lowered = command.lower()
    for token in SKIPPING_TOKENS:
        if token in lowered:
            raise LaunchError(
                EXIT_BAD_INPUT,
                "command override refused: it contains %r, which skips permission prompts" % token,
            )


def build_inner_argv(python, script, state_dir, slug):
    """What the new terminal runs: this file's check-in wrapper. No user text in it."""
    return [python, script, "_run", "--state", state_dir, "--slug", slug]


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
):
    platform = platform or sys.platform
    env = os.environ if env is None else env
    if not SLUG_RE.match(slug or ""):
        raise LaunchError(EXIT_BAD_INPUT, "bad slug %r: letters, digits, . _ - only" % slug)
    state_dir = os.path.abspath(state_dir)
    worktree = os.path.abspath(worktree)
    brief = os.path.abspath(brief)
    if not os.path.isdir(worktree):
        raise LaunchError(EXIT_BAD_INPUT, "worktree does not exist: " + worktree)
    if not os.path.isfile(brief):
        raise LaunchError(EXIT_BAD_INPUT, "brief does not exist: " + brief)
    if command:
        check_command(command)

    old = read_record(state_dir, slug)
    if old:
        if os.path.normcase(old.get("worktree", worktree)) != os.path.normcase(worktree):
            raise LaunchError(
                EXIT_CONFLICT,
                "slug %s is recorded with worktree %s; one task has one worktree"
                % (slug, old.get("worktree")),
            )
        if state_of(old) == "alive":
            raise LaunchError(
                EXIT_CONFLICT, "slug %s already has a live session (pid %s)" % (slug, old["pid"])
            )

    name = name or "fc-" + slug
    if command:
        argv, shown = None, command
    else:
        claude = which("claude") or "claude"
        prompt = build_prompt(brief, worktree, relaunch=relaunch)
        argv = build_claude_argv(claude, name, prompt, permission_mode, continue_session)
        shown = argv

    terminals = find_terminals(platform, which, env)
    if not terminals:
        raise LaunchError(
            EXIT_NO_TERMINAL, "no terminal found on %s; nothing was launched" % platform
        )

    inner = build_inner_argv(sys.executable, os.path.abspath(__file__), state_dir, slug)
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
        "launches": (old or {}).get("launches", 0) + 1,
        "pid": None,
        "child_pid": None,
    }

    failures = []
    for terminal, exe in terminals:
        record["terminal"] = terminal
        record["terminal_command"] = build_terminal_argv(terminal, exe, inner, worktree, name)
        write_record(state_dir, slug, record)
        problem = opener(terminal, record["terminal_command"], inner, worktree)
        if problem:
            failures.append("%s: %s" % (terminal, problem))
            continue
        # The terminal command ran. Only the wrapper's check-in proves a session exists.
        deadline = time.time() + check_in_seconds
        while time.time() < deadline:
            current = read_record(state_dir, slug) or {}
            if current.get("error"):
                raise LaunchError(
                    EXIT_UNCONFIRMED, "%s opened but: %s" % (terminal, current["error"])
                )
            if current.get("pid"):
                return {
                    "launched": True,
                    "slug": slug,
                    "terminal": terminal,
                    "pid": current["pid"],
                    "child_pid": current.get("child_pid"),
                    "name": name,
                    "worktree": worktree,
                    "command": shown,
                    "record": record_path(state_dir, slug),
                }
            time.sleep(0.25)
        update_record(state_dir, slug, {"error": "no check-in within %gs" % check_in_seconds})
        raise LaunchError(
            EXIT_UNCONFIRMED,
            "%s was started but the session did not check in within %gs; launch unconfirmed, "
            "look at the screen before trying again" % (terminal, check_in_seconds),
        )
    update_record(state_dir, slug, {"terminal": None, "error": "; ".join(failures)})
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


def stop(state_dir, slug):
    record = read_record(state_dir, slug)
    if not record:
        raise LaunchError(EXIT_NO_RECORD, "no pid record for slug %s; nothing to stop" % slug)
    state = state_of(record)
    if state == "gone":
        return {"slug": slug, "stopped": False, "state": "gone", "note": "was already gone"}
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
        raise LaunchError(
            EXIT_STOP_FAILED, "pid %s is still %s after %s" % (record["pid"], final, steps)
        )
    update_record(state_dir, slug, {"ended": now(), "stopped_by": "fc_launch stop"})
    return {"slug": slug, "stopped": True, "state": "gone", "pid": record["pid"], "steps": steps}


def relaunch(state_dir, slug, continue_session=False, **spawn_options):
    record = read_record(state_dir, slug)
    if not record:
        raise LaunchError(EXIT_NO_RECORD, "no pid record for slug %s; use spawn" % slug)
    stopped = None
    if state_of(record) == "alive":
        stopped = stop(state_dir, slug)
    result = spawn(
        state_dir,
        slug,
        record["worktree"],
        record["brief"],
        name=record.get("name"),
        permission_mode=record.get("permission_mode"),
        command=record.get("command"),
        relaunch=True,
        continue_session=continue_session,
        **spawn_options
    )
    result["relaunched"] = True
    result["stopped_first"] = bool(stopped and stopped.get("stopped"))
    return result


def run_wrapper(state_dir, slug):
    """Runs inside the new terminal: start the session, record the pids, wait for it."""
    record = read_record(state_dir, slug)
    if not record:
        print("fc_launch: no record for " + slug)
        return 1
    # A handler that does nothing: Ctrl-C belongs to the session, not to this wrapper.
    signal.signal(signal.SIGINT, lambda number, frame: None)
    try:
        os.chdir(record["worktree"])
        if record.get("command"):
            child = subprocess.Popen(record["command"], shell=True)
        else:
            child = subprocess.Popen(record["argv"])
    except OSError as error:
        message = "could not start the session: %s" % error
        update_record(state_dir, slug, {"error": message, "ended": now()})
        print("fc_launch: " + message)
        time.sleep(15)
        return 1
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
    code = child.wait()
    after = update_record(state_dir, slug, {"ended": now(), "exit_code": code})
    return 0 if after.get("stop_requested") else code


# ----------------------------------------------------------------------- cli


def build_parser():
    parser = argparse.ArgumentParser(
        prog="fc_launch.py",
        description="Start, check, stop and relaunch a firstclaude crewmate terminal.",
        epilog="Exit codes: 0 done, 2 bad input, 3 no terminal, 4 launch unconfirmed, "
        "5 no pid record, 6 stop failed, 7 slug conflict.",
    )
    sub = parser.add_subparsers(
        dest="action", required=True, metavar="{spawn,status,stop,relaunch}"
    )

    def common(p):
        p.add_argument("--slug", required=True, help="the task's slug")
        p.add_argument("--state", default=".firstclaude", help="state folder (default ./.firstclaude)")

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
        help="run this shell command instead of claude; for tests and for other harnesses "
        "(also FC_LAUNCH_COMMAND). Refused with exit 2 if it holds a permission-skipping flag",
    )

    p = sub.add_parser("status", help="alive, gone or unknown from the recorded pid")
    common(p)
    p = sub.add_parser("stop", help="end the recorded process tree")
    common(p)
    p = sub.add_parser("relaunch", help="stop if alive, then spawn again in the same worktree")
    common(p)
    p.add_argument(
        "--continue",
        dest="continue_session",
        action="store_true",
        help="pass claude --continue (resume the worktree's last conversation)",
    )
    p = sub.add_parser("_run")
    common(p)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.action == "_run":
        return run_wrapper(args.state, args.slug)
    try:
        if args.action == "spawn":
            result = spawn(
                args.state,
                args.slug,
                args.worktree,
                args.brief,
                name=args.name,
                permission_mode=args.permission_mode,
                command=args.command,
            )
        elif args.action == "status":
            result = status(args.state, args.slug)
        elif args.action == "stop":
            result = stop(args.state, args.slug)
        else:
            result = relaunch(args.state, args.slug, continue_session=args.continue_session)
    except LaunchError as error:
        failed = {"launched": False} if args.action in ("spawn", "relaunch") else {}
        failed.update({"slug": args.slug, "error": error.message, "exit": error.code})
        print(json.dumps(failed))
        return error.code
    print(json.dumps(result))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
