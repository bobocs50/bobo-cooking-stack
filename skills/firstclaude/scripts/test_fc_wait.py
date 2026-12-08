#!/usr/bin/env python3
"""test_fc_wait.py - offline checks for fc_wait.py's slug rule. Run: python test_fc_wait.py

fc_wait.py runs as its own process on a made-up repo in a temp folder. No git,
no Claude session, nothing outside the temp folder is written.
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fc_wait.py")
FAILED = []


def check(label, condition, detail: object = ""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def run(*args):
    out = subprocess.run([sys.executable, SCRIPT] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    return out.returncode, out.stdout.decode("utf-8", "replace"), out.stderr.decode("utf-8", "replace")


def make_repo(tmp):
    repo = os.path.join(tmp, "repo")
    os.makedirs(os.path.join(repo, ".firstclaude"))
    lines = ["# Crew", "", "First mate: mate [aa11]", "", "# Tasks", "",
             "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|",
             "| t | ship | one | ../repo-fc-t | fc/t | working | 2026-01-01 10:00 | |", ""]
    with open(os.path.join(repo, ".firstclaude", "crew.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))
    return repo


def main():
    with tempfile.TemporaryDirectory() as tmp:
        repo = make_repo(tmp)
        waits = os.path.join(repo, ".firstclaude", "waits")

        code, out, err = run("declare", "--repo", repo, "--slug", "t", "--minutes", "5", "--reason", "a full test run")
        check("a plain slug: declare exits 0 and writes its file", code == 0 and os.path.isfile(os.path.join(waits, "t.json")), out + err)
        code, out, err = run("clear", "--repo", repo, "--slug", "t")
        check("and clear exits 0 and removes it", code == 0 and not os.path.exists(os.path.join(waits, "t.json")), out + err)

        for slug, what in (("t\n", "a line break at the end"), ("t\r\n", "CR LF at the end"), ("a\nb", "a line break inside"),
                           ("a b", "a space"), ("../t", "a path"), ("t\\x", "a backslash"), ("-t", "a leading dash"), ("", "nothing")):
            for command in ("declare", "clear", "status"):
                extra = ["--minutes", "5", "--reason", "r"] if command == "declare" else []
                code, out, err = run(command, "--repo", repo, "--slug=" + slug, *extra)
                try:
                    line = json.loads(out.strip().splitlines()[-1])
                except (ValueError, IndexError):
                    line = {}
                check("%s with %s: exit 2, one error line, no traceback" % (command, what), code == 2 and "error" in line and "Traceback" not in err, "exit %s %r %r" % (code, out[-120:], err[-200:]))
        left = sorted(os.listdir(waits)) if os.path.isdir(waits) else []
        check("nothing was written under waits/ by the refused calls", left == [], left)

    print()
    if FAILED:
        print("%d check(s) failed" % len(FAILED))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
