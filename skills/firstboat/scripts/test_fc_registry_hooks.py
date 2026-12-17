#!/usr/bin/env python3
"""test_fc_registry_hooks.py - the watcher guard and the start-up digest for a first mate
that sits outside every repo. Run: python test_fc_registry_hooks.py

Two made-up project folders, a registry and a sessions folder under a temp
CLAUDE_CONFIG_DIR, and a "home" folder that is no repo. Both scripts are run as
Claude Code runs them: their own process, the hook's JSON on stdin. The real
~/.claude is never read. No git, no Claude session, no watcher is started.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "fc_watch_guard.py")
DIGEST = os.path.join(HERE, "fc_digest.py")
PROJECTS = os.path.join(HERE, "fc_projects.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def make_project(root, name, first_mate, rows):
    path = os.path.join(root, name)
    os.makedirs(os.path.join(path, ".git"))
    if rows is not None:
        stamp = time.strftime("%Y-%m-%d %H:%M")
        lines = ["# Crew", "", "First mate: %s [aa11]" % first_mate, "", "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|",
                 "| one | bb22 | s-one | user | %s | 0 |" % stamp, "", "Launch up to 0", "", "# Tasks", "",
                 "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
        lines += ["| %s | ship | one | ../%s-fc-%s | fc/%s | %s | %s | |" % (slug, name, slug, slug, state, stamp) for slug, state in rows]
        lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "| later | ship | user | - |", "", "# History", ""]
        write(os.path.join(path, ".firstclaude", "crew.md"), "\n".join(lines))
    return path


def lock(project, pid):
    write(os.path.join(project, ".firstclaude", "watch.lock"), json.dumps({"pid": pid, "started": "2026-01-01 10:00:00", "interval": 30}))


def unlock(project):
    path = os.path.join(project, ".firstclaude", "watch.lock")
    if os.path.exists(path):
        os.remove(path)


def run(script, config, event, cwd):
    env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
    proc = subprocess.run([sys.executable, script], input=json.dumps(event).encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd)
    return proc.returncode, proc.stdout.decode("utf-8").strip(), proc.stderr.decode("utf-8").strip()


def stop_event(cwd, session="s-mate", **extra):
    event = {"session_id": session, "cwd": cwd, "hook_event_name": "Stop", "stop_hook_active": False}
    event.update(extra)
    return event


def start_event(cwd, session="s-mate"):
    return {"session_id": session, "cwd": cwd, "hook_event_name": "SessionStart", "source": "startup"}


def reason(result):
    code, out, err = result
    if code != 0 or err or not out:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    return data.get("reason") if data.get("decision") == "block" else None


def silent(label, result):
    code, out, err = result
    check(label, code == 0 and out == "" and err == "", "exit %d out %r err %r" % (code, out[:80], err[:80]))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        home = os.path.join(tmp, "mate home")
        os.makedirs(home)
        work = os.path.join(tmp, "work")
        write(os.path.join(config, "sessions", "1.json"), json.dumps({"sessionId": "s-mate", "name": "mate"}))
        write(os.path.join(config, "sessions", "2.json"), json.dumps({"sessionId": "s-one", "name": "one"}))
        tally = make_project(work, "tally", "mate", [("flag", "working"), ("old", "landed")])
        shop = make_project(work, "shop", "mate", [("cart", "sent"), ("pay", "working")])
        other = make_project(work, "other", "someone-else", [("theirs", "working")])
        bare = make_project(work, "bare", "mate", None)
        closed = make_project(work, "closed", "mate", [("done", "landed")])
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
        for path, name in ((tally, "tally"), (shop, "shop"), (other, "other"), (bare, "bare"), (closed, "closed")):
            proc = subprocess.run([sys.executable, PROJECTS, "add", "--path", path, "--name", name], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
            if proc.returncode != 0:
                raise RuntimeError("could not register %s: %s" % (name, proc.stdout))
        gone = os.path.join(work, "gone")
        with open(os.path.join(config, "firstclaude", "projects.md"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write("- gone `%s` - a folder that was deleted\n" % gone.replace("\\", "/"))

        print("-- the watcher guard, first mate outside every repo")
        text = reason(run(GUARD, config, stop_event(home), home))
        check("open tasks in two registered projects and no watcher: one block naming both", text is not None and "flag" in text and "cart" in text and "pay" in text and "3 task(s)" in text, str(text)[:160])
        check("it gives one watcher command per repo, each with its --repo", text is not None and text.count("fc_watch.py") == 2 and '--repo "%s"' % os.path.normpath(tally) in text and '--repo "%s"' % os.path.normpath(shop) in text, str(text)[-260:])
        check("a project of another first mate, one without a crew, one with nothing open and a deleted folder are left out", text is not None and "theirs" not in text and "other" not in text.replace("another", "") and "bare" not in text and "closed" not in text and "gone" not in text)
        lock(tally, os.getpid())
        text = reason(run(GUARD, config, stop_event(home), home))
        check("a live watcher in one project: only the other one is named", text is not None and "flag" not in text and "cart" in text and text.count("fc_watch.py") == 1, str(text)[:160])
        lock(shop, os.getpid())
        silent("live watchers in both: silent", run(GUARD, config, stop_event(home), home))
        unlock(tally)
        unlock(shop)
        silent("already asked this turn: silent", run(GUARD, config, stop_event(home, stop_hook_active=True), home))
        silent("a crewmate's session outside every repo: silent", run(GUARD, config, stop_event(home, session="s-one"), home))
        silent("a session nobody recorded: silent", run(GUARD, config, stop_event(home, session="s-x"), home))
        text = reason(run(GUARD, config, stop_event(tally), tally))
        check("a first mate sitting inside one repo is asked about that repo only", text is not None and "flag" in text and "cart" not in text and text.count("fc_watch.py") == 1, str(text)[:160])
        empty = os.path.join(tmp, "empty config")
        write(os.path.join(empty, "sessions", "1.json"), json.dumps({"sessionId": "s-mate", "name": "mate"}))
        silent("no registry file: silent", run(GUARD, empty, stop_event(home), home))
        write(os.path.join(empty, "firstclaude", "projects.md"), "\xff not a registry \x00 at all\n- broken\n")
        silent("a registry with no usable line: silent", run(GUARD, empty, stop_event(home), home))

        print("-- the start-up digest, first mate outside every repo")
        code, out, err = run(DIGEST, config, start_event(home), home)
        check("one digest with a part per project this session is first mate of", code == 0 and err == "" and "Project tally" in out and "Project shop" in out and "Project closed" in out, out[:200])
        check("its first line names the first mate and the projects, and tells it to name the project and pass --repo", out.splitlines()[0].startswith("firstclaude: you are the first mate mate for 3 registered project(s): tally, shop, closed") and "--repo" in out.splitlines()[0], out.splitlines()[0] if out else "")
        check("each part lists that project's open tasks", "- flag (ship, one): working" in out and "- cart (ship, one): sent" in out and "- pay (ship, one): working" in out and "- old" not in out, out[:400])
        check("a project of another first mate is not in it; one without a crew is listed as such, a deleted folder as missing", "theirs" not in out and "Project other" not in out and "Registered without a crew yet: bare." in out and "Registered but missing (the folder is gone): gone." in out, out[-200:])
        silent("a session that is no project's first mate gets nothing", run(DIGEST, config, start_event(home, session="s-one"), home))
        code, out, err = run(DIGEST, config, dict(start_event(home), source="fork"), home)
        check("a forked session with the first mate's name, outside every repo: the digest, with the fork line second", code == 0 and "Project tally" in out and out.splitlines()[1].startswith("This session is a fork of another one"), out[:260])
        silent("a forked session that is no first mate: nothing", run(DIGEST, config, dict(start_event(home, session="s-one"), source="fork"), home))
        silent("no registry: nothing", run(DIGEST, empty, start_event(home), home))
        code, out, err = run(DIGEST, config, start_event(tally), tally)
        check("inside a repo the digest is that repo's own, as before", code == 0 and out.startswith("firstclaude digest: you are the first mate mate of the crew in") and "flag" in out and "cart" not in out and "Project " not in out, out[:120])

        print("-- the other scripts, run from outside the repo with --repo")
        write(os.path.join(tally, ".firstclaude", "pids", "flag.json"), json.dumps({"ended": "2026-01-01 10:00:00", "worktree": "W-tally"}))

        def call(*args):
            proc = subprocess.run([sys.executable] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
            return proc.returncode, proc.stdout.decode("utf-8", "replace").strip()

        code, out = call(os.path.join(HERE, "fc_launch.py"), "status", "--slug", "flag", "--repo", tally)
        check("fc_launch.py status --repo reads that repo's record", code == 0 and json.loads(out).get("worktree") == "W-tally" and json.loads(out).get("state") == "gone", out[:120])
        code, out = call(os.path.join(HERE, "fc_launch.py"), "status", "--slug", "flag")
        check("without --repo, from the first mate's own folder, there is no record (exit 5)", code == 5, out[:120])
        code, out = call(os.path.join(HERE, "fc_launch.py"), "status", "--slug", "flag", "--repo", shop)
        check("and --repo of another project does not see it (exit 5)", code == 5, out[:120])
        code, out = call(PROJECTS, "path", "tally")
        check("fc_projects.py path gives the folder to pass as --repo", code == 0 and os.path.normpath(out) == os.path.normpath(tally), out)
        code, out = call(os.path.join(HERE, "fc_watch.py"), "--once", "--repo", tally)
        check("fc_watch.py --once --repo samples that repo's open task", code == 0 and "flag" in out and "cart" not in out, out[:160])
        code, out = call(os.path.join(HERE, "fc_fill.py"), "--repo", shop)
        check("fc_fill.py --repo lists that repo's crew", "one" in out, "exit %d %s" % (code, out[:120]))
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
