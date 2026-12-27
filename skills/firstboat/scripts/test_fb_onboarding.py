#!/usr/bin/env python3
"""Tests of the first-time setup in fb_boat.py, against the fake boat program: an old template on the account is taken over, never
made twice. Run: python test_fb_onboarding.py"""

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
            for take in (fb_boat.template_make,):
                said = self.refused(3, take)
                self.assertIn("does not carry firstboat's label", said)
                self.assertIn("boat rename", said, "what the user does next")
            self.assertEqual(([], []), (fb_common.load()["boats"], self.calls("new") + self.calls("resume")))

    def test_two_old_templates_are_the_owners_choice(self):
        ids = [self.on_account(), self.on_account(label="firstboat=other")]
        for take in (fb_boat.template_make,):
            said = self.refused(3, take)
            for ident in ids:
                self.assertIn(ident, said)
        self.assertEqual([], fb_common.load()["boats"])

    def test_an_old_template_that_stops_right_now_or_is_broken_is_not_taken_yet(self):
        for state, word in (("stopping", "wait a minute"), ("error", "Boat")):
            self.on_account(state=state)
            self.assertIn(word, self.refused(3, fb_boat.template_make))
            self.assertEqual([], fb_common.load()["boats"])
            self.put_json("boats.json", {})

    def test_a_template_that_the_ledger_gave_up_is_opened_again_not_written_twice(self):
        ident = self.on_account()
        self.ledger({"name": NAME, "number": None, "kind": "template", "id": ident, "token": TOKEN, "state": "gone", "size": "default",
                     "runs": [{"from": 1, "until": 2, "deadline": 3}]})
        self.assertEqual("running", fb_boat.template_make()["state"])
        self.assertEqual([(ident, "running")], [(row["id"], row["state"]) for row in fb_common.load()["boats"]])

    def test_the_maximum_and_the_money_hold_for_a_take_over(self):
        self.on_account()
        self.ledger({"state": "running"})
        fb_boat.save_settings({"max": "1"})
        self.refused(8, fb_boat.template_make)
        fb_boat.save_settings({"max": "3", "limit": "0.01"})
        with fb_common.change() as state:
            state["boats"][0]["state"] = "stopped"
        self.refused(9, fb_boat.template_make)
        self.assertEqual([], self.calls("resume"))
        fb_boat.save_settings({"limit": "5"})
        self.assertEqual("running", fb_boat.template_make()["state"], "the same call again goes on")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(4))   # the fake boat starts Python for each call, which is slow
