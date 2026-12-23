#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

test_fc_secondmate.py - registry, seed, launch, liveness and retire. Run: python test_fc_secondmate.py

From tests/fm-secondmate-safety.test.sh, tests/fm-secondmate-lifecycle-e2e.test.sh and tests/fm-secondmate-liveness.test.sh.
A case keeps its name; the one flow of the lifecycle test is test_lifecycle. The local part of tests/fm-secondmate-sync.test.sh is the class Sync.
No Claude session and no real terminal: xterm and claude are small scripts; the mailbox and the wake queue are the real ones.

Left out, with the reason:
  safety: test_home_seed_uses_treehouse_acquired_home, _returns_treehouse_acquired_home_*, _warns_when_acquired_home_return_fails and
    _does_not_return_unsafe_acquired_home are the "-" cases here, with git worktree in the place of treehouse (test_seed_dash_*,
    test_home_seed_rolls_back_failed_clone, the path matrix). test_home_seed_skips_initialized_existing_no_mistakes_projects and
    _refuses_uninitialized_existing_no_mistakes_project: there is no no-mistakes gate. test_home_seed_spaced_name_registry_handling: a
    firstboat project name has no space. test_lock_status_is_per_home: the session lock is other work. test_fm_send_refuses_bare_window_*,
    test_secondmate_idle_pane_is_not_stale: panes. test_branch_actor_cannot_retire_secondmate: leases, not ported.
    test_secondmate_teardown_*process_events*: no process events. test_*_task_set*, test_secondmate_force_teardown_preserves_child_on_unproven_lock,
    test_force_teardown_locks_descendant_with_absent_state: the task-set lock belongs to fm-spawn; firstboat's crew has none.
    test_secondmate_force_teardown_refuses_duplicated_child_slot, _preserves_nested_restore_status: treehouse slots.
    test_fresh_remote_*: remote. test_backlog_handoff_*: test_fc_backlog_handoff.py.
  liveness: test_tmux_*, test_herdr_*, test_agent_state_dispatcher_*, test_sweep_respawns_on_the_recorded_backend, _keeps_tmux_*, _pi_*,
    _unverified_harness_*, _durable_secondmate_account and all test_remote_*: terminals, other harnesses and remote homes.
  sync: remote homes, the start-up sweep with its nudges and retry markers (no such sweep here), test_scratchpad2_* (a file of firstmate).
  Whole files: fm-secondmate-harness (runtime pins and the config push), fm-spawn-secondmate-pool (treehouse pools),
    fm-secondmate-busy-contract-live-e2e and fm-send-secondmate-marker-herdr-e2e (live panes), fm-remote-*.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_home  # noqa: E402
import fc_launch  # noqa: E402
import fc_secondmate  # noqa: E402
from fc_mate_testing import Bench, get, put  # noqa: E402

SCRIPT = "fc_secondmate.py"
CHARTER = ("--charter", "iOS app domain (all of it); long run", "--scope", "everything about the iOS app")


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bench = Bench(temp.name)
        self.code = self.bench.skill()
        self.main = self.bench.main
        self.registry = os.path.join(self.main, "data", "secondmates.md")
        self.state = os.path.join(self.main, "state")

    def run_mate(self, *args, **options):
        return self.bench.run(SCRIPT, *args, home=options.pop("home", self.main), **options)

    def ok(self, *args, **options):
        code, record, text = self.run_mate(*args, **options)
        self.assertEqual(code, 0, text)
        return record

    def refused(self, words, *args, code=1, **options):
        got, record, text = self.run_mate(*args, **options)
        self.assertEqual(got, code, text)
        self.assertRegex((record or {}).get("error", text), words)

    def seed(self, mate="ios", name=None, *args):
        path = self.bench.path(name or mate + "-home")
        self.ok("seed", mate, path, *(args or ("--no-projects",)), *CHARTER)
        return path

    def line(self, mate, home, scope="a scope", projects=""):
        return "- %s - a charter (home: %s; scope: %s; projects: %s; added 2026-01-01)\n" % (mate, home, scope, projects)

    def meta(self, mate, home):
        put(os.path.join(self.state, mate + ".meta"), "kind=secondmate\nhome=%s\nprojects=\n" % home)


class Registry(Case):
    def validate(self, text, words):
        put(self.registry, text)
        self.refused(words, "validate")

    def test_registry_line_keeps_punctuation(self):
        entry = fc_secondmate.parse_line("- a - All (iOS; and more) work (home: /x (home: /h; scope: a; b (c); projects: p, q; added 2026-01-02)")
        self.assertEqual((entry["home"], entry["scope"], entry["projects"]), ("/h", "a; b (c)", "p, q"))
        self.assertEqual(fc_secondmate.parse_line(self.line("a", "/h").rstrip())["host"], "")
        far = "- a - c (host: box; root: /r; home: /h; scope: s; projects: ; added 2026-01-02)"
        self.assertEqual(fc_secondmate.parse_line(far)["host"], "box")
        self.validate(far + "\n", "another machine")

    def test_home_seed_validate_rejects_unparseable_registry_entry(self):
        self.validate("- broken (home: /tmp/x)\n", "malformed secondmate registry entry")

    def test_home_seed_refuses_broken_registry_symlink(self):
        os.symlink(self.bench.path("nowhere"), self.registry)
        self.refused("unavailable or unsafe", "seed", "ios", self.bench.path("h"), "--no-projects", *CHARTER)
        self.assertFalse(os.path.exists(self.bench.path("h")))

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root reads everything")
    def test_home_seed_refuses_unreadable_registry(self):
        os.chmod(put(self.registry, self.line("a", self.bench.path("a"))), 0)
        self.refused("unavailable or unsafe", "seed", "ios", self.bench.path("h"), "--no-projects", *CHARTER)

    def test_home_seed_validate_rejects_duplicate_homes(self):
        self.validate(self.line("a", self.bench.path("h")) + self.line("b", self.bench.path("h", "..", "h")), "duplicate secondmate home")

    def test_home_seed_validate_rejects_duplicate_ids(self):
        self.validate(self.line("a", self.bench.path("h")) + self.line("a", self.bench.path("i")), "duplicate secondmate id")

    def test_home_seed_validate_rejects_nested_homes(self):
        self.validate(self.line("a", self.bench.path("h")) + self.line("b", self.bench.path("h", "in")), "overlapping secondmate home")

    def test_a_relative_home_is_refused(self):
        self.validate(self.line("a", "some/where"), "non-absolute")


