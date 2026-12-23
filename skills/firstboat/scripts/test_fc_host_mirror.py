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

test_fc_host_mirror.py - the dialog mirror, fc_host_mirror.py. Run: python test_fc_host_mirror.py

From firstmate's tests/fm-host-mirror.test.sh. Hook payloads are made up in the shape Claude Code documents; the real one is not called.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fc_host_mirror as mirror  # noqa: E402
import fc_session_lock  # noqa: E402

FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def make(tmp, owned=True):
    """A home whose session lock names this process; whether this process counts as its owner is decided here."""
    home = tempfile.mkdtemp(dir=tmp)
    os.environ["FIRSTBOAT_HOME"] = home
    write(os.path.join(home, ".lock"), "%d\n" % os.getpid())
    fc_session_lock.fm_session_lock_owned_by_self = lambda state: owned
    return home


def says(text, ident="", **more):
    mirror.hook(dict({"hook_event_name": "UserPromptSubmit", "prompt": text, "prompt_id": ident}, **more))


def answers(text, ident="", **more):
    mirror.hook(dict({"hook_event_name": "Stop", "last_assistant_message": text, "prompt_id": ident}, **more))


def texts():
    try:
        return [(row["tag"], row["text"]) for row in mirror.entries()]
    except mirror.MirrorError:
        return None


def fails(call):
    try:
        call()
    except mirror.MirrorError:
        return True
    return False


def writers(tmp):
    home = make(tmp)
    says("keep the  old\n\nAPI \n", "p1")
    answers("Noted.", "p1")
    check("both sides are kept as said, only the end trimmed", texts() == [("captain", "keep the  old\n\nAPI"), ("main", "Noted.")], texts())
    if os.name != "nt":
        check("the file is for its owner only", stat.S_IMODE(os.stat(mirror.mirror_path()).st_mode) == 0o600)
    says("keep the  old\n\nAPI", "p1")
    check("the same entry twice is one", len(texts()) == 2)
    answers("Noted. And done.", "p1")
    check("another text under the same id is kept", len(texts()) == 3)
    for text in ("<task-notification>x", "  <system-reminder>x", "firstboat: the watcher ended with the event report.", "New message from firstboat: read", "<cross-session-message from=x>", " "):
        says(text)
    says("firstboat: stop asking me about names", "p1b")
    check("the user may begin with that word", texts()[-1][1] == "firstboat: stop asking me about names")
    says("x", agent_id="a")
    mirror.hook({"hook_event_name": "SessionStart"}), mirror.hook([])
    check("machinery, subagents and other events are dropped", len(texts()) == 4, texts())
    long = "a" * 5000 + "b" * 5000
    says(long, "p2"), says(long + "c", "p2")
    last = texts()[-1][1]
    check("a long text is capped, head and tail kept", len(last) == mirror.MIRROR_CAP and last.startswith("aaa") and last.endswith("bbc") and "[mirror truncated: 60" in last, last[1950:2060])
    check("two long texts that differ only in the middle or end are two", len(texts()) == 6)
    says("my key is sk-ant-api03-%s" % ("A1b2" * 20))
    check("a key in the talk is not written down", "A1b2A1b2A1b2" not in texts()[-1][1], texts()[-1])
    os.environ["FM_SUPERVISION_ACTOR"] = "branch"
    says("from the host")
    del os.environ["FM_SUPERVISION_ACTOR"]
    write(os.path.join(home, "supervision-host-off"), "")
    says("after off")
    check("neither the host itself nor a home without it writes", len(texts()) == 7)
    make(tmp, owned=False)
    says("someone else")
    check("a session without the lock writes nothing", texts() is None)

    for number in range(305):
        home = home if number else make(tmp)
        says("n%d" % number, "i%d" % number)
    rows = mirror.entries()
    check("a full file keeps its newest entries", len(rows) < 302 and rows[-1]["text"] == "n304" and rows[-1]["seq"] == 305, len(rows))


