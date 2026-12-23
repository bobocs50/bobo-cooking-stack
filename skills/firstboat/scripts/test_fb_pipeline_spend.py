#!/usr/bin/env python3
"""Tests of fb_pipeline_spend.py, ported from firstmate's tests/fm-pipeline-spend.test.sh (https://github.com/kunchenguid/firstmate,
Copyright (c) 2026 Kun Chen, MIT License; the notice is in fb_pipeline_spend.py), plus the boat time firstboat adds. The no-mistakes
database is a real SQLite file of its shape, its program a stand-in. Run `python test_fb_pipeline_spend.py` (exit 0 or 1)."""

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_common  # noqa: E402
import fb_pipeline_spend  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_pipeline_spend.py")
TOKENS = ["input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens"]
DELTAS = ["delta_input_tokens", "delta_output_tokens", "delta_cache_read_tokens"]


class Case(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fb-spend-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.home, self.nm, self.project = (os.path.join(self.root, name) for name in ("home", "nm", "project"))
        os.makedirs(self.nm)
        os.makedirs(self.project)
        self.now = int(time.time())
        self.branch_epoch = self.now - 100000
        patched = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home, NM_HOME=self.nm, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                                  GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        patched.start()
        self.addCleanup(patched.stop)
        self.repo = self.project      # what the stand-in names; "" is a repository no-mistakes does not know
        self.asked = []
        which = mock.patch.object(fb_pipeline_spend.shutil, "which", lambda name: name)
        overview = mock.patch.object(fb_pipeline_spend, "nm_overview", self.overview)
        for patch in (which, overview):
            patch.start()
            self.addCleanup(patch.stop)
        with fb_common.change() as state:
            state["projects"]["p"] = {"path": self.project}
            state["tasks"] = [{"slug": "task", "kind": "ship", "project": "p", "state": "landed", "ask": "x", "waits_on": [], "history": [], "created": "gen 1"}]
            state["boats"] = [{"name": "boat-1", "id": "bx_1", "token": "t", "kind": "crew", "state": "deleted", "size": "default", "task": "task", "work": None,
                               "runs": [{"from": self.now - 7200, "until": self.now - 3600, "deadline": self.now - 3600}]}]

    def overview(self, program, copy):
        self.asked.append(copy)
        if self.repo:
            return "bin: no-mistakes\nrepo: %s\ncurrent_branch: fb/task\n" % self.repo
        return "error: repo not initialized (run 'no-mistakes init' first)\nhelp[1]: Run `no-mistakes init`\n"

    def on(self, *rows, schema="current"):
        """Opt in, make the task's branch at branch_epoch, and fill the database. rows as in firstmate's test: "-" is NULL, a run's time
        counts from branch_epoch."""
        os.makedirs(os.path.join(self.home, "config"), exist_ok=True)
        open(os.path.join(self.home, "config", "pipeline-spend"), "w").close()
        if not os.path.exists(os.path.join(self.project, ".git")):
            for argv in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"], ["branch", "fb/task"]):
                subprocess.run(["git", "-C", self.project] + argv, check=True, env=dict(os.environ, GIT_COMMITTER_DATE="@%d +0000" % self.branch_epoch))
        if schema is None:
            return
        columns = ["id", "run_id", "step_name", "round", "purpose", "agent", "session_mode", "started_at", "completed_at", "duration_ms", "exit_status"] + TOKENS
        if schema == "current":
            columns += ["reasoning_tokens"] + DELTAS
        value = lambda v: None if v == "-" else int(v)   # noqa: E731
        with contextlib.closing(sqlite3.connect(os.path.join(self.nm, "state.sqlite"))) as db:
            db.executescript("CREATE TABLE repos (id TEXT PRIMARY KEY, working_path TEXT NOT NULL UNIQUE);"
                             "CREATE TABLE runs (id TEXT PRIMARY KEY, repo_id TEXT NOT NULL, branch TEXT NOT NULL, status TEXT NOT NULL, created_at INTEGER NOT NULL);")
            if schema != "no-invocations":
                db.execute("CREATE TABLE agent_invocations (%s)" % ", ".join(columns))
            for n, line in enumerate(rows):
                f = line.split()
                if f[0] == "repo":
                    db.execute("INSERT INTO repos VALUES (?, ?)", (f[1], f[2]))
                elif f[0] == "run":
                    db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?)", (f[1], f[2], f[3], f[4], self.branch_epoch + int(f[5])))
                else:
                    row = {"id": "inv%03d" % n, "run_id": f[1], "step_name": f[2], "round": 1, "purpose": f[2], "agent": "fake", "session_mode": f[3],
                           "started_at": n, "completed_at": n, "duration_ms": int(f[5]), "exit_status": f[4], "reasoning_tokens": 999}
                    row.update(zip(TOKENS, map(value, f[6:10])))
                    row.update(zip(DELTAS, map(value, f[10:13])))
                    db.execute("INSERT INTO agent_invocations VALUES (%s)" % ", ".join("?" * len(columns)), [row[c] for c in columns])
            db.commit()

    def lines(self):
        with contextlib.suppress(FileNotFoundError):
            return fb_common.read_text(fb_pipeline_spend.ledger_path()).splitlines()
        return []

    def record(self):
        self.assertTrue(fb_pipeline_spend.record("task"))
        return json.loads(self.lines()[-1])

    def cli(self, *argv):
        return subprocess.run([sys.executable, SCRIPT] + list(argv), capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)


