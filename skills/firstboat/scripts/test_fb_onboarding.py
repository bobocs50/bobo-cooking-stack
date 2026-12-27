#!/usr/bin/env python3
"""Tests of the first-time setup in fb_boat.py, against the fake boat program: an old template on the account is taken over, never
made twice, and `ready` names the next step. Run: python test_fb_onboarding.py"""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_boat   # noqa: E402
import fb_common   # noqa: E402
import run_tests   # noqa: E402
import test_fb_boat   # noqa: E402

FAKE, NAME = test_fb_boat.FAKE, "firstboat-template"
TOKEN = "0123456789abcdef0123456789abcdef"


class Setup(test_fb_boat.Case):
    """A laptop that never ran a boat, on an account where another computer made the template."""

    def setUp(self):
        super().setUp()
        self.put_json("snapshots.json", {})
        browser = mock.patch.object(fb_boat.webbrowser, "open", lambda url: True)
        browser.start()
        self.addCleanup(browser.stop)

    def on_account(self, label="firstboat=" + TOKEN, state="stopped", claude=True, github=False, size="default"):
        """A template boat made outside this ledger. Returns its id."""
        argv = [sys.executable, FAKE, "new", "--type", size, "--name", NAME, "--no-env", "--ttl", "3600", "--json"]
        done = subprocess.run(argv + (["--label", label] if label else []), capture_output=True, encoding="utf-8", timeout=30)
        ident = json.loads(done.stdout.splitlines()[-1])["id"]
        home = os.path.join(self.fake, "boxes", ident, "home")
        if claude:
            self.write(os.path.join(home, ".claude", ".credentials.json"), "{}")
        if github:
            self.write(os.path.join(home, ".git-credentials"), "x")
        if state != "ready":
            boxes = self.boxes()
            boxes[ident]["state"] = state
            self.put_json("boats.json", boxes)
        os.remove(os.path.join(self.fake, "calls.jsonl"))
        return ident

    def assert_taken(self, ident):
        """The row that a template made here would have, and no second boat."""
        row = self.row(NAME)
        self.assertEqual((ident, TOKEN, "template", None, None, None, True),
                         (row["id"], row["token"], row["kind"], row["task"], row["number"], row["work"], row["checked"]))
        self.assertEqual({ident: NAME}, fb_common.load()["kept"], "another computer may copy from it: it is never deleted by itself")
        self.assertEqual([], self.calls("new"))
        self.assertEqual([ident], [box["id"] for box in self.live()])
        return row


@test_fb_boat.needs_bash
class TakeOver(Setup):
    def test_template_make_takes_the_old_template_over_and_switches_it_on(self):
        ident = self.on_account()
        row = fb_boat.template_make()
        self.assertEqual((NAME, "running"), (row["name"], row["state"]))
        self.assertEqual(2, len(self.assert_taken(ident)["runs"]), "one closed run from before, one that is open")
        self.assertEqual((1, 1), (len(self.calls("resume")), len(self.calls("desktop"))))
        self.assertNotIn("template", fb_common.load(), "it counts as the template after the check of template-save")
        out = fb_boat.template_save()
        self.assertEqual(("snapshot", True, "stopped"), (out["way"], out["kept"], out["boat"]["state"]))
        self.assertEqual([ident], [box["id"] for box in self.live()], "saved as a snapshot, and the old template boat stays")

    def test_template_make_shows_an_old_template_that_runs(self):
        ident = self.on_account(state="ready")
        self.assertEqual("running", fb_boat.template_make()["state"])
        row = self.assert_taken(ident)
        self.assertEqual((1, None), (len(row["runs"]), row["runs"][0]["until"]), "it costs money now, so its run is open")
        self.assertEqual(([], 1), (self.calls("resume"), len(self.calls("desktop"))))

    def test_a_boat_with_the_name_and_without_the_label_is_never_taken_over(self):
        for label in (None, "team=eval"):
            self.on_account(label=label)
            for take in (fb_boat.template_make, fb_boat.template_adopt):
                said = self.refused(3, take)
                self.assertIn("does not carry firstboat's label", said)
                self.assertIn("boat rename", said, "what the user does next")
            self.assertEqual(([], []), (fb_common.load()["boats"], self.calls("new") + self.calls("resume")))

    def test_two_old_templates_are_the_owners_choice(self):
        ids = [self.on_account(), self.on_account(label="firstboat=other")]
        for take in (fb_boat.template_make, fb_boat.template_adopt):
            said = self.refused(3, take)
            for ident in ids:
                self.assertIn(ident, said)
        self.assertEqual([], fb_common.load()["boats"])

    def test_an_old_template_that_stops_right_now_or_is_broken_is_not_taken_yet(self):
        for state, word in (("stopping", "wait a minute"), ("error", "Boat")):
            self.on_account(state=state)
            self.assertIn(word, self.refused(3, fb_boat.template_adopt))
            self.assertEqual([], fb_common.load()["boats"])
            self.put_json("boats.json", {})

    def test_a_template_that_the_ledger_gave_up_is_opened_again_not_written_twice(self):
        ident = self.on_account()
        self.ledger({"name": NAME, "number": None, "kind": "template", "id": ident, "token": TOKEN, "state": "gone", "size": "default",
                     "runs": [{"from": 1, "until": 2, "deadline": 3}]})
        self.assertEqual("boat", fb_boat.template_adopt()["way"])
        self.assertEqual([(ident, "stopped")], [(row["id"], row["state"]) for row in fb_common.load()["boats"]])

    def test_the_maximum_and_the_money_hold_for_a_take_over(self):
        self.on_account()
        self.ledger({"state": "running"})
        fb_boat.save_settings({"max": "1"})
        self.refused(8, fb_boat.template_adopt)
        fb_boat.save_settings({"max": "3", "limit": "0.01"})
        with fb_common.change() as state:
            state["boats"][0]["state"] = "stopped"
        self.refused(9, fb_boat.template_adopt)
        self.assertEqual([], self.calls("resume"))
        fb_boat.save_settings({"limit": "5"})
        self.assertEqual("boat", fb_boat.template_adopt()["way"], "the same call again goes on")


