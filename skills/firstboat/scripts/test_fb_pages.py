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
        wrong = re.compile(r"(?i)\b(?:ask|tell|message|reach|report to|answer)s? (?:the )?(?:firstboat|captain)(?:(?!\bnever\b)[^.:;])*\bwith `?SendMessage|"
                           r"(?:send|sends|sent) (?:the )?(?:firstboat|captain) (?:one line|the report|a message)|go to %s with SendMessage|reply [\"']started")
        self.assertRegex("Blocked or unsure: ask firstboat with SendMessage, never the user.", wrong)
        found = []
        for folder, _, names in os.walk(SKILL):
            for name in names:
                if name.endswith(".md") or (name.endswith(".py") and not name.startswith("test_")):
                    with open(os.path.join(folder, name), encoding="utf-8") as fh:
                        found += ["%s: %s" % (name, hit.group(0)) for hit in wrong.finditer(fh.read())]
        self.assertEqual(found, [])

    def test_the_watch_pages_name_the_exit_codes_of_the_scripts(self):
        import fb_watch
        import fc_watch
        text = read(os.path.join(SKILL, "laptop-watch.md"))
        listed = dict(re.findall(r"`(\d\d)` ([a-z-]+)\.", next(line for line in text.splitlines() if line.startswith("Exit codes:"))))
        self.assertEqual({str(code): name for name, code in fc_watch.EXIT.items()}, listed)
        rows = {row.group(1): row.group(0) for row in re.finditer(r"^\| `([a-z-]+)` \|.*$", text, re.M)}
        self.assertEqual(set(fc_watch.EXIT), set(rows), "one row for each event")
        for name, row in rows.items():
            self.assertLessEqual(set(re.findall(r"Exit (\d+)", row)), {str(fc_watch.EXIT[name])}, name)
        found = {}
        for codes, names in re.findall(r"^\| (\d\d(?:, \d\d)*) \| ((?:`[a-z]+`(?:, )?)+)", read(os.path.join(SKILL, "watch.md")), re.M):
            found.update(zip(re.findall(r"[a-z]+", names), map(int, codes.split(", "))))
        self.assertEqual(fb_watch.EXIT, found)

    def test_the_pages_send_each_event_where_the_dispatch_does(self):
        import fc_branch_dispatch as dispatch
        table = [[cell.strip() for cell in line.strip("|").split("|")] for line in read(os.path.join(SKILL, "supervision.md")).splitlines() if line.startswith("| ")][1:]
        here = {name: (row[1], row[2]) for row in table for name in re.findall(r"`([a-z-]+)`", row[0]) if name != "timeout"}
        self.assertEqual({name for name, (now, _) in here.items() if now == "the session"}, set(dispatch.KINDS))
        self.assertEqual({name for name, (now, _) in here.items() if now == "you"}, set(dispatch.CHECKS + dispatch.DECISIONS + dispatch.INBOX))
        self.assertEqual({name for name, (_, away) in here.items() if away == "you"}, set(dispatch.INBOX))
        for page, mine in (("watch.md", ("question", "limit", "unread", "check")), ("laptop-watch.md", ("dialog", "pr", "low-memory", "doorbell", "unread", "check"))):
            line = next(line for line in read(os.path.join(SKILL, page)).splitlines() if "supervision host takes the routine events first" in line)
            for name in mine:
                self.assertIn("`%s`" % name, line, page)

    def test_a_user_who_wants_to_look_gets_the_live_window(self):
        """Not the boat's desktop: that is only for what needs the desktop itself."""
        view = read(os.path.join(os.path.dirname(SKILL), "firstboat-view", "SKILL.md"))
        step = next(line for line in read(os.path.join(SKILL, "SKILL.md")).splitlines() if line.startswith("3. **The user wants to look**"))
        for text in (step, view):
            for asked in ("I want to look", "show me boat-2", "open the view"):
                self.assertIn(asked, text)
            self.assertIn("`Alt+2` in WezTerm, `2` in the normal terminal", text)
            self.assertIn("only for what needs the desktop itself: a login, a dialog, the template, a browser running on the boat, "
                          "the night boat's page, or when the user says the word desktop", text)
        self.assertLess(step.index("`fb_view.py`"), step.index("`fb_boat.py view"))

    def test_the_pages_say_how_a_dialog_is_answered(self):
        """Neither the live window nor the desktop's own terminal takes a key: a new terminal on the boat does."""
        watch, details = read(os.path.join(SKILL, "watch.md")), read(os.path.join(SKILL, "details.md"))
        for text in (watch.split("## A dialog for the user\n")[1].split("\n## ")[0], details.split("## How to look at a boat\n")[1].split("\n## ")[0], help_of("fb_view")):
            text = " ".join(text.split())
            self.assertRegex(text, r"live (window|view)('s input line)? (cannot answer a dialog|sends text only)")
            self.assertRegex(text, r"(?i)opens? a new terminal")
        self.assertRegex(watch.split("## A refused login\n")[1].split("\n## ")[0], "new terminal")

    def test_the_readmes_and_details_say_the_same_about_looking(self):
        details = read(os.path.join(SKILL, "details.md")).split("## How to look at a boat\n")[1].split("\n## ")[0]
        self.assertLess(details.index("live window"), details.index("desktop"))
        self.assertIn("`Alt+2` in WezTerm, `2` in the normal terminal", details)
        self.assertIn("only for what needs the desktop itself", details)
        self.assertNotIn("to show you `boat-2`. It opens the boat's desktop", details)
        readme = read(os.path.join(SKILL, "README.md"))
        self.assertIn("This is what you get when you want to look", readme)
        self.assertIn("or when you say the word desktop", readme)
        root = read(os.path.join(os.path.dirname(os.path.dirname(SKILL)), "README.md"))
        self.assertIn("I want to look", root)
        self.assertIn("or when you say desktop", root)

    def test_no_boats_leads_with_the_setup_and_not_with_the_laptop(self):
        """2026-12-27: the user asked for boats, ready was false, and firstboat opened terminals on the laptop."""
        rule = next(line for line in read(os.path.join(SKILL, "SKILL.md")).splitlines() if line.startswith("**No boats.**"))
        asked = rule.split("The order did not ask for boats")[0]
        for words in ("`fb_boat.py ready`", "does not move to the laptop", "one step at a time", "`step`", "with their own hands", "ask nothing else",
                      "only when the user says so or the order named it", '"Onboarding"'):
            self.assertIn(words, asked)
        self.assertNotIn("every task runs on the laptop", asked)

    def test_the_setup_stands_in_one_place_and_the_pages_point_to_it(self):
        import fb_boat
        setup = read(os.path.join(SKILL, "boats.md")).split("## Onboarding\n")[1].split("\n## ")[0]
        for step in ("install", "sign-in", "adopt", "template"):
            self.assertIn("| `%s` |" % step, setup)
        for system in ("posix", "nt"):
            self.assertIn(fb_boat.install_command(system), setup)
        for words in ("terminal of their own", "`boat onboard`", "/login", "$20", "`fb_boat.py template-adopt`", "`fb_boat.py template-make`", "first boat"):
            self.assertIn(words, setup)
        self.assertFalse(set(";") & set(setup))
        link = '[boats.md](boats.md#onboarding)'
        self.assertIn(link, next(line for line in read(os.path.join(SKILL, "SKILL.md")).splitlines() if line.startswith("3. First use on this laptop")))
        self.assertIn(link, read(os.path.join(SKILL, "README.md")).split("## Install\n")[1])
        self.assertIn(link, read(os.path.join(SKILL, "details.md")))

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
