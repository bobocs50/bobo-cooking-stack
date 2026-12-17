#!/usr/bin/env python3
"""Tests of fb_copilot_window.py and copilot_window/extension.mjs against copilot_window/fake_sdk.mjs:
python test_fb_copilot_window.py (exit 0 or 1). No Copilot is started and nothing needs a login: `node extension.mjs` loads
the fake SDK through FB_COPILOT_SDK. What this does not prove: that the real SDK has these names and events (see the report
of the laptop trial)."""

import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fb_copilot_window.py")
EXTENSION = os.path.join(HERE, "copilot_window", "extension.mjs")
FAKE_SDK = os.path.join(HERE, "copilot_window", "fake_sdk.mjs")
NODE = shutil.which("node")
MARK = "[from the first mate] "


@unittest.skipUnless(NODE, "node is not installed")
class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fb-copilot-window-")
        self.home, self.fake = os.path.join(self.root, "fb"), os.path.join(self.root, "fake")
        self.extensions = os.path.join(self.root, "copilot", "extensions", "firstboat")
        os.makedirs(self.fake)
        self.session = "sess-%d-%d" % (os.getpid(), time.monotonic_ns() % 100000)
        self.env = dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_SDK_DIR=self.fake, FB_COPILOT_SDK=FAKE_SDK,
                        FAKE_SDK_SESSION_ID=self.session, FB_COPILOT_EXTENSIONS_DIR=self.extensions)
        self.windows = []
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(self.close_all)

    def close_all(self):
        for child in self.windows:
            if child.poll() is None:
                child.terminate()
            try:
                child.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate(timeout=5)
            except ValueError:            # communicate was called already
                pass

    def address(self):
        return os.path.join(self.home, "copilot-windows", self.session + ".json")

    def open_window(self):
        """node with the extension and the fake SDK, as a Copilot window with the extension loaded; ready when the fake
        has played the owner's earlier turn and the address file stands."""
        child = subprocess.Popen([NODE, EXTENSION], env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
        self.windows.append(child)
        deadline = time.time() + 20
        while time.time() < deadline:
            if os.path.exists(self.address()) and any(one["event"] == "ready" for one in self.fake_log()):
                return child
            if child.poll() is not None:
                self.fail("the extension ended: %r" % (child.communicate()[1],))
            time.sleep(0.05)
        self.fail("the extension wrote no address file")

    def control(self, **plan):
        with open(os.path.join(self.fake, "control.json"), "w", encoding="utf-8") as out:
            json.dump(plan, out)

    def fake_log(self):
        try:
            with open(os.path.join(self.fake, "sdk.log"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle if line.strip()]
        except FileNotFoundError:
            return []

    def cli(self, *argv, timeout=60):
        done = subprocess.run([sys.executable, SCRIPT] + list(argv), env=self.env, capture_output=True, encoding="utf-8",
                              timeout=timeout, stdin=subprocess.DEVNULL)
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        self.assertLessEqual(len(lines), 1, done.stdout)
        record = json.loads(lines[-1]) if lines else {}
        return done.returncode, record, done.stdout + done.stderr

    def key(self):
        with open(self.address(), encoding="utf-8") as handle:
            return json.load(handle)["key"]

    def until_idle(self):
        for _ in range(100):
            if self.cli("list")[1]["windows"][0]["state"] == "idle":
                return
            time.sleep(0.05)
        self.fail("the window stayed busy")


class Window(Case):
    def test_hello_and_list_show_nothing_of_the_conversation(self):
        self.open_window()
        code, record, out = self.cli("list")
        self.assertEqual(code, 0, out)
        self.assertEqual(record["windows"], [{"session": self.session, "state": "idle", "waiting": False}])
        self.assertNotIn("OWNER-PRIVATE", out)
        self.assertNotIn(self.key(), out)

    def test_say_returns_only_the_answer_and_is_marked_in_the_window(self):
        self.open_window()
        self.control(answer=["first part", "second part"], noise=True)
        code, record, out = self.cli("say", self.session, "how many open issues?")
        self.assertEqual(code, 0, out)
        self.assertEqual(record, {"ok": True, "session": self.session, "state": "done", "text": "first part\n\nsecond part"})
        self.assertNotIn("OWNER-PRIVATE", out)
        self.assertNotIn(self.key(), out)
        sends = [one["prompt"] for one in self.fake_log() if one["event"] == "send"]
        self.assertEqual(sends, [MARK + "how many open issues?"], "the owner sees in the window who wrote it")

    def test_the_owner_typing_in_between_ends_it_with_no_text(self):
        self.open_window()
        self.control(owner_types=True, delay=0.4, answer="NOT-FOR-THE-FIRST-MATE")
        code, record, out = self.cli("say", self.session, "check the build")
        self.assertEqual(code, 0, out)
        self.assertEqual(record["state"], "ended")
        self.assertEqual(record["ended"], "the owner typed in the window")
        self.assertNotIn("text", record)
        self.assertNotIn("OWNER-PRIVATE", out)
        self.assertNotIn("NOT-FOR-THE-FIRST-MATE", out)
        self.until_idle()
        code, record, out = self.cli("answer", self.session)
        self.assertEqual(code, 3, out)             # given once, then gone

    def test_timeout_then_answer_and_a_second_say_is_refused_meanwhile(self):
        self.open_window()
        self.control(delay=2, answer="late answer")
        code, record, out = self.cli("say", self.session, "slow one", "--wait", "0.2")
        self.assertEqual(code, 0, out)
        self.assertEqual(record["state"], "working")
        self.assertNotIn("text", record)
        self.assertTrue(self.cli("list")[1]["windows"][0]["waiting"])
        code, record, out = self.cli("say", self.session, "another")
        self.assertEqual(code, 3, out)
        self.assertIn("still waits", record["error"])
        code, record, out = self.cli("answer", self.session, "--wait", "10")
        self.assertEqual(code, 0, out)
        self.assertEqual((record["state"], record["text"]), ("done", "late answer"))
        self.assertEqual(self.cli("answer", self.session)[0], 3)
        self.assertEqual(len([one for one in self.fake_log() if one["event"] == "send"]), 1)

    def test_wrong_key_refused_and_counted(self):
        self.open_window()
        with open(self.address(), encoding="utf-8") as handle:
            line = json.load(handle)
        for key in ("0" * 64, "", line["key"][:-1]):
            with socket.create_connection((line["host"], line["port"]), timeout=10) as sock:
                sock.sendall((json.dumps({"key": key, "op": "say", "text": "x"}) + "\n").encode())
                reply = json.loads(sock.makefile().readline())
            self.assertEqual(reply, {"ok": False, "error": "wrong key", "code": 3})
        self.assertEqual(self.cli("say", self.session, "x")[0], 0)   # the real key still works
        with socket.create_connection((line["host"], line["port"]), timeout=10) as sock:
            sock.sendall((json.dumps({"key": line["key"], "op": "hello"}) + "\n").encode())
            self.assertEqual(json.loads(sock.makefile().readline())["wrong_keys"], 3)
        self.assertEqual(len([one for one in self.fake_log() if one["event"] == "send"]), 1, "a wrong key sends nothing")

    @unittest.skipIf(os.name == "nt", "file modes are POSIX")
    def test_the_address_file_is_the_owners_only_and_goes_at_the_end(self):
        child = self.open_window()
        self.assertEqual(stat.S_IMODE(os.stat(self.address()).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.address())).st_mode), 0o700)
        with open(self.address(), encoding="utf-8") as handle:
            line = json.load(handle)
        self.assertEqual(line["host"], "127.0.0.1")
        self.assertEqual((line["session"], line["pid"], len(line["key"])), (self.session, child.pid, 64))
        self.assertEqual(os.listdir(os.path.dirname(self.address())), [self.session + ".json"], "no other file")
        os.chmod(self.address(), 0o644)
        code, record, out = self.cli("say", self.session, "x")
        self.assertEqual(code, 3, out)
        self.assertNotIn(line["key"], out)
        os.chmod(self.address(), 0o600)
        child.terminate()
        child.wait(5)
        self.assertFalse(os.path.exists(self.address()))
        stdout, stderr = child.communicate()
        self.assertEqual((stdout, stderr), (b"", b""), "the extension prints nothing")

    def test_no_permission_answered_no_setting_touched(self):
        self.open_window()
        self.cli("say", self.session, "read the doc")
        events = self.fake_log()
        self.assertIn("permission_offered", [one["event"] for one in events])
        self.assertNotIn("permission_answered", [one["event"] for one in events])
        self.assertEqual([one for one in events if one["event"] == "touch"], [], "only id, on and send are used")
        self.assertEqual([one["options"] for one in events if one["event"] == "join"], [[]], "no handler given at join")
        self.assertEqual(sorted(one["name"] for one in events if one["event"] == "on"),
                         ["assistant.message", "session.idle", "user.message"])

    def test_a_closed_window_is_gone(self):
        child = self.open_window()
        with open(self.address(), encoding="utf-8") as handle:
            saved = handle.read()
        child.kill()                      # no clean end: the file stays behind
        child.wait(5)
        if not os.path.exists(self.address()):
            fd = os.open(self.address(), os.O_WRONLY | os.O_CREAT, 0o600)
            with os.fdopen(fd, "w") as out:
                out.write(saved)
        code, record, out = self.cli("list")
        self.assertEqual(code, 5, out)
        self.assertNotIn("gone", record)
        self.assertFalse(os.path.exists(self.address()), "its process is dead: the file and its key go")
        self.assertEqual(self.cli("say", self.session, "x")[0], 5)

    def test_a_window_that_does_not_answer_but_whose_process_lives_is_kept(self):
        os.makedirs(os.path.dirname(self.address()), mode=0o700)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        fd = os.open(self.address(), os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump({"host": "127.0.0.1", "port": port, "key": "k" * 64, "pid": os.getpid(), "session": self.session}, out)
        code, record, out = self.cli("say", self.session, "x")
        self.assertEqual(code, 5, out)
        self.assertTrue(os.path.exists(self.address()))
        self.assertEqual(self.cli("list")[1]["gone"], [self.session])

    def test_the_extension_drops_dead_files_of_other_windows_at_its_start(self):
        folder = os.path.dirname(self.address())
        os.makedirs(folder, mode=0o700)
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        for name, pid in (("dead-one.json", dead.pid), ("living-one.json", os.getpid())):
            fd = os.open(os.path.join(folder, name), os.O_WRONLY | os.O_CREAT, 0o600)
            with os.fdopen(fd, "w") as out:
                json.dump({"host": "127.0.0.1", "port": 1, "key": "k" * 64, "pid": pid}, out)
        self.open_window()
        self.assertEqual(sorted(os.listdir(folder)), sorted(["living-one.json", self.session + ".json"]))


class NotOn(Case):
    def test_nothing_installed_or_on_is_one_plain_line(self):
        for argv in (["list"], ["say", "some-session", "hi"]):
            done = subprocess.run([sys.executable, SCRIPT] + argv, env=self.env, capture_output=True, encoding="utf-8", timeout=60)
            self.assertEqual(done.returncode, 5, done.stdout)
            self.assertEqual(done.stdout.count("\n"), 1)
            self.assertIn("the firstboat extension is not installed (fb_copilot_window.py install) or extensions are not turned "
                          "on in Copilot", json.loads(done.stdout)["error"])

    def test_bad_session_id(self):
        self.assertEqual(self.cli("say", "../x", "hi")[0], 2)


class Install(Case):
    def test_install_needs_yes_and_remove_takes_only_its_own(self):
        code, record, out = self.cli("install")
        self.assertEqual(code, 3, out)
        self.assertIn("install --yes", record["command"])
        self.assertIn("remove", record["does"])
        self.assertFalse(os.path.exists(self.extensions), "nothing changed")
        self.assertFalse(self.cli("status")[1]["installed"])
        code, record, out = self.cli("install", "--yes")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.extensions, "extension.mjs"), "rb") as a, open(EXTENSION, "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(os.listdir(self.extensions), ["extension.mjs"])
        status = self.cli("status")[1]
        self.assertTrue(status["installed"] and status["up_to_date"])
        other = os.path.join(self.extensions, "owners-note.txt")
        with open(other, "w") as out_file:
            out_file.write("mine")
        code, record, out = self.cli("remove")
        self.assertEqual((code, record["removed"]), (0, ["extension.mjs"]), out)
        self.assertEqual(os.listdir(self.extensions), ["owners-note.txt"])
        os.remove(other)
        self.cli("install", "--yes")
        self.cli("remove")
        self.assertFalse(os.path.exists(self.extensions))
        # no Copilot setting anywhere near: install wrote only inside its folder
        self.assertEqual(os.listdir(os.path.join(self.root, "copilot", "extensions")), [])


class RealNames(Case):
    def test_the_import_is_the_one_of_copilot_cli(self):
        with open(EXTENSION, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('const SDK_SPECIFIER = "@microsoft/copilot-sdk/extension";', text)
        self.assertNotIn("@github/copilot-sdk", text)
        self.assertIn("session.sessionId", text)

    def test_the_extensions_folder_follows_copilot_home(self):
        env = {key: value for key, value in self.env.items() if key not in ("FB_COPILOT_EXTENSIONS_DIR", "COPILOT_HOME")}
        code = "import fb_copilot_window as w; print(w.extensions_dir())"
        def folder(**more):
            done = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=dict(env, **more), capture_output=True, encoding="utf-8",
                                  check=True)
            return done.stdout.strip()
        self.assertEqual(folder(HOME=self.root), os.path.join(self.root, ".copilot", "extensions", "firstboat"))
        own = os.path.join(self.root, "chome")
        self.assertEqual(folder(HOME=self.root, COPILOT_HOME=own), os.path.join(own, "extensions", "firstboat"))

    def test_a_skill_autopilot_or_a_sub_agent_is_not_the_owner_and_their_text_is_not_the_answer(self):
        self.open_window()
        self.control(injected=True, subagent=True, delay=0.6, answer="the main answer", own_source="user")
        code, record, out = self.cli("say", self.session, "count them")
        self.assertEqual(code, 0, out)
        self.assertEqual((record["state"], record["text"]), ("done", "the main answer"), out)
        for word in ("SKILL-TEXT", "SUBAGENT-TEXT", "OWNER-PRIVATE"):
            self.assertNotIn(word, out)

    def test_an_aborted_turn_says_so(self):
        self.open_window()
        self.control(aborted=True, answer="half")
        code, record, out = self.cli("say", self.session, "count them")
        self.assertEqual((code, record["state"]), (0, "aborted"), out)
        self.assertIn("aborted", record["note"])

    def test_the_owner_sees_a_start_line_and_a_failed_join_leaves_one_line_on_stderr(self):
        self.open_window()
        deadline = time.time() + 5
        while not [one for one in self.fake_log() if one["event"] == "session_log"] and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual([one["text"] for one in self.fake_log() if one["event"] == "session_log"],
                         ["The first mate can write to this window."])
        done = subprocess.run([NODE, EXTENSION], env=dict(self.env, FAKE_SDK_FAIL="1"), capture_output=True, encoding="utf-8",
                              timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(done.stdout, "", "nothing on stdout: it is the line to the CLI")
        self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
        self.assertIn("could not join the session", done.stderr)


if __name__ == "__main__":
    unittest.main()