@test_fb_boat.needs_bash
class Adopt(Setup):
    def test_with_a_claude_login_boats_are_copied_from_it_without_a_new_login(self):
        ident = self.on_account()
        code, out = self.cli("template-adopt")
        self.assertEqual((0, NAME, "boat", True, "stopped"), (code, out["template"], out["way"], out["kept"], out["boat"]["state"]), out)
        self.assertNotIn(TOKEN, json.dumps(out))
        row = self.assert_taken(ident)
        self.assertTrue(all(run["until"] is not None for run in row["runs"]), "nothing costs money now")
        self.assertEqual("boat", fb_common.load()["template"]["way"])
        self.assertEqual((1, 1, []), (len(self.calls("resume")), len(self.calls("stop")), self.calls("desktop")))
        self.assertTrue(fb_boat.ready()["ready"])
        self.add_tasks("a")
        fb_boat.save_settings({"size": "default"})
        boat = fb_boat.start_boat("a")
        self.assertEqual(("boat-1", True, ident), (boat["name"], boat["checked"], self.boxes()[boat["id"]]["forked_from"]))

    def test_without_a_claude_login_it_is_stopped_again_and_the_next_step_is_named(self):
        ident = self.on_account(claude=False)
        code, out = self.cli("template-adopt")
        self.assertEqual(3, code)
        for word in ("Claude is not logged in", "template-make", "/login", "template-save"):
            self.assertIn(word, out["error"])
        self.assertEqual("stopped", self.assert_taken(ident)["state"])
        self.assertNotIn("template", fb_common.load(), "no boat is copied from it")
        self.assertEqual("running", fb_boat.template_make()["state"], "the step that was named works")

    def test_with_a_github_login_it_is_refused_and_not_deleted(self):
        ident = self.on_account(github=True)
        code, out = self.cli("template-adopt")
        self.assertEqual(3, code)
        for word in ("GitHub login", "template-make", "template-save"):
            self.assertIn(word, out["error"])
        self.assertEqual("stopped", self.assert_taken(ident)["state"])
        self.assertNotIn("template", fb_common.load())

    def test_a_boat_that_does_not_answer_is_stopped_again(self):
        self.on_account()
        self.fault("exec", "cut", times=50)
        self.refused(5, fb_boat.template_adopt)
        self.assertEqual(("stopped", "stopped"), (self.row(NAME)["state"], self.live()[0]["state"]))
        self.put_json("faults.json", [])
        self.assertEqual("boat", fb_boat.template_adopt()["way"], "the same call again goes on")

    def test_a_template_that_runs_is_somebodys_work_and_is_not_stopped(self):
        self.on_account(state="ready")
        said = self.refused(3, fb_boat.template_adopt)
        for word in ("runs now", "template-make", "template-save"):
            self.assertIn(word, said)
        self.assertEqual(("ready", []), (self.live()[0]["state"], self.calls("stop")))

    def test_a_ledger_that_knows_the_template_is_unchanged(self):
        self.on_account()
        fb_boat.template_adopt()
        before, calls = fb_common.load(), len(self.calls("resume"))
        code, out = self.cli("template-adopt")
        self.assertEqual((0, True, "boat"), (code, out["known"], out["way"]))
        self.assertEqual((before, calls), (fb_common.load(), len(self.calls("resume"))))

    def test_no_template_anywhere_leads_to_template_make(self):
        self.assertIn("template-make", self.refused(3, fb_boat.template_adopt))
        self.assertEqual([], fb_common.load()["boats"])

    def test_the_setting_snapshot_is_named_because_it_wins_over_the_template_boat(self):
        self.on_account()
        fb_boat.save_settings({"from": "snapshot"})
        self.assertIn("set from auto", fb_boat.template_adopt()["said"])

    def test_the_list_of_boats_says_what_to_do_with_an_old_template(self):
        self.on_account()
        self.assertIn("template-adopt", fb_boat.clean(look=True)["boats"][0]["why"])


