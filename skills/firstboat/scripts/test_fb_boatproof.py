#!/usr/bin/env python3
"""Tests for the proof on the task's own boat (fb_land.py check/land, default --on boat), with real git and the fake boat.
Run: python test_fb_boatproof.py"""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_boat  # noqa: E402
import fb_common  # noqa: E402
import fb_crew  # noqa: E402
import fb_fake_boat  # noqa: E402
import fb_land  # noqa: E402
import run_tests  # noqa: E402
import test_fb_land as base  # noqa: E402

PASS = 'python3 -c "print(1)"'
FAIL = 'python3 -c "import sys; print(sys.version_info[0]); sys.exit(3)"'
TOUCH = 'python3 -c "open(\'a.txt\', \'a\').write(\'x\')"'


class OnBoat(base.Case):
    """The laptop of test_fb_land and one fake boat per task, holding a clone of the project with the task's branch."""

    def setUp(self):
        if not fb_fake_boat.bash():
            self.skipTest("the fake boat needs bash to run commands (on Windows: Git's)")
        super().setUp()
        self.fake = os.path.join(self.root, "fake")
        template = os.path.join(self.root, "template")
        os.makedirs(os.path.join(template, ".claude"))
        self.write_plain(os.path.join(template, ".claude", ".credentials.json"), "{}")
        os.makedirs(self.fake, exist_ok=True)
        self.write_plain(os.path.join(self.fake, "snapshots.json"), json.dumps({"firstboat": template}))
        os.environ["FIRSTBOAT_PAUSE"] = "0"
        self.addCleanup(os.environ.pop, "FIRSTBOAT_PAUSE", None)
        with fb_common.change() as state:
            state["settings"].update(boat=base.FAKE, limit=1000.0)
        self.addCleanup(self.end_boats)
        patch = mock.patch.object(fb_crew, "PROOF_POLL", 0.1)
        patch.start()
        self.addCleanup(patch.stop)

    def write_plain(self, path, text):
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def end_boats(self):
        try:
            with open(os.path.join(self.fake, "boats.json"), encoding="utf-8") as handle:
                boxes = json.load(handle)
        except FileNotFoundError:
            return
        for ident in boxes:
            if not ident.startswith("deleted-"):
                subprocess.run([sys.executable, base.FAKE, "delete", ident, "--yes", "--json"], stdout=subprocess.DEVNULL)

    def assert_clean(self):
        """The fake boats keep their tmux sockets in the temp folder; no copy of the laptop's worktree may be left."""
        self.assertEqual([name for name in os.listdir(self.temp) if name.startswith("fb-land-")], [])
        self.assertEqual(self.copies(), 0)

    # ------------------------------------------------ helpers

    def boat_task(self, slug, files, **more):
        """The task as in test_fb_land, but its boat is a real fake boat that holds the fetched work."""
        tip = self.task(slug, files, **more)
        with fb_common.change() as state:
            state["boats"] = []
            task = fb_common.find_task(state, slug)
            task.update(state="waiting", boat=None)
        row = fb_boat.start_boat(slug, fb_boat.Client())
        folder = os.path.join(self.fake, "boxes", row["id"], "home", "work", "shop")
        os.makedirs(os.path.dirname(folder))
        subprocess.run(["git", "clone", "-q", self.repo, folder], check=True, stdin=subprocess.DEVNULL)
        subprocess.run(["git", "-C", folder, "checkout", "-q", "fb/" + slug], check=True, stdin=subprocess.DEVNULL)
        with fb_common.change() as state:
            boat = fb_common.find_boat(state, row["name"])
            boat["work"] = {"dir": "/home/user/work/shop", "base": "main", "base_commit": self.first, "branch": "fb/" + slug,
                            "fetched_head": tip, "fetched_report": None, "fetched_at": 1}
            task = fb_common.find_task(state, slug)
            task.update(state="reported", boat=row["name"], commit=tip)
        self.folder = folder
        return tip

    def boat_check(self, slug, *proofs, timeout=60):
        return fb_land.check_on_boat(slug, list(proofs or [PASS]), timeout)

    def boat_land(self, slug, *proofs, commit=None, **more):
        commit = commit or self.row(slug)["commit"]
        return fb_land.land_on_boat(slug, list(proofs or [PASS]), "yes, land it", commit, **more)

    def refused(self, call, *args, **more):
        with self.assertRaises(fb_common.FirstboatError) as caught:
            call(*args, **more)
        return caught.exception

    def calls(self):
        with open(os.path.join(self.fake, "calls.jsonl"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def proof_runs(self):
        """How many proof folders the boats ever got: the runner writes into <home>/firstboat/proofs/."""
        return sum(len(os.listdir(os.path.join(self.fake, "boxes", name, "home", "firstboat", "proofs")))
                   for name in os.listdir(os.path.join(self.fake, "boxes")) if os.path.isdir(
                       os.path.join(self.fake, "boxes", name, "home", "firstboat", "proofs")))

    def base_moves(self):
        """The owner commits on main: the base moves on past what the task holds."""
        self.write("moved.txt", "moved\n")
        return self.commit("the base moves")

    def merge_on_boat(self, slug):
        """What fb_crew.py base and a fetch do: the task's branch gets the newest base, and the project knows the new commit."""
        self.git("checkout", "-q", "fb/" + slug)
        self.git("merge", "-q", "--no-edit", "main")
        tip = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        subprocess.run(["git", "-C", self.folder, "pull", "-q", "--no-rebase", "--no-edit", self.repo, "fb/" + slug], check=True,
                       stdin=subprocess.DEVNULL, capture_output=True)
        with fb_common.change() as state:
            fb_common.find_task(state, slug)["commit"] = tip
        return tip


class Check(OnBoat):
    def test_check_on_a_stopped_boat_resumes_proves_and_stops_it_again(self):
        self.boat_task("one", {"b.txt": "b\n"})
        fb_boat.stop_boat("boat-1")
        out = self.boat_check("one")
        boat = fb_common.load()["boats"][0]
        self.assertEqual((out["passed"], out["stopped"], boat["state"], len(boat["runs"])), (True, True, "stopped", 2))
        self.assertIs(boat["work"]["clean_at_stop"], True)
        error = self.refused(self.boat_check, "one", FAIL)
        boat = fb_common.load()["boats"][0]
        self.assertEqual((error.extra["stopped"], boat["state"], len(boat["runs"])), (True, "stopped", 3))
        self.assertIn("exit code 3", error.extra["why"])

    def test_check_on_a_stopped_boat_says_a_refused_resume(self):
        self.boat_task("one", {"b.txt": "b\n"})
        fb_boat.stop_boat("boat-1")
        for setting, code in (("max", fb_boat.MAX_REACHED), ("limit", fb_common.LIMIT_REACHED)):
            with fb_common.change() as state:
                before = state["settings"][setting]
                state["settings"][setting] = 0
            self.assertEqual(self.refused(self.boat_check, "one").code, code)
            with fb_common.change() as state:
                state["settings"][setting] = before
        self.assertEqual((fb_common.load()["boats"][0]["state"], self.proof_runs()), ("stopped", 0))

    def test_check_without_a_verdict_leaves_the_woken_boat_running(self):
        self.boat_task("one", {"b.txt": "b\n"})
        fb_boat.stop_boat("boat-1")
        with mock.patch.object(fb_crew, "prove_in_clean_copy", side_effect=fb_common.FirstboatError(fb_common.UNREACHABLE, "no answer")):
            self.refused(self.boat_check, "one")
        self.assertEqual(fb_common.load()["boats"][0]["state"], "running")

    def test_check_proves_on_the_boat_and_records_it(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        with mock.patch.object(fb_land, "run_proof", side_effect=AssertionError("ran on the laptop")), \
                mock.patch.object(fb_land, "worktree", side_effect=AssertionError("a copy on the laptop")):
            out = self.boat_check("one", 'python3 -c "import os; print(os.getcwd())"')
        task = self.row("one")
        self.assertEqual(task["state"], "checked")
        found = task["proved"]
        self.assertEqual((found["commit"], found["base_commit"], found["on"], found["passed"], found["exit"]), (tip, self.first, "boat", True, 0))
        self.assertEqual(found["command"], ['python3 -c "import os; print(os.getcwd())"'])
        self.assertRegex(found["time"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertIn("/proofs/", found["last_lines"][-1])      # it ran in a clean copy on the boat, not in the work folder
        self.assertIn("copy", found["last_lines"][-1])
        self.assertEqual((out["state"], out["commit"], out["tip"], out["git_changed"]), ("checked", tip, tip, []))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.tip())   # nothing moved here
        self.assertEqual(subprocess.run(["git", "-C", self.folder, "status", "--porcelain"], capture_output=True, encoding="utf-8").stdout, "")

    def test_the_proof_runs_on_the_fetched_commit_not_on_what_the_boat_has_now(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        with open(os.path.join(self.folder, "b.txt"), "w") as handle:    # the crewmate keeps working in the work folder
            handle.write("changed after the fetch\n")
        subprocess.run(["git", "-C", self.folder, "-c", "commit.gpgSign=false", "commit", "-qam", "later"], check=True, stdin=subprocess.DEVNULL)
        self.boat_check("one", 'python3 -c "print(open(\'b.txt\').read())"')
        self.assertEqual(self.row("one")["proved"]["commit"], tip)
        self.assertIn("b", self.row("one")["proved"]["last_lines"][-1])
        self.assertNotIn("changed", self.row("one")["proved"]["last_lines"][-1])

    def test_the_base_moved_before_check(self):
        self.boat_task("one", {"b.txt": "b\n"})
        newest = self.base_moves()
        with self.unchanged("one"):
            error = self.refused(self.boat_check, "one")
        self.assertEqual(error.code, fb_common.REFUSED)
        self.assertIn("does not contain the newest main", str(error))
        self.assertIn("fb_crew.py base --task one", error.extra["hint"])
        self.assertEqual(error.extra["base_commit"], newest)
        self.assertEqual(self.proof_runs(), 0)    # nothing ran on the boat either
        # after the merge on the boat, check runs again and passes
        self.merge_on_boat("one")
        self.assertEqual(self.boat_check("one")["state"], "checked")

    def test_a_failed_proof(self):
        self.boat_task("one", {"b.txt": "b\n"})
        error = self.refused(self.boat_check, "one", FAIL)
        self.assertEqual(error.code, fb_common.REFUSED)
        self.assertIn("exit code 3", str(error))
        task = self.row("one")
        self.assertEqual((task["state"], task["proved"]["passed"], task["proved"]["exit"]), ("reported", False, 3))
        self.assertEqual(task["proved"]["last_lines"][-1], "3")
        error = self.refused(self.boat_land, "one", FAIL)
        self.assertIn("no recorded proof", str(error))
        self.assertEqual(self.tip(), self.first)

    def test_a_proof_that_ran_longer_than_allowed_fails(self):
        self.boat_task("one", {"b.txt": "b\n"})
        error = self.refused(self.boat_check, "one", 'python3 -c "import time; time.sleep(30)"', timeout=1)
        self.assertIn("longer than 1 s", str(error))
        self.assertFalse(self.row("one")["proved"]["passed"])

    def test_a_proof_that_changes_committed_files_fails(self):
        self.boat_task("one", {"b.txt": "b\n"})
        error = self.refused(self.boat_check, "one", TOUCH)
        self.assertIn("changed committed files", str(error))
        self.assertEqual(error.extra["changed"], ["a.txt"])
        self.assertEqual((self.row("one")["state"], self.row("one")["proved"]["passed"]), ("reported", False))
        self.assertEqual(self.refused(self.boat_land, "one", TOUCH).code, fb_common.REFUSED)

    def test_new_files_may_stay_but_are_named(self):
        self.boat_task("one", {"b.txt": "b\n"})
        out = self.boat_check("one", 'python3 -c "open(\'new.txt\', \'w\').write(\'x\')"')
        self.assertEqual(out["left_behind"], ["new.txt"])

    def test_a_proof_that_commits_fails(self):
        self.boat_task("one", {"b.txt": "b\n"})
        error = self.refused(self.boat_check, "one", "git -c commit.gpgSign=false -c user.name=x -c user.email=x@example.invalid commit -q --allow-empty -m sneaky")
        self.assertIn("another commit", str(error))

    def test_the_first_failing_proof_stops_the_rest(self):
        self.boat_task("one", {"b.txt": "b\n"})
        error = self.refused(self.boat_check, "one", FAIL, PASS)
        self.assertEqual(error.extra["proof"], [{"command": FAIL, "exit": 3}])

    def test_no_answer_is_no_verdict(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.write_plain(os.path.join(self.fake, "faults.json"), json.dumps([{"on": "exec", "kind": "cut", "times": 1}]))
        error = self.refused(self.boat_check, "one")      # the start does not get through
        self.assertEqual(error.code, fb_common.UNREACHABLE)
        self.assertNotIn("proved", self.row("one"))
        self.assertEqual(self.row("one")["state"], "reported")
        # the boat answers the start, then goes quiet while the proof runs
        client, real, seen = fb_boat.Client(), fb_boat.Client.exec, []

        def quiet(ident, command, timeout=60):
            seen.append(command)
            if len(seen) > 1:
                raise fb_boat.Unreachable("connection lost")
            return real(client, ident, command, timeout)
        client.exec = quiet
        error = self.refused(fb_land.check_on_boat, "one", ['python3 -c "import time; time.sleep(5)"'], 60, client=client, poll=0.01)
        self.assertEqual(error.code, fb_common.UNREACHABLE)
        self.assertIn("no verdict", str(error))
        self.assertNotIn("proved", self.row("one"))
        self.assertEqual(self.row("one")["state"], "reported")
        self.assertEqual(self.refused(self.boat_land, "one").code, fb_common.REFUSED)
        self.assertEqual(self.tip(), self.first)

    def test_a_proof_that_vanishes_is_no_verdict(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.assertEqual(self.refused(self.boat_check, "one", "kill -9 $PPID", timeout=20).code, fb_common.REFUSED)   # an answer: it failed
        self.boat_task("two", {"c.txt": "c\n"})
        runner = fb_crew.proof_runner
        with mock.patch.object(fb_crew, "proof_runner", lambda *args: "#!/bin/bash\ncd \"$(dirname \"$0\")\"; echo $$ > pid; exit 0\n"):
            error = self.refused(self.boat_check, "two")
        self.assertEqual((error.code, runner is fb_crew.proof_runner), (fb_common.UNREACHABLE, True))
        self.assertNotIn("proved", self.row("two"))

    def test_a_long_proof_runs_in_the_background_and_is_polled(self):
        self.boat_task("one", {"b.txt": "b\n"})
        out = self.boat_check("one", 'python3 -c "import time; time.sleep(2); print(\'done\')"')
        self.assertEqual(out["proof"][0]["exit"], 0)
        execs = [row for row in self.calls() if "exec" in row[:1]]
        stamps = [int(row[row.index("--timeout") + 1]) for row in execs]
        self.assertLessEqual(max(stamps), 60)        # no call waits for the proof: it runs in the background
        self.assertGreater(len(execs), 4)             # the proof took several looks
        self.assertEqual(self.row("one")["proved"]["last_lines"][-1], "done")

    def test_secrets_in_the_output_are_hidden(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one", 'python3 -c "print(\'ghp_\' + \'a1B2c3D4\' * 4)"')
        self.assertEqual(self.row("one")["proved"]["last_lines"][-1], "[hidden]")

    def test_the_guard_for_commits_taken_off_the_base_stays(self):
        self.write("password.txt", "hunter\n")
        self.first = self.commit("add the passwrod")
        self.boat_task("one", {"b.txt": "b\n"})
        self.git("reset", "-q", "--hard", "HEAD~1")
        error = self.refused(self.boat_check, "one")
        self.assertEqual(len(error.extra["would_return"]), 1)
        self.assertEqual(self.proof_runs(), 0)

    def test_look_at_stays(self):
        self.boat_task("one", {"b.txt": "b\n", ".github/workflows/x.yml": "on: push\n"})
        out = self.boat_check("one")
        self.assertEqual([row["path"] for row in out["look_at"]], [".github/workflows/x.yml"])


class LookRace(unittest.TestCase):
    """The shell text that looks at a proof, run against a prepared folder, with the runner ending exactly between two looks."""

    def run_look(self, hook, pid_text):
        bash = fb_fake_boat.bash()
        if not bash:
            self.skipTest("needs bash (on Windows: Git's)")
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("out.log", "output line\n"), ("changed.txt", ""), ("left.txt", "")):
                with open(os.path.join(folder, name), "w", newline="\n") as handle:
                    handle.write(text)
            if pid_text is not None:
                with open(os.path.join(folder, "pid"), "w", newline="\n") as handle:
                    handle.write(pid_text)
            marker = os.path.join(folder, "marker")
            text = hook.format(dir=folder, marker=marker) + fb_crew.proof_look(folder, 50)
            done = subprocess.run([bash, "-c", text], capture_output=True, encoding="utf-8", timeout=60)
            return done.stdout

    # the runner writes `result` before it exits: the hook writes it at the moment that `kill -0` says the pid is gone
    KILL = ("kill() {{ if [ ! -e {marker} ]; then : > {marker}; printf 'setup 0\\nexit 0\\nhead abc\\n' > {dir}/result; return 1; fi; "
            "builtin kill \"$@\"; }}; ")
    # the pid file appears just after the first look said it is not there: a live pid (this shell's own)
    PIDFILE = ("[() {{ if builtin [ \"$2\" = -f ] && builtin [ \"$3\" = pid ] && builtin [ ! -e {marker} ]; then : > {marker}; echo $$ > {dir}/pid; return 0; fi; "
               "builtin [ \"$@\"; }}; ")

    def test_a_pid_that_ends_with_its_result_is_done_and_prints_the_result(self):
        out = self.run_look(self.KILL, "999999\n")
        self.assertEqual(out.split("\n", 1)[0], "DONE", out)
        self.assertIn("head abc", out)
        self.assertEqual(len(out.split("\n---\n")), 4, out)

    def test_a_pid_file_that_appears_late_is_not_nopid(self):
        out = self.run_look(self.PIDFILE, None)
        self.assertEqual(out.split("\n", 1)[0], "RUNNING", out)

    def test_a_dead_pid_and_no_result_is_final(self):
        out = self.run_look("", "999999\n")
        self.assertEqual(out.split("\n", 1)[0], "DEAD", out)
        self.assertEqual(len(out.split("\n---\n")), 2, out)

    def test_no_pid_and_no_result_is_nopid(self):
        out = self.run_look("", None)
        self.assertEqual(out.split("\n", 1)[0], "NOPID", out)

    def test_a_result_that_is_there_is_done_with_all_parts(self):
        out = self.run_look("printf 'setup 0\\nexit 0\\nhead abc\\n' > {dir}/result; ", "999999\\n")
        self.assertEqual(out.split("\n", 1)[0], "DONE", out)
        self.assertEqual(len(out.split("\n---\n")), 4, out)


class Land(OnBoat):
    def test_land_moves_to_the_proven_commit_and_runs_nothing_here(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        with mock.patch.object(fb_land, "run_proof", side_effect=AssertionError("ran on the laptop")), \
                mock.patch.object(fb_land, "worktree", side_effect=AssertionError("a copy on the laptop")), \
                mock.patch.object(fb_land, "merge", side_effect=AssertionError("merged on the laptop")):
            out = self.boat_land("one")
        self.assertEqual((out["state"], out["commit"], out["on"]), ("landed", tip, "boat"))
        self.assertEqual(self.tip(), tip)
        self.assertEqual(self.row("one")["state"], "landed")
        self.assertEqual(self.git("rev-parse", "HEAD"), tip)

    def test_the_command_line_default_is_the_boat(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        exit_code, out = self.run_land("check", "--task", "one", "--proof", PASS, "--on", "boat")
        self.assertEqual((exit_code, out["on"]), (0, "boat"), out)
        exit_code, out = self.run_land("land", "--task", "one", "--commit", tip, "--proof", PASS, "--words", "yes", "--on", "boat")
        self.assertEqual((exit_code, out["state"]), (0, "landed"), out)
        self.assertEqual(self.tip(), tip)

    def test_land_without_a_check_refuses(self):
        self.boat_task("one", {"b.txt": "b\n"})
        with self.unchanged("one"):
            error = self.refused(self.boat_land, "one")
        self.assertIn("no recorded proof", str(error))
        self.assertIn("fb_land.py check", error.extra["hint"])

    def test_another_command_than_the_proven_one(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        with self.unchanged("one"):
            error = self.refused(self.boat_land, "one", 'python3 -c "print(2)"')
        self.assertIn("not", str(error))
        self.assertIn(PASS, str(error))

    def test_the_base_moved_between_check_and_land(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        newest = self.base_moves()
        before = self.picture()
        error = self.refused(self.boat_land, "one")
        self.assertEqual(error.code, fb_common.REFUSED)
        self.assertIn("moved since the proof", str(error))
        self.assertIn("fb_crew.py base --task one", error.extra["hint"])
        self.assertEqual((self.tip(), self.picture()), (newest, before))
        self.assertEqual(self.row("one")["state"], "checked")

    def test_the_base_moved_while_land_took_the_lock(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        real = fb_land.land_lock

        def late(project):
            self.base_moves()
            return real(project)
        with mock.patch.object(fb_land, "land_lock", late):
            error = self.refused(self.boat_land, "one")
        self.assertIn("moved while the proof ran", str(error))
        self.assertEqual(self.row("one")["state"], "checked")

    def test_landing_another_commit_than_the_proven_one(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        other = self.new_work("one")             # work was fetched after the check
        self.assertNotEqual(tip, other)
        with self.unchanged("one"):
            error = self.refused(self.boat_land, "one", commit=tip)            # the owner's yes was for the old one
            self.assertIn("the owner's yes is for", str(error))
            error = self.refused(self.boat_land, "one", commit=other)          # the yes is for the new one, no proof is
            self.assertIn("no recorded proof", str(error))
            self.assertIn(tip, str(error))
        self.assertEqual(self.tip(), self.first)

    def test_a_crewmate_commit_after_the_proof(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        # the crewmate commits on the boat; the next fetch brings it and sets the checked task back to working
        later = self.new_work("one")
        with fb_common.change() as state:
            fb_task_state = fb_common.find_task(state, "one")
            fb_task_state["state"] = "working"
        for commit in (tip, later):
            error = self.refused(self.boat_land, "one", commit=commit)
            self.assertEqual(error.code, fb_common.REFUSED)
        self.assertEqual(self.tip(), self.first)
        self.assertEqual(self.row("one")["state"], "working")

    def test_a_commit_that_was_never_fetched_does_not_count(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        subprocess.run(["git", "-C", self.folder, "-c", "commit.gpgSign=false", "commit", "-q", "--allow-empty", "-m", "after the proof"], check=True, stdin=subprocess.DEVNULL)
        self.boat_land("one")
        self.assertEqual(self.tip(), tip)          # exactly the proven commit, whatever the boat holds now

    def test_the_guards_of_the_main_checkout_stay(self):
        self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        self.write("a.txt", "dirty\n")
        with self.unchanged("one"):
            error = self.refused(self.boat_land, "one")
        self.assertIn("changed files", str(error))
        self.git("checkout", "--", "a.txt")
        self.git("checkout", "-q", "-b", "side")
        error = self.refused(self.boat_land, "one")
        self.assertIn("not on main", str(error))

    def test_words_and_the_yes_stay_as_they_were(self):
        tip = self.boat_task("one", {"b.txt": "b\n"})
        self.boat_check("one")
        exit_code, out = self.run_land("land", "--task", "one", "--commit", tip, "--proof", PASS, "--words", " ", "--on", "boat")
        self.assertEqual(exit_code, 2, out)
        exit_code, out = self.run_land("land", "--task", "one", "--commit", "zz", "--proof", PASS, "--words", "yes", "--on", "boat")
        self.assertEqual(exit_code, 2, out)


class OnLaptop(OnBoat):
    def test_on_laptop_runs_here_as_it_did(self):
        tip = self.task("one", {"b.txt": "b\n"})
        marker = os.path.join(self.root, "marker")
        proof = base.code("open(%r, 'w').write('laptop')" % marker).replace("'" + marker + "'", "'%s'" % marker.replace("\\", "/"))
        exit_code, out = self.run_land("check", "--task", "one", "--proof", proof, "--on", "laptop")
        self.assertEqual((exit_code, out.get("on")), (0, None), out)
        self.assertTrue(os.path.exists(marker))
        self.assertEqual(out["tip"], tip)
        exit_code, out = self.run_land("land", "--task", "one", "--commit", tip, "--proof", PASS, "--words", "yes", "--on", "laptop")
        self.assertEqual((exit_code, out["state"]), (0, "landed"), out)

    def test_a_link_belongs_to_the_laptop_only(self):
        self.boat_task("one", {"b.txt": "b\n"})
        exit_code, out = self.run_land("check", "--task", "one", "--proof", PASS, "--link", "node_modules", "--on", "boat")
        self.assertEqual(exit_code, 2, out)
        self.assertIn("--on laptop", out["error"])

    def test_the_default_does_not_run_on_the_laptop(self):
        self.boat_task("one", {"b.txt": "b\n"})
        proof = 'python3 -c "import os; print(os.getcwd())"'
        done = subprocess.run([sys.executable, base.SCRIPT, "check", "--task", "one", "--proof", proof], capture_output=True, encoding="utf-8",
                              stdin=subprocess.DEVNULL, timeout=60)
        out = json.loads(done.stdout)
        self.assertEqual((done.returncode, out["on"]), (0, "boat"), out)
        self.assertIn("/boxes/", out["last_lines"][-1])      # the fake boat's own folder, not the laptop's temporary worktree
        self.assertIn("/proofs/", out["last_lines"][-1])


class Share(OnBoat):
    def test_the_shared_function_stands_alone(self):
        """What a later change shares: prove_in_clean_copy needs a boat, a folder, a commit, commands; it keeps no state."""
        tip = self.boat_task("one", {"b.txt": "b\n"})
        boat = fb_common.task_boat(fb_common.load(), "one")
        before = json.dumps(fb_common.load(), sort_keys=True)
        result = fb_crew.prove_in_clean_copy(fb_boat.Client(), boat, "/home/user/work/shop", tip, [PASS], 30, 0.05)
        self.assertEqual((result["passed"], result["exit"], result["commit"], result["last_lines"][-1]), (True, 0, tip, "1"))
        self.assertEqual(json.dumps(fb_common.load(), sort_keys=True), before)
        error = self.refused(fb_crew.prove_in_clean_copy, fb_boat.Client(), boat, "/home/user/work/shop", "1" * 40, [PASS], 30, 0.05)
        self.assertEqual(error.code, fb_common.REFUSED)    # a commit the boat does not have: no verdict


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(6))
