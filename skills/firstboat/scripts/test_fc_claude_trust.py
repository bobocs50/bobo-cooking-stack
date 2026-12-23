#!/usr/bin/env python3
# Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""test_fc_claude_trust.py - the trust registration, run as its own process. Run: python test_fc_claude_trust.py

Translated from firstmate's tests/fm-claude-trust.test.sh and the --lab-home part of
tests/fm-live-lab.test.sh. Both halves of the contract are proven: a legitimate fresh
task worktree and a seeded home are trusted, and every out-of-scope path is REFUSED.
Made-up git repos and stores under a temp folder; the real ~/.claude.json is never
read or written. The two spawn cases are in test_fc_launch_trust.py.
"""

import json
import os
import subprocess
import sys
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_claude_trust as trust  # noqa: E402

SCRIPT = os.path.join(HERE, "fc_claude_trust.py")
APPROVED, SHOWN = trust.IMPORT_FLAGS
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % (detail,)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def git(cwd, *args):
    done = subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def init_commit(path):
    os.makedirs(path, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "commit", "-q", "--allow-empty", "-m", "init")


def git_worktree(project, worktree, branch):
    init_commit(project)
    git(project, "worktree", "add", "-q", "-b", branch, worktree)


class Place:
    """A project with one linked worktree plus an isolated Claude config directory."""

    def __init__(self, tmp, name):
        self.dir = os.path.join(tmp, name)
        self.project, self.worktree, self.config = (os.path.join(self.dir, part) for part in ("project", "wt", "claude-config"))
        self.store = os.path.join(self.config, ".claude.json")
        os.makedirs(self.config)
        git_worktree(self.project, self.worktree, "wt-" + name)

    def run(self, *args, home=None, cwd=None, **more):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.config, **more)
        env["HOME"] = env["USERPROFILE"] = home or self.config
        done = subprocess.run([sys.executable, SCRIPT] + list(args), env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, done.stdout + done.stderr

    def put(self, projects, **more):
        write(self.store, json.dumps(dict({"hasCompletedOnboarding": True, "projects": projects}, **more)))

    def entry(self, path, store=None):
        return read(store or self.store).get("projects", {}).get(trust.store_key(path), {})

    def trusted(self, path, store=None):
        return self.entry(path, store).get(trust.TRUST_FLAG) is True

    def trust_only(self, path):
        entry = self.entry(path)
        return entry.get(trust.TRUST_FLAG) is True and entry.get(APPROVED) is not True and entry.get(SHOWN) is not True


def read(store):
    if not os.path.exists(store):
        return {}
    with open(store, encoding="utf-8") as handle:
        return json.load(handle)


def text_of(path):
    with open(path, "rb") as handle:
        return handle.read()


def test_registration(tmp):
    print("-- a fresh task worktree is trusted, and its project root, without manufactured import consent")
    at = Place(tmp, "fresh")
    code, out = at.run(at.worktree, at.project)
    check("a fresh linked worktree is trusted, and the output says what", code == 0 and "trusted: " + at.worktree in out and "trusted (project root): " + at.project in out, out)
    check("both entries hold trust and no import consent", at.trust_only(at.worktree) and at.trust_only(at.project), read(at.store))
    check("no temporary store is left behind", os.listdir(at.config) == [".claude.json"], os.listdir(at.config))
    if os.name != "nt":
        check("a new store is readable by its user only", os.stat(at.store).st_mode & 0o777 == 0o600)
    code, out = at.run(at.worktree, at.project)
    check("a repeat registration is idempotent", code == 0 and len(read(at.store)["projects"]) == 2, out)

    print("-- the external-imports consent of the project entry")
    at = Place(tmp, "import-consent-carried")
    at.put({trust.store_key(at.project): {trust.TRUST_FLAG: True, APPROVED: True, SHOWN: True}})
    code, out = at.run(at.worktree, at.project)
    check("an explicit yes is carried to the worktree entry and kept", code == 0 and all(at.entry(p).get(f) is True for p in (at.worktree, at.project) for f in (trust.TRUST_FLAG, APPROVED, SHOWN)), out)

    at = Place(tmp, "project-decline")
    at.put({trust.store_key(at.project): {trust.TRUST_FLAG: True, APPROVED: False, SHOWN: True, "allowedTools": ["Read"]}})
    before = text_of(at.store)
    code, out = at.run(at.worktree, at.project)
    check("an explicit no refuses the registration, names the reason and the recovery", code == 1 and "declined external CLAUDE.md imports" in out and "approve the imports dialog interactively" in out, out)
    check("and the store is byte for byte unchanged", text_of(at.store) == before)

    at = Place(tmp, "project-default-flags")
    at.put({trust.store_key(at.project): {"allowedTools": [], "mcpServers": {}, trust.TRUST_FLAG: False, APPROVED: False, SHOWN: False}})
    code, out = at.run(at.worktree, at.project)
    check("the never-asked default pair is not a decline", code == 0 and at.trust_only(at.worktree) and at.trust_only(at.project), out)


def test_scope(tmp):
    print("-- every path outside the scope is refused and left untrusted")
    at = Place(tmp, "scope")

    def refused(label, words, target, *more, **options):
        code, out = at.run(target, *(more or (at.project,)), **options)
        check(label, code == 1 and words in out and "trusted:" not in out and not at.trusted(target), "exit %d: %s" % (code, out))

    refused("the primary checkout", "primary checkout", at.project)
    decoy = os.path.join(at.dir, "decoy")
    os.makedirs(os.path.join(decoy, ".git"))
    refused("the primary checkout, with an exported CDPATH", "primary checkout", at.project, CDPATH=decoy)
    inherited = {"GIT_DIR": git(at.worktree, "rev-parse", "--absolute-git-dir"), "GIT_WORK_TREE": at.project}
    refused("the primary checkout, with an inherited GIT_DIR and GIT_WORK_TREE", "primary checkout", at.project, **inherited)
    refused("the Claude config directory", "config directory", at.config)
    plain = os.path.join(at.dir, "plain")
    os.makedirs(plain)
    refused("a folder that is no git worktree", "not inside a git repository", plain)
    refused("a path that does not exist", "not an accessible directory", os.path.join(at.dir, "nope"))
    refused("the filesystem root", "filesystem root", os.path.abspath(os.sep))
    other = os.path.join(at.dir, "other-wt")
    git_worktree(os.path.join(at.dir, "other-project"), other, "wt-other")
    refused("a worktree of another project", "is not a worktree of project", other)
    sub = os.path.join(at.worktree, "sub")
    os.makedirs(sub)
    refused("a subdirectory of the worktree", "is not a worktree root", sub)
    home = os.path.join(at.dir, "home")
    git(at.project, "worktree", "add", "-q", "-b", "wt-home", home)
    refused("a home directory that every git check would accept", "home directory", home, home=home)
    code, out = at.run(home, at.project, home=os.path.join(at.dir, "elsewhere"))
    check("the same path is accepted once it is not the home", code == 0, out)
    code, out = at.run()
    check("no argument: usage, exit 2", code == 2 and "usage:" in out, out)

    print("-- a project argument that is itself a linked worktree resolves to the primary checkout")
    at = Place(tmp, "nested-project")
    linked = os.path.join(at.dir, "proj-wt")
    git(at.project, "worktree", "add", "-q", "-b", "wt-proj-wt", linked)
    code, out = at.run(at.worktree, linked)
    check("the primary checkout is registered, not the linked one", code == 0 and at.trust_only(at.project) and not at.trusted(linked), out)


def test_store(tmp):
    print("-- the store")
    at = Place(tmp, "relative-config")
    code, out = at.run(at.worktree, at.project, cwd=at.dir)
    check("the control run is accepted", code == 0, out)
    env = dict(os.environ, CLAUDE_CONFIG_DIR=".claude-work", HOME=at.dir, USERPROFILE=at.dir)
    done = subprocess.run([sys.executable, SCRIPT, at.worktree, at.project], env=env, cwd=at.dir, capture_output=True, text=True)
    check("a relative CLAUDE_CONFIG_DIR is refused and nothing is made", done.returncode == 1 and "'.claude-work' is a relative path" in done.stderr and not os.path.exists(os.path.join(at.dir, ".claude-work")), done.stderr)
    env.pop("CLAUDE_CONFIG_DIR")
    done = subprocess.run([sys.executable, SCRIPT, at.worktree, at.project], env=env, capture_output=True, text=True)
    check("without CLAUDE_CONFIG_DIR the store is .claude.json in the home folder", done.returncode == 0 and at.trusted(at.worktree, os.path.join(at.dir, ".claude.json")), done.stderr)

    at = Place(tmp, "preserve")
    at.put({"/other/path": {trust.TRUST_FLAG: False, "allowedTools": ["Bash"]}, trust.store_key(at.project): {trust.TRUST_FLAG: False, "allowedTools": ["Read"]}},
           numStartups=7, big=12345678901234567890, note="caf\u00e9 \U0001f6a2", cut="half \ud83d")
    old = read(at.store)
    code, out = at.run(at.worktree, at.project)
    new = read(at.store)
    check("every other key and entry is kept, and only the trust field of the project entry changed", code == 0 and list(new) == list(old) and all(new[k] == old[k] for k in old if k != "projects")
          and new["projects"]["/other/path"] == old["projects"]["/other/path"] and at.entry(at.project) == {trust.TRUST_FLAG: True, "allowedTools": ["Read"]}, out)
    raw = text_of(at.store).decode("utf-8")
    check("written as Claude Code writes it: two spaces, plain letters", raw.startswith('{\n  "hasCompletedOnboarding": true,') and "caf\u00e9 \U0001f6a2" in raw and "half \\ud83d" in raw, raw[:200])

    for name, text in (("corrupt", "not json\n"), ("a list", "[]\n"), ("projects is a list", '{"projects": []}\n'), ("NaN", '{"a": NaN}\n')):
        write(at.store, text)
        code, out = at.run(at.worktree, at.project)
        check("a store that is %s is refused and left alone" % name, code == 1 and "could not record trust" in out and text_of(at.store) == text.encode() and os.listdir(at.config) == [".claude.json"], out)

    if hasattr(os, "getuid"):
        at = Place(tmp, "symlink-owned")
        target = os.path.join(at.dir, "dotfiles", ".claude.json")
        write(target, '{"numStartups": 3, "projects": {}}')
        os.symlink(target, at.store)
        code, out = at.run(at.worktree, at.project)
        check("a store linked to this user's own file is followed, and the link stays", code == 0 and os.path.islink(at.store) and at.trusted(at.worktree, target) and read(target)["numStartups"] == 3 and os.listdir(os.path.dirname(target)) == [".claude.json"], out)
    if hasattr(os, "getuid") and os.getuid() != 0:   # root would own /etc/passwd, which stands in for another user's file
        at = Place(tmp, "symlink-foreign")
        os.symlink("/etc/passwd", at.store)
        code, out = at.run(at.worktree, at.project)
        check("a store linked to another user's file is refused by its real name", code == 1 and "'/etc/passwd' is not owned by this user" in out, out)


def test_moved(tmp):
    print("-- a store that another session changes meanwhile is not overwritten")
    store = os.path.join(tmp, "moved", ".claude.json")
    write(store, '{"n": 0}')
    real, times = trust.dump, []

    def another_session(limit):
        def dump(root):
            if len(times) < limit:
                times.append(1)
                write(store, '{"n": %d}' % len(times))
            return real(root)
        return dump

    with mock.patch.object(trust, "dump", another_session(1)):
        trust.record(store, "worktree", "/w", "/p")
    check("one move: tried again on the new content", read(store)["n"] == 1 and sorted(read(store)["projects"]) == ["/p", "/w"], read(store))
    write(store, '{"n": 0}')
    times.clear()
    try:
        with mock.patch.object(trust, "dump", another_session(9)):
            trust.record(store, "worktree", "/w", "/p")
        said = ""
    except trust.StoreError as error:
        said = str(error)
    check("a second move refuses, and the other session's content stands", "was modified while trust was being recorded" in said and read(store) == {"n": 2} and os.listdir(os.path.dirname(store)) == [".claude.json"], said)


def seed_secondmate_home(home, name, shape="clone"):
    if shape == "worktree":
        git_worktree(home + ".src", home, "sm-" + name)
    else:
        init_commit(home)
    for folder in ("bin", "data", "state", "config", "projects"):
        os.makedirs(os.path.join(home, folder))
    write(os.path.join(home, "AGENTS.md"), "# Firstmate\n")
    write(os.path.join(home, ".fm-secondmate-home"), name + "\n")


def test_secondmate_home(tmp):
    print("-- secondmate homes: trusted on their seed alone, and trust-only")
    at = Place(tmp, "sm")

    def home(label, name, shape="clone"):
        path = os.path.join(at.dir, label)
        seed_secondmate_home(path, name, shape)
        return path

    def run(path, name, **options):
        return at.run("--secondmate-home", path, name, **options)

    def refused(label, words, path, name, **options):
        code, out = run(path, name, **options)
        check(label, code == 1 and words in out and not at.trusted(path), "exit %d: %s" % (code, out))

    for shape in ("clone", "worktree"):
        path = home("home-" + shape, "n1", shape)
        code, out = run(path, "n1")
        check("a seeded home (%s) is trusted, with no import flag" % shape, code == 0 and at.entry(path) == {trust.TRUST_FLAG: True} and "project root" not in out, out)
    plain = os.path.join(at.dir, "plain")
    os.makedirs(plain)
    refused("a plain directory", "no .fm-secondmate-home marker", plain, "plain-n1")
    path = home("checkout", "checkout-n1")
    os.remove(os.path.join(path, ".fm-secondmate-home"))
    refused("a checkout that was never seeded", "no .fm-secondmate-home marker", path, "checkout-n1")
    refused("a home seeded for another secondmate", "'other-n1'", home("other-mate", "other-n1"), "wanted-n1")
    if hasattr(os, "getuid"):
        path = home("linked-marker", "linked-n1")
        write(os.path.join(at.dir, "planted-id"), "linked-n1\n")
        os.remove(os.path.join(path, ".fm-secondmate-home"))
        os.symlink(os.path.join(at.dir, "planted-id"), os.path.join(path, ".fm-secondmate-home"))
        refused("a marker that is a symlink", "symlink", path, "linked-n1")
        path = home("escaping", "escaping-n1")
        os.makedirs(os.path.join(at.dir, "elsewhere"))
        os.rmdir(os.path.join(path, "projects"))
        os.symlink(os.path.join(at.dir, "elsewhere"), os.path.join(path, "projects"))
        refused("an operational directory outside the home", "outside the home", path, "escaping-n1")
    path = home("user-home", "userhome-n1")
    refused("the user's home directory, seeded or not", "home directory", path, "userhome-n1", home=path)
    code, out = run(path, "userhome-n1")
    check("the same seeded home is accepted once it is not the home", code == 0, out)
    path = home("wrong-mode", "mode-n1")
    code, out = at.run(path, path)
    check("worktree mode still refuses a secondmate home", code == 1 and "primary checkout" in out and not at.trusted(path), out)


def test_lab_home(tmp):
    print("-- lab homes: only a marked primary checkout")
    at = Place(tmp, "lab")

    def lab(path, marked=True):
        write(os.path.join(path, "AGENTS.md"), "# Firstmate\n")
        os.makedirs(os.path.join(path, "bin"))
        if marked:
            write(os.path.join(path, ".fm-lab-home"), "fm-lab-home v1\n")
        return path

    home = os.path.join(at.dir, "home")
    init_commit(home)
    lab(home)
    code, out = at.run("--lab-home", home)
    check("a marked lab primary checkout is trusted, trust-only", code == 0 and at.entry(home) == {trust.TRUST_FLAG: True}, out)
    plain = os.path.join(at.dir, "plain")
    init_commit(plain)
    code, out = at.run("--lab-home", lab(plain, marked=False))
    check("an unmarked checkout is refused", code == 1 and "carries no lab-home marker" in out, out)
    code, out = at.run("--lab-home", lab(at.worktree))
    check("a linked worktree is refused", code == 1 and "is a linked worktree" in out, out)
    if hasattr(os, "getuid"):
        marker = os.path.join(home, ".fm-lab-home")
        os.remove(marker)
        os.symlink(os.path.join(at.worktree, ".fm-lab-home"), marker)
        code, out = at.run("--lab-home", home)
        check("a symlinked marker is refused", code == 1 and "is a symlink" in out, out)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        for test in (test_registration, test_scope, test_store, test_moved, test_secondmate_home, test_lab_home):
            test(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
