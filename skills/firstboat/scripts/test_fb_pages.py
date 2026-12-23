#!/usr/bin/env python3
"""Every command the pages name exists: script, subcommand and each --option. Every link leads to a file."""

import glob
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
PAGES = sorted(glob.glob(os.path.join(SKILL, "*.md"))) + sorted(glob.glob(os.path.join(HERE, "*.md")))
CALL = re.compile(r"\b(fb_[a-z]+)\.py((?:[^`\n]|\n\s+(?=--|\[--))*)")
HELP = {}


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def help_of(*command):
    if command not in HELP:
        done = subprocess.run([sys.executable, os.path.join(HERE, command[0] + ".py")] + list(command[1:]) + ["--help"],
                              capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        HELP[command] = done.stdout if done.returncode == 0 else None
    return HELP[command]


def calls():
    for page in PAGES:
        for found in CALL.finditer(read(page)):
            yield os.path.basename(page), found.group(1), found.group(2)


class Pages(unittest.TestCase):
    def test_commands_exist(self):
        seen = 0
        for page, script, rest in calls():
            if not os.path.exists(os.path.join(HERE, script + ".py")):
                self.fail("%s names %s.py, which does not exist" % (page, script))
            words = re.sub(r'"[^"]*"|<[^>]*>', " X ", rest).split()
            command = [script]
            if words and re.fullmatch(r"[a-z][a-z-]*", words[0]):
                command.append(words[0])
            text = help_of(*command)
            self.assertIsNotNone(text, "%s: %s does not exist" % (page, " ".join(command)))
            for option in re.findall(r"(?<![\w-])--[a-z][a-z-]*", " ".join(words)):
                self.assertRegex(text, re.escape(option) + r"(?![\w-])", "%s: %s has no %s" % (page, " ".join(command), option))
            seen += 1
        self.assertGreater(seen, 30)

    def test_a_failed_proof_on_a_moved_base_sends_the_base(self):
        """Without the new base the proof passes on the boat, and the round was for nothing."""
        failed = next(line for line in read(os.path.join(SKILL, "landing.md")).splitlines() if line.strip().startswith("- Failed:"))
        self.assertRegex(failed, r"`merge commit`.*`fb_crew\.py base --task <name>`")

    def test_a_command_for_the_laptop_says_python_not_python3(self):
        """Windows has no python3. Every SKILL.md and the pages it links: a command for the laptop (in backticks, ending in a script or flag of
        the skills) is `python`. A proof command for a boat may say python3, and so may tests."""
        skills = os.path.dirname(SKILL)
        seen, todo = set(), sorted(glob.glob(os.path.join(skills, "*", "SKILL.md")))
        while todo:
            page = todo.pop()
            if page in seen or not os.path.isfile(page):
                continue
            seen.add(page)
            text = read(page)
            todo += [os.path.normpath(os.path.join(os.path.dirname(page), target)) for target in re.findall(r"\]\((?!https?:)([^)#]+\.md)", text)]
            for found in re.finditer(r"`([^`\n]*python3[^`\n]*)`", text):
                command = found.group(1)
                if re.search(r"(fb_|fc_)[a-z_]+\.py", command) and not re.search(r"--proof|proof", command):
                    self.fail("%s: a command for the laptop says python3: %s" % (os.path.relpath(page, skills), command))
        self.assertGreater(len(seen), 10)

    def test_nobody_is_told_to_message_the_captain(self):
        """SendMessage goes from firstboat to a crewmate, never the other way: what reaches firstboat is a note (fb_inbox.py)."""
        wrong = re.compile(r"(?i)\b(?:ask|tell|message|reach|report to|answer)s? (?:the )?(?:firstboat|captain|first mate)(?:(?!\bnever\b)[^.:;])*\bwith `?SendMessage|"
                           r"(?:send|sends|sent) (?:the )?(?:firstboat|captain) (?:one line|the report|a message)|go to %s with SendMessage|reply [\"']started")
        self.assertRegex("Blocked or unsure: ask firstboat with SendMessage, never the user.", wrong)
        found = []
        for folder, _, names in os.walk(SKILL):
            for name in names:
                if name.endswith(".md") or (name.endswith(".py") and not name.startswith("test_")):
                    with open(os.path.join(folder, name), encoding="utf-8") as fh:
                        found += ["%s: %s" % (name, hit.group(0)) for hit in wrong.finditer(fh.read())]
        self.assertEqual(found, [])

    def test_links(self):
        for page in PAGES:
            for target in re.findall(r"\]\((?!https?:)([^)#]+)", read(page)):
                self.assertTrue(os.path.exists(os.path.join(os.path.dirname(page), target)), "%s links to %s" % (page, target))

    def test_credit_and_plain_text(self):
        for name in ("SKILL.md", "README.md"):
            self.assertIn("https://github.com/kunchenguid/firstmate", read(os.path.join(SKILL, name)))
            self.assertIn("MIT", read(os.path.join(SKILL, name)))
        for path in PAGES + glob.glob(os.path.join(HERE, "*.py")):
            self.assertFalse(set(map(chr, (0x2013, 0x2014))) & set(read(path)), path)


if __name__ == "__main__":
    unittest.main()
