#!/usr/bin/env python3
"""fc_clean.py - firstboat's housekeeping: what uses the memory, and stopping leftover crew programs.

  python fc_clean.py [list]    [--repo <root>]
      changes nothing: free memory, processor load, the biggest users by kind, and
      under "programs" each crew program with its task, state, port, age and size,
      whether it qualifies to be stopped, and the reason when it does not.
  python fc_clean.py stop      [--repo <root>]
      stops the programs that qualify, one process tree at a time, by pid.
  python fc_clean.py worktrees [--repo <root>]
      changes nothing: the old worktrees that are clean and fully on origin's base
      branch. It never deletes; it names ignored files (.env.local, .vercel) that
      the main checkout does not hold the same way.

Every command prints one JSON line.

A program qualifies only when all of this holds:
  - its command line names the worktree of a task in this repo's crew.md, or it was
    started by such a program. Its working folder counts too where the system tells
    it (Linux). Windows does not: reading another program's memory for it is what a
    security scanner looks for, so a program known only by its folder stays unassigned;
  - every task of that worktree is landed, dropped, taken back or reported, or its
    crewmate's session is gone. For a reported task, a program started after the
    report is in use (a proof, a preview) and stays;
  - it is a dev or start server of node, a headless test browser, or a test run.

Never stopped, whatever else holds: VS Code and what it started (a Claude session in
its terminal and that session's programs are judged on their own), the user's own
browser, a Claude session and its ancestors, this script's own ancestors, a program
on the keep list, a worktree of a repo with another firstboat session, a program no task
can be named for. A tree that holds one of these, or hangs under a kept program,
stays whole.

The keep list is config.md's `keep` rows, one per entry (fc_config.py add keep ...):
`port 5180`, a folder, or a text found in the command line; / and \\ count as the same.
A folder also keeps every program of a worktree in it. Without any `keep` row stop refuses (exit 4), so a forgotten list
never costs the user's demo; `keep | none` says there is nothing to keep.

Right before each stop the processes, crew.md and the keep list are read again. A pid
whose start time or command line differs, or that no longer qualifies, is skipped. On
Windows the start time is checked on the same handle that ends the process, so a reused
pid cannot be hit. Each stop is one line in .firstclaude/events.log (event "clean").

Exit codes:
  0  done (stop: nothing qualified, or everything that did was stopped or skipped)
  1  stop: a program could not be ended
  2  bad arguments
  4  crew.md, config.md, the project registry or the process list cannot be read, or
     config.md has no `keep` row (stop only)

Python 3, standard library only.
"""

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fc_config  # type: ignore[import-not-found]  # noqa: E402
import fc_fill  # type: ignore[import-not-found]  # noqa: E402
import fc_land  # type: ignore[import-not-found]  # noqa: E402
import fc_projects  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402
import fc_watch  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_NOT_ENDED = 1
EXIT_FILE = 4

FINISHED = ("landed", "dropped", "taken back", "reported")
BROWSERS = ("chrome", "msedge", "chromium", "firefox", "brave", "opera", "vivaldi", "google chrome", "microsoft edge")
HEADLESS_NAMES = ("chrome-headless-shell", "headless_shell")
EDITORS = ("code", "code - insiders", "code-insiders", "vscodium", "codium", "cursor")
SHOWN_CHARS = 200
START_SLACK_S = 0.01
# Ignored folders a build makes again; every other ignored file is compared.
REBUILT = {"node_modules", ".next", ".turbo", "dist", "build", "out", "coverage", "__pycache__", ".venv", "venv",
           ".pytest_cache", ".ruff_cache", ".mypy_cache", "test-results", "playwright-report", ".cache"}
MAX_COMPARED = 200


class CleanError(Exception):
    """Something this script needs cannot be read: exit 4."""


# ---------------------------------------------------------------- the machine


def run_text(argv, timeout=120):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        out = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             timeout=timeout, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.decode("utf-8", "replace")


# Cmdlets and property reads only: PowerShell may run in constrained language mode.
PS_LIST = ("Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name,CommandLine,WorkingSetSize,CreationDate"
           " | Select-Object ProcessId,ParentProcessId,Name,CommandLine,WorkingSetSize,CreationDate | ConvertTo-Json -Compress")


