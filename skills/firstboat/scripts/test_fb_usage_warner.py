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

Tests for fb_usage_warner.py, from firstmate's tests/fm-usage-warner.test.sh. Run: python test_fb_usage_warner.py

It stays silent except at a genuine new crossing, and touches no real account, banner or login: quota-axi and osascript are stand-ins
in the test's own folder.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_common
import fb_usage_warner as warner

WARNER = os.path.join(HERE, "fb_usage_warner.py")
SEMANTICS = {"status": "known", "effectiveAvailability": [{"scope": "all_models", "status": "known", "effectivePercentRemaining": 0,
                                                           "runway": {"status": "through_reset"}}]}


def row(windows, **more):
    return dict({"provider": "claude", "windows": [{"id": key, "percentUsed": used} for key, used in windows.items()], "quotaSemantics": SEMANTICS}, **more)


@unittest.skipIf(os.name == "nt", "the stand-in programs are scripts with a #! line")
class Warner(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fb-usage-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home, self.bin = os.path.join(self.root, "home"), os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        self.env = mock.patch.dict(os.environ, {"FIRSTBOAT_HOME": self.home, "PATH": self.bin + os.pathsep + os.environ["PATH"]})
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("FB_CHECK_TIMEOUT", None)
        self.banners = []
        patcher = mock.patch.object(warner, "usage_warner_notify", self.banners.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def config(self, *lines):
        fb_common.write_text(warner.config_path(), "".join(line + "\n" for line in lines))

    def program(self, name, code):
        path = os.path.join(self.bin, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!%s\nimport json, os, sys, time\n%s\n" % (sys.executable, code))
        os.chmod(path, 0o755)

    def quota(self, windows, **snapshot):
        found = dict({"generatedAt": "t", "schemaVersion": 5, "providers": [row(windows)]}, **snapshot)
        self.program("quota-axi", "open(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\nprint(%r)" % (os.path.join(self.root, "argv"), json.dumps(found)))

    def asked(self):
        try:
            return fb_common.read_text(os.path.join(self.root, "argv"))
        except FileNotFoundError:
            return ""

    def check(self, windows=None):
        if windows is not None:
            self.quota(windows)
        return "\n".join(warner.action_check())

    def run_it(self, *args, **env):
        return subprocess.run([sys.executable, WARNER] + list(args), capture_output=True, encoding="utf-8", timeout=60, env=dict(os.environ, **env))

    def test_help_and_usage(self):
        done = self.run_it("--help")
        self.assertEqual(done.returncode, 0)
        self.assertIn("check", done.stdout)
        done = self.run_it("bogus")
        self.assertEqual(done.returncode, 2)
        self.assertIn("unknown action", done.stderr)

    def test_an_unconfigured_home_stays_silent(self):
        self.quota({"five_hour": 99})
        done = self.run_it("check", FB_CHECK_TIMEOUT="bogus")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertEqual(self.asked(), "")
        self.assertFalse(os.path.exists(self.home), "nothing is written")
        self.assertEqual(warner.board_lines(), [])
        self.config("sound:off", "# five_hour:80")
        self.assertEqual((self.check(), self.asked()), ("", ""))

    def test_config_keeps_only_valid_directives(self):
        self.config("# a comment line", "   ", "  five_hour:80  ", "seven_day:90", "model:fable:50", "bad-no-colon", "seven_day:not-a-number",
                    "seven_day:0", "seven_day:101", "five_hour:80")
        self.assertEqual(warner.config_thresholds(), [("five_hour", 80), ("seven_day", 90), ("model:fable", 50)])
        self.assertEqual(self.check({"five_hour": 85, "seven_day": 50, "model:fable": 60}),
                         "usage-warner: five_hour at 85% (>=80%); model:fable at 60% (>=50%)")
        self.assertEqual(len(self.banners), 1, "crossings of one read are one banner")

    def test_a_crossing_warns_once_stays_quiet_and_rearms(self):
        self.config("five_hour:80")
        self.assertEqual(self.check({"five_hour": 79.9}), "")
        self.assertEqual(self.check({"five_hour": 80}), "usage-warner: five_hour at 80% (>=80%)", "at the threshold")
        self.assertEqual(warner.board_lines(), ["Claude usage: five_hour is at 80% or more"])
        self.assertEqual(self.check({"five_hour": 95}), "")
        self.assertEqual(self.check({"five_hour": 50}), "")
        self.assertEqual(warner.board_lines(), [])
        self.assertEqual(self.check({"five_hour": 85.5}), "usage-warner: five_hour at 85.5% (>=80%)")
        self.assertEqual(self.banners, ["five_hour at 80% (>=80%)", "five_hour at 85.5% (>=80%)"])

    def test_tiers_on_one_window_each_warn(self):
        self.config("five_hour:80", "five_hour:95")
        self.assertEqual(self.check({"five_hour": 85}), "usage-warner: five_hour at 85% (>=80%)")
        self.assertEqual(self.check({"five_hour": 96}), "usage-warner: five_hour at 96% (>=95%)")
        self.assertEqual(warner.board_lines(), ["Claude usage: five_hour is at 95% or more"])
        self.assertEqual(self.check({"five_hour": 97}), "")
        self.assertEqual(self.check({"five_hour": 90}), "")
        self.assertEqual(self.check({"five_hour": 96}), "usage-warner: five_hour at 96% (>=95%)")

    def test_a_window_the_account_does_not_return(self):
        self.config("model:opus:80")
        self.assertEqual(self.check({"five_hour": 99}), "")
        self.assertEqual(self.check({"model:opus": 85}), "usage-warner: model:opus at 85% (>=80%)")
        self.assertEqual(self.check({"five_hour": 10}), "")
        self.assertEqual(self.check({"model:opus": 86}), "", "missing once is not a reading below the threshold")

    def test_the_read_never_asks_for_a_login(self):
        self.config("five_hour:80")
        self.check({"five_hour": 10})
        self.assertEqual(self.asked(), "--provider claude --json --full --no-credential-refresh\n")

    def test_schema_6_reads_the_default_account(self):
        self.config("five_hour:80")
        self.quota({}, schemaVersion=6, providers=[row({"five_hour": 10}, accountKey="other"), row({"five_hour": 90}, accountKey="default")])
        self.assertEqual(self.check(), "usage-warner: five_hour at 90% (>=80%)")

    def test_a_failure_is_reported_once_until_it_changes(self):
        self.config("five_hour:80")
        with mock.patch.dict(os.environ, {"PATH": self.bin}):
            self.assertEqual(self.check(), "usage-warner: quota-axi is not installed")
            self.assertEqual(self.check(), "")
        self.assertEqual(warner.board_lines(), ["Claude usage is not read: quota-axi is not installed"])
        for code, words in (("print('not json at all')", "returned an unexpected response shape"), ("sys.exit(3)", "read failed")):
            self.program("quota-axi", code)
            self.assertEqual(self.check(), "usage-warner: quota-axi " + words)
        self.assertEqual(self.check({}), "usage-warner: quota-axi returned no usable claude windows")
        self.assertEqual(self.check({"five_hour": 10}), "")
        self.assertEqual(warner.board_lines(), [])

    def test_a_slow_read_ends_inside_the_watcher_s_bound(self):
        self.config("five_hour:80")
        self.program("quota-axi", "import subprocess\nsubprocess.run(['sleep', '60'])")     # a child holds the pipe
        started = time.time()
        with mock.patch.dict(os.environ, {"FB_CHECK_TIMEOUT": "5"}):
            self.assertEqual(self.check(), "usage-warner: quota-axi read did not finish within the 2s budget")
        self.assertLess(time.time() - started, 5)
        with mock.patch.dict(os.environ, {"FB_CHECK_TIMEOUT": "2"}):
            self.assertIn("not measured", self.check())
        self.assertIn("not measured", fb_common.read_text(warner.record_path()))

    def test_overlapping_checks_warn_once(self):
        self.config("five_hour:80")
        self.quota({"five_hour": 90})
        with fb_common.locked(warner.record_path()):
            self.assertEqual(self.check(), "", "the holder is doing this read")
        self.assertEqual(self.asked(), "")
        self.assertIn("five_hour at 90%", self.check())

    def boat_says(self, line):
        fb_common.write_text(os.path.join(self.home, "watch.json"), json.dumps({"last": 1.0, "boats": {"bx_1": {"reported": {"usedup": line}}, "bx_2": {"reported": {}}}}))

    def test_a_boat_s_used_up_limit_counts_where_the_read_has_nothing(self):
        self.config("model:fable:90", "five_hour:80", "seven_day:90")
        self.boat_says("You've hit your Fable limit, resets 3pm")
        self.assertEqual(self.check({"five_hour": 10}), "usage-warner: model:fable at 100% (>=90%)")
        self.assertEqual(self.check({"model:fable": 5}), "", "the account's own number wins over an old screen")
        self.program("quota-axi", "sys.exit(1)")
        self.boat_says("You've hit your session limit")
        self.assertEqual(self.check(), "usage-warner: quota-axi read failed\nusage-warner: five_hour at 100% (>=80%)")
        self.assertEqual(self.check(), "")
        self.boat_says("You've hit your weekly limit")
        self.assertEqual(self.check(), "usage-warner: seven_day at 100% (>=90%)")
        fb_common.write_text(os.path.join(self.home, "watch.json"), "[1]")
        self.assertEqual(warner.boats_used_up(), {})

    def test_the_command_prints_the_crossing(self):
        self.config("five_hour:80")
        self.quota({"five_hour": 92})
        self.program("osascript", "")
        self.assertEqual(self.run_it("check").stdout, "usage-warner: five_hour at 92% (>=80%)\n")
        self.assertEqual(self.run_it().stdout, "")
        self.assertEqual(self.run_it("board").stdout, "Claude usage: five_hour is at 80% or more\n")


@unittest.skipIf(os.name == "nt", "the stand-in program is a script with a #! line")
class Banner(unittest.TestCase):
    def test_the_banner_is_silent_and_only_on_macos(self):
        calls = []
        with mock.patch.object(warner, "fm_run_timed", lambda seconds, argv: calls.append(argv) or (0, "", "")), \
                mock.patch.object(warner.shutil, "which", lambda name: "/usr/bin/" + name):
            with mock.patch.object(warner.sys, "platform", "linux"):
                self.assertFalse(warner.usage_warner_notify("x"))
            with mock.patch.object(warner.sys, "platform", "darwin"):
                self.assertTrue(warner.usage_warner_notify('five_hour "at" 85%'))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][-1], 'five_hour "at" 85%', "an argument, never part of the script")
        self.assertIn("Firstboat: Claude usage", " ".join(calls[0]))
        self.assertNotIn("sound name", " ".join(calls[0]))


if __name__ == "__main__":
    unittest.main()
