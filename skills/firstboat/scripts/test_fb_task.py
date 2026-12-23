#!/usr/bin/env python3
"""Tests for fb_task.py: run `python test_fb_task.py` (exit 0 or 1). No boat, no bash and no tmux is needed."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_common  # noqa: E402
import fb_task  # noqa: E402
import fc_crew_fixture  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_task.py")
ALL_STATES = ("waiting", "sent", "working", "question", "reported", "checked", "landed", "dropped")
# Written out here on purpose, not read from fb_task.NEXT.
ALLOWED = {
    "waiting": {"sent", "dropped"},
    "sent": {"working", "question", "reported", "dropped", "waiting"},
    "working": {"question", "reported", "dropped", "waiting"},
    "question": {"working", "reported", "dropped", "waiting"},
    "reported": {"checked", "working", "dropped"},
    "checked": {"landed", "reported", "working", "dropped"},
    "landed": set(),
    "dropped": set(),
}


def boat(number, state="running", task=None, deadline=None):
    now = time.time()
    return {"name": "boat-%d" % number, "number": number, "id": "bx_%d" % number, "token": "00", "kind": "crew", "state": state,
            "size": "large", "task": task, "project": "demo", "created": "x", "note": "", "work": None, "claude": None,
            "runs": [{"from": now, "until": None, "deadline": deadline or now + 3600}]}


class Case(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="fb-task-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        # firstclaude's registry and the cwd are this test's own: a laptop's real .firstclaude never reaches the board
        self.config = os.path.join(self.home, "config")
        self.env = dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_BOAT_DIR=self.home, CLAUDE_CONFIG_DIR=self.config)
        patch = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_BOAT_DIR=self.home, CLAUDE_CONFIG_DIR=self.config)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)
        with fb_common.change() as state:
            state["projects"]["demo"] = {"path": self.home, "allowed": "x", "words": "yes"}

    def raw(self, *args, **env):
        return subprocess.run([sys.executable, SCRIPT] + list(args), stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=30, env=dict(self.env, **env), cwd=self.home)

    def run_task(self, *args, code=0):
        done = self.raw(*args)
        self.assertEqual(done.returncode, code, (args, done.stdout, done.stderr))
        self.assertEqual(done.stderr, b"")
        lines = done.stdout.decode("ascii").splitlines()
        self.assertEqual(len(lines), 1, lines)
        record = json.loads(lines[0])
        self.assertEqual(record["ok"], code == 0)
        return record

    def add_args(self, slug, *more, kind="ship", ask="Do it."):
        return ["add", "--task", slug, "--project", "demo", "--kind", kind, "--ask", ask, "--step", "look",
                "--done-when", "it works", "--proof", "python test.py"] + list(more)

    def add(self, slug, *more, code=0, **options):
        return self.run_task(*self.add_args(slug, *more, **options), code=code)

    def put(self, slug, to):
        """Set a state directly, past the rules."""
        with fb_common.change() as state:
            fb_common.find_task(state, slug)["state"] = to

    def put_boats(self, *boats, **settings):
        with fb_common.change() as state:
            state["boats"] = list(boats)
            state["settings"].update(settings)

    def task(self, slug):
        return fb_common.find_task(fb_common.load(), slug)

    def crew(self, rows, repo=None, mate="mate-1 [abc123]"):
        """A laptop crew: <repo>/.firstclaude/crew.md with these Tasks rows (slug, kind, crewmate, state); repo is demo's folder."""
        repo = repo or self.home
        os.makedirs(os.path.join(repo, ".firstclaude"), exist_ok=True)
        cells = [(slug, kind, mate_of, "-", "-", state, "2026-12-17 09:00", "") for slug, kind, mate_of, state in rows]
        with open(os.path.join(repo, ".firstclaude", "crew.md"), "w", encoding="utf-8") as handle:
            handle.write(fc_crew_fixture.full_crew(mate, task_rows=cells))

    def brief(self, slug):
        with open(fb_task.brief_path(slug), encoding="utf-8", newline="") as handle:
            return handle.read()


