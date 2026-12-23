#!/usr/bin/env python3
"""test_fc_autoarm.py - offline checks for fc_autoarm.py. Run: python test_fc_autoarm.py

Runs the hook as Claude Code would: its own process, the hook's JSON on stdin, throwaway folders. The watchers are the real
fc_watch.py and fb_watch.py (with the fake boat program); a threshold for low memory that no machine reaches gives an event at once.
The judgements that would take hours (a timeout, a watcher that fails) run in this process with a stand-in for the watcher.
"""

import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fc_autoarm  # noqa: E402
import fc_watch  # noqa: E402
from test_fc_watch_guard import crew_text, dead_pid, event_for, write  # noqa: E402

SCRIPT = os.path.join(HERE, "fc_autoarm.py")
FAILED, STARTED = [], []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail else ""))
    if not condition:
        FAILED.append(label)


def make_repo(tmp, name, rows, loud, first_mate="mate"):
    """A repo with a crew; loud: its watcher has an event (low-memory) at the first look, else it goes on waiting."""
    repo = os.path.join(tmp, name)
    write(os.path.join(repo, ".firstclaude", "crew.md"), crew_text(rows, first_mate).replace("2026-01-01 10:00 |", time.strftime("%Y-%m-%d %H:%M |")))
    write(os.path.join(repo, ".firstclaude", "config.md"), "| Key | Value |\n|---|---|\n| low-memory | %s |\n" % ("1000000" if loud else "0"))
    return repo


def begin(config, kind, event, **more):
    env = {key: value for key, value in os.environ.items() if key != "CLAUDE_CODE_SESSION_ID"}
    env.update({"CLAUDE_CONFIG_DIR": config, "FIRSTBOAT_HOME": os.path.join(config, "firstboat"), "BOAT_BIN": os.path.join(HERE, "fb_fake_boat.py"),
                "FAKE_BOAT_DIR": os.path.join(config, "fake"), "FM_SUPERVISION_ENGINE_CLAUDE_BIN": os.path.join(config, "no-claude")})
    env.update(more)
    proc = subprocess.Popen([sys.executable, env.get("TEST_HOOK", SCRIPT), kind], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tempfile.gettempdir())
    STARTED.append(proc)
    proc.stdin.write(event if isinstance(event, bytes) else json.dumps(event).encode("utf-8"))
    proc.stdin.close()
    proc.stdin = None
    return proc


def end(proc, seconds=60):
    out, err = proc.communicate(timeout=seconds)
    return proc.returncode, out.decode("utf-8").strip(), err.decode("utf-8").strip()


def silent(label, result):
    check(label, result == (0, "", ""), str(result)[:300])


def log_of(repo):
    try:
        with open(os.path.join(repo, ".firstclaude", "events.log"), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]
    except FileNotFoundError:
        return []


def lock_pid(repo, seconds=20, other=None):
    """The pid of the repo's live watcher, waited for; other: a pid that does not count."""
    until = time.time() + seconds
    while time.time() < until:
        row = fc_watch.lock_holder(os.path.join(repo, ".firstclaude", "watch.lock"))
        if row and row["pid"] != other:
            return row["pid"]
        time.sleep(0.05)
    return None


def claim_of(repo):
    return fc_autoarm.fc_watch_guard.read_json(os.path.join(repo, ".firstclaude", "autoarm.json")) or {}


def wait_claim(repo, pid):
    """Until the claim names the watcher (it is written just after the start)."""
    until = time.time() + 20
    while time.time() < until and claim_of(repo).get("watcher") != pid:
        time.sleep(0.05)
    return claim_of(repo)


def finish(proc):
    if proc.poll() is None:
        proc.terminate()
    end(proc)


