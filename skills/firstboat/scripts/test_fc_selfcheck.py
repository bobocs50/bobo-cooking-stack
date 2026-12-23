#!/usr/bin/env python3
"""Tests of fc_selfcheck.py: the live checks for real, and that a broken piece is red. Run: python test_fc_selfcheck.py

The test suites are never started from here (run_tests.py runs this file): their output is made up.
"""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_selfcheck as tool  # noqa: E402

GREEN = "71 files, 900 tests, 12 skipped, 0 files failed\n0 files failed in the fb part, 80 firstclaude jobs, firstclaude part green; 60.0 s in all\n"
RED = "FAIL test_fb_x.py::A.test_b      1.0 s  red again when run alone\n71 files, 900 tests, 0 skipped, 1 files failed\n1 files failed, 80 firstclaude jobs\n"


class SelfCheck(unittest.TestCase):
    def main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = tool.main(list(args))
        return code, out.getvalue().splitlines()

    def broken(self, script, result):
        """The live checks with one script that answers with result instead."""
        real = tool.run
        with mock.patch.object(tool, "run", lambda env, name, *args, **more: result if name == script else real(env, name, *args, **more)):
            return self.main("--live")

    def test_the_live_checks_are_green_and_leave_nothing_behind(self):
        with tempfile.TemporaryDirectory(prefix="fc-self-") as temp:
            env = dict(os.environ, TMPDIR=temp, TEMP=temp, TMP=temp, FIRSTBOAT_HOME=os.path.join(temp, "mine"), CLAUDE_CONFIG_DIR=os.path.join(temp, "config"))
            done = subprocess.run([sys.executable, os.path.join(HERE, "fc_selfcheck.py"), "--live"], env=env, capture_output=True, encoding="utf-8", timeout=300)
            self.assertEqual((0, ""), (done.returncode, done.stderr), done.stdout)
            self.assertEqual([], os.listdir(temp), "the user's own folders are not touched")
        lines = done.stdout.splitlines()
        self.assertRegex(lines[0], r"^system: \S+ .*Python 3\.")
        self.assertEqual(["session lock", "Stop hook", "wake queue", "mailbox"], [re.match(r"green  (.+?)  ", line).group(1) for line in lines[1:-1]])
        self.assertEqual("all green", lines[-1])

    def test_a_broken_piece_is_red_and_the_others_still_run(self):
        for script, result, name in (("fc_session_lock.py", (0, "lock: held by nobody", ""), "session lock"), ("fc_autoarm.py", (2, "", "woken"), "Stop hook"),
                                     ("fb_wake.py", (0, '{"ok": true, "seq": 1, "rows": []}', ""), "wake queue"), ("fb_inbox.py", (4, "", "cannot read"), "mailbox")):
            code, lines = self.broken(script, result)
            self.assertEqual((1, "red: " + name), (code, lines[-1]), lines)
            self.assertEqual(3, sum(line.startswith("green") for line in lines), lines)

    def test_the_suites_are_one_line_with_their_counts(self):
        for code, out, color, words in ((0, GREEN, "green", "900 fb tests, 12 skipped here, 80 fc jobs"), (1, RED, "red", "test_fb_x.py::A.test_b"),
                                        (0, "", "red", "no output")):
            with mock.patch.object(tool, "LIVE", ()), mock.patch.object(tool.subprocess, "run", return_value=mock.Mock(returncode=code, stdout=out)) as ran:
                result, lines = self.main()
            self.assertEqual("run_tests.py", os.path.basename(ran.call_args[0][0][1]))
            self.assertEqual(0 if color == "green" else 1, result)
            line = next(line for line in lines if line.startswith(color + " "))
            self.assertIn("tests", line)
            self.assertIn(words, line)


if __name__ == "__main__":
    unittest.main()