def windows_processes():
    text = run_text(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_LIST])
    try:
        found = json.loads(text or "")
    except ValueError:
        return None
    procs = {}
    for item in found if isinstance(found, list) else [found]:
        start = re.search(r"Date\((\d+)", str(item.get("CreationDate") or ""))
        procs[item["ProcessId"]] = {
            "pid": item["ProcessId"], "ppid": item["ParentProcessId"], "name": item.get("Name") or "",
            "cmd": item.get("CommandLine") or "", "start": int(start.group(1)) / 1000.0 if start else None,
            "bytes": item.get("WorkingSetSize") or 0, "cwd": None}
    return procs


# A macOS program lives in "<name>.app/Contents/MacOS/<program>", and both names may hold spaces.
APP_PROGRAM = re.compile(r"(/.*?\.app/Contents/MacOS/)(.+?)(?=\s+-|\s+/|\s*$)")
EDITOR_APPS = ("visual studio code", "vscodium", "cursor")


def program_name(cmd):
    """The program's file name: the first word of the command line, or the whole name of a macOS app program."""
    found = APP_PROGRAM.match(cmd)
    return found.group(2) if found else os.path.basename(cmd.split()[0])


def posix_processes():
    text = run_text(["env", "LC_ALL=C", "ps", "-axww", "-o", "pid=,ppid=,rss=,lstart=,command="])
    if text is None:
        return None
    procs = {}
    for line in text.splitlines():
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        try:
            start = time.mktime(time.strptime(" ".join(parts[3:8]), "%a %b %d %H:%M:%S %Y"))
        except ValueError:
            start = None
        pid = int(parts[0])
        try:
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            cwd = None
        procs[pid] = {"pid": pid, "ppid": int(parts[1]), "name": program_name(parts[8]), "cmd": parts[8],
                      "start": start, "bytes": int(parts[2]) * 1024, "cwd": cwd}
    return procs


def processes():
    procs = windows_processes() if os.name == "nt" else posix_processes()
    if not procs:
        raise CleanError("the process list cannot be read")
    return procs