def crew_part(tmp, config):
    print("-- the laptop crew")
    closed = make_repo(tmp, "closed", [("alpha", "landed", ""), ("beta", "reported", "")], True)
    silent("no open task: exit 0", end(begin(config, "crew", event_for(closed))))
    check("and no watcher was started: no claim, no log, no lock", sorted(os.listdir(os.path.join(closed, ".firstclaude"))) == ["config.md", "crew.md"])

    loud = make_repo(tmp, "loud", [("alpha", "working", "")], True)
    for label, event in (("a crewmate's session", event_for(loud, session="s-one")), ("a session nobody recorded", event_for(loud, session="s-x")),
                         ("a subagent's stop", event_for(loud, agent_id="a1")), ("another event than Stop", event_for(loud, hook_event_name="SubagentStop")),
                         ("a cwd that is not a string", event_for(loud, cwd=5)), ("stdin that is no JSON", b"not json"), ("a JSON list", b"[1]"), ("empty stdin", b"")):
        silent("%s: silent" % label, end(begin(config, "crew", event)))
    check("none of them started a watcher", log_of(loud) == [] and claim_of(loud) == {})

    code, out, err = end(begin(config, "crew", event_for(loud)))
    lines = err.splitlines()
    record = json.loads(lines[-1]) if lines else {}
    check("an open task: the watcher's event comes back with exit 2 on stderr", code == 2 and out == "" and record.get("event") == "low-memory", str((code, out, err))[:300])
    check("the line before it names the event, the repo and the page, and says not to start a watcher",
          len(lines) == 2 and "low-memory" in lines[0] and loud in lines[0] and "laptop-watch.md" in lines[0] and "Do not start the watcher" in lines[0], lines[0] if lines else "")
    check("exactly one watcher ran, and its lock is gone", len(log_of(loud)) == 1 and not os.path.exists(os.path.join(loud, ".firstclaude", "watch.lock")))
    check("the claim is closed", claim_of(loud).get("open") is False, str(claim_of(loud)))

    print("-- one watcher, never two")
    calm = make_repo(tmp, "calm", [("alpha", "working", "")], False)
    hooks = [begin(config, "crew", event_for(calm)) for _ in range(4)]
    pid = lock_pid(calm)
    until = time.time() + 30
    while time.time() < until and sum(hook.poll() is None for hook in hooks) > 1:
        time.sleep(0.05)
    alive = [hook for hook in hooks if hook.poll() is None]
    check("four hooks in the same moment: one stays with one watcher, three end in silence",
          pid and len(alive) == 1 and all(end(hook) == (0, "", "") for hook in hooks if hook not in alive), "alive %d" % len(alive))
    check("the claim names that hook and its watcher", alive and wait_claim(calm, pid).get("watcher") == pid and claim_of(calm).get("hook") == alive[0].pid, str(claim_of(calm)))
    silent("the next Stop, also with stop_hook_active: nothing is started", end(begin(config, "crew", event_for(calm, stop_hook_active=True))))
    check("the same watcher runs on", lock_pid(calm) == pid)

    alive[0].kill()     # as a closed session or a crash does: the watcher is left, and nobody hears it
    alive[0].communicate() if os.name == "nt" else alive[0].wait()
    second = begin(config, "crew", event_for(calm))
    new = lock_pid(calm, other=pid)
    check("the hook died and its watcher is left: the next Stop takes over with a new one", new and new != pid and second.poll() is None, "%s -> %s" % (pid, new))
    wait_claim(calm, new)
    write(os.path.join(config, "sessions", "9.json"), json.dumps({"sessionId": "s-next", "name": "mate"}))
    third = begin(config, "crew", event_for(calm, session="s-next"))
    newest = lock_pid(calm, other=new)
    check("a new session of firstboat takes over from the old one", newest and newest != new and third.poll() is None and wait_claim(calm, newest).get("session") == "s-next", str(claim_of(calm)))
    if os.name != "nt":
        third.send_signal(signal.SIGTERM)
        silent("the hook is ended from outside: silent", end(third))
        time.sleep(0.5)
        check("and its watcher goes with it", not fc_watch.pid_alive(newest))
    for proc in (second, third):
        finish(proc)
    for left in (pid, new, newest):
        if left and fc_watch.pid_alive(left):
            os.kill(left, signal.SIGTERM)

    hand = make_repo(tmp, "hand", [("alpha", "working", "")], True)
    write(os.path.join(hand, ".firstclaude", "watch.lock"), json.dumps({"pid": os.getpid(), "started": "2026-01-01 10:00:00", "interval": 30}))
    silent("a watcher started by hand lives: none is started", end(begin(config, "crew", event_for(hand))))
    check("no claim, no event", claim_of(hand) == {} and log_of(hand) == [])
    write(os.path.join(hand, ".firstclaude", "watch.lock"), json.dumps({"pid": dead_pid(), "started": "2026-01-01 10:00:00", "interval": 30}))
    check("its process is dead: one is started", end(begin(config, "crew", event_for(hand)))[0] == 2 and any(row["event"] == "low-memory" for row in log_of(hand)))

    print("-- several projects, one session outside them")
    calm = make_repo(tmp, "calm two", [("beta", "sent", "")], False)
    loud = make_repo(tmp, "loud two", [("alpha", "working", "")], True)
    write(os.path.join(config, "firstclaude", "projects.md"), "".join("- %s `%s` - x\n" % (name, path.replace("\\", "/")) for name, path in (("calm", calm), ("loud", loud))))
    home = os.path.join(tmp, "home")
    os.makedirs(home)
    code, _, err = end(begin(config, "crew", event_for(home)))
    check("the event of one project wakes the session, once", code == 2 and "loud two" in err and "calm two" not in err and len(err.splitlines()) == 2, err[:200])
    check("the watcher of the other one ended with the hook, its claim is closed", claim_of(calm).get("open") is False and lock_pid(calm, 0.3) is None, str(claim_of(calm)))


