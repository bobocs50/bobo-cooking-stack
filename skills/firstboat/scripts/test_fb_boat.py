#!/usr/bin/env python3
"""Tests of fb_boat.py against the fake boat program. Run: python test_fb_boat.py"""

import contextlib
import glob
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_afk_contract   # noqa: E402
import fb_boat   # noqa: E402
import fb_common   # noqa: E402
import fc_lock_fixture  # noqa: E402
import fb_fake_boat   # noqa: E402
import fb_land   # noqa: E402
import fb_pipeline_spend   # noqa: E402
import fb_task   # noqa: E402
import run_tests   # noqa: E402

FAKE = os.path.join(HERE, "fb_fake_boat.py")
SCRIPT = os.path.join(HERE, "fb_boat.py")
DESKTOP_SECRET = "FAKE-DESKTOP-SECRET"
HAS_BASH = fb_fake_boat.bash() is not None
needs_bash = unittest.skipUnless(HAS_BASH, "the fake boat needs bash to run commands (on Windows: Git's)")
needs_tmux = unittest.skipIf(fb_fake_boat.NO_TMUX, fb_fake_boat.NO_TMUX)


# after a tmux line on a boat: wait (at most 10 s) until this text stands in the pane of boat-1
SHOWN = "; for i in $(seq 500); do tmux capture-pane -p -t =boat-1: 2>/dev/null | grep -q '%s' && break; sleep 0.02; done"


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fb-test-")
        self.addCleanup(temp.cleanup)
        self.root = os.path.realpath(temp.name)
        self.home, self.fake = self.path("home"), self.path("fake")
        os.makedirs(self.fake)
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        # view and template-make put a terminal on the boat's screen; the fake boat runs that here, where it would open a real
        # window on this machine's display (shared with every other test and the person at it): a stand-in that only writes it down
        self.write(self.path("stand-ins", "gnome-terminal"), "#!/bin/sh\necho \"$*\" >> \"$HOME/gnome-terminal.log\"\n")
        os.chmod(self.path("stand-ins", "gnome-terminal"), 0o755)
        env["PATH"] = fc_lock_fixture.path_with_claude(self.path("stand-ins"))
        env.update(FIRSTBOAT_HOME=self.home, FAKE_BOAT_DIR=self.fake, BOAT_BIN=FAKE, FIRSTBOAT_PAUSE="0.01", HOME=self.path("user"), USERPROFILE=self.path("user"),
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1")
        patched = mock.patch.dict(os.environ, env, clear=True)
        patched.start()
        self.addCleanup(patched.stop)
        self.template = self.path("template")
        self.write(self.path("template", ".claude", ".credentials.json"), "{}")
        os.makedirs(self.path("template", "bin"))
        self.put_json("snapshots.json", {"firstboat": self.template})
        self.project = self.path("project")
        os.makedirs(self.project)
        with fb_common.change() as state:
            state["projects"]["p"] = {"path": self.project, "allowed": "now", "words": "yes"}
            state["settings"]["size"] = "large"   # the $100 plan's way, which the older tests are about; Plan20 uses the new default
        self.addCleanup(self.end_boats)

    def end_boats(self):
        for ident, box in self.boxes().items():
            if box["state"] != "deleted":
                subprocess.run([sys.executable, FAKE, "delete", ident, "--yes"], stdout=subprocess.DEVNULL, timeout=30)
        # tmux folders of boats that a test took out of the fake's list
        mark = hashlib.sha1(self.fake.encode("utf-8")).hexdigest()[:8]
        for folder in glob.glob(os.path.join(tempfile.gettempdir(), "fb-%s-*" % mark)):
            shutil.rmtree(folder, ignore_errors=True)

    # ---- helpers
    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def put_json(self, name, value):
        self.write(os.path.join(self.fake, name), json.dumps(value))

    def boxes(self):
        with contextlib.suppress(FileNotFoundError):
            with open(os.path.join(self.fake, "boats.json"), encoding="utf-8") as handle:
                return json.load(handle)
        return {}

    def live(self):
        return [box for box in self.boxes().values() if box["state"] != "deleted"]

    def calls(self, command):
        with contextlib.suppress(FileNotFoundError):
            with open(os.path.join(self.fake, "calls.jsonl"), encoding="utf-8") as handle:
                return [argv for argv in map(json.loads, handle) if argv[0] == command]
        return []

    def fault(self, on, kind, times=1):
        self.put_json("faults.json", [{"on": on, "kind": kind, "times": times}])

    def faults(self, *faults):
        self.put_json("faults.json", [{"on": on, "kind": kind, "times": times} for on, kind, times in faults])

    def add_tasks(self, *slugs, **fields):
        with fb_common.change() as state:
            for slug in slugs:
                task = {"slug": slug, "kind": "ship", "project": "p", "state": "waiting", "ask": "x", "waits_on": [], "boat": None, "history": []}
                state["tasks"].append(dict(task, **fields))

    def cli(self, *argv):
        done = subprocess.run([sys.executable, SCRIPT] + list(argv), capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual("", done.stderr if done.returncode not in (0, 2) else "")
        return done.returncode, json.loads(done.stdout) if done.stdout else {}

    def refused(self, code, function, *args, **kwargs):
        with self.assertRaises(fb_common.FirstboatError) as caught:
            function(*args, **kwargs)
        self.assertEqual(code, caught.exception.code, str(caught.exception))
        return str(caught.exception)

    def row(self, name="boat-1"):
        return [boat for boat in fb_common.load()["boats"] if boat["name"] == name][-1]

    def edit(self, name="boat-1", **fields):
        with fb_common.change() as state:
            [boat for boat in state["boats"] if boat["name"] == name][-1].update(fields)

    def age(self, seconds, name="boat-1"):
        """Make the last call on a boat look older."""
        with fb_common.change() as state:
            row = [boat for boat in state["boats"] if boat["name"] == name][-1]
            row["since"] -= seconds
            row["runs"][-1]["from"] -= seconds
            row["runs"][-1]["deadline"] -= seconds

    def ledger(self, *boats):
        """Boats that exist only in the ledger."""
        with fb_common.change() as state:
            for number, fields in enumerate(boats, 50):
                row = {"name": "boat-%d" % number, "number": number, "id": "bx_x%d" % number, "token": "t%d" % number, "kind": "crew",
                       "state": "running", "size": "large", "task": None, "project": None, "runs": [], "created": "", "note": "",
                       "work": None, "claude": None}
                state["boats"].append(dict(row, **fields))


# ---------------------------------------------------------------- without the need for bash on the boat

TEMPLATE_NAME = "firstboat-template"


class Pure(Case):
    def test_settings_are_checked(self):
        good = [("max", "30", 30), ("limit", "100", 100.0), ("ttl", "600", 600), ("size", "small", "small"),
                ("mode", "bypassPermissions", "bypassPermissions"), ("template", "my-box", "my-box"), ("boat", FAKE, FAKE)]
        for key, text, value in good:
            self.assertEqual(value, fb_boat.save_settings({key: text})["settings"][key])
        bad = [("max", "0"), ("max", "31"), ("max", "2.5"), ("limit", "0"), ("limit", "101"), ("limit", "nan"), ("limit", "inf"), ("ttl", "599"),
               ("ttl", "86401"), ("size", "huge"), ("mode", "plan"), ("template", "--no-env"), ("template", "bsh_abc"), ("template", ""),
               ("boat", self.path("none")), ("other", "1")]
        for key, text in bad:
            self.refused(2, fb_boat.save_settings, {key: text})
        self.assertEqual((2, False), (lambda done: (done[0], done[1]["ok"]))(self.cli("order", "--max", "31")))
        code, out = self.cli("order", "--max", "5", "--limit", "7")
        self.assertEqual((0, 5, 7.0, 0), (code, out["max"], out["limit"], out["running"]))
        self.assertEqual(5.0, self.cli("order", "--max", "5")[1]["limit"], "the limit of the last order does not stay")

    def test_an_order_over_running_boats_names_the_values_it_replaces(self):
        self.assertEqual(0, self.cli("order", "--max", "5", "--limit", "10", "--hours", "10")[0])
        out = self.cli("order", "--max", "2")[1]
        self.assertNotIn("warning", out, "no boat runs: nothing to warn about")
        self.cli("order", "--max", "5", "--limit", "10", "--hours", "10")
        with fb_common.change() as state:
            state["boats"].append({"name": "boat-1", "state": "running", "task": "x"})
        out = self.cli("order", "--max", "2")[1]
        self.assertEqual({"max": 5, "limit": 10.0, "hours": 10.0}, out["previous"])
        self.assertIn("were running under max 5", out["warning"])

    def test_an_order_warns_of_a_main_checkout_left_on_a_task_branch(self):
        def order(folder):
            done = subprocess.run([sys.executable, SCRIPT, "order", "--max", "2"], cwd=folder, capture_output=True, encoding="utf-8", timeout=60)
            self.assertEqual(0, done.returncode, done.stderr)
            return json.loads(done.stdout).get("tangles", [])

        def git(folder, *args):
            fb_common.git(folder, "-c", "user.name=t", "-c", "user.email=t@t", *args)

        other = self.path("other")   # a repo that is not allowed yet: the first order in it
        os.makedirs(other)
        for folder in (self.project, other):
            git(folder, "init", "-q", "-b", "main")
            git(folder, "commit", "-q", "--allow-empty", "-m", "start")
        self.assertEqual([], order(other))
        git(self.project, "checkout", "-q", "-b", "fb/left")
        found = order(self.root)
        self.assertEqual(1, len(found), found)
        self.assertIn("feature branch 'fb/left' (expected 'main')", found[0])
        self.assertIn("A boat gets the branch the main checkout is on: now 'fb/left'", found[0])
        self.assertEqual(found, order(self.project), "the allowed project is not named twice")
        git(other, "checkout", "-q", "-b", "fc/more")
        self.assertEqual(2, len(order(other)))
        self.assertTrue(fb_land.remove_folder(self.project))   # git's objects are read-only: on Windows a plain rmtree fails
        self.assertEqual(1, len(order(other)), "a project whose folder is gone does not stop the order")

    def test_a_missing_boat_program_names_where_to_get_it(self):
        with mock.patch.object(fb_boat.shutil, "which", return_value=None), \
                mock.patch.dict(os.environ, {"HOME": self.path("nohome"), "USERPROFILE": self.path("nohome")}), \
                mock.patch.dict(os.environ):
            os.environ.pop("BOAT_BIN", None)
            with self.assertRaises(fb_common.FirstboatError) as caught:
                fb_boat.find_program()
        self.assertIn("https://docs.boat.dev/quickstart", str(caught.exception))

    def test_ready_and_order_with_the_boat_program_missing(self):
        os.environ["BOAT_BIN"] = self.path("no-boat-here")
        code, out = self.cli("ready")
        self.assertEqual((0, True, False, None, False), (code, out["ok"], out["ready"], out["boat"], out["template"]))
        self.assertIn("no-boat-here", out["why"])
        code, out = self.cli("order", "--max", "2")
        self.assertEqual((0, True, None, None, 2), (code, out["ok"], out["cleaned"], out["boat"], out["max"]))
        self.assertIn("no-boat-here", out["why"])   # before: cleaned held {"error": "not cleaned: the boat program is not at ..."}
        self.assertFalse(os.path.exists(os.path.join(self.fake, "calls.jsonl")), "the boat program was never run")

    def test_ready_needs_the_program_and_a_template_and_never_runs_the_program(self):
        with mock.patch.object(fb_boat, "Client", side_effect=AssertionError("ready builds no Client")):
            out = fb_boat.ready()
            self.assertEqual((False, FAKE, False), (out["ready"], out["boat"], out["template"]))
            self.assertIn("make the template", out["why"])
            with fb_common.change() as state:
                state["template"] = {"way": "snapshot", "saved": "x"}
            self.assertEqual((True, FAKE, True), (lambda out: (out["ready"], out["boat"], out["template"]))(fb_boat.ready()))
        with fb_common.change() as state:
            state["night"] = {"status": "on", "number": 1, "since": "x", "date": "x"}
        self.assertEqual(0, self.cli("ready")[0], "ready reads only, also while the night boat has the crew")
        self.assertFalse(os.path.exists(os.path.join(self.fake, "calls.jsonl")))

    def test_ready_knows_the_template_from_a_crew_boat_that_was_started(self):
        """A state from before the template row: a crew boat that was really started (also a deleted one) proves the snapshot; a
        template boat that was never saved, or a crew boat whose start made nothing, does not."""
        self.ledger({"kind": "template", "name": TEMPLATE_NAME, "state": "stopped"}, {"kind": "crew", "id": None, "state": "gone"},
                    {"kind": "captain", "state": "stopped"})
        out = fb_boat.ready()
        self.assertEqual((False, False), (out["ready"], out["template"]))
        self.assertIn("make the template", out["why"])
        self.ledger({"kind": "crew", "state": "deleted"})
        self.assertNotIn("template", fb_common.load())
        out = fb_boat.ready()
        self.assertEqual((True, True), (out["ready"], out["template"]), out)
        self.assertNotIn("template", fb_common.load(), "ready reads only")

    def test_hours_belong_to_one_order(self):
        for words, hours in ((["--hours", "10"], 10), ([], 1), (["--hours", "0.5"], 0.5)):
            code, out = self.cli("order", "--max", "3", *words)
            self.assertEqual((0, hours, hours * 3600), (code, out["hours"], fb_common.load()["settings"]["ttl"]))
        for bad in ("0", "25", "-1", "nan", "ten", "0.1"):
            self.assertEqual(2, self.cli("order", "--max", "3", "--hours", bad)[0], bad)

    def test_order_changes_nothing_when_one_value_is_bad(self):
        self.assertEqual(2, self.cli("order", "--max", "9", "--limit", "0")[0])
        self.assertEqual(3, fb_common.load()["settings"]["max"])

    def test_spend_clips_to_the_window_and_counts_the_worst_case(self):
        now, hour = 1000000, 3600
        self.ledger({"runs": [{"from": now - 25 * hour, "until": now - 23 * hour, "deadline": now}], "state": "stopped"},
                    {"runs": [{"from": now - 50 * hour, "until": now - 30 * hour, "deadline": now}], "state": "deleted"},
                    {"runs": [{"from": now - hour, "until": None, "deadline": now + hour}], "size": "xlarge"},
                    {"runs": [{"from": now - hour, "until": None, "deadline": now - 1}], "state": "unknown", "size": "small"})
        spend = fb_boat.spend(fb_common.load(), now)
        self.assertAlmostEqual(0.072 + 0.20 + 0.018, spend["spent"])
        self.assertAlmostEqual(0.072 + 0.40 + 0.018, spend["committed"])
        self.assertEqual((5.0, 24), (spend["limit"], spend["window_hours"]))

    def test_unknown_size_is_refused_not_free(self):
        self.ledger({"runs": [{"from": 1, "until": None, "deadline": 2}], "size": "giant"})
        self.refused(3, fb_boat.spend, fb_common.load())
        self.add_tasks("a")
        with fb_common.change() as state:
            state["boats"] = []
            state["settings"]["size"] = "giant"
        self.refused(3, fb_boat.start_boat, "a")
        self.assertEqual([], self.calls("new"))

    def test_program_is_looked_for_and_never_skipped(self):
        os.environ["BOAT_BIN"] = self.path("missing")
        code, out = self.cli("spend")
        self.assertEqual(0, code, "nothing in the ledger needs no boat program")
        self.ledger({})
        code, out = self.cli("sync")
        self.assertEqual(2, code)
        self.assertIn(self.path("missing"), out["error"])
        os.environ.update(BOAT_BIN="", PATH=self.root)
        message = self.refused(2, fb_boat.Client)
        self.assertIn(os.path.join(".ascii", "bin", "boat"), message)
        with fb_common.change() as state:
            state["settings"]["boat"] = FAKE
        self.assertEqual([sys.executable, FAKE], fb_boat.Client().command)

    def program(self, body):
        path = self.path("odd.py")
        self.write(path, "import sys, time, json\n" + body)
        return fb_boat.Client(path)

    def test_client_survives_strange_output(self):
        self.refused(5, self.program("print('<html>')").list)
        self.refused(5, self.program("pass").list)
        for answer in ('{"boxes": []}', '{"sandboxes": null}', '{"sandboxes": [3]}', '{"sandboxes": [{"id": "bx_1"}]}',
                       '{"sandboxes": [], "pageInfo": {"hasMore": true}}', '[]', '{"event":"error","status":401,"error":"no login"}'):
            self.refused(5, self.program("print(%r)" % answer).list)
        rows = self.program("print('note'); print('{\"event\": \"x\"}'); print(json.dumps({'sandboxes': "
                            "[{'id': 'bx_1', 'state': 'archived'}, {'id': 'bx_2', 'state': 'new-word'}]}, indent=2))").list()
        self.assertEqual(["stopped", "unknown"], [row["state"] for row in rows])
        self.assertEqual([], self.program("print('{\"sandboxes\": []}')").list())

    def test_label_filter_is_checked_here_too(self):
        other = "print(json.dumps({'sandboxes': [{'id': 'bx_1', 'state': 'ready', 'labels': {'firstboat': 'zz'}}]}))"
        self.assertEqual([], self.program(other).list("aa"))
        self.refused(5, self.program("print(json.dumps({'sandboxes': [{'id': 'bx_1', 'state': 'ready'}]}))").list, "aa")

    def test_timeout_kills_the_program(self):
        pid = self.path("pid")
        client = self.program("import os\nopen(%r, 'w').write(str(os.getpid()))\ntime.sleep(60)" % pid)
        began = time.time()
        with mock.patch.object(fb_boat, "LIST_TIMEOUT", 1):
            self.refused(5, client.list)
        self.assertLess(time.time() - began, 10)
        if os.name == "posix":
            with open(pid, encoding="utf-8") as handle:
                self.assertRaises(ProcessLookupError, os.kill, int(handle.read()), 0)

    def test_errors_are_scrubbed_and_short(self):
        key = "sk-" + "a" * 40
        message = self.refused(5, self.program("print(json.dumps({'event': 'error', 'error': %r + ' x' * 999}))" % key).list)
        self.assertNotIn(key, message)
        self.assertLess(len(message), 500)

    def test_an_error_after_an_id_is_not_a_clear_no(self):
        client = self.program("print('{\"event\":\"created\",\"id\":\"bx_1\"}'); print('{\"event\":\"error\",\"status\":400,\"code\":\"x\"}')")
        self.refused(5, client.new, "boat-1", "aa", "small", 600, "firstboat")

    def test_only_ids_reach_the_boat_program(self):
        client = fb_boat.Client()
        for ident in ("current", "self", "boat-1", "--yes", "", None):
            for call in (client.stop, client.delete, client.desktop, lambda i: client.exec(i, "true"), lambda i: client.resume(i, 600)):
                self.refused(3, call, ident)
        self.assertFalse(os.path.exists(os.path.join(self.fake, "calls.jsonl")))


class Projects(Case):
    def setUp(self):
        super().setUp()
        with fb_common.change() as state:
            state["projects"] = {}
        self.repo = self.path("My Repo")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        for name in ("a.txt", ".env.local", "keys/server.pem", "keys/Credentials-x.json", "src/key.py"):
            self.write(os.path.join(self.repo, *name.split("/")), "x")
        self.write(os.path.join(self.repo, "untracked.key"), "x")
        self.git("add", "a.txt", ".env.local", "keys", "src")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x")

    def git(self, *args):
        fb_common.git(self.repo, *args)

    def commit(self, text, *where):
        self.git(*where, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", text)

    def test_a_worktree_on_another_branch_is_refused(self):
        tree = self.path("tree")
        self.git("worktree", "add", "-q", "-b", "wanted", tree)
        self.commit("the wanted work", "-C", tree)
        code, out = self.cli("allow", "--repo", tree, "--words", "yes")
        self.assertEqual((3, False), (code, out["ok"]))
        for part in (self.repo, "would get main at ", "not wanted", "merge wanted into main"):
            self.assertIn(part, out["error"])
        self.git("-C", tree, "checkout", "-q", "--detach")
        self.assertIn("not a detached HEAD", self.refused(3, fb_boat.allow, tree, "yes"))
        self.assertEqual({}, fb_common.load()["projects"])

    def test_allow_shows_the_base_and_warns_when_it_is_behind(self):
        def allowed():
            code, out = self.cli("allow", "--repo", self.repo, "--words", "yes")
            self.assertEqual((0, fb_common.git(self.repo, "rev-parse", "HEAD")), (code, out["commit"]), out)
            return out["base"], out.get("warning")
        self.assertEqual(("main", None), allowed())
        old = fb_common.git(self.repo, "rev-parse", "HEAD")
        self.commit("two")
        self.commit("three")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(("main", None), allowed())
        self.git("reset", "-q", "--hard", old)
        base, warning = allowed()
        self.assertIn("main is 2 commits behind origin/main", warning)
        self.git("update-ref", "refs/remotes/fork/trunk", "HEAD")   # the branch's own setting wins over origin
        self.git("config", "remote.fork.url", "x")
        self.git("config", "remote.fork.fetch", "+refs/heads/*:refs/remotes/fork/*")
        self.git("config", "branch.main.remote", "fork")
        self.git("config", "branch.main.merge", "refs/heads/trunk")
        self.assertEqual(("main", None), allowed())
        self.git("checkout", "-q", "--detach")
        base, warning = allowed()
        self.assertIsNone(base)
        self.assertIn("on no branch", warning)

    def test_every_kind_of_login_file_is_pointed_out(self):
        logins = ("id_ed25519", "id_ecdsa", "id_ecdsa.pub", "prod.env", ".env.production", "web/.npmrc", ".netrc", ".git-credentials",
                  "certs/Client.P12", "service-account.json", "service-account-prod.json", "id_rsa", "x.pfx")
        for name in logins:
            self.write(os.path.join(self.repo, *name.split("/")), "x")
        self.git("add", *logins)
        self.assertEqual({".env.local", "keys/server.pem", "keys/Credentials-x.json"} | set(logins), set(fb_boat.allow(self.repo, "yes")["look_at"]))

    def test_allow_a_worktree_on_the_base_stores_the_main_checkout(self):
        tree = self.path("tree")
        self.git("worktree", "add", "-q", "--force", tree, "main")
        code, out = self.cli("allow", "--repo", tree, "--words", "yes, take it")
        self.assertEqual((0, "my-repo", self.repo, "main"), (code, out["name"], out["path"], out["base"]))
        self.assertEqual({".env.local", "keys/server.pem", "keys/Credentials-x.json"}, set(out["look_at"]))
        row = fb_boat.allowed_project(fb_common.load(), "my-repo")
        self.assertEqual("yes, take it", row["words"])
        self.refused(3, fb_boat.allow, self.repo, "again", "other-name")
        self.assertEqual(0, self.cli("disallow", "--name", "my-repo")[0])
        self.refused(3, fb_boat.allowed_project, fb_common.load(), "my-repo")

    def test_allow_refuses(self):
        self.refused(2, fb_boat.allow, self.repo, "  ")
        self.refused(2, fb_boat.allow, self.path("none"), "yes")
        self.refused(2, fb_boat.allow, self.path("user") if os.path.isdir(self.path("user")) else self.fake, "yes")
        self.refused(2, fb_boat.allow, os.path.join(self.repo, "src"), "yes")
        self.assertEqual({}, fb_common.load()["projects"])

    def test_paths_are_compared_by_their_real_place(self):
        link = self.path("link")
        fb_fake_boat.link_folder(self.repo, link)
        self.assertEqual(self.repo, fb_boat.allow(link, "yes", "one")["path"])
        self.refused(3, fb_boat.allow, self.repo, "yes", "two")
        os.rename(self.repo, self.path("moved"))
        fb_fake_boat.link_folder(self.fake, self.repo)
        self.refused(3, fb_boat.allowed_project, fb_common.load(), "one")


# ---------------------------------------------------------------- starting

@needs_bash
class Start(Case):
    def test_start_makes_one_labelled_copy(self):
        self.add_tasks("a")
        code, out = self.cli("start", "--task", "a")
        self.assertEqual(0, code, out)
        row = self.row()
        self.assertEqual(("boat-1", "running", "a", "p", True), (row["name"], row["state"], row["task"], row["project"], row["checked"]))
        self.assertNotIn(row["token"], json.dumps(out))
        argv = self.calls("new")[0]
        self.assertEqual(["new", "--type", "large", "--name", "boat-1", "--from", "firstboat", "--ttl", "3600", "--label",
                          "firstboat=" + row["token"], "--json"], argv)
        self.assertAlmostEqual(3600, row["runs"][0]["deadline"] - row["runs"][0]["from"], delta=10)
        self.assertEqual("waiting", fb_common.load()["tasks"][0]["state"])

    def test_a_start_from_the_snapshot_writes_a_missing_template_row_and_keeps_one_that_is_there(self):
        """A state from before the template row heals with the first crew boat copied from the snapshot."""
        self.add_tasks("a", "b")
        self.assertNotIn("template", fb_common.load())
        fb_boat.start_boat("a")
        self.assertEqual("snapshot", fb_common.load()["template"]["way"])
        with fb_common.change() as state:
            state["template"] = {"way": "snapshot", "saved": "the owner's day"}
        fb_boat.start_boat("b")
        self.assertEqual({"way": "snapshot", "saved": "the owner's day"}, fb_common.load()["template"], "a row that is there stays")

    def test_a_start_refused_with_404_writes_no_template_row(self):
        self.put_json("snapshots.json", {})
        self.add_tasks("a")
        self.assertIn("There is no template yet", self.refused(3, fb_boat.start_boat, "a"))
        self.assertNotIn("template", fb_common.load())
        self.assertFalse(fb_boat.ready()["template"])

    def test_the_reservation_is_saved_before_the_call(self):
        self.add_tasks("a")
        seen = []

        def new(client, name, token, size, ttl, template=None):
            seen.extend(fb_common.load()["boats"])
            raise fb_boat.Declined("no", 403)
        with mock.patch.object(fb_boat.Client, "new", new):
            self.refused(3, fb_boat.start_boat, "a")
        self.assertEqual([("starting", None, 1)], [(row["state"], row["id"], len(row["runs"])) for row in seen])
        self.assertGreater(len(seen[0]["token"]), 20)

    def test_a_boat_needs_a_free_task(self):
        self.add_tasks("a", "wip")
        self.add_tasks("later", waits_on=["a"])
        self.add_tasks("lost", waits_on=["nobody"])
        self.add_tasks("foreign", project="q")
        with fb_common.change() as state:
            fb_common.find_task(state, "wip")["state"] = "working"
        self.refused(2, fb_boat.start_boat, "none")
        for slug in ("wip", "later", "lost", "foreign"):
            self.refused(3, fb_boat.start_boat, slug)
        self.assertEqual([], self.calls("new") + self.calls("list"))
        fb_boat.start_boat("a")
        self.refused(3, fb_boat.start_boat, "a")
        with fb_common.change() as state:
            fb_common.find_task(state, "a")["state"] = "landed"
        self.assertEqual("boat-2", fb_boat.start_boat("later")["name"])

    def test_lowest_free_number_skips_the_owners_boats(self):
        self.put_json("boats.json", {"bx_mine": {"id": "bx_mine", "name": "boat-1", "state": "stopped", "labels": {}, "size": "small", "deadline": 0}})
        self.add_tasks("a", "b", "c")
        self.assertEqual("boat-2", fb_boat.start_boat("a")["name"])
        self.assertEqual("boat-3", fb_boat.start_boat("b")["name"])
        fb_boat.delete_boat("boat-2")
        self.assertEqual("boat-2", fb_boat.start_boat("c")["name"])
        self.assertEqual("stopped", self.boxes()["bx_mine"]["state"])

    def test_an_unreadable_list_starts_nothing(self):
        self.add_tasks("a")
        for kind in ("cut", "garbage", "plan"):
            self.fault("list", kind)
            self.refused(5, fb_boat.start_boat, "a")
        self.assertEqual(([], []), (self.calls("new"), fb_common.load()["boats"]))

    def test_every_counted_state_takes_a_place_and_stopped_does_not(self):
        self.add_tasks("a")
        fb_boat.save_settings({"max": "1"})
        for state_name in ("starting", "running", "stopping", "unknown", "error"):
            with fb_common.change() as state:
                state["boats"] = []
            self.ledger({"state": state_name, "runs": []})
            self.refused(8, fb_boat.start_boat, "a")
        self.assertEqual([], self.calls("new"))
        self.edit("boat-50", state="stopped")
        fb_boat.start_boat("a")

    def race(self, maximum, starters):
        slugs = ["t%d" % number for number in range(starters)]
        self.add_tasks(*slugs)
        fb_boat.save_settings({"max": str(maximum)})
        running = [subprocess.Popen([sys.executable, SCRIPT, "start", "--task", slug], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for slug in slugs]
        for child in running:
            child.communicate(timeout=60)
        self.assertEqual([0] * maximum + [8] * (starters - maximum), sorted(child.returncode for child in running))
        self.assertEqual((maximum, maximum), (len(self.calls("new")), len(self.live())))
        names = [box["name"] for box in self.live()]
        self.assertEqual(["boat-%d" % number for number in range(1, maximum + 1)], sorted(names))

    def test_two_starts_at_once_with_max_1(self):
        self.race(1, 2)

    def test_five_starts_at_once_with_max_2(self):
        self.race(2, 5)

    def test_two_starts_at_once_for_the_same_task(self):
        self.add_tasks("a")
        running = [subprocess.Popen([sys.executable, SCRIPT, "start", "--task", "a"], stdout=subprocess.PIPE) for _ in range(3)]
        for child in running:
            child.communicate(timeout=60)
        self.assertEqual([0, 3, 3], sorted(child.returncode for child in running))
        self.assertEqual(1, len(self.live()))

    def test_spending_limit_counts_reservations(self):
        self.add_tasks("a", "b")
        fb_boat.save_settings({"limit": "0.1"})   # one large boat for an hour is 0.072
        fb_boat.start_boat("a")
        self.assertEqual(9, self.cli("start", "--task", "b")[0])
        self.assertEqual((1, 1), (len(self.calls("new")), len(fb_common.load()["boats"])))

    def test_after_a_sleep_both_refusals_name_the_sync_that_helps(self):
        self.add_tasks("a", "b")
        fb_boat.start_boat("a")
        self.write(os.path.join(self.fake, "clock"), "7300")   # it stopped by itself while nobody looked
        for setting, code in (({"max": "1"}, 8), ({"max": "2", "limit": "0.1"}, 9)):
            fb_boat.save_settings(setting)
            self.assertIn("fb_boat.py sync", self.refused(code, fb_boat.start_boat, "b"))
        fb_boat.save_settings({"max": "1", "limit": "5"})
        fb_boat.sync()
        self.assertEqual("running", fb_boat.start_boat("b")["state"])

    def test_hours_that_cost_more_than_the_limit_start_nothing(self):
        self.add_tasks("a")
        self.assertEqual(0, self.cli("order", "--max", "3", "--hours", "10", "--limit", "0.7")[0])
        self.assertEqual(9, self.cli("start", "--task", "a")[0])
        self.assertEqual(0, self.cli("order", "--max", "3", "--hours", "9", "--limit", "0.7")[0])
        self.assertEqual(0, self.cli("start", "--task", "a")[0])
        self.assertIn("32400", [argv for argv in self.everything() if argv[0] == "new"][0])

    def test_429_then_success_is_one_boat(self):
        self.add_tasks("a")
        self.fault("new", "429", 2)
        self.assertEqual("running", fb_boat.start_boat("a")["state"])
        self.assertEqual((3, 1), (len(self.calls("new")), len(self.live())))
        order = [argv[0] for argv in self.everything() if argv[0] in ("new", "list")]
        self.assertEqual(["list", "new", "list", "new", "list", "new"], order)

    def everything(self):
        with open(os.path.join(self.fake, "calls.jsonl"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def test_429_until_the_wait_runs_out(self):
        self.add_tasks("a")
        self.fault("new", "429", 99)
        code, out = self.cli("start", "--task", "a", "--wait", "3")
        self.assertEqual(7, code, out)
        row = self.row()
        self.assertEqual(("gone", 4), (row["state"], len(self.calls("new"))))
        self.assertEqual(0, fb_boat.spend(fb_common.load())["committed"])

    def test_429_and_then_an_unreadable_list_buys_nothing(self):
        self.add_tasks("a")
        with mock.patch.object(fb_boat, "_look", return_value=(False, [])):
            self.fault("new", "429")
            self.refused(5, fb_boat.start_boat, "a")
        self.assertEqual((1, "unknown"), (len(self.calls("new")), self.row()["state"]))

    def test_429_finds_a_boat_with_the_token_and_adopts_it(self):
        self.add_tasks("a")
        real = fb_boat.Client.new

        def new(client, *args):
            real(client, *args)
            raise fb_boat.RateLimited("full", 429, "rate_limited", 1)
        with mock.patch.object(fb_boat.Client, "new", new):
            self.assertEqual("running", fb_boat.start_boat("a")["state"])
        self.assertEqual(1, len(self.calls("new")))

    def test_clear_refusals_are_not_tried_again(self):
        for number, kind in enumerate(("limit", "plan")):
            slug = "t%d" % number
            self.add_tasks(slug)
            fb_boat.save_settings({"size": "default"})   # a refused large would fall back to default: Plan20
            self.fault("new", kind, 5)
            code, out = self.cli("start", "--task", slug)
            self.assertEqual((3, number + 1, "gone"), (code, len(self.calls("new")), self.row()["state"]), out)
            self.assertIn("limit_reached" if kind == "limit" else "plan", out["error"])
        self.assertEqual(0, fb_boat.spend(fb_common.load())["committed"])

    def test_a_lost_answer_is_one_boat(self):
        for number, kind in enumerate(("lost", "garbage"), 1):
            self.add_tasks(kind)
            self.fault("new", kind)
            self.assertEqual("running", fb_boat.start_boat(kind)["state"])
            self.assertEqual((number, number), (len(self.calls("new")), len(self.live())))

    def hang_ends_once_the_boat_is_there(self):
        """Popen whose wait for the answer of `new` runs out as soon as the fake has made the boat, however slow this machine is."""
        case = self

        class Cut(subprocess.Popen):
            def communicate(self, input=None, timeout=None):
                if timeout != fb_boat.NEW_TIMEOUT:
                    return super().communicate(input, timeout)
                limit = time.time() + timeout
                while not case.live() and time.time() < limit:
                    time.sleep(0.02)
                raise subprocess.TimeoutExpired(self.args, timeout)
        return Cut

    def test_a_hanging_start_is_one_boat(self):
        self.add_tasks("a")
        self.fault("new", "hang")
        with mock.patch.object(fb_boat, "NEW_TIMEOUT", 120), mock.patch.object(fb_boat.subprocess, "Popen", self.hang_ends_once_the_boat_is_there()):
            self.assertEqual("running", fb_boat.start_boat("a")["state"])
        self.assertEqual((1, 1), (len(self.calls("new")), len(self.live())))

    def test_a_cut_call_stays_unknown_until_sync_may_close_it(self):
        self.add_tasks("a")
        self.fault("new", "cut")
        code, out = self.cli("start", "--task", "a")
        self.assertEqual(5, code)
        self.assertIn("sync", out["error"])
        self.assertEqual((1, "unknown"), (len(self.calls("new")), self.row()["state"]))
        self.assertAlmostEqual(0.072, fb_boat.spend(fb_common.load())["committed"], 3)
        self.refused(3, fb_boat.start_boat, "a")
        self.assertEqual([], fb_boat.sync())
        self.age(601)
        self.fault("list", "garbage")
        self.refused(5, fb_boat.sync)
        self.assertEqual("unknown", self.row()["state"])
        self.assertEqual(["gone"], [row["state"] for row in fb_boat.sync()])
        self.assertEqual(0, fb_boat.spend(fb_common.load())["spent"], "no boat, no cost")
        self.assertEqual("boat-1", fb_boat.start_boat("a")["name"])

    def test_a_boat_that_comes_back_into_the_list_is_taken_up_again(self):
        self.add_tasks("a", "b")
        fb_boat.start_boat("a")
        there, until = self.boxes(), self.row()["runs"][-1]["deadline"]
        self.put_json("boats.json", {})
        self.assertEqual(["gone"], [row["state"] for row in fb_boat.sync()])
        self.assertEqual([], fb_boat.sync())
        self.put_json("boats.json", there)
        self.assertEqual(["running"], [row["state"] for row in fb_boat.sync()])
        row = self.row()
        self.assertEqual((1, None, until, "a"), (len(row["runs"]), row["runs"][-1]["until"], row["runs"][-1]["deadline"], row["task"]))
        self.assertEqual([], fb_boat.sync())
        self.assertEqual("stopped", fb_boat.stop_boat("boat-1")["state"])

    def test_one_that_comes_back_gets_a_free_name(self):
        self.add_tasks("a")
        fb_boat.start_boat("a")
        with mock.patch.object(fb_boat.Client, "list", lambda client, token=None: []):
            fb_boat.sync()
            fb_boat.start_boat("a")
        fb_boat.sync()
        rows = [(row["name"], row["state"], row["task"]) for row in fb_common.load()["boats"]]
        self.assertEqual([("boat-2", "running", None), ("boat-1", "running", "a")], rows)

    def test_sync_leaves_a_boat_without_our_label_alone(self):
        self.add_tasks("a")
        ident = fb_boat.start_boat("a")["id"]
        boxes = self.boxes()
        boxes[ident].update(labels={"firstboat": "another"}, state="stopped")
        self.put_json("boats.json", boxes)
        row = fb_boat.sync()[0]
        self.assertEqual(("running", None), (row["state"], row["runs"][-1]["until"]))
        self.assertIn("label", row["note"])

    def test_a_start_under_way_is_left_alone(self):
        now = int(time.time())
        self.ledger({"state": "starting", "id": None, "since": now, "call": "new", "runs": [{"from": now, "until": None, "deadline": now + 3600}]},
                    {"state": "starting", "since": now, "call": "resume", "runs": [{"from": now, "until": None, "deadline": now + 3600}]})
        self.assertEqual([], fb_boat.sync())
        for name in ("boat-50", "boat-51"):
            self.assertIn("cannot be touched yet", self.refused(3, fb_boat.stop_boat, name))

    def test_two_boats_with_one_label_are_named_by_sync(self):
        self.add_tasks("a")
        ident = fb_boat.start_boat("a")["id"]
        boxes = self.boxes()
        boxes["bx_twin"] = dict(boxes[ident], id="bx_twin")
        self.put_json("boats.json", boxes)
        self.edit(id=None, state="unknown", call="new")
        self.assertIn("MORE THAN ONE", fb_boat.sync()[0]["note"])
        self.assertEqual(["bx_twin"], [boat["id"] for boat in fb_boat.strangers()])

    def test_money_of_runs_past_their_stop(self):
        now = int(time.time())
        self.ledger({"runs": [{"from": now - 7200, "until": None, "deadline": now - 3600}]})
        self.assertAlmostEqual(0.144, fb_boat.spend(fb_common.load())["committed"], 3)   # it may still run: counted up to now
        row = self.row("boat-50")
        fb_boat._close(row, now)
        self.assertEqual(now - 3600, row["runs"][-1]["until"])

    def test_a_boat_missing_in_the_ledger_is_named(self):
        self.add_tasks("a", "b")
        fb_boat.start_boat("a")
        fb_boat.start_boat("b")
        lost = self.row("boat-2")["id"]
        with fb_common.change() as state:
            state["boats"].pop()
        self.assertEqual([lost], [boat["id"] for boat in self.cli("sync")[1]["not_in_the_ledger"]])
        self.assertEqual([], self.calls("stop") + self.calls("delete"))

    def test_a_boat_that_starts_during_the_look_is_no_stranger(self):
        self.add_tasks("a")
        real, done = fb_boat.Client.list, []

        def slow(client, token=None):
            if not done:
                done.append(1)
                fb_boat.start_boat("a")
            return real(client, token)
        with mock.patch.object(fb_boat.Client, "list", slow):
            self.assertEqual([], fb_boat.strangers())
        self.assertEqual("running", self.row()["state"])

    def test_a_start_that_slept_while_its_row_was_closed_buys_nothing(self):
        self.add_tasks("a")
        self.fault("new", "429")
        real, done = fb_boat.pause, []

        def slept(seconds):
            if seconds and not done and self.calls("new"):
                done.append(1)
                self.age(700)
                fb_boat.sync()
            real(seconds)
        with mock.patch.object(fb_boat, "pause", slept):
            self.refused(3, fb_boat.start_boat, "a")
        self.assertEqual((1, [], "gone"), (len(self.calls("new")), self.live(), self.row()["state"]))

    def test_sync_adopts_a_lost_boat_and_checks_it(self):
        self.add_tasks("a")
        self.faults(("new", "lost", 1), ("list", "ok", 1), ("list", "cut", 4))   # "ok" is no fault: the list before the start works
        self.refused(5, fb_boat.start_boat, "a")
        self.assertEqual("unknown", self.row()["state"])
        code, out = self.cli("sync")
        self.assertEqual((0, "running"), (code, out["changed"][0]["state"]), out)
        self.assertTrue(self.row()["checked"])
        self.assertEqual(1, len(self.calls("new")))

    def test_two_boats_with_one_token_are_reported(self):
        self.add_tasks("a")
        real = fb_boat.Client.new

        def twice(client, *args):
            real(client, *args)
            real(client, *args)
            raise fb_boat.Unreachable("lost")
        with mock.patch.object(fb_boat.Client, "new", twice):
            row = fb_boat.start_boat("a")
        other = [box["id"] for box in self.live() if box["id"] != row["id"]]
        self.assertEqual(1, len(other))
        self.assertIn(other[0], row["note"])

    def test_a_template_with_a_github_login_is_refused(self):
        self.add_tasks("a")
        self.write(self.path("template", ".ssh", "id_ed25519"), "SECRET-KEY-TEXT")
        code, out = self.cli("start", "--task", "a")
        self.assertEqual(3, code)
        self.assertIn("the template holds a GitHub login", out["error"])
        self.assertIn("template-make", out["error"])
        self.assertNotIn("SECRET-KEY-TEXT", json.dumps(out))
        self.assertEqual(([], "deleted"), (self.live(), self.row()["state"]))

    def test_a_copy_without_the_claude_login_is_stopped(self):
        self.add_tasks("a")
        os.remove(self.path("template", ".claude", ".credentials.json"))
        code, out = self.cli("start", "--task", "a")
        self.assertEqual(3, code)
        self.assertIn("lost its Claude login", out["error"])
        self.assertEqual(("stopped", "stopped"), (self.live()[0]["state"], self.row()["state"]))

    def test_a_boat_that_does_not_answer_stays_counted_and_is_checked_later(self):
        self.add_tasks("a")
        self.fault("exec", "cut", len(fb_boat.ANSWER_PAUSES))
        self.refused(5, fb_boat.start_boat, "a")
        self.assertEqual(("running", False), (self.row()["state"], self.row()["checked"]))
        self.assertEqual([], fb_boat.sync())
        self.age(601)
        self.fault("exec", "cut")
        tries = len(self.calls("exec"))
        fb_boat.sync()
        self.assertEqual((1, False), (len(self.calls("exec")) - tries, self.row()["checked"]), "one try in each sync")
        fb_boat.sync()
        self.assertTrue(self.row()["checked"])


# ---------------------------------------------------------------- a boat with work

class Away(Case):
    """The caps of the away record at the start and the waking of a boat (firstmate: tests/fm-branch-supervision.test.sh, the spend cap)."""

    def away(self, *more):
        fb_afk_contract.command("enter", ["--words", "go on without me"] + list(more))

    def test_a_new_boat_is_refused_at_the_cap_and_allowed_after_the_return(self):
        self.add_tasks("a", "b", "c")
        self.away("--spend", "2")
        fb_boat.start_boat("a")
        self.assertEqual(1, fb_task.free_places(fb_common.load()), "the cap is below the maximum of 3")
        fb_boat.start_boat("b")
        self.assertEqual([], fb_task.plan(fb_common.load())["next"])
        code, out = self.cli("start", "--task", "c")
        self.assertEqual(8, code)
        self.assertIn("caps concurrent workers at 2 and 2 ordinary task(s) are live; task c stays queued", out["error"])
        self.assertEqual(2, len(self.calls("new")), "nothing was paid for")
        self.assertEqual(2, len(fb_common.load()["boats"]))
        fb_boat.extend_boat("boat-1")     # work that runs goes on
        fb_afk_contract.command("archive", [])
        fb_boat.start_boat("c")

    def test_waking_a_boat_needs_room_under_the_cap(self):
        self.add_tasks("a", "b")
        self.away("--spend", "1")
        fb_boat.start_boat("a")
        fb_boat.stop_boat("boat-1")
        fb_boat.start_boat("b")
        self.assertIn("caps concurrent workers at 1", self.refused(8, fb_boat.resume_boat, "boat-1"))
        self.assertEqual("stopped", self.row("boat-1")["state"])
        fb_boat.stop_boat("boat-2")
        fb_boat.resume_boat("boat-1")

    def test_the_dollars_of_the_away_period_stop_new_boats_only(self):
        self.add_tasks("a", "b")
        self.away("--limit", "0.10")      # a large boat for its hour: $0.072
        fb_boat.start_boat("a")
        said = self.refused(9, fb_boat.start_boat, "b")
        self.assertIn("caps the boat time of this away period at $0.10", said)
        self.assertEqual(1, len(fb_common.load()["boats"]))
        fb_boat.stop_boat("boat-1")
        fb_boat.start_boat("b")

    def test_what_ran_before_the_away_period_does_not_count_in_its_dollars(self):
        self.add_tasks("a", "b")
        fb_boat.start_boat("a")
        self.age(1800)
        fb_boat.stop_boat("boat-1")
        self.away("--limit", "0.08")
        fb_boat.start_boat("b")

    def test_a_quiet_or_damaged_record_and_the_night_boats_boat_are_not_capped(self):
        self.add_tasks("a", "b")
        with mock.patch.dict(os.environ, FB_AFK_MODE="quiet"):
            self.away("--spend", "1")
        fb_boat.start_boat("a")
        fb_boat.start_boat("b")
        self.away("--spend", "1")
        fb_boat.start_captain()
        self.assertEqual("2\n", fb_afk_contract.command("live-workers", []))


class SpendRecord(Case):
    def test_the_cleaning_after_a_landing_records_what_the_task_cost_once(self):
        self.add_tasks("a")
        fb_boat.start_boat("a")
        self.age(1800)
        fb_boat.stop_boat("boat-1")
        with fb_common.change() as state:
            fb_common.find_task(state, "a")["state"] = "landed"
        fb_boat.housekeep()
        fb_boat.housekeep()
        [row] = fb_pipeline_spend.recorded()
        self.assertEqual(("a", 0.5, 0.036), (row["task"], row["boat"]["hours"], round(row["boat"]["dollars"], 3)))   # large, half an hour


class OnBoat(Case):
    """boat-1 runs with a project of task a on it."""

    def setUp(self):
        super().setUp()
        self.add_tasks("a")
        self.boat = fb_boat.start_boat("a")
        self.box = os.path.join(self.fake, "boxes", self.boat["id"], "home")
        self.work = os.path.join(self.box, "work", "p")
        os.makedirs(self.work)
        fb_common.git(self.work, "init", "-q", "-b", "fb/a")
        self.base = self.commit("one")
        self.report = os.path.join(self.box, "firstboat", "report.md")
        self.edit(work={"dir": "/home/user/work/p", "base": "main", "base_commit": self.base, "branch": "fb/a",
                        "fetched_head": None, "fetched_report": None, "fetched_at": None})

    def commit(self, text):
        self.write(os.path.join(self.work, "f.txt"), text)
        fb_common.git(self.work, "add", "f.txt")
        fb_common.git(self.work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", text)
        return fb_common.git(self.work, "rev-parse", "HEAD")

    def fetched(self, text="done"):
        self.write(self.report, text)
        with fb_common.change() as state:
            state["boats"][-1]["work"].update(fetched_head=fb_common.git(self.work, "rev-parse", "HEAD"), fetched_at=int(time.time()),
                                              fetched_report=hashlib.sha256(text.encode("utf-8")).hexdigest())

    def kept(self, code=3):
        message = self.refused(code, fb_boat.delete_boat, "boat-1")
        self.assertEqual(([], 1), (self.calls("delete"), len(self.live())))
        return message

    def clock(self, seconds):
        self.write(os.path.join(self.fake, "clock"), str(seconds))

    def task_is(self, to, **fields):
        with fb_common.change() as state:
            state["tasks"][0].update(fields, state=to)

    def events(self, name):
        with contextlib.suppress(FileNotFoundError):
            with open(os.path.join(self.home, "events.log"), encoding="utf-8") as handle:
                return [line for line in map(json.loads, handle) if line["event"] == name]
        return []


@needs_bash
class Work(OnBoat):
    # ---- probe
    def test_probe_tells_what_is_there(self):
        self.write(self.report, "r")
        self.write(os.path.join(self.work, "new.txt"), "x")
        seen = fb_boat.probe(fb_boat.Client(), self.row())
        self.assertEqual((self.base, 1, hashlib.sha256(b"r").hexdigest(), None, False, True, "none"),
                         tuple(seen[key] for key in ("head", "dirty", "report", "question", "github", "claude_login", "session")))

    def test_probe_never_calls_a_broken_folder_clean(self):
        self.assertTrue(fb_land.remove_folder(os.path.join(self.work, ".git")))
        seen = fb_boat.probe(fb_boat.Client(), self.row())
        self.assertEqual((None, -1), (seen["head"], seen["dirty"]))
        self.fault("exec", "garbage")
        self.refused(5, fb_boat.probe, fb_boat.Client(), self.row())

    @needs_tmux
    def test_probe_reads_the_screen_scrubbed(self):
        client = fb_boat.Client()
        key = "sk-" + "b" * 100   # longer than the pane is wide
        client.exec(self.boat["id"], "tmux new-session -d -x 80 -y 20 -s boat-1 'echo %s; echo über; sleep 50'" % key)
        for _ in range(50):
            seen = fb_boat.probe(client, self.row())
            if "ber" in seen["pane"]:
                break
            time.sleep(0.05)
        self.assertEqual("alive", seen["session"])
        self.assertEqual("[hidden]\nüber", seen["pane"])
        self.assertEqual(hashlib.sha256(seen["pane"].encode("utf-8")).hexdigest(), seen["pane_hash"])

    @needs_tmux
    def test_probe_sees_a_dead_program(self):
        client = fb_boat.Client()
        client.exec(self.boat["id"], "tmux new-session -d -s boat-1 'sleep 0.2' \\; set-option -t boat-1 remain-on-exit on")
        for _ in range(50):
            seen = fb_boat.probe(client, self.row())
            if seen["session"] != "alive":
                break
            time.sleep(0.05)
        self.assertEqual("dead", seen["session"])

    # ---- delete
    def test_unfetched_work_is_not_deleted(self):
        self.assertIn("never fetched", self.kept())

    def test_later_changes_are_not_deleted(self):
        self.fetched()
        self.write(os.path.join(self.work, "new.txt"), "x")
        self.kept()
        os.remove(os.path.join(self.work, "new.txt"))
        self.write(self.report, "more")
        self.kept()
        self.write(self.report, "done")
        self.commit("two")
        self.kept()

    def test_commits_outside_the_branch_are_not_deleted(self):
        own = ["-c", "user.name=t", "-c", "user.email=t@t"]
        self.fetched()
        self.assertEqual(0, fb_boat.probe(fb_boat.Client(), self.row())["elsewhere"])
        fb_common.git(self.work, "checkout", "-q", "-b", "side")
        self.commit("side")
        fb_common.git(self.work, "checkout", "-q", "fb/a")
        self.assertIn("elsewhere", self.kept())
        fb_common.git(self.work, "branch", "-D", "side")
        self.write(os.path.join(self.work, "f.txt"), "stashed")
        fb_common.git(self.work, *own, "stash", "-q")
        self.kept()
        fb_common.git(self.work, "stash", "drop", "-q")
        other = os.path.join(self.box, "other tree")
        fb_common.git(self.work, "worktree", "add", "-q", "--detach", other)
        self.assertEqual(0, fb_boat.probe(fb_boat.Client(), self.row())["elsewhere"], "a clean one holds nothing")
        self.write(os.path.join(other, "new.txt"), "x")
        self.kept()
        fb_common.git(self.work, "worktree", "remove", "--force", other)
        fb_common.git(self.work, "update-ref", "refs/remotes/laptop/main", self.base)
        self.assertEqual("deleted", fb_boat.delete_boat("boat-1")["state"])

    def test_a_boat_with_a_task_under_way_is_not_deleted(self):
        self.fetched()
        for to in ("sent", "working", "question"):
            self.task_is(to)
            self.assertIn("a fix that was just sent", self.kept())
        self.task_is("landed")
        self.assertEqual("deleted", fb_boat.delete_boat("boat-1")["state"])

    def test_a_probe_that_fails_is_a_refusal(self):
        self.fetched()
        self.fault("exec", "cut")
        self.assertIn("does not answer", self.kept())

    @needs_tmux
    def test_delete_ends_the_session_and_looks_again(self):
        self.fetched()
        client = fb_boat.Client()
        # the crewmate writes something at the moment its session ends
        client.exec(self.boat["id"], "tmux new-session -d -s boat-1 \"trap 'echo x > /home/user/work/p/late.txt; exit' HUP TERM; echo trap set; "
                                     "while :; do sleep 0.05; done\"" + SHOWN % "trap set")
        real = fb_boat.probe

        def slow(*args):
            time.sleep(0.4)
            return real(*args)
        with mock.patch.object(fb_boat, "probe", slow):
            self.kept()
        self.assertEqual("none", fb_boat.probe(client, self.row())["session"])

    def test_fetched_work_is_deleted_after_the_list_confirms_it(self):
        self.fetched()
        code, out = self.cli("delete", "--boat", "boat-1")
        self.assertEqual((0, "deleted"), (code, out["boat"]["state"]), out)
        self.assertEqual([], self.live())
        self.assertIsNotNone(self.row()["runs"][-1]["until"])
        self.assertIn("deleted", fb_common.load()["tasks"][0]["history"][-1])

    def test_discard_needs_and_keeps_the_words(self):
        self.refused(2, fb_boat.delete_boat, "boat-1", " ")
        code, out = self.cli("delete", "--boat", "boat-1", "--discard", "throw it away")
        self.assertEqual(0, code, out)
        self.assertIn("throw it away", self.row()["note"])
        with open(os.path.join(self.home, "events.log"), encoding="utf-8") as handle:
            self.assertIn("throw it away", handle.read())

    def test_a_lost_delete_is_confirmed_by_the_list(self):
        self.fetched()
        self.fault("delete", "lost")
        self.assertEqual("deleted", fb_boat.delete_boat("boat-1")["state"])

    def test_a_cut_delete_is_unknown_not_deleted(self):
        self.fetched()
        self.fault("delete", "cut")
        self.refused(5, fb_boat.delete_boat, "boat-1")
        self.assertEqual("unknown", self.row()["state"])
        fb_boat.sync()
        self.assertEqual("running", self.row()["state"])
        self.assertEqual("deleted", fb_boat.delete_boat("boat-1")["state"])

    def test_a_delete_that_cannot_be_confirmed_is_settled_by_sync(self):
        self.fetched()
        self.faults(("list", "ok", 1), ("list", "cut", len(fb_boat.DELETE_PAUSES)))
        self.refused(5, fb_boat.delete_boat, "boat-1")
        self.assertEqual("unknown", self.row()["state"])
        code, out = self.cli("sync")
        self.assertEqual(("deleted", []), (out["changed"][0]["state"], out["lost_work"]))

    def test_a_refused_delete_changes_nothing(self):
        self.fetched()
        self.fault("delete", "plan")
        self.refused(3, fb_boat.delete_boat, "boat-1")
        self.assertEqual(("running", None), (self.row()["state"], self.row()["call"]))

    def test_a_delete_that_was_cut_off_is_forgotten_after_10_minutes(self):
        self.fetched()
        with mock.patch.object(fb_boat.Client, "delete", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            fb_boat.delete_boat("boat-1")
        fb_boat.sync()
        self.assertEqual("delete", self.row()["call"], "it may be under way in another process")
        self.assertIn("repeat the delete", self.refused(3, fb_boat.stop_boat, "boat-1"))
        self.edit(deleting=int(time.time()) - 601)
        self.assertEqual([None], [row["call"] for row in fb_boat.sync()])
        self.commit("later work")
        self.vanish()
        self.assertEqual(("gone", 1), (lambda rows: (rows[0]["state"], len([row for row in rows if row.get("lost_work")])))(fb_boat.sync()))

    # ---- stop and resume
    def test_stop_with_fetched_work_allows_the_delete(self):
        self.fetched()
        self.assertEqual("stopped", fb_boat.stop_boat("boat-1")["state"])
        row = self.row()
        self.assertTrue(row["work"]["clean_at_stop"])
        self.assertIsNotNone(row["runs"][-1]["until"])
        self.assertEqual("deleted", fb_boat.delete_boat("boat-1")["state"])

    def test_stop_with_changes_keeps_the_boat(self):
        self.fetched()
        self.commit("two")
        fb_boat.stop_boat("boat-1")
        self.assertIs(False, self.row()["work"]["clean_at_stop"])
        self.assertIn("without a proof", self.kept())

    def test_a_boat_that_stopped_by_itself_must_be_resumed_first(self):
        self.fetched()
        self.clock(7300)
        self.assertEqual(["stopped"], [row["state"] for row in fb_boat.sync()])
        self.assertLessEqual(self.row()["runs"][-1]["until"], self.row()["runs"][-1]["deadline"])
        self.kept()
        self.assertEqual("running", fb_boat.resume_boat("boat-1")["state"])
        self.assertEqual("deleted", fb_boat.delete_boat("boat-1")["state"])

    def test_the_proof_of_a_stop_ends_with_a_resume(self):
        self.fetched()
        fb_boat.stop_boat("boat-1")
        fb_boat.resume_boat("boat-1")
        self.assertEqual(2, len(self.row()["runs"]))
        self.clock(7300)
        fb_boat.sync()
        self.kept()

    def test_a_slow_stop_stays_stopping_and_counted(self):
        with mock.patch.object(fb_boat.Client, "stop", lambda client, ident: None):
            self.assertEqual("stopping", fb_boat.stop_boat("boat-1")["state"])
        self.assertIsNone(self.row()["runs"][-1]["until"])
        self.assertEqual([], fb_boat.sync())
        subprocess.run([sys.executable, FAKE, "stop", self.boat["id"]], stdout=subprocess.DEVNULL)
        self.assertEqual(["stopped"], [row["state"] for row in fb_boat.sync()])
        self.assertIsNotNone(self.row()["runs"][-1]["until"])

    def test_a_second_stop_call_keeps_the_proof(self):
        self.fetched()
        with mock.patch.object(fb_boat.Client, "stop", lambda client, ident: None):
            fb_boat.stop_boat("boat-1")
        boxes = self.boxes()
        boxes[self.boat["id"]]["state"] = "archiving"
        self.put_json("boats.json", boxes)
        fb_boat.stop_boat("boat-1")
        self.assertTrue(self.row()["work"]["clean_at_stop"])

    def test_a_stop_whose_answer_was_lost_stays_one_on_purpose(self):
        boxes = self.boxes()
        for call, after in (("stop", "stop"), (None, None)):
            self.edit(state="unknown", call=call)
            boxes[self.boat["id"]]["state"] = "stopping"
            self.put_json("boats.json", boxes)
            fb_boat.sync()
            self.assertEqual(("stopping", after), (self.row()["state"], self.row()["call"]))

    def test_a_stop_that_never_happens_loses_its_proof(self):
        self.fetched()
        with mock.patch.object(fb_boat.Client, "stop", lambda client, ident: None):
            fb_boat.stop_boat("boat-1")
        self.age(601)
        self.assertEqual(["running"], [row["state"] for row in fb_boat.sync()])
        self.assertIs(False, self.row()["work"]["clean_at_stop"])

    def test_a_failed_stop_says_so(self):
        self.fetched()
        self.fault("stop", "plan")
        self.refused(3, fb_boat.stop_boat, "boat-1")
        self.assertEqual(("running", False), (self.row()["state"], self.row()["work"]["clean_at_stop"]))
        self.fault("stop", "lost")
        self.assertEqual("stopped", fb_boat.stop_boat("boat-1")["state"])

    def test_a_broken_boat_that_cannot_be_stopped_says_so(self):
        self.fetched()
        boxes = self.boxes()
        boxes[self.boat["id"]]["state"] = "error"
        self.put_json("boats.json", boxes)
        for kind, code in (("plan", 3), ("cut", 5)):
            self.fault("stop", kind)
            self.assertIn("still costs money", self.refused(code, fb_boat.stop_boat, "boat-1"))
            self.assertEqual(("error", None, None), (self.row()["state"], self.row()["call"], self.row()["runs"][-1]["until"]))
        self.assertIn("--discard", self.kept())
        self.assertEqual("deleted", fb_boat.delete_boat("boat-1", "it is broken")["state"])

    def test_hours_past_the_stop_in_the_ledger_stay_in_the_sum(self):
        def late():
            now = int(time.time())
            self.edit(runs=[{"from": now - 3 * 3600, "until": None, "deadline": now - 2 * 3600}])

        def stop():
            fb_boat.stop_boat("boat-1")

        def stop_after_sync():
            fb_boat.sync()
            subprocess.run([sys.executable, FAKE, "stop", self.boat["id"]], stdout=subprocess.DEVNULL)
            fb_boat.sync()

        def delete():
            fb_boat.delete_boat("boat-1", "not wanted")
        for end in (stop, stop_after_sync, delete):
            late()
            end()
            self.assertIsNotNone(self.row()["runs"][-1]["until"])
            self.assertAlmostEqual(0.216, fb_boat.spend(fb_common.load())["spent"], 2, end.__name__)
            if end is not delete:
                fb_boat.resume_boat("boat-1")

    def test_resume_takes_a_place_and_money(self):
        self.refused(3, fb_boat.resume_boat, "boat-1")
        fb_boat.stop_boat("boat-1")
        self.add_tasks("b")
        fb_boat.save_settings({"max": "1"})
        fb_boat.start_boat("b")
        self.refused(8, fb_boat.resume_boat, "boat-1")
        fb_boat.save_settings({"max": "2", "limit": "0.1"})
        self.refused(9, fb_boat.resume_boat, "boat-1")
        self.assertEqual(([], 1), (self.calls("resume"), len(self.row()["runs"])))
        fb_boat.save_settings({"limit": "5"})
        self.assertEqual(0, self.cli("resume", "--boat", "boat-1")[0])
        self.assertEqual([["resume", self.boat["id"], "--ttl", "3600", "--json"]], self.calls("resume"))

    def test_resume_survives_429_and_a_lost_answer(self):
        fb_boat.stop_boat("boat-1")
        self.fault("resume", "429")
        self.assertEqual("running", fb_boat.resume_boat("boat-1")["state"])
        self.assertEqual(2, len(self.calls("resume")))
        fb_boat.stop_boat("boat-1")
        self.fault("resume", "lost")
        self.assertEqual("running", fb_boat.resume_boat("boat-1")["state"])
        self.assertEqual(3, len(self.calls("resume")))

    def test_resume_refused_or_cut(self):
        fb_boat.stop_boat("boat-1")
        before = fb_boat.spend(fb_common.load())["committed"]
        self.fault("resume", "plan")
        self.refused(3, fb_boat.resume_boat, "boat-1")
        self.assertEqual("stopped", self.row()["state"])
        self.assertAlmostEqual(before, fb_boat.spend(fb_common.load())["committed"])
        self.fault("resume", "cut")
        self.refused(5, fb_boat.resume_boat, "boat-1")
        self.assertEqual(("unknown", 3), (self.row()["state"], len(self.calls("resume")) + 1))
        self.assertEqual([], fb_boat.sync())
        self.age(601)
        self.assertEqual(["stopped"], [row["state"] for row in fb_boat.sync()])

    def test_a_resumed_boat_with_a_github_login_is_not_deleted(self):
        fb_boat.stop_boat("boat-1")
        self.write(os.path.join(self.box, ".git-credentials"), "x")
        self.assertIn("GitHub", fb_boat.resume_boat("boat-1")["note"])
        self.assertEqual(1, len(self.live()))

    # ---- timing
    def test_a_stop_does_not_write_over_a_newer_resume(self):
        real, done = fb_boat.Client.list, []

        def slow(client, token=None):
            rows = real(client, token)
            if token and rows and rows[0]["state"] == "stopped" and not done:
                done.append(1)
                fb_boat.sync()
                fb_boat.resume_boat("boat-1")
            return rows
        with mock.patch.object(fb_boat.Client, "list", slow):
            self.refused(3, fb_boat.stop_boat, "boat-1")
        self.assertEqual(("running", None), (self.row()["state"], self.row()["runs"][-1]["until"]))

    def test_a_delete_sees_work_that_was_sent_meanwhile(self):
        sent = self.row()["work"]
        self.edit(work=None)
        real = fb_boat._owned

        def slow(client, row):
            self.edit(work=sent)
            return real(client, row)
        with mock.patch.object(fb_boat, "_owned", slow):
            self.refused(3, fb_boat.delete_boat, "boat-1")
        self.assertEqual(([], 1), (self.calls("delete"), len(self.live())))

    def test_a_declined_resume_without_a_list_is_unknown(self):
        fb_boat.stop_boat("boat-1")
        self.faults(("resume", "plan", 1))
        real = fb_boat.Client.list
        with mock.patch.object(fb_boat.Client, "list", lambda client, token=None: self.away() if token else real(client)):
            self.refused(5, fb_boat.resume_boat, "boat-1")
        self.assertEqual("unknown", self.row()["state"])

    @staticmethod
    def away():
        raise fb_boat.Unreachable("away")

    def test_a_declined_renewal_leaves_a_newer_one_alone(self):
        self.edit(runs=[{"from": int(time.time()), "until": None, "deadline": int(time.time()) + 60}])
        later = int(time.time()) + 5000

        def extend(client, ident, ttl):
            with fb_common.change() as state:
                state["boats"][-1]["runs"][-1].update(deadline=later, renewals=2)
            raise fb_boat.Declined("no")
        with mock.patch.object(fb_boat.Client, "extend", extend), self.assertRaises(fb_common.FirstboatError):
            fb_boat.extend_boat("boat-1")
        self.assertEqual(later, self.row()["runs"][-1]["deadline"])

    # ---- extend
    def test_extend_sets_the_timer_from_now(self):
        self.edit(runs=[{"from": int(time.time()) - 3600, "until": None, "deadline": int(time.time()) + 60}])
        row = fb_boat.extend_boat("boat-1")
        self.assertAlmostEqual(time.time() + 3600, row["runs"][-1]["deadline"], delta=5)
        self.assertEqual([["extend", self.boat["id"], "--ttl", "3600", "--json"]], self.calls("extend"))

    def test_extend_is_refused_over_the_limit(self):
        now = int(time.time())
        self.edit(runs=[{"from": now - 7200, "until": None, "deadline": now + 60}])
        fb_boat.save_settings({"limit": "0.21"})   # three hours are 0.216
        self.refused(9, fb_boat.extend_boat, "boat-1")
        self.assertEqual(([], now + 60), (self.calls("extend"), self.row()["runs"][-1]["deadline"]))

    def test_an_earlier_stop_is_never_refused_for_money(self):
        now = int(time.time())
        self.edit(runs=[{"from": now - 7200, "until": None, "deadline": now + 10 * 3600}])
        fb_boat.save_settings({"limit": "0.1"})
        self.assertAlmostEqual(now + 3600, fb_boat.extend_boat("boat-1")["runs"][-1]["deadline"], delta=5)
        self.assertEqual(1, len(self.calls("extend")))

    def test_extend_failures(self):
        now = int(time.time())
        self.edit(runs=[{"from": now, "until": None, "deadline": now + 60}])
        self.fault("extend", "plan")
        self.refused(3, fb_boat.extend_boat, "boat-1")
        self.assertEqual(now + 60, self.row()["runs"][-1]["deadline"])
        self.fault("extend", "lost")
        self.refused(5, fb_boat.extend_boat, "boat-1")
        self.assertGreater(self.row()["runs"][-1]["deadline"], now + 3500)
        fb_boat.stop_boat("boat-1")
        self.refused(3, fb_boat.extend_boat, "boat-1")

    # ---- ownership
    def test_only_boats_of_this_skill_are_touched(self):
        boxes = self.boxes()
        boxes[self.boat["id"]]["labels"] = {"firstboat": "somebody-else"}
        boxes["bx_mine"] = {"id": "bx_mine", "name": "mine", "state": "ready", "labels": {}, "size": "small", "deadline": 9e9}
        self.put_json("boats.json", boxes)
        for name in ("boat-1", "mine", "bx_mine", "current", "self", self.boat["id"]):
            for call in (fb_boat.stop_boat, fb_boat.extend_boat, fb_boat.view_boat, lambda n: fb_boat.delete_boat(n, "yes")):
                self.assertIn("left alone", self.refused(3, call, name))
        fb_boat.sync()
        self.assertEqual("running", self.row()["state"])
        self.assertEqual([], self.calls("stop") + self.calls("delete") + self.calls("extend") + self.calls("desktop"))
        boxes[self.boat["id"]]["state"] = "stopped"
        self.put_json("boats.json", boxes)
        self.edit(state="stopped")
        self.assertIn("left alone", self.refused(3, fb_boat.resume_boat, "boat-1"))
        self.assertEqual([], self.calls("resume"))

    # ---- sync
    def vanish(self):
        self.put_json("boats.json", {})

    def test_a_vanished_boat_reports_lost_work(self):
        self.vanish()
        code, out = self.cli("sync")
        self.assertEqual((0, "gone", 1), (code, out["changed"][0]["state"], len(out["lost_work"])))
        task = fb_common.load()["tasks"][0]
        self.assertIn("lost", task["history"][-1])
        self.assertEqual("waiting", task["state"])
        self.assertEqual([], fb_boat.sync())

    def test_a_vanished_boat_with_proved_work_lost_nothing(self):
        self.fetched()
        fb_boat.stop_boat("boat-1")
        self.vanish()
        self.assertEqual([], self.cli("sync")[1]["lost_work"])

    def test_a_bad_list_is_not_an_empty_one(self):
        for kind in ("cut", "garbage", "error"):
            self.fault("list", kind)
            self.assertEqual(5, self.cli("sync")[0])
        self.assertEqual("running", self.row()["state"])

    def test_an_error_state_stays_counted(self):
        boxes = self.boxes()
        boxes[self.boat["id"]]["state"] = "error"
        self.put_json("boats.json", boxes)
        self.assertEqual(["error"], [row["state"] for row in fb_boat.sync()])
        self.assertEqual(1, self.cli("list")[1]["running"])
        self.assertIsNone(self.row()["runs"][-1]["until"])

    def test_a_boat_resumed_by_hand_counts_again(self):
        fb_boat.stop_boat("boat-1")
        subprocess.run([sys.executable, FAKE, "resume", self.boat["id"]], stdout=subprocess.DEVNULL)
        self.assertEqual(["running"], [row["state"] for row in fb_boat.sync()])
        self.assertIsNone(self.row()["runs"][-1]["until"])

    def test_sync_leaves_a_row_that_changed_meanwhile(self):
        real = fb_boat.Client.list

        def slow(client, token=None):
            rows = real(client, token)
            self.edit(note="another process was here")
            return []
        with mock.patch.object(fb_boat.Client, "list", slow):
            self.assertEqual([], fb_boat.sync())
        self.assertEqual("running", self.row()["state"])


# ---------------------------------------------------------------- the cleaner

@needs_bash
class Clean(OnBoat):
    def stays(self, group, why, name="boat-1", **look):
        """A clean deletes nothing and sorts the boat into this group for this reason."""
        before = [box["id"] for box in self.live()]
        out = fb_boat.clean(**look)
        row = next(row for row in out["boats"] if name in (row["boat"], row["id"]))
        self.assertEqual(([], group), (out["deleted"], row["group"]), row)
        self.assertIn(why, row["why"])
        self.assertEqual((before, []), ([box["id"] for box in self.live()], self.calls("delete")))
        return row

    def left_over(self, to="landed"):
        """Fetched, stopped with a proof, and its task is over."""
        self.fetched()
        fb_boat.stop_boat("boat-1")
        self.task_is(to)

    def test_a_boat_whose_resume_was_refused_keeps_unfetched_work(self):
        fb_boat.stop_boat("boat-1")
        self.task_is("landed")
        self.fault("resume", "plan")
        self.refused(3, fb_boat.resume_boat, "boat-1")
        self.assertEqual(("stopped", True), (self.row()["state"], fb_common.unfetched(self.row())))
        self.stays("left over", "wakes it once", look=True)
        self.assertEqual([], self.calls("delete"))

    def test_a_boat_resumed_by_hand_keeps_unfetched_work(self):
        fb_boat.stop_boat("boat-1")
        self.task_is("landed")
        fb_boat.resume_boat("boat-1")
        self.assertEqual(("running", True), (self.row()["state"], fb_common.unfetched(self.row())))
        self.stays("left over", "never fetched")
        self.assertEqual(([], 1), (self.calls("delete"), len(self.live())))

    def test_a_boat_resumed_by_hand_keeps_work_changed_after_the_fetch(self):
        self.left_over()
        fb_boat.resume_boat("boat-1")
        self.write(os.path.join(self.work, "new.txt"), "x")
        self.stays("left over", "has changes that were not fetched")

    def test_a_left_over_stopped_boat_is_deleted(self):
        self.left_over()
        self.assertIn("a clean deletes it", self.stays("left over", "nothing is left", look=True)["why"])
        code, out = self.cli("clean")
        self.assertEqual((0, ["boat-1"], []), (code, [row["boat"] for row in out["deleted"]], out["boats"]), out)
        self.assertIn("deleted: boat-1", out["lines"][0])
        self.assertEqual(([], "deleted"), (self.live(), self.row()["state"]))
        self.assertEqual([("boat-1", "a")], [(line["boat"], line["task"]) for line in self.events("cleaned")])
        self.assertEqual([], self.events("delete"))
        self.assertEqual([], self.cli("clean")[1]["deleted"])
        self.assertEqual(1, len(self.events("cleaned")))

    def test_dropped_and_a_fetched_scout_count_as_over_and_a_waiting_landing_does_not(self):
        self.left_over("checked")
        self.stays("kept on purpose", "task a waits for your yes to merge")
        self.task_is("reported", kind="scout")
        self.assertEqual(1, len(fb_boat.clean()["deleted"]))
        self.add_tasks("b", state="waiting")
        fb_boat.start_boat("b")
        with fb_common.change() as state:
            fb_common.find_task(state, "b")["state"] = "dropped"
        self.assertEqual("cleaned up: task b is dropped, nothing was sent to it", fb_boat.clean()["deleted"][0]["why"])

    def test_a_running_boat_is_looked_at_before_it_goes(self):
        self.fetched()
        self.task_is("landed")
        self.write(os.path.join(self.work, "new.txt"), "x")
        self.stays("left over", "has changes that were not fetched")
        os.remove(os.path.join(self.work, "new.txt"))
        self.fault("exec", "cut")
        self.stays("left over", "boat exec failed")
        self.assertEqual(1, len(fb_boat.clean()["deleted"]))

    def test_unfetched_work_is_kept(self):
        self.task_is("working")
        self.assertEqual("$0.072 an hour", self.stays("working", "task a is working")["costs"].split(",")[0])
        fb_boat.stop_boat("boat-1")
        row = self.stays("kept on purpose", "not fetched")
        self.assertEqual(("work that was never fetched", "nothing while it is stopped"), (row["holds"], row["costs"].split(",")[0]))
        for to in ("landed", "dropped"):
            self.task_is(to)
            self.stays("left over", "wakes it once", look=True)

    def test_a_boat_that_stopped_by_itself_is_woken_once_and_goes(self):
        self.fetched()
        self.task_is("landed")
        self.clock(7300)
        self.stays("left over", "wakes it once, fetches its branch and deletes it when nothing is left", look=True)
        self.assertEqual([], self.calls("resume"))
        out = fb_boat.clean()
        self.assertEqual((["boat-1"], 1), ([row["boat"] for row in out["deleted"]], len(self.calls("resume"))))
        self.assertEqual("deleted", self.row()["state"])

    def test_an_open_question_is_kept(self):
        self.left_over("dropped")
        with fb_common.change() as state:
            state["decisions"].append({"id": "D1", "task": "a", "question": "?", "state": "open"})
        self.stays("kept on purpose", "a question")
        with fb_common.change() as state:
            state["decisions"][0]["state"] = "answered"
        self.task_is("question")
        self.stays("kept on purpose", "a question")
        fb_boat.resume_boat("boat-1")
        self.task_is("reported", kind="scout")
        self.write(os.path.join(self.box, "firstboat", "question.md"), "which?")
        self.stays("kept on purpose", "a question on boat-1 waits")

    @needs_tmux
    def test_a_claude_at_work_is_not_ended(self):
        """A real screen of 46 columns whose footer is cut ('· 1 shell · esc to interr…'), shown by tmux on the boat."""
        import screens_fixture
        self.fetched()
        self.task_is("landed")
        with open(os.path.join(self.box, "screen.ans"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(screens_fixture.real("work_1shell_46")[:49]))
        fb_boat.Client().exec(self.boat["id"], "tmux new-session -d -s boat-1 -x 46 -y 50 'cat screen.ans; sleep 50'" + SHOWN % "empty prompt")
        self.stays("working", "at work")
        self.assertEqual("alive", fb_boat.probe(fb_boat.Client(), self.row())["session"])

    def test_every_measured_screen_at_work_is_not_ended(self):
        import screens_fixture
        self.fetched()
        self.task_is("landed")
        real = fb_boat.probe
        for name, does, width, rows in sorted(screens_fixture.measured(), key=lambda one: one[1] != fb_common.WORKS):   # working ones first
            seen = lambda client, row: dict(real(client, row), session="alive", question=None, pane=fb_common.plain("\n".join(rows)))
            with mock.patch.object(fb_boat, "probe", seen):
                if does == fb_common.WORKS:
                    self.stays("working", "at work")
                else:
                    self.assertEqual(["boat-1"], [row["boat"] for row in fb_boat.clean()["deleted"]], name)
                    break   # it is gone now: one idle screen is enough to see the other side

    def test_a_boat_of_the_user_is_never_touched(self):
        self.left_over()
        boxes = self.boxes()
        box = {"state": "stopped", "size": "small", "deadline": 0}
        boxes["bx_mine"] = dict(box, id="bx_mine", name="boat-1", labels={})
        boxes["bx_other"] = dict(box, id="bx_other", name="boat-7", labels={"firstboat": "of another laptop"})
        self.put_json("boats.json", boxes)
        out = fb_boat.clean()
        self.assertEqual([("not ours", "bx_mine"), ("not ours", "bx_other")], [(row["group"], row["id"]) for row in out["boats"]])
        self.assertEqual([["delete", self.boat["id"], "--yes", "--json"]], self.calls("delete"))
        self.assertEqual(["bx_mine", "bx_other"], [box["id"] for box in self.live()])

    def test_a_boat_without_our_label_is_never_touched(self):
        self.left_over()
        boxes = self.boxes()
        boxes[self.boat["id"]]["labels"] = {}
        self.put_json("boats.json", boxes)
        self.stays("not ours", "its label is gone")

    def test_the_kept_template_boat_stays(self):
        self.put_json("boats.json", dict(self.boxes(), bx_tpl={"id": "bx_tpl", "name": "my-template", "state": "stopped", "labels": {},
                                                               "size": "large", "deadline": 0}))
        self.assertEqual((0, {"bx_tpl": "my-template"}), (lambda code, out: (code, out["kept"]))(*self.cli("keep", "--boat", "my-template")))
        self.assertEqual(2, self.cli("keep", "--boat", "nobody")[0])
        self.left_over()
        fb_boat.keep_boat("boat-1")
        for name in ("boat-1", "my-template"):
            self.stays("kept on purpose", "named as kept", name)
        for words in (None, "away with it"):
            self.assertIn("named as kept", self.refused(3, fb_boat.delete_boat, "boat-1", words))
        self.assertEqual(0, self.cli("keep", "--boat", "boat-1", "--off")[0])
        self.assertEqual(["boat-1"], [row["boat"] for row in fb_boat.clean()["deleted"]])
        self.assertEqual(["bx_tpl"], [box["id"] for box in self.live()])

    def test_a_service_that_does_not_answer(self):
        self.left_over()
        for kind in ("cut", "garbage", "error"):
            self.fault("list", kind, 9)
            self.assertEqual(5, self.cli("clean")[0])
        self.assertEqual(([], "stopped"), (self.calls("delete"), self.row()["state"]))
        code, out = self.cli("order", "--max", "4")
        self.assertEqual((0, 4, []), (code, out["max"], out["cleaned"]["deleted"]), "the order goes on")
        self.assertIn("not cleaned", out["cleaned"]["error"])

    def test_a_lost_answer_of_the_delete_is_one_line_in_the_log(self):
        self.left_over()
        self.faults(("delete", "cut", 1))
        self.assertIn("not known", next(iter(fb_boat.sweep(fb_boat.Client())[1].values()))[1])
        self.assertEqual([], self.events("cleaned"), "it is still there")
        with mock.patch.object(fb_boat, "DELETE_PAUSES", ()):
            fb_boat.sync()
            fb_boat.sweep(fb_boat.Client())   # done, but not confirmed
        self.assertEqual([], self.live())
        fb_boat.sync()
        self.assertEqual(("deleted", 1), (self.row()["state"], len(self.events("cleaned"))))

    def test_two_cleaners_at_once(self):
        self.left_over()
        running = [subprocess.Popen([sys.executable, SCRIPT, "clean"], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(4)]
        outs = [json.loads(child.communicate(timeout=60)[0]) for child in running]
        self.assertEqual([0] * 4, [child.returncode for child in running], outs)
        self.assertEqual(([], 1, 1), (self.live(), len(self.calls("delete")), len(self.events("cleaned"))), outs)
        self.assertEqual(1, sum("deleted" in line for line in fb_common.load()["tasks"][0]["history"]))

    def test_the_second_of_two_cleaners_steps_back(self):
        self.left_over()
        real, seen = fb_boat.Client.delete, []

        def slow(client, ident):
            seen.append(fb_boat.sweep(client))
            real(client, ident)
        with mock.patch.object(fb_boat.Client, "delete", slow):
            self.assertEqual(1, len(fb_boat.sweep(fb_boat.Client())[0]))
        self.assertEqual([], seen[0][0])
        self.assertIn("another call deletes it", next(iter(seen[0][1].values()))[1])
        self.assertEqual((1, 1), (len(self.calls("delete")), len(self.events("cleaned"))))

    def test_a_task_that_goes_on_meanwhile_saves_its_boat(self):
        self.left_over("reported")
        self.task_is("reported", kind="scout")
        real = fb_boat._check_fetched

        def slow(*args):
            real(*args)
            self.task_is("working")
        with mock.patch.object(fb_boat, "_check_fetched", slow):
            self.assertEqual([], fb_boat.sweep(fb_boat.Client())[0])
        self.assertEqual(([], 1), (self.calls("delete"), len(self.live())))

    def test_an_order_cleans_without_being_asked(self):
        self.left_over()
        out = self.cli("order", "--max", "2")[1]
        self.assertEqual((["boat-1"], 2, 0), ([row["boat"] for row in out["cleaned"]["deleted"]], out["max"], out["running"]))
        self.assertEqual([], self.live())

    def test_a_vanished_boat_is_told_by_the_cleaner_too(self):
        self.put_json("boats.json", {})
        self.assertIn("never fetched", fb_boat.clean()["lost_work"][0])


# ---------------------------------------------------------------- the stopped boats of 2026-12-17

@needs_bash
class Today(Case):
    """The real cases of 2026-12-17 as fixtures of the state. The project p is a git repository on main; a boat's work folder is a clone
    of it on fb/<task>, and a fetch by hand puts the boat's branch into the project as fb/<task>, as fb_crew.py fetch does.
    (a) boat-2, boat-6, boat-7: reported, their commits merged into main by hand (a bundle) and not landed through firstboat.
    (b) boat-5: its task was dropped, and it stopped without a proof that its work was fetched.
    (c) boat-1: a boat of the account that is not in the ledger.
    (d) boat-7 also stopped by itself, without a proof of a clean stop."""

    def setUp(self):
        super().setUp()
        self.git(self.project, "init", "-q", "-b", "main")
        self.write(os.path.join(self.project, "README"), "p")
        self.git(self.project, "add", "README")
        self.git(self.project, "commit", "-q", "-m", "start")
        self.start = self.git(self.project, "rev-parse", "main")

    def git(self, repo, *args):
        return fb_common.git(repo, "-c", "user.name=t", "-c", "user.email=t@t", *args)

    def boat_for(self, slug, **fields):
        """A boat for a new ship task, with the project sent to it. Returns (row, work folder, box home)."""
        self.add_tasks(slug, **fields)
        row = fb_boat.start_boat(slug)
        home = os.path.join(self.fake, "boxes", row["id"], "home")
        work = os.path.join(home, "work", "p")
        subprocess.run(["git", "clone", "-q", self.project, work], check=True, capture_output=True)
        self.git(work, "checkout", "-q", "-b", "fb/" + slug)
        sent = self.git(self.project, "rev-parse", "main")   # what the send bundled: main as it is now
        self.edit(row["name"], work={"dir": "/home/user/work/p", "base": "main", "base_commit": sent, "branch": "fb/" + slug,
                                     "fetched_head": None, "fetched_report": None, "fetched_at": None})
        with fb_common.change() as state:
            fb_common.find_task(state, slug)["state"] = "working"
        return self.row(row["name"]), work, home

    def commit_on(self, work, name):
        self.write(os.path.join(work, name), name)
        self.git(work, "add", name)
        self.git(work, "commit", "-q", "-m", name)
        return self.git(work, "rev-parse", "HEAD")

    def fetch_by_hand(self, row, work, home, report="Outcome: done"):
        """The report and the branch come home, the task is reported."""
        slug = row["task"]
        self.write(os.path.join(home, "firstboat", "report.md"), report)
        head = self.git(work, "rev-parse", "HEAD")
        self.git(self.project, "fetch", "-q", work, "+refs/heads/fb/%s:refs/heads/fb/%s" % (slug, slug))
        with fb_common.change() as state:
            boat = [boat for boat in state["boats"] if boat["token"] == row["token"]][0]
            boat["work"].update(fetched_head=head, fetched_at=int(time.time()), fetched_report=hashlib.sha256(report.encode("utf-8")).hexdigest())
            task = fb_common.find_task(state, slug)
            task.update(state="reported", commit=head)
        return head

    def merge_by_hand(self, *slugs):
        for slug in slugs:
            self.git(self.project, "merge", "-q", "--no-edit", "fb/" + slug)

    def stop_by_itself(self, row):
        subprocess.run([sys.executable, FAKE, "stop", row["id"], "--json"], stdout=subprocess.DEVNULL, check=True)
        fb_boat.sync()

    def reported(self, slug, commit=True, merged=True, proof=True):
        """A boat whose task is reported; merged by hand into main, stopped with (proof) or without a proof of a clean stop."""
        row, work, home = self.boat_for(slug)
        if commit:
            self.commit_on(work, slug + ".txt")
        self.fetch_by_hand(row, work, home)
        if merged:
            self.merge_by_hand(slug)
        if proof:
            fb_boat.stop_boat(row["name"])
        else:
            self.stop_by_itself(row)
        return self.row(row["name"])

    def task(self, slug):
        return fb_common.find_task(fb_common.load(), slug)

    def test_a_task_merged_by_hand_counts_as_landed_and_its_boat_goes(self):
        two, six = self.reported("two"), self.reported("six")
        self.assertEqual(("stopped", False, "reported"), (two["state"], fb_common.unfetched(two), self.task("two")["state"]))
        out = fb_boat.clean()
        self.assertEqual([("two", "main", two["name"]), ("six", "main", six["name"])], [(row["task"], row["base"], row["boat"]) for row in out["landed"]])
        self.assertEqual({two["name"], six["name"]}, {row["boat"] for row in out["deleted"]})
        for slug in ("two", "six"):
            self.assertEqual("landed", self.task(slug)["state"])
            self.assertIn("checked -> landed; its commits are in main already", " | ".join(self.task(slug)["history"]))
        self.assertIn("landed: task two, its commits are in main already", out["lines"][0])
        self.assertEqual([], self.live())
        self.assertEqual([], fb_boat.clean()["landed"])

    def test_a_checked_task_in_its_base_lands_too(self):
        row = self.reported("seven")
        with fb_common.change() as state:
            fb_boat.fb_task.set_state(state, "seven", "checked", "proven")
        self.assertEqual(["seven"], [one["task"] for one in fb_boat.clean()["landed"]])
        self.assertEqual("deleted", self.row(row["name"])["state"])

    def test_what_is_not_in_the_base_is_not_landed(self):
        rows = [self.reported("open", merged=False), self.reported("empty", commit=False, merged=False)]
        out = fb_boat.clean()
        self.assertEqual(([], []), (out["landed"], out["deleted"]))
        self.assertEqual(["reported", "reported"], [self.task(slug)["state"] for slug in ("open", "empty")])
        self.assertEqual(2, len(self.live()))
        self.assertEqual(2, len([row for row in rows if self.row(row["name"])["state"] == "stopped"]))

    def test_no_commit_of_its_own_is_no_proof(self):
        """The task's fetched commit is the one it started from: main holds it, but that says nothing."""
        self.reported("empty", commit=False, merged=False)
        self.assertEqual([], fb_boat.clean()["landed"])
        self.assertEqual("reported", self.task("empty")["state"])

    def test_a_boat_with_unfetched_work_keeps_its_task_reported(self):
        row, work, home = self.boat_for("more")
        self.commit_on(work, "a.txt")
        self.fetch_by_hand(row, work, home)
        self.merge_by_hand("more")
        self.commit_on(work, "b.txt")   # after the fetch: it would be lost with the boat
        out = fb_boat.clean()
        self.assertEqual(([], []), (out["landed"], out["deleted"]))
        self.assertEqual("reported", self.task("more")["state"])
        os.remove(os.path.join(work, "b.txt"))
        self.git(work, "reset", "-q", "--hard", "HEAD~1")
        self.write(os.path.join(work, "loose.txt"), "x")   # a file that is not committed
        self.assertEqual([], fb_boat.clean()["landed"])
        os.remove(os.path.join(work, "loose.txt"))
        out = fb_boat.clean()   # a running boat that holds nothing new: landed, and it goes as after a landing
        self.assertEqual((["more"], [row["name"]]), ([one["task"] for one in out["landed"]], [one["boat"] for one in out["deleted"]]))

    # ---- step 3: a stopped boat whose task is over, without a proof that everything was fetched, is woken once
    def dropped_by_itself(self, slug="five", loose=False):
        """boat-5 of today: its task was dropped, its commit was never fetched, and it stopped without a proof."""
        row, work, home = self.boat_for(slug)
        head = self.commit_on(work, slug + ".txt")
        if loose:
            self.write(os.path.join(work, "loose.txt"), "not committed")
        with fb_common.change() as state:
            fb_common.find_task(state, slug)["state"] = "dropped"
        self.stop_by_itself(row)
        self.assertEqual(("stopped", True), (self.row(row["name"])["state"], fb_common.unfetched(self.row(row["name"]))))
        return self.row(row["name"]), head

    def test_a_dropped_task_s_boat_is_woken_fetched_and_deleted(self):
        row, head = self.dropped_by_itself()
        look = fb_boat.clean(look=True)
        self.assertIn("wakes it once", next(one for one in look["boats"] if one["boat"] == row["name"])["why"])
        out = fb_boat.clean()
        self.assertEqual([{"boat": row["name"], "task": "five", "done": "deleted", "why": out["woken"][0]["why"]}], out["woken"])
        self.assertEqual([row["name"]], [one["boat"] for one in out["deleted"]])
        self.assertEqual(head, self.git(self.project, "rev-parse", "fb/five"), "the branch stays on the laptop")
        self.assertEqual(("deleted", 1, []), (self.row(row["name"])["state"], len(self.calls("resume")), self.live()))
        self.assertEqual("dropped", self.task("five")["state"])

    def test_boat_7_without_a_proof_is_woken_its_task_lands_and_it_goes(self):
        row = self.reported("seven", proof=False)
        self.assertTrue(fb_common.unfetched(row))
        out = fb_boat.clean()
        self.assertEqual((["seven"], [row["name"]], 1), ([one["task"] for one in out["landed"]], [one["boat"] for one in out["deleted"]],
                                                          len(self.calls("resume"))))
        self.assertEqual(("landed", []), (self.task("seven")["state"], self.live()))

    def test_the_three_cases_of_today_in_one_clean(self):
        two, six, seven = self.reported("two"), self.reported("six"), self.reported("seven", proof=False)
        five, _ = self.dropped_by_itself()
        boxes = self.boxes()
        boxes["bx_owner1"] = {"id": "bx_owner1", "name": "boat-1", "state": "stopped", "labels": {}, "size": "small", "deadline": 0}
        self.put_json("boats.json", boxes)
        out = fb_boat.clean()
        self.assertEqual({two["name"], six["name"], seven["name"], five["name"]}, {one["boat"] for one in out["deleted"]})
        self.assertEqual(["bx_owner1"], [box["id"] for box in self.live()], "the owner's boat-1 is never touched")
        self.assertEqual([("not ours", "boat-1")], [(one["group"], one["boat"]) for one in out["boats"]])
        self.assertEqual(["landed", "landed", "landed", "dropped"], [self.task(slug)["state"] for slug in ("two", "six", "seven", "five")])

    def test_uncommitted_files_are_never_thrown_away(self):
        row, _ = self.dropped_by_itself(loose=True)
        out = fb_boat.clean()
        self.assertEqual(("kept", []), (out["woken"][0]["done"], out["deleted"]))
        self.assertIn("holds work that was not saved: say keep or delete", out["woken"][0]["why"])
        self.assertIn("1 files that are not committed", out["woken"][0]["why"])
        self.assertEqual("stopped", self.row(row["name"])["state"])
        again = fb_boat.clean()
        self.assertEqual(([], 1), (again["woken"], len(self.calls("resume"))), "once only")
        self.assertIn("say keep or delete", next(one for one in again["boats"] if one["boat"] == row["name"])["why"])
        self.assertEqual([], self.calls("delete"))

    def test_a_failed_wake_is_not_tried_again_and_says_why(self):
        row, _ = self.dropped_by_itself()
        self.fault("resume", "plan")
        out = fb_boat.clean()
        self.assertEqual("kept", out["woken"][0]["done"])
        self.assertIn("the wake failed", out["woken"][0]["why"])
        self.assertEqual(([], "stopped"), (fb_boat.clean()["woken"], self.row(row["name"])["state"]))
        self.assertEqual((1, []), (len(self.calls("resume")), self.calls("delete")))
        self.assertIn("the wake failed", next(one for one in fb_boat.clean(look=True)["boats"] if one["boat"] == row["name"])["why"])

    def test_the_maximum_and_the_limit_hold_and_the_wake_waits(self):
        row, _ = self.dropped_by_itself()
        self.boat_for("busy")
        fb_boat.save_settings({"max": "1"})
        out = fb_boat.clean()
        self.assertEqual(("waits", []), (out["woken"][0]["done"], self.calls("resume")))
        self.assertIn("not woken now", next(one for one in out["boats"] if one["boat"] == row["name"])["why"])
        self.assertNotIn("woken", self.row(row["name"]), "no try was used")
        fb_boat.save_settings({"max": "5", "limit": "0.01"})
        self.assertEqual(("waits", []), (fb_boat.clean()["woken"][0]["done"], self.calls("resume")))
        fb_boat.save_settings({"limit": "5"})
        self.assertEqual("deleted", fb_boat.clean()["woken"][0]["done"])

    def test_never_while_the_night_boat_is_on_duty(self):
        self.dropped_by_itself()
        with fb_common.change() as state:
            state["night"] = {"status": "on", "since": "x", "date": "d"}
        self.assertEqual([], fb_boat.wake_left(fb_boat.Client()))
        self.assertEqual([], self.calls("resume"))

    def test_one_boat_at_a_time(self):
        first, _ = self.dropped_by_itself("five")
        second, _ = self.dropped_by_itself("nine")
        order, real = [], fb_boat._wake_one

        def logged(client, row, landed):
            order.append(("in", row["name"], [box["state"] for box in self.live()].count("ready")))
            return real(client, row, landed)
        with mock.patch.object(fb_boat, "_wake_one", logged):
            self.assertEqual(["deleted", "deleted"], [one["done"] for one in fb_boat.clean()["woken"]])
        self.assertEqual([("in", first["name"], 0), ("in", second["name"], 0)], order, "the second wakes after the first is gone")

    # ---- step 4: every stopped boat says why it stays and the one thing that ends it
    def test_each_stopped_boat_says_why_it_stays_and_what_ends_it(self):
        self.put_json("boats.json", {ident: {"id": ident, "name": name, "state": "stopped", "labels": {}, "size": "small", "deadline": 0}
                                     for ident, name in (("bx_owner1", "boat-1"), ("bx_owner2", "my-desk"))})
        rep = self.reported("rep", merged=False)
        chk = self.reported("chk", merged=False)
        with fb_common.change() as state:
            fb_boat.fb_task.set_state(state, "chk", "checked", "proven")
        loose, _ = self.dropped_by_itself(loose=True)
        self.assertNotIn("boat-1", (rep["name"], chk["name"], loose["name"]), "the owner's boat-1 keeps its name for itself")
        out = fb_boat.clean()
        why = {row["boat"]: row["why"] for row in out["boats"]}
        self.assertEqual("task rep is reported, its result is not landed yet: it waits for the check and your yes to merge", why[rep["name"]])
        self.assertEqual("task chk waits for your yes to merge", why[chk["name"]])
        self.assertTrue(why[loose["name"]].startswith("holds work that was not saved: say keep or delete"), why[loose["name"]])
        mine = [line for line in out["lines"] if "not mine" in line]
        self.assertEqual(["not mine, I do not touch it: boat-1, my-desk"], mine, "named once")
        self.assertEqual(2, sum(rep["name"] + " " in line or chk["name"] + " " in line for line in out["lines"]))
        self.assertIn("kept on purpose: %s (stopped, task chk, " % chk["name"], "\n".join(out["lines"]))
        self.assertEqual(["bx_owner1", "bx_owner2"], sorted(box["id"] for box in self.live() if box["id"].startswith("bx_owner")))

    def deleted_on_the_owners_word(self, slug, merged=True, commit=True):
        """A reported task whose boat was deleted with the owner's words; merged by hand into main or not."""
        row, work, home = self.boat_for(slug)
        if commit:
            self.commit_on(work, slug + ".txt")
        self.fetch_by_hand(row, work, home)
        if merged:
            self.merge_by_hand(slug)
        fb_boat.delete_boat(row["name"], discard="the owner said: away with it")
        self.assertEqual(("deleted", "reported"), (self.row(row["name"])["state"], self.task(slug)["state"]))
        return row

    def test_a_task_whose_boat_was_deleted_lands_when_its_commits_are_in_main(self):
        """The owner's laptop: model-rule, plan-20 and view-readable stayed reported for ever, their boats deleted on the owner's word."""
        for slug in ("model-rule", "plan-20", "view-readable"):
            self.deleted_on_the_owners_word(slug)
        self.deleted_on_the_owners_word("not-merged", merged=False)
        self.deleted_on_the_owners_word("nothing-own", merged=False, commit=False)
        out = fb_boat.clean()
        self.assertEqual([("model-rule", "main", None), ("plan-20", "main", None), ("view-readable", "main", None)],
                         [(row["task"], row["base"], row["boat"]) for row in out["landed"]])
        for slug in ("model-rule", "plan-20", "view-readable"):
            self.assertEqual("landed", self.task(slug)["state"])
            self.assertIn("its commits are in main already", self.task(slug)["history"][-1])
        self.assertIn("landed: task model-rule, its commits are in main already, and its boat was deleted before", out["lines"])
        self.assertEqual(["reported", "reported"], [self.task(slug)["state"] for slug in ("not-merged", "nothing-own")])
        self.assertEqual([], fb_boat.clean()["landed"])
        self.assertEqual([], fb_boat.clean(look=True)["landed"])

    def test_a_task_with_a_new_boat_is_judged_by_that_boat(self):
        old = self.deleted_on_the_owners_word("again")
        with fb_common.change() as state:
            fb_common.find_task(state, "again")["state"] = "waiting"
        fb_boat.start_boat("again")
        with fb_common.change() as state:
            fb_common.find_task(state, "again")["state"] = "reported"
        self.assertEqual([], fb_boat.clean()["landed"], "its live boat was never fetched")
        self.assertEqual("reported", self.task("again")["state"])
        self.assertEqual("deleted", next(row for row in fb_common.load()["boats"] if row["token"] == old["token"])["state"])

    def test_a_look_changes_nothing(self):
        self.reported("two")
        out = fb_boat.clean(look=True)
        self.assertEqual(([], [], "reported"), (out["landed"], out["deleted"], self.task("two")["state"]))


# ---------------------------------------------------------------- the desktop and the template

@needs_bash
class Plan20(Case):
    """The $20 plan: no saved snapshot, only the sizes small and default. Boats are copied from the stopped template boat (boat fork)."""

    def setUp(self):
        super().setUp()
        self.write(os.path.join(self.fake, "plan"), "20")
        self.put_json("snapshots.json", {})
        with fb_common.change() as state:
            state["settings"]["size"] = "default"

    def make_template(self, login=True):
        """template-make and template-save the way the owner does it; returns the save's answer."""
        fb_boat.template_make.__globals__["webbrowser"].open = lambda url: True
        row = fb_boat.template_make()
        if login:
            self.write(os.path.join(self.fake, "boxes", row["id"], "home", ".claude", ".credentials.json"), "{}")
        return row

    def save(self):
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            return fb_boat.template_save()

    def with_template(self):
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            self.make_template()
        out = self.save()
        self.assertEqual("boat", out["way"])
        return out

    def test_the_default_size_is_the_20_dollar_size(self):
        self.assertEqual(("default", "auto"), (fb_common.DEFAULT_SETTINGS["size"], fb_common.DEFAULT_SETTINGS["from"]))
        self.assertEqual(2, self.cli("set", "from", "somewhere")[0])
        self.assertEqual(0, self.cli("set", "from", "boat")[0])

    def test_save_keeps_and_stops_the_template_boat(self):
        out = self.with_template()
        self.assertEqual(("stopped", True), (out["boat"]["state"], out["kept"]))
        self.assertEqual(1, len(self.calls("snapshot")), "tried first, refused")
        self.assertEqual("stopped", self.boxes()["bx_00000001"]["state"])
        self.assertEqual({out["boat"]["id"]: "firstboat-template"}, fb_common.load()["kept"])
        self.assertIn("kept", out["said"])
        self.assertEqual("boat", fb_common.load()["template"]["way"])

    def test_save_still_checks_the_logins(self):
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            row = self.make_template(login=False)
            self.assertIn("not logged in", self.refused(3, fb_boat.template_save))
            home = os.path.join(self.fake, "boxes", row["id"], "home")
            self.write(os.path.join(home, ".claude", ".credentials.json"), "{}")
            self.write(os.path.join(home, ".git-credentials"), "x")
            self.assertIn("GitHub", self.refused(3, fb_boat.template_save))
        self.assertEqual(["ready"], [box["state"] for box in self.live()][:1])

    def test_a_start_copies_the_stopped_template_boat_on_size_default(self):
        self.with_template()
        self.add_tasks("a")
        code, out = self.cli("start", "--task", "a")
        self.assertEqual(0, code, out)
        self.assertEqual(([], 1), (self.calls("new")[1:], len(self.calls("fork"))))
        argv = self.calls("fork")[0]
        self.assertEqual(["fork", "bx_00000001", "--type", "default"], argv[:4])
        self.assertNotIn("--no-env", argv)
        self.assertNotIn("--name", argv)
        self.assertIn("firstboat=" + self.row()["token"], argv)
        self.assertEqual(("default", "the template boat firstboat-template (boat fork)", []), (out["size"], out["copied_from"], out["said"]))
        self.assertEqual("default", self.row()["size"])
        self.assertAlmostEqual(0.036, fb_boat.spend(fb_common.load())["committed"] - 0.0, delta=0.01)
        self.assertEqual(["stopped", "ready"], [box["state"] for box in self.live()])
        self.assertEqual("bx_00000001", self.live()[1]["forked_from"])

    def test_a_lost_answer_of_the_fork_is_one_boat(self):
        self.with_template()
        for number, kind in enumerate(("lost", "garbage"), 1):
            self.add_tasks(kind)
            self.fault("fork", kind)
            self.assertEqual("running", fb_boat.start_boat(kind)["state"])
            self.assertEqual((number, number + 1), (len(self.calls("fork")), len(self.live())))

    def test_a_cut_fork_is_never_made_twice(self):
        self.with_template()
        self.add_tasks("a")
        self.fault("fork", "cut")
        self.assertEqual(5, self.refused_code(fb_boat.start_boat, "a"))
        self.assertEqual((1, 1), (len(self.calls("fork")), len([row for row in fb_common.load()["boats"] if row["name"] == "boat-1"])))

    def refused_code(self, function, *args):
        with self.assertRaises(fb_common.FirstboatError) as caught:
            function(*args)
        return caught.exception.code

    def test_a_refused_snapshot_goes_over_to_the_template_boat(self):
        """The snapshot way is chosen (no record of a template), the snapshot is refused, and the stopped template boat serves."""
        self.with_template()
        with fb_common.change() as state:
            del state["template"]
        self.add_tasks("a")
        out = fb_boat.start_boat("a")
        self.assertIn("cannot be used", out["said"][0])
        self.assertIn("template boat", out["copied_from"])
        self.assertEqual(1, len(self.calls("new")) - 1, "one try with --from, then the fork")
        self.assertEqual(["new", "--type", "default"], self.calls("new")[1][:3])
        self.assertIn("--from", self.calls("new")[1])
        self.assertEqual("gone", [row for row in fb_common.load()["boats"] if row["name"] == "boat-1"][0]["state"])

    def test_setting_snapshot_never_goes_over(self):
        self.with_template()
        fb_boat.save_settings({"from": "snapshot"})
        self.add_tasks("a")
        self.assertEqual(3, self.refused_code(fb_boat.start_boat, "a"))
        self.assertEqual([], self.calls("fork"))

    def test_setting_boat_forks_where_a_snapshot_exists(self):
        self.write(os.path.join(self.fake, "plan"), "100")
        self.put_json("snapshots.json", {"firstboat": self.template})
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            self.make_template()
            fb_boat.save_settings({"from": "boat"})
            self.assertEqual("boat", self.save()["way"])
        self.assertEqual([], self.calls("snapshot"))
        self.add_tasks("a")
        self.assertIn("template boat", fb_boat.start_boat("a")["copied_from"])

    def test_the_100_dollar_plan_keeps_the_snapshot(self):
        self.write(os.path.join(self.fake, "plan"), "100")
        self.put_json("snapshots.json", {})
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            self.make_template()
            out = self.save()
        self.assertEqual(("snapshot", "deleted"), (out["way"], out["boat"]["state"]))
        self.add_tasks("a")
        self.assertEqual("the saved snapshot firstboat", fb_boat.start_boat("a")["copied_from"])
        self.assertEqual([], self.calls("fork"))

    def test_a_refused_size_large_falls_back_to_default(self):
        self.with_template()
        fb_boat.save_settings({"size": "large"})
        self.add_tasks("a")
        row = fb_boat.start_boat("a")
        self.assertEqual("default", row["size"])
        self.assertIn("size large", row["said"][0])
        self.assertIn("default", row["said"][0])
        self.assertEqual(["large", "default"], [argv[argv.index("--type") + 1] for argv in self.calls("fork")])
        self.assertEqual("large", fb_common.load()["settings"]["size"], "the setting itself stays")
        failed = [r for r in fb_common.load()["boats"] if r["state"] == "gone"]
        self.assertEqual(("large", 0.0), (failed[0]["size"], round(fb_boat._cost({"boats": failed}, 0, lambda run: 0), 6)), "it cost nothing")
        self.assertAlmostEqual(0.036, fb_boat.spend(fb_common.load())["committed"], places=3)

    def test_a_refused_size_on_the_snapshot_way(self):
        self.write(os.path.join(self.fake, "plan"), "100")
        self.put_json("snapshots.json", {"firstboat": self.template})
        self.write(os.path.join(self.fake, "plan"), "20")   # the plan was lowered; the snapshot is still there
        fb_boat.save_settings({"size": "xlarge"})
        self.add_tasks("a")
        row = fb_boat.start_boat("a")
        self.assertEqual(("default", "the saved snapshot firstboat"), (row["size"], row["copied_from"]))

    def test_the_template_boat_is_missing_or_deleted(self):
        self.add_tasks("a")
        self.assertIn("template-make", self.refused(3, fb_boat.start_boat, "a"))   # never made
        self.assertEqual([], self.calls("fork"))
        self.with_template()
        fb_boat.keep_boat("firstboat-template", off=True)
        subprocess.run([sys.executable, FAKE, "delete", "bx_00000001", "--yes"], stdout=subprocess.DEVNULL, timeout=30)
        self.assertIn("not at Boat any more", self.refused(3, fb_boat.start_boat, "a"))
        self.assertEqual([], self.calls("fork"))
        failed = [r for r in fb_common.load()["boats"] if r["name"] == "boat-1"]
        self.assertEqual({"gone"}, {r["state"] for r in failed}, "no boat, no money")
        self.assertEqual(0, fb_boat._cost({"boats": failed}, 0, lambda run: 0), "boat-1 cost nothing; the template boat's own seconds are not asked")
        fb_boat.sync()
        self.assertEqual("gone", self.row("firstboat-template")["state"])
        self.assertIn("template-make", self.refused(3, fb_boat.start_boat, "a"))

    def test_a_running_template_boat_is_not_forked(self):
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            self.make_template()
        fb_boat.save_settings({"from": "boat"})
        self.add_tasks("a")
        self.assertIn("not stopped", self.refused(3, fb_boat.start_boat, "a"))
        self.assertEqual([], self.calls("fork"))

    def test_an_expired_template_is_switched_on_and_off_at_the_next_start(self):
        self.with_template()
        row = self.row("firstboat-template")
        with fb_common.change() as state:
            run = [r for r in state["boats"] if r["name"] == "firstboat-template"][0]["runs"][-1]
            for key in ("from", "until", "deadline"):
                run[key] -= 11 * 86400
        self.add_tasks("a")
        got = fb_boat.start_boat("a")
        self.assertIn("not switched on for 11 days", got["said"][0])
        self.assertIn("switched on and off", got["said"][0])
        self.assertEqual(1, len(self.calls("resume")))
        self.assertEqual("stopped", self.boxes()[row["id"]]["state"])
        self.assertEqual(1, len(self.calls("fork")))
        self.add_tasks("b")
        self.assertEqual([], fb_boat.start_boat("b").get("said", []), "now it is fresh")
        self.assertEqual(1, len(self.calls("resume")))

    def test_a_template_that_was_on_9_days_ago_is_left_alone(self):
        self.with_template()
        with fb_common.change() as state:
            run = [r for r in state["boats"] if r["name"] == "firstboat-template"][0]["runs"][-1]
            for key in ("from", "until", "deadline"):
                run[key] -= 9 * 86400
        self.add_tasks("a")
        self.assertEqual([], fb_boat.start_boat("a").get("said", []))
        self.assertEqual([], self.calls("resume"))

    def test_the_cleaner_never_deletes_the_template_boat(self):
        self.with_template()
        self.add_tasks("a")
        fb_boat.start_boat("a")
        fb_boat.keep_boat("firstboat-template", off=True)   # not even without the keep
        out = fb_boat.clean()
        row = next(row for row in out["boats"] if row["boat"] == "firstboat-template")
        self.assertEqual(("template", []), (row["group"], out["deleted"]))
        self.assertIn("needed for new boats: boats are copied from it", row["why"])
        self.assertTrue(any(line.startswith("template: firstboat-template (stopped), needed for new boats") for line in out["lines"]), out["lines"])
        self.assertEqual([], self.calls("delete"))
        for words in (None, ""):
            self.refused(3 if words is None else 2, fb_boat.delete_boat, "firstboat-template", words)
        self.assertEqual("stopped", self.boxes()["bx_00000001"]["state"])

    def test_the_owner_can_delete_the_template_boat_with_his_words(self):
        self.with_template()
        fb_boat.keep_boat("firstboat-template", off=True)
        self.assertEqual("deleted", fb_boat.delete_boat("firstboat-template", "no more")["state"])
        self.assertNotIn("template", fb_common.load())

    def test_renewing_the_login_resumes_the_template_boat(self):
        out = self.with_template()
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            row = fb_boat.template_make()
        self.assertEqual(("firstboat-template", "running", 1), (row["name"], row["state"], len(self.calls("resume"))))
        self.assertEqual(1, len(self.calls("new")), "no second boat")
        out = self.save()
        self.assertEqual(("boat", "stopped"), (out["way"], out["boat"]["state"]))
        self.assertEqual(1, len(self.live()))

    def test_the_guards_hold_for_a_fork(self):
        self.with_template()
        fb_boat.save_settings({"max": "1", "limit": "0.03"})
        self.add_tasks("a")
        self.assertEqual(9, self.refused_code(fb_boat.start_boat, "a"))
        fb_boat.save_settings({"limit": "5"})
        fb_boat.start_boat("a")
        self.add_tasks("b")
        self.assertEqual(8, self.refused_code(fb_boat.start_boat, "b"))
        self.assertEqual(1, len(self.calls("fork")))

    def test_a_copy_without_the_claude_login_is_stopped(self):
        self.with_template()
        os.remove(os.path.join(self.fake, "boxes", "bx_00000001", "home", ".claude", ".credentials.json"))
        self.add_tasks("a")
        self.assertIn("lost its Claude login", self.refused(3, fb_boat.start_boat, "a"))



class Desktop(Case):
    def in_process(self, *argv, browser=lambda url: True):
        """Run the command line here, with the browser replaced. (exit code, everything printed)"""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(fb_boat.webbrowser, "open", browser), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fb_common.run_main(fb_boat.main, list(argv))
        return code, out.getvalue() + err.getvalue()

    def assert_no_secret(self, *texts):
        for text in texts:
            self.assertNotIn(DESKTOP_SECRET, text)
        for folder, _, names in os.walk(self.home):
            for name in names:
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    self.assertNotIn(DESKTOP_SECRET, handle.read(), name)

    def test_view_opens_the_desktop_and_never_shows_the_address(self):
        self.add_tasks("a")
        fb_boat.start_boat("a")
        opened = []

        def broken(url):
            raise RuntimeError("cannot open " + url)
        code, text = self.in_process("view", "--boat", "boat-1", browser=lambda url: opened.append(url) or True)
        self.assertEqual((0, 1), (code, len(opened)), text)
        self.assertIn(DESKTOP_SECRET, opened[0])
        self.assertIn("tmux attach-session -r -f ignore-size -t $mine", self.calls("exec")[-1][-1])    # Claude, read only (test_fb_desktop.py)
        self.assertIn('"desktop": "no desktop"', text)                                                  # the fake boat has none here
        with fb_common.change() as state:      # the template boat gets a terminal to log in; the fake boat's has no display
            state["boats"][0]["kind"] = "template"
        with mock.patch.object(fb_boat.webbrowser, "open", lambda url: True):
            self.assertEqual("no desktop", fb_boat.view_boat("boat-1")["desktop"])
        with fb_common.change() as state:
            state["boats"][0]["kind"] = "crew"
        failed = [self.in_process("view", "--boat", "boat-1", browser=browser) for browser in (broken, lambda url: False)]
        self.fault("desktop", "garbage")
        failed.append(self.in_process("view", "--boat", "boat-1"))
        self.assertEqual([5, 5, 5], [code for code, _ in failed])
        self.assert_no_secret(text, *[text for _, text in failed])

    def test_a_desktop_answer_is_never_quoted(self):
        path = self.path("odd.py")
        for body in ("print('open %s now')", "print('{\"event\":\"error\",\"error\":\"open %s now\"}')", "print('{\"url\":\"%s\"}')"):
            self.write(path, body % DESKTOP_SECRET)
            self.assertNotIn(DESKTOP_SECRET, self.refused(5, fb_boat.Client(path).desktop, "bx_1"))

    def test_the_template_from_start_to_end(self):
        self.put_json("snapshots.json", {})
        code, text = self.in_process("template-make")
        self.assertEqual(0, code, text)
        argv = self.calls("new")[0]
        self.assertIn("--no-env", argv)
        self.assertNotIn("--from", argv)
        row = self.row("firstboat-template")
        self.assertEqual(("template", "running", None), (row["kind"], row["state"], row["task"]))
        self.assertGreater(fb_boat.spend(fb_common.load())["committed"], 0.05)
        self.assertIn("--ttl", self.calls("new")[0])
        self.assertEqual(0, self.in_process("template-make")[0], "the running template boat is only shown again")
        self.assertEqual(1, len(self.calls("new")), "no second boat")
        self.assertEqual(3, self.cli("template-save")[0], "Claude is not logged in yet")
        home = os.path.join(self.fake, "boxes", row["id"], "home")
        self.write(os.path.join(home, ".claude", ".credentials.json"), "{}")
        self.write(os.path.join(home, ".git-credentials"), "x")
        self.assertEqual(3, self.cli("template-save")[0], "a GitHub login is there")
        os.remove(os.path.join(home, ".git-credentials"))
        self.fault("snapshot", "cut")
        self.assertEqual(5, self.cli("template-save")[0])
        self.assertEqual(1, len(self.live()), "kept until the snapshot is confirmed")
        code, out = self.cli("template-save")
        self.assertEqual((0, "firstboat", "deleted"), (code, out["template"], out["boat"]["state"]), out)
        self.assertEqual([], self.live())
        self.add_tasks("a")
        self.assertEqual("boat-1", fb_boat.start_boat("a")["name"])
        for argv in self.calls("new"):
            self.assertFalse("--no-env" in argv and "--from" in argv)
        self.assert_no_secret(text)

    def test_a_kept_template_boat_is_stopped_after_the_save_and_not_deleted(self):
        self.in_process("template-make")
        row = self.row("firstboat-template")
        self.write(os.path.join(self.fake, "boxes", row["id"], "home", ".claude", ".credentials.json"), "{}")
        fb_boat.keep_boat("firstboat-template")
        code, out = self.cli("template-save")
        self.assertEqual((0, True, "stopped"), (code, out["kept"], out["boat"]["state"]), out)
        fb_boat.keep_boat("firstboat-template", off=True)
        out = fb_boat.clean()
        self.assertEqual(([], "left over"), (out["deleted"], out["boats"][0]["group"]), "never by itself")

    def test_the_template_boat_counts_for_the_maximum_and_the_money(self):
        fb_boat.save_settings({"max": "1"})
        self.ledger({"state": "running"})
        self.assertEqual(8, self.in_process("template-make")[0])
        with fb_common.change() as state:
            state["boats"] = []
        fb_boat.save_settings({"limit": "0.05"})
        self.assertEqual(9, self.in_process("template-make")[0])
        self.assertEqual([], self.calls("new"))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(12))   # the fake boat starts Python for each call, which is slow
