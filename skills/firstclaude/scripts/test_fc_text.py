#!/usr/bin/env python3
"""test_fc_text.py - every line a writer does not change stays byte for byte. Run: python test_fc_text.py

An ugly file for each table writer: mixed CRLF and LF lines, a form feed, a
U+2028 and a lone carriage return inside lines, trailing blank lines, a missing
final newline. fc_config.py, fc_decisions.py, fc_crew.py and fc_init.py each
change one line or add one through their command line, and the file must be
the old bytes with exactly that change. Then fc_text.py itself, in process.
Made-up files in a temp folder and a temp CLAUDE_CONFIG_DIR; git for fc_init.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%r]" % (detail,)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data.encode("utf-8"))


def get(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8")


NOTE = "\fA note with a line separator and a lone \r carriage return"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(tmp, "config"))

        def run(script, *args):
            done = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
            return done.returncode, done.stdout.decode("utf-8", "replace").strip() + done.stderr.decode("utf-8", "replace").strip()

        repo = os.path.join(tmp, "repo")
        state = os.path.join(repo, ".firstclaude")

        print("-- fc_config.py")
        config = ("# Config\r\n" + NOTE + "\n\r\n| Key | Value |\r\n|---|---|\n| yolo | off |\r\n| mode | local-only |\n"
                  "\n\n# Later\r\n\n\nthe last line has no newline")
        path = os.path.join(state, "config.md")
        put(path, config)
        code, out = run("fc_config.py", "set", "yolo", "on", "--repo", repo)
        check("set: only the yolo row changed, it keeps its CRLF", code == 0 and get(path) == config.replace("| yolo | off |\r\n", "| yolo | on |\r\n"), get(path))
        before = get(path)
        code, out = run("fc_config.py", "set", "fresh-at", "70", "--repo", repo)
        check("set of a new key: one line added after the table's last row, nothing else", code == 0 and get(path) == before.replace("| mode | local-only |\n", "| mode | local-only |\n| fresh-at | 70 |\n"), get(path))
        before = get(path)
        code, out = run("fc_config.py", "unset", "fresh-at", "--repo", repo)
        check("unset: that line goes, nothing else", code == 0 and get(path) == before.replace("| fresh-at | 70 |\n", ""), get(path))

        print("-- fc_decisions.py")
        decisions = ("# Decisions\r\n" + NOTE + "\n\n| Id | Asked | Task | Question | State | Answer | Closed |\r\n|---|---|---|---|---|---|---|\r\n"
                     "| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n\n\n\n## D1\r\nOptions: a b")
        path = os.path.join(state, "decisions.md")
        put(path, decisions)
        code, out = run("fc_decisions.py", "add", "--repo", repo, "--question", "New one?", "--time", "2026-12-08 11:00")
        check("add: one row after D1 with the file's usual ending (LF here), every other byte kept", code == 0 and get(path) == decisions.replace("| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n", "| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n| D2 | 2026-12-08 11:00 | - | New one? | open |  |  |\n"), get(path))
        before = get(path)
        code, out = run("fc_decisions.py", "state", "--repo", repo, "--id", "D1", "--to", "moot", "--answer", "gone", "--time", "2026-12-08 12:00")
        check("state: the D1 row changes in place and keeps its LF", code == 0 and get(path) == before.replace("| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n", "| D1 | 2026-12-08 10:00 | - | Old one? | moot | gone | 2026-12-08 12:00 |\n"), get(path))

        print("-- fc_crew.py")
        crew = ("# Crew\r\n\r\nFirst mate: mate\n" + NOTE + "\r\n\r\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\r\n|---|---|---|---|---|---|\n"
                "| a |  |  | user |  |  |\r\n\r\nLaunch up to 2\n\n# Tasks\r\n\r\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\r\n\n\n\n")
        path = os.path.join(state, "crew.md")
        put(path, crew)
        code, out = run("fc_crew.py", "add", "--name", "b", "--repo", repo)
        row_b = next((line for line in get(path).split("\n") if line.startswith("| b |")), "") + "\n"
        check("add: one row after a (CRLF, the file's usual ending), the three trailing blank lines and every ending kept", code == 0 and row_b.endswith("\r\n") and get(path) == crew.replace("| a |  |  | user |  |  |\r\n", "| a |  |  | user |  |  |\r\n" + row_b), get(path))
        before = get(path)
        code, out = run("fc_crew.py", "set-cap", "3", "--repo", repo)
        check("set-cap: only the Launch line, which keeps its LF", code == 0 and get(path) == before.replace("Launch up to 2\n", "Launch up to 3\n"), get(path))
        before = get(path)
        code, out = run("fc_crew.py", "remove", "--name", "b", "--repo", repo)
        check("remove: only b's row goes", code == 0 and get(path) == before.replace(row_b, ""), get(path))

        print("-- fc_init.py --first-mate")
        if shutil.which("git"):
            subprocess.run(["git", "init", "-q", repo], check=True)
            before = get(path)
            code, out = run("fc_init.py", "--repo", repo, "--first-mate", "mate-2")
            check("only the First mate line changes, it keeps its LF", code == 0 and get(path) == before.replace("First mate: mate\n", "First mate: mate-2\n"), out + get(path))
        else:
            check("git is on PATH for the fc_init.py case", False)

        print("-- fc_text.py in process")
        import fc_text  # type: ignore[import-not-found]

        for text in ("", "a", "a\n", "a\r\n", "a\n\n\n", "a\r\nb\nc", "\n", "\r\n\r\n", "x\ry\n", "a b\fc\n"):
            doc = fc_text.parse(text)
            check("parse then render unchanged is the same text: %r" % text, doc.render(doc.lines) == text, doc.render(doc.lines))
        doc = fc_text.parse("a\r\nb\r\nc")
        check("a line added at the end of a file without a final newline: the old last line gets the file's ending, the new one none", doc.render(["a", "b", "c", "d"]) == "a\r\nb\r\nc\r\nd", doc.render(["a", "b", "c", "d"]))
        check("an empty file gets LF lines", fc_text.parse("").render(["x", "y"]) == "x\ny\n", fc_text.parse("").render(["x", "y"]))
        print(json.dumps({"checked": "round trips"}))
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
