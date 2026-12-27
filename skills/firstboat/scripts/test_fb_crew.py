#!/usr/bin/env python3
"""Tests of fb_crew.py through the fake boat, with real bash, tmux and git and the fake claude. python test_fb_crew.py"""

import contextlib
import glob
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_boat  # noqa: E402
import fb_common  # noqa: E402
import fb_crew  # noqa: E402
import fb_fake_boat  # noqa: E402
import fb_fake_claude  # noqa: E402
import fb_land  # noqa: E402
import fb_send  # noqa: E402
import fb_task  # noqa: E402
import fb_task_inbox  # noqa: E402
import run_tests  # noqa: E402

FAKE = os.path.join(HERE, "fb_fake_boat.py")
SECRET = "ghp_" + "a1B2c3D4" * 4


class Case(unittest.TestCase):
    """One laptop (state, project demo on branch main) and one fake boat service whose template holds the fake claude."""
    needs_screen = True    # its tests start the fake claude in tmux

    def setUp(self):
        if self.needs_screen and fb_fake_boat.NO_TMUX:
            self.skipTest(fb_fake_boat.NO_TMUX)
        if not fb_fake_boat.bash():
            self.skipTest("the fake boat needs bash to run commands (on Windows: Git's)")
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fbcrew"))
        self.addCleanup(lambda: self.assertTrue(fb_land.remove_folder(self.root)))   # also git's write-protected files on Windows
        self.fake, self.repo = os.path.join(self.root, "fake"), os.path.join(self.root, "demo")
        template = os.path.join(self.root, "template")
        os.makedirs(self.fake)
        fb_fake_claude.install(template)
        os.makedirs(os.path.join(template, ".claude"))
        # like an Ubuntu boat: a login shell has ~/.local/bin on its PATH when that folder exists
        self.put(os.path.join(template, ".profile"), 'if [ -d "$HOME/.local/bin" ]; then PATH="$HOME/.local/bin:$PATH"; fi\n')
        self.put(os.path.join(template, ".claude", ".credentials.json"), "{}")    # the probe only asks whether it is there
        with open(os.path.join(self.fake, "snapshots.json"), "w") as handle:
            json.dump({"firstboat": template}, handle)
        new = {"FIRSTBOAT_HOME": os.path.join(self.root, "state"), "FAKE_BOAT_DIR": self.fake, "BOAT_BIN": FAKE, "FIRSTBOAT_PAUSE": "0",
               "GIT_CONFIG_GLOBAL": os.path.join(self.root, "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
        old = {name: os.environ.get(name) for name in new}
        os.environ.update(new)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()])
        self.addCleanup(self.end_boats)
        with open(new["GIT_CONFIG_GLOBAL"], "w") as handle:
            handle.write("[user]\n name = Owner\n email = owner@example.invalid\n")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        self.commit("a.txt", "one\n")
        self.add_task("fix")
        waits = fb_crew.START_WAIT, fb_crew.POLL
        fb_crew.START_WAIT, fb_crew.POLL = 15.0, 0.1
        self.addCleanup(lambda: (setattr(fb_crew, "START_WAIT", waits[0]), setattr(fb_crew, "POLL", waits[1])))

    def end_boats(self):
        for ident, box in self.boats().items():
            if not ident.startswith("deleted-"):
                subprocess.run([sys.executable, FAKE, "delete", ident, "--yes", "--json"], stdout=subprocess.DEVNULL)

    # small helpers
    def git(self, *args, cwd=None):
        return subprocess.run(["git"] + list(args), cwd=cwd or self.repo, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8").stdout.strip()

    def commit(self, name, text):
        self.put(os.path.join(self.repo, name), text)
        self.git("add", name)
        self.git("commit", "-q", "-m", "add " + name)
        return self.git("rev-parse", "HEAD")

    def put(self, path, text):
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def add_task(self, slug, kind="ship"):
        with fb_common.change() as state:
            state["projects"]["demo"] = {"path": self.repo, "allowed": fb_common.stamp(), "words": "yes, demo may go"}
            state["settings"].update(boat=FAKE, limit=1000.0)
            state["tasks"].append({"slug": slug, "kind": kind, "project": "demo", "state": "waiting", "ask": "x", "steps": ["x"],
                                   "out_of_scope": [], "done_when": "x", "proof": "true", "waits_on": [], "boat": None, "commit": None,
                                   "history": [], "created": fb_common.stamp()})
        fb_common.write_text(fb_task.brief_path(slug), "the brief of %s\n" % slug)

    def boats(self):
        try:
            with open(os.path.join(self.fake, "boats.json"), encoding="utf-8") as handle:
                return json.load(handle)
        except FileNotFoundError:
            return {}

    def calls(self, *start):
        with open(os.path.join(self.fake, "calls.jsonl"), encoding="utf-8") as handle:
            rows = [[word for word in json.loads(line) if word not in ("--json", "--no-update")] for line in handle]
        return [row for row in rows if row[:len(start)] == list(start)]

    def fault(self, command, kind, times=1):
        self.put(os.path.join(self.fake, "faults.json"), json.dumps([{"on": command, "kind": kind, "times": times}]))

    def home(self, *parts):
        return os.path.join(self.fake, "boxes", self.boat()["id"], "home", *parts)

    def work(self):
        return self.home("work", "demo")

    def boat(self):
        return fb_common.load()["boats"][0]

    def task(self, slug="fix"):
        return fb_common.find_task(fb_common.load(), slug)

    def log(self, event):
        with open(self.home("claude.log"), encoding="utf-8") as handle:
            return [row for row in map(json.loads, handle) if row["event"] == event]

    def bells(self):
        return [row["text"] for row in self.log("doorbell")]

    def message(self, number=None):
        """The text of a message in the boat's inbox, handled or not: this number, or the newest."""
        folder = self.home("firstboat", "inbox", self.boat()["task"])
        paths = sorted(fb_task_inbox.records(folder) + fb_task_inbox.records(os.path.join(folder, "handled")), key=os.path.basename)
        return fb_task_inbox.body(paths[-1] if number is None else paths[number - 1])

    def waiting(self):
        return [os.path.basename(path) for path in fb_task_inbox.records(self.home("firstboat", "inbox", self.boat()["task"]))]

    def until(self, check, what):
        end = time.time() + 10
        while time.time() < end:
            with contextlib.suppress(OSError, ValueError):
                if check():
                    return
            time.sleep(0.05)
        self.fail("did not happen: " + what)

    def say(self, *lines):
        """Lines typed straight into the fake claude; returns when all were handled."""
        target, want = "tmux send-keys -t =boat-1: ", len(self.log("done")) + len(lines)
        fb_boat.Client().exec(self.boat()["id"], "; ".join("%s -l -- %s; %s Enter" % (target, shlex.quote(line), target) for line in lines))
        self.until(lambda: len(self.log("done")) == want, lines[-1])

    def refused(self, code, function, *args, **kw):
        with self.assertRaises(fb_common.FirstboatError) as caught:
            function(*args, **kw)
        self.assertEqual(caught.exception.code, code, caught.exception)
        return caught.exception

    def start(self, slug="fix"):
        return fb_crew.dispatch(slug)

    def finish(self):
        self.say("commit new.txt", "write-report Outcome: fine")

    def swap_bundle(self, make):
        """The boat hands out another result.bundle than the one it built: make(path) rewrites it on the way."""
        client = fb_boat.Client()
        real = client.get

        def get(ident, remote, local):
            real(ident, remote, local)
            if remote.endswith("result.bundle"):
                make(local)
        client.get = get
        return client


class Screen(unittest.TestCase):
    TRUST = "Accessing workspace:\n\n /home/user/work/demo\n\n %s No, exit\n %s Yes, I trust this folder\n\n enter to confirm · esc to cancel\n"
    TRUST_NEW = "Trust this folder?\n\n /home/user/work/demo\n\n Files here can run code without asking. Learn more\n\n %s No, exit\n %s Yes, I trust this folder\n\n enter to confirm · esc to cancel\n"
    BOX = "─" * 60 + "\n❯ %s\n" + "─" * 60 + "\n  ⏵⏵ auto mode on (shift+tab to cycle)\n"

    def test_what_a_screen_shows(self):
        for pane, kind in ((self.TRUST % ("❯", " "), ("trust", False)), (self.TRUST % (" ", "❯"), ("trust", True)),
                           (self.TRUST_NEW % ("❯", " "), ("trust", False)), (self.TRUST_NEW % (" ", "❯"), ("trust", True)),
                           ("Trust this folder?\n ❯ 1. Yes\n   2. No\n esc to cancel", ("other", False)),
                           ("WARNING: Bypass Permissions mode\n ❯ 1. No, exit\n   2. Yes, I accept\n Enter to confirm", ("bypass", False)),
                           ("WARNING: Bypass Permissions mode\n   1. No, exit\n ❯ 2. Yes, I accept\n Enter to confirm", ("bypass", True)),
                           (" Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel", ("other", False)),
                           ("Select login method:\n ❯ 1. Claude account\n   2. Console", ("other", False)),
                           ("Accessing workspace:\n ❯ 1. Yes\n   2. No\n esc to cancel", ("other", False)),
                           (self.BOX % "", ("ready", False)), (self.BOX % "1. Yes", ("ready", False)),
                           ("I said: enter to confirm\n" + self.BOX % "", ("ready", False)),
                           ("", ("", False)), ("Starting ...", ("", False))):
            self.assertEqual(fb_crew.screen(pane), kind, pane)


    def test_the_measured_screens(self):
        """tell reads the screens measured from 46 to 140 columns (screens_fixture.py): the question, the input box, the message above it."""
        import screens_fixture
        typed = "A message from firstboat is in ~/firstboat/message-0123456789.md. Read it and follow it."
        sent = "Start `sleep 900` with the Bash tool with run_in_background true. Do not wait for it. Then run `sleep 40` in the foreground and say ok."
        for name, does, width, rows in screens_fixture.measured():
            styled = "\n".join(rows)
            kind = name.split("_")[0]
            self.assertEqual({"trust": ("trust", False), "trust20": ("trust", False), "trustfolder": ("trust", False),
                              "trustfolder20": ("trust", False), "dialog": ("other", False),
                              "dialog20": ("other", False), "workflow": ("other", False), "workflow20": ("other", False)}.get(kind, ("ready", False)), fb_crew.screen(styled), name)
            if does == fb_common.ASKS:
                self.assertIsNone(fb_crew.input_box(styled), name)
            else:
                self.assertEqual(fb_crew.squeezed(typed) if kind == "typed" else "", fb_crew.squeezed(fb_crew.input_box(styled)), name)
            if name.startswith("work_1shell"):
                self.assertEqual(1, len(fb_crew.said(styled, sent)), name)
            if kind in ("trust", "trustfolder"):   # the mark moved to yes, as Down does it
                yes = fb_common.plain(styled).replace("❯ No, exit", "  No, exit").replace("  Yes, I trust", "❯ Yes, I trust")
                self.assertEqual(("trust", True), fb_crew.screen(yes), name)

class OpenDialog(unittest.TestCase):
    """Which dialog a screen shows, and whether the cursor stands on the option that the watcher may take."""
    WORKFLOW = ("─" * 60 + "\n Run a dynamic workflow?\n\n  One agent says ok\n\n  Dynamic workflows can use a lot of tokens quickly by running many\n"
                "  subagents in parallel. Stop a running workflow at any time with /workflows.\n\n  ❯ 1. Yes, run it\n    2. View raw script\n    3. No\n\n"
                "  tab to amend · ctrl+x r to report unwanted prompt · esc to cancel\n")

    def seen(self, pane):
        found = fb_crew.open_dialog(pane)
        return found and (found["name"], found["ready"])

    def test_the_measured_screens(self):
        import screens_fixture
        for name, does, width, rows in screens_fixture.measured():
            expected = None if does != fb_common.ASKS else ("workflow", "second" not in name) if name.startswith("workflow") else ("other", False)
            self.assertEqual(expected, self.seen("\n".join(rows)), name)

    def test_the_words_the_owner_saw(self):
        self.assertEqual(("workflow", True), self.seen(self.WORKFLOW))
        saved = self.WORKFLOW.replace("    2. View raw script\n    3. No", "    2. Yes, and don't ask again for audit in\n       /home/user/work/demo\n    3. View raw script\n    4. No")
        self.assertEqual(("workflow", True), self.seen(saved), "a saved workflow has one option more")

    def test_a_cursor_on_another_option_is_not_ready(self):
        off = self.WORKFLOW.replace("❯ 1.", "  1.")
        for option in ("  2. View", "  3. No"):
            self.assertEqual(("workflow", False), self.seen(off.replace(option, "❯ " + option.strip())), option)
        self.assertEqual(("workflow", False), self.seen(off), "no cursor at all")

    def test_words_that_are_only_quoted(self):
        box = "─" * 60 + "\n❯ %s\n" + "─" * 60 + "\n  ⏵⏵ auto mode on (shift+tab to cycle)\n"
        self.assertIsNone(self.seen(self.WORKFLOW + box % ""), "in the talk")
        self.assertIsNone(self.seen(box % self.WORKFLOW.replace("─", "").strip().replace("\n", "\n  ")), "in the input box")
        quoted = "─" * 60 + "\n Bash command\n\n   echo '" + self.WORKFLOW.replace("─", "").strip()
        for end in ("'\n\n Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n esc to cancel", "'\n\n Do you want to proceed?\n   1. Yes\n ❯ 2. No\n\n esc to cancel",
                    "'\n\n Do you want to proceed?\n   1. Yes\n   2. No\n\n esc to cancel"):
            self.assertEqual(("other", False), self.seen(quoted + end), "in a permission question")
        for gone in ("Dynamic workflows can use a lot of tokens", "1. Yes, run it", "3. No"):
            self.assertNotEqual(("workflow", True), self.seen(self.WORKFLOW.replace(gone, "")), "without " + gone)


class Accept(Case):
    """The key goes to the boat's own screen (fb_crew.accept), through the fake boat."""

    def setUp(self):
        super().setUp()
        fb_boat.start_boat("fix", fb_boat.Client())
        os.makedirs(self.home(".fake_claude"), exist_ok=True)
        self.put(self.home(".fake_claude", "no-setting"), "")
        self.start()
        self.saved = []

    def accept(self):
        return fb_crew.accept(fb_boat.Client(), self.boat(), self.saved.append)

    def answers(self):
        return [row["answer"] for row in self.log("dialog") if row["dialog"] != "trust"]

    def keys(self, *names):
        for name in names:
            fb_crew.press(fb_boat.Client(), self.boat(), name)
            time.sleep(0.3)

    def test_enter_is_pressed_once_and_the_dialog_is_gone(self):
        fb_crew.tell("boat-1", "workflow")
        done = self.accept()
        self.assertEqual((done["pressed"], done["gone"], self.answers()), (True, True, ["1. Yes, run it"]))
        self.assertEqual(len(self.saved), 1, "noted before the key")
        self.assertIn("workflow runs", done["pane"])
        self.assertFalse(self.accept()["pressed"], "nothing is open now")
        self.assertEqual((self.answers(), self.log("line")[-1]["text"]), (["1. Yes, run it"], "workflow"))

    def test_a_cursor_on_another_option_gets_no_key(self):
        fb_crew.tell("boat-1", "workflow")
        for down in (1, 2):
            self.keys("Down")
            self.assertEqual((self.accept()["pressed"], self.answers(), self.saved), (False, [], []), down)

    def test_another_dialog_gets_no_key(self):
        fb_crew.tell("boat-1", "dialog")
        self.assertEqual((self.accept()["pressed"], self.answers(), self.saved), (False, [], []))

    def test_a_cursor_that_moves_between_the_look_and_the_key_gets_no_key(self):
        fb_crew.tell("boat-1", "workflow")
        client, moved = fb_boat.Client(), []
        real = client.exec

        def exec_(ident, script, **more):
            if "send-keys" in script and not moved:
                moved.append(1)
                self.keys("Down")
            return real(ident, script, **more)
        client.exec = exec_
        done = fb_crew.accept(client, self.boat(), self.saved.append)
        self.assertEqual((moved, done["pressed"], self.answers()), ([1], False, []))

    def test_a_key_that_is_lost_is_not_pressed_again(self):
        fb_crew.tell("boat-1", "workflow")
        self.put(self.home(".fake_claude", "lost-enter"), "")
        with mock.patch.object(fb_crew, "GONE_TRIES", 2):
            done = self.accept()
        self.assertEqual((done["pressed"], done["gone"], self.answers()), (True, False, []))


class Send(Case):
    needs_screen = False

    def test_a_project_that_is_not_allowed_sends_nothing(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        before = len(self.calls("exec"))
        with fb_common.change() as state:
            del state["projects"]["demo"]
        for command in ("send", "dispatch"):
            done = subprocess.run([sys.executable, os.path.join(HERE, "fb_crew.py"), command, "--task", "fix"],
                                  stdout=subprocess.PIPE, encoding="utf-8")
            self.assertEqual(done.returncode, 3, done.stdout)
            self.assertFalse(json.loads(done.stdout)["ok"])
        self.assertEqual(self.calls("files", "put"), [])
        self.assertEqual(len(self.calls("exec")), before)

    def test_only_the_committed_base_branch_goes_to_the_boat(self):
        self.git("tag", "v1")
        self.git("branch", "private")
        self.put(os.path.join(self.repo, "a.txt"), "uncommitted-words\n")
        self.git("stash")
        self.put(os.path.join(self.repo, "a.txt"), "uncommitted-words\n")
        self.put(os.path.join(self.repo, "notes.env"), "untracked-words\n")
        base = self.git("rev-parse", "main")
        fb_boat.start_boat("fix", fb_boat.Client())
        result = fb_crew.send("fix")
        self.assertEqual((result["project_sent"], result["brief_sent"], result["not_sent"]), (True, True, 2))
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.work()), base)
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD", cwd=self.work()), "fb/fix")
        self.assertEqual(self.git("remote", cwd=self.work()), "")
        self.assertEqual(sorted(self.git("for-each-ref", "--format=%(refname)", cwd=self.work()).split()), ["refs/heads/fb/fix", "refs/heads/main"])
        self.assertEqual(self.git("status", "--porcelain", cwd=self.work()), "")
        self.assertFalse(os.path.exists(os.path.join(self.work(), "notes.env")))
        with open(os.path.join(self.work(), "a.txt")) as handle:
            self.assertEqual(handle.read(), "one\n")
        found = subprocess.run(["grep", "-rE", "uncommitted-words|untracked-words", self.home()], stdout=subprocess.PIPE)
        self.assertEqual(found.stdout, b"")
        self.assertEqual(self.boat()["work"]["base_commit"], base)
        self.assertEqual(self.git("config", "--local", "user.email", cwd=self.work()), "owner@example.invalid")    # the owner's, from the laptop
        self.assertEqual(glob.glob(os.path.join(fb_common.home(), "bundles", "*")), [])

    # ---- the commits of a boat are signed with the owner's git name and address
    def who(self):
        return (self.git("config", "--local", "user.name", cwd=self.work()), self.git("config", "--local", "user.email", cwd=self.work()))

    def test_the_boat_gets_the_owners_name_and_address_in_that_repository_only(self):
        self.git("config", "user.name", "Ada Lovelace")
        self.git("config", "user.email", "ada@mail.example.invalid")
        self.git("config", "core.hooksPath", "/laptop/hooks")      # nothing else of the laptop's git config goes along
        self.git("config", "alias.zz", "status")
        result = fb_crew.dispatch("fix")
        self.assertEqual(self.who(), ("Ada Lovelace", "ada@mail.example.invalid"))
        self.assertNotIn("warning", result)
        local = self.git("config", "--local", "--list", cwd=self.work())
        self.assertNotIn("hooksPath", local)
        self.assertNotIn("alias.zz", local)
        self.assertEqual(self.boat()["name"], "boat-1")             # which boat made a commit stays known: the state has it
        self.assertNotIn("global", subprocess.run(["git", "config", "--global", "--list"], cwd=self.work(), capture_output=True, text=True,
                                                 env=dict(os.environ, GIT_CONFIG_GLOBAL=os.path.join(self.root, "boatglobal"))).stdout)

    def test_a_name_with_quotes_and_an_umlaut_arrives_as_it_is(self):
        name = "Zoë \"Q\" O'Neil $(x) `y` \\"
        self.git("config", "user.name", name)
        self.git("config", "user.email", "zoe+git@mail.example.invalid")
        fb_crew.dispatch("fix")
        self.assertEqual(self.who(), (name, "zoe+git@mail.example.invalid"))

    def one_missing(self, line):
        fb_common.write_text(os.path.join(self.root, "gitconfig"), "[user]\n" + line + "\n")
        result = fb_crew.dispatch("fix")
        self.assertEqual(self.who(), ("boat-1", "boat-1@firstboat.invalid"))    # the old name and address of the boat
        self.assertIn("warning", result)
        self.assertNotIn("Only Name", json.dumps(result))
        self.assertNotIn("only-address", json.dumps(result))
        self.assertNotIn("@", result["warning"])

    def test_a_missing_name_keeps_the_boats_own_and_warns_without_the_address(self):
        self.one_missing(" email = only-address@mail.example.invalid")

    def test_a_missing_address_keeps_the_boats_own_and_warns_without_the_name(self):
        self.one_missing(" name = Only Name")

    def test_the_address_is_in_no_output_log_or_state(self):
        self.git("config", "user.name", "Ada Lovelace")
        self.git("config", "user.email", "ada-secret@mail.example.invalid")
        out = json.dumps(fb_crew.dispatch("fix")) + json.dumps(fb_crew.base("fix"))
        self.assertNotIn("ada-secret", out)
        found = subprocess.run(["grep", "-rl", "--exclude=config", "ada-secret", self.home()], stdout=subprocess.PIPE)    # the boat's own git config holds it, as it must
        self.assertEqual(found.stdout, b"")
        with open(os.path.join(self.fake, "calls.jsonl"), encoding="utf-8") as handle:
            self.assertNotIn("ada-secret", handle.read())          # no command line of the boat program holds it

    def test_a_running_boat_gets_the_name_with_the_next_send_and_with_the_base(self):
        fb_crew.dispatch("fix")
        self.assertEqual(self.who()[0], "Owner")
        self.git("config", "user.name", "Ada Two")
        fb_crew.send("fix")
        self.assertEqual(self.who()[0], "Ada Two")
        self.git("config", "user.name", "Ada Three")
        self.commit("b.txt", "base two\n")
        self.assertTrue(fb_crew.base("fix")["sent"])
        self.assertEqual(self.who()[0], "Ada Three")

    def test_a_second_send_keeps_the_crewmates_work(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        fb_crew.send("fix")
        self.put(os.path.join(self.work(), "a.txt"), "half done\n")
        self.commit("b.txt", "newer base\n")
        fb_common.write_text(fb_task.brief_path("fix"), "a longer brief\n")
        before = self.boat()["work"]
        result = fb_crew.send("fix")
        self.assertEqual((result["project_sent"], result["brief_sent"]), (False, True))
        with open(os.path.join(self.work(), "a.txt")) as handle:
            self.assertEqual(handle.read(), "half done\n")
        with open(self.home("firstboat", "brief.md")) as handle:
            self.assertEqual(handle.read(), "a longer brief\n")
        with fb_common.change() as state:
            state["boats"][0]["work"] = None    # the answer of the first send was lost
        fb_crew.send("fix")
        self.assertEqual(self.boat()["work"], before)

    def test_a_detached_head_and_a_foreign_folder_are_refused(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        os.makedirs(self.work())
        self.refused(3, fb_crew.send, "fix")
        os.rmdir(self.work())
        self.git("checkout", "-q", "--detach")
        self.refused(3, fb_crew.send, "fix")
        self.assertEqual(self.calls("files", "put"), [])


    def test_a_tag_or_branch_with_the_same_name_does_not_matter(self):
        self.git("checkout", "-q", "-b", "heads/main")
        self.commit("private.txt", "PRIVATE")
        self.git("checkout", "-q", "main")
        self.git("tag", "main")
        fb_boat.start_boat("fix", fb_boat.Client())
        fb_crew.send("fix")
        self.assertEqual(self.boat()["work"]["base"], "main")
        self.assertFalse(os.path.exists(os.path.join(self.work(), "private.txt")))

    def test_the_boats_word_about_the_base_is_not_taken(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        self.git("branch", "private")
        fb_crew.send("fix")
        with fb_common.change() as state:
            state["boats"][0]["work"] = None
        self.git("config", "firstboat.base", "private", cwd=self.work())
        self.refused(3, fb_crew.send, "fix")
        self.assertIsNone(self.boat()["work"])

    def test_what_is_sent_is_noted_before_it_goes(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        self.fault("files put", "cut")
        self.refused(5, fb_crew.send, "fix")
        self.assertEqual(self.boat()["sending"], {"base": "main", "base_commit": self.git("rev-parse", "main"), "branch": "fb/fix"})

    def test_a_branch_in_the_way_is_refused_before_a_boat_is_paid_for(self):
        for name in ("fb", "fb/fix/old"):
            self.git("branch", name)
            self.assertIn(name, str(self.refused(3, fb_crew.dispatch, "fix")))
            self.git("branch", "-D", name)
        self.git("checkout", "-q", "-b", "fb")
        self.refused(3, fb_crew.dispatch, "fix")
        self.assertEqual(self.boats(), {})

    def test_a_temporary_file_that_cannot_be_removed_is_no_failure(self):
        def held(path):
            raise PermissionError(13, "held by a virus scanner", path)
        with mock.patch.object(fb_crew.os, "remove", held):
            with fb_crew.transit("x") as path:
                self.put(path, "x")
        os.remove(path)

    def test_a_login_at_the_cut_is_hidden(self):
        client = mock.Mock()
        client.exec.return_value = (1, "", "x" * 50 + " " + SECRET + " " + "y" * 580)
        error = self.refused(5, fb_crew.run, client, {"id": "bx_1", "name": "boat-1"}, "true", "it")
        self.assertNotIn(SECRET[-10:], str(error))

    def test_a_usage_error_repeats_no_value(self):
        done = subprocess.run([sys.executable, os.path.join(HERE, "fb_crew.py"), "tell", "--boat", "boat-1", "--text", "use", SECRET, "my words"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertEqual(done.returncode, 2)
        self.assertNotIn(SECRET, done.stdout)
        self.assertNotIn("my words", done.stdout)


class Claude(Case):
    def test_dispatch_answers_the_trust_question_in_its_newer_words(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        os.makedirs(self.home(".fake_claude"))
        self.put(self.home(".fake_claude", "trust-new-wording"), "")
        result = self.start()
        self.assertEqual(result["confirmed"], ["trust"])
        self.assertEqual([row["answer"] for row in self.log("dialog")], ["Yes, I trust this folder"])

    def hook_python(self):
        """What a project's hook gets: `python` in sh started from a login shell on the boat, as Claude is."""
        return fb_boat.Client().exec(self.boat()["id"], "env -i HOME=\"$HOME\" bash -lc 'sh -c \"python -c \\\"import sys; print(sys.version_info[0])\\\"\"'")[1].strip()

    def test_python_is_python3_for_the_hooks_at_start_and_after_a_stop(self):
        result = self.start()
        self.assertTrue(result["python"].startswith("python is python3 (Python 3"), result["python"])
        link = self.home(".local", "bin", "python")
        self.assertTrue(os.path.islink(link))
        self.assertEqual(self.hook_python(), "3")
        os.remove(link)    # a template from before this change, a boat that lost its link
        fb_boat.stop_boat("boat-1")
        fb_boat.resume_boat("boat-1")
        fb_crew.restart("boat-1")
        self.assertEqual(self.hook_python(), "3")

    def test_a_python_that_cannot_be_provided_is_said_in_the_result(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        self.put(self.home(".local"), "a file, so no folder can be made")
        result = self.start()
        self.assertTrue(result["python"].startswith("not provided"), result["python"])
        self.assertTrue(result["confirmed"], "Claude still starts")

    def test_dispatch_starts_claude_and_answers_the_trust_question_with_yes(self):
        result = self.start()
        self.assertEqual(result["confirmed"], ["trust"])
        self.assertEqual((result["copied_from"], result["size"]), ("the saved snapshot firstboat", self.boat()["size"]))   # said in the JSON line
        self.assertEqual([row["answer"] for row in self.log("dialog")], ["Yes, I trust this folder"])
        start = self.log("start")
        self.assertEqual(start[0]["argv"][:4], ["--permission-mode", "auto", "--name", "boat-1"])
        self.assertIn("/firstboat/brief.md", start[0]["argv"][-1])
        self.assertEqual(start[0]["cwd"], os.path.realpath(self.work()))
        self.assertEqual((self.task()["state"], self.task()["boat"]), ("sent", "boat-1"))
        self.assertEqual(self.boat()["claude"]["restarts"], 0)
        again = self.start()
        self.assertFalse(again["started"])
        self.assertEqual((len(self.log("start")), len(self.calls("new"))), (1, 1))

    def set_model(self, model):
        with fb_common.change() as state:
            if model:
                state["tasks"][0]["model"] = model
            else:
                state["tasks"][0].pop("model", None)

    def test_claude_starts_on_the_model_of_the_task(self):
        self.set_model(None)    # a task row from before the option: sonnet for a ship
        self.start()
        argv = self.log("start")[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertNotIn("--effort", argv)
        self.assertEqual(argv[:4], ["--permission-mode", "auto", "--name", "boat-1"])

    def test_claude_starts_and_restarts_on_the_model_named_for_the_task(self):
        self.set_model("opus")
        self.start()
        argv = self.log("start")[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        fb_boat.stop_boat("boat-1")
        fb_boat.resume_boat("boat-1")
        fb_crew.restart("boat-1")
        argv = self.log("start")[-1]["argv"]
        self.assertEqual((argv[0], argv[argv.index("--model") + 1]), ("--continue", "opus"), "the kept value at a restart")
        fb_task.cmd_model(types.SimpleNamespace(task="fix", to="fable"))
        fb_boat.stop_boat("boat-1")
        fb_boat.resume_boat("boat-1")
        fb_crew.restart("boat-1")
        argv = self.log("start")[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "fable")

    def test_claude_starts_and_restarts_on_the_effort_of_the_task(self):
        with fb_common.change() as state:
            state["tasks"][0]["effort"] = "xhigh"
        self.start()
        fb_boat.stop_boat("boat-1")
        fb_boat.resume_boat("boat-1")
        fb_crew.restart("boat-1")
        for start in self.log("start"):
            self.assertEqual(start["argv"][start["argv"].index("--effort") + 1], "xhigh")
        self.assertEqual(len(self.log("start")), 2)

    def test_a_scout_without_a_model_starts_on_opus(self):
        with fb_common.change() as state:
            state["tasks"][0]["kind"] = "scout"
        self.set_model(None)
        self.start()
        argv = self.log("start")[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "opus")

    def test_a_model_claude_does_not_know_is_not_passed(self):
        self.set_model("gpt-9")
        error = self.refused(2, self.start)
        self.assertIn("gpt-9", str(error))

    def styled(self):
        """What the last start of Claude was given as the writing rule; None without one."""
        argv = self.log("start")[-1]["argv"]
        if "--append-system-prompt-file" not in argv:
            return None
        with open(argv[argv.index("--append-system-prompt-file") + 1], encoding="utf-8") as handle:
            return handle.read()

    def test_a_crewmate_writes_short_unless_the_owner_set_normal(self):
        with open(fb_crew.STYLE, encoding="utf-8") as handle:
            rule = handle.read()
        self.start()
        self.assertEqual(self.styled(), rule)
        fb_crew.tell("boat-1", "die 4")
        self.until(lambda: fb_boat.probe(fb_boat.Client(), self.boat())["session"] == "dead", "claude is dead")
        fb_crew.restart("boat-1")
        self.assertEqual(self.styled(), rule)
        for value, code in (("normal", 0), ("loud", 2)):
            done = subprocess.run([sys.executable, os.path.join(HERE, "fb_crew.py"), "style", "--set", value], stdout=subprocess.PIPE)
            self.assertEqual(done.returncode, code)
        with fb_common.change() as state:
            fb_common.find_boat(state, "boat-1")["claude"] = None
        fb_crew.tell("boat-1", "die 4")
        self.until(lambda: fb_boat.probe(fb_boat.Client(), self.boat())["session"] == "dead", "claude is dead again")
        fb_crew.work("fix")
        self.assertIsNone(self.styled())

    def test_the_workflow_dialog_does_not_come_after_a_start_and_a_restart(self):
        self.start()
        for starts in (1, 2):
            argv = self.log("start")[-1]["argv"]
            self.assertEqual((len(self.log("start")), json.loads(argv[argv.index("--settings") + 1])), (starts, {"skipWorkflowUsageWarning": True}))
            fb_crew.tell("boat-1", "workflow")
            self.until(lambda: "workflow runs" in fb_crew.read("boat-1"), "the workflow runs")
            self.assertNotIn("workflow", [row["dialog"] for row in self.log("dialog")], "Claude did not ask")
            if starts == 1:
                fb_crew.tell("boat-1", "die 4")
                self.until(lambda: fb_boat.probe(fb_boat.Client(), self.boat())["session"] == "dead", "claude is dead")
                fb_crew.restart("boat-1")

    def test_the_bypass_warning_is_accepted(self):
        with fb_common.change() as state:
            state["settings"]["mode"] = "bypassPermissions"
        self.assertEqual(self.start()["confirmed"], ["trust", "bypass"])
        self.assertEqual([row["answer"] for row in self.log("dialog")], ["Yes, I trust this folder", "2. Yes, I accept"])

    def test_an_unknown_question_is_reported_and_not_answered(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        os.makedirs(self.home(".fake_claude"))
        self.put(self.home(".fake_claude", "start-dialog"), "")
        error = self.refused(5, self.start)
        self.assertTrue(error.extra["dialog"])
        self.assertIn("rm -rf build", error.extra["pane"])
        self.assertEqual([row["dialog"] for row in self.log("dialog")], ["trust"])
        self.assertEqual((self.task()["state"], self.boat()["claude"]), ("waiting", None))
        self.assertTrue(self.refused(3, fb_crew.tell, "boat-1", "hello").extra["dialog"])
        self.assertEqual([row["dialog"] for row in self.log("dialog")], ["trust"])

    def test_the_dialog_for_two_mcp_servers_is_a_question(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        os.makedirs(self.home(".fake_claude"))
        self.put(self.home(".fake_claude", "start-servers"), "")
        error = self.refused(5, self.start)
        self.assertTrue(error.extra["dialog"])
        self.assertIn("2 new MCP servers", error.extra["pane"])
        self.assertEqual([row["dialog"] for row in self.log("dialog")], ["trust"], "no key went to it")

    def test_a_claude_that_ends_at_once_is_a_failure_and_dispatch_continues(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        os.makedirs(self.home(".fake_claude"))
        self.put(self.home(".fake_claude", "start-exit"), "3")
        self.assertIn("cannot start", self.refused(5, self.start).extra["pane"])
        os.remove(self.home(".fake_claude", "start-exit"))
        self.assertTrue(self.start()["started"])
        self.assertEqual(len(self.calls("new")), 1)

    def test_dispatch_continues_after_a_failure_in_the_middle(self):
        for command in ("files put", "exec"):
            self.fault(command, "cut")
            self.refused(5, self.start)
        self.start()
        self.assertEqual((len(self.calls("new")), self.task()["state"]), (1, "sent"))

    def test_dispatch_after_a_killed_start_says_how_long_it_takes(self):
        with mock.patch.object(fb_boat.Client, "new", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.start()
        self.assertIn("10 minutes", str(self.refused(3, self.start)))
        self.assertEqual(self.calls("new"), [])

    def test_awkward_text_arrives_unchanged(self):
        self.start()
        texts = ["it's \"q\" $(touch /tmp/no) `id`", "$HOME \\ #{pane_id} #S %1", "-l starts with a dash", "Enter", "C-c", "ends with ;",
                 "ends with \\;", "a; b ; tmux kill-server ;;", "ümläute ß €", "* ? ~ ! & | < > {a,b}"]
        for text in texts:
            fb_crew.tell("boat-1", text)
        fb_crew.tell("boat-1", "two\r\nlines\tand \x1b[A keys")
        texts.append("two\nlines\tand \x1b[A keys")    # a file keeps every character; only the doorbell is typed
        self.until(lambda: len(self.log("line")) == len(texts), "all lines")
        self.assertEqual([row["text"] for row in self.log("line")], texts)
        self.refused(2, fb_crew.tell, "boat-1", " \n ")

    def test_stop_resume_restart_continues_the_conversation(self):
        self.start()
        self.assertFalse(fb_crew.restart("boat-1")["restarted"])
        fb_boat.stop_boat("boat-1")
        self.refused(3, fb_crew.tell, "boat-1", "hello")
        fb_boat.resume_boat("boat-1")
        self.refused(3, fb_crew.tell, "boat-1", "hello")
        result = fb_crew.restart("boat-1")
        self.assertEqual((result["continued"], result["restarts"]), (True, 1))
        self.assertEqual(self.log("start")[-1]["argv"][0], "--continue")
        self.assertIn("was restarted", self.log("start")[-1]["argv"][-1])

    def test_restart_without_a_conversation_starts_fresh_and_keeps_the_note(self):
        self.start()
        fb_crew.tell("boat-1", "die 4")
        self.until(lambda: fb_boat.probe(fb_boat.Client(), self.boat())["session"] == "dead", "claude is dead")
        os.remove(self.home(".fake_claude", "sessions.json"))
        result = fb_crew.restart("boat-1", "-x look at $(id) first;")
        self.assertEqual((result["restarted"], result["continued"]), (True, False))
        last = self.log("start")[-1]["argv"]
        self.assertNotIn("--continue", last)
        self.assertIn("/firstboat/brief.md", last[-1])
        self.assertIn(": Firstboat instruction waiting: list ~/firstboat/inbox/fix/*.msg", last[-1])
        self.assertEqual((self.message(), self.waiting()), ("-x look at $(id) first;", []))

    def test_restart_uses_the_dead_session_again(self):
        self.start()
        server = lambda: fb_boat.Client().exec(self.boat()["id"], "tmux display-message -p -t =boat-1: '#{pid} #{session_created}'; tmux ls | wc -l")[1]
        before = server()
        for text in ("/logout now", "!ls all", "# note", "C:/Program Files/Git/logout now"):
            self.refused(2, fb_crew.restart, "boat-1", text)
        size = lambda: fb_boat.Client().exec(self.boat()["id"], "tmux display-message -p -t =boat-1: '#{window_width}x#{window_height}'; "
                                                                   "tmux show-options -wv -t =boat-1: window-size")[1].split()
        self.assertEqual(size(), ["140x50", "manual"], "narrow enough that Claude opens no diff panel, and a wide terminal that attaches does not widen it")
        fb_boat.Client().exec(self.boat()["id"], "tmux set-option -w -t =boat-1: window-size latest \\; resize-window -t =boat-1: -x 200 -y 50")
        fb_crew.tell("boat-1", "die 4")
        self.until(lambda: fb_boat.probe(fb_boat.Client(), self.boat())["session"] == "dead", "claude is dead")
        self.assertTrue(fb_crew.restart("boat-1", "long words " * 4000)["continued"])
        self.assertEqual(server(), before)
        self.assertEqual(size(), ["140x50", "manual"], "a session of an older start, 200 columns wide, gets the new size")
        self.assertLess(len(self.log("start")[-1]["argv"][-1]), 200)
        self.assertEqual(self.message(), "long words " * 4000)

    def test_escapes_of_a_boat_are_removed(self):
        self.start()
        odd = "ok \x1b]0;title\x07\x1b[8mgone\x1b[0m \x9b31m" + SECRET[:12] + "\x1b[0m" + SECRET[12:] + "\x08\tend"
        self.say("commit new.txt", "write-report x")
        for name in ("report.md", "question.md"):
            self.put(self.home("firstboat", name), odd)
        clean = "ok gone [hidden]\tend"
        self.assertEqual(fb_crew.question("fix"), clean)
        with open(fb_crew.fetch("fix")["report"], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), clean)
        self.assertEqual(fb_crew.shown(odd), clean)
        client = mock.Mock()
        client.exec.return_value = (0, odd, "")
        self.assertEqual(fb_crew.read("boat-1", client=client), clean)

    def test_read_hides_logins(self):
        self.start()
        self.say("say key " + SECRET, "ready")
        out = subprocess.run([sys.executable, os.path.join(HERE, "fb_crew.py"), "read", "--boat", "boat-1"], stdout=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(out.returncode, 0)
        self.assertIn("key [hidden]", out.stdout)
        self.assertNotIn(SECRET, out.stdout)
        self.assertNotIn(SECRET, json.dumps(fb_crew.look("boat-1")))


class Terminal(Case):
    """A terminal that a person opens on the boat, for example on Boat's own web page."""

    def open(self, *argv, **env):
        """A shell of the boat on a terminal of its own. Returns (its process, the terminal)."""
        import pty
        master, slave = pty.openpty()
        with mock.patch.object(fb_fake_boat, "ROOT", self.fake):
            box = fb_fake_boat.box_env(self.boats()[self.boat()["id"]])
        clean = {key: value for key, value in box.items() if key not in ("CLAUDECODE", "FIRSTBOAT_SEEN")}
        child = subprocess.Popen(list(argv) or ["bash", "-i"], stdin=slave, stdout=slave, stderr=slave, cwd=self.home(), start_new_session=True,
                                 env=dict(clean, TERM="xterm-256color", PS1="prompt> ", **env))
        os.close(slave)
        self.addCleanup(lambda: (child.kill(), child.wait(), os.close(master)))
        return child, master

    def clients(self):
        return int(fb_boat.Client().exec(self.boat()["id"], "tmux list-clients -t =boat-1 | grep -c ''; true")[1])

    def shows(self, master, *words):
        """Read the terminal until all words were there. Returns what it showed."""
        import select
        seen, end = b"", time.time() + 10
        while time.time() < end:
            if select.select([master], [], [], 0.2)[0]:
                with contextlib.suppress(OSError):
                    seen += os.read(master, 65536)
            if all(word.encode() in seen for word in words):
                return seen.decode("utf-8", "replace")
        self.fail("%s not in %r" % (words, seen[-2000:]))

    def test_a_new_terminal_shows_claude_and_is_no_trap(self):
        fb_boat.start_boat("fix", fb_boat.Client())
        self.put(self.home(".bashrc"), "PS1='prompt> '\nmine=1")    # no line break at its end
        self.start()
        for argv in ((), ("bash", "--rcfile", self.home(".bashrc"), "-i")):
            child, master = self.open(*argv)
            self.shows(master, "auto mode on")
            self.assertEqual(self.clients(), 1)
            self.assertTrue(fb_crew.tell("boat-1", "say hello")["told"], "firstboat is not disturbed")
            os.write(master, b"\x02d")
            self.shows(master, "Back to Claude", "prompt> ")
            self.assertEqual((self.clients(), child.poll()), (0, None))
            os.write(master, b"bash -i\n")
            os.write(master, b"echo in-$((40+2))-$mine\n")
            self.shows(master, "in-42-1")
            self.assertEqual(self.clients(), 0, "a shell started there stays a shell")
        fb_boat.stop_boat("boat-1")
        fb_boat.resume_boat("boat-1")
        self.shows(self.open()[1], "Claude does not run on this boat now", "prompt> ")
        fb_crew.restart("boat-1")
        with open(self.home(".bashrc"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().count("firstboat/shell.sh\" ]"), 1)
        self.shows(self.open()[1], "auto mode on")

    def test_a_dialog_is_answered_in_a_new_terminal_and_not_in_the_one_that_only_looks(self):
        """2026-12-27: the owner pressed Enter in the desktop's terminal and nothing happened. It is attached read only."""
        self.start()
        fb_crew.tell("boat-1", "dialog")
        answers = lambda: [row["answer"] for row in self.log("dialog") if row["dialog"] == "other"]
        self.assertIn("attach-session -r ", fb_crew.DESKTOP_LOOP)
        looks = self.open("bash", "-c", "tmux attach-session -r -f ignore-size -t =boat-1", CLAUDECODE="1")[1]
        self.shows(looks, "Do you want to proceed?")
        os.write(looks, b"\r")
        time.sleep(1)
        self.assertEqual(answers(), [], "tmux throws the key away")
        types_ = self.open()[1]
        self.shows(types_, "Do you want to proceed?")
        os.write(types_, b"\r")
        self.until(lambda: answers() == ["1. Yes"], "the dialog is answered")

    def test_scripts_and_claudes_own_shells_are_left_alone(self):
        self.start()
        self.assertTrue(os.path.isfile(self.home("firstboat", "shell.sh")))
        for argv, env in ((("bash", "-ic", "echo out-$((40+2))"), {}), (("bash", "-lc", "echo out-$((40+2))"), {}),
                          (("bash", "-c", ". ~/.bashrc; echo out-$((40+2))"), {})):
            child, master = self.open(*argv, **env)
            self.shows(master, "out-42")
            self.assertEqual(child.wait(timeout=10), 0, argv)
        for env in ({"CLAUDECODE": "1"}, {"TMUX": "/tmp/x,1,0"}):
            child, master = self.open(**env)
            os.write(master, b"echo out-$((40+2))\n")
            self.assertNotIn("Claude", self.shows(master, "out-42"), env)
            self.assertEqual(self.clients(), 0, env)
        done = fb_boat.Client().exec(self.boat()["id"], "echo 'echo out-$((40+2))' | env -u CLAUDECODE bash -i 2>/dev/null")
        self.assertIn("out-42", done[1], "no terminal")
        self.assertEqual(self.clients(), 0)


class Tell(Case):
    """The message arrives alone and whole, or tell says that it did not."""

    def setUp(self):
        super().setUp()
        tries = fb_crew.SEEN_TRIES
        fb_crew.SEEN_TRIES = 2
        self.addCleanup(setattr, fb_crew, "SEEN_TRIES", tries)
        self.start()

    def switch(self, name):
        self.put(self.home(".fake_claude", name), "")

    def type(self, *keys):
        fb_boat.Client().exec(self.boat()["id"], "; ".join("tmux send-keys -t =boat-1: " + key for key in keys) + "; sleep 0.4")

    def lines(self):
        return [row["text"] for row in self.log("line")]

    def test_a_long_message_in_a_narrow_pane_is_a_record_and_one_line(self):
        text = ("Look at the tests again.\n" + "word " * 200)[:600].rstrip("w") + "."
        self.narrow(40, 20)
        self.assertEqual(fb_crew.tell("boat-1", text)["doorbell"], "rung")
        self.assertEqual((self.message(), self.lines(), self.waiting()), (text, [text], []))
        self.assertEqual(len(self.bells()), 1)
        self.assertLess(len(self.bells()[0]), 150)

    def test_every_message_is_a_record_and_the_same_line_is_typed(self):
        """test_text_steer_rides_inbox and test_resend_enqueues_new_sequence of firstmate, also where the line is taller than the input box."""
        self.narrow(40, 12)
        texts = ["say one", "say " + "漢" * 16, "say one"]
        records = [fb_crew.tell("boat-1", text)["record"] for text in texts]
        self.assertEqual([record.rsplit("/inbox/", 1)[1] for record in records], ["fix/001.msg", "fix/002.msg", "fix/003.msg"])
        self.assertEqual((self.lines(), len(self.bells()), len(set(self.bells()))), (texts, 3, 1))

    def test_a_message_that_cannot_be_recorded_is_not_sent(self):
        """test_unwritable_inbox_fails_loudly: nothing is typed, and the error invites to send it again."""
        self.put(self.home("firstboat", "inbox"), "a file where the folder should be")
        error = self.refused(5, fb_crew.tell, "boat-1", "say hello")
        self.assertIn("could not be written", str(error))
        self.assertEqual((error.extra["told"], self.bells()), (False, []))

    def test_a_lost_answer_of_the_boat_writes_no_second_record(self):
        client = fb_boat.Client()
        real, lost = client.exec, []

        def run(ident, script, timeout=60):
            out = real(ident, script, timeout)
            if " write --root" in script and "fb:missing" not in out[1] and not lost:
                lost.append(True)
                raise fb_boat.Unreachable("the reply is lost")
            return out
        client.exec = run
        self.assertTrue(fb_crew.tell("boat-1", "say once", client=client)["told"])
        self.assertEqual((lost, self.lines(), self.waiting()), ([True], ["say once"], []))
        self.assertEqual(glob.glob(self.home("firstboat", "message-*")), [])

    def test_the_watcher_rings_again_until_it_is_read(self):
        """The whole way: the crewmate sees the doorbell and does not read, the watcher rings, the move into handled/ ends it."""
        import fb_watch
        self.switch("no-ack")
        with mock.patch.dict(os.environ, FM_TASK_INBOX_GRACE_SECS="0"):
            fb_crew.tell("boat-1", "say hello")
            self.assertEqual((self.waiting(), len(self.bells())), (["001.msg"], 1))
            watcher = fb_watch.Watcher(30, 15)
            self.assertNotIn("unread", watcher.sample()[0])
            self.assertEqual(len(self.bells()), 2)
            os.remove(self.home(".fake_claude", "no-ack"))
            self.type("-l 'a half-typed draft'")
            self.assertNotIn("unread", watcher.sample()[0])
            self.assertIn("a half-typed draft", fb_crew.read("boat-1"), "a draft is not touched by a re-ring")
            self.assertEqual(len(self.bells()), 2)
            self.type("C-u")
            watcher.sample()
            self.until(lambda: self.waiting() == [], "read")
            self.assertEqual(self.lines(), ["say hello"])
            watcher.sample()
            self.assertEqual(len(self.bells()), 3, "an acknowledged message rings no more")

    def test_left_text_is_cleared_first(self):
        self.type("-l /login")
        told = fb_crew.tell("boat-1", "say hello")
        self.assertEqual((told["told"], told["removed"], self.lines()), (True, "/login", ["say hello"]))
        self.assertNotIn("Unknown command", fb_crew.read("boat-1"))

    def test_one_text_at_a_time_per_boat(self):
        """A second tell waits for the first; a lock held by another process (the live view) keeps a tell out until it ends."""
        import threading
        done = []
        other = threading.Thread(target=lambda: done.append(fb_crew.tell("boat-1", "say one from the view")["told"]))
        other.start()
        self.assertTrue(fb_crew.tell("boat-1", "say two from firstboat")["told"])
        other.join(60)
        self.assertEqual(done, [True])
        self.assertEqual(sorted(self.lines()), ["say one from the view", "say two from firstboat"], "each whole, none glued")
        holder = subprocess.Popen([sys.executable, "-c", "import sys, time; sys.path.insert(0, %r); import fb_common\n"
                                   "with fb_common.boat_lock('boat-1'):\n print('held', flush=True); time.sleep(30)" % HERE],
                                  stdout=subprocess.PIPE, encoding="utf-8")
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        with mock.patch.object(fb_crew, "TELL_WAIT", 0.5):
            error = self.refused(6, fb_crew.tell, "boat-1", "say three")
        self.assertIn("another message is being typed into boat-1", str(error))
        holder.kill()
        holder.wait()
        holder.stdout.close()
        self.assertTrue(fb_crew.tell("boat-1", "say three")["told"], "a lock of a process that ended is free")
        self.assertEqual(len(self.lines()), 3)

    def test_a_grey_hint_under_the_cursor_is_no_typed_text(self):
        self.switch("hint")
        for text in ("say one", "say two"):
            told = fb_crew.tell("boat-1", text)
            self.assertEqual((told["told"], told["removed"]), (True, None))
        self.assertEqual(self.lines(), ["say one", "say two"])

    def test_several_left_lines_are_cleared(self):
        self.type("-l 'one two'", "M-Enter", "-l three", "M-Enter", "-l four")
        fb_crew.tell("boat-1", "say hello")
        self.assertEqual(self.lines(), ["say hello"])

    def narrow(self, width=40, height=20):
        fb_boat.Client().exec(self.boat()["id"], "tmux set-option -w -t =boat-1: window-size manual \\; resize-window -t =boat-1: -x %d -y %d; sleep 0.4"
                              % (width, height))

    def test_a_left_draft_of_three_lines_in_a_narrow_pane_is_cleared_and_said(self):
        self.narrow()
        self.type("-l 'one two'", "M-Enter", "-l three", "M-Enter", "-l four")
        told = fb_crew.tell("boat-1", "say hello")
        self.assertEqual((told["told"], told["removed"].split(), self.lines()), (True, ["one", "two", "three", "four"], ["say hello"]))

    def test_a_left_draft_too_tall_for_the_box_is_cleared(self):
        """Claude then draws "─── ↑ 6 more ───" and no mark: base's own message, left in a pane of the live window, looked so."""
        for size, draft in (((40, 12), ["-l '%s'" % ("word " * 70)]), ((46, 20), ["-l line", "M-Enter"] * 30)):
            with self.subTest(size):
                self.narrow(*size)
                self.type(*draft)
                self.assertRegex(fb_crew.read("boat-1"), "(?m)^─── ↑ [0-9]+ more ─")
                told = fb_crew.tell("boat-1", "say hello")
                self.assertEqual((told["told"], told["removed"][:1]), (True, "…"), "the rows that were not seen are said")
        self.assertEqual(self.lines(), ["say hello"] * 2)

    def test_a_line_that_cannot_be_cleared_gets_no_text(self):
        self.type("-l /login")
        self.switch("stuck")
        result = fb_crew.tell("boat-1", "say hello")
        self.assertEqual((result["told"], result["doorbell"]), (True, "failed"))
        self.assertIn("/login", result["pane"])
        self.assertNotIn("instruction", result["pane"])
        self.assertEqual((self.lines(), self.waiting()), ([], ["001.msg"]))

    def test_a_failed_ring_is_still_sent(self):
        self.switch("lost-enter")
        result = fb_crew.tell("boat-1", "say hello")
        self.assertEqual((result["told"], result["doorbell"], self.lines(), self.waiting()), (True, "failed", [], ["001.msg"]))
        self.assertIn("durably recorded at", result["note"])
        self.assertIn("the watcher will re-ring", result["note"])
        with open(os.path.join(fb_common.home(), ".steer-held.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["fix"]["record"], "001.msg")
        os.remove(self.home(".fake_claude", "lost-enter"))
        self.assertEqual(fb_crew.ring_again(fb_boat.Client(), self.boat(), fb_send.BoatInbox(None, self.boat(), "fix").doorbell())[0], fb_send.RUNG)
        self.assertEqual((self.lines(), len(self.bells())), (["say hello"], 1), "our own line that was never sent is not glued to a second one")

    def test_a_command_of_claude_is_no_message(self):
        for text in ("/login", "  /clear", "!ls", "#note", "C:/Program Files/Git/login"):
            self.refused(2, fb_crew.tell, "boat-1", text)
        self.assertEqual(self.lines(), [])

    def test_a_question_that_opens_between_two_calls_gets_no_key(self):
        self.put(self.home("dialog"), "─" * 60 + "\n Bash command\n   rm -rf build\n Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel\n")
        asks = "cat %s; read -rsn1 key; echo got > %s; exec sleep 100" % (self.home("dialog"), self.home("got"))
        for moment in ("C-u", " -l -- ", " Enter"):
            with self.subTest(moment):
                if moment == "C-u":
                    self.type("-l left")
                client = fb_boat.Client()
                real, opened = client.exec, []

                def run(ident, script, timeout=60):
                    if moment in script and not opened:
                        opened.append(True)
                        real(ident, "tmux respawn-pane -k -t =boat-1: bash -c %s; sleep 0.5" % shlex.quote(asks))
                    return real(ident, script, timeout)
                client.exec = run
                result = fb_crew.tell("boat-1", "1 thing: go on", client=client)
                self.assertEqual((opened, result["told"], result["doorbell"]), ([True], True, "skipped"))
                self.assertIn("shows a question", result["note"])
                self.assertFalse(os.path.exists(self.home("got")))
                real(self.boat()["id"], "tmux respawn-pane -k -t =boat-1: claude; sleep 0.7")
        self.assertEqual(self.lines(), [])

    def test_the_mark_on_the_boat_sees_every_footer(self):
        """The check on the boat that a question stands below the input box knows the same footers as screen()."""
        box = self.home("box")
        for footer in ("Enter to confirm", "enter to select", "space to select · esc to reject all", "Esc to cancel", "esc to exit"):
            marks = []
            for last in ("auto mode on", footer):
                self.put(box, "─" * 60 + "\n❯ x\n" + "─" * 60 + "\n" + last + "\n")
                script = fb_crew.SHOT.replace("@RULE@", fb_crew.RULE).replace("tmux capture-pane -e -p -t @PANE@", "cat " + shlex.quote(box))
                marks.append(fb_boat.Client().exec(self.boat()["id"], script + "echo \"$mark\"")[1])
            self.assertNotEqual(marks[0], marks[1], footer)
            self.assertTrue(fb_crew.FOOTER.search(footer), footer)

    def test_a_question_after_enter_means_told(self):
        result = fb_crew.tell("boat-1", "dialog")
        self.assertEqual((result["told"], self.lines()), (True, ["dialog"]))

    def test_a_question_below_a_text_that_never_left_the_line_is_not_told(self):
        rule = "─" * 60 + "\n"
        self.switch("lost-enter")
        self.put(self.home("stuck"), rule + "❯ %s\n" % fb_send.BoatInbox(None, self.boat(), "fix").doorbell() + rule + " Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel\n")
        client = fb_boat.Client()
        real = client.exec

        def run(ident, script, timeout=60):
            out = real(ident, script, timeout)
            if " Enter" in script and "send-keys" in script:
                real(ident, "tmux respawn-pane -k -t =boat-1: bash -c %s; sleep 0.5" % shlex.quote("cat %s; exec sleep 100" % self.home("stuck")))
            return out
        client.exec = run
        self.assertEqual(fb_crew.tell("boat-1", "say hello", client=client)["doorbell"], "failed")

    def test_an_older_message_is_not_taken_for_the_new_one(self):
        fb_crew.tell("boat-1", "say Are you blocked? If so, write it")
        self.switch("swallow")
        for text in ("say Are you blocked? If so, write it", "say Are you blocked?"):
            self.assertEqual(fb_crew.tell("boat-1", text)["doorbell"], "failed")
        os.remove(self.home(".fake_claude", "swallow"))
        for _ in range(4):    # the older ones scroll off the top
            self.assertTrue(fb_crew.tell("boat-1", "sh seq 30; date +%N")["told"])
        self.assertEqual((len(self.lines()), len(self.bells())), (7, 5), "the two that were not rung are read with the next one")

    def test_marks_rules_and_dialog_words_in_a_message(self):
        texts = ["say a ❯ b", "❯ 1. Yes", "say " + "─" * 25 + " b", "esc to cancel is fine", "│ x │"]
        for text in texts:
            fb_crew.tell("boat-1", text)
        self.assertEqual(self.lines(), texts)

    def test_markdown_in_a_message(self):
        texts = ["say `git x` and **stop**, *please*", "say 2 * 3 * 4 `", "`ls`"]
        for text in texts:
            self.assertTrue(fb_crew.tell("boat-1", text)["told"])
        self.assertEqual(self.lines(), texts, "sent as it was written")

    def test_a_very_long_message_arrives_whole(self):
        long = "first line\n" + "über " * 400
        fb_crew.tell("boat-1", long)
        self.assertEqual(self.message(), long)


class InputLine(unittest.TestCase):
    """The real screen with its colours, seen on 2026-12-15 (Claude Code 2.1.347)."""
    RULE = "\x1b[38;5;244m" + "─" * 60 + "\n"

    def box(self, text):
        return "talk\n" + self.RULE + "\x1b[39m❯\xa0" + text + "\n" + self.RULE + "\x1b[39m  \x1b[38;5;220m⏵⏵ auto mode on\x1b[39m\n"

    def test_what_is_typed(self):
        for shown, typed in (("\x1b[2mTry \"create a util...\"\x1b[0m", ""), ("", ""), ("/login", "/login"), ("\x1b[38;5;153m/login\x1b[39m", "/login"),
                             ("one\n  two", "one\n  two"), ("\x1b[2mPress up to edit queued messages\x1b[22m", ""),
                             # the cursor on the first letter of a hint, as tmux gave it on 2026-12-16 (2.1.348), and on typed text
                             ("\x1b[7mO\x1b[0;2mnce fixed, resend your message\x1b[0m", ""),
                             ("\x1b[7m\x1b[39mP\x1b[0;2mress up to edit queued messages\x1b[0m", ""),
                             ("/lo\x1b[7mg\x1b[0;2min\x1b[0m", "/lo"), ("ab\x1b[7mc\x1b[0mde", "abcde"), ("abc\x1b[7m \x1b[0m", "abc")):
            self.assertEqual(fb_crew.input_box(self.box(shown)), typed)
        self.assertIsNone(fb_crew.input_box(" Accessing workspace:\n ❯ No, exit\n"))

    def test_a_draft_too_tall_for_the_box(self):
        import screens_fixture
        words = ["word%d" % n for n in range(57)]
        for name, seen in (("draftlong_46", ["…"] + words[31:]), ("draftmid_46", words[:31] + ["…"])):
            styled = "\n".join(screens_fixture.real(name))
            self.assertEqual((fb_crew.screen(styled), fb_crew.input_box(styled).split()), (("ready", False), seen), name)
        empty = "talk\n─── ↑ 3 more ─────────────\n  \n\n" + self.RULE + "  auto mode on\n"
        self.assertEqual(fb_crew.input_box(empty), "…", "only empty rows are seen: still a draft")

    def test_arrived(self):
        sent = "\x1b[48;5;237m❯ \x1b[38;5;231msay hello and a\n  wrapped end\x1b[39m\n  ⎿  Queued\n"
        self.assertTrue(fb_crew.arrived(self.box("say"), sent + self.box(""), "say hello and a wrapped end"))
        self.assertFalse(fb_crew.arrived(self.box("say"), sent + self.box(""), "say something else"))
        self.assertFalse(fb_crew.arrived(self.box("say"), sent + self.box("say hello and a wrapped end"), "say hello and a wrapped end"))
        self.assertFalse(fb_crew.arrived(self.box("say"), "❯ /loginsay hello\n" + self.box(""), "say hello"))

    def test_arrived_with_the_border_of_claudes_window(self):
        """Claude's window has a border at the right edge (U+2502, blanks before it); the message wrapped over lines has it between its words."""
        sent = ("\x1b[48;5;237m❯ \x1b[38;5;231mThe project's base moved on. In the work folder run   \u2502\n"
                "  git merge laptop/main, solve the conflicts, run the proof  \u2502\n  again, commit.\x1b[39m  \u2502\n  ⎿  Queued\n")
        text = "The project's base moved on. In the work folder run git merge laptop/main, solve the conflicts, run the proof again, commit."
        self.assertTrue(fb_crew.arrived(self.box("The"), sent + self.box(""), text))
        # a message that itself ends with the border character
        edge = "\x1b[48;5;237m❯ \x1b[38;5;231m\u2502 x \u2502  \u2502\x1b[39m\n"
        self.assertTrue(fb_crew.arrived(self.box("\u2502"), edge + self.box(""), "\u2502 x \u2502"))
        # the same message that stands only in the input box did not arrive
        self.assertFalse(fb_crew.arrived(self.box("The"), "talk\n" + self.box(text), text))
        # a message that is another one does not arrive because of the border
        self.assertFalse(fb_crew.arrived(self.box("The"), sent + self.box(""), text + " And more."))
        # the border at a line's end does not hide a message that stood before Enter
        self.assertFalse(fb_crew.arrived(sent + self.box("x"), sent + self.box(""), text))


class Owner(Case):
    """What the owner types into a boat's pane of the live view: it arrives through tell and is kept for firstboat, or it is
    refused with a plain sentence and nothing reaches the boat."""

    def setUp(self):
        super().setUp()
        tries = fb_crew.SEEN_TRIES
        fb_crew.SEEN_TRIES = 2
        self.addCleanup(setattr, fb_crew, "SEEN_TRIES", tries)
        self.start()

    def lines(self):
        return [row["text"] for row in self.log("line")]

    def board(self):
        return "\n".join(fb_task.board_lines(fb_common.load(), time.time()))

    def test_a_message_arrives_and_the_first_mate_has_it(self):
        typed = "say Bitte auch die Umlaute prüfen: äöü ß € 漢字\nund die zweite Zeile " + SECRET
        result = fb_crew.from_owner("boat-1", typed)
        self.assertEqual((result["told"], result["id"], result["task"]), (True, "M1", "fix"))
        self.assertEqual((len(self.lines()), self.message()), (1, typed), "a pasted text with a line break is one message")
        row = fb_common.load()["told"][0]
        self.assertEqual((row["boat"], row["task"], row["read"]), ("boat-1", "fix", False))
        self.assertIn("äöü ß € 漢字\nund die zweite Zeile", row["text"])
        self.assertNotIn(SECRET, json.dumps(fb_common.load(), ensure_ascii=False), "no login in the state")
        self.assertIn("M1  boat-1  fix", self.board())
        brief = fb_common.read_text(fb_task.brief_path("fix"))
        self.assertIn("\n## " + fb_task.TOLD_HEADING + " (", brief)
        self.assertIn("äöü ß € 漢字\nund die zweite Zeile", brief)
        self.assertNotIn(SECRET, brief)
        read = self.json_of(["told"])
        self.assertEqual([one["id"] for one in read["told"]], ["M1"])
        self.assertNotIn("M1", self.board(), "read: off the board")
        self.assertEqual(self.json_of(["told"])["told"], [])
        fb_crew.from_owner("boat-1", "say noch etwas")
        self.assertEqual([one["id"] for one in fb_common.load()["told"]], ["M1", "M2"])

    def json_of(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(fb_task.main(argv), 0)
        return json.loads(out.getvalue())

    def refusal(self, text, words, code=3):
        with self.assertRaises(fb_common.FirstboatError) as caught:
            fb_crew.from_owner("boat-1", text)
        self.assertEqual((caught.exception.code, caught.exception.extra.get("told")), (code, False), caught.exception)
        self.assertIn(words, str(caught.exception))
        self.assertEqual(self.lines(), [], "nothing reached Claude")
        self.assertEqual(fb_common.load().get("told", []), [], "nothing was kept")
        return caught.exception

    def test_a_command_of_claude_or_of_the_shell_is_refused(self):
        self.refusal("/clear", "a command of Claude Code", 2)
        self.refusal("  /login", "a command of Claude Code", 2)
        self.refusal("!rm -rf build", "a command of the shell", 2)
        self.refusal("#remember this", "begin it with a word", 2)

    def test_control_characters_and_nothing_are_refused(self):
        for text in ("say a\x1b[A", "say \x03", "say \x1b", "say a\tb", "say\x00"):
            self.refusal(text, "control character", 2)
        self.refusal("  \n ", "nothing was typed", 2)

    def test_a_stopped_boat_is_refused(self):
        with fb_common.change() as state:
            state["boats"][0]["state"] = "stopped"
        self.refusal("say hello", "boat-1 is switched off")

    def test_the_night_boat_on_duty_is_refused(self):
        with fb_common.change() as state:
            state["night"] = {"status": "on", "since": fb_common.stamp(), "date": "2026-12-17"}
        self.refusal("say hello", "the night boat is on duty")

    def test_a_dialog_on_the_screen_is_refused(self):
        self.put(self.home("dialog"), "─" * 60 + "\n Bash command\n   rm -rf build\n Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel\n")
        asks = "cat %s; read -rsn1 key; echo got > %s; exec sleep 100" % (self.home("dialog"), self.home("got"))
        fb_boat.Client().exec(self.boat()["id"], "tmux respawn-pane -k -t =boat-1: bash -c %s; sleep 0.5" % shlex.quote(asks))
        said = self.refusal("say yes", "shows a question on its screen")
        for words in ("firstboat opens the boat's desktop", "open a new terminal", "only looks"):
            self.assertIn(words, str(said))
        self.assertFalse(os.path.exists(self.home("got")), "no key reached the dialog")

    def test_an_open_question_of_the_crewmate_is_refused(self):
        self.say("ask Red or blue?")
        before = len(self.log("line"))
        with self.assertRaises(fb_common.FirstboatError) as caught:
            fb_crew.from_owner("boat-1", "say blue")
        self.assertIn("has asked firstboat a question", str(caught.exception))
        self.assertEqual((len(self.log("line")), fb_common.load().get("told", [])), (before, []))

    def test_a_message_whose_doorbell_was_lost_is_sent_and_kept(self):
        self.put(self.home(".fake_claude", "lost-enter"), "")
        result = fb_crew.from_owner("boat-1", "say hello")
        self.assertEqual((result["told"], result["doorbell"], result["id"], self.waiting()), (True, "failed", "M1", ["001.msg"]))

    def test_a_message_that_may_not_have_arrived_says_so_in_the_words_of_the_pane(self):
        client = fb_boat.Client()
        real = client.exec

        def run(ident, script, timeout=60):
            if " write --root" in script:
                raise fb_boat.Unreachable("the reply is lost")
            return real(ident, script, timeout)
        client.exec = run
        with self.assertRaises(fb_common.FirstboatError) as caught:
            fb_crew.from_owner("boat-1", "say hello", client)
        self.assertIn("look at the pane before you send it again", str(caught.exception))
        self.assertNotIn("with read", str(caught.exception))
        self.assertEqual((self.lines(), fb_common.load().get("told", [])), ([], []))

    def test_claude_that_does_not_run_is_refused(self):
        fb_boat.Client().exec(self.boat()["id"], "tmux kill-server; true")
        self.refusal("say hello", "Claude does not run on boat-1")


class FromThePane(Case):
    """Done when: with the fake boat a message typed into a boat's pane of the live view reaches Claude's input, and firstboat
    sees it in the state, on the board, from the watcher and in the brief."""

    def test_typed_in_the_wezterm_pane_and_in_the_python_view(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "view"))
        import boat as pane
        import fb_watch
        import plain
        self.start()
        typed = ["", "\r", "say Hallo aus dem Fenster: äöü ß € 漢字", "\x1b[D\x1b[C", "\x1b[200~ und\r\nweiter\x1b[201~", "\r"]
        pictures = []

        def read(wait):
            time.sleep(min(wait, 0.05))
            return typed.pop(0) if typed else ""
        painted = []
        with mock.patch.object(pane.text, "size", lambda: (90, 30)), mock.patch.object(pane.text.Painter, "paint",
                                                                                     lambda painter, rows, height: painted.append(rows)), \
                mock.patch.object(pane, "front", lambda: True):
            watch, last, stop = pane.Watch("boat-1"), {}, threading.Event()
            end = time.time() + 60
            follow = threading.Thread(target=pane.follow, args=("boat-1", watch, last, read), kwargs={"stop": stop}, daemon=True)
            follow.start()
            while time.time() < end and not any("arrived on boat-1" in text_of(rows) for rows in painted[-3:]):
                time.sleep(0.2)
            stop.set()
            follow.join(10)
            pictures = [text_of(rows) for rows in painted]
        self.assertEqual(self.message(), "say Hallo aus dem Fenster: äöü ß € 漢字 und\nweiter")
        self.assertTrue(any("› say Hallo" in picture for picture in pictures), "the line showed the text")
        self.assertTrue(any("sending to boat-1" in picture for picture in pictures))
        self.assertTrue(any("arrived on boat-1 at" in picture for picture in pictures))
        row = fb_common.load()["told"][0]
        self.assertEqual((row["boat"], row["task"], row["text"]), ("boat-1", "fix", "say Hallo aus dem Fenster: äöü ß € 漢字 und\nweiter"))
        self.assertIn("boat-1  fix", "\n".join(fb_task.board_lines(fb_common.load(), time.time())))
        self.assertIn("## " + fb_task.TOLD_HEADING, fb_common.read_text(fb_task.brief_path("fix")))
        events, _ = fb_watch.Watcher(30, 15).sample()
        self.assertEqual(events["told"]["boat-1"]["messages"][0]["id"], "M1")
        # the same from the Python view: 0 then Enter writes to the only boat shown
        terminal = types.SimpleNamespace(size=lambda: (120, 40), draw=lambda rows, height: None, front=True)
        turns = ["", "\r", "say zweite Nachricht", "\r"]

        def keys(wait):
            time.sleep(wait)
            if turns:
                return turns.pop(0)
            return "q" if len(fb_common.load().get("told", [])) == 2 or time.time() > end else ""
        end = time.time() + 60
        terminal.keys = keys
        screens = plain.Screens()
        try:
            plain.run(terminal, screens)
        finally:
            pane.give_back([(one, screens.wanted.get(name)) for name, one in list(screens.watches.items())])
        self.assertEqual(self.log("line")[-1]["text"], "say zweite Nachricht")
        self.assertEqual([row["id"] for row in fb_common.load()["told"]], ["M1", "M2"])


def text_of(rows):
    return "\n".join(re.sub(r"\x1b\[[0-9;:]*m", "", row) for row in rows)


class Answer(Case):
    def ask(self):
        self.start()
        self.say("ask Red or blue?")

    def type(self, *keys):
        fb_boat.Client().exec(self.boat()["id"], "; ".join("tmux send-keys -t =boat-1: " + key for key in keys))

    def test_an_open_question_is_settled_by_answer_only(self):
        self.ask()
        self.commit("b.txt", "base two\n")
        before = len(self.calls("files", "put"))
        for call in (lambda: fb_crew.tell("boat-1", "Take blue"), lambda: fb_crew.base("fix")):
            error = self.refused(3, call)
            self.assertIn("fb_crew.py answer --task fix", str(error))
            self.assertFalse(error.extra["told"])
        self.assertTrue(self.question_is_open())
        self.assertEqual((len(self.log("line")), len(self.calls("files", "put"))), (1, before), "nothing was sent")
        fb_crew.answer("fix", "Blue")
        self.assertTrue(fb_crew.tell("boat-1", "say go on")["told"])
        self.assertTrue(fb_crew.base("fix")["sent"])

    def question_is_open(self):
        return os.path.isfile(self.home("firstboat", "question.md")) and not os.path.exists(self.home("firstboat", "question-1.md"))

    def test_an_answer_reaches_a_running_claude(self):
        self.ask()
        self.assertEqual(fb_crew.question("fix"), "Red or blue?")
        self.assertEqual(fb_crew.answer("fix", "Blue,\nbecause $(it) is über")["question"], "question-1.md")
        with open(self.home("firstboat", "answer.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "Blue,\nbecause $(it) is über\n")
        self.until(lambda: self.log("line")[-1]["text"] == fb_crew.ANSWERED + "Blue,\nbecause $(it) is über", "told")
        self.assertFalse(os.path.exists(self.home("firstboat", "question.md")))
        self.assertEqual(self.task()["state"], "working")
        self.say("ask And the size?")
        self.assertEqual(fb_crew.answer("fix", "Big")["question"], "question-2.md")

    def test_an_answer_to_a_stopped_boat_resumes_it_and_restarts_claude(self):
        self.ask()
        fb_boat.stop_boat("boat-1")
        self.assertTrue(fb_crew.answer("fix", "Blue")["restarted"])
        argv = self.log("start")[-1]["argv"]
        self.assertEqual(argv[0], "--continue")
        self.assertTrue(argv[-1].startswith(": Firstboat instruction waiting:"))
        self.assertEqual((self.message(), self.waiting()), (fb_crew.ANSWERED + "Blue", []))
        self.assertEqual((self.task()["state"], self.boat()["state"], len(self.calls("new"))), ("working", "running", 1))

    def test_a_repeated_answer_never_takes_the_next_question(self):
        """The answer arrived, its reply was lost, and the crewmate asked again before the same call was repeated."""
        self.ask()
        client = fb_boat.Client()
        real = client.exec

        def cut(ident, script, timeout=60):
            out = real(ident, script, timeout)
            if " write --root" in script and "fb:missing" not in out[1]:
                raise fb_boat.Unreachable("the reply is lost")
            return out
        client.exec = cut
        self.assertIn("it is not known whether", str(self.refused(5, fb_crew.answer, "fix", "Blue", client=client)))
        self.assertEqual(self.waiting(), ["001.msg"], "tried twice, recorded once")
        self.put(self.home("firstboat", "question.md"), "Delete the old table?\n")
        self.put(self.home("firstboat", "answer.md"), "taken\n")
        for _ in range(2):
            self.assertIn("fb_crew.py question --task fix", str(self.refused(3, fb_crew.answer, "fix", "Blue")))
        with open(self.home("firstboat", "answer.md")) as handle:
            self.assertEqual(handle.read(), "taken\n", "the old answer is not put there again")
        self.assertEqual(fb_crew.question("fix"), "Delete the old table?")
        fb_crew.answer("fix", "No")
        self.assertFalse(os.path.exists(self.home("firstboat", "question.md")))
        self.assertIsNone(self.boat()["answering"])

    def test_a_failure_in_the_middle_leaves_the_question_open(self):
        self.ask()
        self.fault("files put", "cut")
        self.refused(5, fb_crew.answer, "fix", "Blue")
        self.assertTrue(self.question_is_open())
        self.type("-l dialog", "Enter")
        self.until(lambda: "Do you want to proceed" in fb_crew.read("boat-1"), "dialog")
        self.refused(3, fb_crew.answer, "fix", "Blue")
        self.assertTrue(self.question_is_open())
        self.assertEqual(self.task()["state"], "question")
        self.assertEqual([row["dialog"] for row in self.log("dialog")], ["trust"])
        self.type("Escape")
        self.until(lambda: len(self.log("dialog")) == 2, "the dialog is closed")
        fb_crew.answer("fix", "Blue")    # the same question: the same call goes on
        self.assertEqual(self.task()["state"], "working")


class Fetch(Case):
    """The crewmate's hands without Claude's screen: faster, with the same git on the same boat."""
    needs_screen = False

    def start(self, slug="fix"):
        fb_boat.start_boat(slug, fb_boat.Client())
        fb_crew.send(slug)
        with fb_common.change() as state:
            fb_task.set_state(state, slug, "sent")

    def say(self, *lines):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import fb_fake_claude as fake; [fake.obey(line, None) for line in sys.argv[2:]]"
        subprocess.run([sys.executable, "-c", code, HERE] + list(lines), cwd=self.work(), env=dict(os.environ, HOME=self.home(), USERPROFILE=self.home(), GIT_CONFIG_NOSYSTEM="1"), check=True)

    def fetched(self):
        return self.boat()["work"]["fetched_at"]

    def test_the_work_comes_back_checked(self):
        self.start()
        self.refused(3, fb_crew.fetch, "fix")    # no report
        self.say("commit new.txt", "write-report token: " + SECRET)
        head = self.git("rev-parse", "HEAD", cwd=self.work())
        before = self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")
        result = fb_crew.fetch("fix", stop=False)
        self.assertEqual((result["commits"], result["commit"]), (1, head))
        self.assertEqual(self.git("rev-parse", "refs/heads/fb/fix"), head)
        self.assertEqual((self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")), before)
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "main")
        with open(result["report"], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "token: [hidden]\n")
        for folder, _, names in os.walk(fb_common.home()):
            for name in names:
                with open(os.path.join(folder, name), "rb") as handle:
                    self.assertNotIn(SECRET.encode(), handle.read(), name)
        row, seen = self.boat()["work"], fb_boat.probe(fb_boat.Client(), self.boat())
        self.assertEqual((row["fetched_head"], row["fetched_report"]), (head, seen["report"]))
        self.assertIsNotNone(row["fetched_at"])
        self.assertEqual((self.task()["state"], self.task()["commit"]), ("reported", head))
        # a fix after the check: everything is updated
        with fb_common.change() as state:
            fb_task.set_state(state, "fix", "checked")
        fb_crew.fetch("fix", stop=False)
        self.assertEqual(self.task()["state"], "checked")
        self.say("commit more.txt", "write-report Outcome: better")
        second = fb_crew.fetch("fix", stop=False)
        self.assertNotEqual(second["commit"], head)
        self.assertEqual(self.git("rev-parse", "fb/fix"), second["commit"])
        self.assertEqual((self.task()["state"], self.task()["commit"]), ("reported", second["commit"]))

    def test_a_fetched_report_stops_the_boat(self):
        self.start()
        self.finish()
        result = fb_crew.fetch("fix")
        self.assertEqual((result["stopped"], self.boat()["state"]), (True, "stopped"))
        self.assertIs(self.boat()["work"]["clean_at_stop"], True, "so that land can delete it")
        self.assertEqual(self.boats()[self.boat()["id"]]["state"], "stopped")

    def test_an_unfinished_fetch_does_not_stop_the_boat(self):
        self.start()
        def running(why):
            result = fb_crew.fetch("fix")
            self.assertEqual((result["stopped"], self.boat()["state"]), (False, "running"))
            self.assertIn(why, result["why_running"])
        self.say("commit new.txt")
        self.refused(3, fb_crew.fetch, "fix")    # no report
        self.say("write-report first", "dirty")
        self.refused(3, fb_crew.fetch, "fix")    # uncommitted
        self.assertEqual(self.boat()["state"], "running")
        self.git("add", "-A", cwd=self.work())
        self.git("commit", "-q", "-m", "rest", cwd=self.work())
        self.say("ask Which colour?")
        running("question")
        os.remove(self.home("firstboat", "question.md"))
        self.git("branch", "-q", "aside", cwd=self.work())
        self.git("checkout", "-q", "aside", cwd=self.work())
        self.say("commit aside.txt")
        self.git("checkout", "-q", "fb/fix", cwd=self.work())
        running("another branch")
        self.git("branch", "-q", "-D", "aside", cwd=self.work())
        # a fix was sent back and the old report is still there
        with fb_common.change() as state:
            fb_task.set_state(state, "fix", "working")
        self.say("commit fix.txt")
        running("unfinished")
        # a new report, but Claude's turn still runs
        self.say("write-report better")
        real = fb_boat.probe
        rule = "\u2500" * 40
        busy = "\n".join([rule, "\u276f ", rule, "  auto mode on \u00b7 esc to interrupt"])
        with mock.patch.object(fb_boat, "probe", lambda *args: dict(real(*args), session="alive", pane=busy)):
            running("still at work")

    def test_a_stop_that_fails_keeps_the_fetch_and_says_so(self):
        self.start()
        self.finish()
        with mock.patch.object(fb_boat, "stop_boat", side_effect=fb_common.FirstboatError(5, "no answer")):
            result = fb_crew.fetch("fix")
        self.assertEqual((result["stopped"], result["commits"], self.task()["state"]), (False, 1, "reported"))
        self.assertIn("no answer", result["why_running"])

    def test_an_uncommitted_tree_is_refused(self):
        self.start()
        self.finish()
        os.makedirs(os.path.join(self.work(), "__pycache__"))
        for name in ("a.pyc", "b.pyc"):
            self.put(os.path.join(self.work(), "__pycache__", name), "x")
        error = self.refused(3, fb_crew.fetch, "fix")
        self.assertEqual(error.extra["dirty"], 2)
        self.assertIn("deleted with the boat", str(error), "ignoring a file is no way to save it")
        self.assertIsNone(self.fetched())
        self.put(os.path.join(self.work(), ".git", "info", "exclude"), "__pycache__/\n")
        fb_crew.fetch("fix")

    def test_no_commit_is_refused_for_a_ship_and_fine_for_a_scout(self):
        self.start()
        self.say("write-report I looked")
        self.refused(3, fb_crew.fetch, "fix")
        with fb_common.change() as state:
            fb_common.find_task(state, "fix")["kind"] = "scout"
        result = fb_crew.fetch("fix")
        self.assertEqual((result["commits"], result["commit"]), (0, None))
        self.assertIsNotNone(self.fetched())
        self.assertEqual(self.task()["state"], "reported")
        self.assertEqual(self.git("branch", "--list", "fb/*"), "")

    def nothing_counts(self):
        self.assertIsNone(self.fetched())
        self.assertNotEqual(self.task()["state"], "reported")
        self.assertEqual(self.git("branch", "--list", "fb/*"), "")
        self.assertEqual(os.listdir(os.path.join(fb_common.home(), "bundles")), [])
        self.assertFalse(os.path.exists(os.path.join(fb_common.home(), "reports", "fix.md")))

    def test_a_damaged_or_swapped_bundle_is_refused(self):
        self.start()
        self.finish()

        def damage(path):
            with open(path, "r+b") as handle:
                handle.seek(-30, os.SEEK_END)
                handle.write(b"\0" * 10)

        def cut(path):
            with open(path, "r+b") as handle:
                handle.truncate(20)

        def other_ref(path):
            self.git("bundle", "create", path, "main")

        def other_commit(path):
            work = self.work()
            self.git("checkout", "-q", "-b", "side", cwd=work)
            self.git("commit", "-q", "--allow-empty", "-m", "swapped", cwd=work)
            self.git("branch", "-f", "fb/fix", "side", cwd=work)
            self.git("bundle", "create", path, "main..fb/fix", cwd=work)
            self.git("branch", "-f", "fb/fix", "side~1", cwd=work)
            self.git("checkout", "-q", "fb/fix", cwd=work)
            self.git("branch", "-D", "side", cwd=work)

        def two_refs(path):
            self.git("branch", "extra", cwd=self.work())
            self.git("bundle", "create", path, "main..fb/fix", "extra", cwd=self.work())

        for make in (damage, cut, other_ref, other_commit, two_refs):
            with self.subTest(make.__name__):
                self.refused(3, fb_crew.fetch, "fix", client=self.swap_bundle(make))
                self.nothing_counts()
        fb_crew.fetch("fix")

    def test_unsafe_objects_are_refused_and_old_harmless_ones_are_not(self):
        self.start()
        self.finish()
        work, job = self.work(), self.boat()["work"]
        path = os.path.join(self.root, "odd.bundle")

        def write(kind, data):
            return subprocess.run(["git", "-C", work, "hash-object", "-t", kind, "-w", "--stdin", "--literally"], input=data, check=True,
                                  stdout=subprocess.PIPE).stdout.decode().strip()

        def commit(tree, author=b"a <a@b> 1 +0000"):
            return write("commit", b"tree %s\nparent %s\nauthor %s\ncommitter a <a@b> 1 +0000\n\nx\n" % (tree.encode(), job["base_commit"].encode(), author))
        blob = write("blob", b"new\n")
        raw = bytes.fromhex(blob)
        fine = write("tree", b"100644 a\0" + raw)
        folder = write("tree", b"040000 d\0" + bytes.fromhex(fine))    # written by old tools, with a zero in front

        def take(head):
            self.git("update-ref", "refs/heads/fb/fix", head, cwd=work)
            self.git("bundle", "create", path, "main..fb/fix", cwd=work)
            fb_crew.take_commits(self.repo, "fix", job, path, head)
        for odd in (commit(write("tree", b"100644 .git\0" + raw)), commit(write("tree", b"100644 ..\0" + raw)), commit(fine, b"a a@b> 1 +0000")):
            self.refused(3, take, odd)
            self.assertNotEqual(subprocess.run(["git", "-C", self.repo, "cat-file", "-e", odd], stderr=subprocess.DEVNULL).returncode, 0)
        self.nothing_counts()
        good = commit(folder, b"a <a@b> 1 +051800")
        take(good)
        self.assertEqual(self.git("rev-parse", "fb/fix"), good)

    def test_a_bundle_without_its_files_is_refused(self):
        self.start()
        self.finish()

        def filtered(path):
            job, head = self.boat()["work"], self.git("rev-parse", "fb/fix", cwd=self.work())
            pack = subprocess.run(["git", "-C", self.work(), "pack-objects", "--revs", "--stdout", "--thin", "--filter=blob:none"], check=True,
                                  input=("%s\n^%s\n" % (head, job["base_commit"])).encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
            with open(path, "wb") as handle:
                handle.write(("# v2 git bundle\n-%s x\n%s refs/heads/fb/fix\n\n" % (job["base_commit"], head)).encode() + pack)
        self.refused(3, fb_crew.fetch, "fix", client=self.swap_bundle(filtered))
        self.nothing_counts()

    def test_a_branch_of_that_name_from_before_is_left_alone(self):
        self.start()
        self.git("branch", "fb/fix")
        old = self.git("rev-parse", "fb/fix")
        self.finish()
        self.refused(3, fb_crew.fetch, "fix")
        self.assertEqual((self.git("rev-parse", "fb/fix"), self.fetched()), (old, None))

    def test_odd_answers_of_a_boat_are_refused(self):
        self.start()
        client = mock.Mock()
        for said in ("", "dirty", "dirty x", "dirty " + "9" * 5000, "packed " + "a" * 40 + " \u00b2", "packed " + "a" * 40 + " " + "9" * 5000, "packed x 1"):
            client.exec.return_value = (0, said, "")
            self.refused(5, fb_crew.fetch, "fix", client=client)

    def test_a_lost_connection_counts_as_nothing_fetched(self):
        self.start()
        self.finish()
        self.fault("files get", "cut")
        self.refused(5, fb_crew.fetch, "fix")
        self.nothing_counts()
        fb_crew.fetch("fix")

    def test_the_owners_branch_is_never_overwritten(self):
        self.start()
        self.finish()
        fb_crew.fetch("fix")
        tree = os.path.join(self.root, "tree")
        self.git("worktree", "add", "-q", tree, "fb/fix")
        self.say("commit more.txt", "write-report Outcome: more")
        first = self.git("rev-parse", "fb/fix")
        self.refused(3, fb_crew.fetch, "fix")    # checked out in a worktree
        self.git("commit", "-q", "--allow-empty", "-m", "the owner's own", cwd=tree)
        own = self.git("rev-parse", "fb/fix")
        self.git("worktree", "remove", tree)
        self.refused(3, fb_crew.fetch, "fix")    # changed by the owner
        self.assertEqual((self.git("rev-parse", "fb/fix"), self.boat()["work"]["fetched_head"]), (own, first))

    def test_work_on_another_base_names_the_way_on(self):
        old = self.git("rev-parse", "main")
        self.commit("b.txt", "base two\n")
        self.start()
        sent = self.boat()["work"]["base_commit"]
        self.say("sh git reset -q --hard " + old, "commit new.txt", "write-report Outcome: moved")
        error = self.refused(3, fb_crew.fetch, "fix")
        self.assertIn("does not stand on the commit", str(error))
        self.assertIn("fb_crew.py tell --boat <boat>", error.extra["hint"])
        merge = re.search(r"git merge [0-9a-f]{40}", error.extra["hint"]).group(0)
        self.assertEqual(merge, "git merge " + sent)
        self.say("sh %s -m merged" % merge, "write-report Outcome: merged")
        self.assertEqual(fb_crew.fetch("fix")["commits"], 2)

    def lose_the_boat(self):
        subprocess.run([sys.executable, FAKE, "delete", self.boat()["id"], "--yes", "--json"], stdout=subprocess.DEVNULL)
        fb_boat.sync()
        with fb_common.change() as state:
            self.assertEqual(state["boats"][0]["state"], "gone")
            fb_task.set_state(state, "fix", "working", "a fix was sent back")
            fb_task.set_state(state, "fix", "waiting", "boat lost")

    def again(self):
        """The task on a second boat, finished there. Returns its commit."""
        self.start()
        ident = fb_common.task_boat(fb_common.load(), "fix")["id"]
        with mock.patch.object(Case, "boat", lambda case: fb_common.find_boat(fb_common.load(), fb_common.task_boat(fb_common.load(), "fix")["name"])):
            self.assertEqual(self.boat()["id"], ident)
            self.say("commit second.txt", "write-report Outcome: again")
            return self.git("rev-parse", "HEAD", cwd=self.work())

    def test_the_work_of_a_second_boat_after_the_first_vanished(self):
        self.start()
        self.finish()
        first = fb_crew.fetch("fix")["commit"]
        self.lose_the_boat()
        second = self.again()
        self.assertEqual(fb_crew.fetch("fix")["commit"], second)
        self.assertEqual(self.git("rev-parse", "fb/fix"), second)
        self.assertEqual(self.git("rev-parse", "refs/firstboat/fix.%s" % first[:12]), first, "the first work is kept")

    def test_a_branch_the_owner_changed_after_the_first_boat_is_left_alone(self):
        self.start()
        self.finish()
        fb_crew.fetch("fix")
        self.lose_the_boat()
        self.git("branch", "-f", "fb/fix", "main")
        own = self.git("rev-parse", "fb/fix")
        self.again()
        self.refused(3, fb_crew.fetch, "fix")
        self.assertEqual(self.git("rev-parse", "fb/fix"), own)

    def test_rewritten_history_is_refused(self):
        self.start()
        self.say("sh git checkout -q --orphan x && git commit -q -m new && git branch -M fb/fix", "write-report Outcome: odd")
        self.refused(3, fb_crew.fetch, "fix")
        self.nothing_counts()


class Base(Case):
    def test_the_newest_base_is_merged_on_the_boat_and_comes_back(self):
        self.start()
        self.assertFalse(fb_crew.base("fix")["sent"])
        self.finish()
        fb_crew.fetch("fix")
        fb_boat.resume_boat("boat-1")    # the fetch stopped it
        fb_crew.restart("boat-1")
        old = self.boat()["work"]["base_commit"]
        newest = self.commit("b.txt", "base two\n")
        self.assertEqual(fb_crew.base("fix")["base"], newest)
        self.assertEqual(self.git("rev-parse", "laptop/main", cwd=self.work()), newest)
        said = self.message()    # a crewmate must not skip the new text at the end of the brief
        self.assertIn("git merge laptop/main", said)
        self.assertIn("read the brief again from its end", said)
        self.assertIn("new sections there are part of the work", said)
        self.assertLess(said.index("read the brief again from its end"), said.index("Write a new full report as the last step"))
        self.assertIn("Write the report only when they are done", said)
        # firstboat proves the commit in full with fb_land.py check; a second full proof on the boat is only waiting
        self.assertIn("No conflict: commit, run no test.", said)
        self.assertIn("Conflicts: solve them, run only the tests of the files the merge touched, commit", said)
        self.assertIn("firstboat runs the full proof", said)
        self.assertNotIn("run the proof again", said)
        self.assertEqual((self.task()["state"], self.boat()["work"]["base_commit"]), ("working", old))
        self.say("sh git merge -q laptop/main && echo merged", "write-report Outcome: merged")
        head = fb_crew.fetch("fix")["commit"]
        self.git("merge-base", "--is-ancestor", newest, head)
        self.assertEqual(self.git("rev-parse", "fb/fix"), head)

    def test_the_base_reaches_a_narrow_pane_with_a_draft_left_in_it(self):
        self.start()
        self.commit("b.txt", "base two\n")
        fb_boat.Client().exec(self.boat()["id"], "tmux set-option -w -t =boat-1: window-size manual \\; resize-window -t =boat-1: -x 40 -y 20; "
                              "sleep 0.4; tmux send-keys -t =boat-1: -l %s; sleep 0.4" % shlex.quote("The base moved on. " * 20))
        self.assertTrue(fb_crew.base("fix")["sent"])
        self.assertEqual(len(self.log("line")), 1, "the draft was not sent")
        self.assertIn("git merge laptop/main", self.message())

    def test_sent_is_true_only_when_the_message_is_in_the_inbox(self):
        self.start()
        self.commit("b.txt", "base two\n")
        before = self.task()["state"]
        self.put(self.home("firstboat", "inbox"), "a file where the folder should be")
        self.assertFalse(self.refused(5, fb_crew.base, "fix").extra["told"])
        self.assertEqual((self.task()["state"], self.log("line")), (before, []))
        os.remove(self.home("firstboat", "inbox"))
        self.put(self.home(".fake_claude", "lost-enter"), "")
        with mock.patch.object(fb_crew, "SEEN_TRIES", 2):
            result = fb_crew.base("fix")
        self.assertEqual((result["sent"], result["doorbell"], self.waiting(), self.log("line")), (True, "failed", ["001.msg"], []))
        os.remove(self.home(".fake_claude", "lost-enter"))
        # one look says that Claude ended, the restart sees that it runs: that restart gave it no message, so it is told
        real, looks = fb_crew.pane_of, ["none"]
        with mock.patch.object(fb_crew, "pane_of", lambda *args: (looks.pop(), "") if looks else real(*args)):
            result = fb_crew.base("fix")
        self.assertEqual((result["sent"], result["restarted"], len(self.log("line"))), (True, False, 2))
        self.assertIn("git merge laptop/main", self.message())

    def test_a_project_no_longer_allowed_gets_no_base(self):
        self.start()
        self.commit("b.txt", "base two\n")
        with fb_common.change() as state:
            del state["projects"]["demo"]
        before = len(self.calls("files", "put"))
        self.refused(3, fb_crew.base, "fix")
        self.assertEqual(len(self.calls("files", "put")), before)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(6))
