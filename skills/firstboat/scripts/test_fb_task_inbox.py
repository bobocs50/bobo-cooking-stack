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

test_fb_task_inbox.py - the steering inbox and its ladder policy. Run: python test_fb_task_inbox.py

From tests/fm-task-inbox.test.sh, the library cases; a case keeps its name. The watcher cases are in test_fb_inbox_watch.py.
Left out: the ring cases on a pane (test_ring_*, test_herdr_*: fb_crew.py types, test_fb_crew.py holds them), and
test_idempotent_write_prefilters_history and _prefilter_error (they test the grep that Python does not need).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_task_inbox as inbox  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_task_inbox.py")


def age_path(path, seconds=10 ** 8):
    """Set the mtime well past any grace under test."""
    when = time.time() - seconds
    os.utime(path, (when, when))


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp(prefix="fb-task-inbox-"))
        self.addCleanup(shutil.rmtree, self.temp, True)
        self.root = os.path.join(self.temp, "inbox")
        self.config = os.path.join(self.temp, "config")
        os.makedirs(self.config)
        clean = {name: value for name, value in os.environ.items() if not name.startswith("FM_")}
        patched = mock.patch.dict(os.environ, dict(clean, FM_CONFIG_OVERRIDE=self.config), clear=True)
        patched.start()
        self.addCleanup(patched.stop)

    def path(self, *parts):
        return os.path.join(self.root, "t1", *parts)

    def ack(self, record):
        os.replace(record, self.path("handled", os.path.basename(record)))

    def write(self, text="please continue", *args):
        return inbox.write(self.root, "t1", text, *args)

    def due(self, now=None):
        return inbox.due_action(self.root, "t1", now)

    def pending(self):
        return [os.path.basename(path) for path in inbox.records(self.path())]


