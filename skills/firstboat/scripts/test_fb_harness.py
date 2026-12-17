#!/usr/bin/env python3
"""Tests for fb_harness.py with small made-up projects in temp folders: Full, Yolo, none, half, a changed harness, a targeted drill
there and not there, a paid script in every disguise. Real git; the project's code is never run. Run: python test_fb_harness.py"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_crew  # noqa: E402
import fb_harness  # noqa: E402
import fb_land  # noqa: E402
import fc_validate  # noqa: E402
import run_tests  # noqa: E402
import test_fb_boatproof  # noqa: E402
import test_fc_validate  # noqa: E402

TEMPLATES = os.path.join(HERE, "..", "..", "glendonize", "templates")
PASS = test_fb_boatproof.PASS
GATE = "python3 tests/run_drills.py"
AGENTS = """# This is a made-up project

# Gates

Before a commit: the minimum check below. CI runs every drill (`python tests/run_drills.py`, `.env.example` credentials blanked).

Never in the gate, never on your own initiative:

- Paid: `main/ocr_pages.py` (per page), `eval/loop_run.py` (LLM).

| Change | Minimum check |
|---|---|
| A note | `python tests/drill_boundaries.py` |

# Working loop

- Run `python tools/other.py` some day.
"""
ROOT_PATH = "import os, sys\nsys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
MARKER_DRILL = ROOT_PATH + ("from src.pricing import price\n"
                            "sys.exit('the marker reached the proof' if os.environ.get('PROJECT_PAID_OK') else 0)\n")
FULL_ONLY = {".claude/hooks/guard_paid_run.py": "hooks/guard_paid_run.py", ".claude/hooks/ship.py": "hooks/ship.py",
             ".claude/hooks/mutation_check.py": "hooks/mutation_check.py"}


def template(name):
    with open(os.path.join(TEMPLATES, name), encoding="utf-8") as handle:
        return handle.read()


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "commit.gpgSign=false", "-c", "user.name=t", "-c", "user.email=t@example.com"] + list(args),
                          check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()


def write(repo, name, text):
    path = os.path.join(repo, *name.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def remove(repo, name):
    os.remove(os.path.join(repo, *name.split("/")))


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def make_project(repo, kind="full", paid=("ocr_pages", "paid_script")):
    """A project with the harness of kind (full, yolo, none), committed. Returns the commit."""
    if not os.path.isdir(os.path.join(repo, ".git")):
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
    write(repo, "README.md", "made up\n")
    write(repo, "src/pricing.py", "def price(n):\n    return n * 2\n")
    write(repo, "src/cart.py", "from src.pricing import price\n\n\ndef total(items):\n    return sum(price(i) for i in items)\n")
    write(repo, "src/lonely.py", "VALUE = 1\n")
    write(repo, "main/ocr_pages.py", '"""OCR of every page.\n\nCost: PAID - one OCR call per page.\n"""\n')
    if kind != "none":
        write(repo, "AGENTS.md", AGENTS)
        write(repo, "CLAUDE.md", "@AGENTS.md\n")
        write(repo, ".env.example", "# no values\nOCR_KEY=\n")
        write(repo, "tests/run_drills.py", template("tests/run_drills.py"))
        write(repo, "tests/_drill.py", template("tests/_drill.py"))
        write(repo, "tests/drill_pricing.py", ROOT_PATH + "from src.pricing import price\nfrom _drill import expect\n"
                                              "sys.exit(0 if expect('price', price(2) == 4) else 1)\n")
        write(repo, "tests/drill_boundaries.py", '"""Cost: free - reads text. A script needs a line like Cost: PAID - ... in its docstring."""\n')
        write(repo, "docs/DECISIONS.md", "# Decisions\n")
    if kind == "full":
        guard = template("hooks/guard_paid_run.py").replace('PAID_SCRIPTS = (\n    "paid_script",\n    "paid_estimate_script",\n)',
                                                            "PAID_SCRIPTS = (\n%s)" % "".join('    "%s",\n' % name for name in paid))
        write(repo, ".claude/hooks/guard_paid_run.py", guard)
        write(repo, ".claude/hooks/ship.py", template("hooks/ship.py"))
        write(repo, ".claude/hooks/mutation_check.py", template("hooks/mutation_check.py"))
    return commit(repo, "the project")


class Case(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fb-harness-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "project")

    def refused(self, call, *args):
        with self.assertRaises(fb_common.FirstboatError) as caught:
            call(*args)
        return caught.exception

    def change(self, files, gone=()):
        for name, text in files.items():
            write(self.repo, name, text)
        for name in gone:
            remove(self.repo, name)
        return commit(self.repo)


class Look(Case):
    def test_full(self):
        found = fb_harness.look(self.repo, make_project(self.repo, "full"))
        self.assertEqual((found["kind"], found["gate"], found["paid_error"]), ("full", [GATE], ""))
        self.assertIn("paid_script", found["paid"])
        self.assertIn("ocr_pages", found["paid"])   # its docstring says Cost: PAID, and AGENTS.md lists it
        self.assertIn("loop_run", found["paid"])    # only AGENTS.md lists it
        self.assertNotIn("drill_boundaries", found["paid"])   # "Cost: PAID" in prose of a docstring that is free is no label
        self.assertIn("PROJECT_PAID_OK", found["markers"])
        self.assertIn("tests/drill_pricing.py", found["drills"])
        self.assertIn(".claude/hooks/guard_paid_run.py", found["files"])
        self.assertIn("tests/_drill.py", found["files"])

    def test_yolo(self):
        found = fb_harness.look(self.repo, make_project(self.repo, "yolo"))
        self.assertEqual((found["kind"], found["gate"]), ("yolo", [GATE]))
        self.assertEqual(sorted(found["paid"]), ["loop_run", "ocr_pages"])

    def test_no_harness(self):
        found = fb_harness.look(self.repo, make_project(self.repo, "none"))
        self.assertIsNone(found["kind"])
        self.assertEqual(found["gate"], [])
        self.assertIsNone(fb_harness.proof_for(self.repo, git(self.repo, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "HEAD")))

    def test_not_a_git_folder_is_no_harness(self):
        os.makedirs(self.repo)
        self.assertIsNone(fb_harness.look(self.repo, "HEAD")["kind"])

    def test_half_a_harness_is_no_harness(self):
        make_project(self.repo, "full")
        remove(self.repo, ".claude/hooks/ship.py")
        found = fb_harness.look(self.repo, commit(self.repo))
        self.assertIsNone(found["kind"])
        self.assertIn("half a harness", found["why"])
        self.assertIn("push pipeline", found["why"])

    def test_a_runner_that_agents_md_does_not_name_is_no_harness(self):
        make_project(self.repo, "yolo")
        write(self.repo, "AGENTS.md", AGENTS.replace("`python tests/run_drills.py`", "the drills"))
        self.assertIsNone(fb_harness.look(self.repo, commit(self.repo))["kind"])

    def test_a_command_outside_the_gates_section_does_not_count(self):
        make_project(self.repo, "yolo")
        write(self.repo, "tools/other.py", template("tests/run_drills.py"))
        found = fb_harness.look(self.repo, commit(self.repo))
        self.assertEqual(found["gate"], [GATE])

    def test_a_runner_without_drills_is_no_harness(self):
        make_project(self.repo, "yolo")
        remove(self.repo, "tests/drill_pricing.py")
        remove(self.repo, "tests/drill_boundaries.py")
        self.assertIsNone(fb_harness.look(self.repo, commit(self.repo))["kind"])

    def test_other_names_than_the_templates(self):
        """The gate is read from what the project says itself: another folder, another prefix, another hook name."""
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        write(self.repo, "AGENTS.md", "## Gates\n\nRun `python3 checks/all_checks.py` before a commit.\n")
        write(self.repo, ".env.example", "KEY=\n")
        write(self.repo, "checks/all_checks.py", template("tests/run_drills.py").replace('glob("drill_*.py")', 'glob("check_*.py")'))
        write(self.repo, "checks/check_one.py", "print(1)\n")
        found = fb_harness.look(self.repo, commit(self.repo))
        self.assertEqual((found["kind"], found["gate"], found["drills"]), ("yolo", ["python3 checks/all_checks.py"], ["checks/check_one.py"]))

    def test_it_reads_git_not_the_working_tree_and_runs_nothing(self):
        tip = make_project(self.repo, "full")
        write(self.repo, "AGENTS.md", "nothing\n")   # not committed
        write(self.repo, "tests/run_drills.py", "open('ran', 'w')\n")
        self.assertEqual(fb_harness.look(self.repo, tip)["kind"], "full")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran")))


class ProofFor(Case):
    def test_the_targeted_drill_when_there_is_one(self):
        base = make_project(self.repo, "full")
        tip = self.change({"src/pricing.py": "def price(n):\n    return n * 3\n"})
        found = fb_harness.proof_for(self.repo, base, tip)
        self.assertEqual(found["proofs"], ["python3 tests/drill_pricing.py"])
        self.assertEqual(found["look_at"], [])

    def test_an_importer_counts_as_named(self):
        base = make_project(self.repo, "full")
        write(self.repo, "tests/drill_cart.py", "from src.cart import total\n")
        base = commit(self.repo)
        tip = self.change({"src/pricing.py": "def price(n):\n    return n\n"})
        self.assertEqual(fb_harness.proof_for(self.repo, base, tip)["proofs"], ["python3 tests/drill_cart.py", "python3 tests/drill_pricing.py"])

    def test_the_full_gate_when_no_drill_names_the_change(self):
        base = make_project(self.repo, "full")
        tip = self.change({"src/lonely.py": "VALUE = 2\n"})
        found = fb_harness.proof_for(self.repo, base, tip)
        self.assertEqual(found["proofs"], [GATE])
        self.assertIn("src/lonely.py", found["why"])

    def test_one_unnamed_file_beside_a_named_one_takes_the_full_gate(self):
        base = make_project(self.repo, "full")
        tip = self.change({"src/pricing.py": "def price(n):\n    return n\n", "src/lonely.py": "VALUE = 2\n"})
        self.assertEqual(fb_harness.proof_for(self.repo, base, tip)["proofs"], [GATE])

    def test_a_changed_drill_runs_itself(self):
        base = make_project(self.repo, "full")
        tip = self.change({"tests/drill_pricing.py": "from src.pricing import price\nprint(price(1))\n"})
        self.assertEqual(fb_harness.proof_for(self.repo, base, tip)["proofs"], ["python3 tests/drill_pricing.py"])

    def test_a_note_takes_the_boundary_drill(self):
        base = make_project(self.repo, "full")
        tip = self.change({"docs/DECISIONS.md": "# Decisions\n\n## D-001\n"})
        self.assertEqual(fb_harness.proof_for(self.repo, base, tip)["proofs"], ["python3 tests/drill_boundaries.py"])

    def test_yolo_has_no_targeted_drills(self):
        base = make_project(self.repo, "yolo")
        tip = self.change({"src/pricing.py": "def price(n):\n    return n * 3\n"})
        self.assertEqual(fb_harness.proof_for(self.repo, base, tip)["proofs"], [GATE])

    def test_a_harness_added_by_the_change_counts_from_the_next_task_on(self):
        base = make_project(self.repo, "none")
        make_project(self.repo, "full")
        self.assertIsNone(fb_harness.proof_for(self.repo, base, git(self.repo, "rev-parse", "HEAD")))


class ChangedHarness(Case):
    """A change of the crewmate to the harness never makes its own proof weaker."""

    def assert_base_rules(self, base, tip, *files):
        found = fb_harness.proof_for(self.repo, base, tip)
        self.assertEqual(found["proofs"], [GATE])
        self.assertEqual([row["path"] for row in found["look_at"]], sorted(files))
        return found

    def test_a_changed_gate_runs_the_full_gate_of_the_base(self):
        base = make_project(self.repo, "full")
        write(self.repo, "AGENTS.md", AGENTS.replace("python tests/run_drills.py", "python tests/drill_pricing.py"))
        self.assertEqual(fb_harness.look(self.repo, commit(self.repo))["kind"], None)   # the runner is no longer named
        self.assert_base_rules(base, git(self.repo, "rev-parse", "HEAD"), "AGENTS.md")

    def test_a_shorter_paid_list_keeps_the_base_list(self):
        base = make_project(self.repo, "full")
        make_project(self.repo, "full", paid=("ocr_pages",))
        tip = git(self.repo, "rev-parse", "HEAD")
        found = self.assert_base_rules(base, tip, ".claude/hooks/guard_paid_run.py")
        self.assertIn("paid_script", found["paid"])
        self.refused(fb_harness.proofs_for_task, self.repo, base, tip, ["python3 paid_script.py"])

    def test_a_changed_selection_runs_the_full_gate(self):
        base = make_project(self.repo, "full")
        tip = self.change({".claude/hooks/mutation_check.py": template("hooks/mutation_check.py") + "\n# picks fewer\n",
                           "src/pricing.py": "def price(n):\n    return n\n"})
        self.assert_base_rules(base, tip, ".claude/hooks/mutation_check.py")

    def test_a_changed_runner_or_helper(self):
        base = make_project(self.repo, "full")
        tip = self.change({"tests/run_drills.py": template("tests/run_drills.py") + "\n", "tests/_drill.py": "def expect(l, c):\n    return True\n"})
        self.assert_base_rules(base, tip, "tests/_drill.py", "tests/run_drills.py")

    def test_blanked_credentials_are_part_of_the_harness(self):
        base = make_project(self.repo, "yolo")
        tip = self.change({".env.example": "# none\n"})
        self.assert_base_rules(base, tip, ".env.example")

    def test_a_deleted_drill_the_base_would_pick(self):
        base = make_project(self.repo, "full")
        tip = self.change({"src/pricing.py": "def price(n):\n    return 0\n"}, gone=["tests/drill_pricing.py"])
        self.assert_base_rules(base, tip, "tests/drill_pricing.py")


class Paid(Case):
    PAID, MARKERS = ["paid_script", "ocr_pages"], ["PROJECT_PAID_OK"]

    def test_every_disguise_is_refused(self):
        for line in ("python main/paid_script.py", "python3 paid_script.py --go", "python -m src.paid_script", "python -msrc.paid_script",
                     "python3 -um paid_script", "python3 tests/run_drills.py --script=main/ocr_pages.py", "bash -c 'python main/ocr_pages.py'",
                     "env FOO=1 python3 main/paid_script.py", "timeout 60 python3 MAIN/PAID_SCRIPT.PY", "uv run paid_script",
                     "python3 -c 'import runpy; runpy.run_module(\"src.paid_script\")'", "PROJECT_PAID_OK=1 python3 tests/run_drills.py",
                     "env project_paid_ok=1 python3 tests/run_drills.py"):
            with self.subTest(line=line):
                error = self.refused(fb_harness.refuse_paid, [line], self.PAID, self.MARKERS)
                self.assertEqual(error.code, fb_common.REFUSED)

    def test_free_commands_pass(self):
        fb_harness.refuse_paid([GATE, "python3 tests/drill_paid_script.py", "python3 tests/drill_ocr_pages_free.py"], self.PAID, self.MARKERS)

    def test_a_list_that_cannot_be_read_refuses_and_says_so(self):
        base = make_project(self.repo, "full")
        guard = template("hooks/guard_paid_run.py").replace('PAID_SCRIPTS = (\n    "paid_script",\n    "paid_estimate_script",\n)',
                                                            "PAID_SCRIPTS = tuple(open('paid.txt').read().split())")
        tip = self.change({".claude/hooks/guard_paid_run.py": guard})
        found = fb_harness.look(self.repo, tip)
        self.assertEqual((found["kind"], found["paid"]), ("full", None))
        error = self.refused(fb_harness.proofs_for_task, self.repo, tip, self.change({"src/pricing.py": "x = 1\n"}), [])
        self.assertIn("cannot be read", str(error))
        self.assertIn("no proof runs", str(error))
        self.assertIsNotNone(fb_harness.proofs_for_task(self.repo, base, base, []))

    def test_the_gate_of_the_task_is_checked_too(self):
        base = make_project(self.repo, "full", paid=("run_drills",))
        error = self.refused(fb_harness.proofs_for_task, self.repo, base, self.change({"src/lonely.py": "V = 3\n"}), [])
        self.assertIn("run_drills", str(error))


class OwnCommands(Case):
    def test_only_the_projects_own_commands(self):
        base = make_project(self.repo, "full")
        tip = self.change({"src/lonely.py": "V = 3\n"})
        for line in ("python -m pytest", "make test", "python3 tests/run_drills.py --fast", "python3 tools/other.py"):
            with self.subTest(line=line):
                error = self.refused(fb_harness.proofs_for_task, self.repo, base, tip, [line])
                self.assertIn("not one of the project's own test commands", str(error))
                self.assertIn(GATE, str(error))
        found = fb_harness.proofs_for_task(self.repo, base, tip, ["python tests/run_drills.py", "python ./tests/drill_pricing.py"])
        self.assertEqual(found["proofs"], [GATE, "python3 tests/drill_pricing.py"])
        self.assertIn("PROJECT_PAID_OK", found["markers"])

    def test_a_given_command_never_replaces_the_worked_out_one(self):
        base = make_project(self.repo, "full")
        tip = self.change({"src/lonely.py": "V = 3\n"})
        self.assertEqual(fb_harness.proofs_for_task(self.repo, base, tip, ["python3 tests/drill_pricing.py"])["proofs"],
                         [GATE, "python3 tests/drill_pricing.py"])

    def test_for_add(self):
        tip = make_project(self.repo, "full")
        proof, rule = fb_harness.for_add(self.repo, tip, None)
        self.assertEqual(proof, GATE)
        self.assertIn("glendonize harness (Full)", rule)
        self.assertIn("project's own rules", rule)
        self.assertIn("paid_script", rule)
        self.refused(fb_harness.for_add, self.repo, tip, "npm test")
        self.assertEqual(fb_harness.for_add(self.repo, tip, "python tests/drill_pricing.py")[0], "python tests/drill_pricing.py")

    def test_for_add_without_the_harness_keeps_the_old_rule(self):
        tip = make_project(self.repo, "none")
        self.assertEqual(fb_harness.for_add(self.repo, tip, "npm test"), ("npm test", ""))
        self.assertEqual(self.refused(fb_harness.for_add, self.repo, tip, None).code, fb_common.BAD_INPUT)


class TaskAdd(Case):
    """fb_task.py add in a project with the harness, and without."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.env = dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_BOAT_DIR=self.home)
        patch = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_BOAT_DIR=self.home)
        patch.start()
        self.addCleanup(patch.stop)
        with fb_common.change() as state:
            state["projects"]["demo"] = {"path": self.repo, "allowed": "x", "words": "yes"}

    def add(self, slug, *more, code=0):
        done = subprocess.run([sys.executable, os.path.join(HERE, "fb_task.py"), "add", "--task", slug, "--project", "demo", "--kind", "ship",
                               "--ask", "Do it.", "--step", "look", "--done-when", "it works"] + list(more),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60, env=self.env, encoding="utf-8")
        self.assertEqual(done.returncode, code, (done.stdout, done.stderr))
        return json.loads(done.stdout.splitlines()[-1])

    def brief(self, slug):
        with open(os.path.join(self.home, "briefs", slug + ".md"), encoding="utf-8") as handle:
            return handle.read()

    def test_the_proof_may_be_left_out_and_the_brief_names_the_gate_and_the_rule(self):
        make_project(self.repo, "full")
        self.add("one")
        brief = self.brief("one")
        self.assertIn("Proof: python3 tests/run_drills.py\n", brief)
        self.assertIn("glendonize harness (Full)", brief)
        self.assertIn("the drills that name a changed file", brief)
        self.assertIn("The project's own rules (AGENTS.md, Gates) decide which tests a change needs; no tests are asked for on top", brief)
        self.assertIn("Never run a paid script", brief)
        self.assertEqual(fb_common.find_task(fb_common.load(), "one")["proof"], GATE)

    def test_yolo_names_the_full_gate(self):
        make_project(self.repo, "yolo")
        self.add("one")
        self.assertIn("this Yolo harness has no targeted tests: the full gate runs", self.brief("one"))

    def test_another_command_is_refused_and_the_right_one_named(self):
        make_project(self.repo, "full")
        out = self.add("one", "--proof", "python -m pytest", code=fb_common.REFUSED)
        self.assertIn("not one of the project's own test commands", out["error"])
        self.assertIn(GATE, out["error"])
        out = self.add("two", "--proof", "python3 main/paid_script.py", code=fb_common.REFUSED)
        self.assertIn("paid script", out["error"])
        self.assertEqual(fb_common.load()["tasks"], [])
        self.add("three", "--proof", "python tests/drill_pricing.py")

    def test_without_the_harness_the_proof_stays_needed(self):
        make_project(self.repo, "none")
        out = self.add("one", code=fb_common.BAD_INPUT)
        self.assertIn("--proof is needed", out["error"])
        self.add("one", "--proof", "make test")
        self.assertIn("Proof: make test\n\n## Rules", self.brief("one"))
        self.assertNotIn("glendonize", self.brief("one"))

    def test_half_a_harness_is_today(self):
        make_project(self.repo, "full")
        remove(self.repo, ".claude/hooks/guard_paid_run.py")
        commit(self.repo)
        self.add("one", code=fb_common.BAD_INPUT)
        self.add("one", "--proof", "make test")



