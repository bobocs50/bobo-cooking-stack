#!/usr/bin/env python3
"""Tests for landing as a pull request (fb_pull.py, fb_land.py land and look), with real git, a local bare repository as origin and
a fake gh: never the real GitHub. Run: python test_fb_pull.py"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_pull  # noqa: E402

BOAT = os.path.join(HERE, "fb_boat.py")
TASK = os.path.join(HERE, "fb_task.py")


def cli(script, *args):
    """(exit code, the JSON line) of one firstboat script."""
    done = subprocess.run([sys.executable, script] + list(args), stdin=subprocess.DEVNULL, capture_output=True, timeout=60, encoding="utf-8")
    lines = done.stdout.splitlines()
    assert len(lines) == 1, (done.stdout, done.stderr)
    return done.returncode, json.loads(lines[0])


class Option(unittest.TestCase):
    """The switch: off by default, on and off for one project by the owner's words, or for the tasks of one order."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="fb-pull-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.repo = os.path.join(self.home, "shop")
        os.makedirs(self.repo)
        patch = mock.patch.dict(os.environ, FIRSTBOAT_HOME=os.path.join(self.home, "fb"), FAKE_BOAT_DIR=self.home,
                                BOAT_BIN=os.path.join(HERE, "fb_fake_boat.py"))
        patch.start()
        self.addCleanup(patch.stop)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=O", "-c", "user.email=o@example.com", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        self.assertEqual(0, cli(BOAT, "allow", "--repo", self.repo, "--words", "yes", "--name", "shop")[0])

    def task(self, slug, *more):
        return cli(TASK, "add", "--task", slug, "--project", "shop", "--kind", "ship", "--ask", "Do it.", "--step", "look",
                   "--done-when", "it works", "--proof", "python3 test.py", *more)

    def wanted(self, slug):
        state = fb_common.load()
        return fb_pull.wanted(state, fb_common.find_task(state, slug))

    def test_off_by_default(self):
        self.assertEqual(0, self.task("one")[0])
        self.assertFalse(self.wanted("one"))
        self.assertNotIn("as_pull_request", fb_common.find_task(fb_common.load(), "one"))
        self.assertNotIn("pull_requests", fb_common.load()["projects"]["shop"])

    def test_on_and_off_for_a_project_by_the_owners_words(self):
        code, out = cli(BOAT, "pull-requests", "--name", "shop", "--to", "on", "--words", "make pull requests for the shop")
        self.assertEqual((0, True), (code, out["pull_requests"]["on"]), out)
        self.assertEqual("make pull requests for the shop", fb_common.load()["projects"]["shop"]["pull_requests"]["words"])
        self.task("one")
        self.assertTrue(self.wanted("one"))
        self.assertEqual(0, cli(BOAT, "allow", "--repo", self.repo, "--words", "again", "--name", "shop")[0])
        self.assertTrue(self.wanted("one"), "allowed again: the switch stays")
        code, out = cli(BOAT, "pull-requests", "--name", "shop", "--to", "off", "--words", "merge here again")
        self.assertEqual((0, False, "merge here again"), (code, out["pull_requests"]["on"], out["pull_requests"]["words"]))
        self.assertFalse(self.wanted("one"))

    def test_for_one_order(self):
        self.task("one", "--pull-request", "on")
        self.task("two")
        self.assertEqual((True, False), (self.wanted("one"), self.wanted("two")))
        cli(BOAT, "pull-requests", "--name", "shop", "--to", "on", "--words", "yes")
        self.task("three", "--pull-request", "off")
        self.assertEqual((True, True, False), (self.wanted("one"), self.wanted("two"), self.wanted("three")))

    def test_refusals_change_nothing(self):
        before = fb_common.load()
        self.assertEqual(2, cli(BOAT, "pull-requests", "--name", "nope", "--to", "on", "--words", "yes")[0])
        self.assertEqual(2, cli(BOAT, "pull-requests", "--name", "shop", "--to", "maybe", "--words", "yes")[0])
        self.assertEqual(2, cli(BOAT, "pull-requests", "--name", "shop", "--to", "on", "--words", " ")[0])
        self.assertEqual(2, self.task("one", "--pull-request", "maybe")[0])
        self.assertEqual(before, fb_common.load())



if __name__ == "__main__":
    unittest.main()
