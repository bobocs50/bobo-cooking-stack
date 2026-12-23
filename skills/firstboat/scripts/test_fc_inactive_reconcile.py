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

test_fc_inactive_reconcile.py - crewmates' outcomes reach the parent by script. Run: python test_fc_inactive_reconcile.py

From tests/fm-inactive-reconcile.test.sh and the ready line of tests/fm-pr-check-security.test.sh; a case keeps its name.
The homes, the mailbox, the wake queue, crew.md and fc_task.py are the real ones; nothing here is faked but the clock.

Left out, because the part they test is not here (the top of fc_inactive_reconcile.py says why):
  the half written line, the prose after a line, a line that comes during the state read: a crew.md is replaced whole.
  test_unpushed_ci_ready_done_is_not_published, test_local_done_head_is_pinned, test_delivered_ledger_done_skips_git_gate: no copy.
  the cases of a pull request named in prose or by the run, and of a contradicted word: a pull request is a cell of the row.
  the remote route, the stalled state read, the locks per task, the forge: none of them is called.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_home  # noqa: E402
import fc_inactive_reconcile as reconcile  # noqa: E402
import fc_parent_channel as channel  # noqa: E402
from fc_mate_testing import Bench, get, put  # noqa: E402

URL = "https://github.com/owner/repo/pull/7"
CREW = "# Crew\n\nFirst mate: fc-ios\n\n# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n"
CONFIG = "# Config\n\n| Key | Value |\n|---|---|\n| mode | %s |\n| yolo | off |\n| base | main |\n"
OLD = "2026-01-01 10:00"


