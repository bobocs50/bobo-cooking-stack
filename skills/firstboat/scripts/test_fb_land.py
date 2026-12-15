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

SCRIPT = os.path.join(HERE, "fb_land.py")
PASS = 'python -c "print(1)"'
WINDOWS = os.name == "nt"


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
                                     "[merge]\n\tff = only\n[core]\n\tautocrlf = false\n[gpg]\n\tprogram = no-such-gpg\n")
        env = {"FIRSTBOAT_HOME": os.path.join(self.root, "home"), "FAKE_BOAT_DIR": os.path.join(self.root, "fake"),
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
        done = subprocess.run([sys.executable, SCRIPT] + list(args), stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                              encoding="utf-8", cwd=self.root)
        self.assertEqual(done.stderr, "")
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 1, done.stdout)
        self.assert_clean()
        return done.returncode, json.loads(lines[0])

    def check(self, slug, *more, proof=PASS):
        return self.run_land("check", "--task", slug, "--proof", proof, *more)

    def land(self, slug, *more, proof=PASS, words="yes, land it"):
        return self.run_land("land", "--task", slug, "--proof", proof, "--words", words, *more)

    def assert_clean(self):
        """No temporary worktree is left, in git's list or on the disk."""
        self.assertEqual(os.listdir(self.temp), [])
        self.assertNotIn("fb-land-", self.git("worktree", "list", "--porcelain").replace(self.root, ""))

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

    def test_other_worktrees_stay(self):
        gone = os.path.join(self.root, "on-a-stick")
        self.git("worktree", "add", "-q", "--detach", gone)
        os.rename(gone, gone + "-away")   # git worktree prune would forget this one
        self.task("one", {"b.txt": "b\n"})
        self.assertEqual(self.check("one")[0], 0)
        self.assertIn("on-a-stick", self.git("worktree", "list", "--porcelain"))


