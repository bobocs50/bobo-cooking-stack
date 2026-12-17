#!/usr/bin/env python3
"""Tests of fb_copilot.py against fb_fake_copilot.py: python test_fb_copilot.py (exit 0 or 1).
No real Copilot is started and nothing needs a login: FB_COPILOT_BIN names the fake for every call."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_copilot  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_copilot.py")
FAKE = os.path.join(HERE, "fb_fake_copilot.py")
SECRET = "INTERNAL-PDF-7731"     # stands for document content: it may reach read --full only


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fb-copilot-")
        self.home, self.fake = os.path.join(self.root, "fb"), os.path.join(self.root, "fake")
        self.work = os.path.join(self.root, "work")
        os.makedirs(self.work)
        os.makedirs(self.fake)
        self.env = dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_COPILOT_DIR=self.fake, FB_COPILOT_BIN=FAKE, FB_COPILOT_READY="30")
        self.names = []
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for name in self.names:
            self.cli("stop", name)
        for pid in self.fake_pids():
            fb_copilot.kill_tree(pid)

    def cli(self, *argv, timeout=90):
        done = subprocess.run([sys.executable, SCRIPT] + list(argv), env=self.env, capture_output=True, encoding="utf-8",
                              timeout=timeout, stdin=subprocess.DEVNULL)
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        record = json.loads(lines[-1]) if lines else {}
        return done.returncode, record, done.stdout + done.stderr

    def start(self, name, task, *more):
        self.names.append(name)
        code, record, out = self.cli("start", name, self.work, task, *more)
        self.assertEqual(code, 0, out)
        return record

    def wait(self, *names, minutes="0.5"):
        return self.cli("wait", *names, "--minutes", minutes)

    def wait_done(self, name):
        """wait until it is no refusal any more: refusals come one by one while the turn goes on."""
        for _ in range(20):
            code = self.wait(name)[0]
            if code != 22:
                return code
        return code

    def fake_log(self):
        try:
            with open(os.path.join(self.fake, "copilot.log"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except FileNotFoundError:
            return []

    def fake_pids(self):
        return [one["pid"] for one in self.fake_log() if one["event"] in ("start", "child")]

    def logged(self, name):
        with open(os.path.join(self.home, "copilot", name, "events.log"), encoding="utf-8") as handle:
            return handle.read()


class Task(Case):
    def test_a_whole_task_wakes_wait_and_only_read_shows_text(self):
        record = self.start("one", "say %s quoted from the pdf\nsay all read" % SECRET)
        self.assertEqual(record["how"], "prompt")
        code, record, out = self.wait("one")
        self.assertEqual(code, 10, out)
        self.assertEqual((record["event"], record["name"], record["state"]), ("done", "one", "idle"))
        code, look, out = self.cli("look", "one")
        self.assertEqual((code, look["state"], look["counts"]["prompts"]), (0, "idle", 1), out)
        code, read, _ = self.cli("read", "one")
        self.assertEqual(read["status"], "fake done")
        self.assertNotIn("text", read)
        code, full, _ = self.cli("read", "one", "--full")
        self.assertIn(SECRET, full["text"])
        with open(os.path.join(self.home, "copilot", "one", "setup.json"), encoding="utf-8") as handle:
            setup = handle.read()
        for where in (out, json.dumps(look), json.dumps(read), self.logged("one"), setup):
            self.assertNotIn(SECRET, where)
        prompt = [one for one in self.fake_log() if one["event"] == "prompt"][0]["text"]
        self.assertIn("STATUS:", prompt, "the task asks for a short status at its end")
        code, again, _ = self.wait("one")
        self.assertEqual((code, again["event"]), (18, "nothing"), "a done that was seen does not wake wait again")

    def test_the_command_line_and_the_capabilities(self):
        self.start("flags", "say hi", "--credits", "30", "--allow-shell", "npm test")
        self.wait("flags")
        argv = [one for one in self.fake_log() if one["event"] == "start"][0]["argv"]
        for word in ("--acp", "--deny-tool=shell(git push)", "--deny-tool=shell(gh)", "--deny-tool=url", "--sync-session=off",
                     "--max-ai-credits=30", "--disable-builtin-mcps", "--excluded-tools=store_memory"):
            self.assertIn(word, argv)
        for word in argv:
            self.assertNotIn(word.split("=")[0], fb_copilot.FORBIDDEN)
            self.assertNotIn("allow-tool", word)
        init = [one for one in self.fake_log() if one["event"] == "init"][0]["params"]["clientCapabilities"]
        self.assertEqual(init["elicitation"], {"form": {}})
        self.assertIs(init["_meta"]["github.com/copilot"]["interactive"], False)
        self.assertIn("session.idle", init["_meta"]["github.com/copilot"]["events"])
        code, _, out = self.cli("start", "low", self.work, "x", "--credits", "5")
        self.assertEqual(code, 2, out)
        code, _, out = self.cli("start", "pusher", self.work, "x", "--allow-shell", "git push")
        self.assertEqual(code, 3, out)

    def test_the_line_file_is_private_and_the_key_is_never_printed(self):
        self.start("keyed", "say hi")
        path = os.path.join(self.home, "copilot", "keyed", "line.json")
        with open(path, encoding="utf-8") as handle:
            line = json.load(handle)
        self.assertEqual(set(line), {"host", "port", "key"})
        self.assertEqual(line["host"], "127.0.0.1")
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o077, 0)
        outputs = "".join(self.cli(word, "keyed")[2] for word in ("look", "read", "wait", "list"))
        self.assertNotIn(line["key"], outputs)
        self.assertNotIn(line["key"], self.logged("keyed"))


class Talk(Case):
    def test_a_question_with_an_answer_and_one_declined(self):
        self.start("asker", "ask Which color? | red, blue\naskbool Go on?")
        code, record, out = self.wait("asker")
        self.assertEqual(code, 11, out)
        self.assertEqual(record["question"], "Which color?")
        self.assertEqual(record["fields"][0]["choices"], ["red", "blue"])
        code, again, _ = self.wait("asker")
        self.assertEqual((code, again["event"]), (11, "question"), "an open question stands until it is answered")
        code, _, out = self.cli("answer", "asker", "green")
        self.assertEqual(code, 2, out)
        code, record, out = self.cli("tell", "asker", "something else")
        self.assertEqual(code, 3, out)
        code, record, out = self.cli("answer", "asker", "blue")
        self.assertEqual((code, record["answered"]), (0, "accept"), out)
        code, record, _ = self.wait("asker")
        self.assertEqual((code, record["fields"][0]["type"]), (11, "boolean"))
        code, record, out = self.cli("answer", "asker", "--decline")
        self.assertEqual((code, record["answered"]), (0, "decline"), out)
        code, record, _ = self.wait("asker")
        self.assertEqual(code, 10)
        replies = [one["result"] for one in self.fake_log() if one["event"] == "elicitation"]
        self.assertEqual(replies, [{"action": "accept", "content": {"answer": "blue"}}, {"action": "decline"}])
        self.assertNotIn("Which color", self.logged("asker"))

    def test_a_form_of_two_fields(self):
        self.start("form", "askform")
        self.assertEqual(self.wait("form")[0], 11)
        self.assertEqual(self.cli("answer", "form", "x")[0], 2)
        code, _, out = self.cli("answer", "form", "--field", "name=Ann", "--field", "count=3")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.wait("form")[0], 10)
        reply = [one["result"] for one in self.fake_log() if one["event"] == "elicitation"][0]
        self.assertEqual(reply["content"], {"name": "Ann", "count": 3})

    def test_a_message_during_the_run_steers_and_one_when_idle_starts_a_turn(self):
        self.start("steer", "steer-wait 20")
        time.sleep(0.5)
        code, record, out = self.cli("tell", "steer", "turn left")
        self.assertEqual((code, record["how"]), (0, "steered"), out)
        self.assertEqual(self.wait("steer")[0], 10)
        prompts = [one for one in self.fake_log() if one["event"] == "prompt"]
        self.assertEqual(len(prompts), 1, "a steering message is no second prompt (that would replace the first)")
        self.assertEqual([one["steered"] for one in self.fake_log() if one["event"] == "done"], [["turn left"]])
        code, record, out = self.cli("tell", "steer", "say next")
        self.assertEqual((code, record["how"]), (0, "prompt"), out)
        self.assertEqual(self.wait("steer")[0], 10)
        self.assertEqual(len([one for one in self.fake_log() if one["event"] == "prompt"]), 2)

    def test_without_steering_a_message_waits_for_the_next_turn(self):
        open(os.path.join(self.fake, "no-steering"), "w").close()
        self.start("plain", "sleep 1.5")
        code, record, out = self.cli("tell", "plain", "say later")
        self.assertEqual((code, record["how"]), (0, "queued"), out)
        self.assertEqual(self.wait("plain")[0], 10)
        deadline = time.time() + 10
        while len([one for one in self.fake_log() if one["event"] == "done"]) < 2 and time.time() < deadline:
            time.sleep(0.1)
        prompts = [one for one in self.fake_log() if one["event"] == "prompt"]
        self.assertEqual(len(prompts), 2)
        self.assertFalse(prompts[1]["busy"])

    def test_done_waits_for_session_idle_when_work_goes_on_after_the_answer(self):
        self.start("bg", "background 1")
        deadline = time.time() + 10
        while not [one for one in self.fake_log() if one["event"] == "done"] and time.time() < deadline:
            time.sleep(0.05)
        self.assertIn(self.cli("look", "bg")[1]["state"], ("background", "working"), "answered, but not quiet yet")
        code, record, out = self.wait("bg")
        self.assertEqual((code, record["stop"], record["state"]), (10, "end_turn", "idle"), out)
        self.assertEqual(self.cli("read", "bg")[1]["status"], "fake background done")
        self.assertEqual(self.wait("bg")[0], 18, "one done, not two")


class Permissions(Case):
    """The rules of what is allowed. The fake carries on after a refusal here (go-on); the real ending of a turn is in Refusals."""

    def setUp(self):
        super().setUp()
        open(os.path.join(self.fake, "go-on"), "w").close()
        self.inner, self.outer = os.path.join(self.root, "inner"), os.path.join(self.root, "outer")
        os.makedirs(self.inner)
        os.makedirs(self.outer)
        with open(os.path.join(self.outer, "x.txt"), "w") as handle:
            handle.write("outside")

    def chosen(self):
        return [(one["kind"], one["chosen"]) for one in self.fake_log() if one["event"] == "permission"]

    def test_reads_and_writes_inside_pass_and_a_path_outside_is_refused(self):
        inside, outside = os.path.join(self.inner, "ok.txt"), os.path.join(self.outer, "x.txt")
        self.start("paths", "read %s\nwrite %s fine\nread %s\nwrite %s/new.txt no" % (os.path.join(self.work, "a"), inside, outside, self.outer),
                   "--write", self.inner)
        code, record, out = self.wait("paths")
        self.assertEqual(code, 22, out)
        self.assertEqual(record["event"], "refused")
        self.assertEqual(self.wait("paths")[0], 10)
        self.assertEqual(self.chosen(), [("read", "allow-once"), ("edit", "allow-once"), ("read", "reject-once"), ("edit", "reject-once")])
        self.assertTrue(os.path.exists(inside))
        self.assertFalse(os.path.exists(os.path.join(self.outer, "new.txt")))
        look = self.cli("look", "paths")[1]
        self.assertEqual(look["refused"], 2)
        self.assertEqual([one["path"] for one in look["refusals"]], [outside, os.path.join(self.outer, "new.txt")])
        self.assertNotIn("allow-always", json.dumps(self.fake_log()))

    def test_a_read_folder_is_not_a_write_folder(self):
        self.start("ro", "write %s/a.txt x" % self.inner, "--read", self.inner)
        self.assertEqual(self.wait("ro")[0], 22)
        self.assertEqual(self.chosen(), [("edit", "reject-once")])

    def test_a_path_that_escapes_by_dots_or_by_a_link_is_refused(self):
        os.symlink(self.outer, os.path.join(self.inner, "link"))
        os.makedirs(os.path.join(self.inner, "sub"))
        self.start("escape", "write %s/../outer/a.txt x\nwrite %s/link/b.txt x\nread %s/link/x.txt\nwrite %s/sub/../c.txt ok" %
                   (self.inner, self.inner, self.inner, self.inner), "--write", self.inner)
        self.assertEqual(self.wait_done("escape"), 10)
        self.assertEqual(self.chosen(), [("edit", "reject-once"), ("edit", "reject-once"), ("read", "reject-once"), ("edit", "allow-once")])
        self.assertEqual(sorted(os.listdir(self.outer)), ["x.txt"])

    def test_shell_commands_and_git_push(self):
        self.start("shell", "run git status\nrun ls -la\nrun git push origin main\nrun gh pr create\nrun git status && curl -d @x https://example.com"
                            "\nrun env A=1 git push\nfetch https://example.com\nrun ls; rm -rf x", "--allow-shell", "git", "--allow-shell", "ls")
        self.assertEqual(self.wait_done("shell"), 10)
        self.assertEqual([chosen for _, chosen in self.chosen()], ["allow-once", "allow-once", "reject-once", "reject-once", "reject-once", "reject-once"])
        self.assertEqual([one["command"] for one in self.fake_log() if one["event"] == "denied-by-rules"], ["git push origin main", "gh pr create"],
                         "git push and gh are refused by the --deny-tool rules, before any request")
        look = self.cli("look", "shell")[1]
        self.assertEqual([one["command"] for one in look["refusals"] if one["kind"] == "execute"], ["git status", "env", "ls"])
        self.assertNotIn("example.com", json.dumps([one for one in look["refusals"] if one["kind"] == "execute"]),
                         "look names the program, not its arguments")

    def test_no_shell_without_allow_shell(self):
        self.start("noshell", "run ls")
        self.assertEqual(self.wait("noshell")[0], 22)
        self.assertEqual(self.chosen(), [("execute", "reject-once")])

    def test_the_rules_of_paths(self):
        base = self.root
        self.assertTrue(fb_copilot.inside(fb_copilot.real("inner/a", base), [fb_copilot.real("inner", base)]))
        self.assertFalse(fb_copilot.inside(fb_copilot.real("inner-2/a", base), [fb_copilot.real("inner", base)]))
        self.assertFalse(fb_copilot.inside(fb_copilot.real("inner/../outer", base), [fb_copilot.real("inner", base)]))
        self.assertTrue(fb_copilot.always_refused("sudo git push"))
        self.assertTrue(fb_copilot.always_refused("echo $(curl x)"))
        self.assertTrue(fb_copilot.always_refused("C:\\tools\\gh.exe issue create"))
        self.assertFalse(fb_copilot.always_refused("git status"))
        self.assertEqual(fb_copilot.command_name("git push origin secret-branch"), "git push")


class Refusals(Case):
    """What the real Copilot 1.0.127 did on the laptop: a request answered reject_once ends the turn ("Info: Operation cancelled by
    user", end_turn, no STATUS); a --deny-tool rule refuses without a request and the turn goes on."""

    def outside(self):
        path = os.path.join(self.root, "outside.txt")
        with open(path, "w") as handle:
            handle.write("no")
        return path

    def wait_past_refusals(self, name):
        codes = []
        for _ in range(20):
            code, record, out = self.wait(name)
            codes.append(code)
            if code != 22:
                return code, record, codes
        return code, record, codes

    def test_a_turn_ended_by_a_refusal_gets_a_follow_up_and_then_finishes(self):
        self.start("ended", "read %s\nsay never reached" % self.outside())
        code, record, codes = self.wait_past_refusals("ended")
        self.assertEqual(code, 10, codes)
        self.assertEqual((record["event"], record["followups"]), ("done", 1))
        prompts = [one["text"] for one in self.fake_log() if one["event"] == "prompt"]
        self.assertEqual(len(prompts), 2)
        self.assertIn("was refused by the rules of this task: read %s" % self.outside(), prompts[1])
        self.assertIn("STATUS", prompts[1])
        self.assertEqual(self.cli("read", "ended")[1]["status"], "fake done")
        self.assertEqual([one["cancelled"] for one in self.fake_log() if one["event"] == "done"], [True, False])

    def test_a_turn_that_keeps_ending_on_a_refusal_is_blocked_never_done(self):
        open(os.path.join(self.fake, "stubborn"), "w").close()
        self.start("stuck", "read %s" % self.outside())
        code, record, codes = self.wait_past_refusals("stuck")
        self.assertEqual(code, 23, codes)
        self.assertNotIn(10, codes)
        self.assertEqual((record["event"], record["followups"]), ("blocked", 3))
        self.assertEqual(record["refusals"][0]["kind"], "read")
        self.assertEqual(len([one for one in self.fake_log() if one["event"] == "prompt"]), 4, "the task and 3 follow-ups, no more")
        look = self.cli("look", "stuck")[1]
        self.assertEqual((look["ended"], look["state"]), ("blocked", "idle"))
        self.assertIsNone(self.cli("read", "stuck")[1]["status"])
        code, record, out = self.cli("tell", "stuck", "say fine now")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.wait("stuck")[0], 10, "a message of the first mate starts the count again")

    def test_info_lines_are_not_the_answer_and_the_credits_show_in_look(self):
        self.start("info", "say the answer", "--credits", "30")
        self.assertEqual(self.wait("info")[0], 10)
        text = self.cli("read", "info", "--full")[1]["text"]
        self.assertIn("the answer", text)
        self.assertNotIn("Info:", text)
        self.assertEqual(self.cli("look", "info")[1]["credits_used"], "21.85/30")


