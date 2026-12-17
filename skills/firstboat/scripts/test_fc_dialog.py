#!/usr/bin/env python3
"""test_fc_dialog.py - checks the dialog marker hook on a throwaway home and repo.

Run: python test_fc_dialog.py
Offline, no model call, no Claude session. Builds a temporary home folder with a
fake session file and a fake pointer, and a fake repo with a crew.md, feeds
Notification hook JSON on stdin, prints what it checked and exits non-zero on any
failure. The real ~/.claude is never read or written.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "fc_dialog.py")
FAILS = []

CREW = """# Crew

First mate: mate-1 [abc123]

| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |
|---|---|---|---|---|---|
| crew-a | def456 | sid-a | user | 2026-12-08 10:00 | 0 |

# Tasks

| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |
|---|---|---|---|---|---|---|---|
| fix-date | ship | %s | ../demo-fc-fix-date | fc/fix-date | %s | 2026-12-08 10:05 | |
"""


def check(label, ok, detail: object = ""):
    print(
        "%s  %s%s"
        % (
            "ok  " if ok else "FAIL",
            label,
            ("  [" + str(detail) + "]") if detail and not ok else "",
        )
    )
    if not ok:
        FAILS.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def run(home, stdin):
    env = dict(os.environ, HOME=home, USERPROFILE=home)
    for key in ("HOMEDRIVE", "HOMEPATH", "CLAUDE_CONFIG_DIR"):
        env.pop(key, None)
    data = stdin if isinstance(stdin, bytes) else stdin.encode("utf-8")
    proc = subprocess.run(
        [sys.executable, HOOK],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    return (
        proc.returncode,
        proc.stdout.decode("utf-8", "replace"),
        proc.stderr.decode("utf-8", "replace"),
    )


def setup(root, state="working", crewmate="crew-a", slug="fix-date"):
    home = os.path.join(root, "home")
    repo = os.path.join(root, "repo")
    brief = os.path.join(repo, ".firstclaude", "briefs", "fix-date.md")
    write(brief, "# fix-date\n")
    write(os.path.join(repo, ".firstclaude", "crew.md"), CREW % (crewmate, state))
    write(
        os.path.join(home, ".claude", "sessions", "4242.json"),
        json.dumps({"sessionId": "sid-a", "name": "crew-a", "pid": 4242}),
    )
    write(
        os.path.join(home, ".claude", "sessions", "4343.json"),
        json.dumps({"sessionId": "sid-b", "name": "other"}),
    )
    pointer = {
        "repo": repo,
        "slug": slug,
        "brief": brief,
        "worktree": os.path.join(root, "demo-fc-fix-date"),
    }
    write(
        os.path.join(home, ".claude", "firstclaude", "crew", "crew-a.json"),
        json.dumps(pointer),
    )
    return home, repo


def event(kind="permission_prompt", **extra):
    data = {
        "session_id": "sid-a",
        "transcript_path": "/t/sid-a.jsonl",
        "cwd": "/somewhere/else",
        "hook_event_name": "Notification",
        "message": "Claude needs your permission to use Bash",
        "notification_type": kind,
    }
    data.update(extra)
    return json.dumps(data)


def marker(repo, slug="fix-date"):
    path = os.path.join(repo, ".firstclaude", "dialogs", slug + ".json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def files_under(repo):
    found = []
    for top, _dirs, names in os.walk(os.path.join(repo, ".firstclaude")):
        for name in names:
            found.append(
                os.path.relpath(os.path.join(top, name), repo).replace("\\", "/")
            )
    return sorted(found)


def main():
    root = tempfile.mkdtemp(prefix="fc-dialog-")
    try:
        print("-- a dialog only the user can answer writes the task's marker")
        home, repo = setup(os.path.join(root, "a"))
        before = time.time()
        code, out, err = run(home, event())
        data = marker(repo)
        check(
            "permission_prompt: exit 0, prints nothing",
            code == 0 and out == "",
            (code, out, err),
        )
        check(
            "the marker names task, crewmate, type and message",
            data is not None
            and data.get("slug") == "fix-date"
            and data.get("crewmate") == "crew-a"
            and data.get("type") == "permission_prompt"
            and data.get("message") == "Claude needs your permission to use Bash",
            data,
        )
        check(
            "the marker carries the time it was written and the transcript path",
            data is not None
            and isinstance(data.get("time"), (int, float))
            and data["time"] >= before - 1
            and data.get("transcript_path") == "/t/sid-a.jsonl",
            data,
        )
        check(
            "it writes the marker and nothing else under .firstclaude",
            files_under(repo)
            == [
                ".firstclaude/briefs/fix-date.md",
                ".firstclaude/crew.md",
                ".firstclaude/dialogs/fix-date.json",
            ],
            files_under(repo),
        )
        first = data["time"] if data else 0
        time.sleep(0.05)
        run(home, event("elicitation_dialog", message="Pick one"))
        data = marker(repo)
        check(
            "elicitation_dialog: a later dialog rewrites the marker with a later time",
            data is not None
            and data.get("type") == "elicitation_dialog"
            and data["time"] > first,
            data,
        )
        run(home, event("agent_needs_input", message="A subagent needs input"))
        check(
            "agent_needs_input counts as a dialog",
            (marker(repo) or {}).get("type") == "agent_needs_input",
            marker(repo),
        )

        print("-- what is not a dialog writes nothing")
        for kind in ("idle_prompt", "auth_success", "agent_completed", ""):
            home, repo = setup(os.path.join(root, "kind-" + (kind or "none")))
            code, out, _ = run(home, event(kind))
            check(
                "%s: exit 0, no marker" % (kind or "no type"),
                code == 0 and out == "" and marker(repo) is None,
            )
        home, repo = setup(os.path.join(root, "other-event"))
        code, _, _ = run(home, event(hook_event_name="Stop"))
        check("another hook event: no marker", code == 0 and marker(repo) is None)

        print("-- only an open task of this session")
        for label, kwargs in (
            ("a reported task", {"state": "reported"}),
            ("a row naming another crewmate", {"crewmate": "crew-z"}),
        ):
            home, repo = setup(os.path.join(root, label.replace(" ", "-")), **kwargs)
            code, out, _ = run(home, event())
            check(
                "%s: exit 0, no marker" % label,
                code == 0 and out == "" and marker(repo) is None,
            )
        home, repo = setup(os.path.join(root, "no-pointer"))
        code, _, _ = run(home, event(session_id="sid-b"))
        check(
            "a session without a pointer: no marker", code == 0 and marker(repo) is None
        )
        home, repo = setup(os.path.join(root, "bad-slug"), slug="../escape")
        code, _, _ = run(home, event())
        check(
            "a pointer slug outside the rule: no file written anywhere",
            code == 0
            and files_under(repo)
            == [".firstclaude/briefs/fix-date.md", ".firstclaude/crew.md"]
            and not os.path.exists(os.path.join(repo, ".firstclaude", "escape.json")),
            files_under(repo),
        )

        print("-- bad input never blocks a session")
        home, repo = setup(os.path.join(root, "bad-input"))
        for label, stdin in (
            ("empty stdin", ""),
            ("not JSON", "{oops"),
            ("a JSON list", "[1, 2]"),
            ("cp1252 bytes", b"\xff\xfe{"),
        ):
            code, out, err = run(home, stdin)
            check(
                "%s: exit 0, prints nothing, no marker" % label,
                code == 0 and out == "" and marker(repo) is None,
                (code, out, err),
            )
        long_text = "Darf ich `rm` ausführen? " + "x" * 600
        code, _, _ = run(home, event(message=long_text))
        data = marker(repo) or {}
        check(
            "a long message is cut to 300 characters, non-ASCII kept",
            code == 0
            and len(data.get("message", "")) == 300
            and data["message"].startswith("Darf ich `rm` ausführen?"),
            data.get("message", "")[:40],
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print()
    if FAILS:
        print("%d check(s) failed" % len(FAILS))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
