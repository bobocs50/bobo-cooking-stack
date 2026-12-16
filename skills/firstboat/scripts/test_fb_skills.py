#!/usr/bin/env python3
"""A skill's own text may not hold `$` before a digit: Claude Code reads `$5` as the fifth argument of the call
(https://code.claude.com/docs/en/skills) and puts the call's words, or nothing, in its place. Write "5 dollars".
Checks every SKILL.md of the repo. Run `python test_fb_skills.py` (exit 0 or 1)."""

import glob
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.abspath(os.path.join(HERE, "..", ".."))


def hits(text):
    """(line number, text) of each `$<digit>` that is not escaped with a backslash."""
    return [(number, line.strip()[:80]) for number, line in enumerate(text.splitlines(), 1) if re.search(r"(?<!\\)\$\d", line)]


class Skills(unittest.TestCase):
    def test_no_skill_text_holds_a_dollar_before_a_digit(self):
        files = glob.glob(os.path.join(SKILLS, "*", "SKILL.md"))
        self.assertGreater(len(files), 5)
        found = []
        for path in sorted(files):
            with open(path, encoding="utf-8") as handle:
                found += ["%s:%d: %s" % (os.path.relpath(path, SKILLS), number, line) for number, line in hits(handle.read())]
        self.assertEqual(found, [])

    def test_the_check_sees_a_planted_one(self):
        self.assertEqual(hits("a\notherwise $5 in any\nok \\$5 and $ARGUMENTS and $x"), [(2, "otherwise $5 in any")])


if __name__ == "__main__":
    unittest.main()
