#!/usr/bin/env python3
"""The session that runs the crew is called firstboat in every text a person, a Copilot or a crewmate reads: never "first mate".
Fails on each "first mate" (any case), and each "Firstboat line" (the line of crew.md is named as it stands on disk, the "First mate:" line), in a file of the repo that is not one of the allowed places below.
Run `python test_fb_names.py` (exit 0 or 1)."""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
THIS = "skills/firstboat/scripts/test_fb_names.py"

# The allowed places. What machines read stays as it is on disk today, so that a crew.md, a brief or a Copilot window
# written before the rename goes on working.
ALLOWED = [
    # the "First mate:" line of crew.md and every pattern, fixture and page that names it (a colon follows the words)
    re.compile(r"first mate:", re.IGNORECASE),
    # the value fc_init.py prints in its JSON line for crew.md, which callers compare
    re.compile(r"\"first mate updated\""),
]
# The words of this very test.
SELF_ONLY = {THIS}


def files():
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
        for name in names:
            path = os.path.join(folder, name)
            yield os.path.relpath(path, ROOT).replace(os.sep, "/"), path


def offenders():
    found = []
    for rel, path in files():
        if rel in SELF_ONLY:
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(lines, 1):
            rest = line
            for allowed in ALLOWED:
                rest = allowed.sub("", rest)
            if re.search(r"first mate|Firstboat( line|:? look-alike)", rest, re.IGNORECASE):
                found.append("%s:%d: %s" % (rel, number, line.strip()[:100]))
    return found


class Names(unittest.TestCase):
    def test_no_text_calls_the_session_first_mate(self):
        self.assertEqual(offenders(), [])

    def test_the_check_sees_a_slip(self):
        """Without this the walk could silently find nothing."""
        self.assertGreater(len(list(files())), 50)
        self.assertTrue(re.search(r"first mate", "The First Mate says", re.IGNORECASE))
        self.assertTrue(re.search(r"Firstboat( line|:? look-alike)", "write its Firstboat line", re.IGNORECASE))


if __name__ == "__main__":
    unittest.main()
