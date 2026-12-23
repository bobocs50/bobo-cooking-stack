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

test_fb_inbox_watch.py - the watchers' re-ring and escalation of an unread message. Run: python test_fb_inbox_watch.py

From tests/fm-task-inbox.test.sh, the watcher cases; a case keeps its name without "watcher". The crewmate is a stand-in that notes
each ring; the ladder is the real one. The same with a real pane and a real boat script: test_fb_crew.py
test_the_watcher_rings_again_until_it_is_read; with fc_watch.py as a program: LaptopWatcher below.
Left out: test_watcher_busy_bound_poll_loop (LaptopWatcher and test_fb_watch.py run the loops).
"""

import concurrent.futures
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
import fb_inbox_watch as watch  # noqa: E402
import fb_send  # noqa: E402
import fb_task_inbox  # noqa: E402
import fb_wake  # noqa: E402
import fb_wedge_alarm  # noqa: E402

FC_WATCH = os.path.join(HERE, "fc_watch.py")


class End(object):
    """The crewmate: what the watcher sees of it, and the rings it got."""
    name, task = "boat-1", "t1"

    def __init__(self):
        self.now_state, self.now_busy, self.question, self.code, self.rings, self.on_ring = "alive", False, False, 0, 0, None

    def state(self):
        return self.now_state

    def busy(self):
        return self.now_busy

    def deciding(self):
        return self.question

    def ring(self, record):
        self.rings += 1
        if self.on_ring:
            self.on_ring(record)
        return self.code, "it did not work" if self.code else ""


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp(prefix="fb-inbox-watch-"))
        self.addCleanup(shutil.rmtree, self.temp, True)
        self.state, self.config = os.path.join(self.temp, "state"), os.path.join(self.temp, "config")
        self.root = os.path.join(self.state, "crew-inbox")
        os.makedirs(self.state)
        os.makedirs(self.config)
        clean = {name: value for name, value in os.environ.items() if not name.startswith("FM_")}
        for patched in (mock.patch.dict(os.environ, dict(clean, FM_CONFIG_OVERRIDE=self.config, FM_WEDGE_ALARM_EXEC="discard"), clear=True),
                        mock.patch.object(fb_wedge_alarm, "LAST_EPOCH", [0.0])):
            patched.start()
            self.addCleanup(patched.stop)
        self.end, self.said, self.now = End(), [], time.time()

    def path(self, *parts):
        return os.path.join(self.root, "t1", *parts)

    def write(self, *args):
        return fb_task_inbox.write(self.root, "t1", "please continue", *args)

    def ack(self, record):
        os.replace(record, self.path("handled", os.path.basename(record)))

    def look(self, seconds=100, mark=True):
        """One check, `seconds` later; the reasons of its wakes. A new Inbox each time: nothing is kept in memory."""
        self.now += seconds
        wakes = watch.inbox_steer_check(self.state, fb_task_inbox.Inbox(self.root, "t1", self.now), self.end, self.said.append, self.now)
        for wake in wakes if mark else ():
            wake.mark()
        return [wake.reason for wake in wakes]

    def unwritable(self, name):
        """A folder in the place of a bookkeeping file: it can neither be written nor removed, for root too."""
        os.makedirs(self.path(name, "x"))


class Rings(Case):
    def test_rerings_idle_pane_quietly(self):
        record = self.write()
        self.assertEqual((self.look(10), self.end.rings), ([], 0), "within the grace")
        self.assertEqual((self.look(100), self.end.rings), ([], 1))
        self.assertEqual((self.look(30), self.end.rings), ([], 1), "the spacing")
        self.ack(record)
        self.assertEqual((self.look(500), self.end.rings), ([], 1), "the acknowledgement ends it")

    def test_escalates_once_after_budget(self):
        record = self.write()
        self.assertEqual([self.look() for _ in range(3)], [[], [], []])
        reasons = self.look(1)
        self.assertEqual((len(reasons), self.end.rings), (1, 3))
        self.assertIn("still unhandled after 3 doorbell delivery attempts", reasons[0])
        self.assertIn(record, reasons[0])
        self.assertEqual([self.look() for _ in range(3)], [[], [], []])

    def test_a_wake_that_was_not_marked_comes_again(self):
        """The wake is queued first, the marker second: a crash between them repeats it."""
        self.write()
        for _ in range(3):
            self.look()
        self.assertEqual([len(self.look(1, mark=False)), len(self.look(1)), len(self.look(1))], [1, 1, 0])

    def test_quiet_on_healthy_inbox(self):
        self.assertEqual((self.look(), self.end.rings), ([], 0))
        self.ack(self.write())
        self.assertEqual((self.look(), self.end.rings, self.said), ([], 0, []))

    def test_a_failed_or_skipped_ring_spends_the_budget_too(self):
        for code in (fb_send.SKIPPED, fb_send.FAILED):
            with self.subTest(code):
                record = self.write()
                self.end.code, self.end.rings = code, 0
                self.assertEqual([self.look() for _ in range(3)], [[], [], []])
                self.assertEqual((len(self.look(1)), self.end.rings), (1, 3))
                self.ack(record)

    def test_dead_pane_escalates_once_without_ringing(self):
        self.write()
        for state in ("dead", "missing"):
            self.end.now_state = state
            reasons = self.look()
            self.assertEqual((len(reasons), self.end.rings), (1, 0), state)
            self.assertIn("the doorbell was not typed; recover the worker", reasons[0])
            self.assertEqual(self.look(), [])
            os.remove(self.path(".escalated"))

    def test_dead_pane_ignores_stale_busy_state(self):
        self.write()
        self.end.now_state, self.end.now_busy = "dead", True
        self.assertIn("recover the worker", self.look()[0])

    def test_a_session_that_ends_during_the_ring_is_escalated(self):
        self.write()
        self.end.code = fb_send.ENDED
        self.assertIn("recover the worker", self.look()[0])

    def test_surfaces_unwritable_ladder(self):
        self.write()
        self.unwritable(".ring-state")
        reasons = self.look()
        self.assertEqual((len(reasons), self.end.rings), (1, 1), "after the doorbell")
        self.assertIn("steering-inbox ladder bookkeeping unwritable", reasons[0])

    def test_ack_silences_unwritable_ladder(self):
        self.write()
        self.unwritable(".ring-state")
        self.end.on_ring = self.ack
        self.assertEqual(self.look(), [])


class Busy(Case):
    def setUp(self):
        super().setUp()
        self.record = self.write()
        self.end.now_busy = True

    def test_waits_on_busy_pane(self):
        self.assertEqual(self.look(), [])
        reasons = self.look(30)
        self.assertEqual((len(reasons), self.end.rings), (1, 0))
        self.assertIn("stuck-busy after 2 consecutive busy-deferred due doorbells", reasons[0])
        self.assertEqual(self.look(), [])

    def test_busy_time_bound(self):
        open(os.path.join(self.config, "task-inbox-busy-bound"), "w").close()
        with mock.patch.dict(os.environ, FM_BUSY_TURN_MAX_SECS="600"):
            self.assertEqual([self.look() for _ in range(6)], [[]] * 6)
            reasons = self.look()
        self.assertIn("stuck-busy after 600s and 7 consecutive", reasons[0])
        self.assertEqual(self.end.rings, 0)

    def test_busy_time_bound_unreadable(self):
        open(os.path.join(self.config, "task-inbox-busy-bound"), "w").close()
        with mock.patch.dict(os.environ, FM_BUSY_TURN_MAX_SECS="an hour"):
            self.assertEqual((len(self.look()), len(self.look())), (1, 0), "once, instead of never")

    def test_busy_budget_resets_on_ring_and_ack(self):
        self.look()
        self.end.now_busy = False
        self.look()
        self.end.now_busy = True
        self.assertEqual((self.look(), self.end.rings), ([], 1), "one deferral after the ring, not the second in a row")
        self.ack(self.record)
        self.look()
        self.record = self.write()
        self.assertEqual(self.look(), [])

    def test_busy_bookkeeping_failure_surfaces(self):
        self.unwritable(".busy-state")
        reasons = self.look()
        self.assertIn("steering-inbox busy bookkeeping unwritable", reasons[0])
        self.assertEqual((self.end.rings, self.look()), (0, []))

    def test_nonbusy_reset_failure_escalates_once(self):
        self.unwritable(".busy-state")
        self.end.now_busy = False
        self.assertIn("cannot be reset after a non-busy check", self.look()[0])
        self.assertEqual(self.look(), [])


class Retry(Case):
    def setUp(self):
        super().setUp()
        open(os.path.join(self.config, "wait-no-turns"), "w").close()
        self.record = self.write(fb_task_inbox.FIRE_AND_FORGET)
        fb_task_inbox.mark_retry(self.root, "t1", self.record)

    def test_pays_fire_and_forget_retry_once(self):
        self.end.code = fb_send.FAILED
        self.assertEqual([self.look() for _ in range(5)], [[]] * 5)
        self.assertEqual(self.end.rings, 1, "once, whatever became of it")

    def test_holds_retry_while_the_worker_decides(self):
        self.end.question = True
        self.look()
        self.assertEqual(self.end.rings, 0)
        self.end.question = False
        self.look()
        self.assertEqual(self.end.rings, 1)

    def test_retry_keeps_a_newer_mark(self):
        newer = self.write(fb_task_inbox.FIRE_AND_FORGET)
        self.end.on_ring = lambda record: fb_task_inbox.mark_retry(self.root, "t1", newer)
        self.look()
        self.assertEqual(fb_task_inbox.first_line(self.path(".retry-ring")), "002.msg")

    def test_retry_ignores_busy_reset_failure(self):
        self.unwritable(".busy-state")
        self.assertEqual((self.look(), self.end.rings), ([], 1))

    def test_a_dead_session_spends_the_retry(self):
        self.end.now_state = "dead"
        self.assertEqual((self.look(), self.end.rings, os.path.exists(self.path(".retry-ring"))), ([], 0, False))


class Alarm(Case):
    def alarm(self, seconds):
        self.now += seconds
        return watch.raise_alarm(self.state, {"t1"}, self.said.append, self.now)

    def test_a_held_message_raises_the_alarm_after_the_limit(self):
        record = self.write()
        self.end.now_busy = True
        self.look()
        self.assertFalse(self.alarm(299))
        self.assertTrue(self.alarm(1))
        with open(os.path.join(self.state, fb_wedge_alarm.MARKER), encoding="utf-8") as handle:
            self.assertIn("t1: 001.msg (the worker is busy)", handle.read())
        self.assertFalse(self.alarm(200), "at most once per limit")
        self.assertTrue(self.alarm(100))
        self.end.now_busy = False
        os.remove(self.path(".busy-state"))
        fb_task_inbox.drop(self.path(".escalated"))
        self.look()
        self.assertEqual((self.end.rings, watch.read_held(self.state)), (1, {}), "rung: no longer held")
        self.assertFalse(self.alarm(1000))
        self.assertFalse(os.path.exists(os.path.join(self.state, fb_wedge_alarm.MARKER)))
        self.assertTrue(os.path.isfile(record))

    def test_a_message_that_was_rung_and_not_read_raises_none(self):
        self.write()
        self.look()
        self.assertFalse(self.alarm(5000), "delivered; the ladder escalates it")

    def test_boats_looked_at_together_lose_no_held_message(self):
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            list(pool.map(lambda n: watch.hold(self.state, "t%d" % n, "/x/001.msg", "why", self.now), range(12)))
        self.assertEqual(len(watch.read_held(self.state)), 12)

    def test_a_task_that_is_over_is_forgotten(self):
        watch.hold(self.state, "old", "/x/001.msg", "why", self.now)
        self.assertFalse(self.alarm(5000))
        self.assertEqual(watch.read_held(self.state), {})


class LaptopWatcher(Case):
    """fc_watch.py as a program with a crew.md: a due ring is the event doorbell, a spent budget the event unread."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.temp, "repo")
        self.fc = os.path.join(self.repo, ".firstclaude")
        self.root = os.path.join(self.fc, "crew-inbox")
        os.makedirs(self.fc)
        since = time.strftime("%Y-%m-%d %H:%M")
        with open(os.path.join(self.fc, "crew.md"), "w", encoding="utf-8") as handle:
            handle.write("# Crew\n\n## Tasks\n\n| Task | Kind | Crewmate | State | Worktree | Branch | Since | PR |\n|---|---|---|---|---|---|---|---|\n"
                         "| t1 | ship | edat-72 | working | - | - | %s | - |\n" % since)
        self.claude = os.path.join(self.temp, "claude")

    def watch(self):
        """(exit code, the event line) of one watcher whose clock starts now."""
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.claude, FM_TASK_INBOX_GRACE_SECS="0", FIRSTBOAT_HOME=os.path.join(self.temp, "home"))
        done = subprocess.run([sys.executable, FC_WATCH, "--repo", self.repo, "--interval", "0.2", "--max-minutes", "0.02", "--low-memory", "0"],
                              capture_output=True, encoding="utf-8", env=env, timeout=60)
        self.assertTrue(done.stdout, done.stderr)
        return done.returncode, json.loads(done.stdout.splitlines()[-1])

    def test_doorbell_then_unread_then_quiet(self):
        sent = fb_send.send(self.repo, "t1", "please continue\nin two lines")
        self.assertEqual((sent["to"], sent["record"]), ("edat-72", self.path("001.msg")))
        for _ in range(3):
            code, line = self.watch()
            self.assertEqual((code, line["event"], line["slugs"]), (21, "doorbell", ["t1"]))
            self.assertEqual(line["evidence"]["t1"], {"crewmate": "edat-72", "record": sent["record"], "doorbell": sent["doorbell"]})
        code, line = self.watch()
        self.assertEqual((code, line["event"]), (20, "unread"))
        self.assertIn("after 3 doorbell delivery attempts", line["evidence"]["t1"]["reason"])
        self.assertEqual(self.watch()[1]["event"], "timeout", "told once")
        self.assertEqual([row["kind"] for row in fb_wake.read_rows(self.fc)][-2:], ["unread", "timeout"])
        self.ack(sent["record"])
        self.assertEqual(self.watch()[1]["event"], "timeout")

    def test_a_dead_process_is_never_rung(self):
        fb_send.send(self.repo, "t1", "please continue")
        sample = {"slug": "t1", "crewmate": "edat-72", "pid": 1, "pid_alive": False}
        events, marks = watch.check_laptop(self.fc, sample, lambda: None, self.said.append, self.now + 100)
        self.assertEqual(([name for name, _ in events], len(marks)), (["unread"], 1))
        self.assertIn("recover the worker", events[0][1]["reason"])

    def test_an_inbox_that_cannot_be_read_does_not_end_the_watcher(self):
        fb_send.send(self.repo, "t1", "please continue")
        with mock.patch.object(watch, "inbox_steer_check", side_effect=PermissionError("no")):
            sample = {"slug": "t1", "crewmate": "edat-72", "pid": None, "pid_alive": None}
            self.assertEqual(watch.check_laptop(self.fc, sample, lambda: None, self.said.append, self.now), ([], []))
        self.assertIn("no", self.said[0])

    def test_a_session_that_writes_is_busy(self):
        fb_send.send(self.repo, "t1", "please continue")
        sample = {"slug": "t1", "crewmate": "edat-72", "pid": None, "pid_alive": None}

        def look(now, written):
            return [name for name, _ in watch.check_laptop(self.fc, sample, lambda: written, self.said.append, now)[0]]
        self.assertEqual(look(self.now + 100, self.now + 90), [])
        self.assertEqual(look(self.now + 200, self.now + 100), ["doorbell"], "quiet for the grace: it is rung")


if __name__ == "__main__":
    unittest.main()