class Seed(Case):
    def test_fm_home_parameterization(self):
        """Every home has its own registry: the variable, the flag, and the marker of the folder one stands in."""
        path = self.seed()
        self.assertEqual(self.ok("list")["secondmates"][0]["id"], "ios")
        self.assertEqual(self.ok("list", home=path)["secondmates"], [])
        self.assertEqual(self.ok("list", home=None, cwd=os.path.join(path, "projects"))["secondmates"], [])
        self.assertEqual(self.ok("list", "--home", self.main, home=path)["secondmates"][0]["id"], "ios")

    def test_seed_end_to_end(self):
        """The seed part of fm-secondmate-lifecycle-e2e: registry, charter, clones with their origin, parent record, marker."""
        self.bench.project("alpha")
        self.bench.project("beta")
        path = self.seed("ios", None, "alpha", "beta")
        entry = self.ok("list")["secondmates"][0]
        self.assertEqual((entry["summary"], entry["scope"], entry["projects"], entry["home"]),
                         ("iOS app domain all of it long run", "everything about the iOS app", "alpha, beta", path))
        self.assertEqual(get(os.path.join(path, "data", "charter.md")), get(os.path.join(self.main, "data", "ios", "brief.md")))
        self.assertEqual(self.bench.git(os.path.join(path, "projects", "alpha"), "remote", "get-url", "origin"), self.bench.path("src-alpha"))
        self.assertIn("| mode | direct-PR |", get(os.path.join(path, "projects", "alpha", ".firstclaude", "config.md")))
        self.assertIn("- alpha `%s`" % os.path.join(path, "projects", "alpha"), get(os.path.join(path, "data", "projects.md")))
        self.assertEqual(get(os.path.join(path, ".fc-secondmate-home")), "ios\n")
        self.assertEqual(get(os.path.join(path, ".fc-secondmate-parent")), "schema=fc-secondmate-parent.v1\nroute=local\nparent_home=%s\n" % self.main)
        self.assertIn(path, self.bench.git(self.code, "worktree", "list"))

    def test_seed_dash_makes_a_worktree_beside_the_repo(self):
        path = self.ok("seed", "ios", "-", "--no-projects", *CHARTER)["home"]
        self.assertEqual(path, os.path.join(self.code + ".secondmates", "ios"))
        self.assertTrue(os.path.isfile(os.path.join(path, "skills", "firstboat", "SKILL.md")))

    def test_seed_allows_overlapping_clones_and_drops_owner(self):
        self.bench.project("alpha")
        self.seed("one", None, "alpha")
        self.seed("two", None, "alpha")
        self.assertEqual([entry["projects"] for entry in self.ok("list")["secondmates"]], ["alpha", "alpha"])

    def test_a_second_seed_replaces_its_own_line(self):
        self.bench.project("alpha")
        path = self.seed("ios", None, "alpha")
        self.ok("seed", "ios", path, "alpha", "--scope", "only the login")
        self.assertEqual([entry["scope"] for entry in self.ok("list")["secondmates"]], ["only the login"])

    def test_home_seed_rolls_back_failed_clone(self):
        self.bench.project("alpha")
        self.bench.project("beta")
        os.rename(self.bench.path("src-beta"), self.bench.path("gone"))
        put(self.registry, "# mine\n")
        path = self.bench.path("h")
        self.refused("could not be cloned", "seed", "ios", path, "alpha", "beta", *CHARTER)
        self.assertFalse(os.path.exists(path))
        self.assertNotIn(path, self.bench.git(self.code, "worktree", "list"))
        self.assertFalse(os.path.exists(os.path.join(self.main, "data", "ios")))
        self.assertEqual(get(self.registry), "# mine\n")

    def test_a_failed_seed_leaves_an_existing_home_as_it_was(self):
        self.bench.project("alpha")
        self.bench.project("beta")
        path = self.seed("ios", None, "alpha")
        before = {name: get(os.path.join(path, name)) for name in fc_secondmate.LEAVES}
        os.rename(self.bench.path("src-beta"), self.bench.path("gone"))
        self.refused("could not be cloned", "seed", "ios", path, "alpha", "beta")
        self.assertEqual(before, {name: get(os.path.join(path, name)) for name in fc_secondmate.LEAVES})
        self.assertEqual(sorted(os.listdir(os.path.join(path, "projects"))), [".gitignore", "alpha"])

    def test_home_seed_refuses_missing_filled_charter(self):
        self.refused("no filled secondmate charter", "seed", "ios", self.bench.path("h"), "--no-projects")
        self.assertFalse(os.path.exists(self.bench.path("h")))

    def test_home_seed_refuses_placeholder_charter(self):
        self.ok("brief", "ios", "--no-projects")
        self.assertIn("{TASK}", get(os.path.join(self.main, "data", "ios", "brief.md")))
        self.refused("still contains {TASK}", "seed", "ios", self.bench.path("h"), "--no-projects")
        self.refused("already exists", "brief", "ios", "--no-projects")

    def test_home_seed_refuses_empty_charter_fields(self):
        brief = os.path.join(self.main, "data", "ios", "brief.md")
        clones = "# Project clones\nNone. This is a project-less domain\n"
        put(brief, "# Charter\n\n# Routing scope\nx\n" + clones)
        self.refused("empty Charter section", "seed", "ios", self.bench.path("h"), "--no-projects")
        put(brief, "# Charter\nx\n# Routing scope\n ;( \n" + clones)
        self.refused("empty Routing scope section", "seed", "ios", self.bench.path("h"), "--no-projects")
        self.assertTrue(os.path.exists(brief))

    def test_home_seed_no_projects_end_to_end(self):
        path = self.seed()
        self.assertEqual(self.ok("list")["secondmates"][0]["projects"], "")
        self.assertIn("project-less domain", get(os.path.join(path, "data", "charter.md")))

    def test_home_seed_refuses_projectful_reused_charter_for_projectless_home(self):
        self.ok("brief", "ios", "alpha", *CHARTER)
        self.refused("conflicts with --no-projects", "seed", "ios", self.bench.path("h"), "--no-projects")

    def test_home_seed_refuses_projectless_conversion_of_populated_home(self):
        self.bench.project("alpha")
        path = self.seed("ios", None, "alpha")
        self.refused("contains project data .*alpha", "seed", "ios", path, "--no-projects")

    def projects_replaced(self, make):
        path = self.seed()
        fc_secondmate.rmtree(os.path.join(path, "projects"))
        make(os.path.join(path, "projects"), path)
        return path

    def test_home_seed_refuses_projectless_home_with_symlinked_projects(self):
        path = self.projects_replaced(lambda projects, home: os.symlink(os.path.join(home, "data"), projects))
        self.refused("because it is a symlink", "seed", "ios", path, "--no-projects")

    def test_home_seed_refuses_projectless_home_with_non_directory_projects(self):
        path = self.projects_replaced(lambda projects, home: put(projects, "x"))
        self.refused("not a directory", "seed", "ios", path, "--no-projects")

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root reads everything")
    def test_home_seed_refuses_projectless_home_with_uninspectable_projects(self):
        path = self.projects_replaced(lambda projects, home: os.mkdir(projects, 0o300))
        self.refused("cannot inspect existing projects", "seed", "ios", path, "--no-projects")
        os.chmod(os.path.join(path, "projects"), 0o700)

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root reads everything")
    def test_home_seed_refuses_projectless_home_with_uninspectable_registry(self):
        path = self.seed()
        os.chmod(os.path.join(path, "data", "projects.md"), 0)
        self.refused("cannot inspect existing project registry", "seed", "ios", path, "--no-projects")

    def test_home_seed_refuses_missing_projects_without_signal(self):
        self.refused("at least one project", "seed", "ios", self.bench.path("h"), *CHARTER)
        self.refused("cannot be combined", "seed", "ios", self.bench.path("h"), "alpha", "--no-projects", *CHARTER)

    def test_home_seed_refuses_local_only_project(self):
        self.bench.project("alpha", mode="local-only")
        self.refused("local-only", "seed", "ios", self.bench.path("h"), "alpha", *CHARTER)

    def test_home_seed_refuses_an_unresolvable_registry_posture(self):
        self.bench.project("alpha", mode=None)
        self.refused("landing mode", "seed", "ios", self.bench.path("h"), "alpha", *CHARTER)
        self.refused("not registered", "seed", "ios", self.bench.path("h"), "nobody", *CHARTER)

    def test_home_seed_refuses_remote_backed_project_without_origin(self):
        self.bench.project("alpha", remote=False)
        self.refused("no origin remote", "seed", "ios", self.bench.path("h"), "alpha", *CHARTER)

    def test_home_seed_refuses_existing_remote_backed_project_with_wrong_origin(self):
        self.bench.project("alpha")
        path = self.seed("ios", None, "alpha")
        self.bench.git(os.path.join(path, "projects", "alpha"), "remote", "set-url", "origin", "https://example.invalid/other.git")
        self.refused("has origin https://example.invalid/other.git; expected", "seed", "ios", path, "alpha")

    def test_home_seed_resolves_relative_source_origins(self):
        folder = self.bench.project("alpha")
        self.bench.git(folder, "remote", "set-url", "origin", "../../src-alpha")
        path = self.seed("ios", None, "alpha")
        self.assertEqual(self.bench.git(os.path.join(path, "projects", "alpha"), "remote", "get-url", "origin"), self.bench.path("src-alpha"))

    def test_home_seed_refuses_registry_delimiter_home(self):
        self.refused("cannot contain", "seed", "ios", self.bench.path("a;b"), "--no-projects", *CHARTER)
        self.refused("cannot contain", "seed", "ios", self.bench.path("a)b"), "--no-projects", *CHARTER)

    def test_home_seed_refuses_active_home_and_root(self):
        for path, words in ((self.main, "cannot be the active"), (self.code, "cannot be the firstboat repo"), (os.path.join(self.main, "x"), "cannot be inside the active"),
                            (os.path.join(self.code, "x"), "cannot be inside the firstboat repo"), (self.bench.root, "ancestor"), ("/", "filesystem root")):
            self.refused(words, "seed", "ios", path, "--no-projects", *CHARTER)
        os.symlink(self.main, self.bench.path("link"))
        self.refused("cannot be the active", "seed", "ios", self.bench.path("link"), "--no-projects", *CHARTER)

    def test_home_seed_refuses_home_marked_for_another_id(self):
        path = self.seed()
        put(self.registry, "")
        self.refused("already marked for ios", "seed", "web", path, "--no-projects", *CHARTER)

    def test_home_seed_refuses_home_registered_to_another_id(self):
        path = self.seed()
        os.remove(os.path.join(path, ".fc-secondmate-home"))
        self.refused("already registered to ios", "seed", "web", path, "--no-projects", *CHARTER)

    def test_home_seed_refuses_reassigning_existing_id_to_different_home(self):
        self.seed()
        self.refused("already registered to home", "seed", "ios", self.bench.path("other"), "--no-projects", *CHARTER)

    def test_home_seed_refuses_home_overlapping_registered_home(self):
        path = self.seed()
        self.refused("overlaps registered", "seed", "web", os.path.join(path, "in"), "--no-projects", *CHARTER)

    def test_home_seed_refuses_operational_dirs_outside_subhome(self):
        path = self.seed()
        outside = self.bench.path("outside")
        os.makedirs(outside)
        for name in fc_home.FOLDERS:
            os.rename(os.path.join(path, name), os.path.join(path, "was-" + name))
            for target in (outside, self.bench.path("dangling")):
                os.symlink(target, os.path.join(path, name))
                self.refused("must resolve inside", "seed", "ios", path, "--no-projects")
                os.remove(os.path.join(path, name))
            os.rename(os.path.join(path, "was-" + name), os.path.join(path, name))

    def test_home_seed_refuses_project_destinations_outside_subhome(self):
        self.bench.project("alpha")
        path = self.seed()
        os.symlink(self.bench.path("src-alpha"), os.path.join(path, "projects", "alpha"))
        self.refused("must resolve inside the secondmate projects", "seed", "ios", path, "alpha")

    def test_home_seed_refuses_unsafe_leaf_files(self):
        path = self.seed()
        for name in fc_secondmate.LEAVES:
            leaf = os.path.join(path, name)
            kept = get(leaf)
            os.remove(leaf)
            os.symlink(put(self.bench.path("victim"), kept), leaf)
            self.refused("must not be a symlink", "seed", "ios", path, "--no-projects")
            self.assertEqual(get(self.bench.path("victim")), kept)
            os.remove(leaf)
            os.mkdir(leaf)
            self.refused("must be a regular file", "seed", "ios", path, "--no-projects")
            os.rmdir(leaf)
            put(leaf, kept)

    def test_home_seed_preserves_existing_parent_binding(self):
        path = self.seed()
        other = self.bench.home("other-main")
        self.refused("bound to parent", "seed", "ios", path, "--no-projects", *CHARTER, home=other)
        self.assertIn("parent_home=%s\n" % self.main, get(os.path.join(path, ".fc-secondmate-parent")))

    def test_secondmate_charter_brief_is_idle_by_default(self):
        text = get(os.path.join(self.seed(), "data", "charter.md"))
        for words in ("You do not generate your own work", "go idle and wait silently", "Act only on tasks the main firstboat routes to you",
                      os.path.join(self.state, "ios.status"), "# Charter\niOS app domain (all of it); long run\n"):
            self.assertIn(words, text)
        self.assertNotRegex(text, r"\{[a-z_]+\}|\bfm-|firstmate")


