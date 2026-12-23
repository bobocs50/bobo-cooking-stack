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

Tests for fb_watch_ticks.py, from firstmate's tests/fm-watch-open-decisions.test.sh and the heartbeat cases of
tests/fm-progress-sweep.test.sh. Run: python test_fb_watch_ticks.py

Made-up homes in a temp folder and a made-up clock: no boat, no terminal, no network, no quota-axi.
"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_common
import fb_usage_warner
import fb_wake
import fb_watch_ticks as ticks
import fc_parent_channel
import fc_tasks_axi
from fb_common import stamp

SETTINGS = ("FB_OPEN_DECISION_OVERDUE_SECS", "FB_OPEN_DECISION_BACKOFF_MAX_SECS", "FB_HEARTBEAT", "FB_HEARTBEAT_MAX", "FB_CHECK_INTERVAL",
            "FB_PROGRESS_SWEEP_TIMEOUT_SECS", "FB_PROGRESS_GRACE_SECS", "FC_STATE_OVERRIDE", "FC_DATA_OVERRIDE", "FC_CONFIG_OVERRIDE")


class Home(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fb-ticks-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home, self.mate = os.path.join(self.root, "firstboat"), os.path.join(self.root, "crew")
        self.repo = os.path.join(self.root, "proj")
        self.fc = os.path.join(self.repo, ".firstclaude")
        patcher = mock.patch.dict(os.environ, {"FIRSTBOAT_HOME": self.home, "CLAUDE_CONFIG_DIR": os.path.join(self.root, "cfg"), "FC_HOME": self.mate})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in SETTINGS:
            os.environ.pop(name, None)
        self.now = int(time.time())
        for folder in (self.home, os.path.join(self.mate, "state"), os.path.join(self.mate, "data"), self.fc):
            os.makedirs(folder)

    def flag(self, name, text=""):
        fb_common.write_text(os.path.join(self.home, "config", name), text)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def queued(self, folder=None):
        return [(row["key"], row["payload"]) for row in fb_wake.read_rows(folder or self.home) if row["kind"] == "check"]

    def boats(self, seconds=0, **looks):
        self.now += seconds
        return ticks.boats(looks, self.now)

    def crew(self, seconds=0):
        self.now += seconds
        return ticks.crew(self.repo, self.now)

    def task(self, slug, now="working", ago=7200, **more):
        with fb_common.change() as state:
            state["tasks"].append(dict({"slug": slug, "kind": "ship", "project": "demo", "state": now, "ask": "a", "steps": [], "out_of_scope": [],
                                        "done_when": "d", "proof": "p", "waits_on": [], "boat": None, "commit": None,
                                        "history": ["%s -> %s" % (stamp(self.now - ago), now)], "created": stamp(self.now - ago)}, **more))

    def decide(self, ident, slug, ago, now="open"):
        with fb_common.change() as state:
            state["decisions"].append({"id": ident, "task": slug, "question": "which", "recommendation": "", "state": now,
                                       "asked": stamp(self.now - ago), "answer": "", "answered": ""})

    def crew_md(self, *tasks, backlog=()):
        lines = ["# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
        lines += ["| %s | ship | one | - | - | %s | 2026-01-01 10:00 |  |" % row for row in tasks]
        lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|"] + ["| %s | ship | order | nothing |" % one for one in backlog]
        self.write(os.path.join(self.fc, "crew.md"), "\n".join(lines) + "\n")

    def decisions_md(self, *rows):
        self.write(os.path.join(self.fc, "decisions.md"), "# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
                   + "".join("| %s | %s | t | q | %s | %s |  |\n" % (ident, time.strftime("%Y-%m-%d %H:%M", time.localtime(self.now - ago)), state, answer)
                             for ident, ago, state, answer in rows))


# ---------------------------------------------------------------- open decisions: firstmate's cases, on a status log

class Reminders(Home):
    def setUp(self):
        super().setUp()
        self.flag("open-decision-reminders")
        os.environ.update(FB_OPEN_DECISION_OVERDUE_SECS="100", FB_OPEN_DECISION_BACKOFF_MAX_SECS="400")
        self.now = 1000000

    def log(self, name, *lines, kind="ship"):
        self.write(os.path.join(self.mate, "state", name + ".meta"), "kind=%s\n" % kind)
        return self.write(os.path.join(self.mate, "state", name + ".status"), "".join(line + "\n" for line in lines))

    def tick(self, seconds=0):
        """The line of one tick, "" for none."""
        said = self.crew(seconds)
        self.assertLessEqual(len(said), 1)
        return said[0] if said else ""

    def overdue(self, name, key, age):
        return "check: open decision overdue: %s key=%s age=%ds" % (name, key, age)

    def test_without_the_file_nothing_is_said_or_written(self):
        os.remove(os.path.join(self.home, "config", "open-decision-reminders"))
        self.log("a", "needs-decision [key=x] [at=1]: which")
        self.decisions_md(("D1", 5000, "open", ""))
        self.decide("D1", "a", 5000)
        self.assertEqual((self.tick(), self.boats()), ("", []))
        self.assertEqual(sorted(os.listdir(self.fc)), ["decisions.md"])
        self.assertFalse(os.path.exists(os.path.join(self.home, ".open-decision-reminders")))

    def test_the_oldest_first_and_each_key_backs_off_on_its_own_up_to_the_cap(self):
        self.log("a", "needs-decision [key=old] [at=%d]: x" % (self.now - 300), "blocked [key=new] [at=%d]: y" % (self.now - 200))
        self.assertEqual(self.tick(), self.overdue("a", "old", 300))
        self.assertEqual(self.tick(), self.overdue("a", "new", 200))
        self.assertEqual(self.tick(99), "")
        self.assertEqual(self.tick(1), self.overdue("a", "old", 400))
        self.assertEqual(self.tick(), self.overdue("a", "new", 300))
        told = []
        for _ in range(130):
            line = self.tick(10)
            if "key=old" in line:
                told.append(self.now - 1000000)
        self.assertEqual(told, [300, 700, 1100], "200 after the second one, then every 400")
        self.assertEqual(self.queued(self.fc)[0], ("open-decision:a:old", self.overdue("a", "old", 300)))

    def test_numbers_as_names_stay_apart(self):
        for name in ("1", "01"):
            self.log(name, "needs-decision [key=1] [at=%d]: x" % (self.now - 300), "needs-decision [key=01] [at=%d]: y" % (self.now - 300))
        self.assertEqual(len(set(self.tick() for _ in range(4))), 4)
        self.assertEqual(self.tick(), "")

    def test_a_resolution_stops_and_a_later_question_starts_fresh(self):
        opened = "needs-decision [key=x] [at=%d]: which" % (self.now - 300)
        path = self.log("a", opened)
        self.assertTrue(self.tick())
        self.log("a", opened, "resolved [key=x] [at=%d]: ok" % self.now)
        self.assertEqual(self.tick(500), "")
        with open(os.path.join(self.mate, "state", ".open-decision-reminders"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("needs-decision [key=x] [at=%d]: which\n" % self.now)
        self.assertEqual(self.tick(99), "")
        self.assertEqual(self.tick(1), self.overdue("a", "x", 100))

    def test_a_same_text_reopen_between_two_ticks_is_a_new_one(self):
        first = "needs-decision [key=x] [at=%d]: which" % (self.now - 300)
        self.log("a", first)
        self.assertTrue(self.tick())
        self.log("a", first, "resolved [key=x] [at=%d]: ok" % self.now, "needs-decision [key=x] [at=%d]: which" % self.now)
        self.assertEqual(self.tick(99), "")
        self.assertEqual(self.tick(1), self.overdue("a", "x", 100))

    def test_waits_and_holds_are_exempt(self):
        opened = "needs-decision [key=x] [at=%d]: which" % (self.now - 300)
        self.log("paused", opened, "paused [key=ci] [at=%d]: ci" % self.now)
        self.log("moved", opened, "needs-decision [key=y] [at=1]: z", "captain-held [key=x] [at=%d]: handed over" % self.now)
        self.assertEqual(self.tick(), "")
        self.log("open", opened)
        with mock.patch("fc_captain_hold.open_call", lambda home, task: {"open": task == "open"}):
            self.assertEqual(self.tick(), "")
        self.assertEqual(self.tick(), self.overdue("open", "x", 300))

    def test_a_relayed_captain_hold_waits_for_its_date(self):
        day = time.strftime("%Y-%m-%d", time.gmtime(self.now + 86400))
        midnight = ticks.utc_midnight(day)
        at = self.now - 300
        self.log("mate", "needs-decision [key=captain-hold-1] [at=%d]: x until=2000-01-01" % at,
                 "needs-decision [key=captain-hold-2] [until=%s] [at=%d]: y" % (day, at), kind="secondmate")
        self.assertEqual(self.tick(), "")
        self.now = midnight - 1
        self.assertEqual(self.tick(), "")
        self.assertEqual(self.tick(1), self.overdue("mate", "captain-hold-2", midnight - at))
        self.log("mate", "needs-decision [key=captain-hold-3] [until=soon] [at=%d]: y" % self.now, kind="secondmate")
        self.assertEqual(self.tick(100), self.overdue("mate", "captain-hold-3", 100))

    def test_a_republish_keeps_the_age_only_when_nothing_changed(self):
        first = "needs-decision [key=x] [at=%d]: which" % (self.now - 300)
        self.log("a", first)
        self.assertTrue(self.tick())
        self.log("a", first, "needs-decision [key=x] [at=%d]: which" % self.now)
        self.assertEqual(self.tick(99), "")
        self.assertEqual(self.tick(1), self.overdue("a", "x", 400))
        for changed in ("blocked [key=x] [at=%d]: which", "needs-decision [key=x] [at=%d]: another"):
            self.log("a", first, changed % self.now)
            self.assertEqual(self.tick(99), "")
            self.assertEqual(self.tick(1), self.overdue("a", "x", 100))

    def test_a_republish_takes_the_newest_date(self):
        path = self.log("a", "needs-decision [key=k] [until=2030-01-01] [at=5]: x", "needs-decision [key=k] [until=2031-01-01] [at=9]: x")
        self.assertEqual([row[4:] for row in fc_parent_channel.fold_timed(path)], [(5, "2031-01-01")])

    def test_no_time_or_no_key_has_no_age(self):
        self.log("a", "needs-decision [key=x]: no time", "needs-decision [at=5]: no key", "needs-decision [key=z] [at=soon]: bad time")
        self.assertEqual(self.tick(99999), "")

    def test_wrong_settings_refuse_and_say_so_once(self):
        self.log("a", "needs-decision [key=x] [at=1]: which")
        for name, value in (("FB_OPEN_DECISION_OVERDUE_SECS", "0"), ("FB_OPEN_DECISION_OVERDUE_SECS", "08"), ("FB_OPEN_DECISION_BACKOFF_MAX_SECS", "1234567890"),
                            ("FB_OPEN_DECISION_BACKOFF_MAX_SECS", "99")):
            with mock.patch.dict(os.environ, {name: value}):
                with self.assertRaises(ticks.TickError):
                    ticks.reminder_settings()
        with mock.patch.dict(os.environ, {"FB_OPEN_DECISION_OVERDUE_SECS": "0"}):
            self.assertIn("check: open-decision reminder check failed: invalid open-decision reminder settings", self.crew())
            self.assertEqual(self.crew(), [])
        self.assertFalse([key for key, _ in self.queued(self.fc) if key.startswith("open-decision:")])
        self.assertEqual(self.tick(), self.overdue("a", "x", self.now - 1), "works again without a word")

    def test_a_removed_log_ends_its_reminders(self):
        path = self.log("a", "needs-decision [key=x] [at=1]: which")
        self.assertTrue(self.tick())
        os.remove(path)
        self.assertEqual(self.tick(99999), "")

    def test_a_damaged_ledger_row_is_left_out(self):
        self.log("a", "needs-decision [key=x] [at=1]: which")
        self.write(os.path.join(self.mate, "state", ".open-decision-reminders"), "a\tx\t1\tnever\t100\nrubbish\n")
        self.assertTrue(self.tick())

    def test_another_watcher_at_the_same_home_is_left_alone(self):
        self.log("a", "needs-decision [key=x] [at=1]: which")
        with fb_common.locked(os.path.join(self.mate, "state", ".watch-ticks")):
            self.assertEqual(self.tick(), "")
        self.assertTrue(self.tick())


# ---------------------------------------------------------------- open decisions: firstboat's own two places

class Places(Home):
    def setUp(self):
        super().setUp()
        self.flag("open-decision-reminders")

    def test_the_boats_decisions(self):
        self.task("a", "question")
        self.task("b", "question", ago=2000)
        self.decide("D1", "a", 4000)
        self.decide("D2", "a", 9000, now="answered")
        self.assertEqual(self.boats(), ["check: open decision overdue: a key=D1 age=4000s"])
        self.assertEqual(self.boats(), ["check: open decision overdue: b key=question age=2000s"])
        self.assertEqual(self.boats(1799), [])
        self.assertEqual(self.boats(1), ["check: open decision overdue: a key=D1 age=5800s"])
        self.assertEqual([key for key, _ in self.queued()][:2], ["open-decision:a:D1", "open-decision:b:question"])

    def test_while_the_owner_is_away_only_firstboat_s_own_questions_remind(self):
        self.task("a", "question")
        self.task("b", "question", ago=2000)
        self.decide("D1", "a", 4000)
        with mock.patch("fb_afk_contract.away_caps", return_value={"workers": 0, "dollars": None, "since": 0}):
            self.assertEqual(self.boats(), ["check: open decision overdue: b key=question age=2000s"])
            self.assertEqual(self.boats(), [])

    def test_the_decisions_of_a_laptop_project(self):
        self.decisions_md(("D1", 7200, "open", ""), ("D2", 9000, "held", ""), ("D3", 9000, "open", "later"), ("D4", 9000, "answered", "yes"), ("D5", 60, "open", ""))
        said = self.crew()
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r"^check: open decision overdue: t key=D1 age=72\d\ds$")
        self.assertEqual(self.crew(), [])
        self.assertEqual(len(self.queued(self.fc)), 1)
        self.write(os.path.join(self.fc, "away.md"), "Away since: %s\n" % stamp(self.now))
        with mock.patch("fc_decisions.read_away", return_value=("now", "")):
            self.assertEqual(self.crew(9999), [])


# ---------------------------------------------------------------- captain holds whose date has arrived

class HoldDue(Home):
    def setUp(self):
        super().setUp()
        self.flag("open-decision-reminders")
        self.file = os.path.join(self.mate, "data", "backlog.md")
        self.today = time.strftime("%Y-%m-%d", time.gmtime(self.now))

    def hold(self, name, until=None, kind="captain"):
        fc_tasks_axi.add(self.file, name, "Row " + name)
        fc_tasks_axi.hold(self.file, name, "wait", kind, until)

    def test_an_arrived_date_wakes_once(self):
        self.hold("due", "2026-01-01")
        self.hold("today", self.today)
        self.hold("later", "2999-01-01")
        self.hold("undated")
        self.hold("other", "2026-01-01", "external")
        self.assertEqual(self.crew(), ["check: captain hold due recheck due 2026-01-01", "check: captain hold today recheck due " + self.today])
        self.assertIn("captain-hold-due:due:2026-01-01", [key for key, _ in self.queued(self.fc)])
        self.assertEqual(self.crew(301), [], "each task and date once")

    def test_a_done_row_is_quiet_and_a_new_date_fires_again(self):
        self.hold("due", "2026-01-01")
        self.assertEqual(len(self.crew()), 1)
        fc_tasks_axi.hold(self.file, "due", "wait", "captain", "2026-01-02")
        self.assertEqual(self.crew(299), [], "read at most every five minutes")
        self.assertEqual(self.crew(1), ["check: captain hold due recheck due 2026-01-02"])
        self.hold("over", "2026-01-03")
        records = [dict(row, state="done") if row["id"] == "over" else row for row in fc_tasks_axi.listing(self.file)]
        with mock.patch("fc_tasks_axi.listing", return_value=records):
            self.assertEqual(self.crew(300), [])

    def test_a_failed_read_counts_as_an_attempt(self):
        self.hold("due", "2026-01-01")
        with mock.patch("fc_tasks_axi.listing", side_effect=OSError("no")) as read:
            self.assertEqual((self.crew(), self.crew(100)), ([], []))
            self.assertEqual(read.call_count, 1)
        self.assertEqual(len(self.crew(200)), 1)


# ---------------------------------------------------------------- the heartbeat and the sweep

class Heartbeat(Home):
    def setUp(self):
        super().setUp()
        self.task("idle", "working")
        for folder in (self.home, self.fc):
            self.write(os.path.join(folder, ".last-heartbeat"), "1\n")

    def test_the_first_sweep_comes_one_heartbeat_after_the_start(self):
        self.flag("progress-sweep")
        os.remove(os.path.join(self.home, ".last-heartbeat"))
        self.assertEqual((self.boats(), self.boats(599)), ([], []))
        self.assertEqual(len(self.boats(1)), 1)

    def test_off_without_the_file(self):
        with mock.patch.object(fb_usage_warner, "fm_run_timed") as run:
            self.assertEqual((self.boats(), self.crew()), ([], []))
        run.assert_not_called()
        self.assertEqual(self.queued(), [])

    def test_an_orphan_is_queued_once_and_wakes_at_every_heartbeat(self):
        self.flag("progress-sweep")
        line = "check: progress-orphan idle no-task-record"
        self.assertEqual(self.boats(), [line])
        self.assertEqual(self.boats(599), [])
        self.assertEqual(self.boats(1), [line])
        self.assertEqual(self.queued(), [("progress-orphan:idle", line)])
        self.task("other", "working")
        self.assertEqual(self.boats(600), [line + " (+1 more)"])
        self.assertEqual(len(self.queued()), 2)

    def test_quiet_runs_double_the_wait_and_an_event_sets_it_back(self):
        self.flag("progress-sweep")
        with mock.patch.object(ticks, "progress_orphans_enqueue", return_value="") as run:
            ran = []
            for _ in range(400):
                before = run.call_count
                self.boats(100)
                if run.call_count > before:
                    ran.append(self.now)
            self.assertEqual([after - before for before, after in zip(ran, ran[1:])], [1200, 2400, 4800, 7200, 7200, 7200, 7200])
            ticks.something_happened(self.home)
            count = run.call_count
            self.now = ran[-1]
            self.boats(599)
            self.assertEqual(run.call_count, count)
            self.boats(1)
            self.assertEqual(run.call_count, count + 1)

    def test_a_failed_and_a_hanging_sweep_say_so(self):
        self.flag("progress-sweep")
        self.crew_md()
        self.write(os.path.join(self.fc, "crew.md"), "# Tasks\n\n| Task |\n|---|\n| x |\n")
        said = self.crew()
        self.assertRegex(said[0], "^check: progress-sweep failed: fb-progress-sweep: cannot read crew.md")
        self.assertEqual(self.crew(600), said)
        self.assertEqual([key for key, _ in self.queued(self.fc)], ["progress-sweep-error"], "queued once")
        os.environ["FB_PROGRESS_SWEEP_TIMEOUT_SECS"] = "0"
        with mock.patch.object(fb_usage_warner, "fm_run_timed", return_value=(124, "", "")) as run:
            self.assertEqual(self.crew(600), ["check: progress-sweep failed: timed out after 20s"])
            self.assertEqual(run.call_args[0][0], 20)

    def test_a_laptop_project(self):
        self.flag("progress-sweep")
        self.crew_md(("lost", "orphaned"), backlog=["next item"])
        self.assertEqual(self.crew(), ["check: progress-orphan lost worker-dead (+1 more)"])
        self.assertEqual([key for key, _ in self.queued(self.fc)], ["progress-orphan:lost", "progress-orphan:next item"])

    def test_what_the_watcher_saw_reaches_the_sweep(self):
        self.flag("progress-sweep")
        with fb_common.change() as state:
            state["boats"].append({"name": "boat-1", "number": 1, "id": "bx_1", "token": "t", "kind": "crew", "state": "running", "size": "default",
                                   "task": "idle", "project": "demo", "note": "", "runs": [], "work": None, "created": stamp(self.now - 7200)})
        self.assertEqual(ticks.boats({"boat-1": "dead"}, self.now), ["check: progress-orphan idle worker-dead"])
        self.assertEqual(ticks.boats({"boat-1": "working"}, self.now + 600), [])


# ---------------------------------------------------------------- the usage check, a broken part, a reason to go on

class Others(Home):
    def test_the_usage_check_runs_every_five_minutes_for_all_watchers_together(self):
        with mock.patch.object(fb_usage_warner, "action_check", return_value=["usage-warner: five_hour at 90% (>=80%)"]) as check:
            self.assertEqual(self.boats(), [])
            check.assert_not_called()
            self.flag("usage-warner", "five_hour:80\n")
            self.assertEqual(self.boats(), ["check: usage-warner: five_hour at 90% (>=80%)"])
            self.assertEqual(self.crew(299), [])
            self.assertEqual(self.crew(1), ["check: usage-warner: five_hour at 90% (>=80%)"])
        self.assertEqual(self.queued(), [("usage-warner", "check: usage-warner: five_hour at 90% (>=80%)")])

    def test_a_part_that_breaks_never_ends_the_watcher(self):
        self.flag("open-decision-reminders")
        with mock.patch.object(ticks, "boat_decisions", side_effect=ValueError("odd")):
            self.assertEqual(self.boats(), ["check: open-decision reminder check failed: odd"])
            self.assertEqual(self.boats(), [])
        self.assertEqual(self.boats(), [])
        with mock.patch.object(ticks, "boat_decisions", side_effect=ValueError("odd")):
            self.assertEqual(len(self.boats()), 1, "it worked in between, so it is news again")

    def test_a_reason_to_go_on_watching(self):
        self.crew_md(backlog=["next"])
        self.task("idle", "waiting")
        self.assertEqual((ticks.boats_keep(), ticks.crew_keep(self.repo)), (False, False))
        self.flag("progress-sweep")
        self.assertEqual((ticks.boats_keep(), ticks.crew_keep(self.repo)), (True, True))
        self.crew_md(("over", "landed"))
        self.assertFalse(ticks.crew_keep(self.repo))
        self.write(os.path.join(self.fc, "crew.md"), "# Tasks\n\n| Task |\n|---|\n| x |\n")
        self.assertTrue(ticks.crew_keep(self.repo), "the sweep will say that it cannot be read")
        os.remove(os.path.join(self.home, "config", "progress-sweep"))
        self.flag("open-decision-reminders")
        self.assertEqual((ticks.boats_keep(), ticks.crew_keep(self.repo)), (False, False))
        self.decide("D1", "idle", 10)
        self.decisions_md(("D1", 10, "open", ""))
        self.assertEqual((ticks.boats_keep(), ticks.crew_keep(self.repo)), (True, True))


if __name__ == "__main__":
    unittest.main()
