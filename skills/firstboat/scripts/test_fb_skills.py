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

    def test_every_script_a_small_skill_names_exists(self):
        """`<skill>` is defined only in firstboat: the small skills reach its scripts through ${CLAUDE_SKILL_DIR}/../."""
        for name in ("ahoy", "afk", "bearings", "quiet", "stow"):
            with open(os.path.join(SKILLS, name, "SKILL.md"), encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("<skill>", text, name)
            found = re.findall(r"\$\{CLAUDE_SKILL_DIR\}/\.\./([a-z]+)/scripts/([a-z_]+\.py)", text)
            self.assertTrue(found, name)
            for folder, script in found:
                self.assertTrue(os.path.exists(os.path.join(SKILLS, name, "..", folder, "scripts", script)), (name, script))

    def test_ahoy_and_bearings_answer_for_both_places_and_the_others_stay_the_laptops(self):
        for name in ("ahoy", "bearings"):
            with open(os.path.join(SKILLS, name, "SKILL.md"), encoding="utf-8") as handle:
                text = handle.read()
            description = re.search(r"^description: (.*)$", text, re.M).group(1)
            self.assertTrue("firstboat" in description and "laptop" in description, name)
            self.assertIn("../firstboat/scripts/fb_task.py", text, name)
            self.assertNotIn("../firstclaude/", text, name)
        for name in ("afk", "quiet", "stow"):
            with open(os.path.join(SKILLS, name, "SKILL.md"), encoding="utf-8") as handle:
                text = handle.read()
            if name == "afk":   # the away record and its cap are for the boats too
                self.assertIn("fb_afk_launch.py\" enter", text)
                self.assertIn("fb_afk_return.py", text.split("## Coming back")[1])   # the return brief, which also ends the cap
            else:
                self.assertIn("no such mode", text, name)
            self.assertIn("../firstboat/scripts/fc_", text, name)
            self.assertNotIn("../firstclaude/", text, name)

    def test_no_shipped_file_names_the_two_dropped_commands(self):
        """One command per name for both crews: /ahoy and /bearings. (Written in parts so that this file does not hold them.)"""
        words = ["/firstboat" + "-ahoy", "/firstboat" + "-bearings", "skills/firstboat" + "-ahoy", "skills/firstboat" + "-bearings"]
        root = os.path.abspath(os.path.join(SKILLS, ".."))
        found = []
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for name in names:
                path = os.path.join(folder, name)
                try:
                    with open(path, encoding="utf-8") as handle:
                        text = handle.read()
                except (UnicodeDecodeError, OSError):
                    continue
                found += [os.path.relpath(path, root) for word in words if word in text]
        self.assertEqual(found, [])
        self.assertFalse(os.path.exists(os.path.join(SKILLS, "firstboat" + "-ahoy")))

    def test_every_skill_folder_is_in_the_plugin(self):
        import json
        with open(os.path.join(SKILLS, "..", ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
            listed = sorted(os.path.basename(path) for path in json.load(handle)["skills"])
        folders = sorted(os.path.basename(os.path.dirname(path)) for path in glob.glob(os.path.join(SKILLS, "*", "SKILL.md")))
        self.assertEqual(listed, folders)

    def test_firstboat_names_help_and_cost_and_its_readme_stays_short(self):
        with open(os.path.join(SKILLS, "firstboat", "SKILL.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('argument-hint: "[max N:] <order> | ahoy | help | cost"', text)
        self.assertIn('fb_task.py" help', text)
        self.assertIn('fb_boat.py" cost', text)
        for name in ("firstboat/README.md", "../README.md"):
            with open(os.path.join(SKILLS, name), encoding="utf-8") as handle:
                readme = handle.read()
            self.assertIn("/firstboat cost", readme, name)
            self.assertIn("/firstboat help", readme, name)
        with open(os.path.join(SKILLS, "firstboat", "README.md"), encoding="utf-8") as handle:
            prose = re.sub(r"```.*?```", "", handle.read(), flags=re.S)
        words = len(" ".join(line for line in prose.splitlines() if not line.strip().startswith(("|", "<", "[!["))).split())
        self.assertLess(words, 350, "README prose")
        for path in glob.glob(os.path.join(SKILLS, "*", "*.md")):   # a laptop command says python; a boat's brief says python3
            with open(path, encoding="utf-8") as handle:
                found = re.findall(r"(?m)^\s*python3 |`python3 [^`]*fb_", handle.read())
            self.assertEqual([], found, path)

    def test_the_check_sees_a_planted_one(self):
        self.assertEqual(hits("a\notherwise $5 in any\nok \\$5 and $ARGUMENTS and $x"), [(2, "otherwise $5 in any")])


if __name__ == "__main__":
    unittest.main()
