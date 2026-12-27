#!/usr/bin/env python3
"""Tests for fb_watch.py. Run: python test_fb_watch.py

First part: stand-ins for the boat calls and a clock the test moves. Second part: the program itself as a
command, with the real fb_boat.py and the fake boat (needs bash and tmux, else skipped).
"""

import argparse
import contextlib
import io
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

import fb_afk_contract
import fb_afk_start
import fb_boat
import fb_common
import fb_crew
import fb_fake_boat
import fb_fake_claude
import fb_inbox_watch
import fb_land
import fb_send
import fb_task
import fb_task_inbox
import fb_wake
import fb_watch
import fb_watch_ticks
import fc_branch_outcome
from fb_common import FirstboatError

WATCH = os.path.join(HERE, "fb_watch.py")
FAKE = os.path.join(HERE, "fb_fake_boat.py")


# the last lines of the real screen, seen on 2026-12-15
RULES = "─" * 60
IDLE = "● Ready.\n✻ Cooked for 22s\n%s\n❯\xa0\n%s\n  ⏵⏵ auto mode on (shift+tab to cycle) · ← for agents" % (RULES, RULES)
WORKING = "✢ Shimmying… (8s · ↓ 190 tokens)\n%s\n❯\xa0\n%s\n  ⏵⏵ auto mode on (shift+tab to cycle) · esc to interrupt · ← for agents" % (RULES, RULES)
# the end of a turn that the API refused, seen on 2026-12-16 (Claude Code 2.1.348) with a local server that answers 401
REFUSED = ("❯ say hello\n∷ Please run /login · API Error: 401 Invalid authentication credentials\n%s%s\n❯\xa0Once fixed, resend your message\n%s\n"
           "  ⏵⏵ auto mode on (shift+tab to cycle)")
WORKING_ABOVE = "esc to interrupt\n" + IDLE


def look(**changes):
    return dict({"session": "alive", "head": "a1", "dirty": 0, "report": None, "question": None, "pane": "Reading files",
                 "pane_hash": "x", "github": False, "claude_login": True}, **changes)


def boat_row(name="boat-1", task="one", now=None, left=3600, **changes):
    now = now or time.time()
    return dict({"name": name, "number": int(name[5:]), "id": "bx_" + name, "token": "t", "kind": "crew", "state": "running",
                 "size": "large", "task": task, "project": "p", "runs": [{"from": now, "until": None, "deadline": now + left}],
                 "created": fb_common.stamp(now), "note": "", "work": None,
                 "claude": {"mode": "auto", "started": now, "restarts": 0}}, **changes)


def task_row(slug="one", state="working", boat="boat-1"):
    return {"slug": slug, "kind": "ship", "project": "p", "state": state, "ask": "a", "steps": [], "out_of_scope": [],
            "done_when": "d", "proof": "p", "waits_on": [], "boat": boat, "commit": None, "history": [],
            "created": fb_common.stamp()}


