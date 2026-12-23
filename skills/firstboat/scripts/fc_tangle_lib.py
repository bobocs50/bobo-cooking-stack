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
"""fc_tangle_lib.py - the worktree-tangle guard: is a main checkout stranded on a task branch?
Translated from firstmate's bin/fm-tangle-lib.sh; tangle_line is the TANGLE line of its bin/fm-bootstrap.sh.

The PRIMARY checkout of a project (the repo root the user works in) is a normal
checkout on a real branch, normally the default branch, main. The "worktree
tangle" failure mode is a crewmate branching and committing in the primary
checkout instead of its own disposable worktree, stranding the primary on a
feature branch.

fm_primary_tangle_branch detects exactly that and nothing else: a NAMED,
non-default branch checked out in the given root. It is deliberately silent for
every legitimate state: the primary on its default branch, and detached HEAD.

Two things differ in firstboat, both in tangle_line and not in the two fm_ functions:
  - firstboat's linked worktrees sit on named branches (firstmate's sit at a
    detached HEAD), so a linked worktree is never a tangle;
  - a project can name its base branch in .firstclaude/config.md; a checkout on
    that branch is healthy too, and it is the branch to go back to.

Read-only: it asks git and changes nothing. Python 3, standard library only.
"""

import os
import subprocess

GIT_TIMEOUT_S = 30


def _git(folder, *args):
    """stdout of git in the folder, stripped, or None when git failed or did not run."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        env.pop(name, None)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(["git", "-C", folder] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=GIT_TIMEOUT_S, env=env, creationflags=flags)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def fm_default_branch(folder):
    """The default branch name of the git repo at the folder: prefer origin/HEAD, then a local main or master. None without one."""
    ref = _git(folder, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if ref:
        return ref[len("origin/"):] if ref.startswith("origin/") else ref
    for branch in ("main", "master"):
        if _git(folder, "show-ref", "--verify", "--quiet", "refs/heads/" + branch) is not None:
            return branch
    return None


def fm_primary_tangle_branch(root):
    """The offending branch when the checkout at root is on a NAMED branch that is not its default branch.
    None for every healthy state: not a git work tree, detached HEAD, or already on the default branch."""
    if _git(root, "rev-parse", "--is-inside-work-tree") is None:
        return None
    current = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if not current:
        return None
    default = fm_default_branch(root)
    if default is None or current == default:
        return None
    return current


def _is_linked_worktree(root):
    """A linked worktree has its own git dir and shares the common dir of the primary checkout."""
    found = [_git(root, "rev-parse", what) for what in ("--git-dir", "--git-common-dir")]
    if None in found:
        return False
    own, common = (os.path.normcase(os.path.realpath(os.path.join(root, path))) for path in found)
    return own != common


def _configured_base(root):
    """The base branch named in the project's .firstclaude/config.md, or None."""
    import fc_land  # type: ignore[import-not-found]

    try:
        return fc_land.read_config(root)["base"]
    except fc_land.LandError:
        return None


def tangle_line(root):
    """The warning for a main checkout left on a task branch, or None when it is healthy."""
    tangle_branch = fm_primary_tangle_branch(root)
    if tangle_branch is None or _is_linked_worktree(root):
        return None
    tangle_default = _configured_base(root) or fm_default_branch(root) or "main"
    if tangle_branch == tangle_default:
        return None
    return ("TANGLE: primary checkout on feature branch '%s' (expected '%s'); the work is safe on that ref - restore the primary with: "
            "git -C \"%s\" checkout %s, then re-validate the branch in a proper worktree. A boat gets the branch the main checkout is on: "
            "now '%s', not '%s'" % (tangle_branch, tangle_default, root, tangle_default, tangle_branch, tangle_default))