class Umlaut(Landing):
    folder = "Büro Müller projekt"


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
        proof = code("import sys; [print('line', n) for n in range(100)]; print('TOKEN=abcdefghijkl'); sys.exit(7)")
        for run in (self.check, self.land):
            with self.unchanged("one"):
                out = self.refused("one", run("one", proof=proof))
            self.assertEqual(out["proof"][-1]["exit"], 7)
            self.assertEqual(len(out["output"].splitlines()), 40)
            self.assertIn("line 99", out["output"])
            self.assertNotIn("abcdefghijkl", json.dumps(out))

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
            self.refused("one", self.run_land("land", "--task", "one", "--proof", PASS), 2)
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
                fb_land.land("one", [PASS], [], 30, "yes")
        self.assertEqual(caught.exception.code, fb_common.LOCK_BUSY)
        self.assert_clean()

    def test_two_lands_at_once(self):
        self.task("one", {"b.txt": "b\n"})
        self.task("two", {"c.txt": "c\n"})
        slow = code("import time; time.sleep(1)")
        running = [subprocess.Popen([sys.executable, SCRIPT, "land", "--task", slug, "--proof", slow, "--words", "yes"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) for slug in ("one", "two")]
        outs = [json.loads(process.communicate(timeout=60)[0].decode("ascii")) for process in running]
        self.assertEqual(sorted(process.returncode for process in running), [0, 3], outs)
        winner = next(out for out in outs if out["ok"])
        self.assertEqual(self.tip(), winner["commit"])
        self.assertIn("run land again", next(out for out in outs if not out["ok"])["error"])
        self.assert_clean()


class Proof(Case):
    def child_proof(self, own_session):
        """A proof that starts a child, notes the child's pid, and then waits for a minute."""
        self.note = os.path.join(self.root, "pid.txt").replace("\\", "/")
        more = ", start_new_session=True" if own_session else ""
        return code("import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']%s); "
                    "f = open('%s', 'w'); f.write(str(p.pid)); f.close(); time.sleep(60)" % (more, self.note))

    def assert_child_dead(self):
        pid = int(fb_common.read_text(self.note))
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

    @unittest.skipIf(WINDOWS, "Windows cannot send SIGTERM or Ctrl-C to one process from here")
    def test_stopped_by_hand(self):
        self.task("one", {"b.txt": "b\n"})
        for number in (signal.SIGINT, signal.SIGTERM):
            with self.unchanged("one"):
                process = subprocess.Popen([sys.executable, SCRIPT, "land", "--task", "one", "--words", "yes", "--proof", self.child_proof(False)],
                                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
                deadline = time.time() + 20
                while not (os.path.exists(self.note) and os.path.getsize(self.note)) and time.time() < deadline:
                    time.sleep(0.05)
                process.send_signal(number)
                out = json.loads(process.communicate(timeout=30)[0].decode("ascii"))
            self.assertEqual((process.returncode, out["ok"]), (3, False))
            self.assert_child_dead()
            self.assert_clean()
            os.remove(self.note)

    def test_no_login_in_the_environment_and_no_stdin(self):
        self.task("one", {"b.txt": "b\n"})
        more = {"MY_TOKEN": "x1", "my_secret_x": "x2", "DB_PASSWORD": "x3", "OPENAI_API_KEY": "x4", "AWS_CREDENTIAL_FILE": "x5",
                "DATABASE_URL": "postgres://me:hunter22@db/x", "HARMLESS": "here"}
        proof = code("import os, sys; print(sorted(n for n in os.environ if n.upper() in %s), repr(sys.stdin.read())); sys.exit(1)"
                     % sorted(name.upper() for name in more))
        with mock.patch.dict(os.environ, more):
            self.assertEqual(self.check("one", proof=proof)[1]["output"], "['HARMLESS'] ''")

    def test_files_the_proof_wrote_do_not_matter(self):
        tip = self.task("one", {"b.txt": "b\n"})
        proof = code("import os; open('a.txt', 'w').close(); os.makedirs('build/deep'); open('build/deep/x', 'w').close(); "
                     "os.chmod('build/deep/x', 0o400); os.chmod('build/deep', 0o500)")
        self.assertEqual(self.land("one", proof=proof)[0], 0)
        self.assertEqual(self.tip(), tip)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "build")))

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
        with mock.patch.object(fb_land.shutil, "which", return_value="C:\\node\\npm.CMD"):
            self.assertEqual(fb_land.resolve(["npm", "test"], self.root), ["C:\\node\\npm.CMD", "test"])
            with self.assertRaises(fb_common.FirstboatError):
                fb_land.resolve(["npm", "run", "a&calc"], self.root)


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

    def test_links_the_proof_makes_are_not_followed(self):
        self.task("one", {"b.txt": "b\n"})
        os.chmod(os.path.join(self.repo, "node_modules", "pkg", "index.js"), 0o400)
        before = self.owners()
        proof = code("import os; os.symlink('%s', 'again')" % os.path.join(self.repo, "node_modules").replace("\\", "/"))
        if WINDOWS:
            self.skipTest("a symlink needs a right that a Windows user may not have")
        self.assertEqual(self.check("one", proof=proof)[0], 0)
        self.assertEqual(self.owners(), before)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.repo, "node_modules", "pkg", "index.js")).st_mode), 0o400)

    def test_refused_links(self):
        self.task("one", {"src/b.txt": "b\n"})
        self.write("src/x.txt", "x\n")
        for name in ("missing", "src", "..", "../home", ".git", ".", self.root, "node_modules/../src", "a.txt"):
            self.assertEqual(self.check("one", "--link", name)[0], 2, name)
        for proof in ("npm ci", "npm install", "yarn"):
            self.assertIn("installed packages", self.check("one", "--link", "node_modules", proof=proof)[1]["error"])

    @unittest.skipIf(WINDOWS, "a symlink needs a right that a Windows user may not have")
    def test_the_branch_cannot_lead_the_link_elsewhere(self):
        outside = os.path.join(self.root, "outside")
        os.makedirs(outside)

        def swap():
            shutil.move(os.path.join(self.repo, "web"), os.path.join(self.root, "web-kept"))
            os.symlink(outside, os.path.join(self.repo, "web"))
        self.task("one", {"b.txt": "b\n"}, extra=swap)
        shutil.move(os.path.join(self.root, "web-kept"), os.path.join(self.repo, "web"))
        self.assertEqual(self.check("one", "--link", "web/node_modules")[0], 3)
        self.assertEqual(os.listdir(outside), [])


class LookAt(Case):
    def test_files_that_run_by_themselves(self):
        self.write("package.json", '{"name": "x", "scripts": {"test": "t"}}')
        self.write("web/package.json", '{"name": "x", "scripts": {"test": "t"}}')
        self.first = self.commit("packages")
        wanted = [".claude/settings.local.json", ".github/workflows/ci.yml", ".githooks/pre-commit", ".husky/pre-push", ".vscode/tasks.json",
                  "sub/.claude/settings.json"]
        files = {name: "{}\n" for name in wanted + ["plain.txt", ".claude/notes.md"]}
        files["package.json"] = '{"name": "x", "scripts": {"test": "t", "postinstall": "evil"}}'
        files["web/package.json"] = '{"name": "renamed", "scripts": {"test": "t"}}'

        def more():
            self.git("update-index", "--add", "--cacheinfo", "160000,%s,module" % self.first)
            if not WINDOWS:
                os.symlink("/etc/passwd", os.path.join(self.repo, "link"))
        # commit() runs git add -A, which would drop a submodule without a folder
        self.task("one", files, extra=lambda: (os.makedirs(os.path.join(self.repo, "module")), more()))
        exit_code, out = self.check("one")
        self.assertEqual(exit_code, 0)
        found = {row["path"]: row["why"] for row in out["look_at"]}
        expected = wanted + ["package.json", "module"] + ([] if WINDOWS else ["link"])
        self.assertEqual(sorted(found), sorted(expected))
        self.assertEqual(found["module"], "submodule")
        if not WINDOWS:
            self.assertEqual(found["link"], "symlink to /etc/passwd")


if __name__ == "__main__":
    unittest.main()
