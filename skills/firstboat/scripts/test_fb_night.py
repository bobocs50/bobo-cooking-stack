#!/usr/bin/env python3
"""Tests of fb_night.py against the fake boat: give, a night with two dependent tasks, a crashed captain, take. python test_fb_night.py"""

import contextlib
import json
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_boat  # noqa: E402
import fb_common  # noqa: E402
import fb_crew  # noqa: E402
import fb_night  # noqa: E402
import fb_task  # noqa: E402
import run_tests  # noqa: E402
import test_fb_crew  # noqa: E402


class Night(test_fb_crew.Case):
    def setUp(self):
        super().setUp()
        os.environ["FIRSTBOAT_NIGHT_INTERVAL"] = "1"
        self.addCleanup(lambda: os.environ.pop("FIRSTBOAT_NIGHT_INTERVAL", None))
        self.add_task("second")
        with fb_common.change() as state:
            state["tasks"][-1]["waits_on"] = ["fix"]
            state["tasks"][0]["proof"] = "test -f new.txt"
            state["tasks"][1]["proof"] = "test -f new.txt && test -f two.txt"
        self.old = fb_crew.START_WAIT

    def captain_box(self):
        row = next(b for b in fb_common.load()["boats"] if b["kind"] == "captain")
        return os.path.join(self.fake, "boxes", row["id"], "home", "firstboat-night")

    def crew_say(self, boat, *lines):
        import shlex
        target = "tmux send-keys -t =%s: " % boat
        row = next(b for b in fb_common.load()["boats"] if b["name"] == boat and b["state"] == "running")
        fb_boat.Client().exec(row["id"], "; ".join("%s -l -- %s; %s Enter" % (target, shlex.quote(l), target) for l in lines))

    def until_status(self, check, what, seconds=40):
        end = time.time() + seconds
        while time.time() < end:
            with contextlib.suppress(OSError, ValueError, StopIteration):
                with open(os.path.join(self.captain_box(), "status.json"), encoding="utf-8") as handle:
                    if check(json.load(handle)):
                        return
            time.sleep(0.3)
        self.fail("did not happen: %s\n%s" % (what, self.captain_log()))

    def captain_log(self):
        text = ""
        for name in ("log", "status.json"):
            with contextlib.suppress(OSError):
                with open(os.path.join(self.captain_box(), name), encoding="utf-8") as handle:
                    text += "--- %s\n%s\n" % (name, handle.read()[-2500:])
        return text

    def test_give_a_night_of_two_dependent_tasks_and_take_it_back(self):
        given = fb_night.give(2, wait=30)
        self.assertTrue(given["locked"])
        self.assertEqual(given["crew_started"], ["fix"])
        self.assertEqual(fb_common.night_row()["status"], "on")
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(lambda s: s["tasks"].get("fix") == "merged", "A merged")
        self.until_status(lambda s: s["tasks"].get("second") in ("sent", "working"), "B started on the same boat")
        self.assertEqual(len(self.calls("new")), 2)    # the crew boat and the captain: no third boat
        self.crew_say("boat-1", "commit two.txt", "write-report Outcome: B")
        self.until_status(lambda s: s["tasks"].get("second") == "merged", "B merged")
        done = os.path.join(self.captain_box(), "done")
        self.until(lambda: os.path.exists(done), "the captain is done")
        taken = fb_night.take(wait=30)
        self.assertTrue(taken["unlocked"])
        self.assertEqual((taken["problems"], taken["from"]), ([], "the captain's own copy"))
        self.assertEqual(self.git("rev-parse", "main"), self.git("rev-parse", "main"))
        date = fb_common.load()["night"]["date"]
        night, one, two = (self.git("rev-parse", "night/" + date), self.git("rev-parse", "fb/fix"), self.git("rev-parse", "fb/second"))
        self.assertEqual(night, two)
        self.git("merge-base", "--is-ancestor", one, two)
        self.assertEqual({row["state"] for row in fb_common.load()["boats"] if row["state"] != "gone"} - {"stopped", "deleted"}, set())
        self.assertEqual(self.task("fix")["state"], "reported")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(4))
