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
EXIT_STALLED = 14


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
        with open(os.path.join(self.repo, ".firstclaude", "decisions.md"), "w", encoding="utf-8") as handle:
            handle.write("# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n")
        # no boat program on the PATH: a crew of Copilots alone needs none
        path = os.pathsep.join(one for one in os.environ.get("PATH", "").split(os.pathsep) if not os.path.exists(os.path.join(one, "boat")))
        self.env = dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_COPILOT_DIR=self.fake, FB_COPILOT_BIN=FAKE, FB_COPILOT_READY="30",
                        CLAUDE_CONFIG_DIR=os.path.join(self.root, "config"), FAKE_BOAT_DIR=self.root, PATH=path, BOAT_BIN="")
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

    def watch(self, *more):
        """fb_watch.py, the one watch over boats and Copilots: its exit code and its line."""
        return self.call("--interval", "1", "--max-minutes", "0.5", *more, script=os.path.join(HERE, "fb_watch.py"), timeout=120)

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

    def test_the_standing_text_ends_the_brief(self):
        os.makedirs(os.path.join(self.repo, ".firstclaude"), exist_ok=True)
        with open(os.path.join(self.repo, ".firstclaude", "brief-include.md"), "w", encoding="utf-8") as handle:
            handle.write("Write in German.\n")
        record = self.task("fix", "ship", "Fix the date.\nsay working on it")
        with open(record["brief"], encoding="utf-8") as handle:
            self.assertTrue(handle.read().endswith("conflicts.\nWrite in German.\n"))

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



class Talk(Case):
    def test_a_question_wakes_the_one_watch_and_the_answer_goes_into_the_same_conversation(self):
        self.task("asker", "scout", "ask Which currency? | EUR, USD\nsay counted")
        code, line, out = self.watch()
        self.assertEqual((code, line["event"], line["copilots"], line["boats"]), (11, "question", ["copilot asker"], []), out)
        evidence = line["evidence"]["copilot asker"]
        self.assertEqual((evidence["question"], evidence["fields"][0]["choices"]), ("Which currency?", ["EUR", "USD"]))
        self.assertIn("Copilot question open", self.board())
        code, record, out = self.cli("answer", "asker", "EUR")
        self.assertEqual((code, record["answered"]), (0, "accept"), out)
        code, line, out = self.watch()
        self.assertEqual((code, line["event"], line["copilots"]), (10, "report", ["copilot asker"]), out)
        self.assertEqual([one["result"] for one in self.fake_log() if one["event"] == "elicitation"],
                         [{"action": "accept", "content": {"answer": "EUR"}}])
        self.assertEqual(self.watch()[0], 18, "told once; then nothing works")

    def test_a_question_for_the_owner_outlives_the_copilot_and_its_answer_wakes_the_old_conversation(self):
        self.task("held", "scout", "ask Which year? | 2025, 2026")
        self.assertEqual(self.watch()[0], 11)
        code, _, out = self.tool("fc_decisions.py", "add", "--repo", self.repo, "--question", "Which year should the scout count?",
                                 "--task", "held")
        self.assertEqual(code, 0, out)
        self.assertIn("Which year should the scout count?", self.board())
        setup = fb_copilot.read_json(os.path.join(self.home, "copilot", "held", "setup.json"))
        for pid in (setup["copilot_pid"], setup["daemon_pid"]):       # the laptop slept: both are gone
            fb_copilot.kill_tree(pid)
        code, line, out = self.watch()
        self.assertEqual((code, line["event"], line["copilots"]), (12, "gone", ["copilot held"]), out)
        self.assertIn("Copilot paused", self.board())
        code, record, out = self.cli("answer", "held", "2026")
        self.assertEqual((code, record["answered"], record["woken"]), (0, "as a message", True), out)
        log = self.fake_log()
        self.assertEqual([one["session"] for one in log if one["event"] == "load"], [one["session"] for one in log if one["event"] == "new"])
        self.assertIn("The answer to your question from before: 2026", [one["text"] for one in log if one["event"] == "prompt"][-1])
        self.assertEqual(self.watch()[0], 10)

    def test_refused_died_and_stalled_wake_it_too(self):
        self.task("nosy", "scout", "read %s/secret.txt" % self.root)
        code, line, out = self.watch()
        self.assertEqual((code, line["event"], line["copilots"]), (22, "refused", ["copilot nosy"]), out)
        self.task("sleepy", "scout", "sleep 6")
        seen = []
        for _ in range(4):
            code, line, out = self.watch("--stall", "0.03")
            seen += [(line["event"], tuple(line.get("copilots", [])))] + [(one["event"], tuple(one.get("copilots", []))) for one in line.get("other", [])]
            if ("stalled", ("copilot sleepy",)) in seen:
                break
        self.assertIn(("stalled", ("copilot sleepy",)), seen)
        self.task("slow", "scout", "sleep 6")
        code, record, out = self.cli("wait", "slow", "--minutes", "0.3", "--stall", "0.02")
        self.assertEqual((code, record["event"]), (EXIT_STALLED, "stalled"), out)
        self.task("mortal", "scout", "die 3")
        events = []
        for _ in range(4):
            code, line, out = self.watch("--stall", "5")
            events += [(line["event"], tuple(line.get("copilots", [])))] + [(one["event"], tuple(one.get("copilots", []))) for one in line.get("other", [])]
            if ("gone", ("copilot mortal",)) in events:
                break
        self.assertIn(("gone", ("copilot mortal",)), events)

    def test_a_watch_over_copilots_alone_needs_no_boat_program(self):
        self.task("alone", "scout", "say hi")
        code, line, out = self.watch()
        self.assertEqual((code, line["event"]), (10, "report"), out)
        self.assertEqual(self.watch()[0], 18)