class Ready(Setup):
    """`ready` leads through the setup: one step at a time, in words for the user."""

    def step(self, step, *words):
        code, out = self.cli("ready")
        self.assertEqual((0, step, step is None), (code, out["step"], out["ready"]), out)
        self.assertEqual({"ok", "ready", "boat", "template", "why", "step", "say"}, set(out))
        for word in words:
            self.assertIn(word, out["say"])
        return out

    def test_install_names_the_command_and_the_users_own_terminal(self):
        os.environ["BOAT_BIN"] = self.path("no-boat-here")
        out = self.step("install", "terminal of your own", "signs you in", "$20")
        self.assertIn("https://boat.dev/install", out["say"])
        self.assertIsNone(out["boat"])
        self.assertEqual([], self.calls("list"))
        for name, command in (("posix", "curl -fsSL https://boat.dev/install | sh"), ("nt", "irm https://boat.dev/install.ps1 | iex")):
            self.assertIn(command, fb_boat.install_command(name))

    def test_sign_in_when_boat_refuses_the_call_or_the_program_has_no_session(self):
        self.on_account()
        for kind in ("401", "local"):
            self.write(os.path.join(self.fake, "signed-out"), kind)
            self.step("sign-in", "`boat onboard`", "terminal of your own")
        with fb_common.change() as state:
            state["template"] = {"way": "boat", "saved": "x"}
        out = self.step("sign-in")
        self.assertTrue(out["template"], "the template is known, but no boat can be started")
        os.remove(os.path.join(self.fake, "signed-out"))
        self.step(None)

    def test_adopt_when_an_old_template_is_on_the_account(self):
        self.on_account()
        self.step("adopt", "template-adopt")
        self.assertEqual([], fb_common.load()["boats"])
        self.assertEqual({"list"}, {json.loads(line)[0] for line in open(os.path.join(self.fake, "calls.jsonl"), encoding="utf-8")}, "ready only reads")

    def test_template_when_there_is_none(self):
        self.step("template", "template-make", "/login", "template-save")

    def test_template_says_that_a_boat_without_the_label_is_in_the_way(self):
        self.on_account(label=None)
        self.step("template", "boat rename")

    @test_fb_boat.needs_bash
    def test_an_old_template_without_a_login_leads_to_the_login(self):
        self.on_account(claude=False)
        self.refused(3, fb_boat.template_adopt)
        self.step("template", "template-make", "/login")

    def test_none_when_ready(self):
        with fb_common.change() as state:
            state["template"] = {"way": "snapshot", "saved": "x"}
        self.step(None)

    def test_boat_that_does_not_answer_is_no_step_of_the_setup(self):
        """No net is no missing sign-in: a laptop that is set up stays ready, another one is asked to try again."""
        self.fault("list", "cut", times=9)
        code, out = self.cli("ready")
        self.assertEqual((0, False, None), (code, out["ready"], out["step"]))
        self.assertIn("ready` again", out["say"])
        with fb_common.change() as state:
            state["template"] = {"way": "snapshot", "saved": "x"}
        self.step(None)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(6))   # the fake boat starts Python for each call, which is slow