class World(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bench = Bench(temp.name)
        self.main, self.mate = self.bench.main, self.bench.mate("ios")
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        os.environ.update(CLAUDE_CONFIG_DIR=self.bench.env["CLAUDE_CONFIG_DIR"], FIRSTBOAT_HOME=self.bench.path("boats"))
        self.channel = os.path.join(self.main, "state", "ios.status")
        self.repo = self.project(self.mate, "app")

    def project(self, home, name, mode="direct-PR"):
        repo = os.path.join(home, "projects", name)
        put(os.path.join(repo, ".firstclaude", "crew.md"), CREW)
        put(os.path.join(repo, ".firstclaude", "config.md"), CONFIG % mode)
        return repo

    def task(self, *args, repo=None, code=0):
        done = subprocess.run([sys.executable, os.path.join(HERE, "fc_task.py"), args[0], "--repo", repo or self.repo] + list(args[1:]),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said = done.stdout.decode("utf-8")
        self.assertEqual(done.returncode, code, said)
        return json.loads(said.splitlines()[-1])

    def add(self, slug, kind="ship", state=None, repo=None):
        self.task("add", "--slug", slug, "--kind", kind, "--crewmate", "one", "--worktree", "../wt-" + slug, "--branch", "fc/" + slug, repo=repo)
        if state:
            self.task("state", "--slug", slug, "--to", state, repo=repo)

    def quiet_row(self, slug, state="working", repo=None, pr="", kind="scout", when=OLD):
        """A row by hand, as old as the inactive scan wants it, without the delivery of fc_task.py."""
        path = os.path.join(repo or self.repo, ".firstclaude", "crew.md")
        row = "| %s | %s | one | - | - | %s | %s | %s |\n" % (slug, kind, state, when, pr)
        text = get(path)
        head, _, tail = text.partition("\n# History\n")
        put(path, head.rstrip("\n") + "\n" + row + "\n# History\n" + tail + "\n## %s\n- %s sent to one\n" % (slug, when))

    def lines(self):
        return [channel.untimed(line) for line in get(self.channel).splitlines()]

    def scan(self, repo=None, **more):
        return reconcile.scan(repo or self.repo, **more)

    def receipts(self, phase, home=None):
        folder = os.path.join(home or self.mate, "state", "terminal-outcomes")
        return [name for name in (os.listdir(folder) if os.path.isdir(folder) else []) if name.endswith("." + phase)]

    def cut_channel(self):
        os.makedirs(self.channel)

    def mend_channel(self):
        os.rmdir(self.channel)


class Ledger(World):
    def test_local_secondmate_delivers_terminal_ledger_line(self):
        """the script that writes the state publishes it; polls add nothing"""
        self.add("login", state="working")
        self.assertEqual(self.lines(), [])
        self.assertNotIn("parent", self.task("state", "--slug", "login", "--to", "reported", "--no-sheet", "--note", "proof passed"))
        line, = self.lines()
        self.assertRegex(line, r"^done \[key=child-outcome-login-done-[0-9a-f]{8}\]: child login done: reported; proof passed mode=direct-PR yolo=off$")
        self.assertEqual([row[:2] for row in self.bench.rings(self.main)], [("signal", "ios")])
        for _ in range(3):
            self.assertEqual(self.scan(), {"owed": []})
        self.assertEqual((len(self.lines()), len(self.receipts("reported"))), (1, 1))

    def test_secondmate_ledger_delivery_carries_report_and_failure(self):
        put(os.path.join(self.repo, ".firstclaude", "reports", "look.md"), "# findings\n")
        self.add("look", "scout", "working")
        self.task("state", "--slug", "look", "--to", "reported")
        self.add("boom")
        self.task("state", "--slug", "boom", "--to", "dropped", "--note", "build broke")
        look, boom = self.lines()
        self.assertTrue(look.endswith(" report=projects/app/.firstclaude/reports/look.md"), look)
        self.assertRegex(boom, r"^failed \[key=child-outcome-boom-failed-[0-9a-f]{8}\]: child boom failed: dropped; build broke mode=")

    def test_each_new_terminal_line_is_delivered(self):
        self.add("login", state="working")
        for clock in ("2026-12-01 10:00", "2026-12-01 11:00"):
            self.task("state", "--slug", "login", "--to", "reported", "--no-sheet", "--time", clock)
            self.task("state", "--slug", "login", "--to", "working", "--note", "fix sent back", "--time", clock)
            self.scan()
        self.assertEqual(len(self.lines()), 2)

    def test_landed_without_a_pull_request_is_done(self):
        self.add("login", state="working")
        self.task("state", "--slug", "login", "--to", "reported", "--no-sheet")
        self.task("state", "--slug", "login", "--to", "landed", "--note", "merged locally, ancestor")
        self.assertIn("child login done: landed; merged locally, ancestor", self.lines()[-1])

    def test_pr_ready_then_merged(self):
        """fm-pr-check.sh's ready line, then one merged line in place of a second done"""
        self.add("login", state="working")
        self.task("state", "--slug", "login", "--to", "reported", "--no-sheet")
        self.task("set", "--slug", "login", "--pr", URL, "--note", "pull request opened")
        self.assertEqual(self.lines()[1], "done [key=child-pr-login]: child login PR ready: %s mode=direct-PR yolo=off" % URL)
        self.task("set", "--slug", "login", "--note", "checks green")
        self.scan()
        self.assertEqual(len(self.lines()), 2)
        self.task("state", "--slug", "login", "--to", "landed", "--note", "merged by the user")
        self.scan()
        self.assertEqual(self.lines()[2:], ["done [key=merged-login]: merged login " + URL])

    def test_a_merge_the_watcher_saw_goes_up_before_the_row_moves(self):
        self.quiet_row("login", "reported", pr=URL, kind="ship")
        put(os.path.join(self.repo, ".firstclaude", "watch-state.json"), json.dumps({"_pr": {"login": {"url": URL, "checked": 1, "fired": "MERGED"}}}))
        self.scan()
        self.assertIn("done [key=merged-login]: merged login " + URL, self.lines())

    def test_a_pull_request_closed_without_a_merge_is_never_merged(self):
        self.quiet_row("login", "landed", pr=URL, kind="ship")
        put(os.path.join(self.repo, ".firstclaude", "watch-state.json"), json.dumps({"_pr": {"login": {"url": URL, "checked": 1, "fired": "CLOSED"}}}))
        self.scan()
        self.assertEqual([line for line in self.lines() if "merged-" in line], [])
        self.assertIn("child login done: landed", self.lines()[0])

    def test_two_projects_with_the_same_task_name(self):
        self.project(self.mate, "web")
        for name in ("app", "web"):
            self.quiet_row("login", "landed", repo=os.path.join(self.mate, "projects", name), kind="ship")
        self.scan()
        self.assertEqual(len(set(self.lines())), 2)

    def test_reused_task_id_reports_each_incarnation(self):
        self.quiet_row("login", "dropped")
        self.scan()
        put(os.path.join(self.repo, ".firstclaude", "crew.md"), CREW)
        self.quiet_row("login", "dropped", when="2026-02-01 10:00")
        self.scan()
        self.assertEqual((len(self.lines()), len(self.receipts("reported"))), (2, 2))

    def test_long_terminal_lines_have_distinct_receipts(self):
        for slug, end in (("a", "one"), ("b", "two")):
            self.add(slug, state="working")
            self.task("state", "--slug", slug, "--to", "dropped", "--note", "x" * 1500 + end)
        self.assertEqual(len(self.receipts("reported")), 2)
        self.assertTrue(all(len(line) < 1500 for line in self.lines()))

    def test_a_damaged_crew_file_holds_up_no_other_project(self):
        put(os.path.join(self.mate, "projects", "aaa", ".firstclaude", "crew.md"), "# Tasks\n\n| broken |\n")
        self.quiet_row("login", "dropped")
        self.scan()
        self.assertEqual(len(self.lines()), 1)

    def test_a_boats_task_of_a_project_in_this_home(self):
        import fb_common
        there = {"slug": "api", "project": "app", "kind": "ship", "state": "checked", "history": ["2026-12-01 10:00:00 reported -> checked; proof passed"]}
        away = dict(there, slug="other", project="far")
        state = dict(fb_common.empty_state(), projects={"app": {"path": self.repo}, "far": {"path": self.bench.path("far")}}, tasks=[there, away])
        put(fb_common.state_path(), json.dumps(state))
        self.scan()
        self.assertRegex("\n".join(self.lines()), r"\Adone \[key=child-outcome-api-done-[0-9a-f]{8}\]: child api done: checked; proof passed\Z")
        there.update(state="landed", history=there["history"] + ["2026-12-01 11:00:00 checked -> landed; #7"], pull_request={"url": URL, "state": "merged"})
        put(fb_common.state_path(), json.dumps(state))
        self.scan()
        self.assertEqual(self.lines()[1:], ["done [key=merged-api]: merged api " + URL])


class Undelivered(World):
    def test_a_failed_write_is_said_and_made_up_for(self):
        """also test_notice_recovery_does_not_duplicate_wake"""
        self.add("login", state="working")
        self.cut_channel()
        said = self.task("state", "--slug", "login", "--to", "dropped", "--note", "gone")
        self.assertIn("did not reach the parent channel", said["parent"])
        for _ in range(3):
            self.assertEqual(self.scan(), {"owed": ["login"]})
        (kind, key, payload), = self.bench.rings(self.mate)
        self.assertEqual((kind, key.split(":")[0], payload), ("check", "inactive-reconcile", "child outcome needs parent report: child=login state=failed"))
        self.mend_channel()
        self.assertEqual(self.scan(), {"owed": []})
        self.assertEqual((len(self.lines()), self.receipts("pending")), (1, []))

    def test_missing_parent_binding_names_itself(self):
        os.remove(os.path.join(self.mate, ".fc-secondmate-parent"))
        self.quiet_row("login", "dropped")
        self.quiet_row("web", "landed", pr=URL, kind="ship")
        self.scan()
        payloads = [row[2] for row in self.bench.rings(self.mate)]
        self.assertEqual(len(payloads), 2)
        self.assertTrue(all(payload.endswith("(missing or unreadable parent binding .fc-secondmate-parent)") for payload in payloads), payloads)
        self.assertEqual(self.receipts("reported"), [])
        self.scan()
        self.assertEqual(len(self.bench.rings(self.mate)), 2)

    def test_report_subcommand_delivers_and_refuses(self):
        self.quiet_row("login", "dropped")
        self.cut_channel()
        code, record, _ = self.bench.run("fc_inactive_reconcile.py", "report", "--repo", self.repo, "login")
        self.assertEqual(code, 1)
        self.assertEqual(record["error"], "login's final outcome has not reached the parent channel; retaining every durable task record so a rerun can retry the delivery")
        self.mend_channel()
        for _ in range(2):
            self.assertEqual(self.bench.run("fc_inactive_reconcile.py", "report", "--repo", self.repo, "login")[0], 0)
        self.assertEqual(len(self.lines()), 1)
        self.quiet_row("calm")
        self.assertTrue(reconcile.report(self.repo, "calm"))
        plain = self.project(self.main, "app")
        self.quiet_row("login", "dropped", repo=plain)
        self.assertTrue(reconcile.report(plain, "login"))

    def test_invalid_secondmate_marker_blocks_routing(self):
        put(os.path.join(self.mate, ".fc-secondmate-home"), "../bad\n")
        self.quiet_row("login", "dropped")
        self.assertFalse(reconcile.report(self.repo, "login"))
        self.scan(startup=True)
        self.assertEqual([row[1] for row in self.bench.rings(self.mate)], ["inactive-reconcile-diagnostic:invalid-secondmate-home"])
        self.assertEqual(self.lines(), [])

    def test_retire_refuses_while_a_line_is_undelivered(self):
        put(os.path.join(self.main, "data", "secondmates.md"), "- ios - x (home: %s; scope: x; projects: app; added 2026-07-09)\n" % self.mate)
        self.quiet_row("login", "dropped")
        self.cut_channel()
        code, record, said = self.bench.run("fc_secondmate.py", "retire", "ios", home=self.main)
        self.assertEqual(code, 1, said)
        self.assertIn("login's final outcome has not reached the parent channel", record["error"])
        self.assertTrue(os.path.isdir(self.mate))


class Inactive(World):
    def told(self, slug="look", repo=None, **entry):
        """watch-state.json as the watcher leaves it after it told the event."""
        path = os.path.join(repo or self.repo, ".firstclaude", "watch-state.json")
        state = json.loads(get(path) or "{}")
        state[slug] = dict({"last_change": 1000.0}, **entry)
        put(path, json.dumps(state))

    def finished(self, slug="look", repo=None, **more):
        self.quiet_row(slug, repo=repo, **more)
        path = put(os.path.join(repo or self.repo, ".firstclaude", "reports", slug + ".md"), "# findings\n")
        old = time.time() - 5000
        os.utime(path, (old, old))
        self.told(slug, repo, report_fired=True, report_fired_at=old)

    def dead(self, slug="look", pid=4242, **record):
        self.quiet_row(slug)
        put(os.path.join(self.repo, ".firstclaude", "pids", slug + ".json"), json.dumps(dict({"name": "one", "pid": pid, "exit_code": 1}, **record)))
        self.told(slug, gone_pid=pid)

    def test_a_forgotten_report_reaches_the_parent_once(self):
        self.finished()
        for _ in range(3):
            self.scan(startup=True)
        line, = self.lines()
        self.assertRegex(line, r"^done \[key=inactive-outcome-ios-look-done\]: inactive terminal child=look fingerprint=[0-9a-f]{32}$")

    def test_a_dead_session_without_a_report_is_failed(self):
        self.dead()
        self.scan(startup=True)
        self.assertRegex(self.lines()[0], r"^failed \[key=inactive-outcome-ios-look-failed\]")
        self.dead("stopped", stop_requested="2026-01-01 11:00")
        self.scan(startup=True)
        self.assertEqual(len(self.lines()), 1)

    def test_main_direct_terminal_presentation_receipt(self):
        """also test_branch_ack_retires_inactive_outcome_receipt: the queue row, and its ack makes the record presented"""
        repo = self.project(self.main, "plain")
        folder = os.path.join(repo, ".firstclaude")
        self.finished(repo=repo)
        for _ in range(2):
            self.scan(repo, startup=True)
        (kind, key, payload), = self.bench.rings(repo)
        self.assertEqual((kind, payload), ("check", "inactive terminal outcome awaiting captain presentation: child=look state=done"))
        for words in (["drain", "--actor", "captain"], ["ack", "--actor", "captain", "--seq", "1"]):
            code, _, said = self.bench.run("fb_wake.py", *(words + ["--repo", repo]))
            self.assertEqual(code, 0, said)
        self.assertEqual(os.listdir(os.path.join(folder, "terminal-outcomes")), [key.split(":")[1] + ".presented"])
        self.scan(repo, startup=True)
        self.assertEqual((self.bench.rings(repo), self.lines()), ([], []))

    def test_busy_agent_withholds_terminal_outcome(self):
        """any sign of life younger than the waiting time; here the row and the report itself"""
        self.finished(when=time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 60)))
        self.scan(startup=True)
        self.dead("two")
        self.told("two", gone_pid=4242, last_change=time.time() - 30)
        self.scan(startup=True)
        self.assertEqual(self.lines(), [])

    def test_nonterminal_and_captain_held_states_do_not_report(self):
        self.quiet_row("calm")
        self.told("calm")
        self.finished("held")
        put(os.path.join(self.mate, "state", "held.status"), "captain-held: waits for the captain\n")
        self.scan(startup=True)
        self.assertEqual(self.lines(), [])

    def test_an_event_the_watcher_has_not_told_is_left_to_it(self):
        self.finished()
        self.told("look")
        self.scan(startup=True)
        self.assertEqual(self.lines(), [])

    def test_terminal_line_after_inactive_delivery_is_not_reported_twice(self):
        self.finished()
        self.scan(startup=True)
        self.task("state", "--slug", "look", "--to", "reported")
        self.scan()
        self.assertEqual((len(self.lines()), len(self.receipts("reported"))), (1, 2))

    def test_progress_after_inactive_delivery_starts_a_new_event(self):
        self.finished()
        self.scan(startup=True)
        self.task("history", "--slug", "look", "--line", "report in")
        self.task("state", "--slug", "look", "--to", "reported")
        self.assertIn("child look done: reported", self.lines()[-1])

    def test_a_relaunched_session_that_dies_again_is_told_again(self):
        self.dead()
        self.scan(startup=True)
        put(os.path.join(self.repo, ".firstclaude", "pids", "look.json"), json.dumps({"name": "one", "pid": 5, "exit_code": 1}))
        self.told(gone_pid=5)
        self.scan(startup=True)
        self.assertEqual(len(self.lines()), 2)

    def test_the_cadence(self):
        """one inactive pass per window; the ledger runs on every poll"""
        self.scan()
        self.finished()
        self.quiet_row("boom", "dropped")
        self.scan()
        self.assertEqual([line.split(" ")[0] for line in self.lines()], ["failed"])
        os.environ["FC_INACTIVE_RECONCILE_NOW"] = str(int(time.time()) + 1000)
        self.scan()
        self.assertEqual(len(self.lines()), 2)

    def test_the_budget_ends_a_pass_and_the_next_goes_on_there(self):
        for slug in ("a", "b", "c"):
            self.finished(slug)
        clock = [time.time()]
        marker = os.path.join(self.mate, "state", reconcile.MARKER)

        class Slow(object):
            def __getattr__(self, name):
                return getattr(time, name)

            def time(self):
                clock[0] += 20
                return clock[0]

        self.addCleanup(setattr, reconcile, "time", time)
        for wanted in ("a", "b", "c"):
            reconcile.time = Slow()
            reconcile.inactive_pass(reconcile.Scope(self.repo), 900, 10)
            self.assertEqual(fc_home.get(marker, "cursor"), wanted)
        self.assertEqual(len(self.lines()), 3)

    def test_scan_marker_replaces_symlink_safely(self):
        target = put(self.bench.path("precious"), "keep\n")
        marker = os.path.join(self.mate, "state", reconcile.MARKER)
        try:
            os.symlink(target, marker)
        except OSError:
            self.skipTest("no links here")
        self.scan(startup=True)
        self.assertEqual((get(target), os.path.islink(marker)), ("keep\n", False))

    def test_bad_settings_are_refused(self):
        for name, value in (("FC_INACTIVE_RECONCILE_SECS", "59"), ("FC_INACTIVE_RECONCILE_SECS", "soon"), ("FC_INACTIVE_RECONCILE_BUDGET_SECS", "31")):
            self.assertEqual(self.bench.run("fc_inactive_reconcile.py", "scan", "--repo", self.repo, **{name: value})[0], 2)


class Watcher(World):
    def watch(self, *args):
        done = subprocess.run([sys.executable, os.path.join(HERE, "fc_watch.py"), "--interval", "0.2", "--low-memory", "0"] + list(args),
                              stdout=subprocess.PIPE, timeout=60)
        return done.returncode, json.loads(done.stdout.decode("utf-8").splitlines()[-1])

    def test_watcher_poll_delivers_child_ledger_line_to_parent(self):
        self.quiet_row("login", "dropped")
        self.assertEqual(self.watch("--home", self.mate, "--max-minutes", "0.001")[0], 15)
        self.assertEqual(len(self.lines()), 1)

    def test_a_poll_of_a_project_does_too_and_an_unreachable_parent_wakes_the_mate(self):
        self.quiet_row("login", "dropped")
        self.quiet_row("calm")
        self.cut_channel()
        self.watch("--repo", self.repo, "--max-minutes", "0.01")
        code, record = self.watch("--home", self.mate, "--max-minutes", "0.5")
        self.assertEqual((code, record["evidence"]["rows"][0]["kind"]), (20, "check"))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    import run_tests
    sys.exit(run_tests.in_parts(4))
