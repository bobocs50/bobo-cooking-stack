#!/usr/bin/env python3
"""test_fc_watch_guard.py - offline checks for fc_watch_guard.py. Run: python test_fc_watch_guard.py

Runs the guard as Claude Code would: as its own process, the hook's JSON on stdin,
against throwaway folders. Starts no Claude session, no terminal and no watcher;
the one extra process is a Python child that exits at once, to get a dead pid.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fc_watch_guard.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def crew_text(rows, first_mate="mate"):
    """crew.md in the full shape of SKILL.md step 1.7: Crew, Tasks, Backlog, History."""
    lines = ["# Crew", "", "First mate: %s [aa11]" % first_mate, "", "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|",
             "| one | bb22 | s-one | user | 2026-01-01 10:00 | 0 |", "", "Launch up to 0", "", "# Tasks", "",
             "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    for slug, state, pr in rows:
        lines.append("| %s | ship | one | ../repo-fc-%s | fc/%s | %s | 2026-01-01 10:00 | %s |" % (slug, slug, slug, state, pr))
    lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "| later | ship | user | - |", "", "# History", "", "## alpha", "- 2026-01-01 10:01 sent to one", ""]
    return "\n".join(lines)


def make_repo(tmp, name, rows, first_mate="mate"):
    repo = os.path.join(tmp, name)
    write(os.path.join(repo, ".firstclaude", "crew.md"), crew_text(rows, first_mate))
    return repo


def write_lock(repo, pid, interval=30, age=0):
    path = os.path.join(repo, ".firstclaude", "watch.lock")
    write(path, json.dumps({"pid": pid, "started": "2026-01-01 10:00:00", "interval": interval}))
    if age:
        old = time.time() - age
        os.utime(path, (old, old))
    return path


def dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def run(config, event, args=(), raw=None, cwd=None):
    env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
    data = raw if raw is not None else json.dumps(event).encode("utf-8")
    started = time.perf_counter()
    proc = subprocess.run([sys.executable, SCRIPT] + list(args), input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd or tempfile.gettempdir())
    elapsed = time.perf_counter() - started
    return proc.returncode, proc.stdout.decode("utf-8").strip(), proc.stderr.decode("utf-8").strip(), elapsed


def event_for(repo, session="s-mate", **extra):
    event = {"session_id": session, "transcript_path": "x.jsonl", "cwd": repo, "permission_mode": "default", "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": "done"}
    event.update(extra)
    return event


def silent(label, result):
    code, out, err, _ = result
    check(label, code == 0 and out == "" and err == "", "exit %d out %r err %r" % (code, out[:60], err[:60]))


def asks(label, result, slugs):
    code, out, err, _ = result
    try:
        data = json.loads(out)
    except ValueError:
        data = {}
    ok = code == 0 and err == "" and len(out.splitlines()) == 1 and sorted(data) == ["decision", "reason"] and data["decision"] == "block" and all(s in data["reason"] for s in slugs)
    check(label, ok, "exit %d out %r" % (code, out[:90]))
    return data.get("reason", "")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        write(os.path.join(config, "sessions", "1.json"), json.dumps({"sessionId": "s-mate", "name": "mate", "pid": 1}))
        write(os.path.join(config, "sessions", "2.json"), json.dumps({"sessionId": "s-one", "name": "one", "pid": 2}))
        write(os.path.join(config, "sessions", "3.json"), "{ not json")
        write(os.path.join(config, "sessions", "4.json"), json.dumps({"sessionId": "s-noname"}))

        print("-- asks")
        repo = make_repo(tmp, "open", [("alpha", "working", ""), ("beta", "sent", ""), ("gamma", "landed", "")])
        reason = asks("open tasks and no lock: blocks the stop with a reason naming them", run(config, event_for(repo)), ["alpha", "beta"])
        check("the reason names the watcher command with this repo and not the landed task", "fc_watch.py" in reason and repo in reason and "gamma" not in reason and "run_in_background" in reason, reason[:120])
        write_lock(repo, dead_pid())
        asks("a stale lock with a dead pid: asks", run(config, event_for(repo)), ["alpha"])
        write_lock(repo, os.getpid(), age=600)
        asks("a lock not touched for ten minutes, though its pid lives: asks", run(config, event_for(repo)), ["alpha"])
        write(os.path.join(repo, ".firstclaude", "watch.lock"), "{ half written")
        asks("a lock that is not JSON: asks", run(config, event_for(repo)), ["alpha"])
        os.remove(os.path.join(repo, ".firstclaude", "watch.lock"))
        sub = os.path.join(repo, "src", "deep")
        os.makedirs(sub)
        asks("the session sits in a folder below the repo root: asks", run(config, event_for(sub)), ["alpha"])
        asks("--repo names the repo when cwd is elsewhere", run(config, event_for(tmp), args=["--repo", repo]), ["alpha"])
        pr = make_repo(tmp, "pr", [("delta", "reported", "https://example.invalid/pull/7"), ("eps", "reported", "")])
        reason = asks("a reported row with a pull request URL counts as open", run(config, event_for(pr)), ["delta"])
        check("a reported row without a URL does not", "eps" not in reason, reason[:80])

        print("-- silent")
        write_lock(repo, os.getpid())
        silent("a live lock: silent", run(config, event_for(repo)))
        write_lock(repo, os.getpid(), interval=600, age=600)
        silent("a lock ten minutes old is live for a watcher with a ten-minute interval", run(config, event_for(repo)))
        os.remove(os.path.join(repo, ".firstclaude", "watch.lock"))
        silent("already asked this turn (stop_hook_active true): silent, no loop", run(config, event_for(repo, stop_hook_active=True)))
        silent("a crewmate's session in the same repo: silent", run(config, event_for(repo, session="s-one")))
        silent("a session with no recorded name: silent", run(config, event_for(repo, session="s-noname")))
        silent("a session id nobody recorded: silent", run(config, event_for(repo, session="s-unknown")))
        silent("no session id in the input: silent", run(config, {"cwd": repo, "hook_event_name": "Stop"}))
        silent("a subagent's stop (agent_id set): silent", run(config, event_for(repo, agent_id="a1", agent_type="Explore")))
        silent("another event than Stop: silent", run(config, event_for(repo, hook_event_name="SubagentStop")))
        silent("no .firstclaude in or above the folder: silent", run(config, event_for(tmp)))
        closed = make_repo(tmp, "closed", [("alpha", "landed", ""), ("beta", "reported", ""), ("gamma", "dropped", "")])
        silent("no open task: silent", run(config, event_for(closed)))
        empty = make_repo(tmp, "empty", [])
        silent("an empty Tasks table: silent", run(config, event_for(empty)))
        other = make_repo(tmp, "other", [("alpha", "working", "")], first_mate="someone-else")
        silent("crew.md names another first mate: silent", run(config, event_for(other)))

        print("-- broken input never fails the session")
        broken = os.path.join(tmp, "broken")
        write(os.path.join(broken, ".firstclaude", "crew.md"), "# Crew\n\nFirst mate: mate [aa11]\n\nno tables here\n")
        silent("crew.md without a Tasks table: silent", run(config, event_for(broken)))
        with open(os.path.join(broken, ".firstclaude", "crew.md"), "wb") as fh:
            fh.write(b"\xff\xfe\x00 not text \xff")
        silent("crew.md that is not text: silent", run(config, event_for(broken)))
        nomate = os.path.join(tmp, "nomate")
        write(os.path.join(nomate, ".firstclaude", "crew.md"), crew_text([("alpha", "working", "")]).replace("First mate: mate [aa11]", ""))
        silent("crew.md without a First mate: line: silent", run(config, event_for(nomate)))
        lookalike = os.path.join(tmp, "lookalike")
        write(os.path.join(lookalike, ".firstclaude", "crew.md"),
              crew_text([("alpha", "working", "")]).replace("First mate: mate [aa11]", "") + "\nFirst mate: mate\n")
        silent("a First mate: look-alike under History blocks nobody", run(config, event_for(lookalike)))
        refused = os.path.join(tmp, "refused")
        write(os.path.join(refused, ".firstclaude", "crew.md"), crew_text([("fix date", "working", "")]))
        code, out, err, _ = run(config, event_for(refused))
        message = json.loads(out or "{}")
        check("fixes-review #4: a working row whose slug the watcher refuses: no block, one systemMessage naming the slug",
              code == 0 and "decision" not in message and "fix date" in message.get("systemMessage", ""), out)
        both = os.path.join(tmp, "both")
        write(os.path.join(both, ".firstclaude", "crew.md"), crew_text([("fix date", "working", ""), ("alpha", "working", "")]))
        code, out, err, _ = run(config, event_for(both))
        message = json.loads(out or "{}")
        check("fixes-review #4: a refused row beside a good one: still no block (the watcher would exit 4 at once)",
              code == 0 and "decision" not in message and "fix date" in message.get("systemMessage", ""), out)
        silent("stdin that is not JSON: silent", run(config, None, raw=b"not json at all"))
        silent("empty stdin: silent", run(config, None, raw=b""))
        silent("stdin that is a JSON list: silent", run(config, None, raw=b"[1, 2]"))
        silent("a cwd that is not a string: silent", run(config, event_for(repo, cwd=5), cwd=tmp))
        silent("a config folder that does not exist: silent", run(os.path.join(tmp, "nowhere"), event_for(repo)))
        code, out, _, _ = run(config, None, args=["--help"], raw=b"")
        check("--help prints the description and exits 0", code == 0 and "Stop hook" in out)

        print("-- cost")
        times = sorted(run(config, event_for(repo))[3] for _ in range(5))
        base = sorted(_bare() for _ in range(5))
        print("      whole process, median of 5: %.0f ms; an empty Python start: %.0f ms; the guard's own work: about %.0f ms" % (times[2] * 1000, base[2] * 1000, (times[2] - base[2]) * 1000))
        check("the guard's own work on top of starting Python stays under 100 ms", times[2] - base[2] < 0.1, "%.0f ms" % ((times[2] - base[2]) * 1000))
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        check("the guard starts no process and calls no git", "subprocess" not in source and "os.system" not in source and "Popen" not in source)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


def _bare():
    started = time.perf_counter()
    subprocess.run([sys.executable, "-c", "pass"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return time.perf_counter() - started


if __name__ == "__main__":
    sys.exit(main())