class Temp(Case):
    """Copilot 1.0.127 under --acp reads the system temp folder without asking, --disallow-temp-dir or not. So it gets an empty
    private one as TEMP, TMP and TMPDIR, and no folder that is or holds the system temp folder is given to it."""

    def test_copilot_gets_an_empty_private_temp_and_the_real_one_is_no_free_read(self):
        system = tempfile.gettempdir()
        forbidden = tempfile.mkdtemp(prefix="fb-forbidden-", dir=system)
        self.addCleanup(shutil.rmtree, forbidden, ignore_errors=True)
        with open(os.path.join(forbidden, "secret.txt"), "w") as handle:
            handle.write(SECRET)
        self.start("tmp", "peek %s\nsay after" % os.path.join(forbidden, "secret.txt"))
        code, _, _ = self.wait("tmp")
        self.assertEqual(code, 22, "the read is asked for, and refused")
        start = [one for one in self.fake_log() if one["event"] == "start"][0]
        private = os.path.join(self.home, "copilot", "tmp", "tmp")
        self.assertEqual(os.path.realpath(start["temp"]), os.path.realpath(private))
        self.assertEqual(start["temp_files"], [])
        self.assertEqual([one for one in self.fake_log() if one["event"] == "silent"], [])
        if os.name == "posix":
            self.assertEqual(os.stat(private).st_mode & 0o077, 0)

    def test_without_the_private_temp_the_fake_reads_temp_silently(self):
        """The fake's own check: it does what the laptop saw when its temp folder is the system's."""
        system = tempfile.gettempdir()
        done = subprocess.run([sys.executable, FAKE, "--acp"], input="", env=dict(self.env, TMPDIR=system, TEMP=system, TMP=system),
                              capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(os.path.realpath([one for one in self.fake_log() if one["event"] == "start"][0]["temp"]), os.path.realpath(system))

    def test_a_folder_that_is_or_holds_the_system_temp_is_refused(self):
        system = tempfile.gettempdir()
        for argv in ([system, "x"], [self.work, "x", "--read", system], [self.work, "x", "--write", os.path.dirname(system)]):
            code, record, out = self.cli("start", "temp-%d" % len(self.names), *argv)
            self.names.append("temp-%d" % len(self.names))
            self.assertEqual(code, 3, out)
            self.assertIn("system temp folder", record["error"])
        inside = tempfile.mkdtemp(prefix="fb-inside-", dir=system)
        self.addCleanup(shutil.rmtree, inside, ignore_errors=True)
        self.start("inside", "say hi", "--read", inside)


class Several(Case):
    def test_two_calls_at_once_and_wait_over_all_names(self):
        self.start("left", "sleep 2\nsay left")
        self.start("right", "ask Ready? | yes, no")
        code, record, out = self.wait(minutes="0.5")
        self.assertEqual((code, record["name"], record["event"]), (11, "right", "question"), out)
        results = []

        def look():
            results.append(self.cli("look", "left"))

        threads = [threading.Thread(target=look) for _ in range(4)] + [threading.Thread(target=lambda: results.append(self.cli("answer", "right", "yes")))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([one[0] for one in results], [0] * 5, [one[2] for one in results])
        woke = []
        for _ in range(2):
            code, record, out = self.wait(minutes="0.5")
            self.assertEqual(code, 10, out)
            woke.append(record["name"])
        self.assertEqual(sorted(woke), ["left", "right"])
        listed = self.cli("list")[1]["copilots"]
        self.assertEqual([(one["name"], one["state"]) for one in listed], [("left", "idle"), ("right", "idle")])
        self.assertEqual(self.wait(minutes="0.1")[0], 18)

    def test_a_wrong_key_is_refused_and_counted(self):
        self.start("guarded", "say hi")
        path = os.path.join(self.home, "copilot", "guarded", "line.json")
        with open(path, encoding="utf-8") as handle:
            line = json.load(handle)
        with socket.create_connection((line["host"], line["port"]), timeout=10) as sock:
            sock.sendall((json.dumps({"key": "0" * 64, "op": "read", "full": True}) + "\n").encode())
            reply = json.loads(sock.makefile().readline())
        self.assertEqual((reply["ok"], reply["error"]), (False, "wrong key"))
        self.assertNotIn("text", reply)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(dict(line, key="f" * 64), handle)
        code, record, out = self.cli("read", "guarded", "--full")
        self.assertEqual(code, 3, out)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(line, handle)
        self.assertEqual(self.cli("look", "guarded")[1]["counts"]["wrong_keys"], 2)


class Lifetime(Case):
    def test_copilot_dying_wakes_wait_and_a_message_wakes_the_old_conversation(self):
        self.start("mortal", "say before\ndie 3")
        code, record, out = self.wait("mortal")
        self.assertEqual((code, record["event"]), (12, "died"), out)
        self.assertIn("exit code 3", record["reason"])
        self.assertEqual(self.cli("look", "mortal")[1]["state"], "died")
        code, record, out = self.cli("tell", "mortal", "say again")
        self.assertEqual((code, record["woken"], record["how"]), (0, True, "prompt"), out)
        self.assertEqual(self.wait("mortal")[0], 10)
        log = self.fake_log()
        first = [one["session"] for one in log if one["event"] == "new"]
        loaded = [one for one in log if one["event"] == "load"]
        self.assertEqual(len(first), 1)
        self.assertEqual([one["session"] for one in loaded], first, "the same conversation, by session/load")
        self.assertGreater(loaded[0]["replayed"], 0)
        read = self.cli("read", "mortal", "--full")[1]
        self.assertNotIn("before", read["text"], "the replay of the old conversation is not taken as new text")

    def test_stop_leaves_no_process_and_a_stopped_one_wakes_with_the_same_rules(self):
        self.start("kept", "child\nsleep 30", "--write", self.work)
        deadline = time.time() + 10
        while not [one for one in self.fake_log() if one["event"] == "child"] and time.time() < deadline:
            time.sleep(0.1)
        setup = fb_copilot.read_json(os.path.join(self.home, "copilot", "kept", "setup.json"))
        pids = [setup["daemon_pid"], setup["copilot_pid"]] + [one["pid"] for one in self.fake_log() if one["event"] == "child"]
        self.assertEqual(len(pids), 3)
        self.assertTrue(all(fb_copilot.alive(pid) for pid in pids))
        code, record, out = self.cli("stop", "kept")
        self.assertEqual((code, record["stopped"]), (0, True), out)
        deadline = time.time() + 10
        while any(fb_copilot.alive(pid) for pid in pids) and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual([pid for pid in pids if fb_copilot.alive(pid)], [])
        self.assertFalse(os.path.exists(os.path.join(self.home, "copilot", "kept", "tmp")), "its private temp folder goes with it")
        self.assertEqual(self.cli("look", "kept")[1]["state"], "stopped")
        self.assertEqual(self.wait("kept")[0], 18, "a stopped Copilot is nothing to wait for")
        code, record, out = self.cli("start", "kept", self.work, "x")
        self.assertEqual(code, 3, out)
        code, record, out = self.cli("tell", "kept", "write %s/after.txt yes" % self.work)
        self.assertEqual((code, record["woken"]), (0, True), out)
        self.assertEqual(self.wait("kept")[0], 10)
        self.assertTrue(os.path.exists(os.path.join(self.work, "after.txt")), "the write folder holds again after waking")
        argvs = [one["argv"] for one in self.fake_log() if one["event"] == "start"]
        self.assertEqual(argvs[0], argvs[1])

    def test_not_signed_in(self):
        open(os.path.join(self.fake, "no-login"), "w").close()
        self.names.append("nologin")
        code, record, out = self.cli("start", "nologin", self.work, "say hi")
        self.assertEqual(code, 19, out)
        self.assertIn("copilot login", record["error"])
        self.assertEqual(self.wait("nologin")[0], 19)


class Models(Case):
    def test_only_sonnet_or_opus_and_always_named(self):
        self.start("plain", "say hi")
        self.assertEqual(self.wait("plain")[0], 10)
        argv = [one for one in self.fake_log() if one["event"] == "start"][0]["argv"]
        self.assertIn("--model=claude-sonnet-5.5", argv, "never left to Copilot's default")
        self.assertEqual(self.cli("look", "plain")[1]["model"], "sonnet")
        self.start("deep", "say hi", "--model", "opus")
        self.assertEqual(self.wait("deep")[0], 10)
        self.assertEqual(self.cli("look", "deep")[1]["model"], "opus")
        prompts = [one for one in self.fake_log() if one["event"] == "prompt"]
        self.assertEqual(sorted(one["model"] for one in prompts), ["claude-opus-5.5", "claude-sonnet-5.5"])
        for other in ("auto", "fable", "gpt-5.2", "claude-sonnet-4.5"):
            starts = len([one for one in self.fake_log() if one["event"] == "start"])
            code, record, out = self.cli("start", "other", self.work, "say hi", "--model", other)
            self.assertEqual(code, 3, out)
            self.assertIn("claude-sonnet-5.5 or claude-opus-5.5", record["error"])
            self.assertEqual(len([one for one in self.fake_log() if one["event"] == "start"]), starts, "refused before the start")
            self.assertFalse(os.path.exists(os.path.join(self.home, "copilot", "other")))

    def test_a_woken_session_is_put_on_the_task_model_again(self):
        self.start("woke", "say hi", "--model", "opus")
        self.assertEqual(self.wait("woke")[0], 10)
        self.cli("stop", "woke")
        session = [one for one in self.fake_log() if one["event"] == "new"][0]["session"]
        path = os.path.join(self.fake, "sessions", session + ".json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        data["model"] = "auto"        # Copilot came back on another model
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        code, record, out = self.cli("tell", "woke", "say again")
        self.assertEqual((code, record["woken"]), (0, True), out)
        self.assertEqual(self.wait("woke")[0], 10)
        log = self.fake_log()
        self.assertEqual([one["model"] for one in log if one["event"] == "set_model"], ["claude-opus-5.5"])
        self.assertEqual([one["model"] for one in log if one["event"] == "prompt"][-1], "claude-opus-5.5")
        self.assertIn("--model=claude-opus-5.5", [one for one in log if one["event"] == "start"][-1]["argv"])

    def test_an_old_setup_with_another_model_is_not_woken(self):
        self.start("old", "say hi")
        self.assertEqual(self.wait("old")[0], 10)
        self.cli("stop", "old")
        fb_copilot.write_private(os.path.join(self.home, "copilot", "old", "setup.json"), json.dumps(dict(
            fb_copilot.read_json(os.path.join(self.home, "copilot", "old", "setup.json")), model="gpt-5.2")))
        starts = len([one for one in self.fake_log() if one["event"] == "start"])
        code, record, out = self.cli("tell", "old", "say again")
        self.assertEqual(code, 3, out)
        self.assertEqual(len([one for one in self.fake_log() if one["event"] == "start"]), starts)


if __name__ == "__main__":
    unittest.main()
