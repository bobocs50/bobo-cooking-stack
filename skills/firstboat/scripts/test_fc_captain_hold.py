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

test_fc_captain_hold.py - tasks held for the captain, end to end. Run: python3 test_fc_captain_hold.py

The cases of firstmate's tests/fm-captain-hold-lifecycle.test.sh, one test for each, with its name. Temp homes only;
fc_captain_hold.py runs as its own process, the rows are set up and read through fc_tasks_axi.py. A step that has to
fail once is broken by a few lines run before the command (fault=), where firstmate put a false tasks-axi on PATH.

Cases left out, all because the Beads backend is not ported:
  test_verify_resolves_a_hold_migrated_to_beads_notes, test_verify_resolves_a_hold_migrated_under_the_configured_prefix,
  test_marker_noted_row_wins_over_a_prefix_namesake, test_complete_accepts_a_migrated_inventory_on_beads,
  test_verify_names_the_unresolvable_legacy_id_once, test_verify_resolves_a_pre_collapse_key_through_its_derived_marker,
  test_captain_hold_mutations_address_the_beads_backend,
  test_hold_creates_a_captain_row_when_beads_requires_due_without_custom_type

Steps left out inside the cases that are here, because the other program is not part of this port:
  - what fm-bearings-snapshot.sh and fm-fleet-snapshot.sh show (hold age, bucket, gates): here the row itself is read.
  - fm-teardown.sh: here `verify`, the question teardown asks, is run in its place.
  - fm-procevent.sh and fm-procevent-lavish.sh (capture, card parsing, the wake): the keyed rows they would pass on are
    given to `answers` and `reconcile-requests` directly.
  - fm-send.sh --resolve-key: its keyed row is given to `answers` directly, with its provenance text.
  - fm-decision-hold.sh (the old command names): the rows it wrote are made by hand, its --routed-to steps are left out.
  - fm-wake-drain.sh: the RECORD DIVERGENCE section; fm-tasks-axi.sh, fm-session-start.sh, fm-afk-return.sh: the
    places that show a decoded reason. reason_decode is tested here instead.
  - the quiet away record of fm-afk-contract.sh: away.md has no quiet mode; the quiet state/.afk is tested.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_captain_hold  # type: ignore[import-not-found]  # noqa: E402
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_parent_channel  # type: ignore[import-not-found]  # noqa: E402
import fc_tasks_axi  # type: ignore[import-not-found]  # noqa: E402

BACKLOG = "## In flight\n\n## Queued\n%s\n## Done\n"
OPTIONS = ("A", "b", "7", "(c)", "D.", "e)", "A ", " b")
FAIL_ONCE = """
def once(name, task, when=lambda row: True, after=False):
    real, used = getattr(fc_tasks_axi, name), []
    def broken(file, id, *args, **kwargs):
        if id == task and not used and when(fc_tasks_axi.show(file, id) or {}):
            used.append(1)
            if after:
                real(file, id, *args, **kwargs)
            raise fc_home.Refused("forced failure")
        return real(file, id, *args, **kwargs)
    setattr(fc_tasks_axi, name, broken)
"""
NO_RETIRE = """
real_remove = fc_home.remove
def remove(path):
    if path.endswith(".request"):
        raise PermissionError(13, "forced failure", path)
    real_remove(path)
fc_home.remove = remove
"""


