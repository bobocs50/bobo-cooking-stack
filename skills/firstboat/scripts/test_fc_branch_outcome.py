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

test_fc_branch_outcome.py - the outcome store, fc_branch_outcome.py. Run: python test_fc_branch_outcome.py

From firstmate's tests/fm-branch-supervision.test.sh (the outcome store tests). Made-up stores in a temp folder.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_branch_outcome as store  # noqa: E402

FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def run(state, *args):
    done = subprocess.run([sys.executable, os.path.join(HERE, "fc_branch_outcome.py"), args[0], "--dir", state] + list(args[1:]), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", timeout=60)
    return done.returncode, done.stdout.strip()


def refused(call, *words):
    try:
        call()
    except store.StoreError as error:
        return all(word in str(error) for word in words)
    return False


def raw(state, text, name=store.STORE):
    with open(os.path.join(state, name), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def seqs(rows):
    return [row["seq"] for row in rows]


def row(seq, verdict="routine", **more):
    return json.dumps(dict({"seq": seq, "epoch": 1, "task": "t", "wake": "", "verdict": verdict, "summary": "s", "silent": False}, **more)) + "\n"


def reads(state):
    check("append prints the seq", run(state, "append", "--task", "a", "--verdict", "routine", "--summary", 'quote " tab\t line\nbreak \\ é', "--wake", "report: a") == (0, "1"))
    store.append(state, "b", "captain", "the parser is ready")
    first = store.unread(state)[0]
    check("the text comes back as it was", first["summary"] == 'quote " tab\t line\nbreak \\ é' and first["wake"] == "report: a", first)
    before = open(os.path.join(state, store.STORE), "rb").read()
    store.mark_read(state, 1)
    check("the cursor hides what was read", seqs(store.unread(state)) == [2])
    store.mark_read(state, 0)
    check("it never moves backwards", seqs(store.unread(state)) == [2])
    check("and not beyond the store", refused(lambda: store.mark_read(state, 9), "beyond a valid stored outcome"))
    check("reading changes no line", open(os.path.join(state, store.STORE), "rb").read() == before)
    check("list shows read rows too", seqs(store.listed(state)) == [1, 2] and seqs(store.listed(state, 1)) == [2])
    check("lookup keeps the order asked for", seqs(store.lookup(state, [2, 1])) == [2, 1])
    check("and refuses a missing or doubled one", refused(lambda: store.lookup(state, [1, 3]), "missing") and run(state, "lookup", "--seqs", "1,1")[0] == 2)
    check("a silent captain outcome is refused", run(state, "append", "--task", "a", "--verdict", "captain", "--summary", "x", "--silent", "true")[0] == 2)
    check("so are a bad task and an empty summary", run(state, "append", "--task", "a/b", "--verdict", "routine", "--summary", "x")[0] == 2
          and run(state, "append", "--task", "a", "--verdict", "routine", "--summary", "")[0] == 2)


def processed(state):
    for verdict in ("routine", "captain", "routine", "captain"):
        store.append(state, "t", verdict, "s")
    check("nothing is unprocessed before it was shown", store.unprocessed(state) == [])
    check("a captain row beyond the cursor cannot be processed", refused(lambda: store.mark_processed(state, 2), "beyond the read cursor (0)"))
    shown = store.present(state)
    check("present shows all unread rows and moves nothing", seqs(shown) == [1, 2, 3, 4] and all(one["unread"] for one in shown) and seqs(store.unread(state)) == [1, 2, 3, 4])
    check("only captain rows carry their age", [one.get("recordedAgo") for one in shown] == [None, "0m", None, "0m"])
    store.mark_read(state, 4)
    check("a shown captain row stays until it is processed", [(one["seq"], one["unread"]) for one in store.present(state)] == [(2, False), (4, False)])
    check("a routine row cannot be the mark", refused(lambda: store.mark_processed(state, 3), "not an unprocessed captain outcome"))
    store.mark_processed(state, 2)
    check("processing ends it", seqs(store.present(state)) == [4] and seqs(store.unprocessed(state)) == [4])
    check("twice is refused", refused(lambda: store.mark_processed(state, 2), "already processed"))
    ages = [store.recorded_ago({"epoch": 1000}, 1000 + seconds) for seconds in (-5, 59, 3599, 3600, 172799, 172800)]
    check("the age is minutes, hours, days", ages == ["0m", "0m", "59m", "1h", "47h", "2d"], ages)
    store.append(state, "t", "captain", "x" * 3000)
    store.mark_read(state, 5)
    long = store.unprocessed(state)[-1]["summary"]
    check("a long summary is cut and says where the rest is", len(long) == store.SUMMARY_SHOWN and long.endswith("lookup --seqs 5]"), long[-80:])


def replay(state):
    for verdict, silent in (("routine", False), ("routine", True), ("captain", False), ("routine", False)):
        store.append(state, "t", verdict, "s", silent=silent)
    code, out = run(state, "startup-replay")
    lines = out.splitlines()
    check("the replay shows the leading routine rows, not the silent one", code == 0 and lines[0].startswith("BRANCH OUTCOMES") and [json.loads(line)["seq"] for line in lines[1:]] == [1], out)
    check("it stops at the first captain row", seqs(store.unread(state)) == [3, 4] and run(state, "startup-replay") == (0, ""))


def closed(tmp):
    for label, text in (("a gap", row(1) + row(3)), ("a doubled number", row(1) + row(1)), ("a missing first row", row(2)), ("no JSON", "{\n"), ("no line end", row(1)[:-1]),
                        ("an empty line", row(1) + "\n"), ("an unknown verdict", row(1, "maybe")), ("a silent captain row", row(1, "captain", silent=True)),
                        ("an extra key", row(1, more=1)), ("true as a number", row(1).replace('"seq": 1', '"seq": true')), ("two rows on one line", row(1)[:-1] + row(2))):
        state = tempfile.mkdtemp(dir=tmp)
        raw(state, text)
        check("a store with %s fails closed" % label, all(refused(call, "malformed or non-sequential") for call in (
            lambda: store.append(state, "t", "routine", "s"), lambda: store.unread(state), lambda: store.present(state), lambda: store.listed(state),
            lambda: store.mark_read(state, 1), lambda: store.lookup(state, [1]))) and open(os.path.join(state, store.STORE), encoding="utf-8").read() == text)
    for name in (store.CURSOR, store.PROCESSED):
        for text, word in (("x\n", "malformed"), ("01\n", "malformed"), ("", "malformed"), ("99999999999999999\n", "out of range"), ("7\n", "ahead of")):
            state = tempfile.mkdtemp(dir=tmp)
            raw(state, row(1, "captain"))
            raw(state, text, name)
            check("%s with %r fails closed" % (name, text), refused(lambda: store.present(state), word) and run(state, "processed-init")[0] == 1)


def together(state):
    code = "import sys; sys.path.insert(0, %r); import fc_branch_outcome as s\nfor n in range(10): s.append(%r, 't', 'routine', 'x')" % (HERE, state)
    writers = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(4)]
    check("four writers at once lose nothing", all(writer.wait(60) == 0 for writer in writers) and seqs(store.unread(state)) == list(range(1, 41)))


def main():
    started = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        for part in (reads, processed, replay, together):
            part(tempfile.mkdtemp(dir=tmp))
        closed(tmp)
    print("\n%s in %.1f s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed", time.time() - started))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
