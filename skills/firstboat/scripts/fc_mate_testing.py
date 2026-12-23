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

fb_inbox.py and fb_wake.py are faked by a script that writes down each call, since other work owns the real ones:
CALLS is one JSON line per call, {"script", "argv", "home", "text"}. FAKE_INBOX_FAILS=1 makes the inbox refuse.
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = """
import json, os, sys
argv = sys.argv[1:]
text = sys.stdin.buffer.read().decode("utf-8", "replace") if argv[-1:] == ["-"] else ""
with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as out:
    out.write(json.dumps({"script": os.path.basename(sys.argv[0]), "argv": argv, "home": os.environ.get("FC_HOME", ""), "text": text}) + "\\n")
if os.path.basename(sys.argv[0]) == "inbox.py" and os.environ.get("FAKE_INBOX_FAILS"):
    print("inbox refused")
    sys.exit(1)
"""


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


class Bench(object):
    """A temp folder with a main home, the fakes, and a clean environment for the child processes."""

    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.calls_file = os.path.join(self.root, "calls.jsonl")
        self.main = self.home("main")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("FC_")}
        self.env.update(CLAUDE_CONFIG_DIR=os.path.join(self.root, "claude"), FAKE_CALLS=self.calls_file, GIT_CONFIG_GLOBAL=os.devnull,
                        FC_INBOX_SCRIPT=put(os.path.join(self.root, "fakes", "inbox.py"), FAKE),
                        FC_WAKE_SCRIPT=put(os.path.join(self.root, "fakes", "wake.py"), FAKE),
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

    def calls(self, script=None):
        return [call for call in map(json.loads, get(self.calls_file).splitlines()) if script in (None, call["script"])]
