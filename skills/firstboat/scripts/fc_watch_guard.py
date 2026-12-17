#!/usr/bin/env python3
"""fc_watch_guard.py - a Stop hook that keeps the first mate from ending a turn unwatched.

Run by Claude Code's Stop hook in the first mate's session. Reads the hook's JSON
on stdin. When all of this holds, it blocks the stop once and tells the first
mate to start the watcher:

  - the session's folder (the input's "cwd"), or a folder above it, holds
    .firstclaude/crew.md; when none does (a first mate that lives in its own
    folder and works for several projects), every project of the registry
    <config dir>/firstclaude/projects.md is looked at instead (fc_projects.py)
  - this session is the first mate named on the "First mate:" line of crew.md
  - the Tasks table has a row in state sent or working, or a reported row with a
    pull request URL (the rows fc_watch.py watches)
  - no live watcher holds .firstclaude/watch.lock

It then prints one JSON object, {"decision": "block", "reason": "..."}, and exits
0: the documented way for a Stop hook to keep Claude from stopping and to tell it
why. A row in state sent or working whose slug fc_watch.py refuses (letters, digits,
dot, dash, underscore, at most 64) would make the watcher exit 4 at once, so for it
the guard never blocks: it prints {"systemMessage": "..."} naming the slug and the
fix instead. In every other case it prints nothing and exits 0.

Once per turn, never a loop: when the input's "stop_hook_active" is true, Claude
Code is already continuing because of a stop hook, and the guard stays silent
whatever the state is.

Who is the first mate: the session's name is read from
<config dir>/sessions/*.json, the file whose "sessionId" equals the input's
"session_id", field "name" (config dir: CLAUDE_CONFIG_DIR, else ~/.claude). That
folder is not documented by Claude Code; fc_after_compact.py reads it the same
way. A session whose name cannot be found, or is another name than the first
mate's, gets silence: a crewmate is never told to start a watcher. A subagent's
stop (an "agent_id" in the input, or another event than Stop) gets silence too.

It never starts a process, calls no git, and never fails a session: any error,
any unreadable or unexpected file, is silence and exit 0. Python 3, standard
library only; Windows, macOS, Linux.

  python fc_watch_guard.py            (as a Stop hook, JSON on stdin)
  python fc_watch_guard.py --repo <root>   (look here instead of the input's cwd)
"""

import glob
import json
import os
import sys
import time

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_text  # type: ignore[import-not-found]  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fc_digest  # noqa: E402

WATCHED_STATES = ("sent", "working")
# fc_watch.py's slug rule: a watched row whose slug breaks it makes the watcher exit 4
# at once, so the guard never blocks for it; it says what is wrong instead (fixes-review #4).
SAFE_SLUG = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
PR_STATE = "reported"


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def config_dir():
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    # Set but empty or blank counts as unset, as in fc_install.py's rule (3d05910).
    return value if value and value.strip() else os.path.join(os.path.expanduser("~"), ".claude")


def session_name(session_id):
    """The name Claude Code recorded for this session, or None."""
    if not isinstance(session_id, str) or not session_id:
        return None
    for path in glob.glob(os.path.join(config_dir(), "sessions", "*.json")):
        data = read_json(path)
        if data and data.get("sessionId") == session_id and isinstance(data.get("name"), str):
            return data["name"]
    return None


def find_repo_upward(start):
    path = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(path, ".firstclaude", "crew.md")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def split_row(line):
    cells = line.strip().strip("|").split("|")
    return [c.strip().strip("`").strip() for c in cells]


def read_crew(crew_path):
    """(first mate's name, rows of the first Tasks table); the rows are None without a table.

    A heading after the table ends it and never erases it.
    """
    lines = fc_text.read(crew_path).lines
    first_mate = fc_digest.first_mate_of(lines)
    in_tasks = False
    done = False
    header = None
    rows = []
    for line in lines:
        stripped = line.strip()
        if done:
            continue
        if stripped.startswith("#"):
            if header is not None:
                done = True
                continue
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
    return first_mate, (rows if header is not None else None)


def open_slugs(rows):
    slugs = []
    for row in rows:
        state = row.get("state", "").lower()
        if state in WATCHED_STATES:
            slugs.append(row["task"])
        elif state == PR_STATE and row.get("pr", "").lower().startswith(("http://", "https://")):
            slugs.append(row["task"])
    return slugs


def pid_alive(pid):
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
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


