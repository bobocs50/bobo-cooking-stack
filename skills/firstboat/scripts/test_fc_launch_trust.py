#!/usr/bin/env python3
# Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""test_fc_launch_trust.py - a launch registers its worktree as trusted first. Run: python test_fc_launch_trust.py

Translated from the spawn cases of firstmate's tests/fm-claude-trust.test.sh. The
"claude" that starts is a stand-in that writes down what the store held at its
start; no terminal is opened, no real claude runs, and CLAUDE_CONFIG_DIR and HOME
are temp folders, so the real ~/.claude.json is never read or written.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_launch as fc  # noqa: E402

FAILED = []
STUB = """#!%s
import json, os, sys, time
store = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".claude.json")
found = json.load(open(store)) if os.path.exists(store) else {}
with open(%r, "a") as out:
    out.write(json.dumps({"cwd": os.getcwd(), "store": store, "projects": found.get("projects", {})}) + "\\n")
time.sleep(60)
"""


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % (detail,)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                   stdin=subprocess.DEVNULL, capture_output=True, check=True)


def main():
    if os.name == "nt":
        print("skipped: the stand-in for claude is a script with a #! line")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        config = os.path.join(tmp, "config")
        os.environ["CLAUDE_CONFIG_DIR"], os.environ["HOME"] = config, os.path.join(tmp, "empty home")
        os.makedirs(os.path.join(config, "firstclaude"))
        with open(os.path.join(config, "firstclaude", "crew.md"), "w") as handle:
            handle.write("# Crew\n\nLaunch up to 20\n")
        store = os.path.join(config, ".claude.json")
        log = os.path.join(tmp, "started.jsonl")
        claude = os.path.join(tmp, "claude")
        with open(claude, "w") as handle:
            handle.write(STUB % (sys.executable, log))
        os.chmod(claude, 0o755)

        project, worktree = os.path.join(tmp, "project"), os.path.join(tmp, "wt")
        os.makedirs(project)
        git(project, "init", "-q", "-b", "main")
        git(project, "commit", "-q", "--allow-empty", "-m", "init")
        git(project, "worktree", "add", "-q", "-b", "fc/t1", worktree)
        state = os.path.join(project, ".firstclaude")
        brief = os.path.join(tmp, "brief.md")
        with open(brief, "w") as handle:
            handle.write("# t1\n")

        def opener(terminal, argv, inner, folder):
            # as a new terminal: it does not inherit this process's CLAUDE_CONFIG_DIR
            env = {key: value for key, value in os.environ.items() if key != "CLAUDE_CONFIG_DIR"}
            subprocess.Popen(inner, cwd=folder, env=env, stdout=subprocess.DEVNULL)

        def never(*args):
            raise AssertionError("a terminal was opened")

        options = dict(platform="linux", which=lambda name: {"xterm": "xterm", "claude": claude}.get(name), env={"DISPLAY": ":0"}, opener=opener)

        def flags():
            if not os.path.exists(store):
                return {}
            with open(store) as handle:
                return {path: entry.get("hasTrustDialogAccepted") for path, entry in json.load(handle)["projects"].items()}

        def refused(label, call):
            try:
                call()
            except fc.LaunchError as error:
                check(label, error.code == fc.EXIT_TRUST and "workspace trust" in error.message and "nothing was launched" in error.message, error.message)
                return error.message
            check(label, False, "no refusal")
            return ""

        print("-- a dry run registers nothing")
        result = fc.spawn(state, "t1", worktree, brief, dry_run=True, **options)
        check("no store was written", result["dry_run"] is True and not os.path.exists(store))

        print("-- a launch: the folder is trusted before claude starts")
        result = fc.spawn(state, "t1", worktree, brief, **options)
        try:
            check("launched, and the result names both folders", result["launched"] is True and result["trusted"] == [worktree, project], result)
            deadline = time.time() + 10
            while time.time() < deadline and not (os.path.exists(log) and os.path.getsize(log)):
                time.sleep(0.1)
            with open(log) as handle:
                started = json.loads(handle.readline())
            check("the session started in the worktree with both entries already trusted", started["cwd"] == worktree and all(started["projects"][p].get("hasTrustDialogAccepted") is True for p in (worktree, project)), started)
            check("and it reads the store that was written, though its terminal had no CLAUDE_CONFIG_DIR", started["store"] == store, started["store"])

            print("-- a refused registration is a refused launch")
            with open(store) as handle:
                kept = handle.read()
            with open(store, "w") as handle:
                handle.write("not json")
            refused("relaunch: exit 10", lambda: fc.relaunch(state, "t1", **dict(options, opener=never)))
            check("and the live session was not stopped", fc.status(state, "t1")["state"] == "alive")
            with open(store, "w") as handle:
                handle.write(kept)
        finally:
            fc.stop(state, "t1")

        other = os.path.join(tmp, "wt2")
        git(project, "worktree", "add", "-q", "-b", "fc/t2", other)
        with open(store, "w") as handle:
            handle.write("not json")
        refused("spawn: exit 10", lambda: fc.spawn(state, "t2", other, brief, **dict(options, opener=never)))
        check("no pid record and no pointer is left behind", fc.read_record(state, "t2") is None and not os.path.exists(os.path.join(config, "firstclaude", "crew", "fc-t2.json")))
        os.remove(store)
        message = refused("the main checkout is no worktree to launch in: exit 10", lambda: fc.spawn(state, "t3", project, brief, **dict(options, opener=never)))
        check("the refusal names the reason, and nothing is trusted", "primary checkout" in message and flags() == {}, message)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
