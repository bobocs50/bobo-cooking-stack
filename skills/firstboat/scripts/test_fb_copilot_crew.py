#!/usr/bin/env python3
"""Tests of a Copilot as a crewmate (fb_copilot.py task and what the board, the watcher, the night and /ahoy make of it), against
fb_fake_copilot.py: python test_fb_copilot_crew.py (exit 0 or 1). No real Copilot, no boat and no login: FB_COPILOT_BIN names the
fake, FIRSTBOAT_HOME and CLAUDE_CONFIG_DIR are the test's own."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_copilot  # noqa: E402
import fc_crew_fixture  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_copilot.py")
FAKE = os.path.join(HERE, "fb_fake_copilot.py")
SECRET = "INTERNAL-PDF-7731"     # stands for document content


def git(folder, *argv):
    subprocess.run(["git", "-C", folder] + list(argv), check=True, capture_output=True, stdin=subprocess.DEVNULL)


class Case(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fb-copilot-crew-"))
        self.home, self.fake = os.path.join(self.root, "fb"), os.path.join(self.root, "fake")
        self.repo = os.path.join(self.root, "proj")
        os.makedirs(self.fake)
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "user.name", "t")
        with open(os.path.join(self.repo, "README"), "w", encoding="utf-8") as handle:
            handle.write("demo\n")
        git(self.repo, "add", "README")
        git(self.repo, "commit", "-q", "-m", "one")
        os.makedirs(os.path.join(self.repo, ".firstclaude", "briefs"))
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a", encoding="utf-8") as handle:
            handle.write(".firstclaude/\n")
        with open(os.path.join(self.repo, ".firstclaude", "crew.md"), "w", encoding="utf-8") as handle:
            handle.write(fc_crew_fixture.full_crew(task_rows=[]))
        self.env = dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_COPILOT_DIR=self.fake, FB_COPILOT_BIN=FAKE, FB_COPILOT_READY="30",
                        CLAUDE_CONFIG_DIR=os.path.join(self.root, "config"), FAKE_BOAT_DIR=self.root)
        self.names = []
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(self.stop_all)
        self.allow()

    def allow(self):
        """demo is an allowed project at self.repo (boat tasks may wait on its laptop tasks)."""
        os.makedirs(self.home, exist_ok=True)
        code = ("import fb_common\nwith fb_common.change() as state:\n"
                "    state['projects']['demo'] = {'path': %r, 'allowed': 'x', 'words': 'yes'}\n" % self.repo)
        subprocess.run([sys.executable, "-c", code], cwd=HERE, env=self.env, check=True, stdin=subprocess.DEVNULL)

    def stop_all(self):
        for name in self.names:
            self.cli("stop", name)
        for pid in [one["pid"] for one in self.fake_log() if one["event"] in ("start", "child")]:
            fb_copilot.kill_tree(pid)

    def call(self, *argv, script=SCRIPT, timeout=90, cwd=None):
        done = subprocess.run([sys.executable, script] + list(argv), env=self.env, capture_output=True, encoding="utf-8",
                              timeout=timeout, stdin=subprocess.DEVNULL, cwd=cwd or self.repo)
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        try:
            record = json.loads(lines[-1]) if lines else {}
        except ValueError:
            record = {}
        return done.returncode, record, done.stdout + done.stderr

    def cli(self, *argv, **options):
        return self.call(*argv, **options)

    def tool(self, name, *argv):
        return self.call(*argv, script=os.path.join(HERE, name))

    def worktree(self, slug):
        path = os.path.join(self.root, "proj-fc-" + slug)
        git(self.repo, "worktree", "add", "-q", path, "-b", "fc/" + slug, "main")
        return path

    def task(self, slug, kind, ask, *more, code=0):
        self.names.append(slug)
        where = ("--worktree", self.worktree(slug)) if kind == "ship" else ("--folder", self.notes())
        result = self.cli("task", "--repo", self.repo, "--slug", slug, "--kind", kind, "--ask", ask, "--step", "do the work",
                          "--done-when", "the file is there", *(where + more))
        self.assertEqual(result[0], code, result[2])
        return result[1]

    def notes(self):
        path = os.path.join(self.root, "notes")
        os.makedirs(path, exist_ok=True)
        return path

    def wait(self, *names, minutes="0.5"):
        return self.cli("wait", *names, "--minutes", minutes)

    def crew(self):
        import fc_task
        return {row["task"]: row for row in fc_task.list_all(self.repo)["tasks"]}

    def board(self):
        done = subprocess.run([sys.executable, os.path.join(HERE, "fb_task.py"), "board"], env=self.env, capture_output=True,
                              encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL, cwd=self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def fake_log(self):
        try:
            with open(os.path.join(self.fake, "copilot.log"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except FileNotFoundError:
            return []


class Give(Case):
    def test_a_ship_gets_a_brief_a_crew_row_its_worktree_and_sonnet(self):
        record = self.task("fix", "ship", "Fix the date.\nsay working on it", "--promise", "fix.txt")
        self.assertEqual((record["place"], record["crewmate"], record["branch"], record["model"]),
                         ("laptop: copilot fix", "copilot fix", "fc/fix", "sonnet"))
        row = self.crew()["fix"]
        self.assertEqual((row["kind"], row["crewmate"], row["state"], row["branch"]), ("ship", "copilot fix", "working", "fc/fix"))
        with open(record["brief"], encoding="utf-8") as handle:
            brief = handle.read()
        worktree = os.path.join(self.root, "proj-fc-fix")
        for part in ("Fix the date.", "1. do the work", "the file is there", "Your branch: fc/fix", "You may write: " + worktree,
                     "- " + os.path.join(worktree, "fix.txt"), "never push", "STATUS:"):
            self.assertIn(part, brief)
        argv = [one for one in self.fake_log() if one["event"] == "start"][0]["argv"]
        self.assertIn("--model=claude-sonnet-5.5", argv)
        prompt = [one for one in self.fake_log() if one["event"] == "prompt"][0]
        self.assertIn("Fix the date.", prompt["text"], "Copilot gets the brief")
        self.assertEqual(self.wait("fix")[0], 10)

    def test_a_scout_runs_on_opus_and_the_board_shows_it_with_its_state(self):
        record = self.task("specs", "scout", "Read the specs.\nsay reading", "--write", self.notes())
        self.assertEqual(record["model"], "opus")
        self.assertEqual(self.crew()["specs"]["worktree"], "-")
        self.assertEqual(self.wait("specs")[0], 10)
        board = self.board()
        line = [one for one in board.splitlines() if "specs" in one][0]
        for part in ("laptop: copilot specs", "working", "Copilot done, opus"):
            self.assertIn(part, line)

    def test_refused_before_anything_starts(self):
        wt = self.worktree("bad")
        base = ["task", "--repo", self.repo, "--kind", "ship", "--ask", "x", "--step", "s", "--done-when", "d"]
        cases = [(["--slug", "bad", "--worktree", wt, "--model", "fable"], 3),           # only sonnet or opus
                 (["--slug", "bad", "--worktree", wt, "--model", "auto"], 3),
                 (["--slug", "bad", "--folder", self.notes()], 2),                     # a ship needs its worktree
                 (["--slug", "bad", "--worktree", self.repo], 3),                       # never the main checkout
                 (["--slug", "bad", "--worktree", wt, "--promise", os.path.join(self.root, "elsewhere.txt")], 2)]
        for more, code in cases:
            result = self.cli(*(base + more))
            self.assertEqual(result[0], code, (more, result[2]))
        self.assertNotIn("bad", self.crew())
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".firstclaude", "briefs", "bad.md")))
        self.assertEqual([one for one in self.fake_log() if one["event"] == "start"], [])
        self.task("twice", "scout", "say hi")
        self.task("twice", "scout", "say hi", code=3)
        os.remove(os.path.join(self.repo, ".firstclaude", "crew.md"))
        self.task("nocrew", "scout", "say hi", code=2)

    def test_other_tasks_wait_on_it(self):
        self.task("first", "scout", "say hi")
        code, record, out = self.tool("fb_task.py", "add", "--task", "after", "--project", "demo", "--kind", "ship", "--ask", "x",
                                      "--step", "s", "--done-when", "d", "--proof", "true", "--waits-on", "laptop:first")
        self.assertEqual(code, 0, out)
        plan = self.tool("fb_task.py", "next")[1]
        self.assertEqual(plan["waiting"], [{"task": "after", "on": ["laptop:first"]}])
        import fc_task
        fc_task.state(self.repo, "first", "reported", "report checked", None, None, None, None, None, fc_task.now(None))
        self.assertEqual(self.tool("fb_task.py", "next")[1]["next"], ["after"], "a scout's reported row lets it start")

    def test_the_laptop_watcher_leaves_a_copilot_row_to_fb_watch(self):
        self.task("quiet", "scout", "say hi")
        import fc_watch
        rows, watched = fc_watch.read_watched(self.repo, os.path.join(self.repo, ".firstclaude"))
        self.assertIn("quiet", [row["task"] for row in rows])
        self.assertNotIn("quiet", [row["task"] for row in watched])


if __name__ == "__main__":
    unittest.main()