def boats_part(tmp, config):
    print("-- the boats")
    home = os.path.join(config, "firstboat")
    os.makedirs(os.path.join(config, "fake"), exist_ok=True)
    task = {"slug": "one", "kind": "ship", "project": "p", "state": "working", "ask": "a", "steps": [], "out_of_scope": [], "done_when": "d", "proof": "p",
            "waits_on": [], "boat": "boat-1", "commit": None, "history": [], "created": fb_common.stamp()}
    boat = {"name": "boat-1", "number": 1, "id": "bx_1", "token": "t", "kind": "crew", "state": "gone", "size": "large", "task": "one", "project": "p", "runs": [],
            "created": fb_common.stamp(), "note": "", "work": None, "claude": None}

    def state(**changes):
        write(os.path.join(home, "state.json"), json.dumps(dict(fb_common.empty_state(), boats=[boat], tasks=[task], **changes)))

    def watched():
        return os.path.exists(os.path.join(home, "watch.json"))

    state()
    silent("no session ever ran a firstboat command: silent", end(begin(config, "boats", event_for(tmp))))
    env = dict(os.environ, FIRSTBOAT_HOME=home, CLAUDE_CONFIG_DIR=config, CLAUDE_CODE_SESSION_ID="s-mate")
    subprocess.run([sys.executable, os.path.join(HERE, "fb_task.py"), "list"], env=env, stdout=subprocess.DEVNULL, check=True)
    env.pop("CLAUDE_CODE_SESSION_ID")
    subprocess.run([sys.executable, os.path.join(HERE, "fb_task.py"), "list"], env=env, stdout=subprocess.DEVNULL, check=True)
    check("fb_task.py keeps the session it ran in; a plain terminal changes nothing", fc_autoarm.fc_watch_guard.read_json(os.path.join(home, "session.json")).get("session") == "s-mate")
    silent("another session: silent", end(begin(config, "boats", event_for(tmp, session="s-one"))))
    state(night={"status": "on"})
    silent("the night boat is on duty: silent", end(begin(config, "boats", event_for(tmp))))
    write(os.path.join(home, "state.json"), json.dumps(fb_common.empty_state()))
    silent("no open task: silent", end(begin(config, "boats", event_for(tmp))))
    check("none of them started a watcher", not watched())

    state()
    write(os.path.join(home, "watch.lock"), json.dumps({"pid": os.getpid(), "token": "x", "interval": 30, "beat": time.time()}))
    silent("a live watcher: none is started", end(begin(config, "boats", event_for(tmp))))
    check("really none", not watched())
    write(os.path.join(home, "watch.lock"), json.dumps({"pid": dead_pid(), "token": "x", "interval": 30, "beat": time.time()}))
    code, out, err = end(begin(config, "boats", event_for(tmp)))
    record = json.loads(err.splitlines()[-1]) if err else {}
    check("a watcher killed a moment ago does not hold it: the event of an open task comes back with exit 2", code == 2 and out == "" and record.get("event") == "gone" and record.get("boats") == ["boat-1"], str((code, err))[:300])
    check("it names watch.md", " as watch.md says" in err)
    silent("the next Stop: the event is not told again, nothing is left to watch, silence", end(begin(config, "boats", event_for(tmp))))

    write(os.path.join(home, "state.json"), json.dumps(dict(fb_common.empty_state(), tasks=[dict(task, state="waiting", boat=None)])))
    check("a waiting task alone starts no watcher", targets_in(config, "boats", event_for(tmp)) == [])
    write(os.path.join(home, "config", "progress-sweep"), "")
    check("with config/progress-sweep it does: idle work is watched", [target.kind for target in targets_in(config, "boats", event_for(tmp))] == ["boats"])
    os.remove(os.path.join(home, "config", "progress-sweep"))

    write(os.path.join(home, "state.json"), "{ broken")
    code, _, err = end(begin(config, "boats", event_for(tmp)))
    check("a state file that cannot be read: told once with the reason", code == 2 and "exit 4" in err and "does not run" in err, err[:200])
    silent("and not a second time", end(begin(config, "boats", event_for(tmp))))

    os.remove(os.path.join(home, "state.json"))
    repo = make_repo(tmp, "pilots", [("alpha", "working", "")], False)
    path = os.path.join(repo, ".firstclaude", "crew.md")
    with open(path, encoding="utf-8") as fh:
        text = fh.read().replace("| alpha | ship | one |", "| alpha | ship | copilot ada |")
    write(path, text)
    check("a row of a Copilot is the boats' watcher's, not the crew's", [target.kind for target in targets_in(config, "boats", event_for(repo))] == ["boats"]
          and targets_in(config, "crew", event_for(repo)) == [])