class End(Case):
    def test_a_scout_ends_in_a_report_of_states_counts_and_file_names_checked_by_the_script(self):
        notes = self.notes()
        self.task("reader", "scout", "write %s/summary.md %s quoted\nsay read it all" % (notes, SECRET), "--write", notes,
                  "--promise", "summary.md", "--promise", "table.csv")
        code, record, out = self.wait("reader")
        self.assertEqual((code, record["event"]), (10, "done"), out)
        self.assertEqual(([one["file"] for one in record["files"]], record["missing"], record["complete"]),
                         ([os.path.join(notes, "summary.md")], [os.path.join(notes, "table.csv")], False), "the script looks, not Copilot")
        code, report, out = self.cli("report", "reader")
        self.assertEqual(code, 0, out)
        self.assertEqual(report["report"], os.path.join(self.repo, ".firstclaude", "reports", "reader.md"))
        with open(report["report"], encoding="utf-8") as handle:
            text = handle.read()
        for part in ("Crewmate: copilot reader (opus)", "ended: done", "prompts 1", os.path.join(notes, "summary.md"),
                     os.path.join(notes, "table.csv")):
            self.assertIn(part, text)
        for where in (text, out):
            self.assertNotIn(SECRET, where)
            self.assertNotIn("STATUS", where)

    def test_a_ship_commits_on_its_branch_and_waits_for_the_first_mates_check(self):
        open(os.path.join(self.fake, "exec"), "w").close()
        worktree = os.path.join(self.root, "proj-fc-fixer")
        steps = ["write %s/fix.txt fixed" % worktree, "run git add fix.txt", "run git commit -q -m fix"]
        self.task("fixer", "ship", "\n".join(steps), "--promise", "fix.txt")
        code, record, out = self.wait("fixer")
        self.assertEqual((code, record["event"], record["commits"], record["uncommitted"], record["complete"]), (10, "done", 1, 0, True), out)
        self.assertEqual([one["code"] for one in self.fake_log() if one["event"] == "ran"], [0, 0])
        code, report, out = self.cli("report", "fixer")
        self.assertEqual((code, report["commits"], "report" in report), (0, 1, False), out)
        done = subprocess.run(["git", "-C", self.repo, "log", "--oneline", "main..fc/fixer"], capture_output=True, encoding="utf-8")
        self.assertEqual(len(done.stdout.splitlines()), 1, "the commit is on its branch, main is not moved")
        self.assertEqual(self.crew()["fixer"]["state"], "working", "reported only after firstboat's proof, as every laptop ship")
        self.assertIn("never push", [one["text"] for one in self.fake_log() if one["event"] == "prompt"][0])


