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
import fb_land  # noqa: E402
import fb_pull  # noqa: E402
import test_fb_boatproof as boatproof  # noqa: E402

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


class PullRequest(boatproof.OnBoat):
    """A project whose origin is on GitHub as far as its address says; the push goes to a local bare repository, gh is the fake."""

    def setUp(self):
        super().setUp()
        self.origin = os.path.join(self.root, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        self.git("push", "-q", self.origin, "main")
        self.git("config", "remote.origin.url", "https://github.com/owner/shop.git")
        self.git("config", "remote.origin.pushurl", self.origin)
        self.gh_dir, self.gh_bin = os.path.join(self.root, "gh"), os.path.join(self.root, "gh-bin")
        os.makedirs(self.gh_bin)
        with open(os.path.join(self.gh_bin, "gh"), "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, os.path.join(HERE, "fb_fake_gh.py")))
        os.chmod(os.path.join(self.gh_bin, "gh"), 0o755)
        os.environ.update(PATH=self.gh_bin + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=self.gh_dir, FAKE_GH_ORIGIN=self.origin,
                          GH_CONFIG_DIR=os.path.join(self.root, "gh-config"))   # the real gh, were it ever reached, has no login here
        fb_pull.switch("shop", "on", "make pull requests")

    def gh_calls(self):
        try:
            with open(os.path.join(self.gh_dir, "calls.jsonl"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except FileNotFoundError:
            return []

    def prs(self):
        try:
            with open(os.path.join(self.gh_dir, "prs.json"), encoding="utf-8") as handle:
                return json.load(handle)
        except FileNotFoundError:
            return []

    def on_origin(self, branch):
        return subprocess.run(["git", "--git-dir", self.origin, "rev-parse", "-q", "--verify", "refs/heads/" + branch],
                              capture_output=True, encoding="utf-8").stdout.strip() or None

    def land_cli(self, slug, on="boat"):
        return self.run_land("land", "--task", slug, "--commit", self.row(slug)["commit"], "--proof", boatproof.PASS, "--words", "yes, open it",
                             "--on", on)

    def new_commit_on_boat(self, slug):
        """The crewmate's fix: a new commit on the branch, on the boat and fetched."""
        self.git("checkout", "-q", "fb/" + slug)
        self.write("fix.txt", "fixed\n")
        tip = self.commit("the fix")
        self.git("checkout", "-q", "main")
        subprocess.run(["git", "-C", self.folder, "pull", "-q", "--ff-only", self.repo, "fb/" + slug], check=True, capture_output=True)
        with fb_common.change() as state:
            fb_common.find_task(state, slug).update(commit=tip, state="reported")
            fb_common.find_boat(state, fb_common.find_task(state, slug)["boat"])["work"]["fetched_head"] = tip
        return tip


class Land(PullRequest):
    def test_land_opens_one_pull_request_and_leaves_the_base_alone(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        code, out = self.land_cli("one")
        self.assertEqual((0, "pull request open"), (code, out["state"]), out)
        self.assertEqual((1, "https://github.com/owner/shop/pull/1", False), (out["pull_request"]["number"], out["pull_request"]["url"],
                                                                                out["pull_request"]["renewed"]))
        self.assertEqual((self.first, self.first, tip), (self.tip(), self.on_origin("main"), self.on_origin("fb/one")))
        self.assertNotIn("push", out)
        task = self.row("one")
        self.assertEqual(("checked", "open", 1, tip), (task["state"], task["pull_request"]["state"], task["pull_request"]["number"],
                                                       task["pull_request"]["commit"]))
        self.assertIn("pull request #1 opened", task["history"][-1])
        self.assertEqual("stopped", fb_common.find_boat(fb_common.load(), task["boat"])["state"], "the boat is stopped while it is open")
        pr = self.prs()[0]
        self.assertEqual(("main", "fb/one", "Do one please"), (pr["base"], pr["head"], pr["title"]))
        self.assertIn("## Checks that passed", pr["body"])
        self.assertIn("- `%s`: passed, exit 0" % boatproof.PASS, pr["body"])
        self.assertIn(tip[:12], pr["body"])
        for word in (self.root, "yes, open it", "Owner", "owner@example.com", os.path.expanduser("~")):
            self.assertNotIn(word, pr["body"] + pr["title"])
        self.assertFalse([call for call in self.gh_calls() if call[:2] == ["pr", "merge"]], "a pull request is never merged here")

    def test_a_fix_renews_the_same_pull_request(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        self.assertEqual(0, self.land_cli("one")[0])
        fb_land.fb_boat.resume_boat(self.row("one")["boat"])
        tip = self.new_commit_on_boat("one")
        self.boat_check("one")
        code, out = self.land_cli("one")
        self.assertEqual((0, 1, True), (code, out["pull_request"]["number"], out["pull_request"]["renewed"]), out)
        self.assertEqual(tip, self.on_origin("fb/one"))
        self.assertEqual(1, len(self.prs()), "never opened twice")
        self.assertEqual(1, sum(call[:2] == ["pr", "create"] for call in self.gh_calls()))
        self.assertIn("renewed by the push", self.row("one")["history"][-1])

    def test_the_laptop_way_opens_one_too(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        code, out = self.land_cli("one", on="laptop")
        self.assertEqual((0, "pull request open", tip), (code, out["state"], self.on_origin("fb/one")), out)
        self.assertEqual(self.first, self.tip())

    def test_the_same_needs_as_today(self):
        """No proof, another command, an old yes: refused, nothing pushed, no gh call that changes anything."""
        tip = self.boat_task("one", {"b.txt": "b\n"})
        with self.unchanged("one"):
            self.refused(self.boat_land, "one")
        self.boat_check("one")
        with self.unchanged("one"):
            self.refused(self.boat_land, "one", 'python3 -c "print(2)"')
            self.refused(self.boat_land, "one", commit=self.first)
        self.assertEqual((None, []), (self.on_origin("fb/one"), [call for call in self.gh_calls() if call[:2] == ["pr", "create"]]))
        self.assertEqual("pull request open", self.boat_land("one")["state"])
        self.assertEqual(tip, self.on_origin("fb/one"))


class Refusals(PullRequest):
    """Each one: a plain sentence, and nothing changed: no push, no pull request, the task as it was."""

    def setUp(self):
        super().setUp()
        self.tip_one = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")

    def assert_refused(self, words, environment=None):
        with self.unchanged("one"):
            error = self.refused(fb_land.land_on_boat, "one", [boatproof.PASS], "yes", self.tip_one, environment=environment)
        self.assertEqual(fb_common.REFUSED, error.code)
        self.assertIn(words, str(error))
        self.assertIn("nothing", str(error))
        self.assertEqual((None, self.first), (self.on_origin("fb/one"), self.tip()))
        self.assertEqual([], self.prs())
        return error

    def test_gh_is_missing(self):
        only_git = os.path.join(self.root, "only-git")
        os.makedirs(only_git)
        os.symlink(shutil.which("git"), os.path.join(only_git, "git"))
        self.assert_refused("gh is not installed", dict(os.environ, PATH=only_git))

    def test_gh_is_not_logged_in(self):
        os.makedirs(self.gh_dir, exist_ok=True)
        open(os.path.join(self.gh_dir, "logged-out"), "w").close()
        error = self.assert_refused("gh is not logged in")
        self.assertNotIn("someone", str(error))

    def test_no_origin(self):
        self.git("remote", "remove", "origin")
        self.assert_refused("no remote named origin")

    def test_an_origin_that_is_not_on_github(self):
        self.git("config", "remote.origin.url", "https://gitlab.com/owner/shop.git")
        self.assert_refused("not on GitHub")

    def test_the_push_is_refused(self):
        """A branch of that name on origin that is not below the task's commit: git refuses, never a force push."""
        self.git("checkout", "-q", "-b", "other", self.first)
        self.write("c.txt", "someone else\n")
        other = self.commit("other work")
        self.git("checkout", "-q", "main")
        self.git("push", "-q", self.origin, "other:refs/heads/fb/one")
        with self.unchanged("one"):
            error = self.refused(fb_land.land_on_boat, "one", [boatproof.PASS], "yes", self.tip_one)
        self.assertIn("the push of fb/one to origin was refused", str(error))
        self.assertEqual((other, []), (self.on_origin("fb/one"), self.prs()))

    def test_the_night_boat_never_opens_one(self):
        with fb_common.change() as state:
            state["night"] = {"status": "on", "since": "now", "date": "today"}
        self.assert_refused("night boat")
        code, out = self.land_cli("one")
        self.assertEqual(3, code)
        self.assertIn("night boat", out["error"])

    def test_option_off_merges_as_before(self):
        fb_pull.switch("shop", "off", "merge it here")
        out = self.boat_land("one")
        self.assertEqual(("landed", self.tip_one, None), (out["state"], self.tip(), self.on_origin("fb/one")))
        self.assertEqual([], self.gh_calls())


class Look(PullRequest):
    """From checked to an open pull request to landed, with the fake gh; closed, red checks and comments."""

    def setUp(self):
        super().setUp()
        self.tip_one = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        self.assertEqual(0, self.land_cli("one")[0])

    def github(self, **extra):
        """What happened on GitHub meanwhile."""
        rows = self.prs()
        rows[0]["extra"].update(extra)
        with open(os.path.join(self.gh_dir, "prs.json"), "w", encoding="utf-8") as handle:
            json.dump(rows, handle)

    def look(self):
        code, out = self.run_land("look")
        self.assertEqual(0, code, out)
        return out

    def test_the_board_shows_it_open_with_its_number_and_link(self):
        import fb_task
        board = "\n".join(fb_task.board_lines(fb_common.load(), 0))
        self.assertIn("PR #1  one  pull request open, the owner merges it on GitHub: https://github.com/owner/shop/pull/1", board)
        self.assertNotIn("land?", board)
        lines, about, _ = fb_task.right_now(fb_common.load(), 0)
        self.assertIn("one: pull request #1 is open, merge it on GitHub", "\n".join(lines))
        self.assertNotEqual("yes", about)

    def test_with_laptop_tasks_on_the_board_the_row_has_its_place(self):
        import fb_task
        with mock.patch.object(fb_task, "laptop_projects", return_value=["shop"]), \
                mock.patch.object(fb_task, "laptop_rows", return_value=[{"error": "x"}]), \
                mock.patch.object(fb_task, "laptop_decisions", return_value=[]):
            board = fb_task.board_lines(fb_common.load(), 0)
        line = next(line for line in board if "PR #1" in line).split()
        self.assertEqual(["PR", "#1", "one", self.row("one")["boat"]], line[:4], board)

    def test_open_then_merged_lands_the_task_and_its_boat_goes(self):
        out = self.look()
        self.assertEqual(("open", "#1 open, waits for the owner's merge on GitHub"), (out["pull_requests"][0]["seen"], out["pull_requests"][0]["line"]))
        self.assertEqual("checked", self.row("one")["state"])
        self.github(state="MERGED")
        out = self.look()
        row = out["pull_requests"][0]
        self.assertEqual(("merged", "#1 merged on GitHub: one is landed"), (row["seen"], row["line"]))
        self.assertIn("pull --ff-only origin main", row["pull"])
        task = self.row("one")
        self.assertEqual(("landed", "merged"), (task["state"], task["pull_request"]["state"]))
        self.assertTrue(any("pull request #1 merged on GitHub" in line for line in task["history"]), task["history"])
        self.assertIn(task["boat"], [boat["name"] for boat in fb_common.load()["boats"] if boat["state"] in ("deleted", "gone")])
        self.assertEqual(self.first, self.tip(), "the laptop's base moves only when the owner pulls")
        self.assertEqual([], self.look()["pull_requests"], "a landed one is not looked at again")

    def test_closed_without_a_merge_asks_the_owner_once(self):
        self.github(state="CLOSED")
        row = self.look()["pull_requests"][0]
        self.assertEqual("closed", row["seen"])
        decisions = fb_common.load()["decisions"]
        self.assertEqual(([row["decision"]], "one", "open"), ([item["id"] for item in decisions], decisions[0]["task"], decisions[0]["state"]))
        self.assertIn("closed on GitHub without a merge", decisions[0]["question"])
        self.assertEqual("checked", self.row("one")["state"])
        self.assertEqual([], self.look()["pull_requests"])
        self.assertEqual(1, len(fb_common.load()["decisions"]))

    def test_merged_at_another_commit_is_not_landed(self):
        self.github(state="MERGED", headRefOid="f" * 40)
        row = self.look()["pull_requests"][0]
        self.assertIn("the owner is asked", row["line"])
        self.assertEqual("checked", self.row("one")["state"])

    def test_red_checks_and_comments_in_one_line(self):
        self.github(statusCheckRollup=[{"name": "test", "conclusion": "FAILURE"}, {"name": "lint", "conclusion": "SUCCESS"}],
                    comments=[{"body": "a"}, {"body": "b"}], reviewDecision="CHANGES_REQUESTED")
        row = self.look()["pull_requests"][0]
        self.assertEqual("#1 open: checks red: test; changes requested; 2 comments", row["line"])
        self.assertIn("fb_crew.py tell", row["hint"])
        self.assertEqual(("checked", "open"), (self.row("one")["state"], self.row("one")["pull_request"]["state"]))

    def test_gh_that_cannot_say_changes_nothing(self):
        with open(os.path.join(self.gh_dir, "prs.json"), "w", encoding="utf-8") as handle:
            handle.write("[]")
        with self.unchanged("one"):
            row = self.look()["pull_requests"][0]
        self.assertEqual("unknown", row["seen"])

    def test_one_task_from_checked_to_landed(self):
        """Done when: with the option on, one task goes from checked to an open pull request to landed with the fake gh."""
        self.assertEqual(("checked", "open"), (self.row("one")["state"], self.row("one")["pull_request"]["state"]))
        self.assertEqual(self.tip_one, self.on_origin("fb/one"))
        self.github(state="MERGED")
        self.look()
        self.assertEqual("landed", self.row("one")["state"])


class WaitsOnPull(Look):
    """A task that waits on one merged on GitHub starts from the local base: it waits until the owner's pull brought that merge."""

    def setUp(self):
        super().setUp()
        with fb_common.change() as state:
            state["tasks"].append({"slug": "two", "kind": "ship", "project": "shop", "state": "waiting", "ask": "after one", "waits_on": ["one"],
                                   "boat": None, "commit": None, "history": []})

    def merged_on_github(self, way):
        """GitHub's merge, as a commit on a side branch: what the owner's pull would bring. Returns it."""
        self.git("checkout", "-q", "-b", "github", "main")
        if way == "merge":
            self.git("merge", "-q", "--no-ff", "--no-edit", "fb/one")
        elif way == "squash":
            self.git("merge", "-q", "--squash", "fb/one")
            self.git("commit", "-q", "-m", "one (#1)")
        else:
            self.git("cherry-pick", self.tip_one)
        merged = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        return merged

    def plan(self):
        import fb_task
        return fb_task.plan(fb_common.load())

    def check_way(self, way):
        merged = self.merged_on_github(way)
        self.github(state="MERGED", mergeCommit={"oid": merged})
        self.look()
        self.assertEqual(("landed", merged), (self.row("one")["state"], self.row("one")["pull_request"]["merge_commit"]))
        found = self.plan()
        self.assertEqual([], found["next"])
        why = found["waiting"][0]["why"]
        self.assertEqual('waits for your pull of shop: git -C "%s" pull --ff-only origin main' % self.repo, why)
        import fb_task
        self.assertIn(why, "\n".join(fb_task.board_lines(fb_common.load(), 0)))
        with self.assertRaises(fb_common.FirstboatError):
            fb_land.fb_boat._check_task(fb_common.load(), "two")
        self.git("merge", "-q", "--ff-only", merged)   # the owner's pull
        found = self.plan()
        self.assertEqual((["two"], []), (found["next"], found["waiting"]))

    def test_a_merge_commit(self):
        self.check_way("merge")

    def test_a_squash_merge(self):
        self.check_way("squash")

    def test_a_rebase_merge(self):
        self.check_way("rebase")


if __name__ == "__main__":
    unittest.main()
