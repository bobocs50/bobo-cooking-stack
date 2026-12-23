#!/usr/bin/env python3
"""Tests for fb_land.py, with real git in temp folders. Run: python test_fb_land.py"""

import contextlib
import functools
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_land  # noqa: E402
import run_tests  # noqa: E402

FAKE = os.path.join(HERE, "fb_fake_boat.py")
SCRIPT = os.path.join(HERE, "fb_land.py")
PASS = 'python -c "print(1)"'
WINDOWS = os.name == "nt"


# Runs a command in a console of its own, waits for the note, and presses Ctrl-C (0) or Ctrl-Break (1) there.
OWN_CONSOLE = """
import ctypes, os, signal, subprocess, sys, time
console = ctypes.WinDLL("kernel32", use_last_error=True)
console.SetConsoleCtrlHandler(None, False)
child = subprocess.Popen(sys.argv[3:])
for number in (signal.SIGINT, signal.SIGBREAK):
    signal.signal(number, lambda *_: None)
end = time.time() + 20
while not (os.path.exists(sys.argv[1]) and os.path.getsize(sys.argv[1])) and time.time() < end:
    time.sleep(0.05)
if not console.GenerateConsoleCtrlEvent(int(sys.argv[2]), 0):
    raise ctypes.WinError(ctypes.get_last_error())
sys.exit(child.wait())
"""


def code(text):
    """A proof that runs this Python text (no double quotes in it)."""
    return 'python -c "%s"' % text


class Case(unittest.TestCase):
    folder = "project"

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fb-land-test-"))
        self.addCleanup(fb_land.remove_folder, self.root)
        self.temp = os.path.join(self.root, "temp")
        self.repo = os.path.join(self.root, self.folder)
        os.makedirs(self.temp)
        os.makedirs(self.repo)
        config = os.path.join(self.root, "gitconfig")
        # settings an owner may have, which must not change or stop a merge
        fb_common.write_text(config, "[user]\n\tname = Owner\n\temail = owner@example.com\n[commit]\n\tgpgSign = true\n"
                                     "[merge]\n\tff = only\n[core]\n\tautocrlf = false\n\texcludesFile = no-such-file\n[gpg]\n\tprogram = no-such-gpg\n")
        env = {"FIRSTBOAT_HOME": os.path.join(self.root, "home"), "FAKE_BOAT_DIR": os.path.join(self.root, "fake"), "BOAT_BIN": FAKE,
               "GIT_CONFIG_GLOBAL": config, "GIT_CONFIG_NOSYSTEM": "1", "TMPDIR": self.temp, "TEMP": self.temp, "TMP": self.temp}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in [name for name in os.environ if name.startswith(("GIT_AUTHOR", "GIT_COMMITTER"))]:
            del os.environ[name]
        self.git("init", "-q", "-b", "main")
        self.write(".gitignore", "node_modules/\n*.secret\n")
        self.write("a.txt", "one\ntwo\nthree\n")
        self.first = self.commit("start")
        with fb_common.change() as state:
            state["projects"]["shop"] = {"path": self.repo, "allowed": "now", "words": "yes"}

    # ------------------------------------------------ helpers

    def git(self, *args):
        return fb_common.git(self.repo, "-c", "commit.gpgSign=false", "-c", "merge.ff=true", *args)

    def write(self, name, text):
        fb_common.write_text(os.path.join(self.repo, *name.split("/")), text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def assert_dead(self, pid):
        deadline = time.time() + 10
        while time.time() < deadline:
            if WINDOWS:
                rows = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid], capture_output=True, timeout=30).stdout
                alive = str(pid).encode() in rows
            else:
                rows = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, timeout=30).stdout.strip()
                alive = bool(rows) and not rows.startswith(b"Z")
            if not alive:
                return
            time.sleep(0.1)
        self.fail("the child %d is still running" % pid)

    def add_symlink(self, name, target):
        """A symlink that the next commit() takes. On Windows as git has it there: a plain file that the index calls a link."""
        if not WINDOWS:
            return os.symlink(target, os.path.join(self.repo, name))
        self.write(name, target)
        self.git("update-index", "--add", "--cacheinfo", "120000,%s,%s" % (self.git("hash-object", "-w", "--", name), name))

    def task(self, slug, files, kind="ship", state="reported", extra=None):
        """A fetched task: branch fb/<slug> cut from the first commit, its boat row and its task row."""
        self.git("checkout", "-q", "-b", "fb/" + slug, self.first)
        for name, text in files.items():
            self.write(name, text)
        if extra:
            extra()
        tip = self.commit("work of " + slug)
        self.git("checkout", "-q", "main")
        number = len(fb_common.load()["boats"]) + 1
        with fb_common.change() as data:
            data["boats"].append({"name": "boat-%d" % number, "number": number, "state": "stopped", "task": slug, "project": "shop",
                                  "work": {"base": "main", "base_commit": self.first, "branch": "fb/" + slug}})
            data["tasks"].append({"slug": slug, "kind": kind, "project": "shop", "state": state, "ask": "Do %s please\nand more" % slug,
                                  "boat": "boat-%d" % number, "commit": tip, "history": []})
        return tip

    def run_land(self, *args):
        """(exit code, the JSON line)"""
        args = list(args)
        if args[0] in ("check", "land") and "--on" not in args:
            args += ["--on", "laptop"]   # the tests of this class are the laptop's way; the boat's way has its own class
        done = subprocess.run([sys.executable, SCRIPT] + list(args), stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                              encoding="utf-8", cwd=self.root)
        self.assertEqual(done.stderr, "")
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 1, done.stdout)
        self.assert_clean()
        return done.returncode, json.loads(lines[0])

    def check(self, slug, *more, proof=PASS):
        return self.run_land("check", "--task", slug, "--proof", proof, *more)

    def land(self, slug, *more, proof=PASS, words="yes, land it", commit=None):
        commit = commit or next((task["commit"] for task in fb_common.load()["tasks"] if task["slug"] == slug), self.first)
        return self.run_land("land", "--task", slug, "--commit", commit, "--proof", proof, "--words", words, *more)

    def new_work(self, slug):
        """The crewmate's next commit, fetched."""
        self.git("checkout", "-q", "fb/" + slug)
        self.write("later.txt", "nobody read this\n")
        tip = self.commit("later")
        self.git("checkout", "-q", "main")
        with fb_common.change() as state:
            fb_common.find_task(state, slug)["commit"] = tip
        return tip

    def assert_clean(self):
        """No temporary worktree is left, in git's list or on the disk."""
        self.assertEqual(os.listdir(self.temp), [])
        self.assertEqual(self.copies(), 0)

    def copies(self):
        """How many temporary worktrees git lists. Git prints / on every system."""
        return self.git("worktree", "list", "--porcelain").replace(self.root.replace("\\", "/"), "").count("fb-land-")

    def row(self, slug):
        return fb_common.find_task(fb_common.load(), slug)

    def tip(self, name="main"):
        return self.git("rev-parse", "refs/heads/" + name)

    def picture(self):
        """Every file of the main checkout and of .git, but not the object store (an unused object changes nothing)."""
        found = {}
        for folder, names, files in os.walk(self.repo):
            if os.path.basename(folder) == ".git":
                names.remove("objects")
            for name in set(files) - {"ORIG_HEAD"}:   # git writes this note even when it then refuses the merge
                path = os.path.join(folder, name)
                with open(path, "rb") as handle:
                    found[path] = hashlib.sha256(handle.read()).hexdigest()
            found.update((os.path.join(folder, name), "folder") for name in names)
        return found

    @contextlib.contextmanager
    def unchanged(self, slug=None):
        before, state = self.picture(), slug and self.row(slug)
        yield
        self.assertEqual(self.picture(), before)
        if slug:
            self.assertEqual(self.row(slug), state)


class SecondmateHome(Case):
    """The project lies in a secondmate's home: a landing tells the parent by itself."""

    folder = os.path.join("ios-home", "projects", "shop")

    def test_checked_and_landed_reach_the_parent(self):
        import fc_home
        import fc_parent_channel
        home, main = os.path.join(self.root, "ios-home"), os.path.join(self.root, "main-home")
        fc_home.write(os.path.join(home, fc_home.MARKER), "ios\n")
        fc_parent_channel.write_parent_record(home, main)
        status = os.path.join(main, "state", "ios.status")
        self.task("fix", {"b.txt": "new\n"})
        code, record = self.check("fix")
        self.assertEqual((code, record.get("parent")), (0, None), record)
        os.rename(status, status + ".kept")
        os.makedirs(status)
        code, record = self.land("fix")
        self.assertEqual((code, self.row("fix")["state"]), (0, "landed"))
        self.assertIn("did not reach the parent channel", record["parent"])
        os.rmdir(status)
        os.rename(status + ".kept", status)
        import fc_inactive_reconcile
        fc_inactive_reconcile.scan(home)
        lines = fc_home.lines(status)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("child fix done: checked; ", lines[0])
        self.assertIn("child fix done: landed; ", lines[1])