class Night(Case):
    def night(self, status):
        code = ("import fb_common\nwith fb_common.change() as state:\n"
                "    state['night'] = {'status': %r, 'since': '2026-12-17 22:00:00', 'date': '2026-12-17', 'number': 1}\n" % status)
        subprocess.run([sys.executable, "-c", code], cwd=HERE, env=self.env, check=True, stdin=subprocess.DEVNULL)

    def setup_of(self, name):
        return fb_copilot.read_json(os.path.join(self.home, "copilot", name, "setup.json"))

    def asleep(self, name):
        """The laptop slept or was off: the Copilot and its background process are gone."""
        setup = self.setup_of(name)
        for pid in (setup["copilot_pid"], setup["daemon_pid"]):
            fb_copilot.kill_tree(pid)

    def test_night_boat_names_them_they_work_on_what_they_tell_waits_and_ahoy_wakes_each(self):
        self.task("onward", "scout", "sleep 2\nsay counted")
        self.task("asking", "scout", "ask Which year? | 2025, 2026")
        self.task("sleeper", "scout", "say first part", "--model", "sonnet")
        self.task("lost", "scout", "say begun", "--write", self.notes(), "--promise", "out.md")
        self.assertEqual(self.wait("sleeper")[0], 10)
        self.assertEqual(self.wait("lost")[0], 10)
        code = "import json, fb_copilot\nprint(json.dumps(fb_copilot.night_part(save=True)))"
        done = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=self.env, capture_output=True, encoding="utf-8", check=True)
        rows, words = json.loads(done.stdout.splitlines()[-1])
        self.assertEqual(sorted(row["task"] for row in rows), ["asking", "lost", "onward", "sleeper"])
        self.assertIn("onward (copilot onward, opus)", words)
        self.assertIn("They go on only while the laptop is on and awake", words, "one plain line")
        self.assertIn("since", self.setup_of("asking")["night"], "its state is saved")
        status = self.tool("fb_night.py", "status")[1]
        self.assertEqual(status["copilot_note"], words)
        self.assertNotIn("stops_with_laptop", status, "a Copilot is not among the laptop tasks that stop")

        self.night("on")
        for argv in (("tell", "onward", "x"), ("answer", "asking", "2026"), ("wait", "--minutes", "0.1"), ("ahoy",)):
            code, record, out = self.cli(*argv)
            self.assertEqual(code, 3, (argv, out))
            self.assertIn("night boat", record["error"])
        self.assertEqual(self.watch()[0], 3, "the laptop's watch ends with the night")
        deadline = time.time() + 20
        while "Copilot done" not in [line for line in self.board().splitlines() if "onward" in line][0] and time.time() < deadline:
            time.sleep(0.3)
        self.assertIn("Copilot done", [line for line in self.board().splitlines() if "onward" in line][0], "it works on at night")
        self.assertIn("Copilot question open", [line for line in self.board().splitlines() if "asking" in line][0])
        self.asleep("sleeper")
        self.asleep("lost")
        setup = self.setup_of("lost")
        fb_copilot.write_private(os.path.join(self.home, "copilot", "lost", "setup.json"), json.dumps(dict(setup, session=None)))

        self.night("taken")
        code, record, out = self.cli("ahoy")
        self.assertEqual(code, 0, out)
        how = {one["task"]: one for one in record["copilots"]}
        self.assertEqual({task: one["how"] for task, one in how.items()},
                         {"onward": "works", "asking": "works", "sleeper": "woken", "lost": "left"})
        self.assertEqual(how["lost"]["missing"], [os.path.join(self.notes(), "out.md")])
        self.assertIn("left to do", record["say"])
        log = self.fake_log()
        sleeper = [one["session"] for one in log if one["event"] == "new"][2]
        self.assertIn(sleeper, [one["session"] for one in log if one["event"] == "load"], "its old conversation")
        prompt = [one for one in log if one["event"] == "prompt"][-1]
        self.assertTrue(prompt["text"].startswith(fb_copilot.GO_ON))
        self.assertEqual(prompt["model"], "claude-sonnet-5.5")
        seen, wanted = set(), {("report", "copilot onward"), ("question", "copilot asking"), ("report", "copilot sleeper")}
        for _ in range(4):
            code, line, out = self.watch()
            for part in [line] + line.get("other", []):
                seen |= {(part["event"], name) for name in part.get("copilots", [])}
            if wanted <= seen or code == 18:
                break
        self.assertLessEqual(wanted, seen, "what they told at night is there in the morning")

    def test_the_night_boat_never_gets_copilot(self):
        import fb_night
        box = tempfile.mkdtemp(dir=self.root)
        fb_night.stage_scripts(box)
        sent = os.listdir(os.path.join(box, "skill", "scripts"))
        self.assertIn("fb_night.py", sent)
        self.assertEqual([name for name in sent if "copilot" in name], [])


if __name__ == "__main__":
    unittest.main()