class Records(Case):
    def test_write_is_durable_and_exact(self):
        text = "line one\nline two with  spaces\n/slash body \u00e4\r\n--\n\n"
        first = self.write(text)
        self.assertEqual(first, self.path("001.msg"))
        self.assertEqual(inbox.body(first), text)
        second = self.write("no trailing newline")
        with open(second, "rb") as handle:
            raw = handle.read()
        self.assertTrue(raw.endswith(b"\n"), "a record ends with a newline")
        self.assertTrue(raw.startswith(b"schema=fm-task-inbox.v1\nat="))
        self.assertEqual(inbox.body(second), "no trailing newline")
        legacy = os.path.join(self.temp, "legacy.msg")
        with open(legacy, "wb") as handle:
            handle.write(b"schema=fm-task-inbox.v1\nat=2020-01-01T00:00:00Z\n--\nlegacy record without terminator")
        self.assertEqual(inbox.body(legacy), "legacy record without terminator")
        bell = inbox.doorbell_line(first)
        self.assertEqual(bell, inbox.doorbell_line(second), "every record of one inbox rings the same line")
        for words in ("Firstboat instruction waiting", "t1/*.msg", "numeric order", "handled/"):
            self.assertIn(words, bell)
        self.assertNotIn("\n", bell)
        self.ack(second)
        self.assertEqual(bell, inbox.doorbell_line(self.path("handled", "002.msg")))
        self.assertEqual([name for name in os.listdir(self.path()) if name.startswith(".staging")], [])

    def test_the_line_names_the_home_folder_as_a_tilde(self):
        record = self.write()
        with mock.patch.dict(os.environ, HOME=self.temp, USERPROFILE=self.temp):
            bell = inbox.doorbell_line(record)
        self.assertIn(" list ~/inbox/t1/*.msg,", bell)
        self.assertNotIn(self.temp, bell)

    @unittest.skipUnless(shutil.which("sh"), "no shell here")
    def test_doorbell_is_a_shell_noop(self):
        task = "x; touch marker; #'s space"
        record = inbox.write(self.root, task, "please continue")
        bell = inbox.doorbell_line(record)
        self.assertTrue(bell.startswith(": "))
        for shell in ("sh", "bash", "zsh"):
            if shutil.which(shell):
                done = subprocess.run([shell, "-c", bell], cwd=self.temp, capture_output=True, timeout=30)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""), shell)
        self.assertFalse(os.path.exists(os.path.join(self.temp, "marker")))
        self.assertTrue(os.path.isfile(record))

    @unittest.skipIf(os.name == "nt", "no such folder names on Windows")
    def test_doorbell_rejects_terminal_controls(self):
        for control in ("\x03", "\x1b"):
            record = inbox.write(self.root, control + "touch marker; #", "please continue")
            self.assertIsNone(inbox.doorbell_line(record))
            self.assertTrue(os.path.isfile(record))

    def test_idempotent_write_dedups_exact_body(self):
        def again(text):
            return inbox.write_idempotent(self.root, "t1", text)
        first = again("re-runnable steer\nsecond line")
        self.assertEqual((first, again("re-runnable steer\nsecond line")), (self.path("001.msg"),) * 2)
        self.assertEqual(self.pending(), ["001.msg"])
        self.assertEqual(again("re-runnable steer\nsecond line changed"), self.path("002.msg"))
        self.ack(first)
        self.assertEqual(again("re-runnable steer\nsecond line"), self.path("handled", "001.msg"), "an acknowledged one too")
        self.assertEqual(self.pending(), ["002.msg"])

    def test_idempotent_write_preserves_exact_bodies(self):
        """The bodies of test_idempotent_write_prefilter_preserves_exact_bodies: each its own record, each found again."""
        bodies = ["", "\n", "--", "a", "a\n", "a\n\n", "\na", "schema=fm-task-inbox.v1", "x\na"]
        first = [inbox.write_idempotent(self.root, "t1", text) for text in bodies]
        self.assertEqual(len(set(first)), len(bodies))
        self.assertEqual([inbox.write_idempotent(self.root, "t1", text) for text in bodies], first)
        other = inbox.write_idempotent(self.root, "t1", "a", inbox.FIRE_AND_FORGET)
        self.assertNotIn(other, first, "the delivery mode is part of the request")
        self.assertEqual(inbox.write_idempotent(self.root, "t1", "a", inbox.FIRE_AND_FORGET), other)

    def test_a_request_id_tells_equal_words_apart(self):
        one = inbox.write_idempotent(self.root, "t1", "go on", request="r-1")
        self.ack(one)
        self.assertEqual(inbox.write_idempotent(self.root, "t1", "go on", request="r-1"), self.path("handled", "001.msg"))
        self.assertEqual(inbox.write_idempotent(self.root, "t1", "go on", request="r-2"), self.path("002.msg"))
        self.assertEqual(inbox.body(self.path("002.msg")), "go on", "the id is not in the text")

    def test_idempotent_write_follows_concurrent_ack(self):
        first = inbox.write_idempotent(self.root, "t1", "steer")
        real = inbox.follow

        def moved(path):
            if os.path.exists(path) and path == first:
                self.ack(first)
            return real(path)
        with mock.patch.object(inbox, "follow", moved):
            self.assertEqual(inbox.write_idempotent(self.root, "t1", "steer"), self.path("handled", "001.msg"))
        self.assertEqual(self.pending(), [])

    def test_handled_mv_dedups_by_sequence(self):
        first, second = self.write("one"), self.write("two")
        self.ack(first)
        self.ack(second)
        self.assertEqual(self.write("three"), self.path("003.msg"), "an acknowledged sequence is never issued again")

    def test_concurrent_writers_never_clobber(self):
        jobs = [subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import fb_task_inbox as i; i.write(%r, 't1', sys.argv[1])"
                                  % (HERE, self.root), "message %d" % n]) for n in range(10)]
        self.assertEqual([job.wait(60) for job in jobs], [0] * 10)
        self.assertEqual(self.pending(), ["%03d.msg" % n for n in range(1, 11)])
        self.assertEqual({inbox.body(path) for path in inbox.records(self.path())}, {"message %d" % n for n in range(10)})

    def test_writer_retries_after_a_vanished_lock_collision(self):
        os.makedirs(self.path("handled"))
        lock = self.path(".seq.lock")
        open(lock, "w").close()
        timer = threading.Timer(0.4, os.remove, [lock])
        timer.start()
        self.assertEqual(self.write(), self.path("001.msg"))
        timer.join()

    def test_a_held_lock_fails_bounded_and_writes_nothing(self):
        os.makedirs(self.path("handled"))
        open(self.path(".seq.lock"), "w").close()
        with mock.patch.dict(os.environ, FM_TASK_INBOX_LOCK_WAIT_SECS="0"), self.assertRaises(inbox.NotWritten):
            self.write()
        self.assertEqual(self.pending(), [])

    def test_unwritable_inbox_fails(self):
        with open(self.root, "w") as handle:
            handle.write("a file where the folder should be")
        with self.assertRaises(inbox.NotWritten):
            self.write()