def home_part(tmp, config):
    print("-- the home of a secondmate")
    home, main = os.path.join(tmp, "mate-home"), os.path.join(config, "firstclaude")
    write(os.path.join(home, ".fc-secondmate-home"), "ios\n")
    write(os.path.join(home, ".fc-secondmate-parent"), "schema=fc-secondmate-parent.v1\nroute=local\nparent_home=%s\n" % main)
    write(os.path.join(config, "sessions", "3.json"), json.dumps({"sessionId": "s-ios", "name": "fc-ios"}))
    write(os.path.join(config, "sessions", "4.json"), json.dumps({"sessionId": "s-hand", "name": "fc-login"}))
    project = make_repo(home, os.path.join("projects", "app"), [("login", "working", "")], False, "fc-ios")
    calm = make_repo(home, os.path.join("projects", "web"), [("old", "landed", "")], False, "fc-ios")

    def kinds(event):
        return [(target.kind, target.repo) for target in targets_in(config, "crew", event)]

    check("the secondmate, sitting in its home: its home, and its project with an open task", kinds(event_for(home, session="s-ios")) == [("crew", project), ("home", home)],
          str(kinds(event_for(home, session="s-ios"))))
    check("a crewmate of it, in a worktree inside that home: nothing", kinds(event_for(os.path.join(home, "projects", "app"), session="s-hand")) == [])
    done = subprocess.run([sys.executable, os.path.join(HERE, "fb_inbox.py"), "note", "--repo", calm, "hello"], stdout=subprocess.DEVNULL)
    check("a note in a project without open tasks: that one too", done.returncode == 0 and ("crew", calm) in kinds(event_for(home, session="s-ios")))
    subprocess.run([sys.executable, os.path.join(HERE, "fb_wake.py"), "drain", "--actor", "captain", "--repo", calm], stdout=subprocess.DEVNULL)

    os.remove(os.path.join(project, ".firstclaude", "crew.md"))
    hook = begin(config, "crew", event_for(home, session="s-ios"))
    until = time.time() + 20
    lock = os.path.join(home, ".firstclaude", "home-watch.lock")
    while time.time() < until and not os.path.exists(lock):
        time.sleep(0.05)
    check("with no task at all the idle secondmate keeps a watcher", hook.poll() is None and os.path.exists(lock))
    check("the firstboat's message is saved in its mailbox", fc_autoarm.fc_home.send(home, "new work", "r1")[0])
    code, out, err = end(hook)
    check("and wakes it: exit 2, the event note, and the page", code == 2 and " event note" in err and "secondmates.md" in err and "new work" in err, str((code, err))[:300])

    calm_repo = make_repo(tmp, "mains", [("alpha", "landed", "")], False)
    check("a main firstboat without secondmates: nothing", kinds(event_for(calm_repo)) == [])
    write(os.path.join(main, "state", "ios.meta"), "kind=secondmate\n")
    check("once it has launched one: its own home", kinds(event_for(calm_repo)) == [("home", main)])
    check("but not for a crewmate in the same repo", kinds(event_for(calm_repo, session="s-one")) == [])


