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

test_fc_lease.py - fc_lease.py, fc_lease_lib.py and the guards in the scripts that change a crewmate. Run: python test_fc_lease.py

From firstmate's tests/fm-branch-supervision.test.sh (the lease and role-partition tests). Throwaway folders; this process stands
in for the session that holds the home's lock.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FAILED = []
ME = str(os.getpid())
DEAD = "999999"


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def begin(home, script, *args, **env):
    full = {key: value for key, value in os.environ.items() if not key.startswith(("FM_", "CLAUDE"))}
    full.update({"FIRSTBOAT_HOME": home, "CLAUDE_CONFIG_DIR": os.path.join(home, "claude"), "BOAT_BIN": os.path.join(HERE, "fb_fake_boat.py"),
                 "FAKE_BOAT_DIR": os.path.join(home, "fake")}, **env)
    return subprocess.Popen([sys.executable, os.path.join(HERE, script)] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, encoding="utf-8", env=full)


def run(home, script, *args, **env):
    proc = begin(home, script, *args, **env)
    out = proc.communicate(timeout=120)[0]
    return proc.returncode, out.strip()


def lease(home, *args, **env):
    return run(home, "fc_lease.py", *(args + ("--boats",)), **env)


BRANCH = {"FM_SUPERVISION_ACTOR": "branch", "FM_LEASE_HOLDER_PID": ME}
MAIN = {"FM_SUPERVISION_ACTOR": "main", "FM_LEASE_HOLDER_PID": ME}


def make(tmp, name):
    home = os.path.join(tmp, name)
    write(os.path.join(home, ".lock"), ME + "\n")
    return home


def exclusivity(tmp):
    home = make(tmp, "lease")
    check("the branch claims a task", lease(home, "claim", "task-1", "--actor", "branch", **BRANCH)[0] == 0)
    code, out = lease(home, "check", "task-1")
    check("check names the actor, the holder and that it is live", code == 0 and out.startswith("branch %s " % ME) and out.endswith(" live"), out)
    code, out = lease(home, "claim", "task-1", **MAIN)
    check("the other actor's claim is refused with 6 and the holder's name", code == 6 and "leased to the branch supervision actor" in out, out)
    check("the holder's own claim refreshes it", lease(home, "claim", "task-1", **BRANCH)[0] == 0)
    check("release", lease(home, "release", "task-1", "--actor", "branch", **BRANCH)[0] == 0 and lease(home, "check", "task-1") == (1, ""))
    check("a second release is no error", lease(home, "release", "task-1", **BRANCH)[0] == 0)
    write(os.path.join(home, ".lease-dead"), "branch\t%s\t123\n" % DEAD)
    check("a stale lease does not block a claim", lease(home, "claim", "dead", **MAIN)[0] == 0 and lease(home, "check", "dead")[1].startswith("main " + ME))
    write(os.path.join(home, ".lease-dead2"), "branch\t%s\t123\n" % DEAD)
    write(os.path.join(home, ".lease-torn"), "bra")
    lease(home, "sweep")
    check("sweep removes the stale and the torn one and leaves the live one", [os.path.exists(os.path.join(home, ".lease-" + name)) for name in ("dead2", "torn", "dead")] == [False, False, True])
    check("backlog is a name like any other", lease(home, "claim", "backlog", **BRANCH)[0] == 0 and lease(home, "claim", "backlog", **MAIN)[0] == 6)
    check("a bad task name is bad input", lease(home, "claim", "../x", **MAIN)[0] == 2)
    check("an unknown actor is refused", lease(home, "claim", "x", FM_SUPERVISION_ACTOR="captain")[0] == 6)


def liveness(tmp):
    home = make(tmp, "bound")
    write(os.path.join(home, ".lease-reused"), "branch\t%d\t123\n" % os.getppid())
    check("an alive pid that is not the lock holder is stale", lease(home, "check", "reused")[1].endswith(" stale"))
    lease(home, "claim", "current", **MAIN)
    check("the lock holder's lease is live", lease(home, "check", "current")[1].endswith(" live"))
    write(os.path.join(home, ".lock"), ME + "junk\n")
    check("a malformed lock proves nothing", lease(home, "check", "current")[1].endswith(" stale"))
    write(os.path.join(home, ".lock"), ME + "\n")
    pinned = {"FM_SUPERVISION_ACTOR": "branch", "FM_LEASE_HOLDER_PID": str(os.getppid())}
    lease(home, "claim", "moved", **pinned)
    check("a pin from before the session moved its lock records the lock holder", lease(home, "check", "moved")[1].startswith("branch %s " % ME))
    lease(home, "claim", "gone", **dict(pinned, FM_LEASE_HOLDER_PID=DEAD))
    out = lease(home, "check", "gone")[1]
    check("a dead pin stays stale", out.startswith("branch %s " % DEAD) and out.endswith(" stale"), out)


def names(tmp):
    home = make(tmp, "names")
    code, out = lease(home, "claim", "z", "--actor", "main", **BRANCH)
    check("a claim in the other actor's name is refused", code == 6 and "cannot claim a lease as main" in out and not os.path.exists(os.path.join(home, ".lease-z")), out)
    lease(home, "claim", "a", **BRANCH), lease(home, "claim", "b", **MAIN)
    code, out = lease(home, "release", "b", "--actor", "main", **BRANCH)
    check("so is a release", code == 6 and "cannot release a lease as main" in out, out)
    code, out = lease(home, "release-actor", "--actor", "main", **BRANCH)
    check("and release-actor", code == 6 and "cannot release leases as main" in out and os.path.exists(os.path.join(home, ".lease-b")), out)
    lease(home, "release-actor", "--actor", "branch", **BRANCH)
    check("release-actor drops only that actor's leases", not os.path.exists(os.path.join(home, ".lease-a")) and os.path.exists(os.path.join(home, ".lease-b")))


