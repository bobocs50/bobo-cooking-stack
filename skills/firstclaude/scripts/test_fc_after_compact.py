#!/usr/bin/env python3
"""test_fc_after_compact.py - checks the after-compaction reminder on a throwaway home and repo.

Run: python test_fc_after_compact.py
Offline, no model call, no Claude session. Builds a temporary home folder with a
fake session file and a fake pointer, and a fake repo with a crew.md, feeds the
hook JSON on stdin, prints what it checked and exits non-zero on any failure.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "fc_after_compact.py")
FAILS = []

CREW = """# Crew

First mate: mate-1 [abc123]

| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |
|---|---|---|---|---|---|
| crew-a | def456 | sid-a | user | 2026-12-08 10:00 | 0 |

# Tasks

| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |
|---|---|---|---|---|---|---|---|
| fix-date | ship | crew-a | ../demo-fc-fix-date | fc/fix-date | %s | 2026-12-08 10:05 | |

# History

## fix-date
- 2026-12-08 10:05 sent to crew-a
"""


def check(label, ok, detail=""):
    print("%s  %s%s" % ("ok  " if ok else "FAIL", label, ("  [" + str(detail) + "]") if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def run(home, stdin):
    env = dict(os.environ, HOME=home, USERPROFILE=home)
    env.pop("HOMEDRIVE", None)
    env.pop("CLAUDE_CONFIG_DIR", None)
    env.pop("HOMEPATH", None)
    proc = subprocess.run(
        [sys.executable, HOOK], input=stdin.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env
    )
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")


def setup(root, state="working"):
    home = os.path.join(root, "home")
    repo = os.path.join(root, "repo")
    worktree = os.path.join(root, "demo-fc-fix-date")
    brief = os.path.join(repo, ".firstclaude", "briefs", "fix-date.md")
    os.makedirs(worktree, exist_ok=True)
    write(brief, "# fix-date\n")
    write(os.path.join(repo, ".firstclaude", "crew.md"), CREW % state)
    write(
        os.path.join(home, ".claude", "sessions", "4242.json"),
        json.dumps({"sessionId": "sid-a", "name": "crew-a", "pid": 4242}),
    )
    write(os.path.join(home, ".claude", "sessions", "4343.json"), json.dumps({"sessionId": "sid-b", "name": "other"}))
    pointer = {
        "repo": repo,
        "slug": "fix-date",
        "brief": brief,
        "worktree": worktree,
        "first_mate": "mate-old",
        "time": "2026-12-08 10:05",
    }
    write(os.path.join(home, ".claude", "firstclaude", "crew", "crew-a.json"), json.dumps(pointer))
    return home, repo, worktree, brief


def event(**extra):
    data = {"session_id": "sid-a", "hook_event_name": "SessionStart", "source": "compact", "cwd": "/somewhere/else"}
    data.update(extra)
    return json.dumps(data)


def main():
    root = tempfile.mkdtemp(prefix="fc-after-compact-")
    try:
        home, repo, worktree, brief = setup(root)

        code, out, err = run(home, event())
        check("open task: exit 0", code == 0, err)
        check("open task: names the brief to read again", ("read this brief again from the top: " + brief).lower() in out.lower(), out)
        check("open task: git commands name the worktree with git -C", ('git -C "%s" status' % worktree) in out and ('git -C "%s" log' % worktree) in out, out)
        check("open task: names crewmate, first mate and task", "crew-a" in out and "mate-1" in out and "fix-date" in out, out)
        check("the first mate comes from crew.md now, not from the pointer (a restarted first mate)", "mate-old" not in out, out)
        write(os.path.join(repo, ".firstclaude", "crew.md"), (CREW % "working").replace("First mate: mate-1 [abc123]", "First mate: mate-2"))
        code, out, _ = run(home, event())
        check("a renamed first mate in crew.md is the one named", "mate-2" in out and "mate-1" not in out, out)
        write(os.path.join(repo, ".firstclaude", "crew.md"), (CREW % "working").replace("First mate: mate-1 [abc123]\n", ""))
        code, out, _ = run(home, event())
        check("no First mate line: says 'the first mate', still prints the brief", "the first mate" in out and brief in out, out)
        write(os.path.join(repo, ".firstclaude", "crew.md"), CREW % "working")

        code, out, _ = run(home, event(session_id="unknown", session_title="crew-a"))
        check("name taken from session_title when the session file has none", "fix-date" in out and code == 0, out)

        code, out, _ = run(home, event(source="startup"))
        check("another source (startup): nothing", code == 0 and out == "", out)

        code, out, _ = run(home, event(session_id="sid-b"))
        check("session without a pointer: nothing", code == 0 and out == "", out)

        code, out, _ = run(home, event(session_id="nobody"))
        check("no matching session: nothing", code == 0 and out == "", out)

        for state in ("landed", "reported", "dropped", "taken back"):
            write(os.path.join(repo, ".firstclaude", "crew.md"), CREW % state)
            code, out, _ = run(home, event())
            check("task %s: nothing" % state, code == 0 and out == "", out)
        write(os.path.join(repo, ".firstclaude", "crew.md"), CREW % "sent")
        code, out, _ = run(home, event())
        check("task sent: reminder printed", code == 0 and brief in out, out)

        os.remove(brief)
        code, out, _ = run(home, event())
        check("brief missing: nothing", code == 0 and out == "", out)
        write(brief, "# fix-date\n")

        pointer = os.path.join(home, ".claude", "firstclaude", "crew", "crew-a.json")
        os.rename(pointer, pointer + ".bak")
        code, out, _ = run(home, event())
        check("no pointer file: nothing", code == 0 and out == "", out)
        os.rename(pointer + ".bak", pointer)

        good = open(pointer, encoding="utf-8").read()
        write(pointer, "{not json")
        code, out, err = run(home, event())
        check("damaged pointer JSON: nothing, exit 0, no traceback", code == 0 and out == "" and "Traceback" not in err, out + err)
        write(pointer, good)

        session = os.path.join(home, ".claude", "sessions", "4242.json")
        write(session, "{broken")
        code, out, err = run(home, event())
        check("damaged session file: nothing, exit 0, no traceback", code == 0 and out == "" and "Traceback" not in err, out + err)
        write(session, json.dumps({"sessionId": "sid-a", "name": "crew-a"}))

        write(os.path.join(repo, ".firstclaude", "crew.md"), "\x00garbage | |\n")
        code, out, err = run(home, event())
        check("damaged crew.md: nothing, exit 0", code == 0 and out == "" and "Traceback" not in err, out + err)
        write(os.path.join(repo, ".firstclaude", "crew.md"), CREW % "working")

        code, out, err = run(home, "{oops")
        check("damaged stdin JSON: nothing, exit 0", code == 0 and out == "" and "Traceback" not in err, out + err)

        code, out, err = run(home, "")
        check("empty stdin: nothing, exit 0", code == 0 and out == "" and "Traceback" not in err, out + err)

        code, out, _ = run(home, "[1, 2]")
        check("stdin not an object: nothing, exit 0", code == 0 and out == "", out)

        code, out, _ = run(home, event(session_id="x", session_title="../crew-a"))
        check("a session title with a path in it is not used as a file name", code == 0 and out == "", out)

        code, out, _ = run(home, event())
        check("back to an open task: reminder printed again", brief in out, out)

        sys.path.insert(0, HERE)
        from fc_crew_fixture import full_crew

        write(os.path.join(repo, ".firstclaude", "crew.md"), full_crew())
        code, out, _ = run(home, event())
        check("full step 1.7 shape (Backlog and History after Tasks): reminder printed, first mate named", brief in out and "mate-1" in out, out)
        later = "# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n| fix-date | ship | crew-a | - | - | working | 2026-12-08 11:00 | |\n"
        rows = [("other", "ship", "crew-b", "-", "-", "working", "2026-12-08 10:05", "")]
        write(os.path.join(repo, ".firstclaude", "crew.md"), full_crew(task_rows=rows) + later)
        code, out, _ = run(home, event())
        check("a task only in a second Tasks table later in the file: nothing (the first table wins)", code == 0 and out == "", out)

        # review 2, finding 7: UTF-8 whatever the console code page
        plain_env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "CLAUDE_CONFIG_DIR", "HOMEDRIVE", "HOMEPATH")}
        cp_root = os.path.join(root, "\u0141ukasz")
        os.makedirs(cp_root)
        home2, repo2, worktree2, brief2 = setup(cp_root)
        env = dict(plain_env, HOME=home2, USERPROFILE=home2)
        data = json.dumps({"session_id": "sid-a", "hook_event_name": "SessionStart", "source": "compact", "cwd": cp_root}, ensure_ascii=False)
        proc = subprocess.run([sys.executable, HOOK], input=data.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        out = proc.stdout.decode("utf-8", "replace")
        check("#7: a brief and worktree under a folder outside cp1252 are still printed, in UTF-8",
              proc.returncode == 0 and ("read this brief again from the top: " + brief2).lower() in out.lower(), ascii(out[:160]))
        crew_file = os.path.join(repo2, ".firstclaude", "crew.md")
        with open(crew_file, "rb") as fh:
            body = fh.read()
        with open(crew_file, "wb") as fh:
            fh.write(b"\xef\xbb\xbf" + body)
        proc = subprocess.run([sys.executable, HOOK], input=data.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        out = proc.stdout.decode("utf-8", "replace")
        check("BOM: a crew.md opening with a BOM still gives the reminder with its first mate",
              proc.returncode == 0 and "mate-1" in out, ascii(out[:160]))

        # round 3: the Crewmate cell, the First mate head, a backtick in a path, the session name
        r3 = os.path.join(root, "r3")
        os.makedirs(r3)
        home3, repo3, worktree3, brief3 = setup(r3)
        crew3 = os.path.join(repo3, ".firstclaude", "crew.md")
        write(crew3, (CREW % "working").replace("| fix-date | ship | crew-a |", "| fix-date | ship | crew-b |"))
        code, out, _ = run(home3, event())
        check("a task reassigned to another crewmate: nothing, never the other crewmate's brief", code == 0 and out == "", out)
        write(crew3, (CREW % "working").replace("| fix-date | ship | crew-a |", "| fix-date | ship | `crew-a` |"))
        code, out, _ = run(home3, event())
        check("a Crewmate cell in backticks still names this crewmate", code == 0 and "fix-date" in out, out)
        write(crew3, (CREW % "working").replace("First mate: mate-1 [abc123]\n", "") + "\nFirst mate: mate-9\n")
        code, out, _ = run(home3, event())
        check("a First mate look-alike under History is never named as the first mate", code == 0 and "fix-date" in out and "mate-9" not in out, out)
        write(crew3, CREW % "working")
        write(os.path.join(home3, ".claude", "firstclaude", "crew", "crew-b.json"), json.dumps(
            {"repo": repo3, "slug": "fix-date", "brief": brief3, "worktree": worktree3, "first_mate": "mate-1", "time": "2026-12-08 10:05"}))
        code, out, _ = run(home3, event(session_title="crew-b"))
        check("the name from sessions/*.json wins over session_title, as in the status line and the guard",
              code == 0 and "crewmate crew-a of" in out, out)
        tick = os.path.join(r3, "wt`x")
        os.makedirs(tick)
        pointer = json.loads(open(os.path.join(home3, ".claude", "firstclaude", "crew", "crew-a.json"), encoding="utf-8").read())
        pointer["worktree"] = tick
        write(os.path.join(home3, ".claude", "firstclaude", "crew", "crew-a.json"), json.dumps(pointer))
        code, out, _ = run(home3, event())
        check("a backtick in the worktree path: the git command sits in a longer code span", code == 0 and ('``git -C "%s" status --short``' % tick) in out, out)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    if FAILS:
        print("\n%d failed: %s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
