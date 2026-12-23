#!/usr/bin/env python3
"""Tests for fb_dispatch_lib.py, after firstmate's tests/fm-dispatch-resolve.test.sh (https://github.com/kunchenguid/firstmate,
Copyright (c) 2026 Kun Chen, MIT License; the notice stands in fb_dispatch_lib.py). No key of this computer is read.
Run `python test_fb_dispatch_lib.py` (exit 0 or 1)."""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_dispatch_lib as lib  # noqa: E402

BOTH = ("typesafe", "openrouter")


class Env(unittest.TestCase):
    def test_one_key_of_an_env_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, ".env")
            self.assertEqual(lib.fmx_env_get("A", path), "")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write("# A=no\nA=old\r\n  export A = no\n export A=\"new one\" \r\nB='x\nAB=1\nC=\n")
            self.assertEqual([lib.fmx_env_get(key, path) for key in "ABCD"], ["new one", "'x", "", ""])


class Heading(unittest.TestCase):
    TEXT = "# T\n## Ask\none\n```\n## Steps\n# not a heading\n```\n### deeper\n~~~\n```\n~~~\n## Steps\ntwo\n\n# Next\nthree\n"

    def test_a_section_ends_at_the_next_heading_outside_a_fence(self):
        self.assertEqual(lib.fm_brief_heading_body(self.TEXT, "## Ask"), "one\n```\n## Steps\n# not a heading\n```\n### deeper\n~~~\n```\n~~~")
        self.assertEqual(lib.fm_brief_heading_body(self.TEXT, "## Steps"), "two")
        self.assertEqual(lib.fm_brief_heading_body(self.TEXT.replace("\n", "\r\n"), "# Next"), "three")
        self.assertFalse(lib.fm_brief_heading_present(self.TEXT, "## Step"))
        self.assertEqual(lib.fm_brief_heading_body(self.TEXT, "## Step"), "")


class CredentialSource(unittest.TestCase):
    def test_a_declaration_never_holds_a_key(self):
        good = {"source": "macos-keychain", "service": "s"}
        self.assertEqual(lib.fm_credsrc_check({"typesafe": dict(good, account="a"), "openrouter": good}, BOTH), "")
        for doc, words in (([], "must be an object keyed by provider"), ({"openai": good}, "unknown provider openai (expected typesafe or openrouter)"),
                           ({"typesafe": "k"}, "must be an object with a source"), ({"typesafe": {}}, "needs a source"),
                           ({"typesafe": {"source": "file"}}, "source must be one of macos-keychain"),
                           ({"typesafe": dict(good, key="SECRET")}, "unknown field key"), ({"typesafe": dict(good, service="")}, "service must be"),
                           ({"typesafe": dict(good, account="a\n")}, "account must be")):
            said = lib.fm_credsrc_check(doc, BOTH)
            self.assertIn(words, said)
            self.assertNotIn("SECRET", said)

    def test_the_keychain_read(self):
        with mock.patch.object(sys, "platform", "linux"):
            self.assertFalse(lib.fm_credsrc_supported("macos-keychain"))
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(lib.shutil, "which", return_value="/usr/bin/security"):
            self.assertTrue(lib.fm_credsrc_supported("macos-keychain"))
            self.assertFalse(lib.fm_credsrc_supported("file"))
        for code, key in ((0, "the-key"), (44, "")):
            done = subprocess.CompletedProcess([], code, b"the-key\n")
            with mock.patch.object(lib.subprocess, "run", return_value=done) as run:
                self.assertEqual(lib.fm_credsrc_read({"service": "s", "account": "a"}, {"PATH": "x"}), key)
            self.assertEqual(run.call_args.args[0], ["security", "find-generic-password", "-s", "s", "-a", "a", "-w"])
            self.assertEqual((run.call_args.kwargs["env"], run.call_args.kwargs["timeout"]), ({"PATH": "x"}, 5))


class Quota(unittest.TestCase):
    def snapshot(self, schema=5, **row):
        one = {"scope": "all_models", "status": "known", "effectivePercentRemaining": 5, "runway": {"status": "through_reset"}}
        return {"schemaVersion": schema, "providers": [dict({"provider": "codex", "quotaSemantics": {"status": "known", "effectiveAvailability": [dict(one, **row)]}},
                                                            **({"accountKey": "default"} if schema == 6 else {}))]}

    def test_a_snapshot_is_checked_whole(self):
        for good in (self.snapshot(), self.snapshot(6), {"schemaVersion": 5, "providers": []}):
            self.assertTrue(lib.fm_quota_json_valid(good))
        twice = self.snapshot()
        twice["providers"] *= 2
        keyless = self.snapshot(6)
        del keyless["providers"][0]["accountKey"]
        for bad in (None, [], self.snapshot(4), twice, keyless, self.snapshot(scope=" x"), self.snapshot(effectivePercentRemaining=101),
                    self.snapshot(effectivePercentRemaining="5"), self.snapshot(runway={"status": "soon"}), self.snapshot(status="unknown")):
            self.assertFalse(lib.fm_quota_json_valid(bad), bad)

    def test_a_candidate_binds_to_its_own_account(self):
        self.assertEqual([lib.quota_lane(*pair) for pair in (("codex", "x"), ("pi", "codex-native/a"), ("pi-signed", "work/a"), ("pi", None), ("claude", "a/b"))],
                         ["codex-home", "codex-home", "work", "", ""])
        rows = [{"provider": "codex", "accountKey": key} for key in ("default", "work")]
        self.assertEqual(lib.quota_row({"schemaVersion": 6, "providers": rows}, "codex", "work"), rows[1])
        self.assertEqual(lib.quota_row({"schemaVersion": 6, "providers": rows}, "codex", "codex-home"), rows[0])
        self.assertIsNone(lib.quota_row({"schemaVersion": 6, "providers": rows[1:]}, "codex", "codex-home"))
        self.assertEqual(lib.quota_row({"schemaVersion": 5, "providers": rows[1:]}, "codex", "x"), rows[1])


if __name__ == "__main__":
    unittest.main()