def known(total, unknown=0):
    return {"total": total, "unknown": unknown}


class NoMistakes(Case):
    def test_known_spend_including_failed_and_cancelled_is_attributed_to_the_task(self):
        self.on("repo r1 " + self.project, "repo r2 /elsewhere", "run early r1 fb/task completed -500", "run first r1 fb/task failed 100",
                "run second r1 fb/task completed 6000", "run sibling r1 fb/other completed 200", "run foreign r2 fb/task completed 300",
                "inv early review cold ok 1000 1000 1000 1000 1000 1000 1000 1000", "inv first review cold ok 100 10 20 30 40 10 20 30",
                "inv first test cold error 50 1 2 3 4 1 2 3", "inv first ci cold cancelled 70 - - - - - - -",
                "inv second review cold ok 200 100 200 300 400 100 200 300", "inv sibling review cold ok 1000 1000 1000 1000 1000 1000 1000 1000",
                "inv foreign review cold ok 1000 1000 1000 1000 1000 1000 1000 1000")
        out = self.record()
        self.assertEqual(("no-mistakes-state", self.project, "fb/task", fb_pipeline_spend.utc(self.branch_epoch), "gen 1"),
                         (out["source"], out["repo"], out["branch"], out["since"], out["spawn_gen"]))
        self.assertEqual(["first", "second"], [run["id"] for run in out["runs"]])
        total = out["total"]
        self.assertEqual((4, {"cancelled": 1, "error": 1, "ok": 2}, 420), (total["invocations"], total["exit"], total["duration_ms"]))
        self.assertEqual([known(111, 1), known(222, 1), known(333, 1), known(444, 1)], [total[name] for name in TOKENS])
        self.assertEqual(({"cancelled": 1, "error": 1, "ok": 1}, "failed"), (out["runs"][0]["exit"], out["runs"][0]["status"]))
        self.assertEqual(["ci", "review", "test"], [row["purpose"] for row in out["purposes"]])
        self.assertEqual(known(110), out["purposes"][1]["input_tokens"])
        self.assertEqual(1, len(self.lines()))

    def test_repeated_review_rounds_in_a_resumed_session_are_not_double_counted(self):
        self.on("repo r1 " + self.project, "run loop r1 fb/task completed 100", "inv loop review started ok 10 100 10 50 - 100 10 50",
                "inv loop review-fix resumed ok 10 250 25 120 - 150 15 70", "inv loop review resumed ok 10 400 40 200 - 150 15 80")
        total = self.record()["total"]
        self.assertEqual([known(400), known(40), known(200), known(0, 3)], [total[name] for name in TOKENS])

    def test_cache_writes_count_only_where_the_counters_are_per_invocation(self):
        self.on("repo r1 " + self.project, "run loop r1 fb/task completed 100", "inv loop review started ok 10 5 6 7 8 5 6 7",
                "inv loop review-fix resumed ok 10 5 6 7 8 5 6 7", "inv loop review resumed ok 10 20 12 14 30 15 6 7")
        total = self.record()["total"]
        self.assertEqual((known(16, 1), known(25)), (total["cache_creation_tokens"], total["input_tokens"]))

    def test_no_run_is_zero(self):
        self.on("repo r1 " + self.project, "run sibling r1 fb/other completed 100", "inv sibling review cold ok 10 1 1 1 1 1 1 1")
        out = self.record()
        self.assertEqual(("no-mistakes-state", 0, []), (out["source"], out["total"]["invocations"], out["runs"]))

    def unavailable(self, reason):
        out = self.record()
        self.assertEqual(("unavailable", None, [], []), (out["source"], out["total"], out["runs"], out["purposes"]))
        self.assertIn(reason, out["reason"])
        self.assertEqual(0.036, out["boat"]["dollars"], "the boat time is known all the same")

    def test_an_uninitialized_repository_is_unavailable(self):
        self.on()
        self.repo = ""
        self.unavailable("repo not initialized")

    def test_a_missing_database_is_unavailable_and_not_created(self):
        self.on(schema=None)
        self.unavailable("cannot read no-mistakes state")
        self.assertEqual([], os.listdir(self.nm))

    def test_a_database_without_invocations_is_unavailable(self):
        self.on("repo r1 " + self.project, "run first r1 fb/task completed 100", schema="no-invocations")
        self.unavailable("agent_invocations")

    def test_a_missing_branch_or_copy_is_unavailable(self):
        self.on()
        subprocess.run(["git", "-C", self.project, "branch", "-q", "-D", "fb/task"], check=True)
        self.unavailable("no branch fb/task")

    def test_older_state_without_delta_columns_counts_only_provable_rounds(self):
        self.on("repo r1 " + self.project, "run old r1 fb/task completed 100", "inv old review cold ok 10 10 20 30 40 - - -",
                "inv old review-fix resumed ok 10 99 99 99 99 - - -", schema="pre-delta")
        total = self.record()["total"]
        self.assertEqual((known(10, 1), known(40, 1)), (total["input_tokens"], total["cache_creation_tokens"]))

    def test_state_db_without_nm_home_uses_the_account_home(self):
        with mock.patch.dict(os.environ):
            del os.environ["NM_HOME"]
            self.assertEqual(os.path.join(os.path.expanduser("~"), ".no-mistakes", "state.sqlite"), fb_pipeline_spend.nm_state_db(self.project))
        with mock.patch.dict(os.environ, NM_HOME="near"):
            self.assertEqual(os.path.join(self.project, "near", "state.sqlite"), fb_pipeline_spend.nm_state_db(self.project))