def watcher_alive(lock_path):
    """True when a live watcher holds the lock, judged as fc_watch.py judges it:
    a readable record, touched recently enough for its interval, with a live pid."""
    data = read_json(lock_path)
    if data is None:
        return False
    try:
        age = time.time() - os.stat(lock_path).st_mtime
        limit = max(120.0, 5.0 * float(data.get("interval") or 30))
    except (OSError, TypeError, ValueError):
        return False
    if age > limit:
        return False
    return pid_alive(data.get("pid"))


def refused_slugs(rows):
    """Slugs of rows in a watched state that break the watcher's slug rule."""
    found = []
    for row in rows:
        if row.get("state", "").lower() in WATCHED_STATES and not fc_text.whole(SAFE_SLUG, row["task"]):
            found.append(row["task"])
    return found


def unwatched_slugs(repo, name):
    """(open tasks nobody watches, refused slugs) of one repo whose first mate is name; else ([], [])."""
    try:
        fc_dir = os.path.join(repo, ".firstclaude")
        first_mate, rows = read_crew(os.path.join(fc_dir, "crew.md"))
        if not first_mate or first_mate != name or not rows:
            return [], []
        refused = refused_slugs(rows)
        if refused:
            return [], refused
        slugs = open_slugs(rows)
        if not slugs or watcher_alive(os.path.join(fc_dir, "watch.lock")):
            return [], []
        return slugs, []
    except (OSError, ValueError):
        return [], []


def registered_repos():
    """The folders of the project registry that hold a crew.md (fc_projects.py); [] on any problem."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import fc_projects  # type: ignore[import-not-found]

        found = []
        for project in fc_projects.read_projects():
            if os.path.isfile(os.path.join(project["path"], ".firstclaude", "crew.md")):
                found.append(os.path.normpath(project["path"]))
        return found
    except Exception:
        return []


def decide(event, repo_override=None):
    """The hook's answer: {"decision": "block", "reason"}, {"systemMessage"} or None for silence."""
    if not isinstance(event, dict):
        return None
    if event.get("hook_event_name") not in (None, "Stop"):
        return None
    if event.get("agent_id"):
        return None
    if event.get("stop_hook_active"):
        return None
    start = repo_override or event.get("cwd") or os.getcwd()
    if not isinstance(start, str):
        return None
    name = session_name(event.get("session_id"))
    if name is None:
        return None
    repo = find_repo_upward(start)
    repos = [repo] if repo is not None else registered_repos()
    unwatched = []
    refused = []
    for candidate in repos:
        slugs, bad = unwatched_slugs(candidate, name)
        if slugs:
            unwatched.append((candidate, slugs))
        if bad:
            refused.append((candidate, bad))
    if refused:
        listed = "; ".join("%s in %s" % (", ".join(repr(slug) for slug in bad), candidate) for candidate, bad in refused)
        return {
            "systemMessage": "firstclaude: the watcher refuses the task(s) %s: a slug is letters, digits, dot, "
            "dash and underscore, at most 64, starting with a letter or digit. Rename the row in "
            ".firstclaude/crew.md, then start the watcher. No block for this." % listed
        }
    if not unwatched:
        return None
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fc_watch.py")
    count = sum(len(slugs) for _, slugs in unwatched)
    listed = "; ".join("%s in %s" % (", ".join(slugs), candidate) for candidate, slugs in unwatched)
    commands = " ; ".join('python "%s" --repo "%s"' % (script, candidate) for candidate, _ in unwatched)
    return {"decision": "block", "reason": (
        "firstclaude: %d task(s) open (%s) and no watcher is running there, so nothing will wake you when a "
        "crewmate reports, stalls or a pull request is merged. Before you end this turn, start the watcher "
        "in the background (Bash with run_in_background: true), one per repo: %s . Then end the turn. "
        "If the watcher must not run now, say why in one line and end the turn; this reminder comes once per turn."
        % (count, listed, commands)
    )}


def main(argv=None):
    try:
        args = list(sys.argv[1:] if argv is None else argv)
        if args and args[0] in ("-h", "--help"):
            sys.stdout.write(__doc__ or "")
            return 0
        repo_override = None
        if len(args) == 2 and args[0] == "--repo":
            repo_override = args[1]
        raw = sys.stdin.buffer.read() if not sys.stdin.isatty() else b""
        event = json.loads(raw.decode("utf-8-sig")) if raw.strip() else {}
        answer = decide(event, repo_override)
        if answer:
            sys.stdout.buffer.write((json.dumps(answer) + "\n").encode("utf-8"))
            sys.stdout.flush()
    except BaseException:  # a hook that fails would disturb the session: stay silent
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
