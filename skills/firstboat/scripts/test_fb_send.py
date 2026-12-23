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

test_fb_send.py - a message to a laptop crewmate as a record and a doorbell line. Run: python test_fb_send.py

From tests/fm-send-inbox.test.sh; a case keeps its name. The boats' part of that file (a failed ring, an unwritable record, a pending
composer) is in test_fb_crew.py, class Tell. Left out: the typed plane, --key, the secondmate marker, reply bookkeeping and the
metadata and delivery locks (not ported, see fb_send.py).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_task_inbox  # noqa: E402

SEND = os.path.join(HERE, "fb_send.py")
CREW = """# Crew

## Tasks

| Task | Kind | Crewmate | State | Worktree | Branch | Since | PR |
|---|---|---|---|---|---|---|---|
| fix | ship | edat-72 | working | - | - | 2026-12-23 10:00 | - |
| old | ship | edat-72 | landed | - | - | 2026-12-23 10:00 | - |
| next | ship | - | waiting | - | - | 2026-12-23 10:00 | - |
| tests | ship | copilot one | working | - | - | 2026-12-23 10:00 | - |
"""


class Send(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp(prefix="fb-send-"))
        self.addCleanup(shutil.rmtree, self.temp, True)
        self.fc = os.path.join(self.temp, ".firstclaude")
        os.makedirs(self.fc)
        with open(os.path.join(self.fc, "crew.md"), "w", encoding="utf-8") as handle:
            handle.write(CREW)

    def send(self, text, *more, task="fix", code=0, stdin=None):
        done = subprocess.run([sys.executable, SEND, "--repo", self.temp, "--task", task, "--text", text] + list(more), input=stdin,
                              capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_text_steer_rides_inbox(self):
        sent = self.send("please add tests for /slash")
        self.assertEqual((sent["to"], sent["record"]), ("edat-72", os.path.join(self.fc, "crew-inbox", "fix", "001.msg")))
        self.assertEqual(fb_task_inbox.body(sent["record"]), "please add tests for /slash")
        self.assertNotIn("tests", sent["doorbell"], "the text is never in the line")
        self.assertIn("/.firstclaude/crew-inbox/fix/*.msg", sent["doorbell"])

    def test_multiline_steer_is_legal(self):
        text = "one\n\ntwo \u00e4\n"
        self.assertEqual(fb_task_inbox.body(self.send("-", stdin=text)["record"]), text)

    def test_resend_enqueues_new_sequence(self):
        first, second = self.send("go on"), self.send("go on")
        self.assertEqual([os.path.basename(one["record"]) for one in (first, second)], ["001.msg", "002.msg"])
        self.assertEqual(first["doorbell"], second["doorbell"])

    def test_fire_and_forget_is_one_record_per_delivery_id(self):
        one = self.send("fyi", "--fire-and-forget", "0123456789abcdef")["record"]
        self.assertEqual(self.send("fyi", "--fire-and-forget", "0123456789abcdef")["record"], one)
        self.assertNotEqual(self.send("fyi", "--fire-and-forget", "0123456789abcdee")["record"], one)
        self.assertTrue(fb_task_inbox.is_fire_and_forget(one))
        self.send("fyi", "--fire-and-forget", "x", code=2)

    def test_empty_message_refused(self):
        for text in ("", " \n "):
            self.assertFalse(self.send("-", stdin=text, code=2)["told"])
        self.assertFalse(os.path.exists(os.path.join(self.fc, "crew-inbox")))

    def test_an_unresolved_target_is_refused(self):
        for task, code in (("old", 3), ("next", 3), ("tests", 3), ("nobody", 3), ("../x", 2)):
            self.assertFalse(self.send("go on", task=task, code=code)["told"], task)
        self.assertFalse(os.path.exists(os.path.join(self.fc, "crew-inbox")))

    def test_unwritable_inbox_fails_loudly(self):
        with open(os.path.join(self.fc, "crew-inbox"), "w") as handle:
            handle.write("a file where the folder should be")
        self.assertIn("could not be written", self.send("go on", code=5)["error"])


if __name__ == "__main__":
    unittest.main()
