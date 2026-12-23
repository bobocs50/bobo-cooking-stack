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

fc_mate_testing.py - what the secondmate tests share (from tests/secondmate-helpers.sh). Holds no test itself.

fb_inbox.py and fb_wake.py are the real ones: Bench.notes() and Bench.rings() read what they left on disk. Only a test that
needs a broken delivery puts a stand-in before the inbox (Bench.broken): FAKE_INBOX_FAILS=1 makes it refuse,
FAKE_INBOX_WAITS=<file> lets the real inbox take the note and then waits until that file is there.
CALLS is one JSON line per start of the fake claude, {"script", "argv", "home", "text"}.
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_wake  # type: ignore[import-not-found]  # noqa: E402

BROKEN = """
import os, subprocess, sys, time
text, hold, fails = sys.stdin.buffer.read(), os.environ.get("FAKE_INBOX_WAITS"), os.environ.get("FAKE_INBOX_FAILS")
code = 0
if hold or not fails:
    code = subprocess.run([sys.executable, %r] + sys.argv[1:], input=text).returncode
while hold and not os.path.exists(hold):
    time.sleep(0.02)
if fails:
    print("inbox refused")
    code = 1
sys.exit(code)
""" % os.path.join(HERE, "fb_inbox.py")


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return path


def get(path):
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()

TERMINAL = "#!/bin/sh\nwhile [ \"$1\" != \"-e\" ]; do shift; done\nshift\nexec \"$@\"\n"
CLAUDE = """#!%s
import json, os, sys, time
with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as out:
    out.write(json.dumps({"script": "claude", "argv": sys.argv[1:], "home": os.environ.get("FC_HOME", ""), "text": os.getcwd()}) + "\\n")
time.sleep(120)
""" % sys.executable


class Bench(object):
    """A temp folder with a main home, the fakes, and a clean environment for the child processes."""

    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.calls_file = os.path.join(self.root, "calls.jsonl")
        self.main = self.home("main")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("FC_")}
        self.env.update(CLAUDE_CONFIG_DIR=os.path.join(self.root, "claude"), FAKE_CALLS=self.calls_file, GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def home(self, name):
        home = os.path.join(self.root, name)
        for folder in ("data", "state", "config", "projects"):
            os.makedirs(os.path.join(home, folder), exist_ok=True)
        return home

    def bind(self, home, mate, parent=None):
        """What seeding leaves in a mate's home: the marker and the parent record."""
        put(os.path.join(home, ".fc-secondmate-home"), mate + "\n")
        put(os.path.join(home, ".fc-secondmate-parent"),
            "schema=fc-secondmate-parent.v1\nroute=local\nparent_home=%s\n" % (parent or self.main))
        return home

    def mate(self, mate, name=None):
        return self.bind(self.home(name or mate), mate)

    def run(self, script, *args, home=None, stdin=None, cwd=None, **env):
        """(exit code, the JSON record or None, stdout + stderr)."""
        child = dict(self.env, **env)
        if home:
            child["FC_HOME"] = home
        done = subprocess.run([sys.executable, os.path.join(HERE, script)] + [str(a) for a in args], env=child, cwd=cwd or self.root,
                              input=(stdin or "").encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        out = done.stdout.decode("utf-8", "replace")
        try:
            record = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            record = None
        return done.returncode, record, out + done.stderr.decode("utf-8", "replace")

    def broken(self, **env):
        """The environment for a delivery that fails or hangs: FAKE_INBOX_FAILS, FAKE_INBOX_WAITS."""
        return dict(env, FC_INBOX_SCRIPT=put(os.path.join(self.root, "fakes", "inbox.py"), BROKEN))

    def notes(self, home):
        """The notes in the mailbox of a home, oldest first, as fb_inbox.py saved them."""
        folder = os.path.join(home, ".firstclaude", "inbox")
        names = sorted(name for name in os.listdir(folder) if name.endswith(".json")) if os.path.isdir(folder) else []
        return [json.loads(get(os.path.join(folder, name))) for name in names]

    def rings(self, home):
        """[(kind, key, payload)] of the rows in a home's wake queue."""
        return [(row["kind"], row["key"], row["payload"]) for row in fb_wake.read_rows(os.path.join(home, ".firstclaude"))]

    def calls(self, script=None):
        return [call for call in map(json.loads, get(self.calls_file).splitlines()) if script in (None, call["script"])]

    def git(self, folder, *args):
        return subprocess.run(["git", "-C", folder] + list(args), env=self.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding="utf-8").stdout.strip()

    def repo(self, name, files):
        """A git repo with one commit."""
        folder = self.path(name)
        for path, text in files.items():
            put(os.path.join(folder, path), text)
        self.git(folder, "init", "-q", "-b", "main")
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "-m", "start")
        return folder

    def skill(self):
        """The repo secondmate homes are made from."""
        folder = self.repo("code", {"skills/firstboat/SKILL.md": "the page\n", ".gitignore": ".fc-secondmate-home\n.fc-secondmate-parent\n"})
        self.env["FC_ROOT_OVERRIDE"] = folder
        return folder

    def project(self, name, mode="direct-PR", remote=True):
        """A registered project with an origin and a landing mode."""
        source = self.repo("src-" + name, {"README.md": name + "\n"})
        folder = self.path("work", name)
        os.makedirs(os.path.dirname(folder), exist_ok=True)
        subprocess.run(["git", "clone", "-q", source, folder], env=self.env, check=True)
        if not remote:
            self.git(folder, "remote", "remove", "origin")
        if mode:
            put(os.path.join(folder, ".firstclaude", "config.md"), "# Config\n\n| Key | Value |\n|---|---|\n| mode | %s |\n" % mode)
        with open(os.path.join(self.main, "projects.md"), "a", encoding="utf-8") as handle:
            handle.write("- %s `%s` - the %s app (added 2026-01-01)\n" % (name, folder, name))
        return folder

    def terminal(self):
        """A fake xterm and a fake claude, first on PATH."""
        folder = self.path("bin")
        for name, text in (("xterm", TERMINAL), ("claude", CLAUDE)):
            os.chmod(put(os.path.join(folder, name), text), 0o755)
        self.env.update(PATH=folder + os.pathsep + self.env["PATH"], DISPLAY=":0")
