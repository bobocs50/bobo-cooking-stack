#!/usr/bin/env python3
"""Tests of fb_copilot.py --agent codex against fb_fake_codex.py: python test_fb_codex.py (exit 0 or 1).
No real Codex is started and nothing needs a login: FB_CODEX_BIN names the fake. A laptop without Codex is a PATH without
`codex` and no FB_CODEX_BIN."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_copilot  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_copilot.py")
FAKE = os.path.join(HERE, "fb_fake_codex.py")
FAKE_COPILOT = os.path.join(HERE, "fb_fake_copilot.py")
SECRET = "INTERNAL-PDF-7731"     # stands for document content: it may reach read --full only


def path_without_codex():
    """PATH with every folder that holds a `codex` program left out: a laptop without Codex."""
    keep = [one for one in os.environ.get("PATH", "").split(os.pathsep)
            if one and not any(os.path.exists(os.path.join(one, name)) for name in ("codex", "codex.cmd", "codex.exe"))]
    return os.pathsep.join(keep)


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fb-codex-")
        self.home, self.fake = os.path.join(self.root, "fb"), os.path.join(self.root, "fake")
        self.work = os.path.join(self.root, "work")
        os.makedirs(self.work)
        os.makedirs(self.fake)
        self.env = dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_CODEX_DIR=self.fake, FB_CODEX_BIN=FAKE, FB_COPILOT_READY="30",
                        FAKE_COPILOT_DIR=os.path.join(self.root, "fake-copilot"), FB_COPILOT_BIN=FAKE_COPILOT)
        self.names = []
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for name in self.names:
            self.cli("stop", name)
        for pid in [one["pid"] for one in self.fake_log() if one["event"] == "start"]:
            fb_copilot.kill_tree(pid)

    def cli(self, *argv, env=None, timeout=90):
        done = subprocess.run([sys.executable, SCRIPT] + list(argv), env=env or self.env, capture_output=True, encoding="utf-8",
                              timeout=timeout, stdin=subprocess.DEVNULL)
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        try:
            record = json.loads(lines[-1]) if lines else {}
        except ValueError:
            record = {}
        return done.returncode, record, done.stdout + done.stderr

    def start(self, name, task, *more):
        self.names.append(name)
        code, record, out = self.cli("start", name, self.work, task, "--agent", "codex", *more)
        self.assertEqual(code, 0, out)
        return record

    def wait(self, *names, minutes="0.5"):
        return self.cli("wait", *names, "--minutes", minutes)

    def wait_done(self, name):
        for _ in range(20):
            code, record, out = self.wait(name)
            if code != 22:
                return code, record, out
        return code, record, out

    def fake_log(self):
        try:
            with open(os.path.join(self.fake, "codex.log"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except FileNotFoundError:
            return []

    def events(self, kind):
        return [one for one in self.fake_log() if one["event"] == kind]

    def logged(self, name):
        with open(os.path.join(self.home, "copilot", name, "events.log"), encoding="utf-8") as handle:
            return handle.read()


class Round(Case):
    def test_a_whole_round_question_answer_done_and_only_read_shows_text(self):
        total = os.path.join(self.work, "total.txt")
        record = self.start("one", "ask Which currency? | EUR, USD\nsay %s quoted from the pdf\nwrite %s 6 EUR" % (SECRET, total),
                            "--write", self.work)
        self.assertEqual((record["how"], record["model"]), ("prompt", "codex default"))
        code, question, out = self.wait("one")
        self.assertEqual(code, 11, out)
        self.assertEqual(question["fields"][0]["choices"], ["EUR", "USD"])
        self.assertIn("Which currency?", question["question"])
        code, answered, out = self.cli("answer", "one", "EUR")
        self.assertEqual((code, answered["answered"]), (0, "accept"), out)
        code, done, out = self.wait_done("one")
        self.assertEqual((code, done["event"]), (10, "done"), out)
        self.assertEqual(self.events("input")[0]["result"], {"answers": {"answer": {"answers": ["EUR"]}}})
        with open(total, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "6 EUR")
        code, read, _ = self.cli("read", "one")
        self.assertEqual(read["status"], "fake done")
        code, full, _ = self.cli("read", "one", "--full")
        self.assertIn(SECRET, full["text"])
        code, look, _ = self.cli("look", "one")
        self.assertEqual((look["agent"], look["model"], look["counts"]["prompts"]), ("codex", "codex default", 1))
        with open(os.path.join(self.home, "copilot", "one", "setup.json"), encoding="utf-8") as handle:
            setup = handle.read()
        for where in (out, json.dumps(look), json.dumps(read), self.logged("one"), setup):
            self.assertNotIn(SECRET, where)

    def test_the_settings_keep_approvals_and_the_sandbox_on(self):
        notes = os.path.join(self.work, "notes")
        os.makedirs(notes)
        self.names.append("set")
        code, _, out = self.cli("start", "set", notes, "say hi", "--agent", "codex", "--write", notes, "--model", "gpt-6.3-astra")
        self.assertEqual(code, 0, out)
        self.wait("set")
        argv = self.events("start")[0]["argv"]
        self.assertEqual(argv, ["app-server"])
        settings = self.events("thread")[0]["params"]
        self.assertEqual((settings["approvalPolicy"], settings["sandbox"], settings["model"]), ("untrusted", "workspace-write", "gpt-6.3-astra"))
        write = settings["config"]["sandbox_workspace_write"]
        self.assertEqual((write["writable_roots"], write["network_access"]), ([fb_copilot.real(notes, "/")], False))
        self.assertTrue(write["exclude_tmpdir_env_var"] and write["exclude_slash_tmp"])
        self.assertEqual(settings["config"]["web_search"], "disabled")
        self.assertIs(settings["config"]["features"]["default_mode_request_user_input"], True)
        for word in json.dumps(settings).split('"'):
            self.assertNotIn(word, fb_copilot.CODEX_FORBIDDEN)
        self.assertTrue(self.events("init")[0]["params"]["capabilities"]["experimentalApi"])
        code, look, _ = self.cli("look", "set")
        self.assertEqual(look["model"], "gpt-6.3-astra")

    def test_a_scout_without_write_runs_read_only(self):
        self.start("ro", "say hi")
        self.wait("ro")
        self.assertEqual(self.events("thread")[0]["params"]["sandbox"], "read-only")

    def test_a_message_midway_and_a_wake_with_the_old_conversation(self):
        self.start("mid", "steer-wait 20")
        code, told, out = self.cli("tell", "mid", "Leave out the cake")
        self.assertEqual((code, told["how"]), (0, "steered"), out)
        code, _, out = self.wait("mid")
        self.assertEqual(code, 10, out)
        self.assertEqual(self.events("done")[0]["steered"], ["Leave out the cake"])
        code, told, out = self.cli("tell", "mid", "say once more")
        self.assertEqual((code, told["how"]), (0, "prompt"), out)
        self.assertEqual(self.wait("mid")[0], 10)
        thread = self.events("thread")[0]
        self.assertEqual(self.cli("stop", "mid")[0], 0)
        code, told, out = self.cli("tell", "mid", "say Add the bread twice")
        self.assertEqual((code, told["how"], told["woken"]), (0, "prompt", True), out)
        self.assertEqual(self.wait("mid")[0], 10)
        resumed = self.events("resume")
        self.assertEqual(len(resumed), 1)
        self.assertEqual(resumed[0]["params"]["approvalPolicy"], "untrusted")
        self.assertTrue(resumed[0]["thread"])
        self.assertEqual(len(self.events("thread")), 1, "the old thread, not a new one")
        self.assertNotEqual(thread, None)

    def test_refused_requests_are_declined_and_the_turn_goes_on(self):
        outside = os.path.join(self.root, "outside.txt")
        self.start("rules", "run git push origin main\nrun npm test\nrun ls -la\nwrite %s x\ngrant %s\nperms" % (outside, self.root),
                   "--write", self.work, "--allow-shell", "npm test")
        code, refused, out = self.wait("rules")
        self.assertEqual(code, 22, out)
        code, done, out = self.wait_done("rules")
        self.assertEqual(code, 10, out)
        decisions = [(one["method"], one.get("command") or one.get("paths"), one.get("decision") or one.get("granted"))
                     for one in self.events("approval")]
        self.assertEqual(decisions, [("command", "git push origin main", "decline"), ("command", "npm test", "accept"),
                                     ("command", "ls -la", "decline"), ("file", [outside], "decline"), ("file", [self.root], "decline"),
                                     ("permissions", None, {})])
        code, look, _ = self.cli("look", "rules")
        self.assertEqual(look["refused"], 5)
        self.assertEqual(look["followups"], 0, "a declined request does not end Codex's turn: no follow-up")
        kinds = [(one["kind"], one.get("command") or one.get("path")) for one in look["refusals"]]
        self.assertIn(("execute", "git push"), kinds)
        self.assertIn(("permissions", None), kinds)

    def test_a_failed_turn_is_no_done_task(self):
        self.start("bad", "fail")
        code, record, out = self.wait("bad")
        self.assertEqual((code, record.get("stop")), (10, "error"), out)
        self.assertEqual(self.cli("look", "bad")[1]["ended"], "error")

    def test_a_sandbox_that_is_not_the_one_asked_for_is_not_used(self):
        open(os.path.join(self.fake, "loose"), "w").close()
        self.names.append("loose")
        code, _, out = self.cli("start", "loose", self.work, "say hi", "--agent", "codex")
        self.assertEqual(code, 12, out)
        self.assertIn("other approvals or another sandbox", out)
        self.assertEqual(self.events("prompt"), [], "no prompt reaches it")


class Rules(Case):
    def test_models_are_openais_and_sonnet_or_opus_are_for_copilot(self):
        for model in ("sonnet", "opus", "claude-opus-5.5", "a b"):
            code, _, out = self.cli("start", "m", self.work, "say hi", "--agent", "codex", "--model", model)
            self.assertEqual(code, 2, out)
        code, _, out = self.cli("start", "m", self.work, "say hi", "--agent", "codex", "--credits", "30")
        self.assertEqual(code, 2, out)
        self.assertEqual(self.fake_log(), [])

    def test_a_folder_of_a_copilot_never_goes_to_codex(self):
        internal = os.path.join(self.root, "internal")
        os.makedirs(os.path.join(internal, "specs"))
        self.names.append("cop")
        code, _, out = self.cli("start", "cop", self.work, "say hi", "--read", internal)
        self.assertEqual(code, 0, out)
        for argv in (("--read", internal), ("--read", os.path.join(internal, "specs"))):
            code, _, out = self.cli("start", "cdx", self.root, "say hi", "--agent", "codex", *argv)
            self.assertEqual(code, 3, out)
            self.assertIn("only the owner's Copilot may read never goes to Codex", out)
        self.cli("stop", "cop")
        code, _, out = self.cli("start", "cdx", self.work, "say hi", "--agent", "codex")
        self.assertEqual(code, 3, "also the folder of a stopped Copilot: " + out)
        self.assertEqual(self.fake_log(), [], "Codex was never started")

    def test_codex_writes_its_own_folder_only_when_it_is_a_write_folder(self):
        notes = os.path.join(self.root, "notes")
        os.makedirs(notes)
        code, _, out = self.cli("start", "w", self.work, "say hi", "--agent", "codex", "--write", notes)
        self.assertEqual(code, 2, out)


class NotSignedIn(Case):
    def test_one_plain_line_and_the_owner_signs_in(self):
        open(os.path.join(self.fake, "no-login"), "w").close()
        self.names.append("nologin")
        code, record, out = self.cli("start", "nologin", self.work, "say hi", "--agent", "codex")
        self.assertEqual(code, 19, out)
        self.assertIn("Codex is not signed in on this computer: the owner types `codex login` in a terminal", record["error"])
        self.assertEqual(self.events("thread"), [], "no thread before the login is there")
        code, record, out = self.wait("nologin")
        self.assertEqual((code, record["event"]), (19, "login"), out)


class WithoutCodex(Case):
    def setUp(self):
        super().setUp()
        self.bare = dict(self.env, PATH=path_without_codex())
        self.bare.pop("FB_CODEX_BIN")

    def test_nothing_of_codex_shows(self):
        self.assertFalse(subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import fb_copilot; "
                                         "sys.exit(0 if fb_copilot.codex_here() else 1)" % HERE], env=self.bare).returncode == 0)
        for argv in (("--help",), ("start", "--help"), ("task", "--help")):
            done = subprocess.run([sys.executable, SCRIPT] + list(argv), env=self.bare, capture_output=True, encoding="utf-8")
            self.assertNotIn("codex", (done.stdout + done.stderr).lower(), argv)
        code, listed, out = self.cli("list", env=self.bare)
        self.assertEqual((code, listed), (0, {"ok": True, "copilots": []}), out)
        code, _, out = self.cli("ahoy", env=self.bare)
        self.assertEqual(code, 0, out)
        self.assertNotIn("codex", out.lower())

    def test_copilot_works_as_before(self):
        self.names.append("cop")
        code, record, out = self.cli("start", "cop", self.work, "say hi", env=self.bare)
        self.assertEqual((code, record["model"]), (0, "sonnet"), out)
        code, record, out = self.cli("wait", "cop", "--minutes", "0.5", env=self.bare)
        self.assertEqual(code, 10, out)
        code, listed, _ = self.cli("list", env=self.bare)
        self.assertNotIn("agent", listed["copilots"][0])
        self.assertNotIn("codex", listed)
        self.assertEqual(self.fake_log(), [])

    def test_asked_for_by_name_it_says_only_that_it_is_not_there(self):
        code, record, out = self.cli("start", "x", self.work, "say hi", "--agent", "codex", env=self.bare)
        self.assertEqual((code, record["error"]), (2, "codex is not on PATH"), out)

    def test_with_codex_the_help_names_it(self):
        done = subprocess.run([sys.executable, SCRIPT, "start", "--help"], env=self.env, capture_output=True, encoding="utf-8")
        self.assertIn("--agent", done.stdout)
        code, listed, _ = self.cli("list")
        self.assertIs(listed["codex"], True)


if __name__ == "__main__":
    unittest.main()