def listening_ports():
    """{pid: set of ports it listens on}, or None when it cannot be read."""
    found = {}
    if os.name == "nt":
        text = run_text(["netstat", "-ano"])
        for line in (text or "").splitlines():
            parts = line.split()
            # the state word is translated; a listener's foreign address ends in :0
            if len(parts) == 5 and parts[0] == "TCP" and parts[2].endswith(":0") and parts[4].isdigit():
                found.setdefault(int(parts[4]), set()).add(int(parts[1].rsplit(":", 1)[1]))
        return found if text is not None else None
    text = run_text(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpn"])
    pid = None
    for line in (text or "").splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n") and line.rsplit(":", 1)[-1].isdigit():
            found.setdefault(pid, set()).add(int(line.rsplit(":", 1)[1]))
    return found if text is not None else None


def processor_load(seconds=1.0):
    """Percent of the whole machine over a short sample, or None."""
    if os.name != "nt":
        try:
            return min(100, round(100.0 * os.getloadavg()[0] / (os.cpu_count() or 1)))
        except OSError:
            return None
    import ctypes

    def sample():
        cells = [ctypes.c_ulonglong() for _ in range(3)]
        ctypes.windll.kernel32.GetSystemTimes(*[ctypes.byref(c) for c in cells])
        return [c.value for c in cells]

    first = sample()
    time.sleep(seconds)
    idle, kernel, user = [b - a for a, b in zip(first, sample())]
    return round(100.0 * (kernel + user - idle) / (kernel + user)) if kernel + user else None


def end_process(proc):
    """End exactly this process. 'ended', 'gone', 'changed' (the pid is another process now) or 'failed'."""
    if os.name != "nt":
        now = posix_processes()
        if now is None:
            return "failed"
        current = now.get(proc["pid"])
        if current is None:
            return "gone"
        if current["start"] != proc["start"] or current["cmd"] != proc["cmd"]:
            return "changed"
        try:
            os.kill(proc["pid"], signal.SIGKILL)
        except ProcessLookupError:
            return "gone"
        except OSError:
            return "failed"
        return "ended"
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(0x101001, False, proc["pid"])  # SYNCHRONIZE, QUERY_LIMITED_INFORMATION, TERMINATE
    if not handle:
        return "gone" if ctypes.get_last_error() == 87 else "failed"
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return "failed"
        start = ((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) / 1e7 - 11644473600.0
        if proc["start"] is None or abs(start - proc["start"]) > START_SLACK_S:
            return "changed"
        if k32.WaitForSingleObject(handle, 0) == 0:
            return "gone"
        if not k32.TerminateProcess(handle, 1):
            return "failed"
        return "ended" if k32.WaitForSingleObject(handle, 5000) == 0 else "failed"
    finally:
        k32.CloseHandle(handle)


# ---------------------------------------------------------------- what a process is


def stem(proc):
    name = proc["name"].lower()
    return name[:-4] if name.endswith(".exe") else name


def words(cmd):
    """The command line's words, quotes taken off; backslashes are path separators, never escapes."""
    return [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', cmd)]


def is_editor(proc):
    """VS Code and its kin, also as a macOS app, whose program is called Electron."""
    if stem(proc) in EDITORS:
        return True
    app = APP_PROGRAM.match(proc["cmd"])
    return app is not None and any(app.group(1).lower().rsplit("/", 4)[-4].startswith(name) for name in EDITOR_APPS)


def is_claude(proc):
    return stem(proc) == "claude" or "@anthropic-ai/claude-code" in proc["cmd"].replace("\\", "/")


def is_headless(proc):
    return stem(proc) in HEADLESS_NAMES or (stem(proc) in BROWSERS and re.search(r"(?:^|\s)--?headless\b", proc["cmd"]) is not None)


TEST_FILE = re.compile(r"(?:test_.*|.*_test|drill_.*|run_drills|run_tests)\.py")
NODE_SERVER = re.compile(r"/(?:next/dist/bin/next|\.bin/next|astro(?:/astro|/bin/astro)?(?:\.m?js)?|react-scripts(?:/bin/react-scripts\.js)?|nuxi?(?:/bin/\w+\.m?js)?)$")
NODE_TEST = re.compile(r"/(?:@?playwright(?:/test)?/cli\.js|\.bin/playwright|vitest(?:/vitest\.mjs|/dist/cli\.js)?|jest(?:/bin/jest\.js)?|mocha(?:/bin/\w+\.js)?)$")
PACKAGE_RUNNER = re.compile(r"/(?:npm-cli|npx-cli|pnpm|yarn)(?:\.c?js)?$")


def allowed_kind(proc):
    """'dev server', 'headless browser' or 'test run' for the short allow list, else None."""
    if is_headless(proc):
        return "headless browser"
    args = [w.replace("\\", "/") for w in words(proc["cmd"])[1:]]
    if re.fullmatch(r"python[\d.]*w?|py", stem(proc)):
        while args and args[0].startswith("-") and args[0] not in ("-m", "-c"):
            args.pop(0)
        if args[:1] == ["-m"]:
            return "test run" if args[1:2] and args[1] in ("pytest", "unittest") else None
        return "test run" if args and TEST_FILE.fullmatch(args[0].rsplit("/", 1)[-1]) else None
    if stem(proc) != "node":
        return None
    if "--test" in args:
        return "test run"
    while args and args[0].startswith("-"):
        args.pop(0)
    if not args:
        return None
    script, rest = "/" + args[0].lower(), [a.lower() for a in args[1:]]
    if script.endswith("/next/dist/server/lib/start-server.js"):
        return "dev server"
    if re.search(r"/(?:vite/bin/vite\.js|\.bin/vite)$", script):
        return "dev server" if not rest or rest[0] in ("dev", "serve", "preview") or rest[0].startswith("-") else None
    if NODE_SERVER.search(script):
        return "dev server" if rest and rest[0] in ("dev", "start") else None
    if NODE_TEST.search(script):
        return "test run" if "playwright" not in script or rest[:1] == ["test"] else None
    if PACKAGE_RUNNER.search(script):
        name = [a for a in rest if not a.startswith("-") and a not in ("run", "exec")][:1]
        if name and re.fullmatch(r"(?:dev|start)(?::[\w-]+)?", name[0]):
            return "dev server"
        if name and re.fullmatch(r"test(?::[\w-]+)?", name[0]):
            return "test run"
    return None


def memory_kind(proc):
    if is_claude(proc):
        return "Claude sessions"
    if is_headless(proc):
        return "headless browsers"
    if is_editor(proc):
        return "VS Code"
    if stem(proc) in BROWSERS:
        return "the user's browser"
    return stem(proc)


def plain(path):
    """A path or command line in one spelling: forward slashes, /c/ as c:/, lower case on Windows."""
    text = path.replace("\\", "/")
    if os.name == "nt":
        text = re.sub(r"(?<![\w:./])/([A-Za-z])/", r"\1:/", text).lower()
    return text


def names_folder(cmd, folder):
    """True when the command line names the folder or something in it, not a folder that only starts like it."""
    text, folder = plain(cmd), plain(folder).rstrip("/")
    at = text.find(folder)
    while at >= 0:
        before, after = text[at - 1 : at], text[at + len(folder) : at + len(folder) + 1]
        if not re.match(r"[\w./-]", before or " ") and (not after or after in "/\"'`;&|)," or (after.isspace() and not spaced_twin(folder))):
            return True
        at = text.find(folder, at + 1)
    return False


def spaced_twin(folder):
    """A neighbour called '<folder> something' exists, so a space after the name does not end it."""
    try:
        near = os.listdir(os.path.dirname(folder))
    except OSError:
        return False
    return any(plain(name).startswith(plain(os.path.basename(folder)) + " ") for name in near)


# ---------------------------------------------------------------- the crew


def first_mate_of(lines):
    for line in lines:
        name = fc_text.first_mate_name(line)
        if name:
            return name
    return None


def read_crew(repo):
    """(firstboat, task rows) of a repo's crew.md. CleanError when it cannot be read."""
    path = os.path.join(repo, ".firstclaude", "crew.md")
    try:
        return first_mate_of(fc_watch.read_crew_lines(path)), fc_watch.parse_tasks(path) or []
    except (OSError, fc_watch.CrewUnreadable) as error:
        raise CleanError("cannot read %s: %s" % (path, error))


def main_checkout(worktree):
    """The main checkout a linked worktree belongs to, from its .git file; None for a main checkout or no git folder."""
    try:
        with open(os.path.join(worktree, ".git"), encoding="utf-8") as fh:
            found = re.match(r"gitdir:\s*(.+?)[/\\]\.git[/\\]worktrees[/\\]", fh.read())
    except (OSError, UnicodeDecodeError):
        return None
    return os.path.normpath(os.path.join(worktree, found.group(1))) if found else None


def read_sessions():
    """Claude Code's own session records: [{"pid", "names"}]. [] when there are none."""
    folder = os.path.join(fc_fill.config_dir(), "sessions")
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return found
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("pid"), int):
            former = data.get("formerNames")
            called = [data.get("name")] + (former if isinstance(former, list) else [])
            found.append({"pid": data["pid"], "names": [n if isinstance(n, str) else n.get("name") for n in called if isinstance(n, (str, dict))]})
    return found


def session_state(crewmate, record, sessions, procs):
    """alive, gone or unknown. A launched crewmate is judged by its pid record, any other by the session records."""
    if record is not None and record["pid"]:
        return "alive" if not record["ended"] and fc_watch.task_pid_alive(record["pid"], record["pid_token"]) else "gone"
    live = [s for s in sessions if s["pid"] in procs]
    if not live or not crewmate:
        return "unknown"
    return "alive" if any(crewmate in s["names"] for s in live) else "gone"


def keep_list(repo):
    """(entries, None), or (None, why) when config.md cannot be read, has no keep row or a broken one."""
    try:
        rows = fc_config.load(fc_config.config_path(repo))[2]
    except fc_config.ConfigError as error:
        return None, error.message
    kept = fc_config.values(rows).get("keep")
    if not kept:
        return None, "config.md has no `keep` row: fc_config.py add keep \"port <n>\" for each program of the user's, or add keep none"
    entries = []
    for value in kept:
        try:
            value = fc_config.check_value("keep", value)
        except fc_config.ConfigError as error:
            return None, "config.md has a keep row that cannot be read: %s" % error.message
        port = fc_config.KEEP_PORT.fullmatch(value)
        if port:
            entries.append(int(port.group(1)))
        elif value != "none":
            entries.append(value)
    return entries, None


def keeps(entry, text):
    """True when a keep entry that is no port is found in a command line or folder."""
    return not isinstance(entry, int) and plain(entry).lower().rstrip("/") in plain(text).lower()


def read_state(repo, procs):
    """Everything classify needs beside the processes."""
    mate, rows = read_crew(repo)
    sessions = read_sessions()
    fc_dir = os.path.join(repo, ".firstclaude")
    folders = {}

    def folder_of(path):
        return folders.setdefault(plain(path), {"path": path, "tasks": [], "blocked": None})

    for row in rows:
        path = fc_watch.resolve_worktree(repo, row.get("worktree", ""))
        if path is None:
            continue
        state = row.get("state", "").lower()
        task = {"slug": row["task"], "state": state, "crewmate": row.get("crewmate", ""), "since": fc_watch.row_since(row), "session": None}
        if state not in FINISHED:
            record = fc_watch.read_pid_record(fc_dir, row["task"])
            task["session"] = session_state(task["crewmate"], record, sessions, procs)
        folder_of(path)["tasks"].append(task)

    try:
        others = [p["path"] for p in fc_projects.read_projects()]
    except fc_projects.ProjectsError as error:
        raise CleanError(error.message)
    mates = {}

    def mate_of(root):
        if plain(root) not in mates:
            if fc_projects.same_path(root, repo):
                mates[plain(root)] = (mate, [])
            elif not os.path.exists(os.path.join(root, ".firstclaude", "crew.md")):
                mates[plain(root)] = None
            else:
                try:
                    mates[plain(root)] = read_crew(root)
                except CleanError:
                    mates[plain(root)] = (None, [])
        return mates[plain(root)]

    for path in list(folders.values()):
        root = main_checkout(path["path"])
        if root is None or fc_projects.same_path(path["path"], repo):
            path["blocked"] = "not a separate worktree: this folder is a main checkout, or is gone"
        else:
            found = mate_of(root)
            if found is not None and (found[0] is None or found[0] != mate):
                path["blocked"] = "a worktree of %s, whose firstboat is %s" % (root, found[0] or "not readable")
    for root in others:
        found = mate_of(root)
        if found is None:
            continue
        for row in found[1]:
            path = fc_watch.resolve_worktree(root, row.get("worktree", ""))
            if path and plain(path) in folders and (found[0] != mate or row.get("state", "").lower() not in FINISHED):
                folders[plain(path)]["blocked"] = "also the worktree of task %s in %s" % (row["task"], root)
    return {"mate": mate, "folders": folders, "sessions": set(s["pid"] for s in sessions)}


# ---------------------------------------------------------------- the decision


def parent_of(proc, procs):
    """Its parent, unless that pid was reused by a younger process."""
    parent = procs.get(proc["ppid"])
    if parent is None or parent is proc or parent["start"] is None or proc["start"] is None or parent["start"] > proc["start"]:
        return None
    return parent


def ancestors(proc, procs):
    found = []
    parent = parent_of(proc, procs)
    while parent is not None and parent not in found:
        found.append(parent)
        parent = parent_of(parent, procs)
    return found


def protections(procs, ports, state, keep, own_pid):
    """{pid: why} for every process that is never stopped."""
    why = {}
    claude = set(pid for pid, p in procs.items() if is_claude(p) or pid in state["sessions"])
    for pid, proc in procs.items():
        above = ancestors(proc, procs)
        if pid in claude:
            why[pid] = "a Claude session"
            for one in above:
                why.setdefault(one["pid"], "an ancestor of a Claude session")
        for one in [proc] + above:
            if one["pid"] in claude:
                break
            if is_editor(one):
                why.setdefault(pid, "VS Code or a program it started")
                break
            if stem(one) in BROWSERS and not any(is_headless(p) for p in [one] + ancestors(one, procs)):
                why.setdefault(pid, "the user's own browser")
                break
        if keep is None:
            continue
        for entry in keep:
            if entry in ports.get(pid, ()) or keeps(entry, proc["cmd"]) or keeps(entry, proc["cwd"] or ""):
                why[pid] = "on the keep list: %s" % ("port %d" % entry if isinstance(entry, int) else entry)
                for one in above:
                    if one["pid"] in claude:
                        break
                    why.setdefault(one["pid"], "holds a program on the keep list")
    if own_pid in procs:
        for one in [procs[own_pid]] + ancestors(procs[own_pid], procs):
            why.setdefault(one["pid"], "this script or an ancestor of it")
    return why


def owners(procs, state):
    """{pid: folder key, or None when it names several}: by its own words or folder, else the nearest ancestor's."""
    own = {}
    for pid, proc in procs.items():
        if is_claude(proc) or pid in state["sessions"]:
            continue  # a session may name any worktree in its prompt; its programs are judged by their own words
        named = [key for key, folder in state["folders"].items()
                 if names_folder(proc["cmd"], folder["path"]) or (proc["cwd"] and names_folder(proc["cwd"], folder["path"]))]
        if named:
            own[pid] = named[0] if len(named) == 1 else None
    found = {}
    for pid, proc in procs.items():
        if is_claude(proc) or pid in state["sessions"]:
            continue
        for one in [proc] + ancestors(proc, procs):
            if is_claude(one) or one["pid"] in state["sessions"]:
                break
            if one["pid"] in own:
                found[pid] = own[one["pid"]]
                break
    return found


def task_reason(folder, proc):
    """Why this folder's tasks still need the program, or None."""
    if folder["blocked"]:
        return folder["blocked"]
    for task in folder["tasks"]:
        if task["state"] == "reported":
            if task["since"] is None or proc["start"] is None or proc["start"] > task["since"]:
                return "started after task %s was reported: in use" % task["slug"]
        elif task["state"] not in FINISHED and task["session"] != "gone":
            return "task %s is %s and its crewmate's session is %s" % (task["slug"], task["state"] or "without a state", task["session"])
    return None


def classify(procs, ports, state, keep, own_pid, now):
    """The crew programs, one entry per process tree, each with "stop" and, when it stays, "reason"."""
    why = protections(procs, ports, state, keep, own_pid)
    owner = owners(procs, state)
    kinds = {}
    for pid, proc in procs.items():
        kinds[pid] = allowed_kind(proc) if not is_claude(proc) else None
    below = {}
    for pid, proc in procs.items():
        for one in ancestors(proc, procs):
            below.setdefault(one["pid"], []).append(pid)
    programs = []
    for pid, proc in sorted(procs.items()):
        above = ancestors(proc, procs)
        if kinds[pid]:
            if any(kinds[a["pid"]] and owner.get(a["pid"]) == owner.get(pid) for a in above):
                continue  # part of the tree above it
        elif owner.get(pid) is None or any(kinds[p] for p in below.get(pid, [])) or any(
                kinds[a["pid"]] or owner.get(a["pid"]) == owner[pid] for a in above):
            continue  # not the crew's, or a shell around a program that has its own entry
        tree = [pid] + below.get(pid, [])
        folder = state["folders"].get(owner[pid]) if owner.get(pid) else None
        held = [(p, why[p]) for p in tree if p in why]
        kept_above = [a for a in above if why.get(a["pid"], "").startswith("on the keep list")]
        reason = None
        if held:
            reason = held[0][1] if held[0][0] == pid else "its tree holds pid %d: %s" % held[0]
        elif kept_above:
            reason = "started by pid %d, %s" % (kept_above[0]["pid"], why[kept_above[0]["pid"]])
        elif folder is None:
            reason = "names the worktrees of several tasks" if pid in owner else "no task of this crew can be named for it"
        elif any(keeps(entry, folder["path"]) for entry in keep or []):
            reason = "on the keep list: its worktree %s" % folder["path"]
        elif task_reason(folder, proc):
            reason = task_reason(folder, proc)
        elif not kinds[pid]:
            reason = "not on the allow list (dev server, headless browser, test run)"
        elif proc["start"] is None:
            reason = "its start time cannot be read"
        elif any(p in owner and owner[p] != owner[pid] for p in tree):
            reason = "its tree holds a program of another task"
        entry = {
            "pid": pid, "kind": kinds[pid] or stem(proc), "tasks": [{"task": t["slug"], "state": t["state"], "crewmate": t["crewmate"]} for t in folder["tasks"]] if folder else [],
            "ports": sorted(set(port for p in tree for port in ports.get(p, ()))), "processes": len(tree),
            "mb": round(sum(procs[p]["bytes"] for p in tree) / 2.0**20),
            "minutes": round((now - proc["start"]) / 60.0) if proc["start"] else None,
            "command": shown(proc["cmd"]), "stop": reason is None}
        if reason:
            entry["reason"] = reason
        programs.append(entry)
    return sorted(programs, key=lambda e: (not e["stop"], -e["mb"]))


# A word that names a login; the value after it goes, and after an Authorization scheme (Bearer, Basic) too.
SECRET = re.compile(r"(?i)((?:token|secret|password|passwd|api[_-]?key|auth)[\w-]*[=:\s]\s*(?:(?:bearer|basic|digest|token|negotiate)\s+)?)[^\s\"']+")
# scheme://user:password@host - the password goes.
URL_PASSWORD = re.compile(r"(://[^\s:/@]+:)[^\s@/]+(?=@)")
# A key on its own: a known prefix, or a long run of letters and digits that is no path.
BARE_KEY = re.compile(r"(?<![\w/.-])(?:sk-[\w-]{8,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|xox[abposr]-[\w-]{10,}"
                      r"|(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{32,})(?![\w/.-])")


def shown(cmd):
    text = " ".join(cmd.split())
    text = BARE_KEY.sub("***", URL_PASSWORD.sub(r"\1***", SECRET.sub(r"\1***", text)))
    return text if len(text) <= SHOWN_CHARS else text[: SHOWN_CHARS - 3] + "..."


# ---------------------------------------------------------------- the commands


def own_pid():
    return os.getpid()


def survey(repo):
    """(processes, programs, keep list problem) as they are now."""
    procs = processes()
    ports = listening_ports()
    keep, problem = keep_list(repo)
    if ports is None:
        problem = problem or "the listening ports cannot be read, so a kept port cannot be told"
    programs = classify(procs, ports or {}, read_state(repo, procs), keep, own_pid(), time.time())
    if problem:
        for entry in programs:
            if entry["stop"]:
                entry["stop"], entry["reason"] = False, problem
    return procs, programs, problem


def users_by_kind(procs):
    sums = {}
    for proc in procs.values():
        entry = sums.setdefault(memory_kind(proc), {"kind": memory_kind(proc), "mb": 0, "processes": 0})
        entry["mb"] += proc["bytes"] / 2.0**20
        entry["processes"] += 1
    top = sorted(sums.values(), key=lambda e: -e["mb"])[:8]
    for entry in top:
        entry["mb"] = round(entry["mb"])
    return top


def list_programs(repo):
    load = processor_load()
    free, total = fc_watch.free_memory_gb()
    procs, programs, problem = survey(repo)
    record = {"command": "list", "repo": repo, "free_gb": free, "total_gb": total, "processor_percent": load,
              "biggest": users_by_kind(procs), "programs": programs,
              "would_stop": len([e for e in programs if e["stop"]]), "would_free_mb": sum(e["mb"] for e in programs if e["stop"])}
    if problem:
        record["keep_problem"] = problem
    return record, EXIT_OK


def stop_programs(repo, before_stop=None):
    """Stop what qualifies. before_stop(pid) is the tests' hook between the choice and the second reading."""
    free, _ = fc_watch.free_memory_gb()
    procs, programs, problem = survey(repo)
    if problem:
        raise CleanError(problem)
    fc_dir = os.path.join(repo, ".firstclaude")
    stopped, skipped, failed = [], [], []
    for entry in [e for e in programs if e["stop"]]:
        pid, first = entry["pid"], procs[entry["pid"]]
        if before_stop:
            before_stop(pid)
        fresh, again, problem = survey(repo)
        current = fresh.get(pid)
        match = [e for e in again if e["pid"] == pid]
        reason = None
        if problem:
            reason = problem
        elif current is None:
            reason = "it ended by itself"
        elif current["start"] != first["start"] or current["cmd"] != first["cmd"]:
            reason = "its start time or command line changed: another process has this pid"
        elif not match or not match[0]["stop"]:
            reason = match[0].get("reason") if match else "it is no crew program any more"
        if reason:
            skipped.append({"pid": pid, "reason": reason})
            continue
        tree = [current] + [p for p in fresh.values() if current in ancestors(p, fresh)]
        # written first: a stop that cannot be logged is not made
        record = {"event": "clean", "time": fc_watch.stamp(time.time()), "slugs": [t["task"] for t in entry["tasks"]],
                  "evidence": dict(match[0], pids=[p["pid"] for p in tree])}
        try:
            fc_watch.append_event(fc_dir, record)
        except OSError as error:
            raise CleanError("cannot write events.log, nothing more is stopped: %s" % error)
        results = dict((p["pid"], end_process(p)) for p in tree)
        done = dict(match[0], results=results)
        (failed if "failed" in results.values() or results[pid] == "changed" else stopped).append(done)
    record = {"command": "stop", "repo": repo, "stopped": stopped, "skipped": skipped, "failed": failed,
              "left": [e for e in programs if not e["stop"]], "free_gb_before": free, "free_gb": fc_watch.free_memory_gb()[0]}
    return record, EXIT_NOT_ENDED if failed else EXIT_OK


# ---------------------------------------------------------------- old worktrees


def digest(path):
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def ignored_differences(worktree, root):
    """Ignored files a removal would lose: [{"path", "main": "missing" or "different"}], names only. None: git failed."""
    text = fc_watch.git(worktree, "--no-optional-locks", "status", "--porcelain", "--ignored", "-z")
    if text is None:
        return None
    files = []
    for item in text.split("\0"):
        if not item.startswith("!! ") or REBUILT & set(item[3:].rstrip("/").split("/")):
            continue
        path = item[3:]
        if not path.endswith("/"):
            files.append(path)
            continue
        for folder, subfolders, names in os.walk(os.path.join(worktree, path)):
            subfolders[:] = [d for d in subfolders if d not in REBUILT]
            files += [os.path.relpath(os.path.join(folder, n), worktree).replace("\\", "/") for n in names]
            if len(files) > MAX_COMPARED:
                break
    found = []
    for path in files[:MAX_COMPARED]:
        there = digest(os.path.join(root, path))
        if there is None or there != digest(os.path.join(worktree, path)):
            found.append({"path": path, "main": "missing" if there is None else "different"})
    if len(files) > MAX_COMPARED:
        found.append({"path": "more than %d ignored files: not all compared" % MAX_COMPARED, "main": "unknown"})
    return found


def base_ref(root, config_base):
    head = fc_watch.git(root, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    for ref in ("refs/remotes/origin/" + config_base if config_base else "", (head or "").strip(), "refs/remotes/origin/main"):
        if ref and fc_watch.git(root, "rev-parse", "--verify", "--quiet", ref):
            return ref
    return None


def old_worktrees(repo):
    mate, rows = read_crew(repo)
    tasks, roots = {}, {plain(repo): repo}
    for row in rows:
        path = fc_watch.resolve_worktree(repo, row.get("worktree", ""))
        if path is None:
            continue
        tasks.setdefault(plain(path), []).append(row)
        root = main_checkout(path)
        if root:
            roots.setdefault(plain(root), root)
    suggested, left = [], []
    for root in roots.values():
        own = fc_projects.same_path(root, repo)
        if not own and os.path.exists(os.path.join(root, ".firstclaude", "crew.md")) and read_crew(root)[0] != mate:
            left.append({"worktree": root, "reason": "its repo has another firstboat session"})
            continue
        try:
            config_base = fc_config.values(fc_config.load(fc_config.config_path(root))[2]).get("base")
        except fc_config.ConfigError:
            config_base = None
        base = base_ref(root, config_base)
        listing = fc_watch.git(root, "worktree", "list", "--porcelain") or ""
        for block in listing.split("\n\n")[1:]:  # the first one is the main checkout
            lines = dict((line.partition(" ")[0], line.partition(" ")[2]) for line in block.splitlines() if line)
            path, head = lines.get("worktree"), lines.get("HEAD")
            if not path:
                continue
            mine = tasks.get(plain(path), [])
            entry = {"worktree": path, "branch": lines.get("branch", "").replace("refs/heads/", "") or None, "tasks": [r["task"] for r in mine]}
            busy = [r for r in mine if r.get("state", "").lower() not in ("landed", "dropped")]
            status = None if not os.path.isdir(path) else fc_watch.git(path, "--no-optional-locks", "status", "--porcelain")
            if busy:
                entry["reason"] = "task %s is %s" % (busy[0]["task"], busy[0].get("state"))
            elif "locked" in lines:
                entry["reason"] = "locked"
            elif status is None:
                entry["reason"] = "the folder is gone or git cannot read it"
            elif status.strip():
                entry["reason"] = "%d uncommitted files" % len(status.splitlines())
            elif not base:
                entry["reason"] = "no origin branch to compare with"
            elif any(fc_land.undelivered(root, r["task"]) for r in mine):
                entry["reason"] = "the outcome of %s has not reached the parent channel" % ", ".join(r["task"] for r in mine)
            else:
                rule, detail = fc_land.landed_on(root, head, base)
                if rule:
                    entry["landed"] = detail
                    entry["ignored_files_to_look_at"] = ignored_differences(path, root)
                else:
                    entry["reason"] = detail
            (left if "reason" in entry else suggested).append(entry)
    return {"command": "worktrees", "repo": repo, "suggested": suggested, "left": left,
            "note": "nothing was deleted; origin is compared as last fetched"}, EXIT_OK


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: what uses the memory, and stopping leftover crew programs.",
                                     epilog="What qualifies and what is never stopped: see the top of this file.")
    parser.add_argument("command", nargs="?", default="list", choices=("list", "stop", "worktrees"))
    parser.add_argument("--repo", default=".")
    args = parser.parse_args(argv)
    repo = os.path.abspath(args.repo)
    try:
        record, code = {"list": list_programs, "stop": stop_programs, "worktrees": old_worktrees}[args.command](repo)
    except CleanError as error:
        record, code = {"command": args.command, "repo": repo, "error": str(error), "exit": EXIT_FILE}, EXIT_FILE
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