class Session(Case):
    """Launch, liveness and retire, with a fake terminal."""

    def setUp(self):
        Case.setUp(self)
        self.bench.terminal()
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for name in os.listdir(os.path.join(self.state, "pids")) if os.path.isdir(os.path.join(self.state, "pids")) else []:
            if name.endswith(".json"):
                try:
                    fc_launch.stop(self.state, name[:-5])
                except fc_launch.LaunchError:
                    pass

    def launch(self, mate="ios", **options):
        return self.ok("launch", mate, "--allow-once", **options)

    def kill(self, mate="ios"):
        fc_launch.stop(self.state, mate)

    def pid(self, mate="ios"):
        return json.loads(get(os.path.join(self.state, "pids", mate + ".json")))["pid"]


class Launch(Session):
    def test_launch_runs_in_the_home_with_its_charter(self):
        path = self.seed()
        self.launch()
        deadline = time.time() + 10
        while not self.bench.calls("claude") and time.time() < deadline:
            time.sleep(0.1)
        call = self.bench.calls("claude")[0]
        self.assertEqual((call["text"], call["home"], call["argv"][:2]), (path, "", ["--name", "fc-ios"]))
        self.assertIn("data/charter.md", call["argv"][-1])
        meta = get(os.path.join(self.state, "ios.meta"))
        for line in ("kind=secondmate", "home=" + path, "projects=", "harness=claude"):
            self.assertIn(line + "\n", meta)
        self.assertEqual(self.ok("list")["secondmates"][0]["state"], "alive")
        self.refused("already has a live session", "launch", "ios", "--allow-once", code=7)

    def test_launch_keeps_the_launch_cap(self):
        self.seed()
        self.refused("no launch cap", "launch", "ios", code=9)
        self.assertFalse(os.path.exists(os.path.join(self.state, "ios.meta")))

    def test_secondmate_spawn_resolves_punctuated_registry_projects(self):
        path = self.seed()
        put(self.registry, "- ios - Work (a; b) (home: %s; scope: x; projects: y (z); projects: alpha, beta; added 2026-01-01)\n" % path)
        self.launch()
        self.assertIn("projects=alpha, beta\n", get(os.path.join(self.state, "ios.meta")))

    def test_secondmate_spawn_refuses_ambiguous_and_mismatched_registry_bindings(self):
        path = self.seed()
        good = get(self.registry)
        for text, words in ((good + self.line("ios", self.bench.path("x")), "duplicate secondmate id"), (good + self.line("b", path), "duplicate secondmate home"),
                            ("", "no registry binding"), (self.line("ios", self.bench.path("none")), "does not exist"), (good + "- junk\n", "malformed")):
            put(self.registry, text)
            self.refused(words, "launch", "ios", "--allow-once")
        self.assertEqual(self.bench.calls("claude"), [])

    def test_secondmate_spawn_requires_seeded_matching_home(self):
        path = self.seed()
        marker = os.path.join(path, ".fc-secondmate-home")
        put(marker, "web\n")
        self.refused("marked for secondmate web, expected ios", "launch", "ios", "--allow-once")
        os.remove(marker)
        self.refused("not a seeded secondmate home", "launch", "ios", "--allow-once")
        put(marker, "ios\n")
        os.remove(os.path.join(path, "data", "charter.md"))
        self.refused("no charter", "launch", "ios", "--allow-once")

    def test_secondmate_spawn_refuses_operational_dirs_outside_subhome(self):
        path = self.seed()
        fc_secondmate.rmtree(os.path.join(path, "config"))
        os.symlink(self.main, os.path.join(path, "config"))
        self.refused("must resolve inside", "launch", "ios", "--allow-once")

    def test_launch_brings_a_clean_home_forward_and_leaves_a_changed_one(self):
        path = self.seed()
        page = os.path.join("skills", "firstboat", "SKILL.md")
        put(os.path.join(self.code, page), "the new page\n")
        self.bench.git(self.code, "commit", "-qam", "two")
        self.launch()
        self.assertEqual(get(os.path.join(path, page)), "the new page\n")
        self.kill()
        put(os.path.join(path, page), "my own page\n")
        put(os.path.join(self.code, page), "page three\n")
        self.bench.git(self.code, "commit", "-qam", "three")
        self.assertIn("changed files", self.launch()["note"])
        self.assertEqual(get(os.path.join(path, page)), "my own page\n")