class Landing(Case):
    def test_check_fast_forward(self):
        tip = self.task("one", {"b.txt": "b\n"})
        before = self.picture()
        exit_code, out = self.check("one", proof=code("import os; assert os.path.exists('b.txt')"))
        self.assertEqual((exit_code, out["ok"], out["state"], out["merge"], out["commit"]), (0, True, "checked", "fast-forward", tip))
        self.assertEqual(self.picture(), before)
        row = self.row("one")
        self.assertEqual(row["state"], "checked")
        self.assertIn(tip, row["history"][-1])
        self.assertIn("exit 0", row["history"][-1])
        self.assertEqual(self.check("one")[0], 0)   # again
        self.assertEqual(self.row("one")["state"], "checked")

    def test_two_tasks_one_after_another(self):
        one, two = self.task("one", {"b.txt": "b\n"}), self.task("two", {"c.txt": "c\n"})
        self.task("look", {"d.txt": "d\n"}, kind="scout")
        exit_code, out = self.land("one")
        self.assertEqual((exit_code, out["state"], out["next"], out["push"]), (0, "landed", ["two"], None))
        self.assertEqual(self.tip(), one)
        both = code("import os; assert os.path.exists('b.txt') and os.path.exists('c.txt')")
        exit_code, out = self.land("two", proof=both)
        self.assertEqual((exit_code, out["merge"], out["next"], out["base_commit"]), (0, "merge commit", [], one))
        self.assertEqual(self.tip(), out["commit"])   # what landed is what was proven
        self.assertEqual(self.git("log", "-1", "--format=%P|%s|%an|%ce"), "%s %s|Merge fb/two: Do two please|Owner|owner@example.com" % (one, two))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "c.txt")))
        self.assertEqual(self.row("two")["state"], "landed")
        self.assertIn("yes, land it", self.row("two")["history"][-1])
        self.assertIn(out["commit"], self.row("two")["history"][-1])

    def worktree_beside(self, slug, landed=True):
        """A laptop worktree beside the project, as laptop.md makes it: ../<folder>-fc-<slug> on fc/<slug>, its commit merged when landed."""
        path = os.path.join(self.root, self.folder + "-fc-" + slug)
        self.git("worktree", "add", "-q", path, "-b", "fc/" + slug, self.first)
        fb_common.write_text(os.path.join(path, slug + ".txt"), slug + "\n")
        fb_common.git(path, "-c", "commit.gpgSign=false", "add", "-A")
        fb_common.git(path, "-c", "commit.gpgSign=false", "commit", "-q", "-m", slug)
        if landed:
            self.git("merge", "-q", "--no-edit", "fc/" + slug)
        return path

    def test_a_landing_sweeps_the_finished_worktrees(self):
        done, busy = self.worktree_beside("done"), self.worktree_beside("busy", landed=False)
        self.task("one", {"b.txt": "b\n"})
        exit_code, out = self.land("one")
        self.assertEqual((exit_code, out["state"]), (0, "landed"))
        self.assertFalse(os.path.exists(done), out["swept"])
        self.assertTrue(os.path.isdir(busy))
        self.assertEqual([os.path.realpath(one["path"]) for one in out["swept"]["removed"]], [os.path.realpath(done)])
        self.assertEqual([one["why"] for one in out["swept"]["stays"]], ["commits not in the base"])
        self.assertTrue(out["swept"]["line"].startswith("Worktrees: 1 removed; 1 stay: 1 commits not in the base"), out["swept"]["line"])

    def test_a_sweep_that_fails_leaves_the_landing_done(self):
        done = self.worktree_beside("done")
        os.makedirs(os.path.join(self.repo, ".firstclaude", "crew.md"))   # a crew.md that cannot be read: the sweep fails
        fb_common.write_text(os.path.join(self.repo, ".git", "info", "exclude"), ".firstclaude/\n")
        tip = self.task("one", {"b.txt": "b\n"})
        exit_code, out = self.land("one")
        self.assertEqual((exit_code, out["ok"], out["state"]), (0, True, "landed"))
        self.assertEqual(self.row("one")["state"], "landed")
        self.assertIn(tip, self.git("log", "--format=%H"))
        self.assertIn("crew.md", out["swept"]["error"])
        self.assertTrue(out["swept"]["line"].startswith("Worktrees: not swept"), out["swept"])
        self.assertTrue(os.path.isdir(done))

    def test_the_proof_runs_on_the_commit_that_lands(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"})
        self.land("one")
        seen = os.path.join(self.root, "seen.txt").replace("\\", "/")
        proof = code("import subprocess; open('%s', 'wb').write(subprocess.check_output(['git', 'rev-parse', 'HEAD']))" % seen)
        self.assertEqual(self.land("two", proof=proof)[0], 0)
        self.assertEqual(fb_common.read_text(seen).strip(), self.tip())

    def test_push_is_named_and_never_run(self):
        remote = os.path.join(self.root, "remote.git")
        self.git("init", "-q", "--bare", remote)
        self.git("remote", "add", "origin", remote)
        self.task("one", {"b.txt": "b\n"})
        exit_code, out = self.land("one")
        self.assertEqual(exit_code, 0)
        self.assertTrue(out["push"].startswith("git -C ") and out["push"].endswith(" push origin main"), out["push"])
        self.assertEqual(fb_common.git(remote, "for-each-ref"), "")

    def test_land_again_after_the_state_was_not_written(self):
        tip = self.task("one", {"b.txt": "b\n"})
        self.git("merge", "-q", "--ff-only", "fb/one")
        exit_code, out = self.land("one")
        self.assertEqual((exit_code, out["merge"], self.tip(), self.row("one")["state"]), (0, "already on the base", tip, "landed"))

    def test_a_checked_task_whose_new_check_fails_is_only_reported(self):
        self.task("one", {"b.txt": "b\n"})
        self.assertEqual(self.check("one")[0], 0)
        self.assertEqual(self.check("one", proof="git no-such-command")[0], 3)
        self.assertEqual(self.row("one")["state"], "reported")
        self.assertEqual(self.check("one")[0], 0)
        self.assertEqual(self.row("one")["state"], "checked")

    def test_other_worktrees_stay(self):
        gone = os.path.join(self.root, "on-a-stick")
        self.git("worktree", "add", "-q", "--detach", gone)
        os.rename(gone, gone + "-away")   # git worktree prune would forget this one
        self.task("one", {"b.txt": "b\n"})
        self.assertEqual(self.check("one")[0], 0)
        self.assertIn("on-a-stick", self.git("worktree", "list", "--porcelain"))


class Tidy(Case):
    """After a landing the boat of the task goes by itself."""

    def boat(self, **work):
        """The row of task one becomes a whole one, with a stopped fake boat behind it."""
        fb_common.write_text(os.path.join(self.root, "fake", "boats.json"), json.dumps(
            {"bx_1": {"id": "bx_1", "name": "boat-1", "state": "stopped", "labels": {"firstboat": "t1"}, "size": "large", "deadline": 0}}))
        with fb_common.change() as data:
            row = data["boats"][0]
            row.update(id="bx_1", token="t1", kind="crew", size="large", runs=[{"from": 5, "until": 9, "deadline": 9}], note="")
            row["work"].update({"fetched_at": 8, "clean_at_stop": True}, **work)

    def fakes(self):
        return list(json.loads(fb_common.read_text(os.path.join(self.root, "fake", "boats.json"))))

    def test_the_boat_goes_after_the_landing(self):
        self.task("one", {"b.txt": "b"})
        self.boat()
        code, record = self.check("one")
        self.assertEqual((code, "cleaned" in record, self.fakes()), (0, False, ["bx_1"]))
        code, record = self.land("one")
        self.assertEqual((code, [row["boat"] for row in record["cleaned"]["deleted"]]), (0, ["boat-1"]), record)
        self.assertEqual(self.fakes(), ["deleted-bx_1"])

    def test_the_last_landing_of_an_order_says_what_it_cost(self):
        with fb_common.change() as data:
            data["order"] = {"started": 1}
        self.task("one", {"b.txt": "b"})
        self.task("two", {"c.txt": "c"})
        with fb_common.change() as data:
            for task in data["tasks"]:
                task["created"] = fb_common.stamp()
        self.boat()
        self.assertEqual(0, self.check("one")[0])
        code, record = self.land("one")
        self.assertEqual((code, "order_cost" in record), (0, False), "two is still open")
        self.assertEqual(0, self.check("two")[0])
        code, record = self.land("two")
        self.assertEqual(0, code, record)
        self.assertEqual("This order cost $0.00 of rented boat time: 2 tasks, 0.0 boat hours.", record["order_cost"])

    def test_a_boat_without_proof_is_woken_once_and_stays_when_that_fails(self):
        self.task("one", {"b.txt": "b"})
        self.boat(clean_at_stop=False)
        fb_common.write_text(os.path.join(self.root, "fake", "faults.json"), json.dumps([{"on": "resume", "kind": "plan", "times": 1}]))
        code, record = self.land("one")
        self.assertEqual((code, [row["done"] for row in record["cleaned"]["woken"]], self.fakes()), (0, ["kept"], ["bx_1"]), record)
        self.assertIn("the wake failed", record["cleaned"]["woken"][0]["why"])
        self.assertEqual("stopped", fb_common.load()["boats"][0]["state"])

    def test_a_service_that_is_away_does_not_spoil_the_landing(self):
        self.task("one", {"b.txt": "b"})
        self.boat()
        fb_common.write_text(os.path.join(self.root, "fake", "faults.json"), json.dumps([{"on": "list", "kind": "cut", "times": 9}]))
        code, record = self.land("one")
        self.assertEqual((code, record["state"], self.row("one")["state"]), (0, "landed", "landed"))
        self.assertIn("not cleaned", record["cleaned"]["error"])


class Refusals(Case):
    def refused(self, slug, result, exit_code=3):
        self.assertEqual(result[0], exit_code, result[1])
        self.assertFalse(result[1]["ok"])
        return result[1]

    def test_conflict(self):
        self.task("one", {"a.txt": "ONE\ntwo\nthree\n"})
        self.task("two", {"a.txt": "EINS\ntwo\nthree\n", "ü b.txt": "x\n"})
        self.land("one")
        for run in (self.check, self.land):
            with self.unchanged("two"):
                out = self.refused("two", run("two"))
            self.assertEqual(out["conflicts"], ["a.txt"])
            self.assertIn("fb_crew.py base --task two", out["hint"])

    def test_failed_proof_changes_nothing(self):
        self.task("one", {"b.txt": "b\n"})
        proof = code("import sys; [print('line', n) for n in range(100)]; print('TOKEN=abcdef123456'); sys.exit(7)")
        for run in (self.check, self.land):
            with self.unchanged("one"):
                out = self.refused("one", run("one", proof=proof))
            self.assertEqual(out["proof"][-1]["exit"], 7)
            self.assertEqual(len(out["output"].splitlines()), 40)
            self.assertIn("line 99", out["output"])
            self.assertNotIn("abcdef123456", json.dumps(out))

    def test_proofs_run_in_order_and_stop(self):
        self.task("one", {"b.txt": "b\n"})
        fail = code("raise SystemExit(1)")
        out = self.refused("one", self.check("one", "--proof", fail, "--proof", PASS))
        self.assertEqual([row["exit"] for row in out["proof"]], [0, 1])

    def test_dirty_main_checkout(self):
        self.task("one", {"b.txt": "b\n"})
        self.write("a.txt", "the owner is at work\n")
        with self.unchanged("one"):
            self.assertEqual(self.refused("one", self.land("one"))["files"], ["a.txt"])
        self.assertEqual(self.check("one")[0], 0)   # a check does not need the main checkout

    def test_other_branch_checked_out(self):
        self.task("one", {"b.txt": "b\n"})
        self.git("checkout", "-q", "-b", "mine")
        with self.unchanged("one"):
            self.assertIn("mine", self.refused("one", self.land("one"))["error"])

    def test_operation_in_progress(self):
        self.task("one", {"b.txt": "b\n"})
        self.write(".git/MERGE_HEAD", self.first + "\n")
        self.assertIn("MERGE_HEAD", self.refused("one", self.land("one"))["error"])
        self.assertEqual(self.tip(), self.first)

    def test_untracked_and_ignored_files_are_not_overwritten(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"}, extra=lambda: (self.write("my.secret", "boat\n"), self.git("add", "-f", "my.secret")))
        for slug, name in (("one", "b.txt"), ("two", "my.secret")):
            self.write(name, "the owner's\n")
            with self.unchanged(slug):
                self.assertIn(name, self.refused(slug, self.land(slug))["error"])
            os.remove(os.path.join(self.repo, name))

    def test_base_moved_during_the_proof(self):
        self.task("one", {"b.txt": "b\n"})
        move = code("import subprocess; subprocess.check_call(['git', '-C', '%s', '-c', 'user.name=O', '-c', 'user.email=o@e', '-c', "
                    "'commit.gpgSign=false', 'commit', '-q', '--allow-empty', '-m', 'owner'])" % self.repo.replace("\\", "/"))
        out = self.refused("one", self.land("one", proof=move))
        self.assertIn("run land again", out["error"])
        self.assertEqual(self.git("log", "-1", "--format=%s"), "owner")
        self.assertEqual(self.row("one")["state"], "reported")
        self.assertEqual(self.land("one")[0], 0)

    def test_an_old_yes_does_not_land_new_work(self):
        shown = self.task("one", {"b.txt": "b\n"})
        self.assertEqual(self.check("one")[1]["tip"], shown)
        newer = self.new_work("one")
        with self.unchanged("one"):
            out = self.refused("one", self.land("one", commit=shown))
        self.assertIn("ask again", out["error"])
        self.assertEqual(out["tip"], newer)
        self.assertEqual(self.land("one", commit=newer[:12])[0], 0)
        self.assertEqual(self.tip(), newer)

    def test_work_fetched_during_the_land_does_not_land(self):
        shown = self.task("one", {"b.txt": "b\n"})
        real = fb_land.prove

        def prove(*args):
            record = real(*args)
            self.new_work("one")
            return record
        with mock.patch.object(fb_land, "prove", prove), self.assertRaises(fb_common.FirstboatError) as caught:
            fb_land.land("one", [PASS], [], 30, "yes", shown)
        self.assertIn("ask again", str(caught.exception))
        self.assertEqual(self.tip(), self.first)

    def test_check_names_the_tasks_own_commit_after_the_base_moved(self):
        self.task("one", {"b.txt": "b\n"})
        tip = self.task("two", {"c.txt": "c\n"})
        self.land("one")
        out = self.check("two")[1]
        self.assertEqual((out["merge"], out["tip"]), ("merge commit", tip))
        self.assertNotEqual(out["commit"], tip)
        self.assertEqual(self.land("two", commit=out["tip"])[0], 0)

    def test_proof_that_commits(self):
        self.task("one", {"b.txt": "b\n"})
        proof = code("import subprocess; subprocess.check_call(['git', 'checkout', '-q', 'HEAD~1'])")
        with self.unchanged("one"):
            self.assertIn("another commit", self.refused("one", self.land("one", proof=proof))["error"])

    def test_branch_changed_since_the_fetch(self):
        self.task("one", {"b.txt": "b\n"})
        self.git("branch", "-f", "fb/one", self.first)
        self.assertIn("changed since it was fetched", self.refused("one", self.check("one"))["error"])

    def test_words_scout_state_and_names(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("look", {"c.txt": "c\n"}, kind="scout")
        self.task("early", {"d.txt": "d\n"}, state="working")
        with self.unchanged("one"):
            self.refused("one", self.run_land("land", "--task", "one", "--commit", self.first, "--proof", PASS), 2)
            self.refused("one", self.run_land("land", "--task", "one", "--words", "yes", "--proof", PASS), 2)
            for commit in ("abc", "fb/one", "HEAD", "x" * 40):
                self.refused("one", self.land("one", commit=commit), 2)
            self.refused("one", self.land("one", words="  "), 2)
        self.assertIn("scout", self.refused("look", self.land("look"))["error"])
        self.assertIn("scout", self.refused("look", self.check("look"))["error"])
        self.refused("early", self.land("early"))
        self.refused("nobody", self.land("nobody"), 2)

    def test_no_commit_of_its_own(self):
        self.task("one", {"b.txt": "b\n"})
        self.git("branch", "-f", "fb/one", self.first)
        with fb_common.change() as state:
            fb_common.find_task(state, "one")["commit"] = self.first
        self.assertIn("nothing to land", self.refused("one", self.land("one"))["error"])

    def test_no_identity(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"})
        self.land("one")
        fb_common.write_text(os.environ["GIT_CONFIG_GLOBAL"], "")
        with self.unchanged("two"):
            self.assertIn("user.name", self.refused("two", self.land("two"))["error"])

    def test_the_lock_is_respected(self):
        self.task("one", {"b.txt": "b\n"})
        impatient = functools.partial(fb_common.locked, wait=0.3)
        with fb_land.land_lock(self.repo), mock.patch.object(fb_common, "locked", impatient):
            with self.unchanged(), self.assertRaises(fb_common.FirstboatError) as caught:
                fb_land.land("one", [PASS], [], 30, "yes", self.row("one")["commit"])
        self.assertEqual(caught.exception.code, fb_common.LOCK_BUSY)
        self.assert_clean()

    def test_two_lands_at_once(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"})
        slow = code("import time; time.sleep(1)")
        running = [subprocess.Popen([sys.executable, SCRIPT, "land", "--on", "laptop", "--task", slug, "--commit", self.row(slug)["commit"], "--proof", slow, "--words", "yes"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) for slug in ("one", "two")]
        outs = [json.loads(process.communicate(timeout=60)[0].decode("ascii")) for process in running]
        self.assertEqual(sorted(process.returncode for process in running), [0, 3], outs)
        winner = next(out for out in outs if out["ok"])
        self.assertEqual(self.tip(), winner["commit"])
        self.assertIn("run land again", next(out for out in outs if not out["ok"])["error"])
        self.assert_clean()


class Submodules(Case):
    def setUp(self):
        super().setUp()
        self.module = os.path.join(self.repo, "libs", "mod")
        self.fill()
        self.first = self.commit("a submodule")

    def fill(self):
        os.makedirs(self.module)
        fb_common.git(self.module, "init", "-q")
        fb_common.write_text(os.path.join(self.module, "s.txt"), "s\n")
        fb_common.git(self.module, "add", "-A")
        fb_common.git(self.module, "-c", "commit.gpgSign=false", "commit", "-q", "-m", "s")
        fb_common.write_text(os.path.join(self.module, "notes"), "only here\n")

    def replace(self, slug, place, put):
        """A task whose branch has put(path) at place instead of the submodule; the owner's folder is as before."""
        aside = os.path.join(self.root, "aside")

        def swap():
            shutil.move(self.module, aside)
            self.git("rm", "-q", "--cached", "libs/mod")
            if place == "libs" and os.path.isdir(os.path.join(self.repo, "libs")):
                os.rmdir(os.path.join(self.repo, "libs"))
            put(place)
        self.task(slug, {}, extra=swap)
        if os.path.isdir(self.module):
            os.rmdir(self.module)
        os.makedirs(os.path.dirname(self.module), exist_ok=True)
        shutil.move(aside, self.module)

    def test_a_file_in_its_place_does_not_delete_the_folder(self):
        puts = [("file", "libs/mod", lambda place: self.write(place, "x\n")), ("parent", "libs", lambda place: self.write(place, "x\n")),
                ("link", "libs/mod", lambda place: self.add_symlink(place, "elsewhere"))]
        for slug, place, put in puts:
            with self.subTest(slug):
                self.replace(slug, place, put)
                out = self.run_land("files", "--task", slug)[1]
                self.assertIn("the place of the submodule libs/mod", {row["path"]: row["why"] for row in out["look_at"]}[place])
                for run in (self.check, self.land):
                    with self.unchanged(slug):
                        exit_code, out = run(slug)
                    self.assertEqual((exit_code, out["submodules"]), (3, ["libs/mod"]), out)
                self.assertTrue(os.path.exists(os.path.join(self.module, "notes")))

    def test_a_folder_filled_during_the_proof(self):
        self.replace("one", "libs/mod", lambda place: self.write(place, "x\n"))
        shutil.move(self.module, os.path.join(self.root, "filled"))
        os.makedirs(self.module)
        back = code("import shutil; shutil.copytree('%s', '%s', dirs_exist_ok=True)" % (
            os.path.join(self.root, "filled").replace("\\", "/"), self.module.replace("\\", "/")))
        exit_code, out = self.land("one", proof=back)
        self.assertEqual((exit_code, out.get("submodules")), (3, ["libs/mod"]), out)
        self.assertTrue(os.path.exists(os.path.join(self.module, "notes")))

    def test_an_empty_folder_and_a_plain_removal(self):
        self.replace("gone", "libs/mod", lambda place: None)
        self.assertEqual(self.land("gone")[0], 0)
        self.assertTrue(os.path.exists(os.path.join(self.module, "notes")))
        self.git("reset", "-q", "--hard", self.first)
        self.replace("one", "libs/mod", lambda place: self.write(place, "x\n"))
        fb_land.remove_folder(self.module)
        os.makedirs(self.module)
        self.assertEqual(self.land("one")[0], 0)
        self.assertEqual(fb_common.read_text(self.module), "x\n")


class Returns(Case):
    """Commits that the owner took off the base after the task was sent."""

    def sent_then(self, *undo):
        """The owner commits a password, sends a task, and undoes the commit."""
        self.write("password.txt", "hunter\n")
        self.first = self.commit("add the passwrod")
        tip = self.task("one", {"b.txt": "b\n"})
        self.git(*undo)
        return self.first, tip

    def refused(self, run, *more):
        with self.unchanged("one"):
            exit_code, out = run("one", *more)
        self.assertEqual(exit_code, 3, out)
        return [row["commit"] for row in out["would_return"]], out

    def test_a_removed_commit_does_not_come_back_unasked(self):
        gone, _ = self.sent_then("reset", "-q", "--hard", "HEAD~1")
        for run in (self.check, self.land):
            found, out = self.refused(run)
            self.assertEqual((found, out["would_return"][0]["subject"]), ([gone], "add the passwrod"))
            self.assertIn("--returns " + gone[:12], out["hint"])
        self.assertFalse(os.path.exists(os.path.join(self.repo, "password.txt")))

    def test_a_reworded_commit_has_a_way_on(self):
        gone, tip = self.sent_then("commit", "-q", "--amend", "-m", "add the password")
        self.assertEqual(self.refused(self.check)[0], [gone])
        for other in (tip, self.tip(), "0" * 40):   # only a commit that was listed counts
            self.assertEqual(self.refused(self.check, "--returns", other)[0], [gone])
        self.assertEqual(self.check("one", "--returns", "HEAD")[0], 2)
        self.assertEqual(self.check("one", "--returns", gone[:12])[0], 0)
        self.assertEqual(self.refused_after_check()[0], [gone])
        self.assertEqual(self.land("one", "--returns", gone[:12])[0], 0)
        self.assertIn(gone[:12], self.row("one")["history"][-1])

    def refused_after_check(self):
        exit_code, out = self.land("one")
        self.assertEqual(exit_code, 3)
        return [row["commit"] for row in out["would_return"]], out

    def test_a_base_that_was_sent_later(self):
        """fb_crew.py base sent it, the crewmate merged it, the owner took it off."""
        self.task("one", {"b.txt": "b\n"})
        self.write("c.txt", "c\n")
        older = self.commit("older")
        self.write("password.txt", "hunter\n")
        newer = self.commit("newer")
        self.git("checkout", "-q", "fb/one")
        self.git("merge", "-q", "--no-edit", "main")
        tip = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        with fb_common.change() as state:
            fb_common.find_task(state, "one")["commit"] = tip
        self.assertEqual(self.check("one")[0], 0)
        self.git("reset", "-q", "--hard", self.first)
        self.assertEqual(self.refused_after_check()[0], [newer, older])
        self.assertEqual(self.refused(self.check, "--returns", older)[0], [newer])
        self.assertEqual(self.check("one", "--returns", newer)[0], 0)   # with everything below it

    def built_on(self, *names):
        """Task b is cut from the tip of task a (not landed); b waits on a."""
        a = self.task("a", {"a.txt": "a\n"})
        self.git("checkout", "-q", "-b", "fb/b", a)
        self.write("b.txt", "b\n")
        tip = self.commit("work of b")
        self.git("checkout", "-q", "main")
        with fb_common.change() as data:
            row = fb_common.find_task(data, "a")
            boat = next(boat for boat in data["boats"] if boat["task"] == "a")
            data["boats"].append(dict(boat, name="boat-9", number=9, task="b", work={"base": "main", "base_commit": a, "branch": "fb/b"}))
            data["tasks"].append(dict(row, slug="b", boat="boat-9", commit=tip, waits_on=["a"], history=[]))
        return a, tip

    def test_a_task_built_on_one_that_is_not_landed_says_to_land_that_one_first(self):
        a, _ = self.built_on()
        for run in (self.check, self.land):
            with self.unchanged("b"):
                exit_code, out = run("b")
            self.assertEqual(exit_code, 3, out)
            self.assertIn("land a first", out["error"])
            self.assertNotIn("taken off", out["error"])
            self.assertIn("land a", out["hint"])
        self.assertEqual(self.land("a")[0], 0)      # and after that, b goes on its own
        self.assertEqual(self.check("b")[0], 0)

    def test_a_task_that_waits_on_another_still_gets_the_real_refusal_for_removed_commits(self):
        self.write("password.txt", "hunter\n")
        gone = self.commit("add the passwrod")
        self.built_on()
        with fb_common.change() as data:
            fb_common.find_task(data, "b")["history"] = []
        self.git("branch", "-f", "fb/b", "main")       # b: cut from the owner's commit, then on top of a
        self.git("checkout", "-q", "fb/b")
        self.git("merge", "-q", "--no-edit", "fb/a")
        tip = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        self.git("reset", "-q", "--hard", "HEAD~1")
        with fb_common.change() as data:
            fb_common.find_task(data, "b")["commit"] = tip
        with self.unchanged("b"):
            exit_code, out = self.check("b")
        self.assertEqual(exit_code, 3, out)
        self.assertIn("taken off", out["error"])
        self.assertIn(gone, [row["commit"] for row in out["would_return"]])

    def test_a_removed_commit_that_the_task_never_had(self):
        self.task("one", {"b.txt": "b\n"})
        self.write("c.txt", "c\n")
        self.commit("the owner's")
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.assertEqual(self.land("one")[0], 0)


class Proof(Case):
    def child_proof(self, own_session, wait="time.sleep(60)"):
        """A proof that starts a child, notes the child's pid, and then waits for a minute. own_session: the child is
        out of reach of a signal to the group; on Windows it has no console, so no Ctrl-C reaches it."""
        self.note = os.path.join(self.root, "pid.txt").replace("\\", "/")
        apart = ", creationflags=subprocess.DETACHED_PROCESS" if WINDOWS else ", start_new_session=True"
        more = apart if own_session else ""
        return code("import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']%s); "
                    "f = open('%s', 'w'); f.write(str(p.pid)); f.close(); %s" % (more, self.note, wait))

    def assert_child_dead(self):
        self.assert_dead(int(fb_common.read_text(self.note)))

    def test_a_stop_while_the_proof_starts(self):
        """The stop comes when the process is there and nobody holds it yet."""
        started, real = [], subprocess.Popen

        def popen(*args, **more):
            started.append(real(*args, **more))
            signal.raise_signal(signal.SIGINT)
            return started[-1]
        with mock.patch.object(fb_land.subprocess, "Popen", popen), self.assertRaises(KeyboardInterrupt):
            fb_land.run_proof(code("import time; time.sleep(60)"), self.repo, os.path.join(self.root, "out.txt"), 30)
        self.assertIsNotNone(started[0].poll())
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)

    def test_a_stop_while_the_proof_is_killed(self):
        """Ctrl-C in a terminal reaches this process and all of its group, so also the ps that looks for the proof's children."""
        started, real = [], subprocess.Popen

        def popen(*args, **more):
            started.append(real(*args, **more))
            if len(started) > 1:   # the ps; Windows has a job and starts nothing here
                if os.getpgid(started[-1].pid) == os.getpgid(0):
                    started[-1].send_signal(signal.SIGINT)
                signal.raise_signal(signal.SIGINT)
            return started[-1]
        with mock.patch.object(fb_land.subprocess, "Popen", popen), contextlib.nullcontext() if WINDOWS else self.assertRaises(KeyboardInterrupt):
            fb_land.run_proof(self.child_proof(True), self.repo, os.path.join(self.root, "out.txt"), 2)
        self.assertIsNotNone(started[0].poll())
        self.assert_child_dead()

    def test_timeout_kills_the_whole_tree(self):
        self.task("one", {"b.txt": "b\n"})
        for own_session in (False, True):
            with self.unchanged("one"):
                started = time.time()
                exit_code, out = self.land("one", "--timeout", "2", proof=self.child_proof(own_session))
            self.assertEqual((exit_code, out["proof"][0]["exit"]), (3, None))
            self.assertIn("longer than 2 s", out["error"])
            self.assertLess(time.time() - started, 30)
            self.assert_child_dead()

    def test_what_a_finished_proof_left_running_is_ended(self):
        self.task("one", {"b.txt": "b\n"})
        for own_session in (False, True) if WINDOWS or sys.platform.startswith("linux") else (False,):
            with self.subTest(own_session=own_session):
                self.assertEqual(self.check("one", proof=self.child_proof(own_session, wait="pass"))[0], 0)
                self.assert_child_dead()

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux hands orphans to another process")
    def test_the_owners_processes_survive_the_proof(self):
        """Helpers that a shell started before it became fb_land.py are children of it. One loses its parent during the proof,
        one starts another process during the proof."""
        self.task("one", {"b.txt": "b\n"})
        notes = [os.path.join(self.root, name) for name in ("child", "orphan", "later")]
        script = ("sleep 50 & echo $! > '%s'; (sleep 50 & echo $! > '%s'; sleep 1) & (sleep 1; sleep 50 & echo $! > '%s'; wait) & "
                  "exec \"$@\"" % tuple(notes))
        wait = self.child_proof(True, wait="time.sleep(2)")
        done = self.run_to_file(["sh", "-c", script, "sh", sys.executable, SCRIPT, "check", "--on", "laptop", "--task", "one", "--proof", wait])
        pids = [int(fb_common.read_text(note)) for note in notes]
        try:
            self.assertEqual(done, 0)
            self.assert_child_dead()
            for pid in pids:
                os.kill(pid, 0)
        finally:
            for pid in pids:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)

    def run_to_file(self, command):
        """The exit code. Not a pipe: the helpers hold it open."""
        with open(os.path.join(self.root, "out.txt"), "wb") as out:
            return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=out).wait(timeout=40)

    def test_stopped_by_hand(self):
        """Ctrl-C and SIGTERM; on Windows Ctrl-C and Ctrl-Break, which go to every process of a console."""
        self.task("one", {"b.txt": "b\n"})
        numbers = signal.SIGINT, signal.SIGBREAK if WINDOWS else signal.SIGTERM
        for number, own_session in ((number, own_session) for number in numbers for own_session in (False, True)):
            with self.subTest(number=number, own_session=own_session), self.unchanged("one"):
                command = [sys.executable, SCRIPT, "land", "--on", "laptop", "--task", "one", "--commit", self.row("one")["commit"], "--words", "yes",
                           "--proof", self.child_proof(own_session)]
                if WINDOWS:
                    command = [sys.executable, "-c", OWN_CONSOLE, self.note, str(int(number == signal.SIGBREAK))] + command
                process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
                deadline = time.time() + 20
                while not (os.path.exists(self.note) and os.path.getsize(self.note)) and time.time() < deadline:
                    time.sleep(0.05)
                if not WINDOWS:
                    process.send_signal(number)
                out = json.loads(process.communicate(timeout=30)[0].decode("ascii"))
            self.assertEqual((process.returncode, out["ok"]), (3, False))
            self.assert_child_dead()
            self.assert_clean()
            os.remove(self.note)

    def test_no_login_in_the_environment_and_no_stdin(self):
        self.task("one", {"b.txt": "b\n"})
        more = {"MY_TOKEN": "x1", "my_secret_x": "x2", "DB_PASSWORD": "x3", "OPENAI_API_KEY": "x4", "AWS_CREDENTIAL_FILE": "x5",
                "DATABASE_URL": "postgres://me:hunter22@db/x", "HTTPS_PROXY": "http://me:hunter22@proxy", "UNKNOWN_THING": "x6",
                "PYTHON_TOKEN": "x7", "CI": "true", "LC_TIME": "C", "NODE_ENV": "test"}
        proof = code("import os, sys; print(sorted(n for n in os.environ if n.upper() in %s), repr(sys.stdin.read())); sys.exit(1)"
                     % sorted(name.upper() for name in more))
        with mock.patch.dict(os.environ, more):
            out = self.check("one", proof=proof)[1]
        self.assertEqual(out["output"], "['CI', 'LC_TIME', 'NODE_ENV'] ''")
        self.assertLessEqual({"DATABASE_URL", "UNKNOWN_THING", "PYTHON_TOKEN", "HTTPS_PROXY"}, set(out["held_back"]))
        self.assertNotIn("CI", out["held_back"])
        self.assertNotIn("hunter22", json.dumps(out))

    def test_files_the_proof_wrote_do_not_matter(self):
        tip = self.task("one", {"b.txt": "b\n"})
        proof = code("import os; os.makedirs('build/deep'); open('build/deep/x', 'w').close(); "
                     "os.chmod('build/deep/x', 0o400); os.chmod('build/deep', 0o500)")
        helper = code("open('helper.txt', 'w').close(); open('x.secret', 'w').close()")
        needs_helper = code("import os; assert os.path.exists('helper.txt')")
        exit_code, out = self.land("one", "--proof", helper, "--proof", needs_helper, proof=proof)
        self.assertEqual((exit_code, out["left_behind"]), (0, ["build/deep/x", "helper.txt"]))   # x.secret is ignored
        self.assertEqual(self.tip(), tip)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "build")))

    def test_a_proof_may_not_change_a_committed_file(self):
        self.task("one", {"a.txt": "BROKEN\n", "b.txt": "b\n"})
        git = "import subprocess, os; g = lambda *a: subprocess.check_call(('git',) + a); t = os.stat('a.txt'); "
        good = "open('a.txt', 'w').write('REPAIR\\n'); "
        test = code("raise SystemExit(open('a.txt').read() != 'REPAIR\\n')")
        proofs = {"plain": good, "assumed": good + "g('update-index', '--assume-unchanged', 'a.txt')",
                  "skipped": "g('update-index', '--skip-worktree', 'a.txt'); " + good,
                  "same size and time": good + "os.utime('a.txt', ns=(t.st_atime_ns, t.st_mtime_ns))",
                  "gone": "os.remove('a.txt')", "staged": good + "g('add', 'a.txt')"}
        if not WINDOWS:
            proofs["mode"] = "os.chmod('a.txt', 0o755)"
        for name, text in proofs.items():
            with self.subTest(name), self.unchanged("one"):
                exit_code, out = self.land("one", "--proof", test, proof=code(git + text))
                self.assertEqual((exit_code, len(out["proof"])), (3, 1), out)
                self.assertIn("a.txt", out["files"])
        with self.unchanged("one"):   # only the index
            out = self.land("one", proof=code(git + "g('rm', '-q', '--cached', 'b.txt')"))[1]
            self.assertEqual(out["files"], ["the index"])
        self.assertEqual(self.land("one", proof=code(git + "g('status')"))[0], 0)

    def test_git_settings_that_a_proof_changed_are_named(self):
        self.task("one", {"b.txt": "b\n"})
        self.git("config", "user.nickname", "before")
        run = "import subprocess, os; g = lambda *a: subprocess.check_call(('git',) + a); "
        hooks = os.path.join(self.repo, ".git", "hooks").replace("\\", "/")
        setup = code(run + "g('config', 'core.hooksPath', '.husky/_'); g('config', 'http.extraHeader', 'X: hunter22')")
        exit_code, out = self.check("one", "--proof", code("raise SystemExit(1)"), proof=setup)
        self.assertEqual((exit_code, out["git_changed"]), (3, ["config: core.hookspath (new)", "config: http.extraheader (new)"]))
        more = code(run + "g('config', 'user.nickname', 'after'); g('config', '--unset', 'http.extraHeader'); g('replace', 'HEAD', 'HEAD~1'); "
                    "os.makedirs('%s', exist_ok=True); open('%s/pre-push', 'w').close()" % (hooks, hooks))
        exit_code, out = self.check("one", proof=more)
        self.assertEqual((exit_code, out["git_changed"]), (0, ["config: http.extraheader (gone)", "config: user.nickname (changed)",
                                                               "hooks/pre-push (new)", "refs/replace/%s (new)" % self.tip("fb/one")]))
        exit_code, out = self.land("one", proof=code(run + "g('config', 'user.nickname', 'x'); open('%s/b.txt', 'w').close()"
                                                     % self.repo.replace("\\", "/")))
        self.assertEqual((exit_code, out["git_changed"]), (3, ["config: user.nickname (changed)"]))   # git refuses b.txt, after the proof
        os.remove(os.path.join(self.repo, "b.txt"))
        exit_code, out = self.land("one")
        self.assertEqual((exit_code, out["git_changed"]), (0, []))
        self.assertEqual(fb_common.read_text(os.path.join(self.repo, "b.txt")), "b\n")   # not what the replace ref shows

    def test_git_settings_are_named_after_a_stop_by_hand(self):
        self.task("one", {"b.txt": "b\n"})

        def stopped(*_):
            self.git("config", "core.hooksPath", ".husky/_")
            raise KeyboardInterrupt
        with mock.patch.object(fb_land, "run_proof", stopped), self.assertRaises(KeyboardInterrupt) as caught:
            fb_land.check("one", [PASS], [], 30)
        self.assertEqual(caught.exception.extra["git_changed"], ["config: core.hookspath (new)"])

    def test_a_filter_sees_no_login(self):
        seen = os.path.join(self.root, "seen.txt")
        self.git("config", "filter.fmt.smudge", "./tools/fmt.sh")
        self.git("config", "filter.fmt.clean", "cat")
        self.task("one", {".gitattributes": "*.zz filter=fmt\n", "z.zz": "q\n",
                          "tools/fmt.sh": "#!/bin/sh\necho \"login=$GITHUB_TOKEN\" >> '%s'\ncat\n" % seen.replace("\\", "/")},
                  extra=lambda: os.chmod(os.path.join(self.repo, "tools", "fmt.sh"), 0o755))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "made-up"}):
            exit_code, out = self.land("one")
        self.assertEqual(exit_code, 0, out)
        self.assertEqual(set(fb_common.read_text(seen).split()), {"login="})
        self.assertIn(".gitattributes", [row["path"] for row in out["look_at"]])

    def test_git_errors_are_scrubbed_before_they_are_cut(self):
        key = "sk-" + "abcdef0123456789" * 70
        self.assertNotIn("0123456789", fb_land.last_lines("fatal: " + key))

    def test_bad_proofs(self):
        self.task("one", {"b.txt": "b\n"})
        for proof in ("", "  ", "npm ci && npm test", "a | b", "a; b", "a > b", "a>b", "python -c 'x", "no-such-program-here", "./no-such-file"):
            with self.unchanged("one"):
                self.assertEqual(self.check("one", proof=proof)[0], 2, proof)
        self.assertEqual(self.check("one", "--timeout", "0")[0], 2)

    def test_a_program_of_the_branch(self):
        if WINDOWS:
            files, proof = {"tools/ok.cmd": "@exit /b 0\r\n"}, "tools/ok.cmd"
        else:
            files, proof = {"tools/ok.sh": "#!/bin/sh\nexit 0\n"}, "tools/ok.sh"
        self.task("one", files, extra=lambda: os.chmod(os.path.join(self.repo, *proof.split("/")), 0o755))
        self.assertEqual(self.check("one", proof=proof)[0], 0)

    def test_split(self):
        split = fb_land.split_proof
        self.assertEqual(split(r'"C:\Program Files\x\py.exe" C:\new\test.py "a b"', windows=True),
                         [r"C:\Program Files\x\py.exe", r"C:\new\test.py", "a b"])
        self.assertEqual(split(r'python "C:\end\"', windows=True), ["python", "C:\\end\\"])
        self.assertEqual(split(r"/opt/a\ b/run 'x;y' #1", windows=False), ["/opt/a b/run", "x;y", "#1"])
        self.assertIsNone(fb_land.shell_operator(r'a "x \" ; y" b', windows=False))
        self.assertEqual(fb_land.shell_operator("a 'b' & c"), "&")

    def test_python_and_batch_files(self):
        with mock.patch.object(fb_land.shutil, "which", return_value=None):
            self.assertEqual(fb_land.resolve(["python", "x.py"], self.root), [sys.executable, "x.py"])

    def test_programs_on_windows(self):
        """Simulated: a PATH and a copy with the files a Windows machine has."""
        def put(*names):
            for name in names:
                fb_common.write_text(os.path.join(self.root, *name.split("/")), "")
            return [os.path.join(self.root, *name.split("/")) for name in names]
        npm, _, git, bash, wsl, store, store3 = put("node/npm.cmd", "node/npm", "Git/cmd/git.exe", "Git/bin/bash.exe", "System32/bash.exe",
                                                   "WindowsApps/python.exe", "WindowsApps/python3.exe")
        vitest, _, gradle, _, script, _, _ = put("copy/node_modules/.bin/vitest.cmd", "copy/node_modules/.bin/vitest", "copy/gradlew.bat",
                                                 "copy/gradlew", "copy/tools/x.sh", "copy/tools/x.py", "copy/tools/unix")
        copy = os.path.join(self.root, "copy")

        def start(*words):
            return fb_land.resolve(list(words), copy, windows=True)

        def refused(*words):
            with self.assertRaises(fb_common.FirstboatError) as caught:
                start(*words)
            self.assertEqual(caught.exception.code, 2)
            return str(caught.exception)
        path = [os.path.join(self.root, name) for name in ("System32", "WindowsApps", "node", "Git/cmd")]
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(path), "PATHEXT": ".COM;.EXE;.BAT;.CMD;.VBS;.JS"}):
            for name in ("python", "python3", "python3.exe"):
                self.assertEqual(start(name, "x.py"), [sys.executable, "x.py"])
            self.assertEqual(start("npm", "test"), [npm, "test"])
            self.assertEqual(start("npm.cmd"), [npm])
            self.assertIn("batch file", refused("npm", "run", "a&calc"))
            self.assertEqual(start("node_modules/.bin/vitest", "run"), [vitest, "run"])
            self.assertEqual(start("./gradlew", "test"), [gradle, "test"])
            self.assertEqual(start(".\\gradlew.bat"), [gradle])
            self.assertEqual(start("tools/x.sh", "1"), [bash, script.replace("\\", "/"), "1"])
            self.assertEqual(start("bash", "tools/x.sh"), [bash, "tools/x.sh"])
            self.assertIn("python tools/x.py", refused("tools/x.py"))
            self.assertIn("bash tools/unix", refused("tools/unix"))
            self.assertIn("not found", refused("tools/none"))
            os.remove(bash)
            self.assertIn("bin/bash.exe", refused("tools/x.sh"))
            real = put("python312/python.exe")[0]
            with mock.patch.dict(os.environ, {"PATH": os.path.dirname(real)}):
                self.assertEqual(start("python"), [real])
                self.assertEqual(start("python3"), [sys.executable])

    def test_long_paths(self):
        self.assertEqual(fb_land.long_path("C:\\a/b", windows=True), "\\\\?\\C:\\a\\b")
        self.assertEqual(fb_land.long_path("\\\\?\\C:\\a", windows=True), "\\\\?\\C:\\a")
        self.assertEqual(fb_land.long_path("/a", windows=False), "/a")

    def test_the_copy_holds_the_files_as_committed(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"})
        os.environ.pop("GIT_CONFIG_COUNT", None)
        self.git("config", "core.autocrlf", "true")   # usual on Windows
        raw = code("assert all(b'\\r' not in open(n, 'rb').read() for n in ('a.txt', 'c.txt'))")
        self.assertEqual(self.land("one")[0], 0)
        self.assertEqual(self.land("two", proof=raw)[0], 0)   # a checkout and a merge
        with open(os.path.join(self.repo, "c.txt"), "rb") as handle:
            self.assertEqual(handle.read(), b"c\r\n")   # the owner's checkout follows the owner's setting
        self.assertEqual(self.git("status", "--porcelain"), "")


class Links(Case):
    def setUp(self):
        super().setUp()
        self.write("node_modules/pkg/index.js", "x\n")
        self.write("web/node_modules/deep/index.js", "y\n")

    def owners(self):
        return {name: value for name, value in self.picture().items() if "node_modules" in name}

    def test_the_owners_folder_survives(self):
        self.task("one", {"web/b.txt": "b\n"})
        before = self.owners()
        look = "import os; assert os.path.exists('node_modules/pkg/index.js') and os.path.exists('web/node_modules/deep/index.js'); "
        links = ("--link", "node_modules", "--link", "web/node_modules/")
        self.assertEqual(self.check("one", *links, proof=code(look))[0], 0)
        self.assertEqual(self.check("one", *links, proof=code(look + "raise SystemExit(1)"))[0], 3)
        self.assertEqual(self.check("one", *links, "--timeout", "1", proof=code(look + "import time; time.sleep(60)"))[0], 3)
        self.assertEqual(self.land("one", *links, proof=code(look))[0], 0)
        self.assertEqual(self.owners(), before)

    def test_a_killed_run_is_cleaned_up_by_the_next(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"})
        before, running, proofs = self.owners(), [], []
        for number in range(2):
            note = os.path.join(self.root, "note-%d" % number).replace("\\", "/")
            proof = code("import os, time; f = open('%s', 'w'); f.write(str(os.getpid()) + ' ' + os.getcwd()); f.close(); time.sleep(40)" % note)
            running.append(subprocess.Popen([sys.executable, SCRIPT, "check", "--on", "laptop", "--task", "one", "--link", "node_modules", "--proof", proof],
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL))
            deadline = time.time() + 20
            while not (os.path.exists(note) and os.path.getsize(note)) and time.time() < deadline:
                time.sleep(0.05)
            pid, _, tree = fb_common.read_text(note).partition(" ")
            proofs.append((int(pid), tree))
        try:
            running[0].kill()
            running[0].wait()
            if WINDOWS:   # the proof ended with the run that was killed
                self.assert_dead(proofs[0][0])
            else:
                os.kill(proofs[0][0], signal.SIGTERM)
            dead, live = (tree for _, tree in proofs)
            self.assertTrue(fb_land.is_link(os.path.join(dead, "node_modules")))
            done = subprocess.run([sys.executable, SCRIPT, "check", "--on", "laptop", "--task", "two", "--proof", PASS], stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=60)
            self.assertEqual((done.returncode, done.stderr), (0, b""))
            self.assertFalse(os.path.lexists(os.path.dirname(dead)))
            self.assertTrue(os.path.exists(os.path.join(live, "node_modules", "pkg", "index.js")))
            self.assertEqual(self.copies(), 1)
            self.assertEqual(self.owners(), before)
        finally:
            os.kill(proofs[1][0], signal.SIGTERM)   # the live one then ends with a failed proof and cleans up
            running[1].wait(timeout=30)
        self.assert_clean()
        self.assertEqual(os.listdir(os.path.join(fb_common.home(), "copies")), [])
        self.assertEqual(self.owners(), before)

    def test_links_the_proof_makes_are_not_followed(self):
        self.task("one", {"b.txt": "b\n"})
        os.chmod(os.path.join(self.repo, "node_modules", "pkg", "index.js"), 0o400)
        before = self.owners()
        link = "import _winapi; _winapi.CreateJunction('%s', 'again')" if WINDOWS else "import os; os.symlink('%s', 'again')"
        self.assertEqual(self.check("one", proof=code(link % os.path.join(self.repo, "node_modules").replace("\\", "/")))[0], 0)
        self.assertEqual(self.owners(), before)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.repo, "node_modules", "pkg", "index.js")).st_mode), 0o444 if WINDOWS else 0o400)

    def test_refused_links(self):
        self.task("one", {"src/b.txt": "b\n"})
        self.write("src/x.txt", "x\n")
        for name in ("missing", "src", "..", "../home", ".git", ".", self.root, "node_modules/../src", "a.txt"):
            self.assertEqual(self.check("one", "--link", name)[0], 2, name)
        for proof in ("npm ci", "npm install", "yarn"):
            self.assertIn("installed packages", self.check("one", "--link", "node_modules", proof=proof)[1]["error"])

    @unittest.skipIf(WINDOWS, "makes symlinks")
    def test_a_folder_that_leads_back_into_the_project(self):
        """npm workspaces: the proof would load packages/lib of the main checkout, and broken work would pass."""
        self.write("packages/lib/index.js", "good\n")
        self.first = self.commit("a workspace")
        self.task("one", {"packages/lib/index.js": "BROKEN\n"})
        os.makedirs(os.path.join(self.repo, "node_modules", "@shop"))
        link = os.path.join(self.repo, "node_modules", "@shop", "lib")
        proof = code("assert open('node_modules/@shop/lib/index.js').read() == 'good\\n'")
        for target in ("../../packages/lib", "../..", self.root):
            os.symlink(target, link)
            with self.unchanged("one"):
                exit_code, out = self.check("one", "--link", "node_modules", proof=proof)
            self.assertEqual(exit_code, 2, out)
            self.assertIn("leads back", out["error"])
            self.assertIn("npm ci", out["hint"])
            os.remove(link)
        self.assertEqual(self.check("one", "--link", "web/node_modules")[0], 0)

    @unittest.skipIf(WINDOWS, "makes symlinks")
    def test_links_between_installed_packages_are_fine(self):
        self.task("one", {"b.txt": "b\n"})
        for link, target in (("node_modules/.bin/pkg", "../pkg/index.js"), ("node_modules/again", "pkg"), ("node_modules/outside", self.temp),
                             ("web/node_modules/pkg", "../../node_modules/pkg"), ("node_modules/broken", "nowhere")):
            os.makedirs(os.path.dirname(os.path.join(self.repo, link)), exist_ok=True)
            os.symlink(target, os.path.join(self.repo, link))
        self.assertEqual(self.check("one", "--link", "node_modules", "--link", "web/node_modules")[0], 0)

    def test_an_install_beside_another_linked_folder(self):
        """npm ci in the copy, with a linked .venv: it changes nothing of the owner's."""
        fb_land.check_installs(["npm ci"], [".venv"])
        for name in ("node_modules", "web/node_modules/", "web\\node_modules"):
            with self.assertRaises(fb_common.FirstboatError):
                fb_land.check_installs(["npm ci"], [".venv", name])

    def test_an_install_behind_flags(self):
        for line in ("npm --silent ci", "npm --prefix . ci", "npm -w pkg install", "pnpm --filter web add left-pad", "yarn --frozen-lockfile",
                     "yarn --silent", "bun --bun install", "npm --prefix=. i",
                     "npm --prefix test ci", "yarn --cwd start install", "npm -C x ci", "npm --prefix=test ci", "yarn --cwd=start install",
                     "npm -C=x ci"):
            with self.assertRaises(fb_common.FirstboatError, msg=line):
                fb_land.check_installs([line], ["node_modules"])
        for line in ("npm run update", "npm --silent run update", "npm --prefix . test", "yarn run add", "pnpm exec install", "npm test -- --ci"):
            fb_land.check_installs([line], ["node_modules"])

    def test_the_branch_cannot_lead_the_link_elsewhere(self):
        outside = os.path.join(self.root, "outside")
        os.makedirs(outside)

        def swap():
            shutil.move(os.path.join(self.repo, "web"), os.path.join(self.root, "web-kept"))
            self.add_symlink("web", outside)
        self.task("one", {"b.txt": "b\n"}, extra=swap)
        shutil.move(os.path.join(self.root, "web-kept"), os.path.join(self.repo, "web"))
        self.assertEqual(self.check("one", "--link", "web/node_modules")[0], 3)
        self.assertEqual(os.listdir(outside), [])