class Add(Case):
    def test_row_and_brief(self):
        answer = self.add("one", "--step", "build", "--out-of-scope", "the server", "the docs")
        self.assertEqual(answer["brief"], os.path.join(self.home, "briefs", "one.md"))
        row = self.task("one")
        self.assertEqual((row["state"], row["kind"], row["project"], row["boat"], row["commit"]), ("waiting", "ship", "demo", None, None))
        self.assertEqual((row["steps"], row["out_of_scope"], row["waits_on"]), (["look", "build"], ["the server", "the docs"], []))
        text = self.brief("one")
        for part in ("# one\n", "Kind: ship", "Branch: fb/one", "Work folder: /home/user/work/demo\n", "1. look\n2. build\n",
                     "- the server\n- the docs\n", "it works", "Proof: python3 test.py"):
            self.assertIn(part, text)

    def test_the_standing_text_ends_every_brief(self):
        for path, text in ((os.path.join(self.home, "config", "brief-include.md"), "Prefer {small} commits.\n"),
                           (os.path.join(self.home, ".firstclaude", "brief-include.md"), "This project speaks German.\n")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fb_common.write_text(path, text)
        for kind in ("ship", "scout"):
            self.add(kind, kind=kind)
            text = self.brief(kind)
            self.assertIn("\n# Home brief additions\n", text)
            self.assertTrue(text.endswith("conflicts.\nPrefer {small} commits.\n\nThis project speaks German.\n"), text[-300:])

    def test_a_standing_text_that_cannot_be_used_adds_no_task(self):
        os.makedirs(os.path.join(self.home, "config", "brief-include.md"))
        self.assertIn("must be a readable regular file", self.add("one", code=2)["error"])
        self.assertEqual(fb_common.load()["tasks"], [])
        self.assertFalse(os.path.exists(fb_task.brief_path("one")))

    def test_the_rules_file_picks_model_and_effort(self):
        rules = {"rules": [{"when": "A typo fix.", "use": {"harness": "claude", "model": "opus", "effort": "low"}}], "default": {"harness": "claude", "effort": "high"}}
        os.makedirs(os.path.join(self.home, "config"), exist_ok=True)
        fb_common.write_text(os.path.join(self.home, "config", "crew-dispatch.json"), json.dumps(rules))
        for name in ("TYPESAFE_API_KEY", "FM_DISPATCH_PROVIDER"):
            self.env.pop(name, None)
        refused = self.add("one", code=3)
        self.assertEqual([row["rule"] for row in refused["rules"]], ["1", "default"])
        self.assertEqual(fb_common.load()["tasks"], [])
        answer = self.add("one", "--rule", "1")
        self.assertEqual((answer["model"], answer["effort"], answer["picked_by"].split(" of ")[0]), ("opus", "low", "rule 1"))
        self.add("two", "--rule", "default")
        self.add("three", "--model", "fable", "--effort", "max")
        self.assertEqual([(self.task(s)["model"], self.task(s)["effort"]) for s in ("one", "two", "three")], [("opus", "low"), ("sonnet", "high"), ("fable", "max")])
        fb_common.write_text(os.path.join(self.home, "config", "crew-dispatch.json"), json.dumps({"default": rules["default"]}))
        self.assertEqual(self.add("four")["effort"], "high", "a file with only a default needs no --rule")
        self.assertIn("one", self.add("one", code=3)["error"])

    def test_owner_text_stays_unchanged(self):
        ask = "Zeile 1: Größe ändern, {slug} | {ask} {nope} {{x}}\n\n  %s \\1 | a | b |\n?ship not a marker\n\"quotes\" `ticks`"
        self.add("one", ask=ask)
        self.assertEqual(self.task("one")["ask"], ask)
        self.assertIn("\n\n%s\n\n## Steps" % ask, self.brief("one"))

    def test_braces_in_the_other_fields(self):
        self.run_task("add", "--task", "one", "--project", "demo", "--kind", "ship", "--ask", "x", "--step", "use {ask}",
                      "--out-of-scope", "{slug}", "--done-when", "{proof}", "--proof", "echo ${kind}")
        text = self.brief("one")
        for part in ("1. use {ask}\n", "- {slug}\n", "{proof}\n", "Proof: echo ${kind}\n"):
            self.assertIn(part, text)

    def test_the_proof_starts_the_python_a_boat_has(self):
        """A boat has only python3. The row keeps the owner's word: fb_land.py finds the laptop's Python for both names."""
        for number, (kind, proof, on_the_boat) in enumerate((
                ("ship", "python test_x.py", "python3 test_x.py"), ("ship", "python3 test_x.py", "python3 test_x.py"),
                ("ship", "python -m pytest python x", "python3 -m pytest python x"), ("ship", "npm run python", "npm run python"),
                ("ship", "python-check run", "python-check run"), ("scout", "python files are listed", "python files are listed"))):
            args = self.add_args("t%d" % number, kind=kind)
            args[args.index("--proof") + 1] = proof
            self.run_task(*args)
            self.assertIn("\nProof: %s\n" % on_the_boat, self.brief("t%d" % number))
            self.assertEqual(self.task("t%d" % number)["proof"], proof)

    def test_an_effort_claude_does_not_take_is_refused(self):
        self.add("one", "--effort", "ultra", code=2)

    def test_the_model_is_kept_with_the_task_and_defaults_by_kind(self):
        self.add("ship-default")
        self.add("ship-opus", "--model", "opus")
        self.add("scout-default", kind="scout")
        self.add("scout-fable", "--model", "fable", kind="scout")
        self.assertEqual([self.task(s)["model"] for s in ("ship-default", "ship-opus", "scout-default", "scout-fable")],
                         ["sonnet", "opus", "opus", "fable"])
        self.run_task(*self.add_args("bad", "--model", "gpt"), code=2)
        self.run_task(*self.add_args("bad", "--model", "Opus"), code=2)

    def test_the_model_can_be_changed_for_the_next_start(self):
        self.add("one")
        self.run_task("model", "--task", "one", "--to", "opus")
        self.assertEqual(self.task("one")["model"], "opus")
        self.assertIn("model sonnet -> opus", self.task("one")["history"][-1])
        self.run_task("model", "--task", "one", "--to", "claude-3", code=2)

    def test_the_brief_has_the_rule_for_the_helpers(self):
        self.add("one")
        text = self.brief("one")
        for part in ("Opus or Fable for planning, splitting, briefs, design decisions and the check of a report",
                     "Sonnet first for building, Opus when the piece is hard or Sonnet failed at it once, Fable last",
                     "Name the model (`sonnet`, `opus` or `fable`) at every start of a helper",
                     "You've hit your Fable limit, resets ...", "Fable by Opus, Opus by Sonnet; say so in the report"):
            self.assertIn(part, text)
        self.assertIn("Use subagents only when the result gets better or faster", text)

    def test_ask_file(self):
        path = os.path.join(self.home, "ask.txt")
        args = ["add", "--task", "one", "--project", "demo", "--kind", "scout", "--ask-file", path, "--step", "s",
                "--done-when", "d", "--proof", "p"]
        self.run_task(*args, code=2)
        with open(path, "wb") as handle:
            handle.write(b"\xff\xfe\xfa")
        self.run_task(*args, code=2)
        ask = "Prüfe das.\n" + "lang " * 20000 + "\nEnde\n"
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(ask)
        self.run_task(*args)
        self.assertEqual(self.task("one")["ask"], ask)
        self.assertIn(ask, self.brief("one"))
        self.run_task(*args, "--ask", "both", code=2)

    def test_required_parts(self):
        full = self.add_args("one")
        for flag in ("--task", "--project", "--kind", "--ask", "--step", "--done-when", "--proof"):
            at = full.index(flag)
            self.run_task(*(full[:at] + full[at + 2:]), code=2)
            if flag not in ("--project",):
                self.run_task(*(full[:at + 1] + [" "] + full[at + 2:]), code=2)
        self.assertEqual(fb_common.load()["tasks"], [])
        self.assertFalse(os.path.exists(fb_task.brief_path("one")))

    def test_bad_slug(self):
        for slug in ("../x", "Big", "a b", "a" * 41):
            self.add(slug, code=2)

    def test_project_not_allowed(self):
        args = self.add_args("one")
        args[args.index("demo")] = "other"
        self.assertIn("not allowed", self.run_task(*args, code=3)["error"])
        self.assertEqual(fb_common.load()["tasks"], [])
        self.assertFalse(os.path.exists(fb_task.brief_path("one")))

    def test_duplicate_is_refused_also_when_over(self):
        self.add("one", ask="first")
        before = self.brief("one")
        self.add("one", ask="second", code=3)
        self.put("one", "dropped")
        self.add("one", ask="third", code=3)
        self.assertEqual(self.brief("one"), before)
        self.assertEqual(len(fb_common.load()["tasks"]), 1)

    def test_waits_on(self):
        self.add("one")
        self.add("two", "--waits-on", "one", "one")
        self.assertEqual(self.task("two")["waits_on"], ["one"])
        self.add("three", "--waits-on", "nobody", code=2)
        self.assertIn("itself", self.add("three", "--waits-on", "three", code=2)["error"])
        self.assertEqual(len(fb_common.load()["tasks"]), 2)

    def test_waits_on_a_laptop_task_that_is_in_crew_md(self):
        self.assertIn("crew.md", self.add("boat", "--waits-on", "laptop:login-fix", code=2)["error"])   # no .firstclaude at all
        self.crew([("login-fix", "ship", "edat-72", "working")])
        self.assertIn("no task api", self.add("boat", "--waits-on", "laptop:api", code=2)["error"])
        self.add("boat", "--waits-on", "laptop:login-fix")
        self.assertEqual(self.task("boat")["waits_on"], ["laptop:login-fix"])

    def test_brief_that_cannot_be_written_leaves_no_row(self):
        with open(os.path.join(self.home, "briefs"), "w", encoding="utf-8") as handle:
            handle.write("a file where the folder should be")
        self.add("one", code=4)
        self.assertEqual(fb_common.load()["tasks"], [])

    def test_two_at_once(self):
        running = [subprocess.Popen([sys.executable, SCRIPT] + self.add_args(slug), env=self.env,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                   for slug in ("one", "two")]
        for process in running:
            out, err = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, (out, err))
        self.assertEqual({row["slug"] for row in fb_common.load()["tasks"]}, {"one", "two"})
        self.assertTrue(self.brief("one") and self.brief("two"))

    def test_login_in_the_ask_is_named_but_not_printed(self):
        login = "sk-" + "a1" * 12
        done = self.raw(*self.add_args("one", ask="use " + login))
        self.assertIn("warning", json.loads(done.stdout))
        self.assertNotIn(login.encode(), done.stdout + self.raw("list").stdout + self.raw("board").stdout)
        for number, words in enumerate((["--step", login], ["--done-when", login], ["--proof", "run " + login], ["--out-of-scope", login])):
            self.assertIn("warning", json.loads(self.raw(*(self.add_args("more-%d" % number) + words)).stdout), words[0])
        self.assertNotIn("warning", json.loads(self.raw(*self.add_args("plain")).stdout))
        self.assertIn("warning", json.loads(self.raw("append", "--task", "plain", "--heading", "Key", "--text", login).stdout))

    def test_a_login_in_an_answer_or_a_note_is_not_stored(self):
        login = "sk-" + "a1" * 12
        self.add("one")
        self.raw("ask", "--question", "Which key?")
        self.assertEqual(self.raw("answer", "--id", "D1", "--text", "take " + login).returncode, 0)
        self.raw("note", "--task", "one", "--text", "key " + login)
        self.raw("state", "--task", "one", "--to", "dropped", "--note", "key " + login)
        text = fb_common.read_text(fb_common.state_path())
        self.assertIn("[hidden]", text)
        self.assertNotIn(login, text)


class Template(Case):
    def test_rules_of_a_ship(self):
        self.add("one")
        text = self.brief("one")
        self.assertNotRegex(text, r"(?m)^\?|\{[a-z_]+\}")
        self.assertNotRegex(text, "[\u2013\u2014]")
        for part in ("AGENTS.md and CLAUDE.md", "Commit on the branch fb/one", "Never push", "never log in to GitHub", "credential file",
                     "Use subagents only when the result gets better or faster, and only as few as that takes", "The report names the reason either way", "free -g", "4 GB", "word for word", "AskUserQuestion", "question.md", "answer.md",
                     "do everything else first", "Do not stop, delete or resize this boat", "start no other boats",
                     "Never change its automatic stop", "git status", "git log", "Open no public port", "muted", "does not prove",
                     "report.md.tmp", "Swarm:", "exit code", "Proposals",
                     "Only the commits on your branch and the text of report.md leave this boat; everything else is deleted with it."):
            self.assertIn(part, text)
        self.assertNotIn("You are a scout", text)
        self.assertNotIn("swarm is the default", text)

    def test_rules_of_a_scout(self):
        self.add("one", kind="scout")
        text = self.brief("one")
        self.assertIn("change no project file and commit nothing", text)
        self.assertNotIn("Commit on the branch", text)
        self.assertNotIn("commit everything", text)


class Append(Case):
    def test_keeps_everything_above(self):
        self.add("one")
        before = self.brief("one")
        text = "Nicht {slug}, sondern:\n- größer | kleiner"
        self.run_task("append", "--task", "one", "--heading", "Fix 1", "--text", text)
        after = self.brief("one")
        self.assertTrue(after.startswith(before))
        self.assertRegex(after[len(before):], r"\A\n## Fix 1 \(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\)\n\n")
        self.assertTrue(after.endswith("\n\n" + text + "\n"))
        self.run_task("append", "--task", "one", "--heading", "Fix 2", "--text", "more")
        self.assertTrue(self.brief("one").startswith(after))

    def test_refusals(self):
        self.run_task("append", "--task", "none", "--heading", "h", "--text", "t", code=2)
        self.add("one")
        self.run_task("append", "--task", "one", "--heading", "h", "--text", " ", code=2)
        self.put("one", "landed")
        self.run_task("append", "--task", "one", "--heading", "h", "--text", "t", code=3)
        self.put("one", "working")
        os.remove(fb_task.brief_path("one"))
        self.run_task("append", "--task", "one", "--heading", "h", "--text", "t", code=4)


class Moves(Case):
    def test_every_move(self):
        self.assertEqual({key: set(value) for key, value in fb_task.NEXT.items()}, ALLOWED)
        for kind in ("ship", "scout"):
            for old in ALL_STATES:
                for new in ALL_STATES:
                    with self.subTest(kind=kind, old=old, new=new):
                        row = {"slug": "one", "kind": kind, "state": old, "history": []}
                        state = {"tasks": [row]}
                        if old == new:
                            self.assertFalse(fb_task.set_state(state, row, new))
                            self.assertEqual(row["history"], [])
                        elif new in ALLOWED[old] and not (kind == "scout" and new == "landed"):
                            self.assertTrue(fb_task.set_state(state, "one", new, "why"))
                            self.assertEqual(row["state"], new)
                            self.assertRegex(row["history"][0], r" %s -> %s; why$" % (old, new))
                        else:
                            with self.assertRaises(fb_common.FirstboatError) as caught:
                                fb_task.set_state(state, row, new)
                            self.assertEqual(caught.exception.code, 3)
                            self.assertEqual((row["state"], row["history"]), (old, []))

    def test_command_line(self):
        self.add("one")
        self.assertTrue(self.run_task("state", "--task", "one", "--to", "sent", "--note", "to boat-1")["changed"])
        self.assertFalse(self.run_task("state", "--task", "one", "--to", "sent")["changed"])
        self.run_task("state", "--task", "one", "--to", "landed", code=3)
        self.run_task("state", "--task", "one", "--to", "nonsense", code=2)
        self.run_task("state", "--task", "none", "--to", "sent", code=2)
        self.run_task("note", "--task", "one", "--text", "line 1\nline 2")
        history = self.task("one")["history"]
        self.assertEqual(len(history), 3)
        self.assertTrue(history[1].endswith("waiting -> sent; to boat-1"))
        self.assertTrue(history[2].endswith("line 1 line 2"))

    def test_is_over(self):
        for kind, over in (("ship", {"landed", "dropped"}), ("scout", {"landed", "dropped", "checked"})):
            found = {name for name in ALL_STATES if fb_task.is_over({"kind": kind, "state": name})}
            self.assertEqual(found, over)


class Next(Case):
    def test_free_places(self):
        self.put_boats(*[boat(number, name) for number, name in enumerate(
            ("starting", "running", "stopping", "unknown", "error", "stopped", "deleted", "gone"), 1)], max=7)
        self.assertEqual(fb_task.free_places(fb_common.load()), 2)
        self.put_boats(boat(1), boat(2), max=1)
        self.assertEqual(fb_task.free_places(fb_common.load()), 0)

    def test_oldest_first_and_at_most_the_free_places(self):
        for slug in ("e", "d", "c", "b", "a"):
            self.add(slug)
        self.put("e", "working")
        self.put_boats(boat(1, task="e"), max=3)
        answer = self.run_task("next")
        self.assertEqual((answer["next"], answer["waiting_for_place"], answer["free_places"]), (["d", "c"], 2, 2))

    def test_a_task_with_an_open_decision_is_held_back_until_it_is_answered(self):
        self.add("asked")
        self.add("free")
        self.put_boats(max=5)
        self.run_task("ask", "--task", "asked", "--question", "Which way?")
        answer = self.run_task("next")
        self.assertEqual((answer["next"], answer["undecided"]), (["free"], ["asked"]))
        self.run_task("answer", "--id", "D1", "--text", "This way.")
        answer = self.run_task("next")
        self.assertEqual((answer["next"], answer["undecided"]), (["asked", "free"], []))

    def test_no_more_than_there_are_tasks(self):
        self.add("a")
        self.put_boats(max=5)
        answer = self.run_task("next")
        self.assertEqual((answer["next"], answer["waiting_for_place"]), (["a"], 0))

    def test_waits_until_the_other_succeeded(self):
        self.add("ship")
        self.add("look", kind="scout")
        self.add("last", "--waits-on", "ship", "look")
        for ship, look, on in (("checked", "reported", ["ship", "look"]), ("landed", "reported", ["look"]), ("checked", "checked", ["ship"])):
            self.put("ship", ship)
            self.put("look", look)
            answer = self.run_task("next")
            self.assertEqual((answer["next"], answer["waiting"]), ([], [{"task": "last", "on": on}]))
        self.put("ship", "landed")
        self.assertEqual(self.run_task("next")["next"], ["last"])

    def test_a_dropped_one_blocks(self):
        self.add("one")
        self.add("two", "--waits-on", "one")
        self.put("one", "dropped")
        answer = self.run_task("next")
        self.assertEqual((answer["next"], answer["blocked"]), ([], [{"task": "two", "dropped": ["one"]}]))

    def test_a_laptop_ship_must_be_landed_and_a_laptop_scout_reported(self):
        self.crew([("login-fix", "ship", "edat-72", "working"), ("env-look", "scout", "edat-73", "working")])
        self.add("api", "--waits-on", "laptop:login-fix", "laptop:env-look")
        for ship, scout, on in (("working", "working", ["laptop:login-fix", "laptop:env-look"]),
                                ("reported", "reported", ["laptop:login-fix"])):
            self.crew([("login-fix", "ship", "edat-72", ship), ("env-look", "scout", "edat-73", scout)])
            answer = self.run_task("next")
            self.assertEqual((answer["next"], answer["waiting"]), ([], [{"task": "api", "on": on}]))
        self.crew([("login-fix", "ship", "edat-72", "landed"), ("env-look", "scout", "edat-73", "reported")])
        self.assertEqual(self.run_task("next")["next"], ["api"])

    def test_a_dropped_laptop_task_blocks(self):
        self.crew([("login-fix", "ship", "edat-72", "working")])
        self.add("api", "--waits-on", "laptop:login-fix")
        self.crew([("login-fix", "ship", "edat-72", "dropped")])
        answer = self.run_task("next")
        self.assertEqual((answer["next"], answer["blocked"]), ([], [{"task": "api", "dropped": ["laptop:login-fix"]}]))

    def test_a_laptop_task_that_cannot_be_read_any_more_keeps_it_waiting(self):
        self.crew([("login-fix", "ship", "edat-72", "landed")])
        self.add("api", "--waits-on", "laptop:login-fix")
        with open(os.path.join(self.home, ".firstclaude", "crew.md"), "w", encoding="utf-8") as handle:
            handle.write("# Crew\n\n# Tasks\n\n| Task | Kind |\n|---|---|\n| a | b | c |\n")
        self.assertEqual(self.run_task("next")["waiting"], [{"task": "api", "on": ["laptop:login-fix"]}])

    def test_laptop_rows_of_the_cwd_the_allowed_projects_and_the_registry(self):
        cwd, listed = (os.path.join(self.home, name) for name in ("cwd", "listed"))
        self.crew([("in-demo", "ship", "edat-1", "sent")])
        self.crew([("in-cwd", "scout", "edat-2", "working")], repo=cwd)
        self.crew([("in-listed", "ship", "edat-3", "landed")], repo=listed)
        os.makedirs(os.path.join(self.config, "firstclaude"))
        with open(os.path.join(self.config, "firstclaude", "projects.md"), "w", encoding="utf-8") as handle:
            handle.write("# Projects\n\n- listed `%s`\n- demo-again `%s`\n" % (listed, self.home))
        os.chdir(cwd)
        rows = fb_task.laptop_rows(fb_common.load())
        self.assertEqual(sorted((row["project"], row["slug"], row["state"], row["place"]) for row in rows),
                         [("cwd", "in-cwd", "working", "laptop: edat-2"), ("demo", "in-demo", "sent", "laptop: edat-1"),
                          ("listed", "in-listed", "landed", "laptop: edat-3")])

    def test_no_firstclaude_anywhere_and_none_is_made(self):
        self.add("one")
        self.assertEqual(fb_task.laptop_rows(fb_common.load()), [])
        self.assertEqual(self.run_task("next")["next"], ["one"])
        self.assertFalse(os.path.exists(os.path.join(self.config, "firstclaude")))

    def test_a_begun_task_on_a_stopped_boat_goes_first(self):
        for slug in ("one", "two", "new"):
            self.add(slug)
        self.put("one", "working")
        self.put("two", "question")
        self.put_boats(boat(1, "stopped", task="one"), boat(2, "stopped", task="two"), max=2)
        self.run_task("ask", "--task", "two", "--question", "Red?")
        answer = self.run_task("next")
        self.assertEqual((answer["wake"], answer["next"]), (["one"], ["new"]))
        self.assertIn("wake it", self.raw("board").stdout.decode())
        self.run_task("answer", "--id", "D1", "--text", "yes")
        answer = self.run_task("next")
        self.assertEqual((answer["wake"], answer["next"], answer["waiting_for_place"]), (["one", "two"], [], 1))

    def test_a_broken_off_start_needs_no_second_place(self):
        self.add("one")
        self.add("two")
        self.put_boats(boat(1, task="one"), max=1)
        answer = self.run_task("next")
        self.assertEqual((answer["continue"], answer["next"], answer["waiting_for_place"]), (["one"], [], 1))


class Decisions(Case):
    def test_numbers_and_answers(self):
        self.add("one")
        self.assertEqual(self.run_task("ask", "--question", "Blau oder grün?", "--task", "one", "--recommendation", "blau")["id"], "D1")
        self.assertEqual(self.run_task("ask", "--question", "blau  oder GRÜN?", "--task", "one", code=3)["id"], "D1")
        self.assertEqual(self.run_task("ask", "--question", "Other?")["id"], "D2")
        words = "Grün!\nUnd {slug} | größer"
        self.assertEqual(self.run_task("answer", "--id", "D1", "--text", words)["task"], "one")
        self.run_task("answer", "--id", "D1", "--text", "again", code=3)
        self.run_task("answer", "--id", "D9", "--text", "x", code=2)
        self.assertEqual(self.run_task("ask", "--question", "Blau oder grün?", "--task", "one")["id"], "D3")
        first = fb_common.load()["decisions"][0]
        self.assertEqual((first["state"], first["answer"]), ("answered", words))
        self.assertTrue(first["answered"])

    def test_a_question_while_the_owner_is_away_is_an_escalation(self):
        import fb_afk_contract
        import fb_afk_start
        self.add("one")
        self.run_task("ask", "--question", "While you are here?")
        self.assertFalse(os.path.exists(fb_afk_start.buffer_path()))
        fb_afk_contract.command("enter", [])
        self.run_task("ask", "--question", "A or B?", "--task", "one")
        self.assertEqual(fb_common.read_text(fb_afk_start.buffer_path()), "one: needs-decision [D2]: A or B?\n")

    def test_the_board_opens_with_a_catch_up_that_is_not_finished(self):
        import fb_afk_return
        self.add("one")
        self.assertEqual(fb_task.catchup_lines(), [])
        fb_afk_return.write_gate("blocked", None, None, [["blocker", "one", "question", "waits"]])
        self.assertTrue(self.raw("board").stdout.startswith(b"Return catch-up is pending: 1 blocker(s) to repair or to put to the owner"))

    def test_unknown_task(self):
        self.run_task("ask", "--question", "x?", "--task", "none", code=2)
        self.assertEqual(fb_common.load()["decisions"], [])


class Board(Case):
    def test_empty(self):
        done = self.raw("board")
        self.assertEqual((done.returncode, done.stdout.decode().splitlines()), (0, ["No boat, no task and no open question."]))

    def test_a_usage_warning_stands_on_top_while_it_holds(self):
        def put(name, text):
            path = os.path.join(fb_common.home(), name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        put(".usage-warner", "fb-usage-warner-v2\nreported=\nnotified-begin\nfive_hour:80\nnotified-end\n")
        self.assertEqual(self.raw("board").stdout.decode().splitlines()[0], "No boat, no task and no open question.", "off without its file")
        put("config/usage-warner", "five_hour:80\nseven_day:90\n")
        self.assertEqual(self.raw("board").stdout.decode().splitlines()[:2],
                         ["Claude usage: five_hour is at 80% or more", "No boat, no task and no open question."])

    def fill(self):
        for slug, to in (("run", "working"), ("rep", "reported"), ("chk", "checked"), ("fin", "landed"), ("gone", "dropped"), ("free", "waiting")):
            self.add(slug, ask="Größe von %s → ändern\nzweite Zeile \x1b[31m" % slug)
            self.put(slug, to)
        self.add("later", "--waits-on", "run")
        self.add("stuck", "--waits-on", "gone")
        self.add("seen", kind="scout")
        self.put("seen", "checked")
        self.run_task("ask", "--question", "Blau | grün?", "--task", "run", "--recommendation", "blau")
        now = time.time()
        self.put_boats(boat(1, task="run", deadline=now + 5430), boat(2, "stopped", task="rep"), boat(3, "deleted", task="fin"),
                       boat(4, "unknown", deadline=now - 630))

    def sections(self, text):
        found, title = {}, None
        for line in text.splitlines():
            if line.startswith("  "):
                found[title].append(line)
            else:
                title = line.split(" (")[0].split(":")[0]
                found[title] = []
        return found

    def test_every_part(self):
        self.fill()
        for encoding in ("cp1252", "ascii", "utf-8"):
            done = self.raw("board", PYTHONIOENCODING=encoding)
            self.assertEqual((done.returncode, done.stderr), (0, b""))
        text = done.stdout.decode("utf-8")
        parts = self.sections(text)
        slugs = {title: [line.split()[0] for line in lines] for title, lines in parts.items()}
        self.assertEqual(slugs["Boats"], ["boat-1", "boat-2", "boat-4"])
        self.assertIn("stops in 1 h 30 min", parts["Boats"][0])
        self.assertTrue(parts["Boats"][1].endswith("task rep is reported, its result is not landed yet: it waits for the check and your yes to merge"),
                        parts["Boats"][1])
        self.assertIn("stop was due", parts["Boats"][2])
        self.assertEqual(slugs["Needs the owner"], ["D1", "land?"])
        self.assertIn("chk", parts["Needs the owner"][1])
        self.assertEqual(slugs["Running"], ["run", "rep"])
        self.assertEqual(slugs["Waiting"], ["free", "later", "stuck"])
        self.assertIn("free to go", parts["Waiting"][0])
        self.assertIn("waits on run", parts["Waiting"][1])
        self.assertIn("blocked: gone was dropped", parts["Waiting"][2])
        self.assertEqual(slugs["Done"], ["fin", "gone", "seen"])
        self.assertIn("Größe von run", text)
        self.assertNotIn("\x1b", text)
        asks = [line.index("Größe") for line in parts["Running"]]
        self.assertEqual(len(set(asks)), 1, "the columns are aligned")

    def test_days_of_a_stopped_boat_with_work(self):
        now, sent = time.time(), {"fetched_at": None}
        for days, work, shown in ((6.9, sent, False), (7, sent, True), (9.5, dict(sent, fetched_at=5, clean_at_stop=False), True),
                                  (9.5, dict(sent, fetched_at=5, clean_at_stop=True), False), (9.5, None, False)):
            until = now - days * 86400
            row = dict(boat(1, "stopped"), runs=[{"from": until - 60, "until": until, "deadline": until}], work=work)
            self.put_boats(row)
            line = fb_task.board_lines(fb_common.load(), now)[1]
            self.assertEqual("stopped %d days ago" % days in line, shown, line)

    def test_a_stopped_boat_says_why_it_stays_and_the_template_stands_apart(self):
        self.add("rep")
        self.put("rep", "reported")
        self.add("chk")
        self.put("chk", "checked")
        tpl = dict(boat(9, "stopped"), name="firstboat-template", kind="template")
        self.put_boats(boat(1, "stopped", task="chk"), boat(2, "stopped", task=None), tpl)
        with fb_common.change() as state:
            state["template"] = {"way": "boat"}
        parts = self.sections(self.raw("board").stdout.decode("utf-8"))
        self.assertEqual(["boat-1", "boat-2"], [line.split()[0] for line in parts["Boats"]])
        self.assertTrue(parts["Boats"][0].endswith("task chk waits for your yes to merge"), parts["Boats"][0])
        self.assertTrue(parts["Boats"][1].endswith("say keep or delete"), parts["Boats"][1])
        self.assertEqual(1, len(parts["Template"]))
        self.assertIn("firstboat-template", parts["Template"][0])
        self.assertIn("needed for new boats", parts["Template"][0])

    def test_money_line(self):
        self.fill()
        state = fb_common.load()
        fake = types.SimpleNamespace(spend=lambda state: {"spent": 0.5, "committed": 1.25, "limit": 5.0, "window_hours": 24})
        with mock.patch.dict(sys.modules, fb_boat=fake):
            self.assertIn("$0.50 spent in the last 24 hours, $1.25", fb_task.board_lines(state, time.time())[-1])
        with mock.patch.dict(sys.modules, fb_boat=None):
            self.assertNotIn("Money", "\n".join(fb_task.board_lines(state, time.time())))

    def test_long_done_list_is_cut(self):
        for number in range(7):
            self.add("t%d" % number)
            self.put("t%d" % number, "landed")
        lines = self.sections(self.raw("board").stdout.decode("utf-8"))["Done"]
        self.assertEqual([line.split()[0] for line in lines[:5]], ["t2", "t3", "t4", "t5", "t6"])
        self.assertIn("2 older", lines[5])


class LaptopBoard(Case):
    fill, sections = Board.fill, Board.sections

    def decisions(self, repo, *rows):
        with open(os.path.join(repo, ".firstclaude", "decisions.md"), "w", encoding="utf-8") as handle:
            handle.write("# Decisions\n\n| ID | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
                         + "".join("| %s | 2026-12-17 09:00 | %s | %s | %s | - | - |\n" % row for row in rows))

    def test_both_places_and_the_laptop_decisions(self):
        self.crew([("login-fix", "ship", "edat-72", "working"), ("env-look", "scout", "edat-73", "reported"),
                   ("old-fix", "ship", "edat-70", "landed"), ("ready-fix", "ship", "edat-71", "reported")])
        self.decisions(self.home, ("L1", "login-fix", "Keep the old route?", "open"), ("L2", "-", "Answered one", "answered"))
        added = self.raw(*self.add_args("api", "--waits-on", "laptop:login-fix"), BOAT_BIN=os.path.join(self.home, "no-boat-here"))
        self.assertEqual((added.returncode, added.stderr), (0, b""), "add needs no boat program")
        self.add("run")
        self.put("run", "working")
        self.put_boats(boat(2, task="run"))
        done = self.raw("board", BOAT_BIN=os.path.join(self.home, "no-boat-here"))
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        parts = self.sections(done.stdout.decode("utf-8"))
        line = lambda title, slug: next(row.split() for row in parts[title] if row.split()[0] == slug or row.split()[1] == slug)  # noqa: E731
        self.assertEqual(line("Running", "run")[:3], ["run", "boat-2", "working"])
        self.assertEqual(line("Running", "login-fix")[:4], ["login-fix", "laptop:", "edat-72", "working"])
        self.assertEqual(line("Waiting", "api")[:5], ["api", "boat", "waits", "on", "laptop:login-fix"])
        self.assertEqual(line("Done", "env-look")[:4], ["env-look", "laptop:", "edat-73", "reported"])
        self.assertEqual(line("Done", "old-fix")[3], "landed")
        self.assertIn("reported, waits for firstboat's proof", " ".join(line("Needs the owner", "ready-fix")))
        laptop_ask = " ".join(line("Needs the owner", "L1"))
        self.assertIn("laptop: demo", laptop_ask)
        self.assertIn("login-fix laptop: demo Keep the old route?", laptop_ask)
        self.assertNotIn("Answered one", done.stdout.decode("utf-8"))
        listed = self.run_task("list")
        self.assertEqual([row["slug"] for row in listed["laptop"]], ["login-fix", "env-look", "old-fix", "ready-fix"])
        self.assertEqual(listed["tasks"][0]["slug"], "api")

    def test_the_board_warns_of_a_main_checkout_left_on_a_task_branch(self):
        def git(*args):
            subprocess.run(["git", "-C", self.home, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)

        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "base")
        self.crew([("open-fix", "ship", "edat-71", "working")])   # the project is allowed, a laptop project and the cwd: one line
        self.assertNotIn("TANGLE", self.raw("board").stdout.decode("utf-8"))
        git("checkout", "-q", "-b", "fc/open-fix")
        lines = self.raw("board").stdout.decode("utf-8").splitlines()
        self.assertTrue(lines[0].startswith("TANGLE: primary checkout on feature branch 'fc/open-fix' (expected 'main')"), lines[0])
        self.assertEqual(1, sum(line.startswith("TANGLE") for line in lines))

    def test_the_board_sweeps_the_finished_worktrees(self):
        git = lambda folder, *args: subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@example.invalid",  # noqa: E731
                                                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)
        git(self.home, "init", "-q", "-b", "main")
        git(self.home, "commit", "-q", "--allow-empty", "-m", "base")
        self.crew([("done-fix", "ship", "edat-70", "landed"), ("open-fix", "ship", "edat-71", "working")])
        with open(os.path.join(self.home, ".firstclaude", "config.md"), "w", encoding="utf-8") as handle:
            handle.write("# Config\n\n| Key | Value |\n|---|---|\n| mode | local-only |\n| base | main |\n| branch-prefix | fc/ |\n")
        made = {}
        for slug in ("done-fix", "open-fix"):
            made[slug] = self.home + "-fc-" + slug
            self.addCleanup(shutil.rmtree, made[slug], ignore_errors=True)
            git(self.home, "worktree", "add", "-q", made[slug], "-b", "fc/" + slug)
            with open(os.path.join(made[slug], slug), "w", encoding="utf-8") as handle:
                handle.write(slug)
            git(made[slug], "add", slug)
            git(made[slug], "commit", "-q", "-m", slug)
            git(self.home, "merge", "-q", "--no-edit", "fc/" + slug)
        done = self.raw("board", BOAT_BIN=os.path.join(self.home, "no-boat-here"))
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        lines = self.sections(done.stdout.decode("utf-8"))["Worktrees"]
        self.assertEqual(lines, ["  demo: Worktrees: 1 removed; 1 stay: 1 open task."], done.stdout.decode("utf-8"))
        self.assertFalse(os.path.exists(made["done-fix"]))
        self.assertTrue(os.path.isdir(made["open-fix"]))

    def test_a_damaged_crew_md_is_one_line_and_the_rest_stands(self):
        other = os.path.join(self.home, "other")
        self.crew([("login-fix", "ship", "edat-72", "working")])
        os.makedirs(os.path.join(other, ".firstclaude"))
        with open(os.path.join(other, ".firstclaude", "crew.md"), "w", encoding="utf-8") as handle:
            handle.write("# Crew\n\n# Tasks\n\n| Task | Kind |\n|---|---|\n| a | b | c |\n")
        self.add("api")
        with fb_common.change() as state:
            state["projects"]["other"] = {"path": other, "allowed": "x", "words": "yes"}
        done = self.raw("board")
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        text = done.stdout.decode("utf-8")
        self.assertIn("cannot read other", text)
        self.assertIn("login-fix", text)
        self.assertIn("api", text)

    def test_no_firstclaude_anywhere_gives_the_board_of_today_and_makes_nothing(self):
        self.fill()
        before = self.raw("board").stdout
        os.makedirs(os.path.join(self.home, "elsewhere", ".firstclaude"))   # a .firstclaude outside the three places is not read
        self.assertEqual(self.raw("board", BOAT_BIN=os.path.join(self.home, "no-boat-here")).stdout, before)
        self.assertNotIn(b"laptop", before)
        self.assertEqual(self.run_task("list")["laptop"], [])
        self.assertFalse(os.path.exists(os.path.join(self.config, "firstclaude")))


class Damaged(Case):
    def test_exit_4_and_nothing_changed(self):
        path = fb_common.state_path()
        for content in (b'{"version": 1, "tasks": [', b"[]", b"", b"\xff\xfe"):
            with open(path, "wb") as handle:
                handle.write(content)
            for args in (self.add_args("one"), ["state", "--task", "one", "--to", "sent"], ["note", "--task", "one", "--text", "x"],
                         ["next"], ["list"], ["board"], ["ask", "--question", "x?"], ["answer", "--id", "D1", "--text", "x"],
                         ["append", "--task", "one", "--heading", "h", "--text", "t"]):
                self.run_task(*args, code=4)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), content)
            self.assertFalse(os.path.exists(fb_task.brief_path("one")))