class Sync(Case):
    """tests/fm-secondmate-sync.test.sh, the local part: a home follows the parent's commit, never by a fetch."""

    PAGE = os.path.join("skills", "firstboat", "SKILL.md")

    def setUp(self):
        Case.setUp(self)
        self.path = self.seed()
        self.old = self.head()
        put(os.path.join(self.code, self.PAGE), "page two\n")
        self.bench.git(self.code, "commit", "-qam", "two")
        self.new = self.bench.git(self.code, "rev-parse", "HEAD")

    def head(self):
        return self.bench.git(self.path, "rev-parse", "HEAD")

    def sync(self):
        with mock.patch.dict(os.environ, self.bench.env):
            return fc_secondmate.bring_up_to_date(self.path)

    def test_seed_marker_clean_when_gitignored(self):
        self.assertEqual(self.bench.git(self.path, "status", "--porcelain"), "")
        ours = os.path.join(HERE, "..", "..", "..", ".gitignore")
        if not os.path.isfile(ours):
            self.skipTest("an installed copy has no repo around it")
        for name in (fc_home.MARKER, fc_home.PARENT_MARKER):
            self.assertIn(name, get(ours).splitlines())

    def test_ff_updated(self):
        """also test_ff_current and test_seed_marker_does_not_mask_real_dirt"""
        put(os.path.join(self.path, "data", "backlog.md"), "mine\n")
        self.assertIn("moved to " + self.new[:12], self.sync())
        self.assertEqual((self.head(), get(os.path.join(self.path, "data", "backlog.md"))), (self.new, "mine\n"))
        self.assertIsNone(self.sync())

    def test_ff_dirty(self):
        put(os.path.join(self.path, self.PAGE), "mine\n")
        self.assertIn("changed files", self.sync())
        self.assertEqual((self.head(), get(os.path.join(self.path, self.PAGE))), (self.old, "mine\n"))

    def test_ff_diverged(self):
        put(os.path.join(self.path, self.PAGE), "mine\n")
        self.bench.git(self.path, "commit", "-qam", "mine")
        mine = self.head()
        self.assertIn("not ahead of it", self.sync())
        self.assertEqual(self.head(), mine)

    def test_ff_inflight_feature_branch(self):
        self.bench.git(self.path, "switch", "-q", "-c", "fc/work")
        self.assertIn("on branch fc/work", self.sync())
        self.assertEqual((self.head(), self.bench.git(self.path, "branch", "--show-current")), (self.old, "fc/work"))

    def test_no_fetch_in_local_path(self):
        """A clone that does not have the commit stays: nothing is fetched. Once it has it, its main branch moves."""
        clone = self.bench.path("clone")
        self.bench.git(self.bench.root, "clone", "-q", self.code, clone)
        put(os.path.join(self.code, self.PAGE), "page three\n")
        self.bench.git(self.code, "commit", "-qam", "three")
        self.path = clone
        self.assertIn("not ahead of it", self.sync())
        self.assertEqual(self.head(), self.new)
        self.bench.git(clone, "fetch", "-q")
        self.assertIn("moved to", self.sync())
        self.assertEqual(self.bench.git(clone, "branch", "--show-current"), "main")
        self.assertEqual(self.head(), self.bench.git(self.code, "rev-parse", "HEAD"))


