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

test_fc_wake_grant.py - fc_wake_grant.py, and what fb_wake.py drain shows to whom. Run: python test_fc_wake_grant.py

From firstmate's tests/fm-supervision-host-drain.test.sh (the BRANCH OUTCOMES section) and its grant tests. Temp folders only.
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_branch_outcome as store  # noqa: E402
import fc_wake_grant as grant  # noqa: E402

FAILED = []
ME = os.getpid()


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def code_of(call):
    try:
        call()
    except fb_common.FirstboatError as error:
        return error.code
    return 0


def shown(state, actor):
    return [row["seq"] for row in fb_wake.drain(state, actor)["rows"]]


def queue(tmp, count):
    state = tempfile.mkdtemp(dir=tmp)
    for number in range(count):
        fb_wake.append(state, "stalled", "t%d" % number, "x")
    return state


def drain(state, actor="captain"):
    out = subprocess.run([sys.executable, os.path.join(HERE, "fb_wake.py"), "drain", "--dir", state, "--actor", actor], stdout=subprocess.PIPE, encoding="utf-8", timeout=60).stdout
    return json.loads(out)


def grants(tmp):
    state = queue(tmp, 4)
    check("without a grant the host is shown nothing", shown(state, "host") == [])
    check("a grant needs an active host", code_of(lambda: grant.publish(state, "g1", [1])) == 1)
    grant.activate(state, ME, "g1")
    grant.publish(state, "g1", [1, 2])
    check("the captain does not see the granted rows", shown(state, "captain") == [3, 4])
    check("the host sees them and no other", shown(state, "host") == [1, 2])
    check("the same grant again is fine, another one is refused", code_of(lambda: grant.publish(state, "g1", [2, 1])) == 0 and code_of(lambda: grant.publish(state, "g1", [1])) == 1)
    check("the host cannot acknowledge a row of the captain", fb_wake.ack(state, "host", [1, 3]) == {"acked": [1], "already": [], "refused": [3]})
    check("another generation cannot release it", code_of(lambda: grant.release(state, "g2")) == 1 and shown(state, "captain") == [3, 4])
    grant.release(state, "g1")
    check("after the release the captain gets what the host left", shown(state, "captain") == [2, 3, 4] and shown(state, "host") == [])
    check("a row the captain was shown cannot be granted: 3", code_of(lambda: grant.publish(state, "g1", [2])) == 3)
    check("nor one that is gone", code_of(lambda: grant.publish(state, "g1", [1])) == 1)
    check("bad input is 2", [code_of(call) for call in (lambda: grant.publish(state, "g1", []), lambda: grant.publish(state, "g/1", [2]), lambda: grant.publish(state, "g1", [2, 2]))] == [2, 2, 2])

    dead = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    state = queue(tmp, 1)
    grant.activate(state, dead.pid, "g1")
    grant.publish(state, "g1", [1])
    held = shown(state, "captain")
    dead.kill(), dead.wait()
    check("a grant dies with its host", held == [] and shown(state, "captain") == [1])
    check("deactivate is for the host itself", code_of(lambda: grant.deactivate(state, ME, "g1")) == 1 and code_of(lambda: grant.deactivate(state, dead.pid, "g1")) == 0
          and not os.path.exists(os.path.join(state, grant.BRANCH_OWNER)))


def outcomes(tmp):
    state = queue(tmp, 0)
    check("a home without outcomes has no section", "branch_outcomes" not in drain(state))
    for task, verdict, silent, text in (("a", "routine", False, "nudged"), ("b", "captain", False, "first"), ("a", "routine", True, "quiet"), ("b", "captain", False, "second"), ("c", "captain", False, "third")):
        store.append(state, task, verdict, text, silent=silent)
    check("the host's own drain does not show or mark them", "branch_outcomes" not in drain(state, "host") and len(store.unread(state)) == 5)
    found = drain(state)["branch_outcomes"]
    check("captain outcomes: one entry a task with its newest words", [(row["task"], row["summary"], row.get("older")) for row in found["captain"]] == [("b", "second", [2]), ("c", "third", None)], found)
    check("routine ones once, the silent one never", [row["summary"] for row in found["routine"]] == ["nudged"])
    again = drain(state)["branch_outcomes"]
    check("the next drain shows the captain ones again and no routine one", len(again["captain"]) == 2 and "routine" not in again, again)
    words = again["acknowledge"].split(" --through ")
    check("the command it names acknowledges all it showed", words[1] == "5" and state in words[0])
    store.mark_processed(state, 5)
    check("then the section is gone", "branch_outcomes" not in drain(state))
    for number in range(40):
        store.append(state, "t%d" % number, "captain" if number < 35 else "routine", "s")
    found = drain(state)["branch_outcomes"]
    check("more than 32 are held back until these are acknowledged", len(found["captain"]) == 32 and found["held_back"] == 3 and found["acknowledge"].endswith(" 37"), found.get("acknowledge"))
    store.mark_processed(state, 37)
    check("and follow then", [row["seq"] for row in drain(state)["branch_outcomes"]["captain"]] == [38, 39, 40])
    with open(os.path.join(state, store.STORE), "a", encoding="utf-8") as handle:
        handle.write("{")
    check("a damaged store is said, and the drain still works", "malformed" in drain(state)["branch_outcomes"]["skipped"])


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FIRSTBOAT_HOME"] = os.path.join(tmp, "home")
        grants(tmp)
        outcomes(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