class Ladder(Case):
    def test_ladder_writes_ignore_vanished_inbox(self):
        record = self.write()
        shutil.rmtree(self.path())
        inbox.record_ring(self.root, "t1", record)
        inbox.record_escalated(self.root, "t1", record)
        self.assertEqual(inbox.record_busy(self.root, "t1", record), [0, 0])
        self.assertFalse(os.path.exists(self.path()))

    def test_fire_and_forget_records_never_enter_the_ladder(self):
        record = self.write("notice", inbox.FIRE_AND_FORGET)
        age_path(record)
        self.assertTrue(inbox.is_fire_and_forget(record))
        self.assertEqual((self.due()[0], inbox.oldest_unhandled(self.root, "t1")), ("quiet", None))
        ordinary = self.write("delivery=fire-and-forget\nin the text is not the header")
        age_path(ordinary)
        self.assertEqual(self.due()[:2], ["ring", ordinary])

    def test_fire_and_forget_retry_is_owed_once(self):
        open(os.path.join(self.config, "wait-no-turns"), "w").close()
        record = self.write("notice", inbox.FIRE_AND_FORGET)
        inbox.mark_retry(self.root, "t1", record)
        self.assertEqual(self.due()[0], "quiet", "within the grace")
        age_path(self.path(".retry-ring"))
        self.assertEqual(self.due()[:2], ["retry", record])
        inbox.clear_retry(self.root, "t1", self.path("009.msg"))
        self.assertEqual(self.due()[0], "retry", "a newer mark survives the ring of an older record")
        inbox.clear_retry(self.root, "t1", record)
        self.assertEqual(self.due()[0], "quiet")
        inbox.mark_retry(self.root, "t1", record)
        self.ack(record)
        self.due()
        self.assertFalse(os.path.exists(self.path(".retry-ring")), "an acknowledged record drops its mark")

    def test_fire_and_forget_retry_is_quiet_without_the_flag(self):
        record = self.write("notice", inbox.FIRE_AND_FORGET)
        inbox.mark_retry(self.root, "t1", record)
        age_path(self.path(".retry-ring"))
        self.assertEqual(self.due()[0], "quiet")
        self.assertTrue(os.path.exists(self.path(".retry-ring")))

    def test_ring_ladder_policy(self):
        self.assertEqual(self.due()[0], "quiet", "no inbox")
        record = self.write()
        sent = os.stat(record).st_mtime
        self.assertEqual(self.due(sent + 88)[0], "quiet", "within the grace")
        for count in range(3):
            now = sent + 100 * (count + 1)
            self.assertEqual(self.due(now), ["ring", record, 0])
            inbox.record_ring(self.root, "t1", record, now)
            if count < 2:
                self.assertEqual(self.due(now + 80)[0], "quiet", "the spacing holds")
        self.assertEqual(self.due(sent + 310), ["escalate", record, 3], "after the third attempt at once")
        inbox.record_escalated(self.root, "t1", record)
        self.assertEqual(self.due(sent + 9999)[0], "quiet", "escalated once")
        self.ack(record)
        self.assertEqual(self.due(sent + 9999)[0], "quiet")
        self.assertEqual([name for name in os.listdir(self.path()) if name in (".ring-state", ".escalated", ".busy-state")], [])
        fresh = self.write("next")
        age_path(fresh)
        self.assertEqual(self.due()[:2], ["ring", fresh], "a fresh ladder")

    def test_a_newer_oldest_message_starts_its_own_count(self):
        first, second = self.write("one"), self.write("two")
        for record in (first, second):
            age_path(record)
        for _ in range(3):
            inbox.record_ring(self.root, "t1", first)
        inbox.record_escalated(self.root, "t1", first)
        self.ack(first)
        self.assertEqual(self.due()[:2], ["ring", second])

    def test_busy_budget_is_durable(self):
        record = self.write()
        self.assertEqual(inbox.record_busy(self.root, "t1", record, 1000), [1, 1000])
        self.assertEqual(inbox.record_busy(self.root, "t1", record, 1060), [2, 1000])
        inbox.clear_busy(self.root, "t1")
        self.assertEqual(inbox.record_busy(self.root, "t1", record, 1100), [1, 1100])
        for since in ("", "0", "99999999999", "5000", "x"):    # test_watcher_busy_time_legacy_record
            inbox.put_line(self.path(".busy-state"), "001.msg\t4\t" + since)
            self.assertEqual(inbox.record_busy(self.root, "t1", record, 1200), [5, 1200], since)
        self.ack(record)
        self.assertEqual(inbox.record_busy(self.root, "t1", record, 1300), [0, 0])

    def test_limits(self):
        for text, want in (("9" * 30, 2), ("1000000000", 2), ("0", 2), ("000", 2), ("", 2), ("invalid", 2), ("1", 1), ("3", 3)):
            with mock.patch.dict(os.environ, FM_TASK_INBOX_BUSY_MAX=text):
                self.assertEqual(inbox.busy_max(), want, text)
        with mock.patch.dict(os.environ, FM_TASK_INBOX_GRACE_SECS="x", FM_TASK_INBOX_RING_MAX="-1"):
            self.assertEqual((inbox.grace_secs(), inbox.ring_max()), (90, 3))