class Liveness(Session):
    def rows(self, *args, code=0):
        got, record, text = self.run_mate("liveness", *args)
        self.assertEqual(got, code, text)
        return {row["id"]: row for row in record["secondmates"]}

    def allow(self):
        """A launch cap, since a relaunch has nobody to ask."""
        self.assertEqual(self.bench.run("fc_crew.py", "set-cap", "5")[0], 0)

    def ledger(self, mate="ios"):
        return re.findall(r"\t(\w+)", get(os.path.join(self.state, ".secondmate-relaunch-" + mate)))

    def test_sweep_respawns_confirmed_dead_secondmate(self):
        self.allow()
        path = self.seed()
        self.launch()
        first = self.pid()
        self.kill()
        self.assertEqual(self.rows("--check")["ios"]["state"], "dead")
        self.assertEqual(self.rows()["ios"]["did"], "relaunched")
        self.assertNotEqual(self.pid(), first)
        self.assertEqual(self.ledger(), ["attempt", "relaunched"])
        self.assertEqual(fc_home.get(os.path.join(self.state, "ios.meta"), "home"), path)

    def test_sweep_leaves_alive_secondmate_untouched(self):
        self.seed()
        self.launch()
        first = self.pid()
        self.assertEqual(self.rows()["ios"], {"id": "ios", "state": "alive", "did": "nothing"})
        self.assertEqual((self.pid(), self.ledger()), (first, []))

    def test_sweep_converges_no_retouch_once_alive(self):
        self.allow()
        self.meta("ios", self.seed())
        self.assertEqual([self.rows()["ios"]["did"], self.rows()["ios"]["did"]], ["relaunched", "nothing"])

    def test_sweep_never_acts_on_ambiguous_existing_process(self):
        self.meta("ios", self.seed())
        put(os.path.join(self.state, "pids", "ios.json"), json.dumps({"slug": "ios", "requested": time.strftime("%Y-%m-%d %H:%M:%S")}))
        row = self.rows()["ios"]
        self.assertEqual((row["state"], row["did"][:7], self.ledger()), ("ambiguous", "skipped", []))

    def test_sweep_never_acts_on_transient_unreadability(self):
        self.meta("ios", self.seed())
        put(os.path.join(self.state, "pids", "ios.json"), "{half")
        self.assertEqual((self.rows()["ios"]["state"], self.ledger()), ("unreadable", []))

    def test_sweep_reports_missing_endpoint_relaunch_failure(self):
        self.allow()
        path = self.seed()
        self.meta("ios", path)
        put(os.path.join(path, ".fc-secondmate-home"), "web\n")
        self.assertIn("failed: ", self.rows(code=3)["ios"]["did"])
        self.assertEqual(self.ledger(), ["attempt", "failed"])

    def test_sweep_skips_mate_whose_liveness_lock_is_held(self):
        self.meta("ios", self.seed())
        with fc_home.lock(fc_home.liveness_lock(self.state, "ios"), 0):
            self.assertIn("in progress", self.rows()["ios"]["did"])
            self.refused("in progress", "launch", "ios", "--allow-once")
            self.refused("nothing was changed", "retire", "ios")
        self.assertEqual(self.ledger(), [])

    def test_relaunch_waits_for_other_mates_relaunch_lock(self):
        self.allow()
        self.meta("ios", self.seed())
        with fc_home.lock(os.path.join(self.state, ".secondmate-relaunch.lock"), 0):
            running = subprocess.Popen([sys.executable, os.path.join(HERE, SCRIPT), "liveness", "--home", self.main], env=self.bench.env, stdout=subprocess.PIPE)
            time.sleep(1)
            self.assertEqual((running.poll(), self.ledger()), (None, []))
        self.assertIn(b"relaunched", running.communicate(timeout=60)[0])

    def test_sweep_refuses_relaunch_on_ledger_errors(self):
        self.allow()
        self.meta("ios", self.seed())
        os.mkdir(os.path.join(self.state, ".secondmate-relaunch-ios"))
        self.assertIn("unreadable", self.rows(code=3)["ios"]["did"])
        self.assertFalse(os.path.exists(os.path.join(self.state, "pids", "ios.json")))

    def test_sweep_skipped_under_detect_only(self):
        self.meta("ios", self.seed())
        self.assertEqual(self.rows("--check")["ios"]["did"], "nothing: --check")
        self.assertEqual(self.ledger(), [])

    def test_sweep_noop_with_no_secondmate_meta(self):
        put(os.path.join(self.state, "task.meta"), "kind=ship\n")
        self.assertEqual(self.rows(), {})