class CommandLine(Case):
    def test_bad_use_is_one_json_line(self):
        for args in (["nonsense"], ["next", "--what"], ["state", "--task", "one"]):
            self.run_task(*args, code=2)

    def test_list(self):
        self.add("one", ask="Größe")
        self.run_task("ask", "--question", "x?")
        answer = self.run_task("list")
        self.assertEqual((answer["tasks"][0]["ask"], answer["tasks"][0]["over"]), ("Größe", False))
        self.assertEqual(answer["decisions"][0]["id"], "D1")


class EndOfOrder(Case):
    def test_the_drop_that_ends_the_order_says_its_cost(self):
        with fb_common.change() as state:
            state["order"] = {"started": int(time.time()) - 60}
        self.add("one")
        self.add("two")
        self.assertNotIn("order_cost", self.run_task("state", "--task", "one", "--to", "dropped"))
        record = self.run_task("state", "--task", "two", "--to", "dropped")
        self.assertEqual("This order cost $0.00 of rented boat time: 2 tasks, 0.0 boat hours.", record["order_cost"])
        ledger = fb_common.read_text(os.path.join(fb_common.home(), "data", "pipeline-spend.jsonl")).splitlines()
        self.assertEqual(["one", "two"], [json.loads(line)["task"] for line in ledger], "each drop is recorded once")

    def test_an_order_with_no_start_noted(self):
        self.add("one")
        record = self.run_task("state", "--task", "one", "--to", "dropped")
        self.assertIn("is not known", record["order_cost"])


