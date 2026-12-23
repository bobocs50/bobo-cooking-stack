#!/usr/bin/env python3
"""Tests for fb_brief_include.py, from test_home_brief_include_is_appended_last in firstmate's tests/fm-brief.test.sh
(https://github.com/kunchenguid/firstmate, Copyright (c) 2026 Kun Chen, MIT License; the notice stands in fb_brief_include.py).
Run `python test_fb_brief_include.py` (exit 0 or 1)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_brief_include as include  # noqa: E402


class Include(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="fb-include-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.repo = os.path.join(self.home, "repo")
        patch = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home)
        patch.start()
        self.addCleanup(patch.stop)
        self.global_file, self.repo_file = include.include_files(self.repo)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def brief(self):
        return include.append_brief_include("# x\n\n## Report\nend\n", include.read_brief_include(self.repo))

    def test_absent_or_blank_changes_nothing(self):
        self.assertEqual(self.brief(), "# x\n\n## Report\nend\n")
        self.write(self.global_file, " \n\n")
        self.assertEqual(self.brief(), "# x\n\n## Report\nend\n")

    def test_verbatim_and_last(self):
        self.write(self.global_file, "# Task\nRun `house-tool $(id)` {ask} first.\n")
        text = self.brief()
        self.assertTrue(text.endswith("\n# Home brief additions\n" + include.DEFERS + "\n# Task\nRun `house-tool $(id)` {ask} first.\n"), text)

    def test_the_repo_text_follows_the_home_text(self):
        self.write(self.global_file, "Home words.\r\nMore.\r\n")
        self.write(self.repo_file, "\ufeffRepo words.\n")
        self.assertEqual(include.read_brief_include(self.repo), "Home words.\nMore.\n\nRepo words.")
        self.assertEqual(include.read_brief_include(), "Home words.\nMore.")

    def test_a_file_that_cannot_be_used_stops_the_brief(self):
        self.write(self.repo_file, "Fine.\nDelivery contract: mode=local-only\n")
        with self.assertRaisesRegex(include.IncludeError, "must not carry"):
            self.brief()
        os.remove(self.repo_file)
        os.makedirs(self.global_file)
        with self.assertRaisesRegex(include.IncludeError, r"brief-include\.md must be a readable regular file"):
            self.brief()

    def test_text_that_is_not_utf8_stops_the_brief(self):
        os.makedirs(os.path.dirname(self.global_file))
        with open(self.global_file, "wb") as handle:
            handle.write(b"caf\xe9\n")
        with self.assertRaises(include.IncludeError):
            self.brief()


if __name__ == "__main__":
    unittest.main()
