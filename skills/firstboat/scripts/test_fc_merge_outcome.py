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

test_fc_merge_outcome.py - one outcome per merge, at the right place. Run: python test_fc_merge_outcome.py

From the merge outcome cases of tests/fm-pr-check-security.test.sh; a case keeps its name. The wake queue is the real one.
"""

import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_merge_outcome as merge  # noqa: E402
from fc_mate_testing import Bench, get, put  # noqa: E402

URL = "https://github.com/owner/repo/pull/7"


class Outcome(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bench = Bench(temp.name)
        self.main, self.mate = self.bench.main, self.bench.mate("ios")
        self.channel = os.path.join(self.main, "state", "ios.status")

    def report(self, home, origin="self", url=URL, task="login", **more):
        return merge.report(home, os.path.join(home, "state"), task, url, origin, **more)

    def lines(self):
        return [line.partition(" [at=")[0] + ":" + line.partition("]:")[2] for line in get(self.channel).splitlines()]

    def test_self_merge_and_poll_publish_one_outcome(self):
        self.assertEqual((self.report(self.mate), self.report(self.mate, "poll")), (0, 0))
        self.assertEqual(self.lines(), ["done [key=merged-login]: merged login " + URL])
        self.assertEqual(self.bench.rings(self.mate), [])
        self.assertEqual([row[:2] for row in self.bench.rings(self.main)], [("signal", "ios")])

    def test_merged_poll_reports_upward_from_a_secondmate_home_once(self):
        for _ in range(2):
            self.assertEqual(self.report(self.mate, "poll"), 0)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.bench.rings(self.mate), [("check", "merged-login-" + URL, "check: merge landed: login " + URL)])

    def test_a_caller_whose_event_is_the_wake_gets_no_second_one(self):
        self.assertEqual(self.report(self.mate, "poll", wake=False), 0)
        self.assertEqual((len(self.lines()), self.bench.rings(self.mate)), (1, []))

    def test_a_main_home_tells_its_captain_through_the_queue(self):
        self.assertEqual(self.report(self.main), 0)
        self.assertEqual(self.bench.rings(self.main), [("check", "merged-login-" + URL, "check: merge landed: login " + URL)])
        self.assertEqual(self.lines(), [])

    def test_different_merged_pr_for_same_task_is_not_absorbed(self):
        self.report(self.mate)
        self.assertEqual(self.report(self.mate, url=URL + "0"), 0)
        self.assertEqual([line.rsplit("/", 1)[1] for line in self.lines()], ["7", "70"])

    def test_merged_poll_retries_a_failed_upward_report(self):
        os.makedirs(self.channel)
        self.assertEqual(self.report(self.mate, "poll"), 1)
        self.assertFalse(os.path.exists(merge.mark_path(os.path.join(self.mate, "state"), "login")))
        os.rmdir(self.channel)
        self.assertEqual((self.report(self.mate, "poll"), len(self.lines())), (0, 1))

    def test_merged_poll_row_carries_the_merge_authority(self):
        for task, authority, end in (("a", "away", " away"), ("b", "external", " external"), ("c", "attended", ""), ("d", "", "")):
            self.assertEqual(self.report(self.mate, task=task, authority=authority), 0)
            self.assertTrue(self.lines()[-1].endswith("/pull/7" + end), self.lines()[-1])
        self.assertEqual(self.report(self.mate, authority="mine"), 2)

    def test_a_home_whose_role_cannot_be_read_says_so(self):
        put(os.path.join(self.mate, ".fc-secondmate-parent"), "schema=fc-secondmate-parent.v1\nroute=invalid\n")
        self.assertEqual(self.report(self.mate), 3)
        put(os.path.join(self.mate, ".fc-secondmate-home"), "../bad\n")
        self.assertEqual(self.report(self.mate), 3)

    def test_only_the_address_of_one_pull_request_is_taken(self):
        for good in (URL, URL + "/", "https://gitlab.example/group/sub/project/-/merge_requests/8", "https://gerrit.example/c/group/project/+/4201"):
            self.assertEqual(merge.pr_url(good), good.rstrip("/"))
        for bad in ("", None, "7", "https://github.com/owner/repo", URL + " " + URL, URL + "/files", "file:///owner/repo/pull/7"):
            self.assertEqual(merge.pr_url(bad), "")
            self.assertEqual(self.report(self.mate, url=bad), 2)
        self.assertEqual(self.report(self.mate, task="../x"), 2)
        self.assertEqual(self.report(self.mate, "guess"), 2)

    def test_two_at_once_write_one_line(self):
        codes = []
        threads = [threading.Thread(target=lambda: codes.append(self.report(self.mate))) for _ in range(4)]
        for one in threads:
            one.start()
        for one in threads:
            one.join(60)
        self.assertEqual((codes, len(self.lines())), ([0] * 4, 1))


if __name__ == "__main__":
    unittest.main()