class Home(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="fb-watch-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.patch(mock.patch.dict(os.environ, {"FIRSTBOAT_HOME": self.home}))

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def put(self, boats, tasks):
        with fb_common.change() as state:
            state["boats"], state["tasks"] = boats, tasks

    def task_state(self, slug="one"):
        return fb_common.find_task(fb_common.load(), slug)["state"]

    def logged(self):
        try:
            return [json.loads(line) for line in fb_common.read_text(os.path.join(self.home, "events.log")).splitlines()]
        except FileNotFoundError:
            return []


class StandIn(Home):
    """The boats are self.looks (a dict, or an exception); the clock is self.now."""

    def setUp(self):
        super().setUp()
        self.now = 1800000000.0
        self.looks = {"boat-1": look()}
        self.extended, self.refuse, self.sync_error = [], None, None
        self.patch(mock.patch.object(fb_boat, "sync", self.sync))
        self.patch(mock.patch.object(fb_boat, "probe", self.probe))
        self.patch(mock.patch.object(fb_boat, "extend_boat", self.extend))
        self.patch(mock.patch.object(fb_watch.time, "sleep", lambda seconds: None))
        self.patch(mock.patch.object(fb_common.os, "fsync", lambda handle: None))   # hundreds of samples: no waiting for the disk
        self.put([boat_row(now=self.now)], [task_row()])
        self.restart()

    def sync(self, client=None):
        if self.sync_error:
            raise self.sync_error
        return []

    def probe(self, client, boat):
        answer = self.looks[boat["name"]]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def extend(self, name, client=None):
        self.extended.append(name)
        if self.refuse:
            raise self.refuse

    def restart(self):
        self.watcher = fb_watch.Watcher(30, 15, client=object(), clock=lambda: self.now)

    def see(self, seconds=30, **changes):
        """One sample `seconds` later; the printed line, or {} without an event."""
        self.looks["boat-1"] = dict(self.looks["boat-1"], **changes) if changes else self.looks["boat-1"]
        self.now += seconds
        events, self.left = self.watcher.sample()
        if not events:
            self.watcher.save()
            return {}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.code = fb_watch.speak(events, save=self.watcher.save)
        return json.loads(out.getvalue())

    def quiet(self, minutes, **changes):
        """Samples for so many minutes; the events in order."""
        seen = [self.see(**changes) for _ in range(int(minutes * 2))]
        return [line for line in seen if line]

    def change_boat(self, **changes):
        with fb_common.change() as state:
            state["boats"][0].update(changes)

    def change_task(self, to):
        with fb_common.change() as state:
            state["tasks"][0]["state"] = to


class Events(StandIn):
    def test_report_counts_when_it_is_whole_and_once(self):
        self.assertEqual(self.see(), {})
        self.assertEqual(self.see(report="r-half"), {})
        self.assertEqual(self.see(report="r-full"), {})
        line = self.see()
        self.assertEqual((line["event"], line["boats"], self.code), ("report", ["boat-1"], 10))
        self.assertEqual(line["evidence"]["boat-1"]["sha256"], "r-full")
        self.assertEqual(self.logged()[-1]["event"], "report")
        self.restart()
        self.assertEqual([self.see(), self.see()], [{}, {}])
        self.assertEqual([self.see(report="r-2"), self.see()["event"]], [{}, "report"])
        self.assertEqual(self.task_state(), "working")

    def test_every_event_is_a_queued_row_that_stays_until_acknowledged_and_a_takeover_shows_it_again(self):
        self.see(report="r-full")
        line = self.see()
        rows = fb_wake.drain(self.home, "captain")["rows"]
        self.assertEqual([(row["kind"], row["key"]) for row in rows], [("report", "boat-1")])
        self.assertEqual(json.loads(rows[0]["payload"])["event"], line["event"])
        self.assertEqual(self.logged()[-1]["event"], "report", "events.log is kept as it was")
        fb_wake.release(self.home)
        self.assertEqual(len(fb_wake.drain(self.home, "night")["rows"]), 1, "released at a takeover: any actor is shown it again")
        self.assertEqual(fb_wake.ack(self.home, "night", [rows[0]["seq"]])["acked"], [rows[0]["seq"]])
        self.assertEqual(fb_wake.status(self.home)["queued"], 0)

    def test_a_finished_report_is_told_after_a_second_look_3_seconds_later(self):
        sleeps = []
        self.patch(mock.patch.object(fb_watch.time, "sleep", sleeps.append))
        self.looks["boat-1"] = look(report="r")
        args = argparse.Namespace(interval=30, stall=15, max_minutes=120, takeover=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(fb_crew, "fetch", return_value={}):
            code = fb_watch.watch(args)
        self.assertEqual((code, json.loads(out.getvalue())["event"], sleeps), (10, "report", [3]))

    def test_same_report_after_it_was_taken_away_is_new(self):
        self.see(report="r")
        self.assertEqual(self.see()["event"], "report")
        self.see(report=None)
        self.see(report="r")
        self.assertEqual(self.see()["event"], "report")

    def test_question_moves_the_task(self):
        self.change_task("sent")
        self.assertEqual(self.see(question="q"), {})
        line = self.see()
        self.assertEqual((line["event"], self.code, self.task_state()), ("question", 11, "question"))
        self.restart()
        self.assertEqual(self.quiet(40), [])

    def test_sent_becomes_working_at_the_first_change(self):
        self.change_task("sent")
        self.see()
        self.assertEqual(self.task_state(), "sent")
        self.assertEqual(self.see(head="a2"), {}, "a commit alone is not an event")
        self.assertEqual(self.task_state(), "working")

    def test_dead_session_is_gone_once(self):
        self.see()
        line = self.see(session="dead")
        self.assertEqual((line["event"], self.code), ("gone", 12))
        self.restart()
        self.assertEqual(self.quiet(30), [])
        self.change_boat(claude={"mode": "auto", "started": 5, "restarts": 1})
        self.assertEqual(self.see()["event"], "gone", "it was started again and died again")

    def test_dead_session_with_a_new_report_is_a_report(self):
        self.assertEqual(self.see(session="dead", report="r")["event"], "report")

    def test_claude_not_started_or_waiting_is_not_gone(self):
        self.change_boat(claude=None)
        self.assertEqual(self.see(session="none"), {})
        self.change_boat(claude={"mode": "auto", "started": 5, "restarts": 0})
        self.change_task("reported")
        self.assertEqual(self.see(), {})

    def test_vanished_and_broken_boats_are_gone(self):
        for state in ("gone", "error"):
            self.change_boat(state=state)
            line = self.see()
            self.assertEqual((line["event"], self.code), ("gone", 12))
            self.restart()
            self.assertEqual(self.see(), {})
            self.assertEqual(self.left, 0)

    def test_stopped_by_itself_once_and_not_on_purpose(self):
        run = {"from": self.now - 100, "until": self.now, "deadline": self.now + 500}
        self.change_boat(state="stopped", runs=[dict(run)])
        self.assertEqual((self.see(), self.left), ({}, 0), "stopped early: somebody did it on purpose")
        self.change_boat(runs=[dict(run), dict(run, deadline=run["until"])])
        self.change_task("question")
        line = self.see()
        self.assertEqual((line["event"], self.code, line["evidence"]["boat-1"]["task_state"]), ("stopped", 13, "question"))
        self.restart()
        self.assertEqual((self.see(), self.left), ({}, 0))

    def test_boat_that_falls_while_watched(self):
        self.see()

        def fall(client=None):
            self.change_boat(state="stopped", runs=[{"from": 1, "until": 5, "deadline": 9}])
            return fb_common.load()["boats"]
        with mock.patch.object(fb_boat, "sync", fall):
            self.assertEqual(self.see()["event"], "stopped")

    def test_boat_that_falls_and_is_seen_while_stopping(self):
        self.see()
        for call, event in ((None, "stopped"), ("stop", None)):
            self.change_boat(state="stopping", call=call, runs=[{"from": 1, "until": None, "deadline": 9}])
            self.assertEqual(self.see(), {})

            def fall(client=None):
                self.change_boat(state="stopped", call=None, runs=[{"from": 1, "until": 5, "deadline": 9}])
                return fb_common.load()["boats"]
            with mock.patch.object(fb_boat, "sync", fall):
                self.assertEqual(self.see().get("event"), event, "a stop on purpose is not told")
            self.restart()
            self.watcher.boats = {}

    def test_fetched_report_is_not_new_after_the_memory_is_lost(self):
        self.change_task("reported")
        self.change_boat(work={"fetched_report": "r"})
        self.assertEqual([self.see(report="r"), self.see()], [{}, {}])
        self.assertEqual([self.see(report="r2"), self.see()["event"]], [{}, "report"])

    def test_task_sent_back_after_the_check_does_not_repeat_its_report(self):
        self.see(report="r")
        self.assertEqual(self.see()["event"], "report")
        self.change_task("checked")
        self.assertEqual((self.see(), self.left), ({}, 0))
        self.restart()
        self.change_task("working")
        self.assertEqual([self.see(), self.see()], [{}, {}])
        self.assertEqual([self.see(report="r2"), self.see()["event"]], [{}, "report"])

    def test_a_fetched_report_is_not_told_while_its_fix_is_made(self):
        self.change_task("working")    # sent back; no watcher ran when the report came, or its memory was lost
        self.change_boat(work={"fetched_report": "r"})
        self.assertEqual([self.see(report="r"), self.see()], [{}, {}])
        self.assertEqual([self.see(report="r2"), self.see()["event"]], [{}, "report"])

    def test_deleted_boat_is_not_watched(self):
        self.change_boat(state="deleted")
        self.assertEqual((self.see(), self.left), ({}, 0))

    def test_stalled_repeats_after_another_span_with_the_pane(self):
        pane = "Do you want to proceed?\ntoken=abcdefgh12345678\n 1. Yes"
        lines = self.quiet(31, pane=pane)
        self.assertEqual([line["event"] for line in lines], ["stalled", "stalled"])
        self.assertEqual(self.code, 14)
        self.assertEqual([line["evidence"]["boat-1"]["repeat"] for line in lines], [1, 2])
        self.assertEqual(lines[1]["evidence"]["boat-1"]["minutes_quiet"], 30)
        self.assertIn("Do you want to proceed?", lines[0]["evidence"]["boat-1"]["pane"])
        self.assertNotIn("abcdefgh12345678", json.dumps(lines))
        self.see(dirty=3)
        self.assertEqual(self.quiet(16)[0]["evidence"]["boat-1"]["repeat"], 1)

    def test_a_task_that_waits_for_the_owner_is_silent_while_they_are_away(self):
        with fb_common.change() as state:
            state["decisions"] = [{"id": "D1", "task": "one", "question": "A or B?", "recommendation": "", "state": "open", "asked": "", "answer": "",
                                   "answered": ""}]
        fb_afk_contract.command("enter", [])
        self.assertEqual(self.quiet(40), [])
        with fb_common.change() as state:
            state["decisions"][0]["task"] = "other"
        self.assertEqual(self.quiet(1)[0]["event"], "stalled", "a task that waits for nobody is told, away or not")
        with fb_common.change() as state:
            state["decisions"][0]["task"] = "one"
        self.assertEqual(self.quiet(20), [])
        fb_afk_contract.command("archive", [])
        self.assertEqual(self.quiet(1)[0]["event"], "stalled", "the owner is back: nothing is held silent")

    def test_the_watcher_delivers_the_digest_of_an_away_session(self):
        fb_afk_contract.command("enter", [])
        fb_afk_start.escalate_add("one: blocked")
        self.put([], [])
        args = mock.Mock(interval=30, stall=15, max_minutes=1, takeover=False)
        with mock.patch.dict(os.environ, FB_ESCALATE_BATCH_SECS="0"), mock.patch.object(fb_watch, "Watcher", return_value=self.watcher), \
                contextlib.redirect_stdout(io.StringIO()):
            fb_watch.watch(args)
        self.assertEqual(len(fb_afk_start.delivered(None)), 1)

    def test_quiet_time_goes_on_over_a_restart(self):
        self.quiet(10)
        self.restart()
        self.assertEqual(self.quiet(6)[0]["event"], "stalled")

    def test_spinner_and_clock_are_no_change(self):
        for count in range(40):
            line = self.see(pane="%s Bash(make)\n%s %s… (%dm %ds · ↑ %d.2k tokens · esc to interrupt)\n 12:%02d:07" % (
                "●" if count % 2 else " ", "✢✳✻"[count % 3], ("Thinking", "Baking")[count % 2], count, count, count, count))
            if line:
                break
        self.assertEqual(line.get("event"), "stalled")

    def test_a_call_that_is_only_retried_is_no_change(self):
        """The line as the real screen showed it on 2026-12-16 (Claude Code 2.1.348)."""
        lines = [self.see(pane="✻ %s · retrying in %ds · attempt %d/10" % (("API Error: timed out", "No answer yet")[n // 10 % 2], n % 30, n // 10 + 1))
                 for n in range(40)]
        self.assertEqual([line["event"] for line in lines if line], ["stalled"])

    def test_text_that_grows_is_a_change(self):
        for count in range(60):
            self.assertEqual(self.see(pane="[%d/400] compiling" % count), {})

    def test_unreachable_after_five_and_once(self):
        self.looks["boat-2"] = look()
        self.put([boat_row(now=self.now), boat_row("boat-2", "two", self.now)], [task_row(), task_row("two", boat="boat-2")])
        self.looks["boat-1"] = FirstboatError(5, "no answer")
        self.assertEqual([self.see() for _ in range(4)], [{}] * 4)
        line = self.see()
        self.assertEqual((line["event"], line["boats"], self.code), ("unreachable", ["boat-1"], 15))
        self.assertNotIn("network", line["evidence"]["boat-1"])
        self.restart()
        self.assertEqual([self.see() for _ in range(6)], [{}] * 6)
        self.looks["boat-1"] = look()
        self.see()
        self.looks["boat-1"] = FirstboatError(5, "no answer")
        self.assertEqual([bool(self.see()) for _ in range(5)], [False] * 4 + [True])

    def test_network_away(self):
        self.looks["boat-1"] = self.sync_error = FirstboatError(5, "no network")
        self.assertEqual([self.see() for _ in range(4)], [{}] * 4)
        evidence = self.see()["evidence"]["boat-1"]
        self.assertIs(evidence["network"], True)

    def test_one_hung_boat_is_not_the_network(self):
        self.looks["boat-1"] = FirstboatError(5, "no answer")
        self.assertEqual([self.see() for _ in range(4)], [{}] * 4)
        self.assertNotIn("network", self.see()["evidence"]["boat-1"], "the list of boats did answer")

    def test_several_events_in_one_line(self):
        self.looks["boat-2"] = look(session="dead")
        self.looks["boat-1"] = look(report="r", question="q")
        self.put([boat_row(now=self.now), boat_row("boat-2", "two", self.now)], [task_row(), task_row("two", boat="boat-2")])
        line = self.see()
        self.assertEqual((line["event"], line["boats"]), ("gone", ["boat-2"]))
        line = self.see()
        self.assertEqual([line["event"]] + [part["event"] for part in line["other"]], ["question", "report"])

    def test_clock_jump_is_not_a_stall(self):
        self.quiet(14)
        self.assertEqual(self.see(seconds=8 * 3600), {})
        self.assertEqual(self.quiet(14), [])
        self.assertEqual(self.quiet(2)[0]["event"], "stalled")
        self.assertEqual(self.see(seconds=-7200), {})

    def test_time_between_two_watchers_is_not_quiet_time(self):
        self.quiet(10)
        self.restart()
        self.assertEqual(self.see(seconds=200), {})
        self.assertEqual(self.quiet(4), [])
        self.assertEqual(self.quiet(2)[0]["event"], "stalled")

    def test_damaged_memory_is_reset(self):
        for text in ("{half", "[]", '{"last": 1, "boats": []}', '{"last": 1, "boats": {"bx_boat-1": {"task": 3}}}', "\x00"):
            fb_common.write_text(fb_watch.memory_path(), text)
            self.restart()
            self.assertEqual(self.see(), {})
            json.loads(fb_common.read_text(fb_watch.memory_path()))

    def test_damaged_state_ends_with_4(self):
        fb_common.write_text(fb_common.state_path(), "{half")
        with self.assertRaises(FirstboatError) as caught:
            self.see()
        self.assertEqual(caught.exception.code, 4)

    def test_state_damaged_for_a_moment(self):
        good, tries = fb_common.load, []

        def load():
            tries.append(1)
            if len(tries) < 3:
                raise fb_common.StateError("half written")
            return good()
        with mock.patch.object(fb_common, "load", load):
            self.assertEqual(self.see(), {})


class Reported(StandIn):
    def test_the_stop_of_a_reported_task_is_no_problem(self):
        self.see()
        self.change_task("reported")
        self.watcher.sync = lambda: (True, {self.watcher_ident()})
        self.change_boat(state="stopped")
        self.assertEqual(self.see(), {})

    def watcher_ident(self):
        return fb_common.load()["boats"][0]["id"]


class BringHome(StandIn):
    """What watch() does with a new report before it tells it; fb_crew.fetch is a stand-in."""
    DONE = {"task": "one", "boat": "boat-1", "commits": 2, "commit": "c1", "branch": "fb/one", "report": "/r/one.md", "stopped": True}

    def setUp(self):
        super().setUp()
        self.fetched, self.answers = [], {}
        self.patch(mock.patch.object(fb_crew, "fetch", self.fetch))
        self.patch(mock.patch.object(fb_boat, "Client", object))

    def fetch(self, slug, client=None):
        self.fetched.append(slug)
        answer = self.answers.get(slug, self.DONE)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def run_watch(self, takeover=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fb_watch.watch(argparse.Namespace(interval=30, stall=15, max_minutes=0.0001, takeover=takeover))
        return code, json.loads(out.getvalue())

    def test_a_new_report_is_fetched_and_the_evidence_says_so(self):
        self.looks["boat-1"] = look(session="dead", report="r")
        code, line = self.run_watch()
        told = line["evidence"]["boat-1"]
        self.assertEqual((code, line["event"], self.fetched), (10, "report", ["one"]))
        self.assertEqual({key: told[key] for key in ("fetched", "commits", "commit", "branch", "report", "stopped")},
                         {"fetched": True, "commits": 2, "commit": "c1", "branch": "fb/one", "report": "/r/one.md", "stopped": True})
        self.assertEqual(self.logged()[-1]["evidence"]["boat-1"]["stopped"], True)

    def test_a_refused_fetch_is_told_word_for_word_with_the_report(self):
        self.looks["boat-1"] = look(session="dead", report="r")
        for error, hint in ((FirstboatError(3, "2 files on boat-1 are not committed", dirty=2), None),
                            (FirstboatError(3, "the work does not stand on the commit it was sent from", hint="tell it"), "tell it"),
                            (FirstboatError(5, "no answer"), None), (OSError("disk full"), None), (ValueError("odd"), None)):
            self.answers["one"] = error
            code, line = self.run_watch(takeover=True)    # what was refused is not fetched, so a takeover tells and tries it again
            told = line["evidence"]["boat-1"]
            self.assertEqual((code, line["event"], told["fetched"], told["refused"], told["stopped"], told.get("hint")),
                             (10, "report", False, str(error), False, hint))
        self.assertEqual(len(self.fetched), 5)

    def test_every_boat_of_the_event_is_handled_also_under_other(self):
        self.put([boat_row(now=self.now), boat_row("boat-2", "two", now=self.now), boat_row("boat-3", "three", now=self.now)],
                 [task_row(), task_row("two", boat="boat-2"), task_row("three", boat="boat-3")])
        self.looks.update({"boat-1": look(session="dead", report="r1"), "boat-2": look(session="dead", report="r2"), "boat-3": look(session="dead")})
        self.answers["one"] = FirstboatError(3, "not committed")
        code, line = self.run_watch()
        self.assertEqual((code, line["event"], self.fetched), (12, "gone", ["one", "two"]))
        self.assertNotIn("fetched", line["evidence"]["boat-3"])
        told = line["other"][0]["evidence"]
        self.assertEqual([told[name]["fetched"] for name in ("boat-1", "boat-2")], [False, True])

    def test_a_report_that_was_fetched_before_does_nothing(self):
        self.change_boat(work={"fetched_report": "r"})
        self.change_task("reported")
        self.looks["boat-1"] = look(report="r")
        for takeover in (False, True):
            self.assertEqual(self.run_watch(takeover)[0], 17)
        self.assertEqual(self.fetched, [])

    def test_a_copilot_is_left_as_it_is(self):
        self.watcher.events = {"report": {"copilot one": {"task": "one", "copilot": "done"}}}
        self.watcher.bring_home()
        self.assertEqual((self.fetched, self.watcher.events["report"]["copilot one"]), ([], {"task": "one", "copilot": "done"}))

    def test_it_waits_for_the_end_of_the_turn_but_not_for_ever(self):
        panes = [WORKING, WORKING, IDLE]
        looked = []

        def probe(client, boat):
            looked.append(len(self.fetched))
            return look(pane=panes.pop(0) if len(panes) > 1 else panes[0])
        with mock.patch.object(fb_boat, "probe", probe):
            self.watcher.events = {"report": {"boat-1": {"task": "one"}}}
            self.watcher.bring_home()
            self.assertEqual((looked, self.fetched), ([0, 0, 0], ["one"]))
            panes[:] = [WORKING]
            self.watcher.bring_home()
        self.assertEqual((len(looked), self.fetched), (3 + fb_watch.TURN_LOOKS, ["one", "one"]))


class UsedUp(StandIn):
    LINE = "You've hit your Fable limit, resets 3pm (Europe/Berlin)"

    def test_a_used_up_model_is_told_once_with_exit_20(self):
        self.assertEqual(self.see(), {})
        line = self.see(pane="Working\n" + self.LINE + "\n❯ ")
        self.assertEqual((line["event"], self.code), ("usedup", 20))
        self.assertEqual(line["evidence"]["boat-1"]["line"], self.LINE)
        self.assertEqual(line["evidence"]["boat-1"]["model"], "sonnet")
        self.assertEqual(self.logged()[-1]["event"], "usedup")
        self.assertEqual(self.quiet(5, pane="Working\n" + self.LINE), [], "told once")
        self.restart()
        self.assertEqual(self.quiet(5, pane="Working\n" + self.LINE), [], "also after a restart of the watcher")

    def test_a_later_limit_after_the_line_went_is_new(self):
        self.see(pane=self.LINE)
        self.see(pane="Reading files")
        self.assertEqual(self.see(pane=self.LINE.replace("Fable", "Opus"))["event"], "usedup")

    def test_a_boat_without_the_line_says_nothing(self):
        self.assertEqual(self.quiet(5, pane="I read the text 'hit your limit' in a file"), [])

    def test_usedup_is_more_urgent_than_a_report_and_less_than_a_question(self):
        self.assertLess(fb_watch.URGENCY.index("usedup"), fb_watch.URGENCY.index("report"))
        self.assertLess(fb_watch.URGENCY.index("question"), fb_watch.URGENCY.index("usedup"))
        self.assertEqual(fb_watch.EXIT["usedup"], 20)


WORKFLOW = ("● Workflow(One agent says ok)\n" + "─" * 60 + "\n Run a dynamic workflow?\n\n  %s\n\n  Dynamic workflows can use a lot of tokens quickly by running many\n"
            "  subagents in parallel.\n\n  ❯ 1. Yes, run it\n    2. View raw script\n    3. No\n\n  tab to amend · esc to cancel")


class Accepted(StandIn):
    """The confirmation of a workflow is answered by the watcher itself. fb_crew.accept is a stand-in here: what it does on a boat is
    tested in test_fb_crew.py and in Program below."""

    def setUp(self):
        super().setUp()
        self.pressed, self.gone, self.error = [], True, None
        self.patch(mock.patch.object(fb_crew, "accept", self.accept))

    def accept(self, client, boat, note):
        words = fb_crew.open_dialog(self.looks[boat["name"]]["pane"])["text"]
        note(words)
        kept = json.loads(fb_common.read_text(fb_watch.memory_path()))["boats"][boat["id"]]["pressed"]
        self.assertIn(words, kept, "kept on the disk before the key")
        self.pressed.append(boat["name"])
        if self.error:
            raise self.error
        if self.gone:
            self.looks[boat["name"]] = look(pane=IDLE)
        return {"name": "workflow", "pressed": True, "gone": self.gone, "pane": self.looks[boat["name"]]["pane"]}

    def lines(self):
        return [line for line in self.logged() if line["event"] == "accepted"]

    def test_it_is_pressed_and_logged_and_wakes_nobody(self):
        self.assertEqual(self.see(pane=WORKFLOW % "audit"), {}, "no event ends the watcher")
        self.assertEqual((self.pressed, self.left), (["boat-1"], 1))
        line, = self.lines()
        self.assertEqual((line["boats"], line["evidence"]["boat-1"]), (["boat-1"], {"task": "one", "dialog": "workflow", "option": "1. Yes, run it"}))
        self.assertEqual(fb_wake.read_rows(self.home), [], "no row that waits for somebody")
        shown, _ = fc_branch_outcome.for_drain(self.home)
        self.assertEqual(([row["task"] for row in shown["routine"]], "captain" in shown), (["one"], False))
        self.assertIn("boat-1", shown["routine"][0]["summary"])
        self.assertIn("workflow", shown["routine"][0]["summary"])
        self.assertEqual(self.quiet(3), [])
        self.assertEqual((len(self.pressed), len(self.lines())), (1, 1))

    def test_the_next_dialog_is_a_new_one(self):
        self.see(pane=WORKFLOW % "audit")
        self.see(pane=WORKFLOW % "audit")
        self.assertEqual((len(self.pressed), len(self.lines())), (2, 2))

    def test_never_twice_for_one_dialog(self):
        self.gone = False
        self.see(pane=WORKFLOW % "audit")
        self.quiet(3)
        self.restart()
        self.watcher.tell_again()
        self.quiet(3, pane=(WORKFLOW % "audit").split("\n", 3)[3])   # a lower window: its first rows are cut off
        self.assertEqual((len(self.pressed), self.lines()), (1, []))
        self.gone = True
        self.see(pane=WORKFLOW % "another one")
        self.assertEqual(len(self.pressed), 2)

    def test_a_dialog_that_stayed_and_that_the_owner_answered_is_not_logged_as_accepted(self):
        self.gone = False
        self.see(pane=WORKFLOW % "audit")
        self.quiet(1)
        self.see(pane=IDLE)
        self.assertEqual((len(self.pressed), self.lines()), (1, []), "it may have been a No")
        self.gone = True
        self.see(pane=WORKFLOW % "audit")
        self.assertEqual((len(self.pressed), len(self.lines())), (2, 1), "the next one is accepted as ever")

    def test_a_lost_answer_is_looked_up_and_not_pressed_again(self):
        self.error = FirstboatError(5, "cut")
        self.assertEqual(self.see(pane=WORKFLOW % "audit"), {})
        self.assertEqual((len(self.pressed), self.lines()), (1, []))
        self.see(pane=IDLE)
        self.assertEqual((len(self.pressed), len(self.lines())), (1, 1), "it is gone, so the key had arrived")

    def test_what_is_not_pressed(self):
        off = (WORKFLOW % "audit").replace("❯ 1.", "  1.")
        for pane in (off.replace("  2. View", "❯ 2. View"), off.replace("  3. No", "❯ 3. No"), WORKFLOW % "audit" + "\n" + IDLE,
                     "─" * 60 + "\n Bash command\n\n   rm -rf build\n\n Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n esc to cancel"):
            self.see(pane=pane)
            self.assertEqual((self.pressed, self.lines()), ([], []), pane)

    def test_a_damaged_outcome_store_stops_nothing(self):
        fb_common.write_text(os.path.join(self.home, fc_branch_outcome.STORE), "x")
        self.assertEqual(self.see(pane=WORKFLOW % "audit"), {})
        self.assertEqual(len(self.lines()), 1)

    def test_a_memory_from_before_is_kept(self):
        self.see()
        old = json.loads(fb_common.read_text(fb_watch.memory_path()))
        del old["boats"]["bx_boat-1"]["pressed"]
        old["boats"]["bx_boat-1"]["login"] = "kept"
        fb_common.write_text(fb_watch.memory_path(), json.dumps(old))
        self.assertEqual({key: fb_watch.read_memory()[1]["bx_boat-1"][key] for key in ("login", "pressed")}, {"login": "kept", "pressed": ""})


class DialogAtOnce(StandIn):
    """A dialog the watcher does not answer goes to the owner at the second look, not after 15 quiet minutes."""
    BASH = "● Bash(rm -rf %s)\n" + "─" * 60 + "\n Bash command\n\n   rm -rf %s\n\n Do you want to proceed?\n %s 1. Yes\n %s 2. No\n\n esc to cancel"

    def dialog(self, what="build", second=False):
        return self.BASH % ((what, what) + ((" ", "❯") if second else ("❯", " ")))

    def test_an_unknown_dialog_is_told_at_the_second_look(self):
        self.see()
        self.assertEqual((self.see(pane=self.dialog()), self.watcher.second), ({}, True), "it may be answered already: look again soon")
        line = self.see(3)
        self.assertEqual((line["event"], self.code, line["boats"]), ("stalled", 14, ["boat-1"]))
        told = line["evidence"]["boat-1"]
        self.assertEqual((told["dialog"], told["repeat"], told["minutes_quiet"]), ("other", 1, 0))
        self.assertIn("Do you want to proceed?", "\n".join(told["pane"]))
        self.assertIn("open a new terminal", told["say"])
        self.assertIn("fb_boat.py view --boat boat-1", told["say"])

    def test_once_for_a_dialog_then_after_each_quiet_span(self):
        self.see(pane=self.dialog())
        self.assertEqual(self.see(3)["event"], "stalled")
        self.assertEqual(self.quiet(14), [])
        self.assertEqual(self.see(3, pane=self.dialog(second=True)), {}, "the owner moves the cursor")
        line, = self.quiet(2)
        self.assertEqual((line["event"], line["evidence"]["boat-1"]["dialog"]), ("stalled", "other"))

    def test_the_next_dialog_is_told_at_once_too(self):
        self.quiet(1, pane=self.dialog())
        self.assertEqual(self.see(pane=self.dialog("dist")), {})
        self.assertEqual(self.see(3)["event"], "stalled")
        self.see(pane=IDLE)
        self.assertEqual(self.see(pane=self.dialog("dist")), {})
        self.assertEqual(self.see(3)["event"], "stalled", "the same one again, after it was gone")

    def test_a_dialog_that_is_answered_at_the_second_look_is_silent(self):
        self.see(pane=self.dialog())
        self.assertEqual((self.see(3, pane=WORKING), self.quiet(2)), ({}, []))

    def test_a_workflow_that_the_watcher_does_not_answer_is_told_at_once(self):
        self.see(pane=(WORKFLOW % "audit").replace("❯ 1.", "  1.").replace("  3. No", "❯ 3. No"))
        line = self.see(3)
        self.assertEqual((line["event"], line["evidence"]["boat-1"]["dialog"]), ("stalled", "workflow"))

    def test_a_workflow_that_stays_after_the_key_is_told_at_once(self):
        stays = lambda client, boat, note: note(fb_crew.open_dialog(WORKFLOW % "audit")["text"]) or {
            "name": "workflow", "pressed": True, "gone": False, "pane": WORKFLOW % "audit"}
        with mock.patch.object(fb_crew, "accept", stays):
            self.assertEqual((self.see(pane=WORKFLOW % "audit"), self.see(3)["event"]), ({}, "stalled"))

    def test_after_a_takeover_it_is_told_again(self):
        self.quiet(1, pane=self.dialog())
        self.watcher.tell_again()
        self.assertEqual([line["event"] for line in self.quiet(1)], ["stalled"])

    def test_an_ended_task_and_a_quoted_dialog_are_silent(self):
        self.assertEqual(self.quiet(1, pane=self.dialog() + "\n" + IDLE), [])
        self.change_task("reported")
        self.assertEqual(self.quiet(1, pane=self.dialog()), [])


class Told(StandIn):
    """What the owner typed to a boat in the live view is its own event, once, until firstboat has read it."""

    def tell(self, text):
        with fb_common.change() as state:
            return fb_task.told_by_owner(state, "boat-1", "one", text)

    def test_once_and_again_after_a_takeover_until_read(self):
        self.tell("Bitte auch Windows prüfen")
        line = self.see()
        self.assertEqual((line["event"], self.code, line["boats"]), ("told", 21, ["boat-1"]))
        message = line["evidence"]["boat-1"]["messages"][0]
        self.assertEqual((message["id"], message["task"], message["text"]), ("M1", "one", "Bitte auch Windows prüfen"))
        self.assertEqual(self.see(), {}, "told once")
        self.restart()
        self.assertEqual(self.see(), {}, "also after a restart of the watcher")
        self.tell("und Linux")
        self.assertEqual([one["id"] for one in self.see()["evidence"]["boat-1"]["messages"]], ["M2"])
        self.restart()
        self.watcher.tell_again()
        self.assertEqual([one["id"] for one in self.see()["evidence"]["boat-1"]["messages"]], ["M1", "M2"], "a takeover tells the unread again")
        with contextlib.redirect_stdout(io.StringIO()):
            fb_task.main(["told"])
        self.restart()
        self.watcher.tell_again()
        self.assertEqual(self.see(), {}, "read: no event")

    def test_a_report_comes_first_and_the_message_goes_along(self):
        self.see(report="done")   # a report is told after its second look
        self.tell("auch die Hilfe")
        line = self.see(3)
        self.assertEqual(line["event"], "report")
        self.assertEqual([part["event"] for part in line["other"]], ["told"])
        self.assertLess(fb_watch.URGENCY.index("report"), fb_watch.URGENCY.index("told"))
        self.assertLess(fb_watch.URGENCY.index("told"), fb_watch.URGENCY.index("stalled"))


class Timers(StandIn):
    """fb_watch_ticks.py in the loop: test_fb_watch_ticks.py has its rules, here is what the watcher does with them."""

    def setUp(self):
        super().setUp()
        self.patch(mock.patch.object(fb_boat, "Client", object))
        self.flag("open-decision-reminders")

    def flag(self, name):
        fb_common.write_text(os.path.join(self.home, "config", name), "")

    def ask_owner(self, seconds):
        with fb_common.change() as state:
            state["decisions"] = [{"id": "D1", "task": "one", "question": "which", "recommendation": "", "state": "open",
                                   "asked": fb_common.stamp(time.time() - seconds), "answer": "", "answered": ""}]

    def run_watch(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fb_watch.watch(argparse.Namespace(interval=30, stall=15, max_minutes=0.0001, takeover=False))
        return code, json.loads(out.getvalue())

    def test_an_old_open_decision_ends_the_watcher_with_one_row(self):
        self.ask_owner(7200)
        code, line = self.run_watch()
        self.assertEqual((code, line["event"], line["boats"]), (25, "check", []))
        self.assertRegex(line["evidence"]["lines"][0], "^check: open decision overdue: one key=D1 age=72..s$")
        self.assertEqual([(row["kind"], row["key"], row["payload"]) for row in fb_wake.read_rows(self.home)],
                         [("check", "open-decision:one:D1", line["evidence"]["lines"][0])])
        self.assertEqual(line["evidence"]["keys"], ["open-decision:one:D1"], "the supervision host finds the row by it")
        self.assertEqual(self.logged()[-1]["event"], "check")
        self.assertEqual(self.run_watch()[0], 17, "told, so quiet until the next one is due")

    def test_an_event_of_a_boat_goes_first_and_the_reminder_is_not_lost(self):
        self.ask_owner(7200)
        self.looks["boat-1"] = look(session="dead")
        fb_common.write_text(os.path.join(self.home, ".heartbeat-streak"), "4\n")
        self.assertEqual(self.run_watch()[1]["event"], "gone")
        self.assertEqual(fb_common.read_text(os.path.join(self.home, ".heartbeat-streak")), "0\n", "the sweep is at its base pace again")
        self.assertEqual(self.run_watch()[1]["event"], "check")

    def test_the_sweep_is_told_what_this_sample_saw(self):
        seen = []
        self.patch(mock.patch.object(fb_watch_ticks, "boats", lambda looks: seen.append(looks) or []))
        for answer, word in ((look(pane=WORKING), "working"), (look(pane=IDLE), "idle"), (look(session="dead"), "dead"), (FirstboatError(5, "no answer"), "unreadable")):
            self.looks["boat-1"] = answer
            self.watcher.sample()
            self.assertEqual(self.watcher.saw, {"boat-1": word})
        self.looks["boat-1"] = look(pane=WORKING)
        self.assertEqual(self.run_watch()[0], 17)
        self.assertEqual(seen[0], {"boat-1": "working"})

    def test_with_no_boat_left_the_watcher_stays_only_for_a_timer_that_is_on(self):
        self.put([], [task_row(state="waiting", boat=None)])
        self.assertEqual(self.run_watch()[0], 18)
        self.ask_owner(10)
        self.assertEqual(self.run_watch()[0], 17, "an open decision is watched")
        os.remove(os.path.join(self.home, "config", "open-decision-reminders"))
        self.assertEqual(self.run_watch()[0], 18)
        with fb_common.change() as state:
            state["decisions"] = []
        self.flag("progress-sweep")
        self.assertEqual(self.run_watch()[0], 17, "a waiting task is watched")
        fb_common.write_text(os.path.join(self.home, ".last-heartbeat"), "1\n")
        with mock.patch.dict(os.environ, {"FB_PROGRESS_GRACE_SECS": "0"}):
            code, line = self.run_watch()
        self.assertEqual((code, line["evidence"]["lines"]), (25, ["check: progress-orphan one queued-ready"]))


class Housekeeping(StandIn):
    def test_every_10_minutes_and_not_without_the_service(self):
        swept = []
        self.patch(mock.patch.object(fb_boat, "sweep", lambda client, only: swept.append(sorted(only)) or ([], {})))
        with fb_common.change() as state:
            state["boats"].append(boat_row("boat-2", "two", self.now, state="stopped", token="t2",
                                           work={"fetched_at": 5, "clean_at_stop": True}))
            state["tasks"].append(task_row("two", "landed", "boat-2"))
        self.sync_error = fb_boat.Unreachable("away")
        self.see()
        self.assertEqual(swept, [], "the list did not answer")
        self.sync_error = None
        self.quiet(9)
        self.assertEqual(swept, [["t2"]])
        self.quiet(2)
        self.assertEqual(swept, [["t2"], ["t2"]])


class Heartbeat(StandIn):
    def left_over(self, seconds):
        self.change_boat(runs=[{"from": self.now, "until": None, "deadline": self.now + seconds}])

    def renewed(self, pane=None, left=600, **changes):
        self.left_over(left)
        self.extended = []
        self.see(**dict(changes, pane=WORKING if pane is None else pane))
        return self.extended

    def test_a_working_boat_is_moved_to_an_hour_from_now(self):
        self.assertEqual(self.renewed(left=3600), [], "nothing is used up yet")
        self.assertEqual(self.renewed(left=3040), [])
        self.assertEqual(self.renewed(left=2990), ["boat-1"], "10 minutes are used up")
        self.change_task("sent")
        self.assertEqual(self.renewed(), ["boat-1"])

    def test_the_hours_of_the_order_count(self):
        with fb_common.change() as state:
            state["settings"]["ttl"] = 10 * 3600
        self.assertEqual(self.renewed(left=3600), ["boat-1"], "a night was ordered while the boat ran")
        self.assertEqual(self.renewed(left=10 * 3600 - 300), [])

    def test_an_idle_boat_is_never_renewed(self):
        for pane in (IDLE, "", "Claude is gone", IDLE.replace("Ready.", "I was told: press esc to interrupt · 2 shells"), WORKING_ABOVE):
            self.assertEqual(self.renewed(pane=pane), [], pane)
        self.extended = []
        self.quiet(50, pane=IDLE)
        self.assertEqual(self.extended, [])

    def test_a_gap_in_the_watch_is_no_sign_of_work(self):
        self.quiet(31, pane=IDLE.replace("(shift+tab to cycle)", "· 1 shell · ↓ to manage"))
        self.left_over(600)
        self.extended = []
        self.see(seconds=600)
        self.see()
        self.assertEqual(self.extended, [])

    def test_a_finished_or_asking_boat_is_never_renewed(self):
        for changes in ({"report": "r"}, {"question": "q"}, {"session": "dead"}, {"session": "none"}):
            self.assertEqual(self.renewed(**dict({"report": None, "question": None, "session": "alive"}, **changes)), [], changes)
        self.looks["boat-1"] = look()
        for state in ("question", "reported", "checked"):
            self.change_task(state)
            self.assertEqual(self.renewed(), [], state)
            self.assertEqual(self.renewed(), [], state)

    def test_a_fix_after_a_fetched_report_is_work(self):
        self.change_boat(work={"fetched_report": "r"})
        self.assertEqual(self.renewed(report="r"), ["boat-1"])
        self.assertEqual(self.renewed(report="r2"), [])

    def test_a_boat_that_does_not_answer_is_not_renewed(self):
        self.left_over(600)
        self.looks["boat-1"] = FirstboatError(5, "slow")
        self.see()
        self.assertEqual(self.extended, [])

    def test_helpers_in_the_background_count_while_something_changes(self):
        for footer in ("1 shell", "3 local agents", "2 shells"):
            self.assertEqual(self.renewed(pane=IDLE.replace("(shift+tab to cycle)", "· %s · ↓ to manage" % footer)), ["boat-1"], footer)
        self.quiet(31)
        self.left_over(600)
        self.extended = []
        self.see()
        self.assertEqual(self.extended, [], "a server left running is no work")

    def test_agents_below_the_footer_are_work_while_something_changes(self):
        """The main turn has ended, its background agents work on: each has a row with a running clock."""
        rows = "\n  ⏺ main\n  ◯ general-purpose  Review the parser   %s · ↓ %d.1k tokens"
        self.assertEqual(self.renewed(pane=IDLE + rows % ("2m15s", 3)), ["boat-1"])
        self.assertEqual(self.renewed(pane=IDLE.replace("Ready.", "◯ is a circle")), [], "only below the input line")
        self.see(pane=IDLE + rows % ("2m15s", 3))
        for count in range(64):
            self.see(pane=IDLE + rows % ("%s%dm%02ds" % ("1h" if count > 40 else "", count % 60, count % 60), count))
        self.assertEqual(self.renewed(pane=IDLE + rows % ("1h9m1s", 99)), [], "a hung agent whose clock runs is no work")

    def test_refused_for_money_is_told_once(self):
        self.left_over(2900)
        self.looks["boat-1"] = look(pane=WORKING)
        self.refuse = FirstboatError(fb_common.LIMIT_REACHED, "the limit of $5 is reached")
        line = self.see()
        self.assertEqual((line["event"], self.code), ("limit", 16))
        self.assertEqual(line["evidence"]["boat-1"]["minutes_left"], 48)
        self.restart()
        self.assertEqual([self.see(), self.see()], [{}, {}])
        self.assertEqual(len(self.extended), 1)
        self.quiet(7)
        self.assertEqual(len(self.extended), 2, "asked again later, without a second event")

    def test_a_long_order_is_asked_again_soon_after_a_refusal(self):
        with fb_common.change() as state:
            state["settings"]["ttl"] = 10 * 3600
        self.left_over(3000)
        self.looks["boat-1"] = look(pane=WORKING)
        self.refuse = FirstboatError(fb_common.LIMIT_REACHED, "the limit of $5 is reached")
        self.assertEqual(self.see()["event"], "limit")
        self.refuse = None    # the user raised the limit at once
        self.quiet(7)
        self.assertGreaterEqual(len(self.extended), 2)

    def test_the_limit_is_told_again_when_it_is_reached_after_a_resume(self):
        self.left_over(2900)
        self.looks["boat-1"] = look(pane=WORKING)
        self.refuse = FirstboatError(fb_common.LIMIT_REACHED, "the limit of $5 is reached")
        self.assertEqual(self.see()["event"], "limit")
        self.change_boat(state="stopped")
        self.see()
        self.change_boat(state="running", runs=[{"from": self.now, "until": None, "deadline": self.now + 2900}])
        self.assertEqual(self.see()["event"], "limit", "a new run, a new warning")

    def test_three_due_boats_are_renewed_once_each(self):
        with fb_common.change() as state:
            state["boats"] = [boat_row(name, task, now=self.now, left=600) for name, task in (("boat-1", "one"), ("boat-2", "two"), ("boat-3", "three"))]
            state["tasks"] = [task_row(task, boat=name) for name, task in (("boat-1", "one"), ("boat-2", "two"), ("boat-3", "three"))]
        self.looks = {name: look(pane=WORKING) for name in ("boat-1", "boat-2", "boat-3")}
        self.restart()
        self.now += 30
        self.watcher.sample()
        self.assertEqual(sorted(self.extended), ["boat-1", "boat-2", "boat-3"])

    def test_other_failure_is_tried_again(self):
        self.left_over(2900)
        self.looks["boat-1"] = look(pane=WORKING)
        self.refuse = FirstboatError(5, "no answer")
        self.assertEqual([self.see(), self.see()], [{}, {}])
        self.assertEqual(len(self.extended), 2)


class Narrow(StandIn):
    """The screens measured from 46 to 140 columns (screens_fixture.py), as the probe gives them: plain text."""

    def setUp(self):
        super().setUp()
        import screens_fixture
        self.screens = [(name, does, fb_common.plain("\n".join(rows))) for name, does, width, rows in screens_fixture.measured()]

    def test_a_turn_is_seen_at_every_width(self):
        old = {"changed": self.now - fb_watch.BACKGROUND - 1}
        for name, does, pane in self.screens:
            look = {"session": "alive", "pane": pane, "report": None, "question": None}
            self.assertEqual(does == fb_common.WORKS, fb_watch.works({"state": "working"}, {}, old, look, self.now), name)
            self.assertIsNone(fb_watch.refusal(look), name)
            self.assertEqual("", fb_watch.used_up(look), name)

    def test_a_cut_footer_renews_the_boat(self):
        for name, does, pane in self.screens:
            if name.startswith(("work_", "done_long", "idle_start", "trust", "dialog")):   # no helpers in the background
                self.assertEqual(["boat-1"] if does == fb_common.WORKS else [], self.renewed(pane=pane), name)

    def test_the_running_clock_and_the_cut_footer_are_no_change(self):
        for name, does, pane in self.screens:
            if does == fb_common.WORKS:
                left = "\n".join(fb_watch.screen(pane))
                self.assertNotIn("esc to interr", left, name)
                self.assertNotRegex(left, r"(?m)^\S+… ", name)

    def renewed(self, pane, left=600):
        self.change_boat(runs=[{"from": self.now, "until": None, "deadline": self.now + left}])
        self.extended = []
        self.see(pane=pane)
        return self.extended


class Login(StandIn):
    def screen(self, above="", line=None):
        return (REFUSED % (above, RULES, RULES)).replace("Please run /login · API Error: 401 Invalid authentication credentials", line or "Please run /login · API Error: 401 x")

    def test_a_refused_login_is_told_once_per_refusal(self):
        line = self.see(pane=REFUSED % ("", RULES, RULES))
        self.assertEqual((line["event"], self.code), ("login", 19))
        evidence = line["evidence"]["boat-1"]
        self.assertEqual(evidence["claude"], "Please run /login · API Error: 401 Invalid authentication credentials")
        for part in ("boat-1 is not signed in", "Start no more boats", "fb_boat.py view --boat boat-1"):
            self.assertIn(part, evidence["say"])
        self.restart()
        notice = " " * 60 + "ctrl+y to paste deleted text\n"
        self.assertEqual([self.see(), self.see(pane=REFUSED % (notice, RULES, RULES))], [{}, {}], "the same refusal")
        again = "❯ go on\n∷ Please run /login · API Error: 401 Invalid authentication credentials\n"
        self.assertEqual(self.see(pane=REFUSED % (again, RULES, RULES))["event"], "login", "a new refusal")
        self.assertEqual(self.see(pane=IDLE), {})
        self.assertEqual(self.see(pane=REFUSED % ("", RULES, RULES))["event"], "login")
        self.restart()
        self.watcher.tell_again()
        self.assertEqual(self.see()["event"], "login", "a takeover tells it again")

    def test_the_wordings(self):
        for line in ("Login expired · Please run /login", "Not logged in · Please run /login", "OAuth token revoked · Please run /login",
                     "Invalid API key · Fix external API key", "Session expired. Please run /login to sign in again."):
            self.see(pane=IDLE)
            self.assertIn("not signed in", self.see(pane=self.screen(line=line))["evidence"]["boat-1"]["say"], line)
        self.see(pane=IDLE)
        say = self.see(pane=self.screen(line="Credit balance too low · Add funds: https://x.invalid").replace("∷", "  ⎿ "))["evidence"]["boat-1"]["say"]
        self.assertIn("no credit", say)

    def test_what_is_no_refused_login(self):
        refused = REFUSED % ("", RULES, RULES)
        for pane in (refused + " · esc to interrupt", self.screen(line="Not logged in users now see the form"), self.screen("● Ready.\n"),
                     self.screen("❯ Login expired\n"), "∷ Login expired · Please run /login", IDLE.replace("❯\xa0", "❯\xa0Login expired")):
            self.assertEqual(self.see(pane=pane), {}, pane)
        self.change_task("reported")
        self.assertEqual(self.see(pane=refused), {})


class TellAgain(StandIn):
    def again(self):
        self.restart()
        self.watcher.tell_again()

    def test_a_report_that_was_not_fetched(self):
        self.see(report="r")
        self.assertEqual(self.see()["event"], "report")
        self.restart()
        self.assertEqual([self.see(), self.see()], [{}, {}], "a plain start tells nothing twice")
        self.again()
        self.assertEqual([self.see(), self.see().get("event"), self.see()], [{}, "report", {}])
        self.change_boat(work={"fetched_report": "r"})
        self.again()
        self.assertEqual([self.see(), self.see()], [{}, {}], "it is fetched")

    def inbox(self):
        """A message in a real inbox, on this machine, with the ladder's clock on the test's."""
        root = os.path.join(self.home, "inbox")
        self.rings, self.ring_code = [], fb_send.RUNG

        class Local(fb_task_inbox.Inbox):
            def __init__(inbox, client, boat, task):
                super().__init__(root, task, self.now)

            def doorbell(inbox):
                return "the line"

        def ring(client, boat, line):
            self.rings.append(line)
            return self.ring_code, "" if self.ring_code == fb_send.RUNG else "typing failed"
        self.patch(mock.patch.object(fb_send, "BoatInbox", Local))
        self.patch(mock.patch.object(fb_crew, "ring_again", ring))
        self.patch(mock.patch.dict(os.environ, FM_WEDGE_ALARM_EXEC="discard", FM_CONFIG_OVERRIDE=self.home))
        self.patch(mock.patch.object(fb_inbox_watch.fb_wedge_alarm, "LAST_EPOCH", [0.0]))
        record = fb_task_inbox.write(root, "one", "go on")
        os.utime(record, (self.now, self.now))
        return record

    def test_an_unread_message_is_rung_and_then_told_once(self):
        record = self.inbox()
        seen = [self.see(pane=IDLE, inbox=1) for _ in range(12)]
        told = [line for line in seen if line]
        self.assertEqual((len(self.rings), [line["event"] for line in told]), (3, ["unread"]))
        self.assertEqual(self.code, 24 if not self.see(inbox=1) else None)
        self.assertEqual(told[0]["evidence"]["boat-1"]["record"], record)
        self.assertIn("after 3 doorbell delivery attempts", told[0]["evidence"]["boat-1"]["reason"])
        self.assertIn("unread", [row["kind"] for row in fb_wake.read_rows(fb_common.home())])

    def test_a_wake_that_could_not_be_queued_is_told_again(self):
        self.inbox()
        self.looks["boat-1"] = look(session="dead", inbox=1)
        self.now += 100
        self.assertIn("unread", self.watcher.sample()[0])
        self.assertFalse(os.path.exists(os.path.join(self.home, "inbox", "one", ".escalated")), "the marker waits for the queue")
        self.assertIn("unread", self.watcher.sample()[0])

    def test_an_open_question_is_not_rung_over(self):
        self.inbox()
        for _ in range(6):
            self.see(pane=IDLE, inbox=1, question="q1")
        self.assertEqual(self.rings, [])

    def test_a_message_held_for_five_minutes_raises_the_alarm(self):
        self.inbox()
        self.ring_code = fb_send.FAILED
        marker = os.path.join(self.home, ".steer-wedged")
        for _ in range(8):
            self.see(pane=IDLE, inbox=1)
        self.assertFalse(os.path.exists(marker))
        for _ in range(8):
            self.see(inbox=1)
        self.assertTrue(os.path.exists(marker))
        self.assertTrue(any("undelivered" in row.get("text", "") for row in self.logged()))
        self.see(inbox=0)
        self.assertFalse(os.path.exists(marker), "read: the alarm is over")

    def test_an_open_question(self):
        self.see(question="q")
        self.assertEqual(self.see()["event"], "question")
        self.again()
        self.see()
        self.assertEqual(self.see()["event"], "question")


class OneWatcher(Home):
    def test_damaged_state_as_a_command(self):
        fb_common.write_text(fb_common.state_path(), "{half")
        done = subprocess.run([sys.executable, WATCH], env=dict(os.environ, BOAT_BIN=FAKE), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", timeout=40)
        self.assertEqual((done.returncode, json.loads(done.stdout)["ok"], done.stderr), (4, False, ""))
        self.assertFalse(os.path.exists(os.path.join(self.home, "watch.lock")))

    def test_second_is_refused_and_takeover_ends_the_first(self):
        first, second = fb_watch.Lock(30), fb_watch.Lock(30)
        first.take(False)
        with self.assertRaises(FirstboatError) as caught:
            second.take(False)
        self.assertEqual(caught.exception.code, 3)
        second.take(True)
        with self.assertRaises(FirstboatError) as caught:
            first.beat()
        self.assertEqual(caught.exception.code, 5)
        first.drop()
        self.assertEqual(first.read()["token"], second.mine["token"], "the old one leaves the new lock alone")
        second.drop()
        self.assertIsNone(second.read())

    def test_dead_or_damaged_lock_is_taken(self):
        old = fb_watch.Lock(1)
        fb_common.write_text(old.path, json.dumps(dict(old.mine, beat=time.time() - 119)))
        with self.assertRaises(FirstboatError):
            fb_watch.Lock(1).take(False)
        for text in (json.dumps(dict(old.mine, beat=time.time() - 121)), "{half", "[]"):
            fb_common.write_text(old.path, text)
            new = fb_watch.Lock(1)
            new.take(False)
            self.assertEqual(new.read()["token"], new.mine["token"])


@unittest.skipIf(fb_fake_boat.NO_TMUX, fb_fake_boat.NO_TMUX)
class Program(Home):
    """fb_watch.py as a command, the real fb_boat.py and fb_crew.py, the fake boat and the fake claude."""

    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp(prefix="fb-watch-boat-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.fake, repo = os.path.join(self.root, "fake"), os.path.join(self.root, "demo")
        self.repo = repo
        config = os.path.join(self.root, "gitconfig")
        fb_common.write_text(config, "[user]\n name = Owner\n email = owner@example.invalid\n")
        fb_fake_claude.install(os.path.join(self.root, "template"))
        # the probe only tests that a login file is there; this one is empty
        fb_common.write_text(os.path.join(self.root, "template", ".claude", ".credentials.json"), "{}")
        self.fake_file("snapshots.json", {"firstboat": os.path.join(self.root, "template")})
        self.patch(mock.patch.dict(os.environ, {"FAKE_BOAT_DIR": self.fake, "BOAT_BIN": FAKE, "GIT_CONFIG_GLOBAL": config,
                                                "FIRSTBOAT_PAUSE": "0.05"}))
        self.patch(mock.patch.object(fb_crew, "POLL", 0.1))
        self.addCleanup(self.end_boats)
        fb_common.write_text(os.path.join(repo, "a.txt"), "one\n")
        for words in (["init", "-q", "-b", "main"], ["add", "a.txt"], ["commit", "-q", "-m", "one"]):
            fb_common.git(repo, *words)
        with fb_common.change() as state:
            state["projects"]["demo"] = {"path": repo, "allowed": fb_common.stamp(), "words": "yes"}
            state["settings"].update(limit=100.0)
            state["tasks"].append(dict(task_row(state="waiting", boat=None), project="demo"))
        fb_common.write_text(fb_task.brief_path("one"), "the brief\n")
        fb_crew.dispatch("one")

    def fake_file(self, name, value):
        fb_common.write_text(os.path.join(self.fake, name), value if isinstance(value, str) else json.dumps(value))

    def fakes(self):
        return json.loads(fb_common.read_text(os.path.join(self.fake, "boats.json")))

    def fake_boat(self, *words):
        subprocess.run([sys.executable, FAKE] + list(words) + ["--json"], check=False, stdout=subprocess.DEVNULL, timeout=30)

    def end_boats(self):
        for ident in self.fakes():
            if not ident.startswith("deleted-"):
                self.fake_boat("delete", ident, "--yes")

    def start(self, *options):
        child = subprocess.Popen([sys.executable, WATCH, "--interval", "0.3"] + list(options), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.addCleanup(lambda: child.poll() is None and (child.kill(), child.communicate()))
        return child

    def end(self, child):
        out, err = child.communicate(timeout=40)
        self.assertEqual(err, "")
        self.assertEqual(len(out.splitlines()), 1, out)
        return child.returncode, json.loads(out)

    def watch(self, *options):
        return self.end(self.start(*options))

    def until(self, check):
        end = time.time() + 15
        while not check():
            self.assertLess(time.time(), end, "waited too long")
            time.sleep(0.05)

    def running_watcher(self, *options):
        """Started, and at least one sample done."""
        with contextlib.suppress(FileNotFoundError):
            os.remove(fb_watch.memory_path())
        child = self.start(*options)
        self.until(lambda: os.path.exists(fb_watch.memory_path()) or child.poll() is not None)
        return child

    def test_work_report_fetch(self):
        child = self.running_watcher()
        self.assertEqual(self.task_state(), "sent")
        fb_crew.tell("boat-1", "commit b.txt")
        self.until(lambda: self.task_state() == "working")
        self.assertIsNone(child.poll(), "a commit alone does not end it")
        fb_crew.tell("boat-1", "write-report all good")
        code, line = self.end(child)
        self.assertEqual((code, line["event"], line["boats"]), (10, "report", ["boat-1"]))
        self.assertEqual(self.logged()[-1]["event"], "report")
        self.assertFalse(os.path.exists(os.path.join(self.home, "watch.lock")))
        told, boat = line["evidence"]["boat-1"], fb_common.load()["boats"][0]
        self.assertEqual((told["fetched"], told["commits"], told["branch"], told["stopped"]), (True, 1, "fb/one", True))
        self.assertEqual(fb_common.git(self.repo, "rev-parse", "fb/one"), told["commit"])
        self.assertIn("all good", fb_common.read_text(told["report"]))
        self.assertEqual((self.task_state(), boat["state"], boat["work"]["clean_at_stop"]), ("reported", "stopped", True))
        self.assertEqual(list(self.fakes().values())[0]["state"], "stopped")
        logged = len(self.logged())
        self.assertEqual(self.watch("--takeover")[0], 18, "nothing is left to watch, and nothing is told twice")
        self.assertEqual([line["event"] for line in self.logged()[logged:]], ["nothing"])

    def test_after_the_automatic_stop_check_and_a_fix_sent_back_go_on(self):
        fb_crew.tell("boat-1", "commit b.txt")
        fb_crew.tell("boat-1", "write-report all good")
        self.assertTrue(self.watch()[1]["evidence"]["boat-1"]["stopped"])
        proved = fb_land.check_on_boat("one", ["test -f b.txt"], 60, poll=0.1)
        self.assertEqual((proved["passed"], proved["stopped"], fb_common.load()["boats"][0]["state"]), (True, True, "stopped"))
        # a fix, in the order of landing.md step 3
        with fb_common.change() as state:
            fb_task.set_state(state, "one", "working")
        fb_boat.resume_boat("boat-1")
        fb_crew.send("one")
        fb_crew.restart("boat-1", "The brief changed at its end. Read it and continue.")
        self.assertEqual(self.watch("--max-minutes", "0.03")[0], 17, "the old report is not new")
        # the base moved: the crewmate gets it on the same boat
        fb_common.write_text(os.path.join(self.repo, "c.txt"), "two\n")
        for words in (["add", "c.txt"], ["commit", "-q", "-m", "two"]):
            fb_common.git(self.repo, *words)
        self.assertTrue(fb_crew.base("one")["sent"])
        fb_crew.tell("boat-1", "commit d.txt")
        fb_crew.tell("boat-1", "write-report better")
        code, line = self.watch()
        self.assertEqual((code, line["event"], fb_common.git(self.repo, "rev-parse", "fb/one")), (10, "report", line["evidence"]["boat-1"].get("commit")), line)
        self.assertEqual(fb_common.load()["boats"][0]["state"], "stopped")

    def test_a_refused_fetch_leaves_the_boat_running(self):
        fb_crew.tell("boat-1", "commit b.txt")
        fb_crew.tell("boat-1", "dirty")
        fb_crew.tell("boat-1", "write-report all good")
        code, line = self.watch()
        told = line["evidence"]["boat-1"]
        self.assertEqual((code, line["event"], told["fetched"], told["stopped"]), (10, "report", False, False))
        self.assertIn("not committed", told["refused"])
        self.assertEqual((self.task_state(), fb_common.load()["boats"][0]["state"]), ("working", "running"))
        self.assertEqual(list(self.fakes().values())[0]["state"], "ready", "the service's word for a boat that runs")

    def test_a_scouts_boat_goes_by_itself_after_the_automatic_stop(self):
        with fb_common.change() as state:
            state["tasks"][0]["kind"] = "scout"
        fb_crew.tell("boat-1", "write-report found it")
        self.assertTrue(self.watch()[1]["evidence"]["boat-1"]["stopped"])
        self.assertEqual(self.watch()[0], 18)
        self.assertEqual([ident for ident in self.fakes() if not ident.startswith("deleted-")], [])
        self.assertIn("found it", fb_common.read_text(os.path.join(self.home, "reports", "one.md")))

    def test_question_answer_and_a_dead_claude(self):
        fb_crew.tell("boat-1", "ask Which colour?")
        self.assertEqual(self.watch()[0], 11)
        self.assertEqual(self.task_state(), "question")
        fb_crew.answer("one", "blue")
        self.assertEqual(self.task_state(), "working")
        fb_crew.tell("boat-1", "die 1")
        code, line = self.watch()
        self.assertEqual((code, line["event"]), (12, "gone"))
        self.assertEqual(self.watch("--max-minutes", "0.03")[0], 17, "told once")

    def test_automatic_stop_then_nothing(self):
        child = self.running_watcher()
        self.fake_file("clock", "10000")
        code, line = self.end(child)
        self.assertEqual((code, line["event"]), (13, "stopped"))
        self.assertEqual(self.watch()[0], 18)

    def test_a_left_over_boat_goes_while_the_watcher_runs(self):
        fb_crew.tell("boat-1", "commit b.txt")
        fb_crew.tell("boat-1", "write-report all good")
        fb_crew.fetch("one", stop=False)    # a boat that still runs: the watcher is what ends it
        child = self.running_watcher()
        with fb_common.change() as state:
            state["tasks"][0]["state"] = "landed"
        self.assertEqual(self.end(child)[0], 18)
        self.assertEqual([ident for ident in self.fakes() if not ident.startswith("deleted-")], [])
        self.assertEqual([line["boat"] for line in self.logged() if line["event"] == "cleaned"], ["boat-1"])

    def test_stop_on_purpose_is_no_event(self):
        child = self.running_watcher()
        fb_boat.stop_boat("boat-1")
        self.assertEqual(self.end(child)[0], 18)

    def test_vanished_boat(self):
        child = self.running_watcher()
        self.fake_boat("delete", fb_common.load()["boats"][0]["id"], "--yes")
        self.assertEqual(self.end(child)[0], 12)

    def test_stalled_at_a_dialog(self):
        fb_crew.tell("boat-1", "dialog")
        code, line = self.watch()    # the 15 minutes are not waited for
        self.assertEqual((code, line["event"]), (14, "stalled"))
        self.assertIn("Do you want to proceed?", "\n".join(line["evidence"]["boat-1"]["pane"]))

    def test_a_workflow_is_accepted_while_the_watcher_runs_on(self):
        switches = os.path.join(self.fake, "boxes", list(self.fakes())[0], "home", ".fake_claude")
        fb_common.write_text(os.path.join(switches, "no-setting"), "")
        child = self.running_watcher()
        fb_crew.tell("boat-1", "workflow")
        self.until(lambda: "accepted" in [line["event"] for line in self.logged()] or child.poll() is not None)
        self.assertIsNone(child.poll(), "it wakes nobody")
        self.assertIn("workflow runs", fb_crew.read("boat-1"))
        fb_crew.tell("boat-1", "write-report all good")
        self.assertEqual(self.end(child)[0], 10)
        with open(os.path.join(os.path.dirname(switches), "claude.log"), encoding="utf-8") as handle:
            answers = [row["answer"] for row in map(json.loads, handle) if row.get("dialog") == "workflow"]
        self.assertEqual(answers, ["1. Yes, run it"])

    def test_expired_login_and_the_way_on(self):
        switch = os.path.join(self.fake, "boxes", list(self.fakes())[0], "home", ".fake_claude", "expired")
        fb_common.write_text(switch, "")
        self.assertTrue(fb_crew.tell("boat-1", "commit b.txt")["told"])
        code, line = self.watch()
        self.assertEqual((code, line["event"], line["evidence"]["boat-1"]["claude"]), (19, "login", "Login expired · Please run /login"))
        self.assertEqual(self.watch("--max-minutes", "0.03")[0], 17, "told once")
        # the user signs in at the boat's own screen
        fb_boat.Client().exec(fb_common.load()["boats"][0]["id"], "tmux send-keys -t =boat-1: -l /login; tmux send-keys -t =boat-1: Enter")
        self.until(lambda: not os.path.exists(switch))
        self.assertTrue(fb_crew.tell("boat-1", "write-report all good")["told"])
        self.assertEqual(self.watch()[0], 10)

    def test_network_away(self):
        self.fake_file("faults.json", [{"on": "exec", "kind": "cut", "times": 99}, {"on": "list", "kind": "cut", "times": 99}])
        code, line = self.watch()
        self.assertEqual((code, line["evidence"]["boat-1"]["network"]), (15, True))

    def test_renewal_and_its_refusal(self):
        def shorten():
            with fb_common.change() as state:
                state["boats"][0]["runs"][-1]["deadline"] = int(time.time()) + 900

        def ends():
            return fb_common.load()["boats"][0]["runs"][-1]["deadline"] - time.time(), list(self.fakes().values())[0]["deadline"]
        shorten()
        before = ends()
        time.sleep(1.1)
        self.assertEqual(self.watch("--max-minutes", "0.01")[0], 17)
        self.assertEqual(ends()[1], before[1], "idle: the boat's stop stays where it was")
        home = os.path.join(self.fake, "boxes", list(self.fakes())[0], "home")
        fb_common.write_text(os.path.join(home, ".fake_claude", "busy"), "")
        fb_crew.tell("boat-1", "say hello")
        self.assertEqual(self.watch("--max-minutes", "0.01")[0], 17)
        self.assertAlmostEqual(ends()[0], 3600, delta=30)
        self.assertAlmostEqual(ends()[1] - time.time(), 3600, delta=30)
        shorten()
        with fb_common.change() as state:
            state["settings"]["limit"] = 0.03
        code, line = self.watch()
        self.assertEqual((code, line["event"], line["evidence"]["boat-1"]["minutes_left"]), (16, "limit", 15))
        self.assertEqual(self.watch("--max-minutes", "0.03")[0], 17, "told once")

    def test_once_then_two_watchers_and_takeover(self):
        def files():
            return {name: fb_common.read_text(os.path.join(self.home, name)) for name in os.listdir(self.home)
                    if os.path.isfile(os.path.join(self.home, name))}
        before = files()
        code, line = self.watch("--once")
        self.assertEqual((code, line["boats"][0]["session"], line["boats"][0]["task_state"]), (0, "alive", "sent"))
        self.assertEqual(files(), before, "--once changes nothing")
        first = self.running_watcher()
        code, line = self.watch()
        self.assertEqual((code, line["ok"], line["pid"]), (3, False, first.pid))
        events = len(self.logged())
        second = self.start("--takeover")
        code, line = self.end(first)
        self.assertEqual((code, "event" in line, len(self.logged())), (5, False, events))
        self.assertIsNone(second.poll())
        second.terminate()
        second.communicate(timeout=10)
        self.assertFalse(os.path.exists(os.path.join(self.home, "watch.lock")))


if __name__ == "__main__":
    unittest.main()
