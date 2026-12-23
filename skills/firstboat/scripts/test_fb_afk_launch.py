#!/usr/bin/env python3
"""Tests of fb_afk_launch.py, ported from firstmate's tests/fm-afk-launch.test.sh (the units about entry, exit and quiet mode;
https://github.com/kunchenguid/firstmate, Copyright (c) 2026 Kun Chen, MIT License; the notice is in fb_afk_launch.py).
Run `python test_fb_afk_launch.py` (exit 0 or 1)."""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_afk_contract  # noqa: E402
import fb_afk_launch  # noqa: E402
import fb_afk_start  # noqa: E402
import fb_common  # noqa: E402
import fc_decisions  # noqa: E402
import fc_init  # noqa: E402


class Case(unittest.TestCase):
    """One firstboat folder and one project with a laptop crew, both in a temporary folder."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fb-afk-launch-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home, self.repo = os.path.join(self.root, "home"), os.path.join(self.root, "tally")
        os.makedirs(os.path.join(self.repo, ".firstclaude"))
        os.makedirs(self.home)
        fb_common.write_text(fc_decisions.path_of(self.repo), "\n".join(fc_init.DECISIONS))
        patched = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home, CLAUDE_CONFIG_DIR=os.path.join(self.root, "config"),
                                  FC_HOME=os.path.join(self.root, "mates"))
        patched.start()
        self.addCleanup(patched.stop)
        os.environ.pop("FB_AFK_MODE", None)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.record = fb_afk_contract.contract_path()

    def run_it(self, *args, module=fb_afk_launch, **env):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def flag(self):
        return fc_decisions.read_away(fc_decisions.away_path(self.repo))


class Entry(Case):
    def test_enter_records_the_posture_in_one_step_and_reads_the_words_back(self):
        words = "Merge the windows fix when it is green; $HOME `stays` as typed"
        code, out, _err = self.run_it("enter", "--words", words, "--expected-return", "2099-01-02T03:04:05Z")
        self.assertEqual(0, code)
        for part in ("hold-for-return only", "Away posture (recorded):", "expected return: 2099-01-02T03:04:05Z", "    " + words):
            self.assertIn(part, out)
        self.assertEqual(words, fb_afk_contract.read_words(self.record))
        self.assertEqual(words, self.flag()[1])

    def test_the_two_step_entry_is_retired_by_name(self):
        for name in ("propose", "confirm"):
            code, _out, err = self.run_it(name, "--words", "x")
            self.assertEqual(2, code)
            self.assertIn("retired with the wait-for-go gate", err)
        self.assertFalse(os.path.exists(self.record))

    def test_no_daemon_is_ever_launched(self):
        for name in ("start", "start-native"):
            code, _out, err = self.run_it(name)
            self.assertEqual(1, code)
            self.assertIn("no away daemon is launched here", err)

    def test_a_fresh_entry_clears_the_old_buffer_and_a_refresh_keeps_it(self):
        fb_afk_start.escalate_add("from an earlier session")
        self.run_it("enter", "--words", "first words")
        self.assertFalse(os.path.exists(fb_afk_start.buffer_path()))
        fb_afk_start.escalate_add("of this session")
        self.assertEqual(0, self.run_it("enter")[0])
        self.assertEqual("first words", self.flag()[1], "a refresh without words leaves the flag as it is")
        self.assertEqual("of this session\n", fb_common.read_text(fb_afk_start.buffer_path()))
        self.run_it("enter", "--words", "second words")
        self.assertEqual("second words", self.flag()[1])
        self.assertEqual("of this session\n", fb_common.read_text(fb_afk_start.buffer_path()))

    def test_entry_refuses_while_the_return_is_not_finished(self):
        fb_common.write_text(fb_afk_launch.gate_path(), "schema\tfb-afk-return.v1\n")
        code, _out, err = self.run_it("enter", "--words", "again")
        self.assertEqual(1, code)
        self.assertIn("return catch-up is still pending", err)
        self.assertFalse(os.path.exists(self.record))

    def test_a_flag_that_cannot_be_written_is_said(self):
        with mock.patch.object(fc_decisions, "away", side_effect=OSError("disk full")):
            code, _out, err = self.run_it("enter")
        self.assertEqual(1, code)
        self.assertIn("failed to write the away flag of tally", err)
        self.assertTrue(os.path.exists(self.record))

    def test_usage(self):
        self.assertEqual(0, self.run_it("--help")[0])
        for args in ((), ("stop", "now"), ("enter", "--nonsense")):
            self.assertEqual(2, self.run_it(*args)[0], args)


class Exit(Case):
    def test_stop_delivers_first_then_clears_the_flags_and_archives_the_record_last(self):
        self.run_it("enter", "--words", "words")
        fb_afk_start.escalate_add("one: blocked")
        order = []
        real_flush, real_away, real_command = fb_afk_start.escalate_flush, fc_decisions.away, fb_afk_contract.command

        def traced(name, real):
            def call(*args, **more):
                order.append((name, os.path.exists(self.record)))
                return real(*args, **more)
            return call

        with mock.patch.object(fb_afk_start, "escalate_flush", traced("flush", real_flush)), \
                mock.patch.object(fc_decisions, "away", traced("flag", real_away)), \
                mock.patch.object(fb_afk_contract, "command", traced("archive", real_command)):
            self.assertEqual(0, self.run_it("stop")[0])
        self.assertEqual([("flush", True), ("flag", True), ("archive", True)], order)
        self.assertFalse(os.path.exists(self.record))
        self.assertIsNone(self.flag())
        self.assertEqual(1, len(fb_afk_start.delivered(None)))
        self.assertEqual(0, self.run_it("stop")[0], "a second stop has nothing to do")

    def test_a_flag_that_stays_keeps_the_record_for_the_retry(self):
        self.run_it("enter")
        with mock.patch.object(fc_decisions, "away", side_effect=OSError("in use")):
            code, _out, err = self.run_it("stop")
        self.assertEqual(1, code)
        self.assertIn("the posture record stays for the retry", err)
        self.assertTrue(os.path.exists(self.record))
        self.assertEqual(0, self.run_it("stop")[0])

    def test_a_digest_that_fails_does_not_hold_the_exit(self):
        self.run_it("enter")
        fb_afk_start.escalate_add("one: blocked")
        with mock.patch.object(fb_afk_start, "inject", side_effect=OSError("disk full")):
            code, _out, err = self.run_it("stop")
        self.assertEqual(0, code)
        self.assertIn("not delivered (disk full)", err)
        self.assertTrue(os.path.exists(fb_afk_start.buffer_path()))


class Quiet(Case):
    def test_a_quiet_entry_writes_no_record(self):
        code, _out, err = self.run_it("enter", FB_AFK_MODE="quiet")
        self.assertEqual(3, code)
        self.assertIn("quiet mode writes no away-posture record here", err)
        self.assertFalse(os.path.exists(self.record))
        self.assertIsNone(self.flag())
        self.assertEqual(0, self.run_it("quiet-check")[0])

    def test_quiet_refuses_over_a_standing_away_record(self):
        self.run_it("enter")
        self.assertEqual(3, self.run_it("enter", FB_AFK_MODE="quiet")[0])
        code, out, _err = self.run_it("quiet-check")
        self.assertEqual(2, code)
        self.assertIn("run fb_afk_return.py", out)
        self.assertTrue(fb_afk_contract.away_present())


if __name__ == "__main__":
    unittest.main()
