#!/usr/bin/env python3
"""Tests of fb_afk_start.py, ported from firstmate's tests/fm-daemon.test.sh (the digest cases) and tests/fm-afk-launch.test.sh (the stale
artifacts; https://github.com/kunchenguid/firstmate, Copyright (c) 2026 Kun Chen, MIT License; the notice is in fb_afk_start.py).
Run `python test_fb_afk_start.py` (exit 0 or 1)."""

import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_afk_contract  # noqa: E402
import fb_afk_start  # noqa: E402
import fb_common  # noqa: E402
import fb_inbox  # noqa: E402
import fb_wake  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="fb-afk-start-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patched = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home)
        patched.start()
        self.addCleanup(patched.stop)

    def enter(self):
        fb_afk_contract.command("enter", [])

    def buffered(self):
        path = fb_afk_start.buffer_path()
        return fb_common.read_text(path) if os.path.exists(path) else ""

    def digests(self):
        return [note["text"] for note in fb_afk_start.delivered(None)]

    def backdate(self, seconds):
        fb_common.write_text(fb_afk_start.buffer_path() + ".since", "%d\n" % (time.time() - seconds))

    def run_it(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fb_afk_start.main(list(args))
        return code, out.getvalue() + err.getvalue()


class Digest(Case):
    def test_escalations_batch_into_one_digest_in_the_mailbox_with_one_wake_row(self):
        fb_afk_start.escalate_add("event A: done: PR 1")
        fb_afk_start.escalate_add("event B: done\nwith a second line")
        self.assertEqual((True, ""), fb_afk_start.escalate_flush())
        self.assertEqual(["Supervisor escalate (2 event(s)): event A: done: PR 1 | event B: done - with a second line (held for the captain's return)"], self.digests())
        self.assertEqual(["note"], [row["kind"] for row in fb_wake.read_rows(self.home)])
        self.assertEqual("", self.buffered())
        self.assertFalse(os.path.exists(fb_afk_start.buffer_path() + ".since"))
        self.assertEqual((True, ""), fb_afk_start.escalate_flush(), "an empty buffer is nothing to do")
        self.assertEqual(1, len(self.digests()))

    def test_the_batch_waits_from_its_first_event_not_from_its_last(self):
        self.enter()
        fb_afk_start.escalate_add("event A")
        fb_afk_start.tick()
        self.assertEqual([], self.digests(), "a young batch waits")
        self.backdate(100)
        fb_afk_start.escalate_add("event B")
        fb_afk_start.tick()
        self.assertIn("event A | event B", self.digests()[0])
        self.assertEqual("", self.buffered())

    def test_a_tick_delivers_nothing_while_nobody_is_away(self):
        fb_afk_start.escalate_add("left over")
        self.backdate(1000)
        fb_afk_start.tick()
        self.assertEqual([], self.digests())
        self.assertEqual("left over\n", self.buffered())

    def test_an_oversized_digest_is_bounded_and_the_full_text_is_kept(self):
        for name in "abc":
            fb_afk_start.escalate_add("secondmate-%s.status: %s" % (name, "done: caf\u00e9 fix shipped, PR https://x/y/pull/1 ; " * 1300))
        fb_afk_start.escalate_add("secondmate-a.status: needs-decision [key=pick]: pick A or B")
        whole = self.buffered()
        self.assertGreater(len(whole.encode("utf-8")), 131071)
        self.assertEqual((True, ""), fb_afk_start.escalate_flush())
        [digest] = self.digests()
        self.assertLessEqual(len(digest.encode("utf-8")), 16384)
        self.assertEqual(1, len(digest.splitlines()))
        self.assertIn("Supervisor escalate (4 event(s)): secondmate-a.status: done:", digest)
        self.assertIn("secondmate-a.status: needs-decision [key=pick]: pick A or B", digest)
        self.assertRegex(digest, r"\[\+[0-9]+ bytes\]")
        self.assertNotIn("\ufffd", digest)
        full = re.search(r"full text of every event: (.*?)\) \(held", digest).group(1)
        self.assertEqual(whole, fb_common.read_text(full))
        self.assertEqual("", self.buffered())

    def test_a_cut_never_splits_a_character(self):
        body, bounded = fb_afk_start.escalate_digest_body(["\u20ac" * 1000])
        self.assertTrue(bounded)
        self.assertEqual("\u20ac" * 682 + " [+954 bytes]", body)

    def test_a_digest_past_its_budget_counts_the_events_it_left_out(self):
        for number in range(1, 21):
            fb_afk_start.escalate_add("event %d: %s" % (number, "x" * 1000))
        fb_afk_start.escalate_flush()
        [digest] = self.digests()
        self.assertIn("Supervisor escalate (20 event(s)): event 1: x", digest)
        more = int(re.search(r" \| \+([0-9]+) more event\(s\)", digest).group(1))
        self.assertEqual(20, more + len(re.findall(r"event [0-9]+: x", digest)))


class Trouble(Case):
    def test_a_failed_delivery_keeps_the_buffer_reuses_its_full_text_and_raises_the_wedge_marker(self):
        self.enter()
        fb_afk_start.escalate_add("blocked: " + "waiting on review ; " * 300)
        before = self.buffered()
        self.backdate(100)
        with mock.patch.object(fb_inbox, "note", side_effect=OSError("disk full")):
            fb_afk_start.tick()
            self.assertFalse(os.path.exists(fb_afk_start.wedge_path()), "the first failures are not yet an alarm")
            self.backdate(600)
            for _ in range(2):
                fb_afk_start.tick()
        self.assertEqual(before, self.buffered())
        self.assertRegex(fb_common.read_text(fb_afk_start.wedge_path()), r"^fb away-mode inject WEDGED: 60[0-9]s undelivered as of .*disk full\n$")
        self.assertLessEqual(len(os.listdir(fb_afk_start.state_file(fb_afk_start.ESCALATE_FULL_DIR))), 2, "one file for each batch, not one for each try")
        fb_afk_start.tick()
        self.assertEqual(1, len(self.digests()))
        self.assertFalse(os.path.exists(fb_afk_start.wedge_path()), "a delivery ends the alarm")

    def test_a_retry_after_a_crash_behind_the_note_is_the_same_note(self):
        fb_afk_start.escalate_add("event A")
        with mock.patch.object(fb_afk_start, "remove", side_effect=OSError("killed here")):
            self.assertFalse(fb_afk_start.escalate_flush()[0])
        self.assertEqual((True, ""), fb_afk_start.escalate_flush())
        self.assertEqual(1, len(self.digests()))
        self.assertEqual(1, len(fb_wake.read_rows(self.home)))

    def test_a_fresh_entry_clears_the_buffer_and_never_the_queue(self):
        fb_wake.append(self.home, "report", "boat-1", "{}")
        fb_afk_start.escalate_add("from an earlier session")
        fb_common.write_text(fb_afk_start.wedge_path(), "old\n")
        fb_afk_start.clear_stale_artifacts()
        self.assertEqual("", self.buffered())
        self.assertFalse(os.path.exists(fb_afk_start.wedge_path()))
        self.assertEqual(1, len(fb_wake.read_rows(self.home)))
        fb_afk_start.clear_stale_artifacts()


class Command(Case):
    def test_escalate_is_for_an_absent_owner_only(self):
        code, said = self.run_it("escalate", "one: blocked")
        self.assertEqual(1, code)
        self.assertIn("the captain is here", said)
        self.enter()
        self.assertEqual(0, self.run_it("escalate", "one: blocked")[0])
        self.assertEqual("one: blocked\n", self.buffered())
        self.assertEqual(0, self.run_it("flush")[0])
        self.assertEqual(1, len(self.digests()))
        with mock.patch.dict(os.environ, FB_ESCALATE_BATCH_SECS="0"):
            self.run_it("escalate", "two: blocked")
        self.assertEqual(2, len(self.digests()), "a batch time of 0 delivers at once")

    def test_usage(self):
        self.assertEqual(0, self.run_it("--help")[0])
        for args in ((), ("escalate",), ("escalate", " "), ("nonsense",)):
            self.assertEqual(2, self.run_it(*args)[0], args)

    def test_a_login_in_an_event_is_hidden(self):
        fb_afk_start.escalate_add("one: blocked: token=ghp_abcdefghijklmnopqrstuvwx1234")
        self.assertNotIn("ghp_", self.buffered())


if __name__ == "__main__":
    unittest.main()
