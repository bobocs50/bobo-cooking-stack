#!/usr/bin/env python3
"""Tests of fb_night.py against the fake boat: give, a night with two dependent tasks, a crashed captain, take. python test_fb_night.py"""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_boat  # noqa: E402
import fb_common  # noqa: E402
import fb_crew  # noqa: E402
import fb_land  # noqa: E402
import fb_night  # noqa: E402
import fb_watch  # noqa: E402
import fb_task  # noqa: E402
import run_tests  # noqa: E402
import test_fb_crew  # noqa: E402


class Night(test_fb_crew.Case):
    def setUp(self):
        super().setUp()
        os.environ["FIRSTBOAT_NIGHT_INTERVAL"] = "0.2"
        self.addCleanup(lambda: os.environ.pop("FIRSTBOAT_NIGHT_INTERVAL", None))
        # firstclaude's registry and the cwd are the test's own, so a real .firstclaude on this laptop never reaches a night
        # the night boat's Claude is the fake claude, which needs a terminal and fails at once: never a real claude of this machine
        config = mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(self.root, "config"),
                                 FIRSTBOAT_NIGHT_CLAUDE=" ".join(map(shlex.quote, (sys.executable, os.path.join(HERE, "fb_fake_claude.py")))))
        config.start()
        self.addCleanup(config.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.add_task("second")
        with fb_common.change() as state:
            state["tasks"][-1]["waits_on"] = ["fix"]
            state["tasks"][0]["proof"] = "test -f new.txt"
            state["tasks"][1]["proof"] = "test -f new.txt && test -f two.txt"
        self.old = fb_crew.START_WAIT

    def captain_box(self):
        row = next(b for b in fb_common.load()["boats"] if b["kind"] == "captain")
        return os.path.join(self.fake, "boxes", row["id"], "home", "firstboat-night")

    def crew_say(self, boat, *lines):
        import shlex
        target = "tmux send-keys -t =%s: " % boat
        row = next(b for b in fb_common.load()["boats"] if b["name"] == boat and b["state"] == "running")
        fb_boat.Client().exec(row["id"], "; ".join("%s -l -- %s; %s Enter" % (target, shlex.quote(l), target) for l in lines))

    def until_status(self, check, what, seconds=40):
        end = time.time() + seconds
        while time.time() < end:
            with contextlib.suppress(OSError, ValueError, StopIteration):
                with open(os.path.join(self.captain_box(), "status.json"), encoding="utf-8") as handle:
                    if check(json.load(handle)):
                        return
            time.sleep(0.3)
        self.fail("did not happen: %s\n%s" % (what, self.captain_log()))

    def captain_log(self):
        text = ""
        for name in ("log", "status.json"):
            with contextlib.suppress(OSError):
                with open(os.path.join(self.captain_box(), name), encoding="utf-8") as handle:
                    text += "--- %s\n%s\n" % (name, handle.read()[-2500:])
        return text

    def test_give_a_night_of_two_dependent_tasks_and_take_it_back(self):
        given = fb_night.give(2, wait=30)
        self.assertTrue(given["locked"])
        self.assertEqual(given["crew_started"], ["fix"])
        self.assertEqual(fb_common.night_row()["status"], "on")
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(lambda s: s["tasks"].get("fix") == "merged", "A merged")
        self.until_status(lambda s: s["tasks"].get("second") in ("sent", "working"), "B started on the same boat")
        self.assertEqual(len(self.calls("new")), 2)    # the crew boat and the captain: no third boat
        self.crew_say("boat-1", "commit two.txt", "write-report Outcome: B")
        self.until_status(lambda s: s["tasks"].get("second") == "merged", "B merged")
        done = os.path.join(self.captain_box(), "done")
        self.until(lambda: os.path.exists(done), "the captain is done")
        taken = fb_night.take(wait=30)
        self.assertTrue(taken["unlocked"])
        self.assertEqual((taken["problems"], taken["from"]), ([], "the night boat's own copy"))
        # the fake claude -p is logged in but answers only "ok": both tasks merged on their proofs, as without Claude
        self.assertIn("- fix at %s: it gave no valid answer; the night went on as without Claude" % self.git("rev-parse", "fb/fix")[:12], taken["morning"])
        self.assertIn("3 calls (2 failed)", taken["morning"], "the login check at give is counted like the others")
        self.assertEqual(self.git("rev-parse", "main"), self.git("rev-parse", "main"))
        date = fb_common.load()["night"]["date"]
        night, one, two = (self.git("rev-parse", "night/" + date), self.git("rev-parse", "fb/fix"), self.git("rev-parse", "fb/second"))
        self.assertEqual(night, two)
        self.git("merge-base", "--is-ancestor", one, two)
        self.assertEqual({row["state"] for row in fb_common.load()["boats"] if row["state"] != "gone"} - {"stopped", "deleted"}, set())
        self.assertEqual(self.task("fix")["state"], "reported")
        second = next(row for row in fb_common.load()["boats"] if row["task"] == "second" and row["state"] != "gone")
        self.assertEqual(["fix"], [item["task"] for item in second["held"]], "a boat that took the next task notes when, for its cost")
        # the proof after the night is the boat's, not the laptop's: the boat is stopped by then, and the task's own boat is found
        # also where the night boat gave it to the next task. The refusal names fb_boat.py resume; after it the proof runs on the boat.
        with self.assertRaises(fb_common.FirstboatError) as stopped:
            fb_land.check_on_boat("fix", ["true"], 60, poll=0.1)
        self.assertIn("fb_boat.py resume --boat boat-1", str(stopped.exception))
        fb_boat.resume_boat("boat-1", fb_boat.Client())
        self.assertTrue(fb_land.check_on_boat("fix", ["true"], 60, poll=0.1)["passed"])

    def test_status_says_done_when_the_night_boat_finished_and_stopped_itself(self):
        self.give()
        done = os.path.join(self.captain_box(), "done")
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(lambda s: s["tasks"].get("second") in ("sent", "working"), "B started on the same boat")
        self.crew_say("boat-1", "commit two.txt", "write-report Outcome: B")
        self.until(lambda: os.path.exists(done), "the night boat is done")
        self.until(lambda: fb_night.status().get("night_boat_is") == "done", "status says done")
        said = fb_night.status()
        self.assertTrue(said["night_boat_note"].endswith("/ahoy takes the work back."), said)
        self.assertIn("done", said["night_boat_note"])
        self.assertNotIn("night_boat_since", said, "the laptop did not see when it stopped: no time is made up")
        self.assertEqual("running", next(b for b in fb_common.load()["boats"] if b["kind"] == "captain")["state"], "status changes no ledger")
        with fb_common.change() as state:     # a time the ledger knows is given
            run = next(b for b in state["boats"] if b["kind"] == "captain")["runs"][-1]
            run["until"] = time.time() - 60
        said = fb_night.status()
        self.assertEqual("done", said["night_boat_is"])
        self.assertEqual(fb_common.stamp(run["until"]), said["night_boat_since"])
        self.assertIn("since " + said["night_boat_since"], said["night_boat_note"])
        fb_night.take(wait=30)

    def test_status_tells_stopped_and_no_answer_apart_from_done(self):
        self.give()
        self.until_status(lambda s: "fix" in s["tasks"], "a look")
        self.assertNotIn("night_boat_is", fb_night.status())      # it answers: night_boat_says only
        with mock.patch.object(fb_night, "read_status", return_value=None):
            said = fb_night.status()
        self.assertEqual(said["night_boat_is"], "no answer")
        self.assertIn("does not answer", said["night_boat_note"])
        self.assertTrue(said["night_boat_note"].endswith("/ahoy takes the work back."))
        self.assertNotIn("night_boat_says", said)
        with mock.patch.object(fb_boat.Client, "list", side_effect=fb_boat.Unreachable("boat list did not answer within 30 s")):
            said = fb_night.status()             # Boat itself does not answer
        self.assertEqual(said["night_boat_is"], "no answer")
        self.assertIn("Boat does not answer", said["night_boat_note"])
        with fb_common.change() as state:      # its time ran out: stopped at its end time, not before
            row = next(b for b in state["boats"] if b["kind"] == "captain")
            row["runs"][-1]["until"] = row["runs"][-1]["deadline"]
            ident = row["id"]
        subprocess.run([sys.executable, test_fb_crew.FAKE, "stop", ident, "--json"], stdout=subprocess.DEVNULL, check=True)
        said = fb_night.status()
        self.assertEqual(said["night_boat_is"], "stopped")
        self.assertIn("since", said["night_boat_note"])
        self.assertTrue(said["night_boat_note"].endswith("/ahoy takes the work back."))
        fb_night.take(wait=30)

    def test_what_the_night_boat_commits_itself_is_signed_with_the_owners_name(self):
        self.git("config", "user.name", "Ada Lovelace")
        self.git("config", "user.email", "ada@mail.example.invalid")
        self.give()
        repo = os.path.join(self.captain_box(), "projects", "demo")
        self.assertEqual((self.git("config", "user.name", cwd=repo), self.git("config", "user.email", cwd=repo)), ("Ada Lovelace", "ada@mail.example.invalid"))
        self.assertNotIn("ada@", json.dumps(self.status_of()))     # not in what the night boat tells

    # ---- helpers
    def give(self, hours=2):
        return fb_night.give(hours, wait=30)

    def status_of(self):
        with open(os.path.join(self.captain_box(), "status.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def keys(self):
        with open(os.path.join(self.fake, "keys.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def run_main(self, module, *argv):
        env = dict(os.environ)    # fb_land.py's `files` takes the logins out of its environment: put it back
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = fb_common.run_main(module.main, list(argv))
        finally:
            os.environ.clear()
            os.environ.update(env)
        return code, out.getvalue()

    # ---- the lock
    def test_the_laptop_is_locked_while_the_captain_is_on_duty_and_free_afterwards(self):
        self.give()
        for module, argv in ((fb_boat, ["stop", "--boat", "boat-1"]), (fb_boat, ["order", "--max", "2"]), (fb_boat, ["sync"]),
                             (fb_crew, ["tell", "--boat", "boat-1", "--text", "x"]), (fb_crew, ["fetch", "--task", "fix"]),
                             (fb_task, ["state", "--task", "fix", "--to", "dropped"]), (fb_task, ["add", "--task", "z", "--project", "demo", "--kind", "ship", "--ask", "x", "--step", "x", "--done-when", "x", "--proof", "true"]),
                             (fb_land, ["check", "--task", "fix", "--proof", "true"]), (fb_watch, [])):
            code, out = self.run_main(module, *argv)
            self.assertEqual(code, 3, (module.__name__, argv, out))
            if True:
                self.assertIn("night boat is on duty", out)
        for module, argv in ((fb_boat, ["list"]), (fb_boat, ["spend"]), (fb_task, ["board"]), (fb_task, ["next"]), (fb_land, ["files", "--task", "fix"])):
            code, out = self.run_main(module, *argv)
            self.assertNotEqual(code, 3 if "night boat" in out else -1, (argv, out))
        self.assertEqual(self.task("fix")["state"], "sent")    # nothing moved
        fb_night.take(wait=30)
        self.assertEqual(self.run_main(fb_boat, "list")[0], 0)
        self.assertIsNone(fb_common.night_row())

    def test_the_night_boats_desktop_shows_a_plain_page_and_looking_in_works_at_night(self):
        given = self.give()
        self.assertEqual("no desktop", given["desktop"])       # the night goes on without one
        row = next(b for b in fb_common.load()["boats"] if b["kind"] == "captain")
        client = fb_boat.Client()
        shown = lambda: client.exec(row["id"], "tmux capture-pane -p -t =page:")[1]
        self.until(lambda: "Boats that run" in shown() and "boat-1" in shown() and "Last look" in shown(), "the page is up")
        page = shown()
        self.assertIn("The night goes until", page)
        with open(os.path.join(self.captain_box(), "key"), encoding="utf-8") as handle:
            self.assertNotIn(handle.read().strip(), page)
        home = os.path.dirname(self.captain_box())
        import fb_fake_boat
        fb_fake_boat.install_desktop(home)
        self.assertEqual("ghostty on :0", fb_night.show_page(client, row))
        self.until(lambda: "Boats that run" in client.exec(row["id"], "tmux -L desk capture-pane -p -t =term:")[1], "the desktop shows it")
        self.assertIn("read-only", client.exec(row["id"], "tmux list-clients -t desktop-page -F '#{client_flags}'")[1])
        self.assertEqual("ghostty on :0", fb_night.show_page(client, row))   # again: still one page, one terminal
        self.assertEqual("1", client.exec(row["id"], "tmux ls | grep -c '^page:'")[1].strip())
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            for name in ("boat-1", row["name"]):
                code, out = self.run_main(fb_boat, "view", "--boat", name)
                self.assertEqual(0, code, out)
                self.assertIn('"desktop"', out)
        self.assertEqual(self.task("fix")["state"], "sent")    # nothing moved
        fb_night.take(wait=30)

    def test_the_page_names_the_boats_what_is_done_what_waits_and_the_end(self):
        state = {"night": {"number": 3, "date": "2026-12-17", "end": 7200.0, "finished": None},
                 "tasks": [{"slug": "a", "state": "reported", "night": {"phase": "merged"}},
                           {"slug": "b", "state": "sent", "night": {"phase": "fixing"}},
                           {"slug": "c", "state": "waiting", "waits_on": ["b"]},
                           {"slug": "d", "state": "question", "night": {"phase": "asked"}}],
                 "boats": [{"name": "boat-1", "kind": "crew", "state": "running", "task": "b", "id": "bx_1"},
                           {"name": "boat-2", "kind": "crew", "state": "stopped", "task": "a"},
                           {"name": "firstboat-night", "kind": "captain", "state": "running"}]}
        text = fb_night.page_text(state, {"time": "2026-12-17 01:00:00", "looks": 7, "network": False, "key": "boat_" + "x" * 30}, 3600.0)
        self.assertIn("1 h 00 min left", text)
        self.assertRegex(text, r"boat-1 +b +fixing")
        for gone in ("boat-2", "firstboat-night", "bx_1", "x" * 30):
            self.assertNotIn(gone, text)
        self.assertRegex(text.split("Done")[1], r"^\n  a +merged")
        self.assertRegex(text.split("\nWaits\n")[1], r"^  c +after b")
        self.assertIn("d", text.split("Waits for you in the morning")[1].split("\nWaits\n")[0])
        self.assertIn("Boat did not answer", text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(fb_common, "load", side_effect=[state, ValueError("odd")]):
            fb_night.page(every=0, rounds=2)
        self.assertEqual(2, out.getvalue().count("\x1b[2J"))    # written anew, also when it cannot be read
        self.assertIn("tries again", out.getvalue())

    def test_the_laptop_watcher_ends_when_the_night_is_given(self):
        lock = fb_watch.Lock(30)
        lock.take(False)
        gone = subprocess.Popen(["true"])
        gone.wait()
        row = lock.read()
        fb_common.write_text(lock.path, json.dumps(dict(row, pid=gone.pid)) + "\n")   # a watcher process that ends at its next beat
        given = self.give()
        self.assertTrue(given["watcher_ended"])
        self.assertTrue(lock.read()["token"].startswith("night-"))
        with self.assertRaises(fb_common.FirstboatError) as caught:
            lock.beat()
        self.assertEqual(caught.exception.code, fb_watch.SUPERSEDED)

    # ---- the key
    def test_the_key_has_five_rights_on_named_boats_and_ends_with_the_night(self):
        self.give(3)
        (record,) = self.keys()
        self.assertEqual(sorted(record["actions"]), sorted(["sandbox.read", "exec", "file.read", "file.write", "sandbox.stop"]))
        ids = {row["id"] for row in fb_common.load()["boats"]}
        self.assertEqual(set(record["boats"]), ids)    # named boats: never a key without boats
        self.assertEqual(len(fb_common.load()["night"]["key"]["boats"]), 2)
        self.assertGreater(record["expires"] - time.time(), 3 * 3600 - 60)    # whole hours, rounded up
        text = open(os.path.join(self.captain_box(), "key")).read().strip()
        for name in ("state.json", "state.json.bak", "events.log"):
            with contextlib.suppress(OSError):
                self.assertNotIn(text, open(os.path.join(fb_common.home(), name)).read())

    def test_with_the_nights_key_a_boat_cannot_be_made_woken_extended_or_deleted(self):
        self.give()
        key = open(os.path.join(self.captain_box(), "key")).read().strip()
        crew = next(r for r in fb_common.load()["boats"] if r["kind"] == "crew")
        before = self.boats()
        old = os.environ.get("BOAT_API_KEY")
        os.environ["BOAT_API_KEY"] = key
        self.addCleanup(lambda: os.environ.pop("BOAT_API_KEY", None))
        client = fb_boat.Client()
        for call in (lambda: client.new("x", "t", "small", 600, None), lambda: client.resume(crew["id"], 600),
                     lambda: client.extend(crew["id"], 600), lambda: client.delete(crew["id"]), lambda: client.fork(crew["id"], "small", 600, "t")):
            with self.assertRaises(fb_common.FirstboatError):
                call()
        self.assertEqual(client.exec(crew["id"], "echo ok")[1].strip(), "ok")
        os.environ.pop("BOAT_API_KEY", None)
        self.assertEqual(self.boats(), before)

    def test_the_captain_code_holds_no_call_that_makes_wakes_extends_deletes_or_pushes(self):
        source = open(os.path.join(HERE, "fb_night.py"), encoding="utf-8").read()
        captain = source[source.index("the night boat\n\ndef captain_state"):]
        for word in ("client.new(", "client.fork(", "client.resume(", "client.extend(", "client.delete(", "resume_boat", "extend_boat",
                     "delete_boat", "start_boat", "start_captain", "dispatch(", '"push"', "push_command", "make_key", "revoke_key"):
            self.assertNotIn(word, captain, word)

    def test_the_night_boat_has_the_templates_claude_login_no_github_login_and_no_remote(self):
        given = self.give()
        self.assertTrue(given["claude_on"])
        self.assertNotIn("not logged in", given["say"])
        self.assertTrue(given["say"].startswith("You can close the laptop"))
        home = os.path.join(self.captain_box(), "..")
        self.assertTrue(os.path.exists(os.path.join(home, ".claude", ".credentials.json")), "a copy of the template, for its Claude")
        self.assertIn("claude", os.listdir(os.path.join(home, "bin")))
        self.assertFalse(os.path.exists(os.path.join(home, ".config", "gh")))
        self.assertEqual("firstboat", next(box for box in self.boats().values() if box["name"] == fb_boat.CAPTAIN_BOAT)["from"])
        self.assertNotIn("off", self.captain_state()["night"]["claude"])
        self.assertEqual({"ok": True, "logged_out": False, "why": ""}, self.captain_state()["night"]["claude"]["check"])
        self.assertEqual((1, 0), (self.captain_state()["night"]["claude"]["calls"], self.captain_state()["night"]["claude"]["failed"]))
        repo = os.path.join(self.captain_box(), "projects", "demo")
        self.assertEqual(self.git("remote", cwd=repo), "")
        self.assertEqual(fb_common.load()["boats"][-1]["size"], "small")

    def night_boat_seen(self, **seen):
        """fb_boat.probe, with these fields changed for the night boat's boat only."""
        probe = fb_boat.probe
        return mock.patch.object(fb_boat, "probe", lambda client, boat: dict(probe(client, boat), **(seen if boat["kind"] == "captain" else {})))

    def test_a_night_boat_with_a_github_login_is_refused(self):
        with self.night_boat_seen(github=True), self.assertRaises(fb_common.FirstboatError) as refused:
            self.give()
        self.assertIn("GitHub login", str(refused.exception))
        self.assertIsNone(fb_common.night_row())
        self.assertTrue(all(rec["revoked"] for rec in self.keys()) if os.path.exists(os.path.join(self.fake, "keys.json")) else True)

    def test_a_night_boat_without_a_claude_login_goes_on_without_its_claude(self):
        with self.night_boat_seen(claude_login=False):
            given = self.give()
        self.assertIn(fb_night.LOGGED_OUT + " You can close the laptop", given["say"])
        self.assertIn("no Claude login", self.captain_state()["night"]["claude"]["off"])
        self.assertEqual(0, self.captain_state()["night"]["claude"]["calls"], "no login files: no call")
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(self.merged(), "A merged on its proof, as without Claude")
        taken = fb_night.take(wait=30)
        self.assertIn("Not asked again after the night boat's boat has no Claude login", taken["morning"])

    def night_boat_prints(self):
        """What the fake claude -p of the night boat's boat got: one record per call."""
        with open(os.path.join(self.captain_box(), "..", "claude.log"), encoding="utf-8") as handle:
            return [row for row in map(json.loads, handle) if row["event"] == "print"]

    def test_a_night_boat_with_login_files_but_not_logged_in_says_so_at_give_and_runs_without_its_claude(self):
        # night 5 (2026-12-17): the files were there, every claude -p call said "Not logged in · Please run /login"
        os.makedirs(os.path.join(self.root, "template", ".fake_claude"))
        self.put(os.path.join(self.root, "template", ".fake_claude", "logged-out"), "")
        given = self.give()
        self.assertIn("The night boat's Claude is not logged in; the night runs without it. You can close the laptop", given["say"])
        self.assertFalse(given["claude_on"])
        self.assertEqual("on", fb_common.night_row()["status"], "the night is not stopped for it")
        count = self.captain_state()["night"]["claude"]
        self.assertTrue(count["check"]["logged_out"])
        self.assertIn("Not logged in", count["off"])
        self.assertEqual((1, 1), (count["calls"], count["failed"]), "its one call is counted like the others")
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(self.merged(), "A merged on its proof, as without Claude")
        self.assertEqual(1, len(self.night_boat_prints()), "not asked again tonight")
        taken = fb_night.take(wait=30)
        self.assertIn("Not asked again after it was not logged in at give: Not logged in", taken["morning"])

    def test_a_claude_login_set_by_the_boats_profile_reaches_the_night_boats_claude(self):
        # night 5 (2026-12-17) as it was: no .credentials.json, the login is CLAUDE_CODE_OAUTH_TOKEN that ~/.profile sets. The probe
        # saw it; the call's environment left it out, and every call said "Not logged in".
        template = os.path.join(self.root, "template")
        os.remove(os.path.join(template, ".claude", ".credentials.json"))
        self.put(os.path.join(template, ".profile"), "export CLAUDE_CODE_OAUTH_TOKEN=fake-login-of-the-template\n")
        given = self.give()
        self.assertTrue(given["claude_on"], given["say"])
        self.assertNotIn("not logged in", given["say"])
        (check,) = self.night_boat_prints()
        self.assertTrue(check["logged_in"])
        self.assertNotIn("BOAT_API_KEY", check["env"])
        self.assertNotIn("off", self.captain_state()["night"]["claude"])

    def test_the_login_check_sees_no_key_and_no_github_login(self):
        with mock.patch.dict(os.environ, GH_TOKEN="ghp_" + "y" * 36, GITHUB_TOKEN="ghp_" + "z" * 36):
            self.give()
        key = open(os.path.join(self.captain_box(), "key"), encoding="utf-8").read().strip()
        (check,) = self.night_boat_prints()
        self.assertTrue(check["logged_in"])
        for name in ("BOAT_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
            self.assertNotIn(name, check["env"])
        self.assertNotIn(key, json.dumps(check))
        self.assertNotIn("ghp_", json.dumps(check))


    def test_the_night_branch_moves_only_forward_and_only_it(self):
        self.give()
        repo = os.path.join(self.captain_box(), "projects", "demo")
        date = fb_common.load()["night"]["date"]
        tip = self.git("rev-parse", "night/" + date, cwd=repo)
        main = self.git("rev-parse", "main", cwd=repo)
        self.assertEqual(tip, main)
        newer = self.commit("n.txt", "n\n")
        self.git("fetch", "-q", self.repo, "main", cwd=repo)
        with self.assertRaises(fb_common.FirstboatError):
            fb_night.move_night(repo, date, tip, tip)
        fb_night.move_night(repo, date, tip, newer)
        self.assertEqual(self.git("rev-parse", "main", cwd=repo), main)    # the base branch never moved
        self.assertEqual(self.git("rev-parse", "night/" + date, cwd=repo), newer)
        with self.assertRaises(fb_common.FirstboatError):
            fb_night.move_night(repo, date, newer, tip)

    def test_keytest_passes_against_the_fake_boat(self):
        self.start()
        result = fb_night.keytest("boat-1")
        self.assertTrue(result["all_pass"], result)
        self.assertEqual(len(result["rows"]), 10)

    # ---- what the captain does with work
    def merged(self, slug="fix"):
        return lambda s: s["tasks"].get(slug) == "merged"

    def test_a_task_that_changes_a_file_that_runs_by_itself_is_held_but_comes_home(self):
        self.give()
        self.crew_say("boat-1", "commit .envrc", "write-report Outcome: A")
        self.until_status(lambda s: s["tasks"].get("fix") == "held", "A held")
        date = fb_common.load()["night"]["date"]
        self.until(lambda: self.status_of()["boats"].get("boat-1") == "stopped", "the held boat is stopped")
        fb_night.take(wait=30)
        self.assertEqual(self.git("rev-parse", "night/" + date), self.git("rev-parse", "main"))    # nothing merged
        self.git("rev-parse", "fb/fix")                                                              # but the branch is here
        self.assertEqual(self.task("fix")["night"]["phase"], "held")
        self.assertEqual(self.task("second")["state"], "waiting")

    def test_a_failed_proof_goes_back_twice_and_then_the_task_is_held(self):
        with fb_common.change() as state:
            state["tasks"][0]["proof"] = "test -f nothing.txt"
        self.give()
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: one")
        self.until_status(lambda s: self.task_phase("fix") == "fixing", "first fix asked")
        self.crew_say("boat-1", "commit new2.txt", "write-report Outcome: two")
        self.until(lambda: len([r for r in self.crew_log() if r["event"] == "line" and r["text"].startswith("New message from firstboat")
                                and "proof failed" in self.message("tell", r["text"])]) >= 2, "second fix asked")
        self.crew_say("boat-1", "commit new3.txt", "write-report Outcome: three")
        self.until_status(lambda s: s["tasks"].get("fix") == "held", "held after the third failure")
        taken = fb_night.take(wait=30)
        self.assertIn("proof failed", self.task("fix")["night"]["why"])
        self.assertIn("held", taken["morning"])
        self.git("rev-parse", "fb/fix")

    def task_phase(self, slug):
        return (fb_common.find_task(self.captain_state(), slug).get("night") or {}).get("phase")

    def captain_state(self):
        with open(os.path.join(self.captain_box(), "home", "state.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def crew_log(self):
        with open(os.path.join(self.fake, "boxes", self.boat()["id"], "home", "claude.log"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def test_a_question_is_kept_the_boat_stopped_and_the_rest_goes_on(self):
        self.give()
        self.crew_say("boat-1", "ask Which colour?")
        self.until_status(lambda s: s["tasks"].get("fix") == "asked", "asked")
        self.until(lambda: self.status_of()["boats"].get("boat-1") == "stopped", "the boat of the question is stopped")
        fb_night.take(wait=30)
        self.assertEqual(self.task("fix")["state"], "question")
        opened = [row for row in fb_common.load()["decisions"] if row["state"] == "open"]
        self.assertIn("Which colour?", opened[0]["question"])

    # ---- a crashed captain, a dead captain boat
    def test_a_crashed_captain_starts_again_and_the_night_goes_on(self):
        self.give()
        pid = int(open(os.path.join(self.captain_box(), "pid")).read())
        os.kill(pid, 9)
        self.until(lambda: int(open(os.path.join(self.captain_box(), "pid")).read()) != pid, "the service starts the captain again")
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(self.merged(), "A merged after the crash")
        fb_night.take(wait=30)
        self.git("merge-base", "--is-ancestor", "main", "fb/fix")

    def test_a_stopped_captain_boat_is_woken_by_take_and_everything_comes_home(self):
        self.give()
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(self.merged(), "A merged")
        captain = next(r for r in fb_common.load()["boats"] if r["kind"] == "captain")
        subprocess.run([sys.executable, test_fb_crew.FAKE, "stop", captain["id"], "--json"], stdout=subprocess.DEVNULL, check=True)
        taken = fb_night.take(wait=30)
        self.assertEqual(taken["from"], "the night boat's own copy")
        self.git("rev-parse", "fb/fix")
        self.assertEqual(self.task("fix")["night_merged"]["exit"], 0)

    def test_a_captain_whose_disk_is_gone_leaves_the_laptops_own_copy_and_no_task_is_sent_twice(self):
        self.give()
        captain = next(r for r in fb_common.load()["boats"] if r["kind"] == "captain")
        subprocess.run([sys.executable, test_fb_crew.FAKE, "delete", captain["id"], "--yes", "--json"], stdout=subprocess.DEVNULL, check=True)
        taken = fb_night.take(wait=30)
        self.assertIn("laptop's own copy", taken["from"])
        self.assertEqual(taken["boats_found"][0]["boat"], "boat-1")
        self.assertIsNone(fb_common.night_row())
        before = len(self.calls("new"))
        self.assertFalse(fb_crew.dispatch("fix")["started"])    # the task still has its boat
        self.assertEqual(len(self.calls("new")), before)

    def test_a_give_without_a_first_look_revokes_the_key_stops_the_captain_and_unlocks(self):
        with unittest.mock.patch.object(fb_night, "first_look", lambda *a: None):
            with self.assertRaises(fb_common.FirstboatError) as caught:
                self.give()
        self.assertEqual(caught.exception.code, 5)
        self.assertIsNone(fb_common.night_row())
        self.assertTrue(all(rec["revoked"] for rec in self.keys()))
        captain = next(r for r in fb_common.load()["boats"] if r["kind"] == "captain")
        self.assertEqual(captain["state"], "stopped")
        self.assertEqual(self.run_main(fb_boat, "list")[0], 0)

    def test_a_wake_task_of_tonight_is_woken_and_one_with_a_question_is_left_alone(self):
        self.start()
        fb_boat.stop_boat("boat-1")
        self.add_task("other")
        self.add_task("asked")
        with fb_common.change() as state:
            fb_task.set_state(state, "asked", "sent", "x")
            fb_task.set_state(state, "asked", "question", "a question")
            state["tasks"][1]["waits_on"] = []
        self.assertEqual(fb_task.plan(fb_common.load())["wake"], ["fix"])    # fix is begun and its boat is stopped
        self.give()
        resumes = [call for call in self.calls("resume")]
        self.assertEqual(len(resumes), 1)    # only the boat of tonight's task was woken: no dispatch of a task that is not tonight's
        self.assertEqual(self.task("asked")["state"], "question")
        self.assertIsNone(fb_common.task_boat(fb_common.load(), "asked"))
        self.assertNotIn("asked", fb_common.load()["night"]["tasks"])
        self.assertEqual(self.task("fix")["state"], "sent")

    def fake_ends(self):
        with open(os.path.join(self.fake, "boats.json"), encoding="utf-8") as handle:
            return {box["name"]: box["deadline"] for box in json.load(handle).values() if box["state"] != "deleted"}

    def ledger_ends(self):
        return {row["name"]: row["runs"][-1]["deadline"] for row in fb_common.load()["boats"] if row["state"] not in ("deleted", "gone")}

    def test_give_renews_the_crew_boats_that_run_already_to_the_end_of_the_night(self):
        """/night-boat 3 with a boat that had 1 hour left: before the fix it kept its stop, and stopped 2 hours before the night's end."""
        self.start()
        self.assertAlmostEqual(3600, self.fake_ends()["boat-1"] - time.time(), delta=60)
        given = fb_night.give(3, wait=30)
        end = fb_common.load()["night"]["end"]
        self.assertEqual(["boat-1"], given["renewed"])
        self.assertAlmostEqual(end, self.fake_ends()["boat-1"], delta=30)
        self.assertAlmostEqual(end, self.ledger_ends()["boat-1"], delta=30)
        names = [call[0] if call[0] != "api-key" else "api-key " + call[1] for call in self.calls()]
        self.assertLess(names.index("extend"), names.index("api-key create"), "renewed before the key is made")
        captain = json.loads(open(os.path.join(self.captain_box(), "home", "state.json"), encoding="utf-8").read())
        self.assertAlmostEqual(end, next(row for row in captain["boats"] if row["name"] == "boat-1")["runs"][-1]["deadline"], delta=30)

    def test_a_boat_started_by_give_is_not_renewed_again(self):
        self.assertEqual([], fb_night.give(3, wait=30)["renewed"])
        self.assertEqual([], self.calls("extend"))

    def test_take_brings_back_the_true_end_times(self):
        self.start()
        fb_night.give(3, wait=30)
        with open(os.path.join(self.fake, "boats.json"), encoding="utf-8") as handle:
            boxes = json.load(handle)
        for box in boxes.values():
            if box["name"] == "boat-1":
                box["deadline"] = int(time.time()) + 5000    # Boat's own count differs from what the ledger and the night boat's copy say
        with open(os.path.join(self.fake, "boats.json"), "w", encoding="utf-8") as handle:
            json.dump(boxes, handle)
        fb_night.take(wait=30)
        self.assertEqual("running", next(row for row in fb_common.load()["boats"] if row["name"] == "boat-1")["state"])
        self.assertEqual(self.fake_ends()["boat-1"], self.ledger_ends()["boat-1"])

    def test_keytest_leaves_no_live_key_when_a_call_fails(self):
        self.start()
        with mock.patch.object(fb_night, "keytest_rows", side_effect=fb_common.FirstboatError(5, "cut")):
            with self.assertRaises(fb_common.FirstboatError):
                fb_night.keytest("boat-1")
        self.assertTrue(all(rec["revoked"] for rec in self.keys()))

    def test_no_page_and_no_printed_text_says_night_captain_or_an_old_command(self):
        import ast
        skills = os.path.dirname(os.path.dirname(HERE))
        texts = [os.path.join(skills, "firstboat", "night.md"), os.path.join(skills, "firstboat", "SKILL.md"), os.path.join(skills, "night-boat", "SKILL.md")]
        old = ("night captain", "/firstboat" + "-afk", "/firstboat" + "-ahoy", "firstboat" + "-afk", "firstboat night-boat")
        for path in texts:
            text = open(path, encoding="utf-8").read().lower()
            for word in old + ("captain",):    # the user is the captain; the boat is the night boat
                self.assertNotIn(word, text, (path, word))
        for gone in ("firstboat" + "-afk", "firstboat" + "-ahoy"):
            self.assertFalse(os.path.exists(os.path.join(skills, gone)), gone)
        self.assertIn("name: night-boat", open(texts[2], encoding="utf-8").read())    # /night-boat is a skill of its own
        self.assertIn("night boat", open(texts[2], encoding="utf-8").read().split("---")[1])
        both = open(texts[0], encoding="utf-8").read()
        self.assertIn("/night-boat", both)
        self.assertIn("fb_boat.py resume", both)           # the proof after take is on the task's own boat, stopped by then
        self.assertNotRegex(both, r"(?i)prove[sd]? it again (on|here|at) the laptop|laptop proves it again")
        self.assertIn("/ahoy", both)
        ahoy = open(os.path.join(skills, "ahoy", "SKILL.md"), encoding="utf-8").read()
        crew = ahoy.split("## Which crew")[1].split("\n## ")[0]    # the night block is the firstboat point of "Which crew", short
        point = next(line for line in crew.splitlines() if line.startswith("- **firstboat**"))
        self.assertIn("fb_night.py", point)
        self.assertIn("take", point)
        self.assertNotIn("fb_night.py", ahoy.replace(point, ""))
        self.assertIn("passed all ten rows on 2026-12-16", open(texts[0], encoding="utf-8").read())
        self.assertNotIn("not verified", open(texts[0], encoding="utf-8").read().lower())
        for name in sorted(os.listdir(HERE)):
            if name.endswith(".py") and not name.startswith("test_"):
                source = open(os.path.join(HERE, name), encoding="utf-8").read()
                for word in old:
                    self.assertNotIn(word, source.lower(), (name, word))
        keys = {"captain", "captain_id"}
        for name in ("fb_night.py", "fb_common.py", "fb_boat.py", "fb_task.py", "fb_watch.py", "fb_crew.py", "fb_land.py"):
            tree = ast.parse(open(os.path.join(HERE, name), encoding="utf-8").read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and "captain" in node.value.lower() and node.value not in keys:
                    self.assertEqual(node.value, "captain", (name, node.value[:80]))    # only the internal kind and state words
        self.assertEqual(fb_boat.CAPTAIN_BOAT, "firstboat-night")

    def laptop_crew(self, state):
        """demo's laptop crew: login-fix in this state on edat-72; .firstclaude is hidden from git as fc_init does it."""
        import fc_crew_fixture
        os.makedirs(os.path.join(self.repo, ".firstclaude"), exist_ok=True)
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a", encoding="utf-8") as handle:
            handle.write(".firstclaude/\n")
        cells = [("login-fix", "ship", "edat-72", "../demo-fc-login-fix", "fc/login-fix", state, "2026-12-17 21:00", "")]
        with open(os.path.join(self.repo, ".firstclaude", "crew.md"), "w", encoding="utf-8") as handle:
            handle.write(fc_crew_fixture.full_crew(task_rows=cells))

    def test_tonight_leaves_out_a_task_that_waits_on_a_laptop_task_and_raises_nothing(self):
        self.laptop_crew("working")
        self.add_task("api")
        with fb_common.change() as state:
            state["tasks"][-1]["waits_on"] = ["laptop:login-fix"]
        self.assertEqual([task["slug"] for task in fb_night.tonight(fb_common.load())], ["fix", "second"])
        self.laptop_crew("landed")
        self.assertEqual([task["slug"] for task in fb_night.tonight(fb_common.load())], ["fix", "second", "api"])
        self.laptop_crew("dropped")
        self.assertEqual([task["slug"] for task in fb_night.tonight(fb_common.load())], ["fix", "second"])

    def test_a_night_with_a_laptop_task_at_work_names_it_and_the_boat_task_that_waits_for_it(self):
        self.laptop_crew("working")
        self.add_task("api-tests")
        with fb_common.change() as state:
            state["tasks"][-1]["waits_on"] = ["laptop:login-fix"]
        given = self.give()
        self.assertEqual(given["stops_with_laptop"], [{"task": "login-fix", "crewmate": "edat-72", "project": "demo"}])
        self.assertEqual(given["waits_for_laptop"], [{"task": "api-tests", "on": ["laptop:login-fix"]}])
        self.assertEqual(given["say"], "On the laptop these stop until you open it again: login-fix (edat-72). "
                                       "These boat tasks wait for them: api-tests. You can close the laptop. /ahoy takes the work back at any hour.")
        self.assertNotIn("api-tests", given["tasks"])
        self.assertEqual(self.task("api-tests")["state"], "waiting")
        said = fb_night.status()
        self.assertEqual(said["stops_with_laptop"], given["stops_with_laptop"])
        self.assertEqual(said["waits_for_laptop"], given["waits_for_laptop"])
        self.assertIn("login-fix (edat-72)", said["laptop_note"])
        fb_night.take(wait=30)

    def test_tasks_on_a_landed_laptop_task_and_a_landed_boat_task_start_in_the_night_and_keep_their_waits_on(self):
        self.laptop_crew("landed")
        self.add_task("old")
        self.add_task("api")
        self.add_task("web")
        with fb_common.change() as state:
            state["tasks"] = [task for task in state["tasks"] if task["slug"] != "second"]
            fb_common.find_task(state, "old")["state"] = "landed"
            fb_common.find_task(state, "api")["waits_on"] = ["laptop:login-fix"]
            fb_common.find_task(state, "web")["waits_on"] = ["old"]
            state["settings"]["max"] = 1    # no free place at the handover: api and web wait in the package for fix's boat
        given = self.give()
        self.assertEqual((given["crew_started"], given["tasks"]), (["fix"], ["fix", "api", "web"]))
        self.crew_say("boat-1", "commit new.txt", "write-report Outcome: A")
        self.until_status(lambda s: s["tasks"].get("api") in ("sent", "working"), "api starts on fix's boat")
        self.crew_say("boat-1", "commit api.txt", "write-report Outcome: api")
        self.until_status(lambda s: s["tasks"].get("web") in ("sent", "working"), "web starts on the same boat")
        fb_night.take(wait=30)
        self.assertEqual(self.task("api")["waits_on"], ["laptop:login-fix"], "the laptop's own state keeps waits_on")
        self.assertEqual(self.task("web")["waits_on"], ["old"])

    def test_a_night_with_only_laptop_work_is_refused_and_says_what_stops(self):
        self.laptop_crew("sent")
        with fb_common.change() as state:
            state["tasks"] = []
        with self.assertRaises(fb_common.FirstboatError) as refused:
            self.give()
        self.assertIn("login-fix (edat-72)", str(refused.exception))
        self.assertEqual(refused.exception.extra["stops_with_laptop"][0]["task"], "login-fix")
        self.assertEqual(self.boats(), {}, "no boat was started")

    def test_status_says_what_the_captain_sees(self):
        self.give()
        self.until_status(lambda s: "fix" in s["tasks"], "a look")
        self.assertEqual(fb_night.status()["night_boat_says"]["tasks"]["fix"], "sent")
        fb_night.take(wait=30)


class FixNotTold(test_fb_crew.Case):
    """A fix that the crewmate was not told is told again at the next look, with the failing lines, and is no used try."""
    COMMIT, TIP = "a" * 40, "b" * 40

    def setUp(self):
        super().setUp()
        fb_night.PROOFS.clear()
        with fb_common.change() as state:
            task = state["tasks"][0]
            task.update(state="reported", commit=self.COMMIT, proof="make test")
            state["night"] = {"status": "on", "date": "2026-12-16", "watch": {}, "events": []}
        self.told, self.proofs = [], []
        self.fail_tells = 1

    def tell(self, name, text, client=None):
        if self.fail_tells:
            self.fail_tells -= 1
            raise fb_common.FirstboatError(fb_common.UNREACHABLE, "the text was not seen arriving on %s" % name)
        self.told.append(text)
        return {"told": True}

    def proof(self, *args):
        self.proofs.append(1)
        return "done", {"passed": False, "exit": 1, "last_lines": ["FAILED test_x: boom"], "why": "ended with exit code 1"}

    def look(self):
        state = fb_common.load()
        task = state["tasks"][0]
        boat = {"name": "boat-1", "id": "bx_1", "task": task["slug"], "work": {"dir": "/work"}}
        with unittest.mock.patch.object(fb_crew, "tell", self.tell), unittest.mock.patch.object(fb_crew, "fetch", lambda *a, **k: {}), \
                unittest.mock.patch.object(fb_crew, "is_ancestor", lambda *a: True), unittest.mock.patch.object(fb_night, "night_tip", lambda *a: self.TIP), \
                unittest.mock.patch.object(fb_land, "changes", lambda *a: ([], [])), unittest.mock.patch.object(fb_night, "run_proof", self.proof):
            return fb_night.process_report(None, state, task, boat)

    def test_a_fix_that_was_not_told_is_told_again_and_is_no_try(self):
        self.assertTrue(self.look().startswith("fix not told"))
        task = fb_common.load()["tasks"][0]
        self.assertNotEqual(task["night"]["phase"], "fixing")     # not "fixing" with nobody told
        self.assertEqual((task["state"], task["night"].get("tries", 0), self.told), ("reported", 0, []))
        self.assertEqual(self.look(), "back to the crewmate")      # the next look
        task = fb_common.load()["tasks"][0]
        self.assertEqual((task["state"], task["night"]["phase"], task["night"]["tries"]), ("working", "fixing", 1))
        self.assertEqual(len(self.told), 1)
        self.assertIn("FAILED test_x: boom", self.told[0])         # with the failing lines
        self.assertEqual(len(self.proofs), 1)                       # the known verdict is not proven again

    def test_tells_that_fail_again_and_again_never_use_up_the_tries(self):
        self.fail_tells = 5
        for _ in range(5):
            self.assertTrue(self.look().startswith("fix not told"))
        task = fb_common.load()["tasks"][0]
        self.assertEqual((task["night"].get("tries", 0), task["night"]["phase"]), (0, "fix not told"))

STUB_CLAUDE = r'''
import json, os, sys, time
here = sys.argv[1]
seen = {"env": dict(os.environ), "prompt": sys.stdin.read(), "argv": sys.argv[2:], "cwd": os.getcwd(), "files": os.listdir(".")}
with open(os.path.join(here, "seen.jsonl"), "a") as handle:
    handle.write(json.dumps(seen) + "\n")
answers = json.load(open(os.path.join(here, "answers.json")))
one = answers.pop(0) if len(answers) > 1 else answers[0]
json.dump(answers, open(os.path.join(here, "answers.json"), "w"))
time.sleep(one.get("sleep", 0))
sys.stdout.write(one.get("out", ""))
sys.exit(one.get("exit", 0))
'''


class StubClaude(test_fb_crew.Case):
    """A night state of the night boat and a stand-in for `claude -p` (FIRSTBOAT_NIGHT_CLAUDE): it writes down what it got, its
    environment, argv and folder included, and gives the answers of answers.json in turn. No real Claude is called."""
    needs_screen = False
    KEY = "boat_" + "k3Y9" * 8

    def setUp(self):
        super().setUp()
        fb_night.PROOFS.clear()
        self.stub = os.path.join(self.root, "stub")
        os.makedirs(self.stub)
        self.put(os.path.join(self.stub, "claude.py"), STUB_CLAUDE)
        patch = mock.patch.dict(os.environ, FIRSTBOAT_NIGHT_CLAUDE=" ".join(map(shlex.quote, (sys.executable, os.path.join(self.stub, "claude.py"), self.stub))),
                                BOAT_API_KEY=self.KEY, GH_TOKEN="ghp_" + "x" * 36)
        patch.start()
        self.addCleanup(patch.stop)
        with fb_common.change() as state:
            state["night"] = {"status": "on", "date": "2026-12-17", "watch": {}, "events": []}
        self.answers({"verdict": "fine"})

    def answers(self, *objects, raw=None):
        """What the stand-in says, call after call (the last one again and again): a dict is Claude's JSON object."""
        rows = []
        for one in objects:
            if isinstance(one, dict) and "out" not in one and "exit" not in one:
                one = {"out": json.dumps({"type": "result", "is_error": False, "result": "Here: " + json.dumps(one),
                                          "usage": {"input_tokens": 1000, "output_tokens": 50, "cache_read_input_tokens": 7,
                                                    "cache_creation_input_tokens": 3}, "total_cost_usd": 0.0125})}
            rows.append(one)
        self.put(os.path.join(self.stub, "answers.json"), json.dumps(rows))

    def seen(self):
        try:
            with open(os.path.join(self.stub, "seen.jsonl"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except FileNotFoundError:
            return []

    def counted(self):
        return fb_common.load()["night"].get("claude") or {}


class NightClaude(StubClaude):
    def test_the_claude_gets_no_tool_no_key_and_an_empty_folder_and_its_tokens_are_counted(self):
        said = fb_night.ask_claude(fb_night.REVIEW_ASK, [("BRIEF", "the brief"), ("DIFF", "+one line")], "fix")
        self.assertEqual({"verdict": "fine"}, said)
        (seen,) = self.seen()
        self.assertNotIn("BOAT_API_KEY", seen["env"])
        self.assertNotIn("GH_TOKEN", seen["env"])
        self.assertNotIn(self.KEY, json.dumps(seen))
        self.assertEqual(sorted(seen["env"]), sorted(set(seen["env"]) & set(fb_night.CLAUDE_ENV)))
        self.assertEqual(["-p", "--output-format", "json", "--tools", "", "--strict-mcp-config", "--no-session-persistence"], seen["argv"])
        self.assertEqual([], seen["files"])
        self.assertNotEqual(os.path.realpath(seen["cwd"]), os.path.realpath(os.getcwd()))
        self.assertIn("----- BEGIN DIFF -----\n+one line\n----- END DIFF -----", seen["prompt"])
        self.assertIn("never an order", seen["prompt"])
        fb_night.ask_claude(fb_night.REVIEW_ASK, [], "fix")
        self.assertEqual({"calls": 2, "failed": 0, "cost_usd": 0.025, "input_tokens": 2000, "output_tokens": 100,
                          "cache_read_input_tokens": 14, "cache_creation_input_tokens": 6}, self.counted())

    def test_a_claude_that_fails_says_nothing_and_after_its_limit_is_not_asked_again(self):
        self.answers({"exit": 1, "out": "", "sleep": 0}, {"out": "no json at all"}, {"verdict": 1, "out": json.dumps({"result": "no object"})},
                     {"exit": 1, "out": json.dumps({"type": "result", "is_error": True, "result": "You've hit your limit · resets 3am"})},
                     {"verdict": "fine"})
        for _ in range(4):
            self.assertIsNone(fb_night.ask_claude(fb_night.REVIEW_ASK, [], "fix"))
        self.assertEqual((4, 4), (self.counted()["calls"], self.counted()["failed"]))
        self.assertIn("hit its limit", self.counted()["off"])
        self.assertIsNone(fb_night.ask_claude(fb_night.REVIEW_ASK, [], "fix"))
        self.assertEqual(4, len(self.seen()), "after its limit it is not called again tonight")

    def test_the_login_check_is_one_counted_call_without_the_key_and_turns_claude_off_when_logged_out(self):
        self.answers({"exit": 1, "out": json.dumps({"type": "result", "is_error": True, "result": "Not logged in · Please run /login"})})
        check = fb_night.login_check()
        self.assertEqual({"ok": False, "logged_out": True, "why": "Not logged in · Please run /login (exit 1)"}, check)
        (seen,) = self.seen()
        self.assertNotIn("BOAT_API_KEY", seen["env"])
        self.assertNotIn("GH_TOKEN", seen["env"])
        self.assertNotIn(self.KEY, json.dumps(seen))
        self.assertEqual(["-p", "--output-format", "json", "--tools", "", "--strict-mcp-config", "--no-session-persistence"], seen["argv"])
        self.assertEqual((1, 1), (self.counted()["calls"], self.counted()["failed"]))
        self.assertIn("not logged in", self.counted()["off"])
        self.assertEqual(check, fb_night.login_check(), "once a night")
        self.assertIsNone(fb_night.ask_claude(fb_night.REVIEW_ASK, [], "fix"))
        self.assertEqual(1, len(self.seen()))
        self.assertEqual(fb_night.LOGGED_OUT, fb_night.claude_words(check))

    def test_claudes_own_login_reaches_it_and_no_other(self):
        with mock.patch.dict(os.environ, CLAUDE_CODE_OAUTH_TOKEN="fake-claude-login", GITHUB_TOKEN="ghp_" + "q" * 36):
            fb_night.login_check()
        (seen,) = self.seen()
        self.assertEqual("fake-claude-login", seen["env"].get("CLAUDE_CODE_OAUTH_TOKEN"))
        for name in ("BOAT_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
            self.assertNotIn(name, seen["env"])

    def test_a_logged_in_login_check_keeps_claude_on(self):
        self.answers({"out": json.dumps({"type": "result", "is_error": False, "result": "ok", "usage": {"input_tokens": 9, "output_tokens": 1}})})
        self.assertEqual({"ok": True, "logged_out": False, "why": ""}, fb_night.login_check())
        self.assertNotIn("off", self.counted())
        self.assertEqual((1, 0, 9), (self.counted()["calls"], self.counted()["failed"], self.counted()["input_tokens"]))
        self.assertEqual("", fb_night.claude_words(self.counted()["check"]))

    def test_a_claude_that_gives_no_answer_in_time_is_ended(self):
        self.answers({"sleep": 30, "out": ""})
        with mock.patch.object(fb_night, "CLAUDE_TIMEOUT", 1):
            began = time.time()
            self.assertIsNone(fb_night.ask_claude(fb_night.REVIEW_ASK, [], "fix"))
        self.assertLess(time.time() - began, 10)
        self.assertIn("no answer in 1 s", self.counted()["last_error"])


class Reading(StubClaude):
    """After a passed proof the night boat's Claude reads brief, report and diff: fine merges, a mistake goes back on send_fix's route."""
    DATE = "2026-12-17"

    def setUp(self):
        super().setUp()
        self.tip = self.git("rev-parse", "HEAD")
        self.git("branch", "night/" + self.DATE)
        self.git("checkout", "-q", "-b", "fb/fix")
        self.work_commit = self.commit("new.txt", "the new line\n")
        self.git("checkout", "-q", "main")
        with fb_common.change() as state:
            state["tasks"][0].update(state="reported", commit=self.work_commit, proof="test -f new.txt")
        fb_common.write_text(os.path.join(fb_common.folder("reports"), "fix.md"), "Outcome: new.txt is there\n")
        self.told, self.stopped, self.passed = [], [], True

    def look(self, steering=()):
        state = fb_common.load()
        task = state["tasks"][0]
        boat = {"name": "boat-1", "id": "bx_1", "task": "fix", "work": {"dir": "/work"}}
        record = {"passed": self.passed, "exit": 0 if self.passed else 1, "last_lines": ["ok"], "why": ""}
        with mock.patch.object(fb_crew, "tell", lambda name, text, client=None: self.told.append(text)), \
                mock.patch.object(fb_crew, "fetch", lambda *a, **k: {}), \
                mock.patch.object(fb_land, "changes", lambda *a: ([], [{"path": path, "why": "steers"} for path in steering])), \
                mock.patch.object(fb_night, "run_proof", lambda *a: ("done", record)), \
                mock.patch.object(fb_boat, "stop_boat", lambda name, client=None: self.stopped.append(name)):
            return fb_night.process_report(None, state, task, boat)

    def night(self):
        return self.git("rev-parse", "night/" + self.DATE)

    def marks(self):
        return fb_common.load()["tasks"][0].get("night") or {}

    def test_fine_merges_and_the_claude_read_brief_report_and_diff_but_never_the_key(self):
        self.assertEqual("merged", self.look())
        self.assertEqual(self.work_commit, self.night())
        (seen,) = self.seen()
        for part in ("the brief of fix", "Outcome: new.txt is there", "+the new line"):
            self.assertIn(part, seen["prompt"])
        self.assertNotIn(self.KEY, json.dumps(seen))
        self.assertEqual("fine", self.marks()["read"][0]["verdict"])
        self.assertEqual([], self.told)

    def test_a_failed_proof_is_not_read(self):
        self.passed = False
        self.assertEqual("back to the crewmate", self.look())
        self.assertEqual([], self.seen(), "the reading comes only after a passed proof: it never replaces it")

    def test_sent_back_with_the_concrete_mistake_on_the_route_of_a_fix(self):
        self.answers({"verdict": "send back", "mistake": "new.txt holds 'the new line', the brief asks for two lines"})
        self.assertEqual("back to the crewmate", self.look())
        self.assertEqual(self.tip, self.night(), "nothing merged")
        (text,) = self.told
        self.assertIn("the brief asks for two lines", text)
        task = fb_common.load()["tasks"][0]
        self.assertEqual(("working", "fixing", 1), (task["state"], task["night"]["phase"], task["night"]["tries"]))
        self.assertIn("sent back by the night boat's Claude", task["history"][-1]["note"] if isinstance(task["history"][-1], dict) else task["history"][-1])

    def test_sent_back_too_often_is_held_and_not_sent_again(self):
        self.answers({"verdict": "send back", "mistake": "still one line"})
        with fb_common.change() as state:
            state["tasks"][0]["night"] = {"tries": fb_night.FIX_TRIES}
        self.assertEqual("held", self.look())
        self.assertEqual([], self.told)
        self.assertEqual(["boat-1"], self.stopped)
        self.assertEqual(self.tip, self.night())
        self.assertEqual("held", self.marks()["phase"])
        self.assertIn("still one line", self.marks()["why"])

    def test_a_task_held_for_files_that_steer_claude_stays_held_and_is_read(self):
        self.assertEqual("held", self.look(steering=[".claude/settings.json"]))
        self.assertEqual(1, len(self.seen()))
        self.assertEqual(("held", "fine"), (self.marks()["phase"], self.marks()["read"][0]["verdict"]))
        self.assertEqual((self.tip, []), (self.night(), self.told), "a fine reading never lets it through")

    def test_a_claude_that_fails_leaves_the_night_as_without_it(self):
        self.answers({"exit": 1, "out": ""})
        self.assertEqual("merged", self.look())
        self.assertEqual(self.work_commit, self.night())
        self.assertIsNone(self.marks()["read"][0]["verdict"])
        self.answers({"out": json.dumps({"result": '{"verdict": "send back"}'})})    # a send back without a mistake is no valid answer
        with fb_common.change() as state:
            state["tasks"][0].update(state="reported", commit=self.work_commit)
            state["tasks"][0]["night"] = {}
        self.git("update-ref", "refs/heads/night/" + self.DATE, self.tip)
        self.assertEqual("merged", self.look())


class Questions(StubClaude):
    """A boat's question is answered at night only from the brief or the project's notes, quoted; else it waits for the owner."""
    DATE = "2026-12-17"
    RULE = "Buttons are blue in this project, never red."

    def setUp(self):
        super().setUp()
        self.commit("AGENTS.md", "# Rules\n\n%s\n" % self.RULE)
        self.git("branch", "night/" + self.DATE)
        fb_common.write_text(fb_task.brief_path("fix"), "# fix\n\nMake the login button. Use the colour of the design page.\n")
        with fb_common.change() as state:
            state["tasks"][0]["state"] = "working"
        self.given, self.stopped = [], []

    def ask(self, question="Which colour should the button have?"):
        task = fb_common.load()["tasks"][0]
        boat = {"name": "boat-1", "id": "bx_1", "task": "fix"}
        with mock.patch.object(fb_crew, "question", lambda slug, client=None: question), \
                mock.patch.object(fb_crew, "answer", lambda slug, text, client=None: self.given.append(text)), \
                mock.patch.object(fb_boat, "stop_boat", lambda name, client=None: self.stopped.append(name)):
            return fb_night.process_question(None, task, boat)

    def marks(self):
        return fb_common.load()["tasks"][0].get("night") or {}

    def kept(self):
        task = fb_common.load()["tasks"][0]
        self.assertEqual(("question", "asked", [], ["boat-1"]), (task["state"], task["night"]["phase"], self.given, self.stopped))
        return task["night"]["kept"]

    def test_answered_from_the_projects_notes_and_the_place_is_named(self):
        self.answers({"answer": "found", "place": "agents.md", "quote": "Buttons are blue in this project", "text": "Make it blue."})
        self.assertEqual("answered", self.ask())
        (text,) = self.given
        self.assertIn('from AGENTS.md, which says: "Buttons are blue in this project"', text)
        self.assertIn("Make it blue.", text)
        self.assertEqual([], self.stopped)
        (row,) = self.marks()["answers"]
        self.assertEqual(("AGENTS.md", "Which colour should the button have?"), (row["place"], row["question"]))
        prompt = self.seen()[0]["prompt"]
        self.assertIn(self.RULE, prompt)
        self.assertIn("Make the login button", prompt)
        self.assertIn("Never decide a value, a design, money, a merge", prompt)

    def test_answered_from_the_brief(self):
        self.answers({"answer": "found", "place": "brief", "quote": "Use the colour of the design page", "text": "Take the design page's."})
        self.assertEqual("answered", self.ask())
        self.assertIn("from brief", self.given[0])

    def test_kept_for_the_owner_when_nothing_answers_it(self):
        self.answers({"answer": "owner"})
        self.assertEqual("asked", self.ask("Should we spend $40 on a bigger boat?"))
        self.assertIn("neither the brief nor", self.kept())

    def test_kept_when_the_quote_is_not_in_the_place_it_names(self):
        self.answers({"answer": "found", "place": "brief", "quote": "Buttons are red, always red.", "text": "Red."})
        self.assertEqual("asked", self.ask())
        self.assertIn("quoted exactly", self.kept())

    def test_kept_when_the_claude_fails(self):
        self.answers({"exit": 1, "out": ""})
        self.assertEqual("asked", self.ask())
        self.assertIn("no valid answer", self.kept())

    def test_a_task_that_asks_again_and_again_waits_for_the_owner(self):
        self.answers({"answer": "found", "place": "brief", "quote": "Use the colour of the design page", "text": "That one."})
        for _ in range(fb_night.ANSWERS_MAX):
            self.assertEqual("answered", self.ask())
            with fb_common.change() as state:
                state["tasks"][0]["state"] = "working"
        self.assertEqual("asked", self.ask())
        self.assertEqual(fb_night.ANSWERS_MAX, len(self.seen()), "not asked a third time")
        self.given = self.given[fb_night.ANSWERS_MAX:]
        self.assertIn("answered from the notes tonight already", self.kept())


class Morning(unittest.TestCase):
    """The morning page's part of the night boat's Claude."""

    def test_read_sent_back_answered_the_decisions_by_weight_and_the_tokens(self):
        data = {"claude": {"calls": 5, "failed": 1, "cost_usd": 0.31, "input_tokens": 52000, "output_tokens": 900,
                           "cache_read_input_tokens": 10, "cache_creation_input_tokens": 4, "last_error": "api: exit 1"},
                "tasks": [
                    {"slug": "api", "night_merged": {"commit": "c" * 40}, "night": {"phase": "merged", "read": [
                        {"verdict": "send back", "mistake": "the 404 case returns 200", "commit": "a" * 40},
                        {"verdict": None, "why": "it gave no valid answer", "commit": "c" * 40}]}},
                    {"slug": "web", "night": {"phase": "asked", "question": "Which price?", "kept": "neither the brief nor the project's notes answer it"}},
                    {"slug": "hooks", "night": {"phase": "held", "why": "a file that runs by itself or steers Claude changed: .claude/settings.json",
                                                "read": [{"verdict": "fine", "commit": "d" * 40}]}},
                    {"slug": "docs", "night": {"phase": "merged", "read": [{"verdict": "fine", "commit": "e" * 40}],
                                               "answers": [{"question": "Which file?", "place": "brief", "quote": "Write it to docs/a.md"}]}},
                    {"slug": "late", "night": {"phase": "held", "why": "the proof passed, but the night boat's Claude still finds a mistake, "
                                                                       "and the 2 fixes are used: x", "read": [{"verdict": "send back", "mistake": "x"}]}},
                    {"slug": "slow", "night": {"phase": "held", "why": "the proof failed 3 times"}}]}
        text = "\n".join(fb_night.claude_lines(data))
        fine = text.split("Read and found fine:\n")[1].split("\nSent back:")[0]
        self.assertEqual("- hooks at dddddddddddd\n- docs at eeeeeeeeeeee", fine)
        self.assertIn("- api at aaaaaaaaaaaa: the 404 case returns 200", text.split("Sent back:")[1].split("Answered:")[0])
        self.assertIn('- docs asked "Which file?": answered from brief, which says "Write it to docs/a.md"', text)
        self.assertIn("- api at cccccccccccc: it gave no valid answer; the night went on as without Claude", text)
        decide = text.split("weightiest first:\n")[1].splitlines()
        self.assertEqual(["1. hooks", "2. late", "3. slow", "4. web", "5. api"], [line.split(" is ")[0].split(" asks")[0].split(" was ")[0]
                                                                              for line in decide[:5]])
        self.assertIn("(read: fine)", decide[0])
        self.assertIn("kept: neither the brief", decide[3])
        self.assertIn("5 calls (1 failed), input_tokens 52000, output_tokens 900, cache_read_input_tokens 10, cache_creation_input_tokens 4; $0.3100", text)

    def test_a_night_without_its_notes_or_without_a_call_says_so(self):
        self.assertIn("could not be read", fb_night.claude_lines(None)[-1])
        text = "\n".join(fb_night.claude_lines({"tasks": [], "claude": {}}))
        self.assertIn("it was not called tonight", text)
        self.assertIn("For you to decide, the weightiest first:\n- nothing", text)


class Narrow(test_fb_crew.Case):
    """The night boat's look at the screens measured from 46 to 140 columns (screens_fixture.py): a turn whose clock runs on is
    silence, never a restart or a used-up model; a screen with new words is a change."""

    def setUp(self):
        super().setUp()
        with fb_common.change() as state:
            state["night"] = {"status": "on", "date": "2026-12-16", "watch": {}, "events": []}
        self.done = []

    def look(self, pane, now):
        state = fb_common.load()
        boat = {"name": "boat-1", "id": "bx_1", "task": state["tasks"][0]["slug"], "claude": {"mode": "auto"}}
        look = {"session": "alive", "pane": pane, "head": "a" * 40, "dirty": 0}
        with mock.patch.object(fb_crew, "tell", lambda *a, **k: self.done.append("tell")), \
                mock.patch.object(fb_crew, "restart", lambda *a, **k: self.done.append("restart")):
            fb_night.watch_boat(None, state, state["tasks"][0], boat, look, now)
        night = fb_common.load()["night"]
        return night["watch"]["bx_1"]["changed"], night["events"]

    def test_every_measured_screen(self):
        import re
        import screens_fixture
        for at, (name, does, width, rows) in enumerate(screens_fixture.measured()):
            pane = fb_common.plain("\n".join(rows))
            start = 1000.0 * (at + 1)
            self.assertEqual((start, []), self.look(pane, start), name)
            later = re.sub(r"(?m)^[·✢✳✶✻✽*](.*….*)$", lambda m: "✻" + re.sub(r"\d+s\b", "59s", m.group(1)), pane)
            self.assertEqual((start, []), self.look(later, start + 60), name + ": only the clock moved")
            self.assertEqual(start + 120, self.look(pane + "\n● new words", start + 120)[0], name)
        self.assertEqual([], self.done, "nothing was told or restarted within the silence")


class WhichNightBoat(unittest.TestCase):
    """The ledger keeps the night boats of earlier nights, deleted, under the same name: status reads tonight's."""

    def word(self, state_tonight, live):
        rows = [{"id": "id-%d" % number, "name": "firstboat-night", "kind": "captain", "state": state, "runs": [{"until": until, "deadline": 9000}]}
                for number, (state, until) in enumerate((("deleted", 1000), ("deleted", 5000), (state_tonight, None if live else 9000)))]
        client = mock.Mock()
        client.list.return_value = [{"id": "id-2", "state": "running"}] if live else []
        with mock.patch.object(fb_night, "read_status", side_effect=lambda _client, row: {"read": row["id"]}):
            return fb_night.night_boat_word({"boats": rows}, {"captain": "firstboat-night"}, client)

    def test_tonights_runs_beside_two_deleted_ones(self):
        self.assertEqual(("running", None, None, {"read": "id-2"}), self.word("running", True))

    def test_when_tonights_is_gone_too_the_time_is_the_newest_ones(self):
        word, since, sentence, _says = self.word("gone", False)
        self.assertEqual(("stopped", fb_common.stamp(9000)), (word, since))
        self.assertIn(since, sentence)


class Help(unittest.TestCase):
    """/night-boat help: a short page that reads the state and starts nothing, also while a night is on."""

    def page(self, home):
        said = io.StringIO()
        with mock.patch.dict(os.environ, {"FIRSTBOAT_HOME": home}), mock.patch.object(fb_boat, "Client", side_effect=AssertionError("help asks Boat")), \
                mock.patch.object(fb_night, "give", side_effect=AssertionError("help gives the night")), contextlib.redirect_stdout(said):
            self.assertEqual(0, fb_night.main(["help"]))
        page = said.getvalue()
        page.encode("ascii")
        self.assertEqual([], [line for line in page.splitlines() if len(line) > 80], "it fits 80 columns")
        self.assertLess(len(page.splitlines()), 25, "one screen")
        return page

    def test_with_no_folder_nothing_is_made(self):
        with tempfile.TemporaryDirectory() as top:
            home = os.path.join(top, "never")
            page = self.page(home)
            self.assertFalse(os.path.exists(home))
        for words in ("/night-boat 2", "10 hours", "/ahoy", "never into main", "cents an hour", "No night is on."):
            self.assertIn(words, page)
        for words in ("A Claude there reads that work against its brief", "only from the brief or notes", "uses your Claude limit", "shows its tokens"):
            self.assertIn(words, " ".join(page.split()))

    def test_while_a_night_is_on_it_names_the_end_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.dict(os.environ, {"FIRSTBOAT_HOME": home}):
                with fb_common.change() as state:
                    state["night"] = {"status": "on", "number": 3, "since": "2026-12-17 22:00:00", "end": 1797580800.0}
                with open(fb_common.state_path(), "rb") as handle:
                    before = handle.read()
            page = self.page(home)
            with mock.patch.dict(os.environ, {"FIRSTBOAT_HOME": home}), open(fb_common.state_path(), "rb") as handle:
                self.assertEqual(before, handle.read())
        self.assertIn("A night is on since 2026-12-17 22:00:00.\n  It ends at %s at the latest." % fb_common.stamp(1797580800.0), page)
        self.assertNotIn("No night is on", page)

    def test_the_skill_sends_help_to_the_page_before_anything_else(self):
        with open(os.path.join(HERE, "..", "..", "night-boat", "SKILL.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('fb_night.py" help', text)
        self.assertLess(text.index('fb_night.py" help'), text.index('fb_task.py" board'))


class LongProof(unittest.TestCase):
    """The proof of the night boat is fb_crew.prove_in_clean_copy, run in a thread: the looks go on while it runs."""
    BOAT = {"name": "boat-1", "id": "bx_1", "task": "t1"}
    JOB = {"dir": "/work"}

    def setUp(self):
        fb_night.PROOFS.clear()
        self.addCleanup(fb_night.PROOFS.clear)

    def test_a_long_proof_does_not_hold_the_look(self):
        release, seen = threading.Event(), []
        record = {"passed": True, "exit": 0, "last_lines": ["ok"], "why": ""}

        def slow(client, boat, folder, commit, commands, timeout=0, poll=None):
            seen.append((folder, commit, commands, timeout))
            release.wait(20)
            return record
        with unittest.mock.patch.object(fb_crew, "prove_in_clean_copy", slow):
            began = time.time()
            self.assertEqual(fb_night.run_proof(None, self.BOAT, self.JOB, "a" * 40, "make test"), ("running", None))
            self.assertEqual(fb_night.run_proof(None, self.BOAT, self.JOB, "a" * 40, "make test"), ("running", None))   # one proof, not two
            self.assertLess(time.time() - began, 5)
            release.set()
            fb_night.PROOFS["t1"]["thread"].join(10)
            self.assertEqual(fb_night.run_proof(None, self.BOAT, self.JOB, "a" * 40, "make test"), ("done", record))
        self.assertEqual(seen, [("/work", "a" * 40, ["make test"], fb_night.PROOF_TIMEOUT)])

    def test_no_answer_is_no_verdict_and_is_tried_again(self):
        def silent(*args, **kwargs):
            raise fb_common.FirstboatError(fb_common.UNREACHABLE, "no answer")
        with unittest.mock.patch.object(fb_crew, "prove_in_clean_copy", silent):
            fb_night.run_proof(None, self.BOAT, self.JOB, "b" * 40, "x")
            fb_night.PROOFS["t1"]["thread"].join(10)
            self.assertEqual(fb_night.run_proof(None, self.BOAT, self.JOB, "b" * 40, "x"), ("none", None))
            self.assertNotIn("t1", fb_night.PROOFS)
            self.assertEqual(fb_night.run_proof(None, self.BOAT, self.JOB, "b" * 40, "x"), ("running", None))   # the next look starts it again

    def test_a_new_commit_starts_a_new_proof(self):
        gate = threading.Event()
        commits = []

        def hold_on(client, boat, folder, commit, commands, timeout=0, poll=None):
            commits.append(commit)
            gate.wait(20)
            return {"passed": True, "exit": 0, "last_lines": [], "why": ""}
        with unittest.mock.patch.object(fb_crew, "prove_in_clean_copy", hold_on):
            fb_night.run_proof(None, self.BOAT, self.JOB, "c" * 40, "x")
            fb_night.run_proof(None, self.BOAT, self.JOB, "d" * 40, "x")
            end = time.time() + 10
            while len(commits) < 2 and time.time() < end:   # both proofs have begun; then they may end
                time.sleep(0.01)
            gate.set()
        self.assertEqual(sorted(commits), ["c" * 40, "d" * 40])


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(4))
