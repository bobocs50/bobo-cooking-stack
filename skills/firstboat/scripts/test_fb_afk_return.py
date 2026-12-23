#!/usr/bin/env python3
"""Tests of fb_afk_return.py, ported from firstmate's tests/fm-afk-return.test.sh (https://github.com/kunchenguid/firstmate, Copyright (c)
2026 Kun Chen, MIT License; the notice is in fb_afk_return.py). The cases about the supervision host's engine have no counterpart here.
Run `python test_fb_afk_return.py` (exit 0 or 1)."""

import json
import os
import re
import subprocess
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_afk_contract  # noqa: E402
import fb_afk_return  # noqa: E402
import fb_afk_start  # noqa: E402
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_decisions  # noqa: E402
import fc_init  # noqa: E402
import test_fb_afk_launch  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_afk_return.py")
MARK = "per your away instructions: "


def task_row(slug="one", state="working", **more):
    return dict({"slug": slug, "kind": "ship", "project": "tally", "state": state, "ask": "a", "steps": [], "out_of_scope": [], "done_when": "d",
                 "proof": "p", "waits_on": [], "boat": "boat-1", "commit": None, "history": [], "created": fb_common.stamp()}, **more)


def boat_row(name="boat-1", task="one", state="running", **more):
    now = time.time()
    return dict({"name": name, "number": int(name[5:]), "id": "bx_" + name, "token": "t", "kind": "crew", "state": state, "size": "large",
                 "task": task, "project": "tally", "runs": [{"from": now, "until": None, "deadline": now + 3600}], "created": fb_common.stamp(),
                 "note": "", "work": None}, **more)


class Case(test_fb_afk_launch.Case):
    def setUp(self):
        super().setUp()
        self.gate = fb_afk_return.gate_path()

    def back(self, *args):
        code, out, err = self.run_it(*args, module=fb_afk_return)
        return code, out + err

    def clear(self, *args):
        code, said = self.back(*args)
        self.assertEqual(0, code, said)
        self.assertIn("catch-up clear; ordinary captain work may proceed", said)
        self.assertFalse(os.path.exists(self.gate))
        return said

    def gated(self, *args):
        code, said = self.back(*args)
        self.assertEqual(3, code, said)
        self.assertTrue(os.path.exists(self.gate))
        self.assertNotIn("WAKE_ACK_REQUIRED", said)
        return said

    def enter(self, *args):
        self.assertEqual(0, self.run_it("enter", *args)[0])

    def put(self, tasks=(), boats=(), decisions=()):
        with fb_common.change() as state:
            state["tasks"], state["boats"], state["decisions"] = list(tasks), list(boats), list(decisions)

    def decision(self, ident="D1", task="one", state="open", **more):
        return dict({"id": ident, "task": task, "question": "A or B?", "recommendation": "", "state": state, "asked": fb_common.stamp(),
                     "answer": "", "answered": ""}, **more)

    def crew(self, *rows, history=()):
        """crew.md with one row for each (slug, state, worktree)."""
        table = ["| %s | ship | login-1 | %s | fc/%s | %s | 2026-12-20 10:00 | - |" % (slug, tree, slug, state) for slug, state, tree in rows]
        fb_common.write_text(os.path.join(self.repo, ".firstclaude", "crew.md"), "\n".join(
            ["# Crew", "", "First mate: mate", ""] + fc_init.CREW_TABLE + ["", "Launch up to 0", ""] + fc_init.TASKS[:4] + table + fc_init.TASKS[4:] + list(history)) + "\n")

    def status(self, name, *lines):
        path = os.path.join(self.root, "mates", "state", name)
        fb_common.write_text(path + ".meta", "kind=secondmate\n")
        fb_common.write_text(path + ".status", "".join(line + "\n" for line in lines))
        return path + ".status"

    def record_archived(self):
        [name] = [name for name in os.listdir(fb_afk_contract.archive_dir()) if "superseded" not in name]
        return os.path.join(fb_afk_contract.archive_dir(), name)

    def part(self, said, title):
        """The lines under one title of the brief."""
        after = said.split("\n" + title + "\n", 1)[1]
        return after[:re.search(r"^(?! )", after, re.M).start()]


