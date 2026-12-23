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

Tests for fb_progress_sweep.py, from firstmate's tests/fm-progress-sweep.test.sh. Run: python test_fb_progress_sweep.py

Made-up homes in a temp folder, no boat, no terminal, no network. The anchor case is firstmate's: a task in flight whose worker had
died, and finished work nobody landed, with no blocker, hold or wait. A paused, a held and a blocked one stay silent.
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
import fb_progress_sweep as sweep
import fc_tasks_axi
from fb_common import stamp

SWEEP = os.path.join(HERE, "fb_progress_sweep.py")


class Home(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fb-sweep-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "firstboat")
        names = {"FIRSTBOAT_HOME": self.home, "CLAUDE_CONFIG_DIR": os.path.join(self.root, "cfg"), "FC_HOME": os.path.join(self.root, "crew")}
        patcher = mock.patch.dict(os.environ, names)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("FB_PROGRESS_GRACE_SECS", "FC_STATE_OVERRIDE", "FC_DATA_OVERRIDE", "FC_CONFIG_OVERRIDE"):
            os.environ.pop(name, None)
        self.old = time.time() - 7200

    def write(self, path, text, when=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.utime(path, (when or self.old,) * 2)
        return path

    def found(self, *sources):
        return {name: "%s %s" % (verdict, reason) for verdict, name, reason in sweep.sweep(list(sources))}


# ---------------------------------------------------------------- the boats

class Boats(Home):
    def put(self, *tasks, **settings):
        """Each task: (slug, state, boat state or None, more fields)."""
        with fb_common.change() as state:
            state["settings"].update(settings)
            for number, (slug, now, boat, more) in enumerate(tasks, 1 + len(state["tasks"])):
                state["tasks"].append(dict({"slug": slug, "kind": "ship", "project": "demo", "state": now, "ask": "a", "steps": [],
                                            "out_of_scope": [], "done_when": "d", "proof": "p", "waits_on": [], "boat": None, "commit": None,
                                            "history": ["%s x" % stamp(self.old)], "created": stamp(self.old)}, **more))
                if boat:
                    state["boats"].append({"name": "boat-%d" % number, "number": number, "id": "bx_%d" % number, "token": "t%d" % number,
                                           "kind": "crew", "state": boat, "size": "default", "task": slug, "project": "demo", "note": "",
                                           "runs": [{"from": self.old, "until": None, "deadline": self.old + 9000}], "work": None,
                                           "created": stamp(self.old), "claude": {"started": self.old, "restarts": 0}})

    def decide(self, slug, state="open"):
        with fb_common.change() as data:
            data["decisions"].append({"id": "D1", "task": slug, "question": "which", "recommendation": "", "state": state,
                                      "asked": stamp(self.old), "answer": "", "answered": ""})

    def rows(self, **looks):
        return self.found(sweep.Boats({name.replace("_", "-"): said for name, said in looks.items()}))

    def test_a_dead_worker_and_finished_work_nobody_handled_are_orphans(self):
        self.put(("witness", "working", "stopped", {}), ("accessory", "reported", "stopped", {}), ("vanished", "working", "gone", {}))
        self.assertEqual(self.rows(), {"witness": "orphan worker-dead", "accessory": "orphan worker-dead-after-done", "vanished": "orphan worker-dead"})

    def test_grace_a_working_and_an_idle_worker_have_their_reasons(self):
        self.put(("fresh", "working", "stopped", {"history": [stamp() + " x"]}), ("busy", "working", "running", {}),
                 ("idle", "working", "running", {}), ("answered", "working", "running", {}))
        self.write(os.path.join(self.home, "briefs", "answered.md"), "brief", time.time())
        self.assertEqual(self.rows(boat_2="working", boat_3="idle", boat_4="idle"),
                         {"fresh": "progressing grace", "busy": "progressing working", "idle": "progressing idle-watched",
                          "answered": "progressing grace"})
        os.environ["FB_PROGRESS_GRACE_SECS"] = "99999"
        self.assertEqual(self.rows()["idle"], "progressing grace")

    def test_finished_and_unanswered_work(self):
        self.put(("approval", "checked", "stopped", {}), ("asking", "question", "running", {}), ("asked", "question", "stopped", {}),
                 ("held", "checked", None, {}), ("pull", "checked", None, {"pull_request": {"state": "open", "number": 1}}))
        self.decide("held")
        self.assertEqual(self.rows(boat_2="idle"),
                         {"approval": "orphan finished-needs-landing-call", "asking": "orphan terminal-needs-decision",
                          "asked": "orphan terminal-needs-decision", "held": "progressing hold-captain", "pull": "progressing hold-external"})

    def test_a_boat_that_did_not_answer_is_not_a_dead_worker(self):
        self.put(("flaky", "working", "running", {}), ("exited", "working", "running", {}), ("starting", "sent", "starting", {}),
                 ("nowhere", "working", None, {}))
        self.assertEqual(self.rows(boat_1="unreadable", boat_2="dead"),
                         {"flaky": "progressing endpoint-unreadable", "exited": "orphan worker-dead", "starting": "progressing endpoint-unreadable",
                          "nowhere": "orphan no-task-record"})

    def test_queued_rows(self):
        self.put(("next-unit", "waiting", None, {}), ("later", "waiting", None, {"waits_on": ["next-unit"]}), ("undecided", "waiting", None, {}),
                 ("gone", "dropped", None, {}), ("stuck", "waiting", None, {"waits_on": ["gone"]}), ("over", "landed", None, {}))
        self.decide("undecided")
        self.assertEqual(self.rows(), {"next-unit": "orphan queued-ready", "stuck": "orphan blocked-by-dropped"})

    def test_full_capacity_is_a_reason(self):
        self.put(("busy", "working", "running", {}), ("next-unit", "waiting", None, {}), max=1)
        self.assertEqual(self.rows(boat_1="working")["next-unit"], "progressing lane-capacity-full")
        self.put(("begun", "working", "stopped", {}))
        self.assertEqual(self.rows(boat_1="working")["begun"], "progressing lane-capacity-full")
        with mock.patch("fb_afk_contract.away_caps", return_value={"workers": 1, "dollars": None, "since": 0}):
            self.assertEqual(self.rows(boat_1="working")["next-unit"], "progressing away-capacity-full")

    def test_the_command(self):
        self.put(("witness", "working", "stopped", {}), ("busy", "working", "running", {}))

        def run(*more):
            return subprocess.run([sys.executable, SWEEP] + list(more), capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(run().stdout, "orphan\twitness\tworker-dead\n")
        looks = json.dumps({"boat-2": "working"})
        self.assertEqual(run("--all", "--looks", looks).stdout, "orphan\twitness\tworker-dead\nprogressing\tbusy\tworking\n")
        self.assertEqual(run("--looks", "[1]").returncode, 2)
        self.write(os.path.join(self.home, "state.json"), "{")
        done = run()
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("fb-progress-sweep: cannot read the boats' tasks", done.stderr)


# ---------------------------------------------------------------- a laptop project

class Laptop(Home):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.root, "proj")
        self.fc = os.path.join(self.repo, ".firstclaude")
        self.crew()

    def crew(self, *tasks, backlog=()):
        """tasks: (slug, state, more cells); backlog: (item, waits on)."""
        lines = ["# Crew", "", "First mate: boss", "", "# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.old))
        for slug, state, more in tasks:
            lines.append("| %s | %s | %s | - | - | %s | %s | %s |" % (slug, more.get("kind", "ship"), more.get("crewmate", "one"), state,
                                                                  more.get("time", when), more.get("pr", "")))
        lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|"]
        lines += ["| %s | ship | order | %s |" % row for row in backlog]
        self.write(os.path.join(self.fc, "crew.md"), "\n".join(lines + ["", "# History", ""]))

    def decisions(self, *rows):
        self.write(os.path.join(self.fc, "decisions.md"), "# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
                   + "".join("| %s | 2026-01-01 10:00 | %s | q | %s |  |  |\n" % row for row in rows))

    def rows(self):
        return self.found(sweep.Laptop(self.repo))

    def test_in_flight_rows(self):
        self.crew(("lost", "orphaned", {}), ("back", "taken back", {}), ("idle", "working", {}), ("ready", "reported", {}), ("held", "reported", {}),
                  ("noted", "working", {}), ("pull", "reported", {"pr": "https://github.com/a/b/pull/1"}), ("read", "reported", {"kind": "scout"}),
                  ("over", "landed", {}), ("fresh", "orphaned", {"time": time.strftime("%Y-%m-%d %H:%M")}))
        self.decisions(("D1", "held", "open"), ("D2", "noted", "held"), ("D3", "ready", "answered"))
        self.assertEqual(self.rows(), {"lost": "orphan worker-dead", "back": "orphan worker-dead", "idle": "progressing idle-watched",
                                       "ready": "orphan finished-needs-landing-call", "held": "progressing hold-captain",
                                       "noted": "progressing hold-captain", "pull": "progressing hold-external", "fresh": "progressing grace"})
        self.write(os.path.join(self.fc, "config.md"), "| Key | Value |\n|---|---|\n| yolo | on |\n")
        self.assertEqual(self.rows()["ready"], "orphan ready-to-land")

    def test_a_declared_wait_a_dialog_and_a_dead_process(self):
        self.crew(("waiting", "working", {}), ("asked", "working", {}), ("died", "working", {}))
        now = time.time()
        self.write(os.path.join(self.fc, "waits", "waiting.json"), json.dumps({"reason": "CI", "declared": now - 60, "until": now + 600}))
        self.write(os.path.join(self.fc, "dialogs", "asked.json"), json.dumps({"time": now - 3600, "type": "permission_prompt"}))
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        self.write(os.path.join(self.fc, "pids", "died.json"), json.dumps({"name": "one", "pid": child.pid, "pid_token": "gone"}))
        self.assertEqual(self.rows(), {"waiting": "progressing paused", "asked": "orphan stopped-parked", "died": "orphan worker-dead"})

    def test_a_sign_of_life_is_work(self):
        self.crew(("busy", "working", {}))
        with mock.patch("fc_watch.signs_of_life", return_value={"newest": time.time() - 30, "signs": {}}):
            self.assertEqual(self.rows(), {"busy": "progressing working"})

    def test_backlog_items(self):
        self.crew(("done", "landed", {}), ("dropped", "dropped", {}), ("runs", "reported", {}), ("read", "reported", {"kind": "scout"}),
                  backlog=(("free, with a comma", "nothing"), ("after done", "done"), ("after read", "read"), ("after runs", "runs"),
                           ("after dropped", "dropped"), ("asked", "D1"), ("told", "D2"), ("odd", "the release"), ("boat", "boat:none")))
        self.decisions(("D1", "-", "open"), ("D2", "-", "answered"))
        found = self.rows()
        del found["runs"]
        self.assertEqual(found, {"free, with a comma": "orphan queued-ready", "after done": "orphan queued-ready", "after read": "orphan queued-ready",
                                 "after dropped": "orphan blocked-by-dropped", "told": "orphan queued-ready"})

    def test_a_crew_that_is_all_busy_holds_the_backlog_and_an_unreadable_one_does_not(self):
        self.crew(("busy", "working", {"crewmate": "ann"}), backlog=(("next", "nothing"),))
        path = self.write(os.path.join(self.root, "cfg", "firstclaude", "crew.md"),
                          "# Crew\n\n| Name | Ref |\n|---|---|\n| ann | - |\n\nLaunch up to 0\n")
        self.assertEqual(self.rows()["next"], "progressing lane-capacity-full")
        self.write(path, "# Crew\n\n| Name | Ref |\n|---|---|\n| ann | - |\n| ben | - |\n\nLaunch up to 0\n")
        self.assertEqual(self.rows()["next"], "orphan queued-ready", "ben is free")
        self.write(path, "# Crew\n\n| Name | Ref |\n|---|---|\n| ann | - |\n\nLaunch up to 1\n")
        self.assertEqual(self.rows()["next"], "orphan queued-ready", "a terminal may be opened")
        with mock.patch("fc_launch.alive_launched", side_effect=OSError("no")):
            self.assertEqual(self.rows()["next"], "orphan queued-ready")

    def test_a_damaged_crew_md_is_a_failed_sweep(self):
        self.write(os.path.join(self.fc, "crew.md"), "# Tasks\n\n| Task |\n|---|\n| x |\n")
        done = subprocess.run([sys.executable, SWEEP, "--repo", self.repo], capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("fb-progress-sweep: cannot read crew.md", done.stderr)


# ---------------------------------------------------------------- the home's own backlog, firstmate's cases

class Backlog(Home):
    def setUp(self):
        super().setUp()
        self.crew = os.environ["FC_HOME"]
        self.file = os.path.join(self.crew, "data", "backlog.md")
        os.makedirs(os.path.dirname(self.file))

    def in_flight(self, name, line=""):
        fc_tasks_axi.add(self.file, name, "Row " + name, kind="ship", repo="demo")
        fc_tasks_axi.start(self.file, name)
        self.write(os.path.join(self.crew, "state", name + ".meta"), "kind=ship\n")
        if line:
            self.write(os.path.join(self.crew, "state", name + ".status"), line + "\n")

    def rows(self):
        return self.found(sweep.Backlog())

    def test_a_paused_a_held_and_a_blocked_row_each_carry_a_typed_reason(self):
        self.in_flight("waiting", "paused [at=1]: upstream CI queued for runners")
        self.in_flight("held", "needs-decision [at=1]: which route")
        fc_tasks_axi.hold(self.file, "held", "route choice is the captain's", "captain")
        fc_tasks_axi.add(self.file, "gate", "Gate the blocked row", repo="demo")
        fc_tasks_axi.hold(self.file, "gate", "upstream release", "external")
        fc_tasks_axi.add(self.file, "blocked", "Blocked row", kind="ship", blocked_by=["gate"])
        fc_tasks_axi.start(self.file, "blocked")
        self.in_flight("transferred", "captain-held [at=1]: handed over")
        self.assertEqual(self.rows(), {"waiting": "progressing paused", "held": "progressing hold-captain", "blocked": "progressing blocked-by",
                                       "transferred": "progressing captain-held"})

    def test_a_resolved_line_ends_a_pause_only_for_its_own_key(self):
        path = os.path.join(self.root, "x.status")
        for lines, wanted in ((["paused [key=a]: ci"], "paused"), (["paused [key=a]: ci", "resolved [key=b]: ok"], "paused"),
                              (["paused [key=a]: ci", "resolved [key=a]: ok"], ""), (["paused: ci", "working: on"], ""), ([], "")):
            self.write(path, "".join(line + "\n" for line in lines))
            self.assertEqual(sweep.declared_wait(path), wanted, lines)

    def test_queued_and_out_of_scope_rows(self):
        fc_tasks_axi.add(self.file, "next-unit", "Next unit, with a comma", repo="demo,tools")
        fc_tasks_axi.add(self.file, "2048", "A number for an id")
        fc_tasks_axi.add(self.file, "later-unit", "Later")
        fc_tasks_axi.hold(self.file, "later-unit", "after the release", "future")
        fc_tasks_axi.add(self.file, "mate-row", "A secondmate", kind="secondmate")
        fc_tasks_axi.start(self.file, "mate-row")
        fc_tasks_axi.add(self.file, "missing", "No record", kind="ship")
        fc_tasks_axi.start(self.file, "missing")
        self.assertEqual(self.rows(), {"next-unit": "orphan queued-ready", "2048": "orphan queued-ready", "missing": "orphan no-task-record"})

    def test_a_row_that_a_project_s_crew_md_names_belongs_to_that_project(self):
        fc_tasks_axi.add(self.file, "child", "A child", kind="ship")
        fc_tasks_axi.start(self.file, "child")
        self.assertEqual(self.rows(), {"child": "orphan no-task-record"})
        self.write(os.path.join(self.crew, "projects", "demo", ".firstclaude", "crew.md"),
                   "# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n"
                   "| child | ship | one | - | - | working | 2026-01-01 10:00 |  |\n")
        self.assertEqual(self.rows(), {})

    def test_a_home_with_no_data_has_no_rows(self):
        shutil.rmtree(self.crew)
        self.assertEqual(self.rows(), {})


if __name__ == "__main__":
    unittest.main()