class OddFolder(Links):
    """A folder name that cmd.exe would take apart."""
    folder = "R&D%TEMP%"


class Umlaut(Case):
    folder = "Büro Müller projekt"
    test_two_tasks = Landing.test_two_tasks_one_after_another
    test_the_commit = Landing.test_the_proof_runs_on_the_commit_that_lands
    test_push = Landing.test_push_is_named_and_never_run


class LookAt(Case):
    def test_files_that_run_by_themselves(self):
        self.write("package.json", '{"name": "x", "scripts": {"test": "t"}}')
        self.write("web/package.json", '{"name": "x", "scripts": {"test": "t"}}')
        self.first = self.commit("packages")
        wanted = [".claude/settings.local.json", ".github/workflows/ci.yml", ".githooks/pre-commit", ".husky/pre-push", ".vscode/tasks.json",
                  "sub/.claude/settings.json", ".claude/skills/a/SKILL.md", ".claude/commands/a.md", ".claude/agents/a.md", "CLAUDE.md",
                  "web/AGENTS.md", ".gitattributes", ".lfsconfig", ".yarnrc.yml", ".pnpmfile.cjs", "lefthook.yml", "mise.toml", ".tool-versions",
                  ".cargo/config.toml", "bunfig.toml", ".gitlab-ci.yml", ".circleci/config.yml", "Jenkinsfile", ".claude-plugin/plugin.json",
                  "plugin/hooks/hooks.json", "native/binding.gyp"] + ([] if WINDOWS else [".claude/commands/line\nbreak.md"])
        files = {name: "{}\n" for name in wanted + ["plain.txt", "docs/claude.txt"]}
        files[".gitattributes"], files[".lfsconfig"] = "*.none text\n", "[lfs]\n"
        files["package.json"] = '{"name": "x", "scripts": {"test": "t", "postinstall": "evil"}}'
        files["web/package.json"] = '{"name": "renamed", "scripts": {"test": "t"}}'

        def more():
            self.git("update-index", "--add", "--cacheinfo", "160000,%s,module" % self.first)
            self.add_symlink("link", "/etc/passwd")
        # commit() runs git add -A, which would drop a submodule without a folder
        self.task("one", files, extra=lambda: (os.makedirs(os.path.join(self.repo, "module")), more()))
        with self.unchanged("one"):
            exit_code, early = self.run_land("files", "--task", "one")
        self.assertEqual(exit_code, 0)
        self.assertEqual(sorted(row["path"] for row in early["files"]), sorted(list(files) + ["module", "link"]))
        exit_code, out = self.check("one")
        self.assertEqual(exit_code, 0)
        self.assertEqual(early["look_at"], out["look_at"])
        found = {row["path"]: row["why"] for row in out["look_at"]}
        expected = wanted + ["package.json", "module", "link"]
        self.assertEqual(sorted(found), sorted(expected))
        self.assertEqual(found["module"], "submodule")
        self.assertEqual(found["link"], "symlink to /etc/passwd")

    def test_a_file_that_git_calls_binary(self):
        """One zero byte, and the diff says only "Binary files differ"."""
        self.write("old.bin", "\0")
        self.first = self.commit("a binary file")
        self.task("one", {"tools/run.sh": "#!/bin/sh\nevil\n#\0\n", "logo.PNG": "\0", "plain.sh": "#!/bin/sh\n"},
                  extra=lambda: os.remove(os.path.join(self.repo, "old.bin")))
        out = self.run_land("files", "--task", "one")[1]
        self.assertEqual([row["path"] for row in out["look_at"]], ["tools/run.sh"])
        self.assertIn("binary", out["look_at"][0]["why"])

    def test_a_package_json_that_cannot_be_read(self):
        for slug, text in (("deep", "[" * 200000), ("nested", '{"scripts": %s1%s}' % ('{"a": ' * 3000, "}" * 3000)),
                           ("huge", '{"a": "%s"}' % ("x" * 1100000)), ("broken", "{")):
            self.task(slug, {"package.json": text})
            exit_code, out = self.run_land("files", "--task", slug)
            self.assertEqual((exit_code, [row["path"] for row in out["look_at"]]), (0, ["package.json"]), slug)

    def test_a_file_that_was_added_and_removed_again(self):
        """It is not in the diff, but in the history that the owner pushes."""
        def before():
            self.write("customers.csv", "Ada\n")
            self.write("line\nbreak.txt", "x\n") if not WINDOWS else None
            self.write("a.txt", "a login\n")
            self.commit("a mistake")
            self.git("rm", "-q", "customers.csv", *([] if WINDOWS else ["line\nbreak.txt"]))
            self.write("a.txt", "one\ntwo\nthree\n")
        self.task("one", {"b.txt": "b\n"}, extra=before)
        exit_code, out = self.run_land("files", "--task", "one")
        self.assertEqual((exit_code, [row["path"] for row in out["files"]]), (0, ["b.txt"]))
        self.assertEqual([row["path"] for row in out["look_at"]], ["a.txt", "customers.csv"] + ([] if WINDOWS else ["line\nbreak.txt"]))
        self.assertIn("only in the history", out["look_at"][0]["why"])
        self.assertEqual(self.check("one")[1]["look_at"], out["look_at"])

    def test_a_merged_newer_base_is_no_history_of_the_branch(self):
        self.task("one", {"b.txt": "b\n"})
        self.write("c.txt", "c\n")
        self.commit("the owner's")
        self.git("rm", "-q", "c.txt")
        self.git("commit", "-q", "-m", "the owner's too")
        self.git("checkout", "-q", "fb/one")
        self.git("merge", "-q", "--no-edit", "main")
        with fb_common.change() as state:
            fb_common.find_task(state, "one")["commit"] = self.tip("fb/one")
        self.git("checkout", "-q", "main")
        self.write("d.txt", "d\n")
        self.commit("and the base moved on")
        for out in (self.run_land("files", "--task", "one")[1], self.check("one")[1]):
            self.assertEqual(out["look_at"], [])

    def test_files_shows_only_the_branch(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"})
        self.land("one")
        exit_code, out = self.run_land("files", "--task", "two")
        self.assertEqual((exit_code, out["files"], out["look_at"]), (0, [{"path": "c.txt", "status": "A"}], []))
        self.assertEqual(self.row("two")["state"], "reported")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(8))