def targets_in(config, kind, event):
    before = dict(os.environ)
    os.environ.update(CLAUDE_CONFIG_DIR=config, FIRSTBOAT_HOME=os.path.join(config, "firstboat"))
    try:
        return fc_autoarm.targets(kind, event)
    finally:
        os.environ.clear()
        os.environ.update(before)


def judged(tmp):
    print("-- what the end of a watcher means")
    fc_autoarm.PAUSE = 0
    folder = os.path.join(tmp, "stand-in")
    os.makedirs(folder)
    count = os.path.join(folder, "count")

    class Stand(fc_autoarm.Target):
        lines = []

        def command(self, takeover, minutes):
            with open(count, "a") as fh:
                fh.write("x")
            with open(count) as fh:
                said, code = self.lines[min(len(fh.read()), len(self.lines)) - 1]
            return [sys.executable, "-c", "import sys; print(sys.argv[1]); sys.exit(int(sys.argv[2]))", said if isinstance(said, str) else json.dumps(said), str(code)]

    def go(kind, lines, left=20000):
        open(count, "w").close()
        target = Stand(kind, folder, folder if kind == "crew" else None)
        target.lines = lines
        ends = queue.Queue()
        claim, _ = fc_autoarm.take(target, "s")
        wake = fc_autoarm.hold([fc_autoarm.Run(target, claim, False, ends, time.time() + left)], ends)
        with open(count) as fh:
            return wake, len(fh.read())

    late = {"event": "timeout", "evidence": {}}
    report = {"event": "report", "evidence": {"alpha": {}}}
    wake, runs = go("crew", [(late, 15), (late, 15), (report, 10)])
    check("a quiet timeout starts the watcher again without a turn", len(wake) == 1 and "event report" in wake[0] and runs == 3, str((wake, runs)))
    wake, runs = go("crew", [({"event": "timeout", "evidence": {"past_expected": ["alpha"]}}, 15)])
    check("a timeout with a slow task wakes", len(wake) == 1 and "past_expected" in wake[0] and runs == 1)
    wake, runs = go("boats", [(late, 17)], left=30)
    check("near the end of the hook: one line, and the next Stop goes on", len(wake) == 1 and "8 hours" in wake[0] and runs == 1)
    for event, code in (("nothing", 18), ("no-tasks", 14), ("locked", 3), ("superseded", 5)):
        check("%s: silent" % event, go("crew", [({"event": event}, code)]) == ([], 1))
    wake, runs = go("boats", [("Traceback", 1), (report, 10)])
    check("a watcher that fails once is started again", len(wake) == 1 and "event report" in wake[0] and runs == 2)
    wake, runs = go("boats", [("boom", 1)])
    check("one that fails twice is told", len(wake) == 1 and "does not run (exit 1: boom)" in wake[0] and runs == 2, str(wake))
    check("the same failure is not told again", go("boats", [("boom", 1)]) == ([], 2))
    check("after an event it is", len(go("boats", [(report, 10)])[0]) == 1 and len(go("boats", [("boom", 1)])[0]) == 1)
    wake, _ = go("boats", [(dict(report, pane="x" * 20000), 10)])
    check("a very long event is cut and names the log", len(wake[0]) < 9000 and "events.log" in wake[0])

    print("-- Windows paths")
    for given, wanted in (("/c/Users/Me/work", "C:\\Users\\Me\\work"), ("/d", "D:\\"), ("C:\\Users\\Me", "C:\\Users\\Me"), ("C:/Users/Me", "C:/Users/Me"), ("\\\\server\\share", "\\\\server\\share")):
        check("Windows: %s is %s" % (given, wanted), fc_autoarm.native(given, True) == wanted, fc_autoarm.native(given, True))
    check("elsewhere /c/work stays", fc_autoarm.native("/c/work", False) == "/c/work")
    repo = "C:\\Users\\Me My\\work"
    command = fc_autoarm.Target("crew", repo + "\\.firstclaude", repo).command(True, 120)
    check("a repo with backslashes and a space is one argument, no shell in between", command[command.index("--repo") + 1] == repo and command[-1] == "--takeover")
    with open(SCRIPT, encoding="utf-8") as fh:
        source = fh.read()
    check("no shell, no tmux, no bash", "shell=True" not in source and "tmux" not in source and "os.system" not in source)