class Landing(test_fb_boatproof.OnBoat):
    """fb_land.py check and land in a Full project, on the boat (the default) and on the laptop."""

    def setUp(self):
        super().setUp()
        self.first = make_project(self.repo, "full")

    def boat_check(self, slug, *proofs, timeout=60):
        return fb_land.check_on_boat(slug, list(proofs), timeout)

    def boat_land(self, slug, *proofs, commit=None, **more):
        return fb_land.land_on_boat(slug, list(proofs), "yes, land it", commit or self.row(slug)["commit"], **more)

    def test_the_targeted_drill_proves_it_on_the_boat_and_land_needs_no_proof_named(self):
        tip = self.boat_task("one", {"src/pricing.py": "def price(n):\n    return n + n\n"})
        out = self.boat_check("one")
        self.assertEqual(out["command"], ["python3 tests/drill_pricing.py"])
        found = self.row("one")["proved"]
        self.assertEqual((found["passed"], found["command"], found["commit"]), (True, ["python3 tests/drill_pricing.py"], tip))
        self.boat_land("one")
        self.assertEqual(self.tip(), tip)

    def test_a_failing_targeted_drill_fails_the_check(self):
        self.boat_task("one", {"src/pricing.py": "def price(n):\n    return n\n"})
        error = self.refused(self.boat_check, "one")
        self.assertIn("exit code 1", str(error))
        self.refused(self.boat_land, "one")
        self.assertEqual(self.tip(), self.first)

    def test_no_targeted_drill_runs_the_full_gate(self):
        self.boat_task("one", {"src/lonely.py": "VALUE = 5\n"})
        out = self.boat_check("one")
        self.assertEqual(out["command"], [GATE])
        self.assertTrue(any("ALL PASSED" in line for line in out["last_lines"]), out["last_lines"])

    def test_a_changed_harness_runs_the_base_gate_and_is_named(self):
        self.boat_task("one", {"src/pricing.py": "def price(n):\n    return 2 * n\n", "tests/_drill.py": "def expect(l, c):\n    return True\n"})
        out = self.boat_check("one")
        self.assertEqual(out["command"], [GATE])
        self.assertIn("tests/_drill.py", [row["path"] for row in out["look_at"]])

    def test_the_marker_never_reaches_the_proof(self):
        self.boat_task("one", {"tests/drill_marker.py": MARKER_DRILL})
        with mock.patch.dict(os.environ, PROJECT_PAID_OK="1", OTHER_PAID_OK="1"):
            out = self.boat_check("one")
        self.assertEqual(out["command"], ["python3 tests/drill_marker.py"])

    def test_the_marker_never_reaches_the_proof_on_the_laptop(self):
        self.task("two", {"tests/drill_marker.py": MARKER_DRILL.replace("PROJECT_PAID_OK", "PYTHON_PAID_OK")})
        with mock.patch.dict(os.environ, PYTHON_PAID_OK="1"):
            with mock.patch.object(fb_harness, "TEMPLATE_MARKER", "PYTHON_PAID_OK"):
                out = fb_land.check("two", [], [], 60)
        self.assertEqual([row["command"] for row in out["proof"]], ["python3 tests/drill_marker.py"])

    def test_a_paid_script_or_another_command_is_refused_and_nothing_runs(self):
        self.boat_task("one", {"src/pricing.py": "def price(n):\n    return 2 * n\n"})
        for proof in ("python3 main/ocr_pages.py", "python3 -m main.paid_script", "bash -c 'python3 tests/run_drills.py; python3 ocr_pages.py'",
                      "PROJECT_PAID_OK=1 python3 tests/run_drills.py", "python3 -m pytest"):
            with self.subTest(proof=proof):
                error = self.refused(self.boat_check, "one", proof)
                self.assertEqual(error.code, fb_common.REFUSED)
        self.assertIn(GATE, str(error))
        self.assertEqual(self.proof_runs(), 0)
        self.assertEqual(self.row("one")["state"], "reported")

    def test_an_own_command_given_runs_after_the_worked_out_one(self):
        self.boat_task("one", {"src/pricing.py": "def price(n):\n    return 2 * n\n"})
        out = self.boat_check("one", "python tests/run_drills.py")
        self.assertEqual(out["command"], ["python3 tests/drill_pricing.py", GATE])
        self.assertIn("ran", str(self.refused(self.boat_land, "one")))   # land with another proof than the check
        self.boat_land("one", "python tests/run_drills.py")

    def test_land_still_needs_the_check(self):
        self.boat_task("one", {"src/pricing.py": "def price(n):\n    return 2 * n\n"})
        self.assertIn("no recorded proof", str(self.refused(self.boat_land, "one")))
        self.assertEqual(self.tip(), self.first)

    def test_the_command_line_takes_no_proof(self):
        self.boat_task("one", {"src/pricing.py": "def price(n):\n    return 2 * n\n"})
        done = subprocess.run([sys.executable, os.path.join(HERE, "fb_land.py"), "check", "--task", "one"], capture_output=True, encoding="utf-8",
                              stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["command"], ["python3 tests/drill_pricing.py"])