class Captain(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.home = self.make_home("home")

    # ---------------------------------------------------------- fixtures

    def make_home(self, name, rows=""):
        home = os.path.join(self.tmp, name)
        for part in ("data", "state", "config", "projects", ".firstclaude"):
            os.makedirs(os.path.join(home, part))
        self.write(home, "data/backlog.md", BACKLOG % rows)
        return home

    def make_mate(self, name, parent):
        mate = self.make_home(name)
        self.write(mate, ".fc-secondmate-home", name + "\n")
        self.write(mate, ".fc-secondmate-parent", "schema=fc-secondmate-parent.v1\nroute=local\nparent_home=%s\n" % parent)
        return mate, os.path.join(parent, "state", name + ".status")

    def write(self, home, name, text):
        path = os.path.join(home, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path

    def text(self, *parts):
        return fc_home.read(os.path.join(*parts))

    def backlog(self, home=None):
        return os.path.join(home or self.home, "data", "backlog.md")

    def env(self, home, **more):
        env = {name: value for name, value in os.environ.items() if not name.startswith(("FC_", "FIRSTBOAT_"))}
        return dict(env, FC_HOME=home, FIRSTBOAT_HOME=os.path.join(self.tmp, "boats"), CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "claude"),
                    FC_WAKE_SCRIPT=os.path.join(self.tmp, "no-wake.py"), **more)

    def argv(self, args, fault=""):
        if not fault:
            return [sys.executable, os.path.join(HERE, "fc_captain_hold.py")] + list(args)
        code = "import sys\nsys.path.insert(0, %r)\nimport fc_captain_hold, fc_home, fc_tasks_axi\n%s\n%s\nsys.exit(fc_captain_hold.main(sys.argv[1:]))"
        return [sys.executable, "-c", code % (HERE, FAIL_ONCE, fault)] + list(args)

    def run_captain(self, *args, home=None, stdin="", at=None, fault=""):
        """(exit code, the JSON record, stderr)"""
        env = self.env(home or self.home, **({"FC_CAPTAIN_HOLD_NOW": at} if at else {}))
        done = subprocess.run(self.argv(args, fault), input=stdin.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=self.tmp)
        out = done.stdout.decode("utf-8")
        self.assertLessEqual(len(out.splitlines()), 1, out)
        return done.returncode, json.loads(out) if out else {}, done.stderr.decode("utf-8")

    def ok(self, *args, **more):
        code, record, err = self.run_captain(*args, **more)
        self.assertEqual(code, 0, (args, record, err))
        self.assertTrue(record["ok"])
        return record

    def refused(self, *args, says="", **more):
        code, record, err = self.run_captain(*args, **more)
        self.assertEqual(code, 1, (args, record, err))
        self.assertIn(says, json.dumps(record))
        return record

    def rows(self, record, result):
        return [row["task"] for row in record["rows"] if row["result"] == result]

    def add(self, task, title="A sample task", home=None, start=False, **more):
        file = self.backlog(home)
        self.assertTrue(fc_tasks_axi.add(file, task, title, **dict({"kind": "ship", "repo": "sample"}, **more)))
        if start:
            fc_tasks_axi.start(file, task)

    def show(self, task, home=None):
        return fc_tasks_axi.show(self.backlog(home), task)

    def check(self, task, home=None, has=(), lacks=(), **fields):
        row = self.show(task, home)
        for name, value in fields.items():
            self.assertEqual(row[name], value, (task, name, row))
        for part in has:
            self.assertIn(part, row["body"])
        for part in lacks:
            self.assertNotIn(part, row["body"])
        return row

    def origin(self, task, status="done: report complete\n", kind="scout", home=None):
        home = home or self.home
        self.add(task, "Investigate " + task, home=home, kind="scout", start=True)
        self.write(home, "state/%s.meta" % task, "kind=%s\nproject=%s\n" % (kind, os.path.join(home, "projects", "sample")))
        self.write(home, "state/%s.status" % task, status)
        self.write(home, "data/%s/report.md" % task, "# Report\n\nOne captain choice remains.\n")

    def hold(self, task, *more, **options):
        return self.ok("hold", task, "--title", "Choose " + task, "--reason", "choice pending", "--repo", "sample", *more, **options)

    def file(self, text, home=None):
        return self.write(home or self.home, "words.txt", text)

    def answer(self, task, text, *more, **options):
        return self.ok("answer", task, "--decision-file", self.file(text), *more, **options)

    def request(self, *tasks, home=None):
        self.ok("bind", "board-src", home=home)
        return self.ok("reconcile-requests", "--source-id", "board-src", "--source", "captured board result", home=home,
                       stdin="".join(task + "\n" for task in tasks))

    def pending(self, home=None):
        return [row["task"] for row in self.ok("reconcile", "list", home=home)["requests"]]

    def channel(self, path):
        return [fc_parent_channel.untimed(line) for line in fc_home.lines(path)]

    # ------------------------------------------------------------- cases

    def test_uninventoried_report_decision_refuses_completion(self):
        self.origin("sample-route-review", "done: report and visual review complete\n")
        self.refused("verify", "sample-route-review", says="no completed captain-call inventory")
        self.assertTrue(os.path.isfile(os.path.join(self.home, "state", "sample-route-review.meta")))

    def test_completion_gate_attests_and_transfers(self):
        origin, meta = "sample-systems-review", os.path.join(self.home, "state", "sample-systems-review.meta")
        status = os.path.join(self.home, "state", origin + ".status")
        self.origin(origin, "working: report drafted\nneeds-decision [key=route]: north or south\nneeds-decision [key=access]: open or restricted\n")
        self.refused("complete", origin, "--none", says="still has open captain decisions")
        self.assertNotIn("decisions_reviewed=1", self.text(meta))
        self.refused("complete", origin, "sample-route-call", says="no captain-held task")
        self.hold("sample-route-call", "--origin", origin)
        self.hold("sample-route-call")
        self.assertEqual(len(re.findall(r"^- \[ \] sample-route-call -", self.text(self.backlog()), re.M)), 1)
        self.refused("hold", "sample-route-call", "--title", "A different title", "--reason", "x", says="different title")
        self.ok("complete", origin, "sample-route-call")
        self.assertIn("decisions_reviewed=1\ndecision_keys=sample-route-call\n", self.text(meta))
        self.assertEqual(fc_parent_channel.fold(status), [])
        self.assertIn("captain-held [key=route]: tracked by sample-route-call", self.channel(status))
        self.ok("verify", origin)
        fc_tasks_axi.done(self.backlog(), origin, report="data/%s/report.md" % origin)
        self.check("sample-route-call", state="queued", held=True, hold_kind="captain")

    def test_answer_records_and_closes(self):
        self.write(self.home, "config/hold-answer-words", "")
        self.origin("sample-guard-review")
        self.hold("sample-guard-call")
        self.ok("complete", "sample-guard-review", "sample-guard-call")
        self.add("sample-guard-work", blocked_by=("sample-guard-call",))
        self.assertEqual(self.show("sample-guard-work")["blocked_by"], ["sample-guard-call"])
        self.refused("answer", "sample-guard-call", "--decision-file", self.file(""), says="must not be empty")
        for shape in OPTIONS:
            self.refused("answer", "sample-guard-call", "--decision-file", self.file(shape + "\n"), says="include the displayed option words")
        self.refused("answer", "sample-guard-call", says="--decision-file is required")
        invented = self.file("An answer the captain never gave.\n")
        self.refused("answer", "sample-absent-call", "--decision-file", invented, says="is absent")
        self.refused("answer", "sample-guard-work", "--decision-file", invented, says="not held for the captain")
        self.check("sample-guard-call", state="queued", held=True)
        self.answer("sample-guard-call", "Captain chose the guard option.\n")
        self.check("sample-guard-call", state="done", has=("Resolution recorded by fc-captain-hold.", "Resolution mode: answered",
                                                           "Captain chose the guard option.", "Selected answer: Captain chose the guard option."))
        self.answer("sample-guard-call", "Captain chose the guard option.\n")
        self.refused("answer", "sample-guard-call", "--decision-file", self.file("Something else entirely.\n"), says="different captain decision")
        self.assertEqual(self.show("sample-guard-work")["blocked_by"], [])
        self.ok("verify", "sample-guard-review")

    def test_answer_words_are_opt_in(self):
        for settings in ("unconfigured", "existing-settings"):
            home = self.make_home("answer-default-" + settings)
            if settings == "existing-settings":
                for name in ("hold-pr-settle", "park-on-review", "auto-land"):
                    self.write(home, "config/" + name, "")
            for path, given, label in (("direct", "A", ""), ("bare", "A", ""), ("labelled", "A", "Off until checks pass."), ("blank", "A", " "),
                                       ("free-text", "Keep it off for now", ""), ("release", "A", "")):
                task = "sample-" + path
                self.hold(task, home=home)
                if path in ("direct", "release"):
                    self.answer(task, "A\n", *(["--release"] if path == "release" else []), home=home)
                else:
                    record = self.ok("answers", "--source", "default fixture", home=home, stdin="%s\t%s\t%s\n" % (task, given, label))
                    self.assertEqual(self.rows(record, "closed"), [task])
                    self.check(task, home, has=("Answer: " + given,) + (("Answer as shown to the captain: " + label,) if label else ()))
                mode = ("queued", "Resolution mode: released") if path == "release" else ("done", "Resolution mode: answered")
                self.check(task, home, state=mode[0], has=(mode[1],), lacks=("Selected answer:",))

    def test_option_answers_keep_their_displayed_words(self):
        self.write(self.home, "config/hold-answer-words", "")

        def feed(task, given, label, code=0):
            got, record, err = self.run_captain("answers", "--source", "option fixture", stdin="%s\t%s\t%s\n" % (task, given, label))
            self.assertEqual(got, code, (record, err))
            return record

        for number, shape in enumerate(OPTIONS, 1):
            task = "sample-option-%d" % number
            self.hold(task)
            self.assertEqual(feed(task, shape, "", 1)["rows"], [{"task": task, "result": "skipped", "why": "option %s requires its displayed meaning" % shape}])
            self.check(task, held=True, state="queued")
        self.assertEqual(self.rows(feed("sample-option-1", "A", " ", 1), "skipped"), ["sample-option-1"])
        self.check("sample-option-1", held=True)
        self.assertEqual(self.rows(feed("sample-option-1", "A", "Off until checks pass."), "closed"), ["sample-option-1"])
        self.check("sample-option-1", state="done", has=("Answer: A\n",
            "Answer as shown to the captain: Off until checks pass.", "Selected answer: Off until checks pass."))
        feed("sample-option-2", "Keep it off for now", "")
        self.check("sample-option-2", state="done", has=("Selected answer: Keep it off for now",))
        feed("sample-option-6", "Keep it off for now", " ")
        self.check("sample-option-6", has=("Selected answer: Keep it off for now",), lacks=("Answer as shown to the captain:",))
        self.answer("sample-option-3", "From chat:\nAnswer: Off until checks pass.\nBecause the gate is flaky.\n")
        self.assertTrue(self.show("sample-option-3")["body"].endswith("\nSelected answer: Off until checks pass."))
        self.answer("sample-option-4", "Answer: Off until checks pass.\nBecause the gate is flaky.\n")
        self.check("sample-option-4", has=("Selected answer: Off until checks pass.",))
        self.answer("sample-option-5", "Answer as shown to the captain: Off until checks pass.\nAnswer: A\n")
        self.check("sample-option-5", has=("Selected answer: Off until checks pass.",))
        self.answer("sample-option-7", "Two lines\nwithout a marker\n")
        self.check("sample-option-7", lacks=("Selected answer:",))

    def test_release_frees_held_work(self):
        self.add("sample-widget", body="The widget plan body. Literal escape: \\n. Unicode: caf\u00e9.\nCaptain hold set: 2025-01-02T03:04:05Z")
        self.ok("hold", "sample-widget", "--reason", "captain go needed", at="2026-06-01T12:00:00Z")
        self.answer("sample-widget", "Not urgent; ship it as planned.\n", "--release")
        self.check("sample-widget", state="queued", held=False, has=(
            "Resolution mode: released", "Not urgent; ship it as planned.", "The widget plan body.", "Literal escape: \\n. Unicode: caf\u00e9.",
            "Captain hold set: 2025-01-02T03:04:05Z"), lacks=("2026-06-01T12:00:00Z",))
        self.answer("sample-widget", "Not urgent; ship it as planned.\n", "--release")
        self.refused("answer", "sample-widget", "--decision-file", self.file("Not urgent; ship it as planned.\n"), says="mode released")
        self.check("sample-widget", state="queued", held=False)
        self.add("sample-empty-label-widget")
        self.ok("hold", "sample-empty-label-widget", "--reason", "captain go needed")
        record = self.ok("answers", "--source", "empty-label release fixture", stdin="sample-empty-label-widget\tgo\t\trelease\n")
        self.assertEqual(self.rows(record, "closed"), ["sample-empty-label-widget"])
        self.check("sample-empty-label-widget", state="queued", held=False, has=("Resolution mode: released",))
        record = self.ok("hold", "sample-widget", "--reason", "captain pricing call needed", at="2026-07-14T12:00:00Z")
        self.assertEqual(record["hold_set"], "2026-07-14T12:00:00Z")
        self.assertTrue(self.show("sample-widget")["body"].startswith("Captain hold set: 2026-07-14T12:00:00Z\n"))
        self.assertEqual(self.ok("open", "sample-widget", "--identity")["identity"], "2026-07-14T12:00:00Z#1")
        self.answer("sample-widget", "Price it at nine dollars.\n", "--release")
        self.check("sample-widget", has=("Price it at nine dollars.", "Not urgent; ship it as planned."))
        fc_tasks_axi.done(self.backlog(), "sample-widget")
        self.refused("answer", "sample-widget", "--decision-file", self.file("Price it at nine dollars.\n"), says="mode released")
        self.check("sample-widget", state="done")

    def test_release_is_attended_only(self):
        self.add("sample-widget")
        self.ok("hold", "sample-widget", "--reason", "captain go needed")
        away = self.write(self.home, ".firstclaude/away.md", "2026-06-01 12:00 merge green work\n")
        go = self.write(self.home, "go.txt", "Not urgent; ship it as planned.\n")
        release = ("answer", "sample-widget", "--decision-file", go, "--release")
        self.refused(*release, says="attended session")
        self.check("sample-widget", held=True, lacks=("Resolution mode",))
        record = self.refused("answers", "--source", "away release fixture", stdin="sample-widget\tgo\t\trelease\n")
        self.assertEqual(self.rows(record, "refused"), ["sample-widget"])
        self.check("sample-widget", held=True)
        self.hold("sample-question")
        self.answer("sample-question", "Blue.\n")
        self.check("sample-question", state="done")
        os.remove(away)
        afk = self.write(self.home, "state/.afk", "away\n1\n")
        self.refused(*release, says="attended session")
        self.check("sample-widget", held=True)
        os.remove(afk)
        record = self.write(self.tmp, "boats/.afk-contract", "version: 2\nmode: away\n")
        self.refused(*release, says="attended session")
        os.remove(record)
        self.check("sample-widget", held=True)
        self.ok(*release)
        self.check("sample-widget", held=False, has=("Resolution mode: released",))
        self.ok("hold", "sample-widget", "--reason", "second captain go needed")
        self.write(self.home, "state/.afk", "quiet\n1\n")
        self.answer("sample-widget", "Still ship it.\n", "--release")
        self.check("sample-widget", held=False)
        mate, _ = self.make_mate("away-mate", self.home)
        self.hold("mate-widget", home=mate)
        self.write(self.home, "state/.afk", "away\n1\n")
        self.refused("answer", "mate-widget", "--decision-file", go, "--release", home=mate, says="attended session")

    def test_release_rechecks_away_after_waiting_on_task_lock(self):
        self.add("sample-widget")
        self.ok("hold", "sample-widget", "--reason", "captain go needed")
        with fc_home.lock(os.path.join(self.home, "state", ".control-sample-widget.lock")):
            waiting = subprocess.Popen(self.argv(("answer", "sample-widget", "--decision-file", self.file("Ship it.\n"), "--release")),
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(self.home), cwd=self.tmp)
            time.sleep(1)
            self.assertIsNone(waiting.poll())
            self.write(self.home, ".firstclaude/away.md", "2026-06-01 12:00 merge green work\n")
        out = waiting.communicate(timeout=30)[0].decode("utf-8")
        self.assertEqual(waiting.returncode, 1, out)
        self.assertIn("attended session", out)
        self.check("sample-widget", held=True)

    def test_hold_stamp_precedes_hold_visibility(self):
        self.add("sample-old-call")
        self.add("sample-stamp-failure")
        seen = os.path.join(self.home, "seen")
        self.ok("hold", "sample-old-call", "--reason", "route choice pending", at="2026-07-14T12:00:00Z", fault="""
real_hold = fc_tasks_axi.hold
def hold(file, id, *args, **kwargs):
    assert fc_tasks_axi.show(file, id)["body"].startswith("Captain hold set: 2026-07-14T12:00:00Z")
    open(%r, "w").close()
    return real_hold(file, id, *args, **kwargs)
fc_tasks_axi.hold = hold""" % seen)
        self.assertTrue(os.path.exists(seen))
        self.check("sample-old-call", hold_kind="captain", has=("Captain hold set: 2026-07-14T12:00:00Z",))
        self.refused("hold", "sample-stamp-failure", "--reason", "route choice pending", fault="once('update', 'sample-stamp-failure')", says="hold-set stamp")
        self.check("sample-stamp-failure", held=False, hold_kind="")

    def test_interrupted_answer_preserves_hold_age(self):
        self.add("sample-interrupted-call")
        self.ok("hold", "sample-interrupted-call", "--reason", "route choice pending", at="2026-07-14T12:00:00Z")
        call = ("answer", "sample-interrupted-call", "--decision-file", self.file("Not urgent in the historical answer.\n"))
        self.refused(*call, fault="once('done', 'sample-interrupted-call')", says="could not close")
        self.assertTrue(self.check("sample-interrupted-call", held=True)["body"].startswith("Captain hold set: 2026-07-14T12:00:00Z\n\nResolution recorded"))
        self.refused(*call, fault="once('update', 'sample-interrupted-call', lambda row: row.get('state') == 'done')", says="ordering")
        self.check("sample-interrupted-call", state="done")
        self.ok(*call)
        body = self.check("sample-interrupted-call", state="done")["body"]
        self.assertTrue(body.startswith("Resolution recorded by fc-captain-hold."))
        self.assertEqual(body.count("Resolution recorded by"), 1)

    def test_deferral_leaves_captains_call_until_due(self):
        self.add("sample-existing-call", kind="captain")
        for at in ("2026-07-14T12:00:00Z", "2026-07-20T12:00:00Z"):
            self.ok("hold", "sample-existing-call", "--reason", "choice on existing work", at=at)
        self.check("sample-existing-call", has=("Captain hold set: 2026-07-14T12:00:00Z",), lacks=("2026-07-20",))
        self.hold("sample-later-call", "--until", "2099-08-01")
        self.check("sample-later-call", held=True, hold_until="2099-08-01")
        self.assertNotIn("hold-until", self.show("sample-later-call")["title"])
        self.hold("sample-now-call")
        self.check("sample-now-call", held=True, hold_until="")
        self.refused("hold", "sample-bad-date", "--title", "Bad date", "--reason", "x", "--until", "2026-8-1", says="YYYY-MM-DD")
        self.assertIsNone(self.show("sample-bad-date"))
        self.ok("hold", "sample-later-call", "--reason", "deferred", "--until", "2020-08-01")
        self.check("sample-later-call", held=False, hold_kind="captain")
        self.ok("open", "sample-later-call")
        self.answer("sample-later-call", "Answered on the due date.\n")
        self.check("sample-later-call", state="done")

    def test_out_of_band_close_is_recordable(self):
        origin = "sample-fullrun-review"
        self.origin(origin)
        self.hold("sample-submission-call", "--origin", origin)
        self.ok("complete", origin, "sample-submission-call")
        fc_tasks_axi.done(self.backlog(), "sample-submission-call")
        self.refused("verify", origin, says="neither held for the captain nor closed with a recorded captain answer")
        words = "Declined: do not submit the sample full run upstream.\n"
        self.assertEqual(self.answer("sample-submission-call", words)["outcome"], "repaired")
        self.check("sample-submission-call", state="done", has=("Resolution mode: repaired", words.strip()))
        self.ok("verify", origin)
        self.answer("sample-submission-call", words)
        self.refused("answer", "sample-submission-call", "--decision-file", self.file("A different answer entirely.\n"), says="different captain decision")
        self.add("sample-ordinary-work")
        fc_tasks_axi.done(self.backlog(), "sample-ordinary-work")
        self.refused("answer", "sample-ordinary-work", "--decision-file", self.file("Never given.\n"), says="never held for the captain")

    def test_visual_review_uses_shared_completion_owner(self):
        origin = "sample-board-review"
        self.origin(origin)
        self.ok("complete", origin, "--none")
        self.ok("verify", origin)
        fc_tasks_axi.done(self.backlog(), origin, report="data/%s/report.md" % origin)
        for name in (".meta", ".status"):
            os.remove(os.path.join(self.home, "state", origin + name))
        self.hold("sample-layout-call", "--origin", origin)
        self.ok("complete", origin, "sample-layout-call")
        self.check("sample-layout-call", held=True)
        self.assertFalse(os.path.exists(os.path.join(self.home, "state", origin + ".meta")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "data", "visual-review-decisions.json")))

    def test_none_inventory_and_resolved_prose_do_not_create_holds(self):
        self.origin("sample-resolved-review", "resolved [key=old-choice]: the sample choice was already recorded\ndone: report complete\n")
        before = self.text(self.backlog())
        self.ok("complete", "sample-resolved-review", "--none")
        self.assertEqual(self.text(self.backlog()), before)

    def test_completion_keeps_an_armed_pr_identity_last(self):
        origin, url = "sample-armed-review", "https://github.com/example/sample/pull/7"
        self.origin(origin)
        meta = os.path.join(self.home, "state", origin + ".meta")
        fc_home.append(meta, "pr=" + url)
        self.ok("complete", origin, "--none")
        self.assertEqual(fc_home.lines(meta)[-3:], ["decisions_reviewed=1", "decision_keys=", "pr=" + url])

    def test_completion_replaces_a_pair_recorded_after_pr(self):
        origin, url = "sample-legacy-review", "https://github.com/example/sample/pull/8"
        self.origin(origin)
        for task in ("old-call", "new-call"):
            self.hold(task, "--origin", origin)
        meta = os.path.join(self.home, "state", origin + ".meta")
        fc_home.append(meta, "pr=%s\ndecisions_reviewed=1\ndecision_keys=old-call" % url)
        self.ok("complete", origin, "new-call")
        self.assertEqual(fc_home.lines(meta)[-3:], ["decisions_reviewed=1", "decision_keys=new-call,old-call", "pr=" + url])
        self.assertEqual(self.text(meta).count("decisions_reviewed="), 1)
        self.ok("verify", origin)

    def test_terminal_single_owner_status_decision_does_not_block_empty_inventory(self):
        origin = "sample-terminal-review"
        self.origin(origin, "blocked [key=access]: waiting\ndone: report complete\nnote: cleanup complete\n")
        status = os.path.join(self.home, "state", origin + ".status")
        self.assertEqual(fc_parent_channel.fold(status), [])
        self.ok("complete", origin, "--none")
        self.ok("verify", origin)
        fc_home.append(status, "blocked [key=access]: reopened\nnote: more cleanup")
        self.refused("complete", origin, "--none", says="still has open captain decisions")
        self.refused("verify", origin, says="not transferred")
        fc_home.append(status, "resolved [key=access]: answered\nfailed: investigation ended\nnote: final cleanup")
        self.ok("complete", origin, "--none")
        self.ok("verify", origin)
        self.origin("sample-secondmate", "blocked [key=route]: waiting\ndone: heartbeat complete\nnote: cleanup complete\n", kind="secondmate")
        self.refused("complete", "sample-secondmate", "--none", says="still has open captain decisions")

    def test_secondmate_hold_stays_in_authoritative_home(self):
        mate, channel = self.make_mate("sample-mate", self.home)
        self.origin("sample-mate-review", home=mate)
        self.hold("sample-release-call", "--origin", "sample-mate-review", home=mate)
        self.ok("complete", "sample-mate-review", "sample-release-call", home=mate)
        self.ok("verify", "sample-mate-review", home=mate)
        self.assertNotIn("sample-release-call", self.text(self.backlog()))
        self.assertIn("sample-release-call", self.text(self.backlog(mate)))
        self.assertIn("needs-decision [key=captain-hold-sample-release-call-1]: captain hold sample-release-call: choice pending", self.channel(channel))

    def test_secondmate_home_publishes_holds_and_answers(self):
        mate, channel = self.make_mate("channel-mate", self.home)

        def about(task):
            return [line for line in self.channel(channel) if "captain-hold-%s-" % task in line]

        self.add("quoted-record-call", home=mate, body="Documentation quote: Resolution recorded by fc-captain-hold.")
        self.ok("hold", "quoted-record-call", "--reason", "quoted record choice pending", "--origin", "quoted-origin", home=mate)
        self.assertEqual(about("quoted-record-call"),
            ["needs-decision [key=captain-hold-quoted-record-call-1]: captain hold quoted-record-call: quoted record choice pending"])
        for until in ("2099-01-01", "2099-02-01", "2099-01-01", "2099-01-01"):
            self.hold("dated-call", "--until", until, home=mate)
        dated = "needs-decision [key=captain-hold-dated-call-1] [until=%s]: captain hold dated-call: choice pending"
        self.assertEqual(about("dated-call"), [dated % "2099-01-01", dated % "2099-02-01", dated % "2099-01-01"])
        self.hold("mate-call", home=mate)
        self.hold("mate-call", home=mate)
        self.answer("mate-call", "ship it later\n", "--release", home=mate)
        self.ok("hold", "mate-call", "--reason", "second release choice", home=mate)
        self.answer("mate-call", "ship it\n", home=mate)
        self.answer("mate-call", "ship it\n", home=mate)
        self.assertEqual(about("mate-call"), [
            "needs-decision [key=captain-hold-mate-call-1]: captain hold mate-call: choice pending",
            "resolved [key=captain-hold-mate-call-1]: captain hold mate-call: released",
            "needs-decision [key=captain-hold-mate-call-2]: captain hold mate-call: second release choice",
            "resolved [key=captain-hold-mate-call-2]: captain hold mate-call: answered"])
        self.hold("batch-call", home=mate)
        os.rename(channel, channel + ".saved")
        os.mkdir(channel)
        batch = {"home": mate, "stdin": "batch-call\tship now\t\n"}
        code, record, err = self.run_captain("answers", "--source", "batch retry fixture", **batch)
        self.assertEqual((code, self.rows(record, "closed")), (0, ["batch-call"]))
        self.assertIn("actionable:", err)
        os.rmdir(channel)
        os.rename(channel + ".saved", channel)
        self.ok("answers", "--source", "batch retry fixture", **batch)
        self.assertEqual(sum(line.startswith("resolved [key=captain-hold-batch-call-1]") for line in about("batch-call")), 1)
        self.hold("main-call")
        self.assertEqual(about("main-call"), [])
        self.assertEqual([name for name in os.listdir(os.path.join(self.home, "state")) if name.endswith(".status")], ["channel-mate.status"])

    def test_secondmate_reconcile_publishes_before_request_retirement(self):
        mate, channel = self.make_mate("reconcile-channel-mate", self.home)
        for task, call, words in (("reconcile-channel-call", ("reconcile", "close", "reconcile-channel-call", "--evidence-file"), "reconciled"),
                                  ("answer-channel-call", ("answer", "answer-channel-call", "--decision-file"), "answered")):
            self.hold(task, home=mate)
            self.request(task, home=mate)
            call += (self.file("The release has already landed.\n"),)
            self.refused(*call, home=mate, fault=NO_RETIRE, says=task)
            self.check(task, mate, state="done", has=("Resolution mode: " + words,))
            self.assertEqual(self.pending(mate), [task])
            line = "resolved [key=captain-hold-%s-1]: captain hold %s: %s" % (task, task, words)
            self.assertEqual(self.channel(channel).count(line), 1)
            self.ok(*call, home=mate)
            self.assertEqual(self.pending(mate), [])
            self.assertEqual(self.channel(channel).count(line), 1)

    def test_bound_channel_answers_close_at_answer_time(self):
        self.write(self.home, "config/hold-answer-words", "")
        origin = "sample-eval-proposal"
        self.origin(origin)
        calls = ["sample-membership-call", "sample-headline-call", "sample-forged-call",
            "sample-invalid-close-call", "sample-source-reconcile", "sample-bare-reconcile"]
        for task in calls:
            self.hold(task, "--origin", origin)
        self.add("sample-gated-work", body="Gated work plan.")
        self.ok("hold", "sample-gated-work", "--reason", "captain go needed")
        self.ok("complete", origin, *(calls + ["sample-gated-work"]))
        self.ok("bind", "fixture-src")
        self.assertEqual(self.ok("binding", "fixture-src")["origin"], "(any)")
        feed = ("sample-membership-call\tgold-only\tMembership: gold-only - captain detail\nsample-headline-call\tf1-when-fp-gold\tHeadline: f1-when-fp-gold\n"
                "sample-gated-work\tgo\tGated work: go\trelease\nsample-nonexistent-call\tyes\tAbsent call: yes\n"
                "sample-invalid-close-call\tyes\tInvalid close: yes\tdrop\n")
        for _ in range(2):  # the same capture again is a no-op, and a skipped key still makes the run fail
            record = self.refused("answers", "(any)", "--source", "the captured result fixture-src sequence 1", stdin=feed)
            self.assertEqual(self.rows(record, "closed"), ["sample-membership-call", "sample-headline-call", "sample-gated-work"])
            self.assertEqual(self.rows(record, "skipped"), ["sample-nonexistent-call", "sample-invalid-close-call"])
        self.check("sample-membership-call", state="done", has=(
            "Resolution mode: answered", "Answer: gold-only", "Answer as shown to the captain: Membership: gold-only - captain detail",
            "Selected answer: Membership: gold-only - captain detail"))
        self.check("sample-gated-work", state="queued", held=False, has=("Resolution mode: released", "Gated work plan."))
        for task in ("sample-forged-call", "sample-invalid-close-call"):
            self.check(task, state="queued", held=True)
        self.ok("reconcile-requests", "--source-id", "fixture-src", "--source", "captured board",
                stdin="sample-source-reconcile\tre-check latest publication\nsample-bare-reconcile")
        found = {row["task"]: row["source"] for row in self.ok("reconcile", "list")["requests"]}
        self.assertEqual(found, {"sample-source-reconcile": "captured board; captain note: re-check latest publication",
            "sample-bare-reconcile": "captured board"})
        for task in found:
            self.check(task, state="queued", held=True)
            self.ok("reconcile", "close", task, "--evidence-file", self.file("The captured call is moot.\n"))
        for task in ("sample-forged-call", "sample-invalid-close-call"):
            self.answer(task, "Captain answered this call directly.\n")
        self.ok("verify", origin)

    def test_reconcile_never_closes_through_the_keyed_answer_intake(self):
        for task in ("sample-reconcile-call", "sample-reconcile-gated"):
            self.hold(task)
        record = self.refused("answers", "--source", "captain chat",
                              stdin="sample-reconcile-call\treconcile\tReconcile\nsample-reconcile-gated\treconcile\tReconcile\trelease\n")
        self.assertEqual(self.rows(record, "refused"), ["sample-reconcile-call", "sample-reconcile-gated"])
        self.assertEqual(record["closed"], 0)
        for task in ("sample-reconcile-call", "sample-reconcile-gated"):
            self.check(task, state="queued", held=True, lacks=("Resolution recorded by",))
        self.assertEqual(self.pending(), [])
        self.refused("reconcile-requests", "--source-id", "unbound-src", "--source", "captured board", stdin="sample-reconcile-call\n", says="not bound")
        self.request("sample-reconcile-call", "sample-reconcile-gated")
        before = self.ok("reconcile", "list")
        self.assertEqual(len(before["requests"]), 2)
        self.request("sample-reconcile-call")
        self.assertEqual(self.ok("reconcile", "list"), before)

    def test_normal_answers_retire_pending_reconcile_requests(self):
        tasks = ("sample-direct-close", "sample-direct-release", "sample-keyed-close")
        for task in tasks:
            self.hold(task)
        self.request(*tasks)
        for _ in range(2):
            self.answer("sample-direct-close", "Captain said close.\n")
            self.answer("sample-direct-release", "Captain said release.\n", "--release")
            self.ok("answers", "--source", "board sequence 2", stdin="sample-keyed-close\tyes\tYes\n")
            self.assertEqual(self.pending(), [])

    def test_reconcile_closes_with_evidence_or_keeps_the_call_open(self):
        self.write(self.home, "config/hold-answer-words", "")
        tasks = ("sample-moot-call", "sample-active-call", "sample-mode-call")
        for task in tasks:
            self.hold(task)
        evidence = self.write(self.home, "evidence.txt", "0.1.38 was published on 2026-09-05, so the 0.1.37 question is moot.\n")
        note = self.write(self.home, "note.txt", "Still open: nothing has shipped and the choice is unchanged.\n")
        close, mark = ("reconcile", "close", "sample-moot-call", "--evidence-file", evidence), ("reconcile", "note", "sample-active-call", "--note-file", note)
        self.refused(*close, says="no pending board-created reconcile request")
        self.refused(*mark, says="no pending board-created reconcile request")
        self.request(*tasks)
        self.refused("reconcile", "close", "sample-moot-call", says="evidence")
        request = os.path.join(self.home, "state", "reconcile-requests", "sample-mode-call.request")
        saved = self.text(request)
        self.ok("answer", "sample-mode-call", "--decision-file", evidence)
        fc_home.write(request, saved)
        self.refused("reconcile", "close", "sample-mode-call", "--evidence-file", evidence, says="was not closed by reconciliation")
        self.ok("answer", "sample-mode-call", "--decision-file", evidence)
        self.assertFalse(os.path.exists(request))
        self.ok(*close)
        self.check("sample-moot-call", state="done", has=("Resolution mode: reconciled", "Reconciliation evidence:", "0.1.38 was published"),
                   lacks=("Captain decision:", "Selected answer:"))
        self.refused("answer", "sample-moot-call", "--decision-file", evidence, says="not a captain-answer replay")
        self.ok(*mark)
        self.check("sample-active-call", state="queued", held=True, has=("Captain hold reconciled:", "Still open: nothing has shipped"),
            lacks=("Resolution recorded by",))
        self.refused(*mark, says="no pending board-created reconcile request")
        self.ok("reconcile-requests", "--source-id", "board-src", "--source", "captured board result sequence 2",
            stdin="sample-active-call\n", at="2026-09-07T06:00:00Z")
        self.ok(*mark, at="2026-09-07T06:01:00Z")
        body = self.check("sample-active-call", has=("Captain hold reconciled: 2026-09-07T06:01:00Z",))["body"]
        self.assertEqual(body.count("Captain hold reconciled:"), 2)
        self.assertEqual(self.pending(), [])

    def test_reconcile_outcomes_retry_partial_failures_once(self):
        names = ("close-retry", "note-retry", "retire-retry", "close-retire", "answer-retire")
        for name in names:
            self.hold(name)
        self.request(*names)
        words = self.file("Verified.\n")

        def close(task):
            return "reconcile", "close", task, "--evidence-file", words

        def note(task):
            return "reconcile", "note", task, "--note-file", words

        self.refused(*close("close-retry"), fault="once('done', 'close-retry')")
        self.ok(*close("close-retry"))
        self.assertEqual(self.show("close-retry")["body"].count("Resolution mode: reconciled"), 1)

        code, record, _ = self.run_captain(*note("note-retry"), fault="""
real_show, real_update, updated = fc_tasks_axi.show, fc_tasks_axi.update, []
def update(*args, **kwargs):
    updated.append(1)
    return real_update(*args, **kwargs)
def show(file, id):
    if updated:
        raise fc_home.Refused("forced failure")
    return real_show(file, id)
fc_tasks_axi.update, fc_tasks_axi.show = update, show""")
        self.assertEqual(code, 2, record)
        self.refused(*note("note-retry"), says="no pending")
        self.assertEqual(self.show("note-retry")["body"].count("Captain hold reconciled:"), 1)

        self.refused(*close("close-retire"), fault=NO_RETIRE, says="close-retire")
        self.assertIn("close-retire", self.pending())
        self.ok(*close("close-retire"))
        self.refused("answer", "answer-retire", "--decision-file", words, fault=NO_RETIRE)
        self.check("answer-retire", state="done", has=("Verified.",))
        self.ok("answer", "answer-retire", "--decision-file", words)
        self.assertNotIn("still_open", self.refused(*note("retire-retry"), fault=NO_RETIRE))
        self.ok(*note("retire-retry"))
        self.assertEqual(self.show("retire-retry")["body"].count("Captain hold reconciled:"), 1)
        self.assertEqual(self.pending(), [])

    def test_unbound_source_closes_no_hold(self):
        self.hold("sample-only-call")
        code, record, _ = self.run_captain("binding", "unbound-src")
        self.assertEqual((code, record["origin"]), (1, None))
        self.ok("bind", "unbound-src")
        self.ok("unbind", "unbound-src")
        self.assertEqual(self.run_captain("binding", "unbound-src")[0], 1)
        self.check("sample-only-call", state="queued", held=True)

    def test_legacy_identities_keep_working(self):
        origin = "sample-legacy-review"
        self.origin(origin)
        old = {key: "%s-decision-%s" % (origin, key) for key in ("pick-one", "keep-two", "old-route", "third-choice", "fourth-choice")}
        for task in old.values():
            self.hold(task)
        fc_home.append(os.path.join(self.home, "state", origin + ".meta"), "decisions_reviewed=1\ndecision_keys=keep-two,pick-one")
        self.ok("verify", origin)

        def record(words, mode):
            return "Resolution recorded by fc-decision-hold.\nDecision digest: %s\nRouted identities: none\nResolution mode: %s\n\nCaptain decision:\n%s" % (
                fc_home.sha256(words), mode, words)

        fc_tasks_axi.update(self.backlog(), old["old-route"], body=record("Use the historical route.", "routed"), archive_body=True)
        self.answer(old["old-route"], "Use the historical route.\n")
        self.assertEqual(self.check(old["old-route"], state="done")["body"].count("Resolution recorded by"), 1)
        self.answer(old["pick-one"], "Use route north.\n")
        self.answer(old["keep-two"], "Declined: keep the current shape.\n")
        self.ok("verify", origin)
        self.ok("bind", "legacy-src", origin)
        bound = self.ok("binding", "legacy-src")["origin"]
        self.assertEqual(bound, origin)
        self.ok("answers", bound, "--source", "legacy channel", stdin="third-choice\toption b\t\n")
        self.check(old["third-choice"], state="done")
        words = "Captain answered this decision through legacy replay.\nDecision key: fourth-choice\nAnswer: option c"
        fc_tasks_axi.update(self.backlog(), old["fourth-choice"], body=record(words, "answered"), archive_body=True)
        fc_tasks_axi.done(self.backlog(), old["fourth-choice"])
        for args, key in (((origin,), "fourth-choice"), ((), old["fourth-choice"])):
            done = self.ok("answers", *args, "--source", "legacy replay", stdin=key + "\toption c\t\n")
            self.assertEqual(self.rows(done, "closed"), [old["fourth-choice"]])

    def test_board_answer_reaches_the_keyed_answer_intake(self):
        source = "lavish-b0a4d0000000f1e2"
        self.hold("sample-board-call")
        self.ok("bind", source)
        self.ok("answers", self.ok("binding", source)["origin"], "--source", "the captured result %s sequence 1" % source,
            stdin="sample-board-call\tnorth\tTake the north route\n")
        self.check("sample-board-call", state="done", has=("Answer: north", "the captured result %s sequence 1" % source))

    def test_chat_channel_feeds_the_same_keyed_answer_intake(self):
        origin = "sample-chat-review"
        self.origin(origin, "needs-decision [key=chat-choice]: pick option A or option B\n", kind="ship")
        old = origin + "-decision-chat-choice"
        for task in (old, "sample-chat-followup", "sample-chat-reconcile"):
            self.hold(task)
        self.ok("complete", origin, old, "sample-chat-followup", "sample-chat-reconcile")
        self.assertIn("captain-held [key=chat-choice]", self.text(self.home, "state", origin + ".status"))

        def chat(key, words):
            return "answers", origin, "--source", "answer sent to " + origin, {"stdin": "%s\t%s\t\n" % (key, words)}

        def send(expect, *call):
            return expect(*call[:-1], **call[-1])

        send(self.ok, *chat("chat-choice", "go with option A"))
        self.check(old, state="done", has=("Answer: go with option A",))
        send(self.ok, *chat("sample-chat-followup", "B"))
        self.check("sample-chat-followup", state="done", has=("Resolution mode: answered", "Answer: B", "answer sent to " + origin),
            lacks=("Selected answer:",))
        send(self.refused, *chat("sample-chat-reconcile", "reconcile"))
        self.check("sample-chat-reconcile", state="queued", held=True)
        self.assertEqual(self.pending(), [])
        words = self.file("Chat cannot authorize this closure.\n")
        self.refused("reconcile", "close", "sample-chat-reconcile", "--evidence-file", words)
        self.ok("answer", "sample-chat-reconcile", "--decision-file", words)
        send(self.refused, *chat("sample-chat-followup", "again"))
        self.ok("verify", origin)
        self.write(self.home, "config/hold-answer-words", "")
        self.hold("sample-chat-opt-in")
        send(self.refused, *chat("sample-chat-opt-in", "A"))
        self.check("sample-chat-opt-in", held=True)
        send(self.ok, *chat("sample-chat-opt-in", "A: Off until checks pass."))
        self.check("sample-chat-opt-in", has=("Selected answer: A: Off until checks pass.",))

    def test_origin_slug_validation_precedes_path_construction(self):
        self.refused("complete", "../escape", "--none", says="privacy-safe slug")
        self.refused("verify", "../escape", says="privacy-safe slug")
        self.refused("hold", "bad id", "--title", "x", "--reason", "y", says="privacy-safe slug")

    def test_status_resolution_over_an_open_hold_is_signalled(self):
        origin = "sample-route-review"
        self.origin(origin,
            "working: report drafted\nneeds-decision [key=sample-route-call]: north or south\nresolved [key=sample-route-call]: answered: north\n"
                            "needs-decision [key=access]: open or restricted\nresolved [key=access]: answered: restricted\ndone: report complete\n")
        self.hold("sample-route-call", "--origin", origin)
        self.hold(origin + "-decision-access", "--origin", origin)
        before = self.text(self.backlog()), self.text(self.home, "state", origin + ".status")
        found = self.ok("diverged")["diverged"]
        self.assertEqual([(row["task"], row["origin"], row["key"]) for row in found],
                         [("sample-route-call", origin, "sample-route-call"), (origin + "-decision-access", origin, "access")])
        self.assertEqual((self.text(self.backlog()), self.text(self.home, "state", origin + ".status")), before)
        self.check("sample-route-call", held=True)

    def test_legitimate_holds_produce_no_divergence_signal(self):
        self.origin("sample-systems-review", "working: report drafted\nneeds-decision [key=sample-transfer-call]: choose the retention window\n"
                    "captain-held [key=sample-transfer-call]: tracked by sample-transfer-call\n"
                    "needs-decision [key=sample-open-call]: still open on both sides\n"
                    "needs-decision [key=sample-answered-call]: choose the export format\nresolved [key=sample-answered-call]: answered: CSV\n"
                    "needs-decision [key=sample-plain-work]: worker question\nresolved [key=sample-plain-work]: answered: go ahead\n")
        for task in ("sample-standalone-call", "sample-transfer-call", "sample-answered-call", "sample-open-call"):
            self.hold(task)
        self.answer("sample-answered-call", "Export as CSV.\n")
        self.add("sample-plain-work", start=True)
        self.assertEqual(self.ok("diverged")["diverged"], [])

    def test_hold_reason_round_trips_awkward_characters(self):
        decode = fc_captain_hold.reason_decode
        literal = ["Visit https://example.test/%28literal%29 and %0A; fc-hold-v1:bm9ydGg=", "fc-hold-v1:/w==",
            "fc-hold-v1:bm9ydGg=$", "fc-hold-v1:bm9ydGg", "fc-hold-v1:Zh=="]
        for number, reason in enumerate(literal):
            self.add("sample-literal-%d" % number, body="fc-hold-v1:bm9ydGg=\n  hold_reason: \"%28\"")
            fc_tasks_axi.hold(self.backlog(), "sample-literal-%d" % number, reason, "captain")
        title = 'Investigate literal %28, "fc-hold-v1:bm9ydGg="'
        for task, reason, more in (
                ("sample-reason-call", "  Pick route (north); say \"yes\" or 'no' - 100% sure %28x%29, caf\u00e9\t\\slash\r\nSecond line\n\n", ()),
                ("sample-dated-call", "fc-hold-v1:bm9ydGg=", ("--until", "2099-01-01"))):
            self.ok("hold", task, "--title", title, "--reason", reason, "--repo", "sample", *more)
            row = self.check(task, title=title, held=True, hold_kind="captain")
            self.assertEqual(decode(row["hold_reason"]), reason)
            stored = [line for line in fc_home.lines(self.backlog()) if line.startswith("- [ ] %s " % task)]
            self.assertEqual(len(stored), 1)
            self.assertIn("(hold: fc-hold-v1:", stored[0])
            self.assertIn("(hold-kind: captain)", stored[0])
        for number, reason in enumerate(literal):
            row = self.check("sample-literal-%d" % number, hold_reason=reason, body="fc-hold-v1:bm9ydGg=\n  hold_reason: \"%28\"")
            self.assertEqual(decode(row["hold_reason"]), reason)

    # ----------- in the script's contract, tested by firstmate elsewhere

    def test_open_exit_codes(self):
        self.hold("sample-call")
        self.add("sample-work")
        self.assertEqual(self.run_captain("open", "sample-call")[0], 0)
        self.assertEqual(self.run_captain("open", "sample-work")[0], 1)
        self.assertEqual(self.run_captain("open", "sample-absent")[0], 1)
        self.assertEqual(self.run_captain("open", "sample-absent", "--distinguish-absent")[0], 3)
        self.assertEqual(self.run_captain("open", "bad id")[0], 2)
        os.remove(self.backlog())
        self.assertEqual(self.run_captain("open", "sample-call", "--distinguish-absent")[0], 3)
        os.mkdir(self.backlog())
        self.assertEqual(self.run_captain("open", "sample-call", "--distinguish-absent")[0], 2)

    def test_inventory_checks_origin_and_archive(self):
        origin = "sample-review"
        self.origin(origin)
        self.refused("complete", origin, origin, says="cannot be its own captain-call inventory entry")
        self.hold("sample-other-call", "--origin", "another-review")
        self.refused("complete", origin, "sample-other-call", says="was held for origin another-review")
        for task in ("sample-answered", "sample-bare-close"):
            self.hold(task)
        self.assertEqual(self.ok("complete", origin, "sample-answered")["no_recorded_origin"], ["sample-answered"])
        self.answer("sample-answered", "Yes, do it.\n")
        fc_tasks_axi.done(self.backlog(), "sample-bare-close")
        for number in range(fc_tasks_axi.DONE_KEEP):
            self.add("filler-%d" % number)
            fc_tasks_axi.done(self.backlog(), "filler-%d" % number)
        self.assertIsNone(self.show("sample-answered"))
        self.assertIsNone(self.show("sample-bare-close"))
        self.ok("verify", origin)
        self.refused("complete", origin, "sample-bare-close", says="neither held for the captain")

    def test_failed_hold_restores_the_body(self):
        self.add("sample-work", body="The plan.")
        self.refused("hold", "sample-work", "--reason", "go needed", fault="once('hold', 'sample-work')", says="could not hold")
        self.check("sample-work", body="The plan.", held=False)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    import run_tests
    sys.exit(run_tests.in_parts(4))
