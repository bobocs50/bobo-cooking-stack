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

test_fc_branch_prompt.py - the prompt of the supervision host's session: fc_branch_prompt.py and supervision/*.md.
Run: python test_fc_branch_prompt.py

From firstmate's tests/fm-branch-supervision.test.sh (the prompt tests), and one of its own: every command the prompt names exists,
with its options, and is one the host's session may run.
"""

import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_branch_prompt as prompt  # noqa: E402
import fc_lease_lib  # noqa: E402
import fc_supervision_engine_lib as engine_lib  # noqa: E402

FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def run(home, *args, **env):
    done = subprocess.run([sys.executable, os.path.join(HERE, args[0])] + list(args[1:]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=home,
                          env=dict(os.environ, FIRSTBOAT_HOME=home, **env), timeout=60)
    return done.returncode, done.stdout


def stable(tmp):
    one, two = tempfile.mkdtemp(dir=tmp), tempfile.mkdtemp(dir=tmp)
    with open(os.path.join(two, "state.json"), "w", encoding="utf-8") as handle:
        handle.write("{}")
    code, first = run(one, "fc_branch_prompt.py")
    check("the prompt is the same for every home, folder and state of the crew", code == 0 and first == run(two, "fc_branch_prompt.py", TZ="Asia/Tokyo", FM_SUPERVISION_ACTOR="branch")[1])
    text = first.decode("utf-8")
    check("it is long enough for the provider's cache", len(text) > 16000, len(text))
    check("no path of this machine and no comment is in it", os.path.expanduser("~") not in text and "<!--" not in text and "@PYTHON@" not in text and "Permission is hereby" not in text)
    check("the four policies are in it", all("\n# %s\n" % title in text for _, title in prompt.POLICIES))

    path = os.path.join(one, prompt.INCLUDE)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(" \n")
    check("an empty include changes nothing", run(one, "fc_branch_prompt.py")[1] == first)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("Never restart boat-1.\n")
    more = run(one, "fc_branch_prompt.py")[1]
    check("an include stands last, under its heading", more.startswith(first) and more.decode().endswith("# Home prompt additions\n%s\nNever restart boat-1.\n" % prompt.ADDITIONS))
    os.remove(path)
    os.mkdir(path)
    check("one that is no file prints no prompt", run(one, "fc_branch_prompt.py") == (1, b"") or b"SUPERVISION BRANCH" not in run(one, "fc_branch_prompt.py")[1])


def commands(tmp):
    """Every `<script>.py <command> --option` between backticks."""
    os.environ["FIRSTBOAT_HOME"] = tmp
    text = prompt.build()
    found = {}
    for script, rest in re.findall(r"`(f[bc]_\w+\.py) ([^`]*)`", text):
        words = rest.split()
        command = words[0] if words and re.fullmatch(r"[a-z][a-z-]*", words[0]) else ""
        if words and words[0] != "...":
            found.setdefault((script, command), set()).update(re.findall(r"(?<!\S)\[?(--[a-z-]+)", re.sub(r'"[^"]*"', '""', rest)))
    check("the prompt names commands", len(found) > 15, sorted(found))
    for (script, command), options in sorted(found.items()):
        code, out = run(tmp, script, *([command] if command else []), "--help")
        said = out.decode("utf-8", "replace")
        check("%s %s exists with %s" % (script, command, " ".join(sorted(options)) or "no option"), code == 0 and all(option in said for option in options), said[-200:])
        check("%s %s is open to the session" % (script, command), script in engine_lib.BRANCH_SCRIPTS and command in fc_lease_lib.BRANCH_MAY.get(script, (command,)))
    may = set(fc_lease_lib.BRANCH_MAY)
    check("a script of the engine's list is partitioned, or is the host's own", all(name in may or name.startswith(("fc_lease", "fc_branch_")) for name in engine_lib.BRANCH_SCRIPTS))
    check("every partitioned script that offers something is on the engine's list", all(name in engine_lib.BRANCH_SCRIPTS for name, allowed in fc_lease_lib.BRANCH_MAY.items() if allowed))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        stable(tmp)
        commands(tempfile.mkdtemp(dir=tmp))
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