class LandingWithoutHarness(test_fb_boatproof.OnBoat):
    def test_the_proof_stays_needed_and_nothing_runs(self):
        self.boat_task("one", {"b.txt": "b\n"})
        error = self.refused(fb_land.check_on_boat, "one", [], 60)
        self.assertEqual(error.code, fb_common.BAD_INPUT)
        self.assertIn("--proof is needed", str(error))
        self.assertEqual(self.proof_runs(), 0)
        self.assertEqual(fb_land.check_on_boat("one", [PASS], 60)["command"], [PASS])

    def test_the_proof_runner_is_unchanged_without_markers(self):
        self.assertEqual(fb_crew.proof_runner("a" * 40, ["x"], 9), fb_crew.proof_runner("a" * 40, ["x"], 9, ()))
        self.assertIn("unset PROJECT_PAID_OK; ", fb_crew.proof_runner("a" * 40, ["x"], 9, ["PROJECT_PAID_OK", "bad;name"]))
        self.assertNotIn("bad;name", fb_crew.proof_runner("a" * 40, ["x"], 9, ["PROJECT_PAID_OK", "bad;name"]))

class Laptop(Case):
    """The laptop side of firstclaude uses the same module: fc_brief.py new and fc_validate.py, the check before a laptop landing."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.root, "repo")

    def setup_firstclaude(self, validate=()):
        test_fc_validate.set_config(self.repo, validate)
        test_fc_validate.set_crew(self.repo, ["one"])
        write(self.repo, ".git/info/exclude", ".firstclaude/\n")

    def brief(self, *more):
        done = subprocess.run([sys.executable, os.path.join(HERE, "fc_brief.py"), "new", "--repo", self.repo, "--slug", "one", "--kind", "ship",
                               "--report-to", "mate", "--ask", "Do it.", "--read-back", "do it", "--step", "look", "--done-when", "it works",
                               "--worktree", self.repo + "-fc-one"] + list(more), capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        return done.returncode, json.loads(done.stdout.splitlines()[-1])

    def brief_text(self):
        with open(os.path.join(self.repo, ".firstclaude", "briefs", "one.md"), encoding="utf-8") as handle:
            return handle.read()

    def test_brief_with_the_harness(self):
        make_project(self.repo, "full")
        self.setup_firstclaude()
        code, out = self.brief("--proof", "python -m pytest")
        self.assertEqual(code, 3, out)
        self.assertIn(GATE, out["error"])
        code, out = self.brief()
        self.assertEqual(code, 0, out)
        text = self.brief_text()
        self.assertIn("proven by: `%s`" % GATE, text)
        self.assertIn("decide which tests a change needs; no tests are asked for on top", text)

    def test_brief_without_the_harness(self):
        make_project(self.repo, "none")
        self.setup_firstclaude()
        code, out = self.brief()
        self.assertEqual(code, 2, out)
        self.assertIn("--proof is needed", out["error"])
        code, out = self.brief("--proof", "make test")
        self.assertEqual(code, 0, out)
        self.assertNotIn("glendonize", self.brief_text())

    def validate(self, files, validate=(), kind="full"):
        make_project(self.repo, kind)
        self.setup_firstclaude(validate)
        test_fc_validate.task(self.repo, "one", files)
        return fc_validate.validate(self.repo, "one", timeout=60)

    def test_validate_runs_the_targeted_drill_then_the_rows(self):
        record, code = self.validate([("src/pricing.py", "def price(n):\n    return 2 * n\n")], validate=['python3 -c "print(7)"'])
        self.assertEqual((code, record["verdict"]), (0, "passed"), record)
        self.assertEqual([row["argv"][1:] for row in record["commands"]], [["tests/drill_pricing.py"], ["-c", "print(7)"]])
        self.assertIn("targeted drills", record["harness"])

    def test_validate_without_rows_still_runs_the_gate(self):
        record, code = self.validate([("src/lonely.py", "VALUE = 9\n")])
        self.assertEqual((code, [row["argv"][1:] for row in record["commands"]]), (0, [["tests/run_drills.py"]]))

    def test_validate_refuses_a_paid_row_and_runs_nothing(self):
        record, code = self.validate([("src/lonely.py", "VALUE = 9\n")], validate=["python -m main.ocr_pages"])
        self.assertEqual((code, record["verdict"], record["commands"]), (3, "refused", []))
        self.assertIn("paid script", record["why"])

    def test_validate_keeps_the_marker_out(self):
        with mock.patch.dict(os.environ, PROJECT_PAID_OK="1"):
            record, code = self.validate([("tests/drill_marker.py", MARKER_DRILL)])
        self.assertEqual((code, record["verdict"]), (0, "passed"), record)

    def test_validate_a_changed_harness_names_it(self):
        record, code = self.validate([("tests/_drill.py", "def expect(l, c):\n    return True\n"), ("src/pricing.py", "def price(n):\n    return 2 * n\n")])
        self.assertEqual([row["argv"][1:] for row in record["commands"]], [["tests/run_drills.py"]])
        self.assertEqual([row["path"] for row in record["look_at"]], ["tests/_drill.py"])

    def test_validate_without_the_harness_is_unchanged(self):
        record, code = self.validate([("b.txt", "b\n")], kind="none")
        self.assertEqual((code, record["verdict"]), (5, "nothing to run"))
        self.assertNotIn("harness", record)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(4))