# The hook and the host in one file: the session lock is this session's, and the host is started through this file too.
HOSTED = r'''
import os, sys
sys.path.insert(0, os.environ["TEST_SCRIPTS"])
import fc_autoarm, fc_session_lock, fc_supervision_host, fb_common
fc_session_lock.fm_session_lock_owned_by_self = lambda state: True
fc_supervision_host.SLOW_LOOK = 0.3
if sys.argv[1] == "park":
    if os.path.exists(os.path.join(fb_common.home(), "host-breaks")):
        sys.exit(2)
    sys.exit(fb_common.run_main(lambda argv=None: fc_supervision_host.main(sys.argv[1:])))
real = fc_autoarm.Target.host_command
fc_autoarm.Target.host_command = lambda self, takeover, seconds: [sys.executable, os.path.abspath(__file__)] + real(self, takeover, seconds)[2:]
sys.exit(fc_autoarm.main())
'''


def host_part(tmp):
    print("-- the supervision host in the place of the watcher")
    from test_fc_supervision_host import STUB
    from fc_supervision_engine_lib import fm_supervision_host_main_key
    import fb_wake
    config = os.path.join(tmp, "hosted")
    home = os.path.join(config, "firstboat")
    write(os.path.join(config, "sessions", "1.json"), json.dumps({"sessionId": "s-mate", "name": "mate"}))
    write(os.path.join(tmp, "hosted.py"), HOSTED)
    write(os.path.join(tmp, "stub.py"), STUB)
    write(os.path.join(home, ".lock"), "%d\n" % os.getpid())
    write(os.path.join(home, "stub-mode"), "captain")
    write(os.path.join(home, ".host-mirror.jsonl"), json.dumps({"seq": 1, "epoch": 1, "key": fm_supervision_host_main_key(home), "id": "1", "tag": "captain", "text": "go on"}) + "\n")
    env = {"TEST_HOOK": os.path.join(tmp, "hosted.py"), "TEST_SCRIPTS": HERE, "STUB_SCRIPTS": HERE, "FM_SUPERVISION_ENGINE_CLAUDE_BIN": os.path.join(tmp, "stub.py")}

    def record(repo):
        return fc_autoarm.fc_watch_guard.read_json(os.path.join(repo, ".firstclaude", ".supervision-host")) or {}

    def note(repo, name="n-1"):
        fb_wake.append(os.path.join(repo, ".firstclaude"), "note", name, json.dumps({"id": name, "text": "hello"}))

    def gone(pids, seconds=30):
        until = time.time() + seconds
        while time.time() < until and any(fc_watch.pid_alive(pid) for pid in pids):
            time.sleep(0.1)
        return not any(fc_watch.pid_alive(pid) for pid in pids)

    loud = make_repo(tmp, "hosted loud", [("alpha", "working", "")], True)
    code, out, err = end(begin(config, "crew", event_for(loud), **env))
    check("an event the host does not take wakes the session exactly as without a host", code == 2 and out == "" and len(err.splitlines()) == 2 and "low-memory" in err.splitlines()[0]
          and "supervision-host" not in err, err[:300])
    log = os.path.join(loud, ".firstclaude", ".supervision-host.log")
    check("and it went through the host", os.path.exists(log) and "pass-through" in fb_common.read_text(log))
    write(os.path.join(home, "supervision-host-off"), "")
    loud = make_repo(tmp, "hosted off", [("alpha", "working", "")], True)     # low memory is told once in a project
    log = os.path.join(loud, ".firstclaude", ".supervision-host.log")
    check("supervision-host-off: the plain watcher", end(begin(config, "crew", event_for(loud), **env))[0] == 2 and not os.path.exists(log))
    os.remove(os.path.join(home, "supervision-host-off"))
    write(os.path.join(home, "host-breaks"), "")
    loud = make_repo(tmp, "hosted broken", [("alpha", "working", "")], True)
    code, _, err = end(begin(config, "crew", event_for(loud), **env))
    check("a host that does not start: the plain watcher brings the event", code == 2 and "low-memory" in err and "does not run" not in err, err[:300])
    os.remove(os.path.join(home, "host-breaks"))
    silent("the host's own session has no watcher", end(begin(config, "crew", event_for(loud), FM_SUPERVISION_ACTOR="branch", **env)))

    mate = os.path.join(tmp, "hosted-mate")
    write(os.path.join(mate, ".fc-secondmate-home"), "ios\n")
    write(os.path.join(config, "sessions", "3.json"), json.dumps({"sessionId": "s-ios", "name": "fc-ios"}))
    hook = begin(config, "crew", event_for(mate, session="s-ios"), **env)
    until, lock = time.time() + 20, os.path.join(mate, ".firstclaude", "home-watch.lock")
    while time.time() < until and hook.poll() is None and not os.path.exists(lock):
        time.sleep(0.05)
    fb_wake.append(os.path.join(mate, ".firstclaude"), "note", "n-0", "new work")
    code, _, err = end(hook)
    check("a home keeps its plain watcher, for the host knows the boats and the projects only", code == 2 and " event note" in err and "secondmates.md" in err, str((code, err))[:300])

    calm = make_repo(tmp, "hosted calm", [("alpha", "working", "")], False)
    hook = begin(config, "crew", event_for(calm), **env)
    pid = lock_pid(calm)
    note(calm)
    code, out, err = end(hook)
    check("a captain outcome of the host wakes the session, and says where to look", code == 2 and "supervision host needs you" in err and "supervision-host: branch-outcome:" in err and "--actor captain" in err, err[:400])
    check("no watcher is left and the claim is closed", gone([pid]) and claim_of(calm).get("open") is False)

    write(os.path.join(home, "stub-mode"), "slow")
    hook = begin(config, "crew", event_for(calm), **env)
    lock_pid(calm, other=pid)
    note(calm, "n-2")
    until = time.time() + 30
    while time.time() < until and not record(calm).get("engine"):
        time.sleep(0.05)
    left = record(calm)
    os.kill(left["host"][0], signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
    code, _, err = end(hook)
    check("a host killed in the middle of a turn: its engine and its watchers are ended", left.get("engine") and gone([left["engine"][0]] + [row[0] for row in left["watchers"]]), str(left))
    check("and the plain watcher tells the note it had in hand", code == 2 and " event note" in err and "n-2" in err and "supervision-host" not in err, err[:400])
    seqs = [row["seq"] for row in fb_wake.drain(os.path.join(calm, ".firstclaude"), "captain")["rows"]]
    fb_wake.ack(os.path.join(calm, ".firstclaude"), "captain", seqs)

    hook = begin(config, "crew", event_for(calm), **env)
    newest = lock_pid(calm)
    host = record(calm)["host"][0]
    if os.name != "nt":
        hook.kill()
        hook.wait()
        check("a hook killed outright: its host notices and ends with its watcher", gone([host, newest]), str((host, newest)))
    finish(hook)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        write(os.path.join(config, "sessions", "1.json"), json.dumps({"sessionId": "s-mate", "name": "mate"}))
        write(os.path.join(config, "sessions", "2.json"), json.dumps({"sessionId": "s-one", "name": "one"}))
        try:
            crew_part(tmp, config)
            boats_part(tmp, config)
            home_part(tmp, config)
            judged(tmp)
            host_part(tmp)
            code, _, err = end(begin(config, "both", {}))
            check("a wrong argument never ends with 2, which would wake the session", code == 1 and "usage" in err)
        finally:
            for proc in STARTED:
                if proc.poll() is None:
                    proc.kill()
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