class Command(Case):
    """What a boat runs: one step, one JSON line."""

    def call(self, *args, code=0):
        done = subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_write_and_the_steps(self):
        text = os.path.join(self.temp, "text")
        with open(text, "wb") as handle:
            handle.write("\u00fcber\r\nzwei".encode("utf-8"))
        where = ["--root", self.root, "--task", "t1"]
        first = self.call("write", *where, "--text-file", text, "--request", "r1")["value"]
        self.assertEqual((first["record"], inbox.body(first["record"])), (self.path("001.msg"), "\u00fcber\r\nzwei"))
        self.assertEqual(self.call("write", *where, "--text-file", text, "--request", "r1")["value"], first)
        age_path(first["record"])
        self.assertEqual(self.call("call", *where, "due_action")["value"], ["ring", first["record"], 0])
        self.call("call", *where, "record_ring", first["record"])
        self.assertEqual(self.call("call", *where, "due_action")["value"][0], "quiet")
        self.assertTrue(self.call("call", *where, "present", first["record"])["value"])

    def test_a_name_that_is_a_path_is_refused(self):
        for task in ("../x", "a/b", ".hidden", ""):
            self.assertFalse(self.call("call", "--root", self.root, "--task", task, "due_action", code=1)["ok"], task)


if __name__ == "__main__":
    unittest.main()