class Retire(Session):
    def crew(self, repo, state):
        put(os.path.join(repo, ".firstclaude", "crew.md"),
            "# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n"
            "| fix | ship | api | - | - | %s | 2026-01-01 10:00 | - |\n" % state)

    def gone(self, path, mate="ios"):
        self.assertFalse(os.path.exists(path))
        self.assertNotIn("- %s " % mate, get(self.registry))
        self.assertFalse(os.path.exists(os.path.join(self.state, mate + ".meta")))
        self.assertNotIn(path, self.bench.git(self.code, "worktree", "list"))

    def test_secondmate_teardown_retires_empty_home(self):
        path = self.seed()
        self.seed("web")
        self.launch()
        put(os.path.join(self.state, "ios.status"), "done: a thing\n")
        self.ok("retire", "ios")
        self.gone(path)
        self.assertIn("- web ", get(self.registry))
        self.assertEqual(get(os.path.join(self.main, "data", "ios", "status.log")), "done: a thing\n")
        self.assertFalse(os.path.exists(os.path.join(self.state, "pids", "ios.json")))
        self.seed("ios", "elsewhere")
        self.launch()

    def test_secondmate_teardown_refuses_ambiguous_and_mismatched_registry_bindings(self):
        path = self.seed()
        self.meta("ios", path)
        good = get(self.registry)
        for text, words in ((good + self.line("ios", self.bench.path("x")), "duplicate secondmate id"), (good + self.line("b", path), "duplicate secondmate home"),
                            ("", "no registry binding"), (self.line("ios", self.bench.path("x")), "is registered at")):
            put(self.registry, text)
            self.refused(words, "retire", "ios", "--force")
            self.assertTrue(os.path.exists(path))

    def test_secondmate_teardown_removes_plain_clone_home_without_treehouse_return(self):
        path = self.bench.path("clone")
        self.bench.git(self.bench.root, "clone", "-q", self.code, path)
        self.seed("ios", "clone")
        self.ok("retire", "ios")
        self.gone(path)

    def test_secondmate_teardown_refuses_failed_leased_home_return(self):
        path = self.seed()
        self.bench.git(self.code, "worktree", "lock", path)
        self.refused("git worktree remove refused", "retire", "ios")
        self.assertTrue(os.path.exists(path))
        self.assertIn("- ios ", get(self.registry))

    def test_retire_refuses_open_work_and_force_discards_it(self):
        """test_secondmate_force_teardown_discards_child_work"""
        self.bench.project("alpha")
        path = self.seed("ios", None, "alpha")
        repo = os.path.join(path, "projects", "alpha")
        self.crew(repo, "working")
        self.refused(r"in-flight work: task fix \(working\)", "retire", "ios")
        self.crew(repo, "landed")
        tree = self.bench.path("tree")
        self.bench.git(repo, "worktree", "add", "-q", "-b", "fc/fix", tree)
        self.refused("in-flight work: worktree", "retire", "ios")
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(sleeper.kill)
        put(os.path.join(repo, ".firstclaude", "pids", "fix.json"), json.dumps({"slug": "fix", "pid": sleeper.pid, "child_pid": sleeper.pid, "worktree": tree}))
        self.refused("session fix", "retire", "ios")
        self.assertIsNone(sleeper.poll())
        self.ok("retire", "ios", "--force")
        self.assertIsNotNone(sleeper.wait(timeout=10))
        self.assertFalse(os.path.exists(tree))
        self.gone(path)

    def test_unreadable_tasks_count_as_work(self):
        self.bench.project("alpha")
        path = self.seed("ios", None, "alpha")
        put(os.path.join(path, "projects", "alpha", ".firstclaude", "crew.md"), "# Tasks\n\n| broken\n")
        self.refused("cannot be read", "retire", "ios")
        self.assertTrue(os.path.exists(path))

    def test_secondmate_force_teardown_sweeps_nested_homes(self):
        path = self.seed()
        inner = self.bench.path("inner")
        self.ok("seed", "sub", inner, "--no-projects", *CHARTER, home=path)
        self.refused("in-flight work: secondmate sub", "retire", "ios")
        self.ok("retire", "ios", "--force")
        self.assertFalse(os.path.exists(inner))
        self.gone(path)

    def test_secondmate_force_teardown_prevalidates_before_child_cleanup(self):
        """A nested home that cannot be retired stops everything before the first child is touched."""
        self.bench.project("alpha")
        path = self.seed("ios", None, "alpha")
        inner = self.bench.path("inner")
        self.ok("seed", "sub", inner, "--no-projects", *CHARTER, home=path)
        put(os.path.join(inner, ".fc-secondmate-home"), "other\n")
        tree = self.bench.path("tree")
        self.bench.git(os.path.join(path, "projects", "alpha"), "worktree", "add", "-q", "-b", "fc/fix", tree)
        self.refused("marked for secondmate other", "retire", "ios", "--force")
        self.assertTrue(os.path.exists(tree) and os.path.exists(path) and os.path.exists(inner))

    def test_secondmate_teardown_refuses_child_registry_nested_home(self):
        path = self.seed()
        put(os.path.join(path, "data", "secondmates.md"), self.line("sub", os.path.join(path, "sub")))
        self.refused("contains registered secondmate home", "retire", "ios", "--force")

    def test_secondmate_teardown_refuses_registered_nested_home(self):
        path = self.seed()
        put(self.registry, get(self.registry) + self.line("sub", os.path.join(path, "sub")))
        self.refused("overlapping secondmate home", "retire", "ios", "--force")
        self.assertTrue(os.path.exists(path))

    def test_secondmate_force_teardown_refuses_operational_dir_symlink_outside_home(self):
        path = self.seed()
        victim = self.bench.path("victim")
        put(os.path.join(victim, "x"), "keep")
        fc_secondmate.rmtree(os.path.join(path, "projects"))
        os.symlink(victim, os.path.join(path, "projects"))
        self.refused("must resolve inside", "retire", "ios", "--force")
        self.assertEqual(get(os.path.join(victim, "x")), "keep")

    def test_secondmate_force_teardown_allows_non_state_operational_dir_symlinks_inside_home(self):
        path = self.seed()
        os.rename(os.path.join(path, "projects"), os.path.join(path, "real-projects"))
        os.symlink(os.path.join(path, "real-projects"), os.path.join(path, "projects"))
        self.ok("retire", "ios", "--force")
        self.gone(path)

    def test_force_teardown_refuses_non_directory_descendant_state(self):
        path = self.seed()
        fc_secondmate.rmtree(os.path.join(path, "state"))
        put(os.path.join(path, "state"), "x")
        self.refused("not a directory", "retire", "ios", "--force")
        self.assertTrue(os.path.exists(path))

    def test_force_teardown_refuses_symlinked_descendant_state(self):
        path = self.seed()
        fc_secondmate.rmtree(os.path.join(path, "state"))
        os.symlink(self.state, os.path.join(path, "state"))
        self.refused("must resolve inside", "retire", "ios", "--force")

    def test_secondmate_teardown_path_boundary_matrix(self):
        for place in (self.main, self.code, os.path.join(self.main, "in"), os.path.join(self.code, "in"), self.bench.root):
            os.makedirs(place, exist_ok=True)
            made = put(os.path.join(place, ".fc-secondmate-home"), "ios\n")
            put(self.registry, self.line("ios", place))
            self.refused("removal target cannot be", "retire", "ios", "--force")
            self.assertTrue(os.path.isdir(place))
            os.remove(made)

    def test_retire_refuses_a_home_that_owes_an_answer(self):
        path = self.seed()
        self.meta("ios", path)
        code, record, text = self.bench.run("fc_pending_reply.py", "send", "ios", "how far is it?", home=self.main)
        self.assertEqual(code, 0, text)
        self.refused("unresolved routed reply: " + record["corr"], "retire", "ios")
        self.assertTrue(os.path.exists(path))
        self.ok("retire", "ios", "--force")
        self.gone(path)
        self.assertEqual(os.listdir(os.path.join(self.state, "pending-replies")), [])


