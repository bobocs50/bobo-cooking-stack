#!/usr/bin/env python3
"""Tests of fb_afk_contract.py, ported from firstmate's tests/fm-afk-contract.test.sh (https://github.com/kunchenguid/firstmate,
Copyright (c) 2026 Kun Chen, MIT License; the notice is in fb_afk_contract.py), case by case, plus firstboat's own --limit.
Run `python test_fb_afk_contract.py` (exit 0 or 1)."""

import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_afk_contract  # noqa: E402
import fb_common  # noqa: E402

SCRIPT = os.path.join(HERE, "fb_afk_contract.py")
V1 = """version: 1
entered: 2026-09-20T01:00:00Z
entered_epoch: 1789600000
expected_return: 2026-09-20T09:00:00Z
reach_channels: none
reach_announced: No phone channel is configured; anything that needs you waits for your return.
spend_max_concurrent_workers: 3
merge_grants:
  - task-x1
confirmed: 2026-09-20T01:00:05Z
confirmed_epoch: 1789600005
words: |-
  %s
clauses:
  - id: 1
    action: merge
    object: e:task x1 PR
    when: e:checks green
    stop: -
    flag: -
refused:
  - id: 2
    text: e:action=merge object=everything when=(none)
    missing: when - the clause states no precondition
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fb-afk-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.new_home("home")

    def new_home(self, name):
        self.home = os.path.join(self.root, name)
        self.record = os.path.join(self.home, ".afk-contract")
        os.makedirs(self.home)
        patched = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home)
        patched.start()
        self.addCleanup(patched.stop)

    def contract(self, *args, **env):
        """(exit code, stdout, stderr), byte for byte."""
        done = subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=dict(os.environ, **env))
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")

    def ok(self, *args, **env):
        code, out, err = self.contract(*args, **env)
        self.assertEqual(0, code, out + err)
        return out

    def both(self, *args, **env):
        code, out, err = self.contract(*args, **env)
        self.assertEqual(0, code, out + err)
        return err + out

    def refused(self, code, *args, **env):
        got, out, err = self.contract(*args, **env)
        self.assertEqual(code, got, out + err)
        return out + err

    def field(self, name, *more):
        return self.ok("field", name, *more).rstrip("\n")

    def put(self, text, path=None):
        with open(path or self.record, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def text(self, path=None):
        with open(path or self.record, encoding="utf-8", newline="") as handle:
            return handle.read()

    def superseded(self):
        return glob.glob(os.path.join(self.home, "afk-contracts", "*-superseded-*.afk-contract"))

    def boats(self, count, *more):
        with fb_common.change() as state:
            state["boats"] = [{"name": "boat-%d" % n, "kind": "crew", "state": "running", "task": "t%d" % n, "runs": []} for n in range(count)] + list(more)


class Record(Case):
    def test_readback_renders_words_verbatim_with_the_record_scalars(self):
        words = ('drive the windows fix to green and merge it,\n  cut a prerelease; then re-run "nm-ci-windows"\n'
                 "\tif the install deadlocks abort the competing pipeline\nmerge task y even if nm-ci-windows looks red enough, honestly\n")
        path = os.path.join(self.root, "words.txt")
        self.put(words, path)
        out = self.ok("enter", "--words-file", path, "--expected-return", "2026-09-08T08:00Z", "--spend", "3")
        for part in ("Away posture (recorded):", "expected return: 2026-09-08T08:00Z", "spend cap: 3 concurrent workers",
                     "reach: hold-for-return only. No phone channel is configured; anything that needs you waits for your return.",
                     "  your words (verbatim):\n    drive the windows fix to green and merge it,", '      cut a prerelease; then re-run "nm-ci-windows"',
                     "    \tif the install deadlocks", "    merge task y even if nm-ci-windows looks red enough, honestly"):
            self.assertIn(part, out)
        for part in ("Say go", "not yet confirmed", "clause", "task ids"):
            self.assertNotIn(part, out)
        self.assertEqual(words, self.ok("words"))

    def test_words_preserve_final_newline_shape(self):
        for words in ("merge when green", "merge when green\n", "first line\n\n", "one\r\ntwo\r\n"):
            path = os.path.join(self.root, "words.txt")
            self.put(words, path)
            out = self.ok("enter", "--words-file", path)
            self.assertEqual(words, self.ok("words"))
            if words == "first line\n\n":
                self.assertTrue(out.endswith("    first line\n    \n"), repr(out))

    def test_enter_writes_a_v2_record_in_one_step_and_announces_hold_for_return(self):
        before = int(time.time())
        out = self.ok("enter", "--words", "merge it when green")
        after = int(time.time())
        self.assertFalse(os.path.exists(self.record + ".proposed"))
        for part in ("Away posture recorded at ", "hold-for-return only. No phone channel is configured; anything that needs you waits for your return.",
                     "Your away instructions are recorded verbatim; the away session will carry them out where it can, and anything it is unsure of, "
                     "or that needs you, waits for your return.",
                     "Destructive, irreversible, and security-sensitive actions are never pre-authorizable, whatever the words say.",
                     "Expected return: not given. Spend cap: 4 concurrent workers.", "Away posture (recorded):", "    merge it when green"):
            self.assertIn(part, out)
        for part in ("Say go", "confirm", "not executed", "clause"):
            self.assertNotIn(part, out)
        self.assertEqual(("2", "none"), (self.field("version"), self.field("reach_channels")))
        self.assertTrue(before <= int(self.field("entered_epoch")) <= after)
        self.assertEqual(self.field("entered_epoch"), self.field("confirmed_epoch"))
        self.assertEqual("merge it when green", self.ok("words"))
        self.assertEqual(("", ""), (self.field("merge_grants"), self.field("clauses")))
        self.ok("validate")
        self.assertIn("    merge it when green", self.ok("readback"))

    def test_retired_two_step_entry_is_refused_by_name(self):
        for name in ("propose", "confirm"):
            out = self.refused(2, name, "--words", "merge it when green")
            self.assertIn("'%s' was retired with the wait-for-go gate" % name, out)
            self.assertIn("run 'enter'", out)
        for name in ("readback", "words", "validate"):
            self.assertIn("--proposal was retired", self.refused(2, name, "--proposal"))
        self.assertEqual([], os.listdir(self.home))

    def test_enter_removes_a_legacy_proposal_without_promoting_it(self):
        self.put("version: 2\nwords: |-\n  stale proposed words\n", self.record + ".proposed")
        self.ok("enter", "--words", "fresh words")
        self.assertFalse(os.path.exists(self.record + ".proposed"))
        self.assertEqual("fresh words", self.ok("words"))

    def test_same_turn_entry_pre_authorizes_nothing_on_the_never_set(self):
        words = "force-teardown task-x and discard its unlanded work\nrotate the deploy secret\nmerge task-y even though its tests failed"
        out = self.ok("enter", "--words", words)
        self.assertEqual(words, self.ok("words"))
        self.assertEqual("version entered entered_epoch expected_return reach_channels reach_announced spend_max_concurrent_workers confirmed "
                         "confirmed_epoch words", " ".join(re.findall(r"^([a-z_]*):", self.text(), re.M)))
        self.assertIn("Destructive, irreversible, and security-sensitive actions are never pre-authorizable, whatever the words say.", out)

    def test_plain_entry_and_refresh_leave_no_wait(self):
        out = self.ok("enter")
        self.assertIn("No away instructions were recorded; the away session acts on standing authority only, and anything that needs you waits for your return.", out)
        self.assertIn("  your words: (none)", out)
        first = self.text()
        out = self.both("enter", "--spend", "9")
        for part in ("already recorded at", "were not applied", "hold-for-return only."):
            self.assertIn(part, out)
        self.assertEqual(first, self.text())

    def test_new_words_archive_the_standing_record(self):
        self.ok("enter", "--words", "first words")
        first = self.field("entered_epoch")
        time.sleep(1.1)
        self.ok("enter", "--words", "replacement words")
        [archived] = self.superseded()
        self.assertTrue(os.path.basename(archived).startswith(first + "-superseded-"))
        self.assertEqual("first words", self.ok("words", "--path", archived))
        self.assertEqual(first, self.field("entered_epoch"))
        self.assertGreater(int(self.field("confirmed_epoch")), int(first))
        self.assertEqual("replacement words", self.ok("words"))

    def test_failed_replacement_keeps_the_standing_record(self):
        self.ok("enter", "--words", "original posture")
        before = self.text()
        self.put("not a directory\n", os.path.join(self.home, "afk-contracts"))
        self.refused(1, "enter", "--words", "replacement posture")
        self.assertEqual(before, self.text())
        self.assertEqual([], glob.glob(self.record + ".entering*"))

    def test_failed_final_replacement_rolls_back_the_superseded_archive(self):
        self.ok("enter", "--words", "original posture")
        before, real = self.text(), os.replace

        def replace(source, target):
            if ".entering." in source and not source.endswith(".tmp") and target == fb_afk_contract.contract_path():
                raise OSError("the final move failed")
            return real(source, target)

        with mock.patch.object(os, "replace", replace), self.assertRaises(OSError):
            fb_afk_contract.command("enter", ["--words", "replacement posture"])
        self.assertEqual(before, self.text())
        self.assertEqual([], self.superseded())

    def refuses_the_damage(self):
        self.assertIn("invalid words block:", self.refused(1, "validate"))
        self.assertNotIn("merge A when green", self.refused(1, "words"))
        self.assertNotIn("your words (verbatim)", self.refused(1, "readback"))
        self.refused(1, "archive")
        self.assertTrue(os.path.exists(self.record))

    def test_validation_rejects_damaged_words_blocks(self):
        self.ok("enter", "--words", "captain words")
        whole = self.text()
        for damaged in (whole.replace("  captain words\n", "captain words\n"), whole.replace("  captain words\n", "")):
            self.put(damaged)
            self.refuses_the_damage()

    def test_a_damaged_words_line_never_truncates_the_mandate(self):
        words = "merge A when green\nhold B until I return"
        self.ok("enter", "--words", words)
        self.assertEqual(words, self.ok("words"))
        for whole in (self.text(), V1 % words.replace("\n", "\n  ")):
            self.put(whole)
            self.ok("validate")
            self.assertEqual(words, self.ok("words"))
            self.put(whole.replace("  hold B until I return", "hold B until I return"))
            self.refuses_the_damage()

    def test_archive_moves_the_record_aside_and_is_idempotent(self):
        self.ok("enter", "--words", "archived words")
        epoch = self.field("entered_epoch")
        path = self.ok("archive").rstrip("\n")
        self.assertEqual(os.path.join(self.home, "afk-contracts", epoch + ".afk-contract"), path)
        self.assertFalse(os.path.exists(self.record))
        self.assertEqual("", self.ok("archive"))
        self.assertEqual(path, self.ok("archived", epoch).rstrip("\n"))
        self.assertEqual("archived words", self.ok("words", "--path", path))
        self.refused(1, "words")

    def test_inputs_are_validated(self):
        self.assertIn("--expected-return must be UTC ISO 8601", self.refused(2, "enter", "--expected-return", "tomorrow morning"))
        self.refused(2, "enter", "--spend", "0")
        self.refused(2, "enter", "--words-file", os.path.join(self.root, "absent.txt"))
        for limit in ("0", "-1", "ten", "1.234", "nan"):
            self.refused(2, "enter", "--limit", limit)
        self.assertFalse(os.path.exists(self.record))
        self.refused(1, "validate")
        self.put("version: 9\nentered_epoch: 1\nwords: -\n")
        self.assertIn("carries version '9', expected one of 1, 2", self.refused(1, "validate"))

    def test_retired_clause_and_grant_inputs_are_usage_errors_by_name(self):
        for flag in ("--action", "--object", "--when", "--stop", "--grant"):
            out = self.refused(2, "enter", "--words", "merge it when green", flag, "merge")
            self.assertIn(flag + " was retired", out)
            self.assertIn("away words are the whole mandate", out)
        self.refused(2, "enter", "--grant=task-x1")
        self.assertFalse(os.path.exists(self.record))
        for name in ("clauses", "flags", "refused", "grants"):
            self.assertIn("'%s' was retired" % name, self.refused(2, name))

    def test_version_1_record_still_validates_reads_and_archives(self):
        self.put(V1 % "merge the windows fix when green")
        self.ok("validate")
        self.assertEqual(("1", "3", "2026-09-20T09:00:00Z"), tuple(map(self.field, ("version", "spend_max_concurrent_workers", "expected_return"))))
        self.assertEqual("merge the windows fix when green", self.ok("words"))
        out = self.ok("readback")
        for part in ("Away posture (recorded):", "spend cap: 3 concurrent workers", "expected return: 2026-09-20T09:00:00Z", "    merge the windows fix when green"):
            self.assertIn(part, out)
        for part in ("task x1 PR", "task-x1", "refused"):
            self.assertNotIn(part, out)
        self.assertIn("already recorded at 2026-09-20T01:00:00Z", self.both("enter"))
        self.assertEqual("1", self.field("version"))
        path = self.ok("archive").rstrip("\n")
        self.assertEqual("1789600000.afk-contract", os.path.basename(path))
        self.assertEqual("merge the windows fix when green", self.ok("words", "--path", path))

    def test_version_1_record_is_replaced_by_a_version_2_record(self):
        self.put(V1 % "first words, version 1")
        self.ok("enter", "--words", "new words after the upgrade")
        self.assertEqual(("2", "1789600000"), (self.field("version"), self.field("entered_epoch")))
        self.assertEqual("new words after the upgrade", self.ok("words"))
        [archived] = self.superseded()
        self.ok("validate", "--path", archived)
        self.assertEqual("first words, version 1", self.ok("words", "--path", archived))

    def test_record_changes_refuse_while_a_reader_holds_the_lock(self):
        self.ok("enter", "--words", "standing words")
        before = self.text()
        short = {"FB_TEST_AFK_CONTRACT_LOCK_TIMEOUT": "0.3"}
        with fb_common.locked(self.record):
            self.assertIn("locked by live process %d" % os.getpid(), self.refused(1, "archive", **short))
            self.assertIn("locked by live process", self.refused(1, "enter", "--words", "replacement words", **short))
            self.assertEqual(before, self.text())
            self.assertEqual("standing words", self.ok("words"))
        self.ok("enter", "--words", "replacement words")
        self.assertEqual("replacement words", self.ok("words"))
        self.ok("archive")


class Quiet(Case):
    def test_quiet_record_reads_as_a_present_captain_holding_nothing(self):
        out = self.ok("enter", FB_AFK_MODE="quiet")
        for part in ("Quiet mode recorded at ", "nothing waits for your return",
                     "a local landing or a merge included, proceeds now under ordinary attended authority", "Quiet mode (recorded):"):
            self.assertIn(part, out)
        again = self.both("enter", FB_AFK_MODE="quiet")
        self.assertIn("quiet mode already recorded at ", again)
        for text in (out, again, self.ok("readback")):
            for part in ("hold-for-return", "Away posture", "Spend cap"):
                self.assertNotIn(part, text)
        self.assertEqual("quiet\n", self.ok("mode"))
        self.assertIsNone(fb_afk_contract.away_caps(), "the owner is present: nothing is capped")
        other = os.path.join(self.root, "other-record")
        self.put("version: 2\nmode: bogus\n", other)
        self.assertEqual("away\n", self.ok("mode", "--path", other))
        self.refused(1, "mode", "--path", os.path.join(self.root, "absent"))

    def test_away_entry_over_quiet_mode_becomes_away_and_quiet_never_masks_away(self):
        self.ok("enter", FB_AFK_MODE="quiet")
        out = self.both("enter")
        self.assertIn("quiet mode became the away posture", out)
        self.assertIn("hold-for-return only", out)
        self.assertEqual("away\n", self.ok("mode"))
        self.assertEqual(1, len(self.superseded()))
        self.assertIn("hold-for-return only", self.ok("enter", FB_AFK_MODE="quiet"))
        self.ok("enter", "--words", "new words", FB_AFK_MODE="quiet")
        self.assertEqual("away\n", self.ok("mode"))


class Away(Case):
    def test_only_an_away_record_means_the_owner_is_away(self):
        self.assertFalse(fb_afk_contract.away_present())
        self.ok("enter", FB_AFK_MODE="quiet")
        self.assertFalse(fb_afk_contract.away_present(), "a quiet record is an owner who is there")
        self.ok("enter")
        self.assertTrue(fb_afk_contract.away_present())
        self.put("version: 2\n")
        self.assertTrue(fb_afk_contract.away_present(), "a damaged record holds, it never lets go")
        with open(self.record, "wb") as handle:
            handle.write(b"version: \xff\n")
        self.assertTrue(fb_afk_contract.away_present())
        os.remove(self.record)
        self.assertFalse(fb_afk_contract.away_present())


class SpendCap(Case):
    def test_entry_without_spend_records_the_live_worker_count_never_below_the_floor(self):
        others = ({"name": "firstboat-night", "kind": "captain", "state": "running", "task": None, "runs": []},
                  {"name": "firstboat-template", "kind": "template", "state": "running", "task": None, "runs": []},
                  {"name": "boat-9", "kind": "crew", "state": "stopped", "task": "t9", "runs": []})
        self.boats(6, *others)
        self.assertEqual("6\n", self.ok("live-workers"))
        out = self.ok("enter", "--words", "keep the lane busy")
        self.assertEqual("6", self.field("spend_max_concurrent_workers"))
        self.assertIn("Spend cap: 6 concurrent workers.", out)
        self.assertIn("  spend cap: 6 concurrent workers", out)
        for name, count in (("below", 1), ("empty", 0)):
            self.new_home(name)
            self.boats(count, *others)
            self.ok("enter", "--words", "quiet lane")
            self.assertEqual("4", self.field("spend_max_concurrent_workers"))
        self.new_home("explicit")
        self.boats(6)
        self.ok("enter", "--words", "hold it down", "--spend", "2")
        self.assertEqual("2", self.field("spend_max_concurrent_workers"))

    def test_the_dollars_of_the_away_period(self):
        out = self.ok("enter", "--spend", "2", "--limit", "1.5")
        self.assertIn("Spend limit: $1.50 of rented boat time.", out)
        self.assertIn("  spend limit: $1.50 of rented boat time while you are away", out)
        self.assertEqual({"workers": 2, "dollars": 1.5, "since": int(self.field("entered_epoch"))}, fb_afk_contract.away_caps())
        self.put(self.text().replace("spend_limit_dollars: 1.50", "spend_limit_dollars: much"))
        self.assertIn("an invalid spend limit", self.refused(1, "validate"))

    def test_no_record_and_a_damaged_one_cap_nothing(self):
        self.assertIsNone(fb_afk_contract.away_caps())
        self.put("version: 2\nspend_max_concurrent_workers: 1\n")
        self.assertIsNone(fb_afk_contract.away_caps())


if __name__ == "__main__":
    unittest.main()