class Ledger(Case):
    def test_record_appends_once_per_task_incarnation(self):
        done = self.cli("record", "task")
        self.assertEqual((0, "recorded task\n"), (done.returncode, done.stdout), done.stderr)
        self.assertEqual("already recorded task\n", self.cli("record", "task").stdout)
        self.assertEqual(1, len(self.lines()))
        with open(fb_pipeline_spend.ledger_path(), "a", encoding="utf-8") as handle:
            handle.write('{"task":"torn')
        with fb_common.change() as state:
            state["tasks"][0]["created"] = "gen 2"
        self.assertEqual("gen 2", self.record()["spawn_gen"])
        self.assertEqual(3, len(self.lines()))
        self.assertEqual(["gen 1", "gen 2"], [row["spawn_gen"] for row in fb_pipeline_spend.recorded()])

    def test_without_the_opt_in_only_the_boat_time_is_recorded(self):
        out = self.record()
        self.assertEqual(({"dollars": 0.036, "hours": 1.0, "unknown": None}, "off", None, None), (out["boat"], out["source"], out["reason"], out["total"]))
        self.assertEqual([], self.asked, "no-mistakes was not called")

    def test_a_cost_that_is_not_known_is_said_never_zero(self):
        with fb_common.change() as state:
            state["boats"][0]["size"] = "giant"
        boat = self.record()["boat"]
        self.assertEqual((None, None), (boat["dollars"], boat["hours"]))
        self.assertIn("not known", boat["unknown"])

    def test_refusals(self):
        for code, argv in ((1, ("record", "missing")), (2, ("record", "../task")), (2, ("record",)), (2, ())):
            self.assertEqual(code, self.cli(*argv).returncode, argv)
        self.assertEqual([], self.lines())


class Over(Case):
    def put(self, state_of_task, state_of_boat, kind="ship"):
        with fb_common.change() as state:
            state["tasks"][0].update(state=state_of_task, kind=kind)
            state["boats"][0]["state"] = state_of_boat

    def test_only_a_task_that_is_over_and_costs_nothing_more(self):
        for task, boat, kind in (("working", "running", "ship"), ("checked", "stopped", "ship"), ("landed", "running", "ship"), ("checked", "stopped", "scout")):
            self.put(task, boat, kind)
            self.assertEqual([], fb_pipeline_spend.record_over(), (task, boat, kind))
        self.put("landed", "stopped")
        self.assertEqual(["task"], fb_pipeline_spend.record_over())
        self.assertEqual([], fb_pipeline_spend.record_over())
        self.assertEqual(1, len(self.lines()))

    def test_a_failure_does_not_stop_the_caller(self):
        os.makedirs(fb_pipeline_spend.ledger_path())
        self.assertEqual([], fb_pipeline_spend.record_over())
        self.assertIn("could not record a task's spend; cleanup continues", fb_common.read_text(os.path.join(self.home, "events.log")))


if __name__ == "__main__":
    unittest.main()