class Help(Case):
    """/firstboat help: one short page, the same for /firstboat alone; it reads and never writes, never asks Boat."""

    def page(self, *args, **env):
        done = self.raw(*(args or ("help",)), **env)
        self.assertEqual((done.returncode, done.stderr), (0, b""), done.stdout)
        return done.stdout.decode("ascii").replace("\r\n", "\n")

    def test_the_same_page_with_no_words_and_every_command_named(self):
        page = self.page()
        self.assertEqual(page, self.page("help"))
        self.assertEqual(page, self.raw().stdout.decode("ascii").replace("\r\n", "\n"))
        self.assertTrue(page.startswith("firstboat: one crew, in the laptop's terminals and on rented boats"), page.splitlines()[0])
        names = ["/firstboat <order>", "/firstboat <order> on the laptop", "/firstboat <order> on boats", "/firstboat max 5 boats: <order>",
                 "/ahoy", "/bearings", "/afk, /quiet, /stow", "/night-boat 8", "/night-boat help", "/firstboat-view", "/firstboat cost",
                 "/firstboat make the template", "/firstboat max 3 as pull requests: <order>", "/firstboat help"]
        commands = page.split("Commands\n", 1)[1].split("\n\n", 1)[0].splitlines()
        firsts = [line[2:].split("  ")[0] for line in commands if not line.startswith("   ")]
        self.assertEqual(names[:4], firsts[:4], "the order first, with the place of its tasks")
        self.assertEqual(sorted(names), sorted(firsts))
        self.assertIn("picks laptop or boat per task", page)
        self.assertIn("Enter in a pane writes to that boat", " ".join(" ".join(commands).split()))
        self.assertEqual([], [line for line in commands if len(line) > 80], "the commands fit 80 columns")
        self.assertLess(len(page.splitlines()), 30, "one short page")
        self.assertNotIn("state", page.lower())
        self.assertNotIn("exit code", page.lower())

    def test_no_folder_at_all_and_nothing_is_made(self):
        gone = os.path.join(self.home, "never")
        page = self.page(FIRSTBOAT_HOME=gone)
        self.assertFalse(os.path.exists(gone))
        self.assertIn("Boats running: none", page)
        self.assertIn("Money: $0.00 used of the $5.00 limit", page)
        self.assertIn("There is no template yet: type /firstboat make the template", page)

    def test_a_crew_boat_that_was_started_proves_the_template(self):
        """No template row (a state from before it): a deleted crew boat proves the snapshot; an unsaved template boat does not."""
        tpl = dict(boat(9, "stopped"), name="firstboat-template", kind="template")
        self.put_boats(tpl)
        self.assertIn("There is no template yet", self.page())
        self.put_boats(tpl, boat(1, "deleted", task=None))
        page = self.page()
        self.assertNotIn("There is no template yet", page)
        self.assertIn("Ready for work", page)
        self.assertNotIn("template", fb_common.load(), "help reads only")

    def next_step(self, page):
        return page.split("Next step\n", 1)[1].strip()

    def test_the_next_step_fits_what_is_there(self):
        with fb_common.change() as state:
            state["template"] = {"way": "boat", "saved": "x"}
        self.assertTrue(self.next_step(self.page()).startswith("Ready for work: type /firstboat max 3:"))
        self.add("one")
        self.add("two")
        self.assertTrue(self.next_step(self.page()).startswith("Tasks are open but no boat runs"))
        self.put("one", "working")
        self.put_boats(boat(1, task="one"), limit=7.0)
        page = self.page()
        self.assertIn("Boats running: 1: boat-1 (one)", page)
        self.assertIn("of the $7.00 limit", page)
        self.assertIn("The limit: at most $7.00 of rented boat time in any 24 hours. It is a safety stop, not a bill, and has nothing to do with "
                      "your Claude plan. For another limit, name it in the order", page)
        self.assertTrue(self.next_step(page).startswith("Nothing to do: the crew works"))
        self.put("two", "checked")
        page = self.page()
        self.assertIn("Waits for you: two waits for your yes to land", page)
        self.assertTrue(self.next_step(page).startswith("two is checked and waits for your yes"))
        self.run_task("ask", "--task", "one", "--question", "Which colour?")
        page = self.page()
        self.assertIn("D1: Which colour?", page)
        self.assertTrue(self.next_step(page).startswith("Answer the open question D1"))
        with fb_common.change() as state:
            state["night"] = {"status": "on", "number": 1, "since": "2026-12-16 22:00:00", "date": "2026-12-16"}
        with open(fb_common.state_path(), "rb") as handle:
            before = handle.read()
        page = self.page()
        self.assertIn("The night boat has the crew since 2026-12-16 22:00:00", page)
        self.assertTrue(self.next_step(page).startswith("The night boat has the crew. Type /ahoy"))
        with open(fb_common.state_path(), "rb") as handle:
            self.assertEqual(handle.read(), before, "help changes nothing")
        self.assertFalse(os.path.exists(os.path.join(self.home, "calls.jsonl")), "help asks Boat nothing")

    def test_a_damaged_file_still_gives_the_commands(self):
        with open(fb_common.state_path(), "w", encoding="utf-8") as handle:
            handle.write("{")
        page = self.page()
        self.assertIn("/firstboat cost", page)
        self.assertIn("cannot be read", page)


if __name__ == "__main__":
    unittest.main()
