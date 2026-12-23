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

fc_lease_lib.py - the per-task supervision lease contract, one owner (firstmate: bin/fm-lease-lib.sh).

WHY. The supervision host (fc_supervision_host.py) runs a second actor beside the captain's chat. Steering, restarting or
stopping a crewmate could otherwise be done by both at once. The lease is a small file per task that says which actor is changing
that task right now, and the scripts that change it refuse the other actor while it exists.

CONTRACT.
  - Lease file: <state>/.lease-<task>, one line "<actor>\\t<pid>\\t<epoch>", written whole (a temp file and one rename) under
    the lease lock of that task. <state> is the folder of the wake queue: the boats' folder or <repo>/.firstclaude.
  - Actors: exactly "main" (the captain) and "branch" (the host's session). The current one is $FM_SUPERVISION_ACTOR, else
    main; the host puts it into its engine's environment. Any other value is refused: it is a wiring bug, not a third role.
  - Staleness: the recorded pid is the holder of the home's session lock (.lock, fc_session_lock.py). A lease is live only
    while that pid lives and still is the holder, so a lease of an exited session is stale for every reader.
  - Guard (fm_lease_guard): no lease, one of the same actor or a stale one passes; a live lease of the other actor refuses
    with exit 6. The guard keeps the task's lease lock until fm_lease_guard_release (at the latest the end of the process),
    so the other actor cannot claim between the look and the change.
  - Role partition (fm_lease_forbid_branch): what belongs to the captain alone refuses the branch actor, lease or no lease:
    a landing, a start of a boat or a crewmate, an answer to a decision. firstmate hands some of that to the branch while the
    captain is away; firstboat never does.

THREAT MODEL, as in firstmate: this stops a confused agent, not one that forges its environment.
"""

import atexit
import contextlib
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402

FM_LEASE_REFUSE_EXIT = 6
ACTORS = ("main", "branch")
VALID_ID = re.compile(r"[A-Za-z0-9._-]+")
HELD_IN = "FM_LEASE_GUARD_LOCK"     # the locks this process or its parent holds: a child script does not take them again
LOCK_WAIT = 20.0
_guards = {}

# What the host's session may run, script by script: guard_command refuses it everything else in these scripts. True: every command.
BRANCH_MAY = {
    "fb_wake.py": ("drain", "ack", "status"),
    "fb_inbox.py": ("receipts", "status", "reply"),
    "fb_crew.py": ("read", "look", "question", "tell", "restart"),
    "fb_boat.py": ("list", "sync", "ready", "resume"),
    "fb_task.py": ("board", "list", "model"),
    "fb_land.py": (),
    "fb_night.py": (),
    "fb_copilot.py": ("read", "look", "list"),
    "fc_launch.py": ("status", "relaunch", "_run"),
    "fc_task.py": ("list", "history"),
    "fc_decisions.py": ("list",),
    "fc_land.py": (),
    "fc_branch_outcome.py": ("list", "lookup"),
    "fc_wake_grant.py": (),
}
# The commands of both actors that change one task's crewmate: they look at the lease first.
LEASED = {
    "fb_crew.py": ("tell", "restart", "answer"),
    "fb_boat.py": ("resume", "stop"),
    "fc_launch.py": ("relaunch", "stop"),
}


class LeaseRefused(fb_common.FirstboatError):
    def __init__(self, message):
        super().__init__(FM_LEASE_REFUSE_EXIT, message)


def fm_lease_actor():
    actor = os.environ.get("FM_SUPERVISION_ACTOR") or "main"
    if actor not in ACTORS:
        raise LeaseRefused("unknown FM_SUPERVISION_ACTOR '%s' (expected main or branch)" % actor)
    return actor


def fm_lease_valid_id(task):
    return bool(VALID_ID.fullmatch(task or ""))


def fm_lease_path(state, task):
    return os.path.join(state, ".lease-" + task)


def fm_lease_lock_path(state, task):
    return os.path.join(state, ".lease-lock-" + task)


def lock_pid():
    """Line 1 of the home's session lock, or ""."""
    try:
        return (fb_common.read_text(os.path.join(fb_common.home(), ".lock")).splitlines() or [""])[0].strip()
    except (OSError, UnicodeDecodeError):
        return ""


def holder_alive(pid):
    """A session-lock pid (digits, or firstmate's win:<digits> on Windows) that names a live process."""
    import fc_session_lock
    import fc_watch
    if not fc_session_lock.fm_session_pid_valid(pid):
        return False
    if pid.startswith(fc_session_lock.FM_WIN_PID_PREFIX):
        return fc_session_lock.fm_harness_pid_alive(pid) is not None
    return fc_watch.pid_alive(int(pid))


def fm_lease_read(state, task):
    """{"actor", "pid", "epoch"} or None without a lease; a torn record has the actor "" and counts as stale."""
    try:
        text = fb_common.retry_permission(lambda: fb_common.read_text(fm_lease_path(state, task)))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        text = ""
    parts = ((text.splitlines() or [""])[0].split("\t") + ["", "", ""])[:3]
    good = parts[0] in ACTORS and re.fullmatch(r"(?:win:)?[0-9]+", parts[1])
    return {"actor": parts[0] if good else "", "pid": parts[1] if good else "", "epoch": parts[2]}


def fm_lease_live(state, task):
    """The lease when it is live, else None."""
    lease = fm_lease_read(state, task)
    if not lease or not lease["actor"] or lease["pid"] != lock_pid() or not holder_alive(lease["pid"]):
        return None
    return lease


def fm_lease_clear_stale(state, task):
    """Remove a lease that is there but not live. The caller holds the task's lease lock."""
    if fm_lease_read(state, task) is not None and not fm_lease_live(state, task):
        with contextlib.suppress(FileNotFoundError):
            fb_common.retry_permission(lambda: os.remove(fm_lease_path(state, task)))


# ---------------------------------------------------------------- the lock of one task's lease

def _owner(path):
    try:
        pid, _, token = fb_common.read_text(path).strip().partition("\t")
        return int(pid), token
    except (OSError, ValueError):
        return None


def _held_by_a_parent(path):
    return path in os.environ.get(HELD_IN, "").split(os.pathsep)


def lock_take(path, wait=LOCK_WAIT):
    """Take <path>: a file with the owner's pid and start time, linked into place whole. A dead owner's lock is replaced; its age
    says nothing, because a guarded change may run for minutes. LeaseRefused when a live owner keeps it for `wait` seconds."""
    import fc_watch
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mine = "%d\t%s\n" % (os.getpid(), fc_watch.process_token(os.getpid()) or "")
    deadline = time.time() + wait
    while True:
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except PermissionError:
            if os.name != "nt" or time.time() >= deadline:
                raise
        except FileExistsError:
            owner = _owner(path)
            if owner is None:       # being written, or torn
                with contextlib.suppress(OSError):
                    if time.time() - os.path.getmtime(path) > 10:
                        os.remove(path)
                        continue
            elif not fc_watch.task_pid_alive(owner[0], owner[1] or None):
                # one of several waiters clears it: only the file that was judged, moved aside by one rename
                aside = "%s.stale.%d" % (path, os.getpid())
                with contextlib.suppress(OSError):
                    os.rename(path, aside)
                    if _owner(aside) != owner:
                        os.link(aside, path)
                    os.remove(aside)
                continue
        else:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
                out.write(mine)
            return
        if time.time() >= deadline:
            raise LeaseRefused("%s is held by another command on the same task; nothing was changed, run it again" % path)
        time.sleep(0.05)


def lock_drop(path):
    with contextlib.suppress(OSError):
        owner = _owner(path)
        if owner and owner[0] == os.getpid():
            fb_common.retry_permission(lambda: os.remove(path))


@contextlib.contextmanager
def lease_lock(state, task):
    path = fm_lease_lock_path(state, task)
    if path in _guards or _held_by_a_parent(path):
        yield
        return
    lock_take(path)
    try:
        yield
    finally:
        lock_drop(path)


# ---------------------------------------------------------------- the guards of the changing scripts

def fm_lease_guard(state, task, action):
    """Refuse (exit 6) while the other actor holds a live lease on the task; else keep its lease lock until the process ends."""
    if not fm_lease_valid_id(task) or not os.path.isdir(state):
        return
    actor = fm_lease_actor()
    path = fm_lease_lock_path(state, task)
    if path not in _guards and not _held_by_a_parent(path):
        lock_take(path)
        _guards[path] = os.environ.get(HELD_IN, "")
        os.environ[HELD_IN] = os.pathsep.join(filter(None, [os.environ.get(HELD_IN, ""), path]))
        if len(_guards) == 1:
            atexit.register(fm_lease_guard_release)
    lease = fm_lease_live(state, task)
    if not lease:
        fm_lease_clear_stale(state, task)
    elif lease["actor"] != actor:
        fm_lease_guard_release()
        raise LeaseRefused("%s refused - task '%s' is leased to the %s supervision actor (.lease-%s), which is handling that task right "
                           "now; leave the lease alone (never remove or clear it) and retry after that actor releases it, which it does "
                           "when its handling ends" % (action, task, lease["actor"], task))


def fm_lease_guard_release():
    """Give the guards' locks back. Called at the end of the process; again it does nothing."""
    for path in list(_guards):
        _guards.pop(path)
        lock_drop(path)
        os.environ[HELD_IN] = os.pathsep.join(one for one in os.environ.get(HELD_IN, "").split(os.pathsep) if one and one != path)


def fm_lease_forbid_branch(action):
    if fm_lease_actor() == "branch":
        raise LeaseRefused("%s refused - the supervision branch never performs this action; report the outcome and leave it to main" % action)


def guard_command(script, command, state=None, task=None):
    """The one call at the start of a script's main: the role partition, then the lease of the task the command changes."""
    if command not in BRANCH_MAY.get(script, ()):
        fm_lease_forbid_branch("%s %s" % (script, command))
    if state and task and command in LEASED.get(script, ()):
        fm_lease_guard(state, task, "%s %s" % (script, command))


def task_of_boat(name):
    """The task a boat holds in the boats' state, or None."""
    try:
        return fb_common.find_boat(fb_common.load(), name).get("task")
    except fb_common.FirstboatError:
        return None


def branch_of_this_home():
    """True in the shell of the host's session while the captain it works for still holds the home's session lock."""
    holder = os.environ.get("FM_LEASE_HOLDER_PID", "")
    return os.environ.get("FM_SUPERVISION_ACTOR") == "branch" and bool(holder) and holder == lock_pid() and holder_alive(holder)


def refused_command(script, command, state=None, task=None):
    """guard_command for the fc_ scripts, which end with a number: 6 after one JSON line that says why, else 0."""
    try:
        guard_command(script, command, state, task)
    except LeaseRefused as error:
        fb_common.emit({"command": command, "error": str(error), "exit": FM_LEASE_REFUSE_EXIT})
        return FM_LEASE_REFUSE_EXIT
    return 0


def forget_the_host():
    """Take the host's marks out of this process's environment: a crewmate the host relaunched is no supervision actor."""
    for name in ("FM_SUPERVISION_ACTOR", "FM_LEASE_HOLDER_PID", "FM_BRANCH_REPORT_TURN", "FM_STATE_OVERRIDE", HELD_IN):
        os.environ.pop(name, None)