def races(tmp):
    home = make(tmp, "race")
    for turn in range(4):
        write(os.path.join(home, ".lease-t"), "main\t%s\t1\n" % DEAD)
        both = [begin(home, "fc_lease.py", "claim", "t", "--boats", **who) for who in (BRANCH, MAIN)]
        codes = sorted((proc.communicate(timeout=60), proc.returncode)[1] for proc in both)
        check("two actors claim over one stale lease: one wins (%d)" % turn, codes == [0, 6], codes)
        os.remove(os.path.join(home, ".lease-t"))
    write(os.path.join(home, ".lease-lock-t"), "%s\tx\n" % DEAD)
    check("the lock of a dead command is taken over", lease(home, "claim", "t", **MAIN)[0] == 0)
    lease(home, "release", "t", **MAIN)
    code = ("import sys, time; sys.path.insert(0, %r); import fc_lease_lib as l; l.fm_lease_guard(%r, 't', 'a change'); print('in', flush=True); time.sleep(2)"
            % (HERE, home))
    env = dict({key: value for key, value in os.environ.items() if not key.startswith("FM_")}, FIRSTBOAT_HOME=home)
    holder = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, encoding="utf-8", env=env)
    holder.stdout.readline()
    started = time.time()
    check("a claim waits until a guarded change is over", lease(home, "claim", "t", **BRANCH)[0] == 0 and time.time() - started > 1 and holder.wait() == 0)
    check("the change's lock went with it", not os.path.exists(os.path.join(home, ".lease-lock-t")))


def guards(tmp):
    home = make(tmp, "guards")
    state = {"version": 1, "settings": {}, "projects": {}, "decisions": [], "tasks": [{"slug": "parser", "kind": "ship", "state": "working"}],
             "boats": [{"name": "boat-1", "id": "b1", "state": "running", "task": "parser"}]}
    write(os.path.join(home, "state.json"), json.dumps(state))
    lease(home, "claim", "parser", **BRANCH)
    code, out = run(home, "fb_crew.py", "restart", "--boat", "boat-1")
    check("the captain's restart is refused while the host has the task", code == 6 and "leased to the branch supervision actor" in out, out)
    code, out = run(home, "fb_boat.py", "resume", "--boat", "boat-1")
    check("and its resume", code == 6 and "leased to the branch" in out, out)
    lease(home, "release", "parser", **BRANCH), lease(home, "claim", "parser", **MAIN)
    code, out = run(home, "fb_crew.py", "restart", "--boat", "boat-1", **BRANCH)
    check("the host's restart is refused while the captain has it", code == 6 and "leased to the main supervision actor" in out, out)
    repo = os.path.join(tmp, "repo")
    os.makedirs(os.path.join(repo, ".firstclaude"))
    for script, args in (("fb_land.py", ("land", "--task", "parser", "--words", "yes", "--commit", "tip")), ("fb_land.py", ("check", "--task", "parser")),
                         ("fb_boat.py", ("start", "--task", "parser")), ("fb_boat.py", ("order", "--max", "9")), ("fb_boat.py", ("delete", "--boat", "boat-1")),
                         ("fb_crew.py", ("dispatch", "--task", "parser")), ("fb_crew.py", ("answer", "--task", "parser", "--text", "x")),
                         ("fb_task.py", ("answer", "--id", "D1", "--text", "yes")), ("fb_night.py", ("give", "--hours", "2")),
                         ("fb_wake.py", ("ack", "--boats", "--actor", "captain", "--seq", "1")), ("fb_wake.py", ("append", "--boats", "--kind", "x", "--key", "x", "--payload", "x")),
                         ("fb_inbox.py", ("note", "--repo", repo, "x")), ("fc_branch_outcome.py", ("mark-processed", "--boats", "--through", "1")),
                         ("fc_wake_grant.py", ("publish", "--boats", "g", "1")),
                         ("fc_land.py", ("cleanup", "--repo", repo, "--slug", "a")),
                         ("fc_launch.py", ("spawn", "--repo", repo, "--slug", "a", "--worktree", repo, "--brief", "b")),
                         ("fc_decisions.py", ("state", "--repo", repo, "--id", "D1", "--to", "answered", "--answer", "yes")),
                         ("fc_task.py", ("state", "--repo", repo, "--slug", "a", "--to", "working"))):
        code, out = run(home, script, *args, **BRANCH)
        check("the host may not run %s %s" % (script, args[0]), code == 6 and "the supervision branch never performs this action" in out, (code, out[-300:]))
    code, out = run(home, "fb_task.py", "list", **BRANCH)
    check("it may read the tasks", code == 0, out)
    run(home, "fb_task.py", "list", CLAUDE_CODE_SESSION_ID="engine", **BRANCH)
    check("and is not taken for firstboat's own session", not os.path.exists(os.path.join(home, "session.json")))
    write(os.path.join(repo, ".firstclaude", ".lease-a"), "branch\t%s\t1\n" % ME)
    code, out = run(home, "fc_launch.py", "stop", "--repo", repo, "--slug", "a")
    check("the captain's stop of a laptop crewmate is refused while the host has the task", code == 6 and "leased to the branch" in out, out)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        for part in (exclusivity, liveness, names, races, guards):
            part(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
