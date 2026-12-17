#!/usr/bin/env python3
"""Tests of a Codex as a crewmate (fb_copilot.py task --agent codex and what the board, the one watch, the laptop watcher, the
night and /ahoy make of it), against fb_fake_codex.py: python test_fb_codex_crew.py (exit 0 or 1). No real Codex, no boat and no
login. The setup is that of test_fb_copilot_crew.py."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_copilot  # noqa: E402
from test_fb_copilot_crew import SECRET, Case as CopilotCase  # noqa: E402

FAKE = os.path.join(HERE, "fb_fake_codex.py")


class Case(CopilotCase):
    def setUp(self):
        super().setUp()
        self.codex = os.path.join(self.root, "fake-codex")
        os.makedirs(self.codex)
        self.env.update(FB_CODEX_BIN=FAKE, FAKE_CODEX_DIR=self.codex)

    def stop_all(self):
        super().stop_all()
        for pid in [one["pid"] for one in self.codex_log() if one["event"] == "start"]:
            fb_copilot.kill_tree(pid)

    def codex_task(self, slug, kind, ask, *more, code=0):
        return self.task(slug, kind, ask, "--agent", "codex", *more, code=code)

    def codex_log(self):
        try:
            with open(os.path.join(self.codex, "codex.log"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except FileNotFoundError:
            return []

    def line_of(self, slug):
        return [one for one in self.board().splitlines() if slug in one][0]

    def night(self, status):
        code = ("import fb_common\nwith fb_common.change() as state:\n"
                "    state['night'] = {'status': %r, 'since': '2026-12-17 22:00:00', 'date': '2026-12-17', 'number': 1}\n" % status)
        subprocess.run([sys.executable, "-c", code], cwd=HERE, env=self.env, check=True, stdin=subprocess.DEVNULL)

    def asleep(self, name):
        setup = fb_copilot.read_json(os.path.join(self.home, "copilot", name, "setup.json"))
        for pid in (setup["copilot_pid"], setup["daemon_pid"]):
            fb_copilot.kill_tree(pid)


class Give(Case):
    def test_a_scout_gets_its_brief_a_codex_row_and_codexs_default_model(self):
        notes = self.notes()
        record = self.codex_task("specs", "scout", "Read the specs.\nsay reading", "--write", notes)
        self.assertEqual((record["place"], record["crewmate"], record["model"]), ("laptop: codex specs", "codex specs", "codex default"))
        row = self.crew()["specs"]
        self.assertEqual((row["crewmate"], row["state"]), ("codex specs", "working"))
        with open(record["brief"], encoding="utf-8") as handle:
            brief = handle.read()
        self.assertIn("For: Codex (its default model), from the first mate", brief)
        self.assertIn("Never push", brief)
        self.assertEqual(self.wait("specs")[0], 10)
        for part in ("laptop: codex specs", "Codex done, codex default"):
            self.assertIn(part, self.line_of("specs"))
        self.assertEqual(self.fake_log(), [], "no Copilot was started")

    def test_a_ship_writes_only_its_worktree_and_may_commit_there(self):
        record = self.codex_task("fix", "ship", "Fix it.\nrun git commit -m fix\nrun git push", "--model", "gpt-6.3-astra")
        self.assertEqual((record["model"], record["branch"]), ("gpt-6.3-astra", "fc/fix"))
        for _ in range(5):
            if self.wait("fix")[0] == 10:
                break
        settings = [one for one in self.codex_log() if one["event"] == "thread"][0]["params"]
        self.assertEqual(settings["config"]["sandbox_workspace_write"]["writable_roots"], [os.path.join(self.root, "proj-fc-fix")])
        decisions = [(one["command"], one["decision"]) for one in self.codex_log() if one["event"] == "approval"]
        self.assertEqual(decisions, [("git commit -m fix", "accept"), ("git push", "decline")])

    def test_the_laptop_watcher_leaves_a_codex_row_to_fb_watch(self):
        self.codex_task("quiet", "scout", "say hi")
        import fc_watch
        rows, watched = fc_watch.read_watched(self.repo, os.path.join(self.repo, ".firstclaude"))
        self.assertIn("quiet", [row["task"] for row in rows])
        self.assertNotIn("quiet", [row["task"] for row in watched])


class Talk(Case):
    def test_a_question_wakes_the_one_watch_and_the_scout_ends_in_a_report(self):
        notes = self.notes()
        self.codex_task("asker", "scout", "ask Which currency? | EUR, USD\nwrite %s/summary.md %s quoted" % (notes, SECRET),
                        "--write", notes, "--promise", "summary.md")
        code, line, out = self.watch()
        self.assertEqual((code, line["event"], line["copilots"], line["boats"]), (11, "question", ["codex asker"], []), out)
        self.assertEqual(line["evidence"]["codex asker"]["fields"][0]["choices"], ["EUR", "USD"])
        self.assertIn("Codex question open", self.line_of("asker"))
        self.assertEqual(self.cli("answer", "asker", "EUR")[0], 0)
        code, line, out = self.watch()
        self.assertEqual((code, line["event"], line["copilots"]), (10, "report", ["codex asker"]), out)
        self.assertTrue(line["evidence"]["codex asker"]["complete"])
        code, report, out = self.cli("report", "asker")
        self.assertEqual(code, 0, out)
        with open(report["report"], encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("Crewmate: codex asker (codex default)", text)
        self.assertIn("nothing of Codex's text", text)
        for where in (text, out, json.dumps(line)):
            self.assertNotIn(SECRET, where)


class Night(Case):
    def test_the_night_names_them_and_ahoy_wakes_the_old_conversation(self):
        notes = self.notes()
        self.codex_task("sleeper", "scout", "say first part", "--write", notes)
        self.task("cop", "scout", "say hi")
        self.assertEqual(self.wait("sleeper")[0], 10)
        code = "import json, fb_copilot\nprint(json.dumps(fb_copilot.night_part(save=True)))"
        done = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=self.env, capture_output=True, encoding="utf-8", check=True)
        rows, words = json.loads(done.stdout.splitlines()[-1])
        self.assertIn("Copilot and Codex tasks on the laptop", words)
        self.assertIn("sleeper (codex sleeper, codex default)", words)
        self.night("on")
        code, record, out = self.cli("tell", "sleeper", "x")
        self.assertEqual(code, 3, out)
        self.asleep("sleeper")
        self.night("taken")
        code, record, out = self.cli("ahoy")
        self.assertEqual(code, 0, out)
        how = {one["task"]: one for one in record["copilots"]}
        self.assertEqual((how["sleeper"]["how"], how["sleeper"]["crewmate"]), ("woken", "codex sleeper"))
        self.assertIn("sleeper (codex sleeper, codex default): woken with its old conversation", record["say"])
        log = self.codex_log()
        thread = [one["thread"] for one in log if one["event"] == "thread"]
        self.assertEqual([one["thread"] for one in log if one["event"] == "resume"], thread, "its old conversation, no new one")
        self.assertTrue([one for one in log if one["event"] == "prompt"][-1]["text"].startswith(fb_copilot.GO_ON))

    def test_the_night_boat_never_gets_codex(self):
        import fb_night
        box = tempfile.mkdtemp(dir=self.root)
        fb_night.stage_scripts(box)
        self.assertEqual([name for name in os.listdir(os.path.join(box, "skill", "scripts")) if "codex" in name or "copilot" in name], [])


if __name__ == "__main__":
    unittest.main()
