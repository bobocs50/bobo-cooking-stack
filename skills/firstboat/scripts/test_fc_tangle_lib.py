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
"""test_fc_tangle_lib.py - the worktree-tangle guard. Run: python test_fc_tangle_lib.py

Translated from the classification and the TANGLE line cases of firstmate's
tests/fm-tangle-guard.test.sh. Made-up git repos under a temp folder.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_tangle_lib as lib  # noqa: E402

FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, "-c", "user.name=fmtest", "-c", "user.email=fmtest@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                   stdin=subprocess.DEVNULL, capture_output=True, check=True)


def make_repo(path):
    """A fresh git repo on main with one commit and a local origin."""
    os.makedirs(path)
    git(path, "init", "-q", "-b", "main")
    git(path, "commit", "-q", "--allow-empty", "-m", "init")
    git(path, "clone", "-q", "--bare", path, path + ".origin.git")
    git(path, "remote", "add", "origin", path + ".origin.git")
    git(path, "fetch", "-q", "origin")
    git(path, "remote", "set-head", "origin", "main")
    return path


def test_lib_classification(tmp):
    print("-- a NAMED non-default branch is the tangle; the default branch and detached HEAD are healthy")
    repo = make_repo(os.path.join(tmp, "lib-repo"))
    branch = "fm/readme-restructure-d3"
    check("on the default branch is healthy", lib.fm_primary_tangle_branch(repo) is None)
    git(repo, "checkout", "-q", "-B", branch)
    check("on a feature branch is the tangle", lib.fm_primary_tangle_branch(repo) == branch)
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "--detach")
    check("detached HEAD on default is healthy", lib.fm_primary_tangle_branch(repo) is None)
    check("a folder that is no git repo is not a tangle and no error", lib.fm_primary_tangle_branch(tmp) is None and lib.tangle_line(tmp) is None)
    check("a folder that is gone is not a tangle and no error", lib.tangle_line(os.path.join(tmp, "gone")) is None)


def test_default_branch(tmp):
    print("-- the default branch: origin/HEAD, then a local main or master")
    repo = make_repo(os.path.join(tmp, "default-repo"))
    git(repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    check("origin/HEAD comes first", lib.fm_default_branch(repo) == "trunk", lib.fm_default_branch(repo))
    git(repo, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    check("then a local main", lib.fm_default_branch(repo) == "main")
    git(repo, "branch", "-m", "main", "master")
    check("then a local master", lib.fm_default_branch(repo) == "master")
    git(repo, "branch", "-m", "master", "work")
    check("without any of them there is none, and no alarm", lib.fm_default_branch(repo) is None and lib.tangle_line(repo) is None)


def test_tangle_line(tmp):
    print("-- the TANGLE line")
    repo = make_repo(os.path.join(tmp, "line repo"))
    check("no line on main", lib.tangle_line(repo) is None)
    git(repo, "checkout", "-q", "--detach")
    check("no line on a detached HEAD", lib.tangle_line(repo) is None)
    git(repo, "checkout", "-q", "-B", "fm/tangle-bb2")
    line = lib.tangle_line(repo) or ""
    check("the line names the branch and the way back", line.startswith("TANGLE: ") and "'fm/tangle-bb2'" in line and 'git -C "%s" checkout main' % repo in line, line)
    check("the line names the branch a boat would get", "A boat gets the branch the main checkout is on: now 'fm/tangle-bb2', not 'main'" in line, line)

    worktree = os.path.join(tmp, "line-fc-a")
    git(repo, "worktree", "add", "-q", worktree, "-b", "fc/a", "main")
    check("a linked worktree on its own task branch is no tangle", lib.fm_primary_tangle_branch(worktree) == "fc/a" and lib.tangle_line(worktree) is None)

    git(repo, "checkout", "-q", "-B", "develop")
    os.makedirs(os.path.join(repo, ".firstclaude"))
    with open(os.path.join(repo, ".firstclaude", "config.md"), "w", encoding="utf-8") as handle:
        handle.write("# Config\n\n| Key | Value |\n|---|---|\n| mode | local-only |\n| base | develop |\n")
    check("the base branch of config.md is healthy", lib.tangle_line(repo) is None, lib.tangle_line(repo))
    git(repo, "checkout", "-q", "fm/tangle-bb2")
    line = lib.tangle_line(repo) or ""
    check("and it is the branch to go back to", "(expected 'develop')" in line and line.count("checkout develop") == 1, line)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        test_lib_classification(tmp)
        test_default_branch(tmp)
        test_tangle_line(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