def backfill(tmp):
    home = make(tmp)
    path = os.path.join(home, "transcript.jsonl")
    rows = [{"type": "user", "uuid": "u1", "message": {"content": "ask me before any restart"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}},
            {"type": "user", "uuid": "u2", "message": {"content": [{"type": "tool_result", "content": "secret output"}]}},
            {"type": "user", "uuid": "u3", "isMeta": True, "message": {"content": "meta"}},
            {"type": "user", "uuid": "u4", "message": {"content": [{"type": "text", "text": "and be brief"}]}}, "damaged"]
    write(path, "".join(json.dumps(row) + "\n" for row in rows))
    answers("Understood.", "p1", transcript_path=path)
    check("the first Stop brings the words that were said before the lock", texts() == [("captain", "ask me before any restart"), ("captain", "and be brief"), ("main", "Understood.")], texts())
    answers("Next.", "p2", transcript_path=path)
    check("the next one adds only itself", len(texts()) == 4)


def feeds(tmp):
    home = make(tmp)
    check("a missing mirror fails", fails(lambda: mirror.feed(home, "S", "new")) and fails(mirror.entries))
    says("one", "1"), answers("two", "1")
    check("a new conversation gets the dialog", mirror.feed(home, "S", "new") == "[captain] one\n[main] two")
    check("without a commit it comes again", mirror.feed(home, "S", "resume") == "[captain] one\n[main] two")
    mirror.commit(home)
    check("after it nothing is new", mirror.feed(home, "S", "resume") == "")
    says("three", "2")
    check("only what is new", mirror.feed(home, "S", "resume") == "[captain] three")
    check("another conversation begins again", mirror.feed(home, "T", "resume").count("\n") == 2)
    other = tempfile.mkdtemp(dir=tmp)
    check("another crew's host has its own cursor", mirror.feed(other, "S", "resume").count("\n") == 2)
    write(os.path.join(home, ".lock-session"), "later\n")
    check("a later session sees none of it", mirror.feed(home, "S", "new") == "")
    says("three", "2")
    check("and may use an id again", mirror.feed(home, "S", "new") == "[captain] three")

    for number in range(6):
        says("%d" % number + "x" * 3990, "l%d" % number)
    text = mirror.feed(home, "S", "new")
    check("the feed is bounded with its own note, newest kept", len(text) + 1 <= mirror.FEED_CAP and text.startswith("(4 earlier mirrored entries are not shown)\n[captain] 3x"), (len(text), text[:80]))
    before = max(row["seq"] for row in mirror.entries())
    mirror.commit(home)
    os.remove(mirror.mirror_path())
    says("after", "9")
    check("a mirror that was removed goes on above the cursor", mirror.entries()[0]["seq"] == before + 1 and mirror.feed(home, "S", "resume") == "[captain] after")
    good = fb_common.read_text(mirror.mirror_path())
    for label, text in (("an unterminated line", good[:-1]), ("a doubled number", good + good), ("no JSON", good + "x\n"), ("another tag", good.replace('"captain"', '"tool"'))):
        write(mirror.mirror_path(), text)
        check("%s fails and stages nothing" % label, fails(lambda: mirror.feed(home, "S", "new")) and not os.path.exists(os.path.join(home, mirror.CURSOR + ".next")))


def as_hook(tmp):
    home = tempfile.mkdtemp(dir=tmp)
    for text in ("", "{", "[]", json.dumps({"hook_event_name": "Stop", "last_assistant_message": "x"})):
        done = subprocess.run([sys.executable, os.path.join(HERE, "fc_host_mirror.py"), "hook"], input=text, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                              env=dict(os.environ, FIRSTBOAT_HOME=home), timeout=60)
        check("the hook is silent for %r" % text[:20], (done.returncode, done.stdout) == (0, "") and os.listdir(home) == [], done.stdout)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FIRSTCLAUDE_REGISTRY"] = os.path.join(tmp, "none")
        for part in (writers, backfill, feeds, as_hook):
            part(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