class Gate(Case):
    def test_a_blocker_holds_the_gate_with_its_evidence_until_it_is_repaired(self):
        self.enter("--words", "words")
        self.put([task_row(state="question")], [boat_row()])
        fb_wake.append(self.home, "report", "boat-9", "{}")
        fb_afk_start.escalate_add("one: blocked")
        with mock.patch.object(fb_afk_start, "inject", side_effect=OSError("disk full")):
            said = self.gated()
        self.assertIn("firstboat-actionable blocker: one [key=question]", said)
        rows = fb_common.read_text(self.gate)
        self.assertIn("evidence\tescalation\tone: blocked\n", rows)
        self.assertEqual(1, len(re.findall(r"^evidence\twake\t.* report boat-9", rows, re.M)))
        self.assertFalse(os.path.exists(self.record), "away mode is over")
        code, said = self.back("guard")
        self.assertEqual(4, code)
        self.assertIn("return catch-up is pending", said)
        self.assertEqual(0, self.back("catchup-summary")[0])
        self.assertEqual("1\t\n", self.run_it("catchup-summary", module=fb_afk_return)[1])

        self.gated("begin")   # idempotent: every row once
        again = fb_common.read_text(self.gate)
        self.assertEqual(1, again.count("evidence\tescalation\t"))
        self.assertEqual(1, len(re.findall(r"^evidence\twake\t", again, re.M)))
        self.assertEqual(1, len(os.listdir(fb_afk_contract.archive_dir())), "the record was archived once")

        self.put([task_row(state="working")], [boat_row()])
        said = self.clear("check")
        self.assertIn("WAKE_ACK_REQUIRED: after handling completes, run fb_wake.py ack --boats --actor captain --seq 1", said)
        self.assertEqual(1, len(fb_wake.read_rows(self.home)), "the wake is kept until somebody handled it")
        self.assertFalse(os.path.exists(fb_afk_start.buffer_path()))
        self.clear("check")
        self.assertEqual(0, self.back("guard")[0])
        self.assertEqual(1, self.back("catchup-summary")[0])

    def test_only_an_open_decision_for_the_task_reclassifies_its_blocker(self):
        self.enter()
        boat, other = boat_row(state="stopped"), self.decision(task="other")
        self.put([task_row(state="question")], [boat], [other])
        self.assertIn("one [key=boat-stopped]", self.gated())
        self.put([task_row(state="question")], [boat], [self.decision()])
        said = self.clear("check")
        self.assertIn("  - D1 one: A or B?", self.part(said, "Waiting on you:"))

    def test_a_decision_of_the_captain_is_no_blocker(self):
        self.enter()
        self.status("backend", "needs-decision [key=api-shape]: choose the API shape")
        said = self.clear()
        self.assertIn("backend [key=api-shape] needs your decision: choose the API shape", self.part(said, "Waiting on you:"))

    def test_a_secondmates_blocked_line_holds_until_it_is_resolved(self):
        self.enter()
        self.status("backend", "blocked [key=vendor]: the vendor is down")
        self.assertIn("firstboat-actionable blocker: backend [key=vendor] the vendor is down", self.gated())
        self.status("backend", "blocked [key=vendor]: the vendor is down", "resolved [key=vendor]: external wait, the vendor owns it")
        self.clear("check")

    def test_an_orphaned_laptop_task_and_a_boat_that_is_gone_are_blockers(self):
        self.enter()
        self.crew(("login-fix", "orphaned", "-"))
        self.put([task_row()], [boat_row(state="gone")])
        said = self.gated()
        self.assertIn("login-fix [key=orphaned]", said)
        self.assertIn("one [key=boat-gone]", said)
        fc_decisions.add(self.repo, "Start login-fix again?", task="login-fix", state="held")
        self.put([task_row(state="dropped")], [])
        self.clear("check")

    def test_away_mode_cannot_be_entered_again_before_the_catch_up_is_done(self):
        self.enter()
        self.put([task_row(state="question")], [boat_row()])
        self.gated()
        self.assertEqual(1, self.run_it("enter")[0])

    def test_guard_refuses_while_the_record_or_a_flag_stands(self):
        self.enter()
        code, said = self.back("guard")
        self.assertEqual(3, code)
        self.assertIn("away mode is still active", said)
        self.clear()
        self.assertEqual(0, self.back("guard")[0])

    def test_a_shutdown_that_fails_is_tried_again_by_check(self):
        self.enter()
        with mock.patch.object(fc_decisions, "away", side_effect=OSError("in use")):
            said = self.gated()
        self.assertIn("away-mode shutdown failed; lifecycle state preserved for retry", said)
        self.assertTrue(os.path.exists(self.record))
        self.clear("check")
        self.assertFalse(os.path.exists(self.record))

    def test_a_brief_nobody_could_read_keeps_the_gate(self):
        self.enter()
        fb_wake.append(self.home, "report", "boat-9", "{}")
        with mock.patch.object(fb_afk_return, "publish", lambda text: False):
            self.gated()
        self.assertIn("recovery evidence publication failed", fb_common.read_text(self.gate))
        self.assertIn("report boat-9", self.clear("check"))
        self.assertEqual(1, len(fb_wake.read_rows(self.home)))

    @unittest.skipUnless(os.path.exists("/dev/full"), "needs /dev/full")
    def test_a_full_output_is_noticed(self):
        self.enter()
        with open("/dev/full", "w") as full:
            done = subprocess.run([sys.executable, SCRIPT], stdout=full, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(3, done.returncode, done.stderr)
        self.assertTrue(os.path.exists(self.gate))

    def test_the_wakes_of_each_project_get_their_own_acknowledgement(self):
        self.enter()
        fb_wake.append(os.path.join(self.repo, ".firstclaude"), "report", "login-fix", "{}")
        self.assertIn('run fb_wake.py ack --repo "%s" --actor captain --seq 1' % self.repo, self.clear())


class Records(Case):
    def test_a_damaged_record_keeps_the_gate_until_it_is_repaired(self):
        self.enter("--words", "words")
        good = fb_common.read_text(self.record)
        fb_common.write_text(self.record, good.replace("version: 2", "version: x"))
        self.assertIn("away-posture record unreadable: %s; catch-up stays gated" % self.record, self.gated())
        self.gated("check")
        fb_common.write_text(self.record, good)
        self.assertIn("    words", self.clear("check"))

    def test_a_damaged_record_that_disappears_is_still_required(self):
        self.enter()
        fb_common.write_text(self.record, "version: 2\n")
        self.gated()
        os.remove(self.record)
        self.assertIn("away-posture record missing: %s" % self.record, self.gated("check"))

    def test_a_missing_archive_keeps_the_gate(self):
        self.enter()
        self.put([task_row(state="question")], [boat_row()])
        self.gated()
        self.put()
        path = self.record_archived()
        text = fb_common.read_text(path)
        os.remove(path)
        self.assertIn("archived away-posture record missing", self.gated("check"))
        fb_common.write_text(path, text)
        self.clear("check")

    def test_an_unreadable_replaced_record_keeps_the_gate_even_when_it_is_removed(self):
        self.enter("--words", "first words")
        self.enter("--words", "second words")
        [path] = [os.path.join(fb_afk_contract.archive_dir(), name) for name in os.listdir(fb_afk_contract.archive_dir())]
        text = fb_common.read_text(path)
        fb_common.write_text(path, "garbage\n")
        self.assertIn("superseded away-posture record unreadable: %s" % path, self.gated())
        os.remove(path)
        self.assertIn("superseded away-posture record missing: %s" % path, self.gated("check"))
        fb_common.write_text(path, text)
        said = self.part(self.clear("check"), "Your instructions:")
        self.assertLess(said.index("first words"), said.index("second words"))
        self.assertIn("your words superseded at 20", said)

    def test_crew_records_that_cannot_be_read_keep_the_gate(self):
        self.enter()
        path = fb_common.state_path()
        fb_common.write_text(path, "{")
        self.assertIn("status file unreadable: %s" % path, self.gated())
        os.remove(path)
        decisions = fc_decisions.path_of(self.repo)
        good = fb_common.read_text(decisions)
        fb_common.write_text(decisions, "nothing of a table\n")
        self.assertIn("held listing unavailable", self.gated("check"))
        fb_common.write_text(decisions, good)
        self.clear("check")

    def test_a_mailbox_or_a_queue_that_cannot_be_read_keeps_the_gate(self):
        self.enter()
        fb_wake.append(self.home, "report", "boat-9", "{}")
        with mock.patch.object(fb_afk_start, "delivered", side_effect=OSError("no access")), \
                mock.patch.object(fb_wake, "drain", side_effect=OSError("no access")):
            said = self.gated()
        self.assertIn("outcome store unreadable, catch-up stays gated", said)
        self.assertIn("durable wake drain failed", said)
        self.clear("check")

    def test_a_window_with_only_the_flag_is_told_as_such(self):
        fc_decisions.away(self.repo, "on", "at lunch")
        said = self.clear()
        self.assertIn("(no away-posture record for this window; away flag only)", said)
        self.assertRegex(said, r"=== Return brief \(away 20.*Z -> 20.*Z, ")
        self.assertIsNone(self.flag())


class Brief(Case):
    TITLES = ["Supervisor health:", "Your instructions:", "Waiting on you:", "Tried and failed, or could not be fixed:", "Landed, cleanup due:",
              "Handled while away:"]

    def test_the_whole_brief_from_the_records(self):
        self.enter("--words", "merge the windows fix when green\nand keep going")
        tree = os.path.join(self.root, "tree")
        os.makedirs(tree)
        now = fb_common.stamp()
        self.put([task_row("one", "checked", history=["2020-01-01 00:00:00 long ago", now + " " + MARK + "landed the windows fix"]),
                  task_row("two", "dropped", history=[now + " working -> dropped: no way to test it"]),
                  task_row("three", "landed", boat="boat-3")],
                 [boat_row("boat-3", "three", "stopped")],
                 [self.decision(task=None), self.decision("D2", None, "answered", answer=MARK + "took B", answered=now)])
        self.crew(("login-fix", "landed", tree), ("copy", "reported", "-"),
                  history=["", "## copy", "", "- %s reported" % now[:16]])
        fc_decisions.add(self.repo, "Blue or green?", task="copy", state="held")
        self.status("backend", "failed: the vendor refused the login")
        fb_afk_start.escalate_add("one: needs-decision: A or B?")
        said = self.clear()
        places = [said.index("\n" + title + "\n") for title in self.TITLES] + [said.index("\nCost: ")]
        self.assertEqual(sorted(places), places, "the order is fixed")
        words = self.part(said, "Your instructions:")
        self.assertIn("  your words at entry:\n    merge the windows fix when green\n    and keep going\n  the away session acted on them:\n", words)
        self.assertIn("    - one: %slanded the windows fix" % MARK, words)
        self.assertIn("    - D2: %stook B" % MARK, words)
        waiting = self.part(said, "Waiting on you:")
        for part in ("  - D1 -: A or B?", "  - D1 copy (tally, held): Blue or green?", "  - one: checked, waits for your yes to land",
                     "  escalated by the away session:", "Supervisor escalate (1 event(s)): one: needs-decision: A or B?"):
            self.assertIn(part, waiting)
        failed = self.part(said, "Tried and failed, or could not be fixed:")
        self.assertIn("  - two: dropped: no way to test it", failed)
        self.assertIn("  - backend: failed: the vendor refused the login", failed)
        landed = self.part(said, "Landed, cleanup due:")
        self.assertIn("three: landed and boat-3 is still there", landed)
        self.assertIn("login-fix: landed and its worktree in tally is still there", landed)
        handled = self.part(said, "Handled while away:")
        self.assertIn("  5 outcome(s) handled by the away session (4 routine, 1 escalated above)", handled)
        self.assertNotIn("long ago", said)
        self.assertRegex(said, r"Cost: 5 outcome\(s\) recorded \(4 routine, 1 captain\); 1 task\(s\) live at return\. Rented boats in this window: ")
        self.assertNotIn("catch-up wake: ", said, "the digest is shown once, not again as a wake")
        import fb_inbox
        self.assertEqual([], fb_inbox.receipts(self.home)["pending"], "told now, so it waits for nobody")

    def test_backlog_tasks_held_for_the_captain_wait_on_them(self):
        import fc_captain_hold
        import fc_home
        home = fc_home.Home()
        fb_common.write_text(home.backlog, "## In flight\n\n## Queued\n\n## Done\n")
        fc_captain_hold.hold(home, "colour", "blue or [green]?", title="Pick the colour")
        self.enter()
        self.assertIn("  - colour: held in the backlog: blue or [green]?", self.part(self.clear(), "Waiting on you:"))
        self.enter()
        os.rename(home.backlog, home.backlog + ".aside")
        os.mkdir(home.backlog)
        self.assertIn("held listing unavailable: %s" % home.backlog, self.gated())
        os.rmdir(home.backlog)
        os.rename(home.backlog + ".aside", home.backlog)
        self.clear("check")

    def test_a_quiet_window(self):
        self.enter()
        said = self.clear()
        self.assertIn("no detected gap: nothing was left to watch at return", said)
        self.assertIn("  (no away instructions recorded)\n  the away session took no action under them.", said)
        self.assertEqual("  (nothing)\n", self.part(said, "Waiting on you:"))
        self.assertIn("(no routine outcomes recorded for this window)", said)
        self.assertNotIn("WAKE_ACK_REQUIRED", said)

    def test_health_leads_with_a_gap_and_a_repeat_keeps_the_first_look(self):
        self.enter()
        self.put([task_row(state="question")], [boat_row()])
        said = self.gated()
        self.assertTrue(said.split("\n")[1:3] == ["Supervisor health:", "  - GAP: the watcher of the boats was not running at return"], said)
        self.put([task_row()], [boat_row()])
        self.lock()
        self.assertIn("GAP: the watcher of the boats", self.clear("check"))

    def lock(self):
        import fb_watch
        fb_watch.Lock(30).write()

    def test_a_live_watcher_is_no_gap(self):
        self.enter()
        self.put([task_row()], [boat_row()])
        self.lock()
        self.assertIn("supervision ran with no detected gap", self.clear())

    def test_a_watcher_that_just_woke_the_session_is_no_gap(self):
        self.enter()
        self.put([task_row()], [boat_row()])
        fb_common.write_text(os.path.join(self.home, "autoarm.json"), json.dumps({"session": "s", "open": False}))
        fb_common.write_text(os.path.join(self.home, "watch.json"), "{}")
        said = self.clear()
        self.assertIn("a wake was being handled at return", said)
        self.assertNotIn("GAP:", said)

    def test_an_old_beat_and_a_wedged_delivery_are_told(self):
        self.enter()
        self.put([task_row()], [boat_row()])
        path = os.path.join(self.home, "watch.json")
        fb_common.write_text(path, "{}")
        os.utime(path, (time.time() - 4000,) * 2)
        fb_common.write_text(fb_afk_start.wedge_path(), "fb away-mode inject WEDGED: 4555s undelivered\n")
        health = self.part(self.clear(), "Supervisor health:")
        self.assertRegex(health, r"the watcher beat of the boats was 40[0-9][0-9]s old at return \(grace 300s\)")
        self.assertIn("delivery wedged: fb away-mode inject WEDGED: 4555s undelivered", health)

    def test_usage(self):
        self.assertEqual(0, self.back("--help")[0])
        for args in (("nonsense",), ("begin", "now")):
            self.assertEqual(2, self.back(*args)[0])


if __name__ == "__main__":
    unittest.main()