class Lifecycle(Session):
    def test_lifecycle(self):
        """tests/fm-secondmate-lifecycle-e2e.test.sh: seed, launch, hand-over, request and answer, a captain hold, recovery, retirement.
        Each outcome reaches the parent on the one status file, written by a script."""
        self.bench.project("alpha")
        self.assertEqual(self.bench.run("fc_crew.py", "set-cap", "5")[0], 0)
        path = self.seed("ios", None, "alpha")
        self.ok("launch", "ios")
        put(os.path.join(self.main, "data", "backlog.md"), "## In flight\n\n## Queued\n- [ ] login - fix the login (repo: alpha)\n\n## Done\n")

        def step(script, *args, home=self.main):
            code, record, text = self.bench.run(script, *args, home=home)
            self.assertEqual(code, 0, text)
            return record

        self.assertTrue(step("fc_backlog_handoff.py", "ios", "login")["woken"])
        self.assertIn("] login ", get(os.path.join(path, "data", "backlog.md")))
        corr = step("fc_pending_reply.py", "send", "ios", "is the login done?")["corr"]
        status = os.path.join(self.state, "ios.status")
        self.assertEqual(get(status), "")
        step("fc_captain_hold.py", "hold", "login", "--reason", "which button?", home=path)
        words = put(self.bench.path("words"), "the blue one\n")
        step("fc_captain_hold.py", "answer", "login", "--decision-file", words, home=path)
        self.refused("unresolved routed reply", "retire", "ios")
        handed = step("fc_pending_reply.py", "list")["requests"]
        self.assertEqual(len(handed), 2)
        for row in handed:
            step("fc_parent_channel.py", "report", "done", row["corr"], "all good", home=path)
        self.assertIn(corr, [row["corr"] for row in handed])
        self.assertEqual(step("fc_pending_reply.py", "list")["requests"], [])
        self.assertEqual([line.split(" ", 1)[0].rstrip(":") for line in get(status).splitlines()], ["needs-decision", "resolved", "done", "done"])
        self.kill()
        self.assertEqual(self.ok("liveness")["secondmates"][0]["did"], "relaunched")
        self.assertEqual(self.ok("list")["secondmates"][0]["state"], "alive")
        self.ok("retire", "ios")
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.ok("list")["secondmates"], [])
        self.assertIn("all good", get(os.path.join(self.main, "data", "ios", "status.log")))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    import run_tests
    sys.exit(run_tests.in_parts(6))
