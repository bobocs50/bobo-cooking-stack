#!/usr/bin/env python3
"""fc_land.py - has a task landed, refresh the local base, clean up after a landing.

Standard library only; Windows, macOS, Linux. Described in ../landing.md step 8.

  python fc_land.py check   --repo <root> --slug <slug> [--no-gh]
  python fc_land.py refresh --repo <root>
  python fc_land.py cleanup --repo <root> --slug <slug> [--dry-run] [--no-gh]

Every subcommand prints one JSON line. It reads base, mode and branch-prefix from
<root>/.firstclaude/config.md and the task's row from <root>/.firstclaude/crew.md.
It never writes those files: firstboat sets the row and the History line.

check: is the task's branch on the base branch? Three rules, in this order, and
the "rule" field names the one that decided:
  ancestor      the branch tip is an ancestor of the base
  patch-each    every commit of the branch has a commit with the same patch on the
                base (a rebase merge)
  patch-squash  one commit on the base holds the same patch as the whole branch
                (a squash merge)
  pr-merged     gh says the pull request in the PR cell is MERGED, and its head
                commit is the local branch tip
Before the rules: a branch with no commit of its own is never landed. That is a
branch whose tip is still the commit it was created at (the oldest entry of its
reflog): "no_commits" is true and "why" says so. Without a reflog this cannot be
told, and the record says that under "no_commits_unknown".
The base is the local base branch and, with a remote, <remote>/<base> as last
fetched; check does not fetch (refresh does). Without gh, without a login or
offline the pull request route is "unknown", never "landed".

refresh: with a remote, fetch the base branch, then fast-forward the local base
only when the main checkout is on the base and clean. Otherwise it says what is in
the way and leaves the checkout and the local base as they are (the fetch itself
only moves <remote>/<base>). Without a remote there is nothing to do.

cleanup: refuses first, with exit 7 and no step, a branch it must never delete:
the base branch, the branch the main checkout is on, or a branch whose name does
not start with the branch-prefix (fc/ without one). Then it runs check and stops
unless it says landed; a branch with no commit of its own is refused as "nothing
to land" (exit 3). Then: remove the
worktree (never --force; changed or untracked files stop it, except untracked
Python byte code, a __pycache__ folder or a *.pyc file that a proof run left:
that is deleted first and named under "byte_code"), delete the local
branch with -d (never -D; if git does not see it merged, as after a squash, the
branch is kept and the user's word is needed), delete the remote branch only in
direct-PR mode, only if it still exists and still points at the checked commit.
--dry-run prints the same steps as "would ..." and changes nothing.

After check says landed and after cleanup (exit 0 or 6) the whole repo is swept by
fc_sweep.py: every finished worktree of this crew goes, without anyone asking.
"sweep" holds its record and "sweep"."line" the one line for the user; a sweep that
fails says so there ("error") and never changes the exit code. With --dry-run the
sweep changes nothing either.

Exit codes:
  0  done (check: landed; refresh: refreshed or nothing to do; cleanup: all steps done)
  1  check: not landed
  2  bad input: bad slug, no such folder, a scout row, not a git repository
  3  refused, nothing more was changed: read "refused" (refresh: what is in the way;
     cleanup: not landed, nothing to land, a dirty worktree, a worktree at a commit
     outside the task's branch, or git refused a step)
  4  .firstclaude/config.md or crew.md is missing or unreadable, or has no row for the slug
  6  cleanup: done except the local branch, which git does not see as merged; the
     user's word is needed before it is deleted
  7  cleanup: refused, nothing changed: the row's branch is protected (the base,
     the branch the main checkout is on, or outside the branch-prefix)
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fc_lease_lib  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_NOT_LANDED = 1
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3
EXIT_NO_STATE = 4
EXIT_BRANCH_KEPT = 6
EXIT_PROTECTED = 7

SLUG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
NO_VALUE = ("", "-", "none")
GIT_TIMEOUT_S = 120
GH_TIMEOUT_S = 20
# A base that moved this far past the branch point is not searched for a squash
# commit: the answer would be slow, and "not found" must never read as "not landed
# for sure", so the result says the search was cut.
MAX_BASE_COMMITS = 2000


class LandError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------- processes


def run(argv, cwd=None, timeout=GIT_TIMEOUT_S, stdin_bytes=None):
    """Return (exit code, stdout, stderr); exit code None when the program did not run."""
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        out = subprocess.run(
            argv,
            cwd=cwd,
            input=stdin_bytes,
            stdin=None if stdin_bytes is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            creationflags=flags,
            env=env,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return None, "", str(error)
    return out.returncode, out.stdout.decode("utf-8", "replace"), out.stderr.decode("utf-8", "replace")


def git(repo, *args, **kwargs):
    return run(["git", "-C", repo] + list(args), **kwargs)


def git_out(repo, *args):
    """stdout stripped, or None when git failed."""
    code, out, _ = git(repo, *args)
    if code != 0:
        return None
    return out.strip()


def last_line(text):
    """The line of git's stderr that says what went wrong: the first error, else the last line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        if line.startswith(("error:", "fatal:")):
            return line
    return lines[-1] if lines else ""


def changed_files(folder):
    """Paths git status reports as changed or untracked in a checkout, or None when it failed.
    Untracked files are asked for by name: status.showUntrackedFiles=no would hide them."""
    code, out, _ = git(folder, "status", "--porcelain", "--untracked-files=normal")
    if code != 0:
        return None
    return [line[3:] for line in out.splitlines() if len(line) > 3]


# ---------------------------------------------------------------- state files


def split_row(line):
    cells = line.strip().strip("|").split("|")
    return [c.strip().strip("`").strip() for c in cells]


def read_tables(path):
    """Every table of a markdown file, keyed by the lower-case heading above it.

    A heading ends the table before it and starts a new section; it never erases
    rows already read. The first table under a heading name wins.
    """
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    tables = {}
    section = ""
    header = None
    rows = None
    fenced = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if stripped.startswith("#"):
            section = stripped.lstrip("#").strip().lower()
            header = None
            rows = None
            continue
        if not stripped.startswith("|"):
            if header is not None and stripped:
                header = None
                rows = None
            continue
        cells = split_row(stripped)
        if header is None:
            if section in tables:
                continue
            header = [c.lower() for c in cells]
            rows = []
            tables[section] = rows
            continue
        if rows is None or all(set(c) <= set("-: ") for c in cells):
            continue
        row = {}
        for i, name in enumerate(header):
            row[name] = cells[i] if i < len(cells) else ""
        rows.append(row)
    return tables


def read_config(repo):
    path = os.path.join(repo, ".firstclaude", "config.md")
    try:
        tables = read_tables(path)
    except (OSError, UnicodeDecodeError) as error:
        raise LandError(EXIT_NO_STATE, "cannot read .firstclaude/config.md: %s" % error)
    if "config" not in tables:
        raise LandError(EXIT_NO_STATE, ".firstclaude/config.md has no table under a `# Config` heading, so mode and base cannot be read; "
                        "it needs the line `# Config` above its `| Key | Value |` table")
    config = {}
    for row in tables.get("config", []):
        key = row.get("key", "").lower()
        if key and key not in config:
            config[key] = row.get("value", "")
    base = config.get("base", "")
    if base.lower() in NO_VALUE:
        raise LandError(EXIT_NO_STATE, ".firstclaude/config.md names no base branch")
    mode = config.get("mode", "")
    if mode not in ("local-only", "direct-PR"):
        raise LandError(EXIT_NO_STATE, ".firstclaude/config.md: mode must be local-only or direct-PR, found %r" % mode)
    prefix = config.get("branch-prefix", "")
    if prefix.lower() in NO_VALUE:
        prefix = "fc/"
    return {"base": base, "mode": mode, "prefix": prefix}


def read_row(repo, slug):
    path = os.path.join(repo, ".firstclaude", "crew.md")
    try:
        tables = read_tables(path)
    except (OSError, UnicodeDecodeError) as error:
        raise LandError(EXIT_NO_STATE, "cannot read .firstclaude/crew.md: %s" % error)
    if "tasks" not in tables:
        raise LandError(EXIT_NO_STATE, "no Tasks table in .firstclaude/crew.md")
    for row in tables["tasks"]:
        if row.get("task") == slug:
            return row
    raise LandError(EXIT_NO_STATE, "no row for %r in the Tasks table" % slug)


def resolve_worktree(repo, cell):
    if cell.strip().lower() in NO_VALUE:
        return None
    path = os.path.expanduser(cell.strip())
    if not os.path.isabs(path):
        path = os.path.join(repo, path)
    return os.path.normpath(path)


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def load_task(repo, slug):
    """Config, row, branch name and worktree path of one ship task."""
    if not SLUG_RE.match(slug or ""):
        raise LandError(EXIT_BAD_INPUT, "bad slug: %r" % slug)
    config = read_config(repo)
    row = read_row(repo, slug)
    if row.get("kind", "").lower() == "scout":
        raise LandError(EXIT_BAD_INPUT, "%s is a scout: a scout never lands, it ends at reported" % slug)
    branch = row.get("branch", "")
    if branch.lower() in NO_VALUE:
        branch = config["prefix"] + slug
    pr = row.get("pr", "")
    if pr.lower() in NO_VALUE:
        pr = ""
    return {
        "config": config,
        "branch": branch,
        "worktree": resolve_worktree(repo, row.get("worktree", "")),
        "pr": pr,
        "state": row.get("state", ""),
    }


def check_repo(repo):
    if not os.path.isdir(repo):
        raise LandError(EXIT_BAD_INPUT, "no such folder: %s" % repo)
    if git_out(repo, "rev-parse", "--git-dir") is None:
        raise LandError(EXIT_BAD_INPUT, "not a git repository: %s" % repo)


def pick_remote(repo):
    """origin when it exists, else the only remote, else None."""
    out = git_out(repo, "remote")
    names = out.split() if out else []
    if "origin" in names:
        return "origin"
    if len(names) == 1:
        return names[0]
    return None


def rev(repo, ref):
    return git_out(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")


# ---------------------------------------------------------------- check


def patch_ids(repo, diff_args):
    """The patch ids git computes for the output of one diff or log command.

    Returns a list of (patch id, commit) pairs, or None when git failed.
    """
    code, out, _ = run(["git", "-C", repo] + diff_args)
    if code != 0:
        return None
    if not out.strip():
        return []
    code, ids, _ = run(["git", "-C", repo, "patch-id", "--stable"], stdin_bytes=out.encode("utf-8", "replace"))
    if code != 0:
        return None
    pairs = []
    for line in ids.splitlines():
        parts = line.split()
        if len(parts) == 2:
            pairs.append((parts[0], parts[1]))
    return pairs


def landed_on(repo, tip, base_ref):
    """(rule, detail) when the commit tip is on base_ref by git alone, else (None, why not)."""
    code, _, _ = git(repo, "merge-base", "--is-ancestor", tip, base_ref)
    if code == 0:
        return "ancestor", "the branch tip is an ancestor of %s" % base_ref
    fork = git_out(repo, "merge-base", tip, base_ref)
    if not fork:
        return None, "the branch shares no history with %s" % base_ref

    cherry = git_out(repo, "cherry", base_ref, tip)
    if cherry:
        marks = [line.split()[0] for line in cherry.splitlines() if line.strip()]
        if marks and all(mark == "-" for mark in marks):
            return "patch-each", "each of the %d branch commits has the same patch on %s" % (len(marks), base_ref)

    whole = patch_ids(repo, ["diff", "--no-ext-diff", "--no-textconv", fork, tip])
    if not whole:
        return None, "the branch has commits that are not on %s" % base_ref
    count = git_out(repo, "rev-list", "--count", "--no-merges", "%s..%s" % (fork, base_ref))
    if count is None or int(count) > MAX_BASE_COMMITS:
        return None, "%s moved %s commits past the branch point: not searched for a squash commit" % (base_ref, count)
    on_base = patch_ids(repo, ["log", "--no-merges", "--no-ext-diff", "--no-textconv", "-p", "--format=commit %H", "%s..%s" % (fork, base_ref)])
    if on_base is None:
        return None, "git could not list the commits on %s" % base_ref
    wanted = whole[0][0]
    for patch, commit in on_base:
        if patch == wanted:
            return "patch-squash", "commit %s on %s holds the same patch as the whole branch" % (commit[:12], base_ref)
    return None, "the branch has commits that are not on %s" % base_ref


def gh_prefix(override=None):
    """The gh argv prefix: the --gh-command JSON list if given, else gh from PATH, else None."""
    if override is not None:
        if isinstance(override, list) and override and all(isinstance(a, str) for a in override):
            return override
        return None
    found = shutil.which("gh")
    return [found] if found else None


def pr_merged(url, tip, gh_override=None):
    """("merged" | "not-merged" | "other-head" | "unknown", detail) for the pull request."""
    prefix = gh_prefix(gh_override)
    if prefix is None:
        return "unknown", "gh is not installed"
    code, out, err = run(prefix + ["pr", "view", url, "--json", "state,headRefOid"], timeout=GH_TIMEOUT_S)
    if code != 0:
        return "unknown", "gh gave no answer: %s" % (last_line(err) or "exit %s" % code)
    try:
        data = json.loads(out)
        state = str(data.get("state", "")).upper()
        head = str(data.get("headRefOid", ""))
    except (ValueError, AttributeError):
        return "unknown", "gh printed something that is not the expected JSON"
    if state != "MERGED":
        return "not-merged", "the pull request is %s" % (state or "in an unknown state")
    if not head or head != tip:
        return "other-head", "the pull request was merged at %s, the local branch is at %s" % (head[:12] or "?", tip[:12])
    return "merged", "the pull request is MERGED at the local branch tip"


def check(repo, slug, use_gh=True, gh_override=None):
    """The check record for one task. Raises LandError for bad input or missing state."""
    check_repo(repo)
    task = load_task(repo, slug)
    base = task["config"]["base"]
    branch = task["branch"]
    record = {
        "command": "check",
        "slug": slug,
        "branch": branch,
        "base": base,
        "state": task["state"],
        "landed": False,
        "rule": None,
        "pr": "none" if not task["pr"] else "not asked",
    }
    tip = rev(repo, "refs/heads/" + branch)
    if tip is None:
        record["why"] = "the local branch %s does not exist: nothing to compare" % branch
        return record, task
    record["tip"] = tip
    created = git_out(repo, "reflog", "show", "--format=%H", "refs/heads/" + branch)
    created = created.split()[-1] if created and created.split() else None
    if created is None:
        record["no_commits_unknown"] = "%s has no reflog, so a branch with no commit of its own cannot be told from a landed one" % branch
    elif created == tip:
        record["no_commits"] = True
        record["why"] = "%s has no commit of its own: it still points at %s, where it was created" % (branch, tip[:12])
        return record, task

    refs = []
    if rev(repo, "refs/heads/" + base) is not None:
        refs.append(base)
    remote = pick_remote(repo)
    if remote and rev(repo, "refs/remotes/%s/%s" % (remote, base)) is not None:
        refs.append("%s/%s" % (remote, base))
    if not refs:
        raise LandError(EXIT_NO_STATE, "the base branch %s does not exist in this repository" % base)

    reasons = []
    for ref in refs:
        rule, detail = landed_on(repo, tip, ref)
        if rule:
            record.update({"landed": True, "rule": rule, "on": ref, "why": detail})
            return record, task
        reasons.append(detail)

    if task["pr"] and use_gh:
        answer, detail = pr_merged(task["pr"], tip, gh_override)
        record["pr"] = answer
        if answer == "merged":
            record.update({"landed": True, "rule": "pr-merged", "on": task["pr"], "why": detail})
            return record, task
        reasons.append(detail)
    record["why"] = "; ".join(reasons)
    return record, task


# ---------------------------------------------------------------- refresh


def refresh(repo):
    check_repo(repo)
    config = read_config(repo)
    base = config["base"]
    record = {"command": "refresh", "base": base, "refreshed": False, "fetched": False}
    remote = pick_remote(repo)
    if remote is None:
        record["why"] = "no remote: the local base is the only base, nothing to refresh"
        return record, EXIT_OK
    record["remote"] = remote
    before = rev(repo, "refs/heads/" + base)
    record["before"] = before

    code, _, err = git(repo, "fetch", "--no-tags", remote, base)
    if code != 0:
        record["refused"] = "fetch failed: %s" % (last_line(err) or "exit %s" % code)
        return record, EXIT_REFUSED
    record["fetched"] = True
    target = rev(repo, "refs/remotes/%s/%s" % (remote, base))
    record["remote_tip"] = target
    if target is None:
        record["refused"] = "%s has no branch %s" % (remote, base)
        return record, EXIT_REFUSED
    if before == target:
        record["after"] = before
        record["why"] = "the local base is already at %s/%s" % (remote, base)
        return record, EXIT_OK

    current = git_out(repo, "branch", "--show-current")
    if current != base:
        record["refused"] = "the main checkout is on %s, not on %s" % (current or "no branch", base)
        return record, EXIT_REFUSED
    dirty = changed_files(repo)
    if dirty is None:
        record["refused"] = "git status failed in the main checkout"
        return record, EXIT_REFUSED
    if dirty:
        record["refused"] = "the main checkout has %d changed or untracked file(s)" % len(dirty)
        return record, EXIT_REFUSED

    code, _, err = git(repo, "merge", "--ff-only", "%s/%s" % (remote, base))
    if code != 0:
        record["refused"] = "no fast-forward possible: %s" % (last_line(err) or "exit %s" % code)
        return record, EXIT_REFUSED
    record["after"] = rev(repo, "refs/heads/" + base)
    record["refreshed"] = True
    return record, EXIT_OK


# ---------------------------------------------------------------- cleanup


def worktree_registered(repo, path):
    out = git_out(repo, "worktree", "list", "--porcelain")
    if out is None:
        return False
    for line in out.splitlines():
        if line.startswith("worktree ") and same_path(line[len("worktree "):], path):
            return True
    return False


def protected(repo, task):
    """Why the task's branch must never be deleted, or None."""
    branch = task["branch"]
    base = task["config"]["base"]
    prefix = task["config"]["prefix"]
    if branch == base:
        return "%s is the base branch" % branch
    current = git_out(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if current and current == branch:
        return "%s is the branch the main checkout is on" % branch
    if not branch.startswith(prefix) or branch == prefix:
        return "%s does not start with the branch-prefix %s, so it is not a task branch" % (branch, prefix)
    return None


def changes_and_byte_code(worktree):
    """(changed or untracked files, untracked Python byte code), by fc_validate.py's rule; (None, None) when git failed."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import fc_validate  # type: ignore[import-not-found]  # it imports this module, so not at the top

    return fc_validate.worktree_changes(worktree)


def remove_byte_code(worktree, paths):
    """Delete the byte code a proof run left, or git would refuse to remove the worktree. What stays, git names.
    git status prints a path with special characters quoted: such a one is not found here and stays."""
    for path in paths:
        full = os.path.join(worktree, *path.rstrip("/").split("/"))
        if os.path.islink(full):
            continue
        if path.endswith("/"):
            shutil.rmtree(full, ignore_errors=True)
        elif os.path.isfile(full):
            try:
                os.remove(full)
            except OSError:
                pass


def undelivered(repo, slug):
    """In a secondmate's home: why the task's records and worktree stay until its outcome reached the parent channel, or None."""
    import fc_inactive_reconcile  # not at the top: it reads tables with the scripts that use this one
    return fc_inactive_reconcile.undelivered(repo, slug)


def cleanup(repo, slug, dry_run=False, use_gh=True, gh_override=None):
    record, task = check(repo, slug, use_gh=use_gh, gh_override=gh_override)
    out = {
        "command": "cleanup",
        "slug": slug,
        "dry_run": bool(dry_run),
        "landed": record["landed"],
        "rule": record["rule"],
        "steps": [],
    }
    reason = protected(repo, task)
    if reason:
        out["refused"] = "never deleted here: %s; fix the row's Branch cell" % reason
        return out, EXIT_PROTECTED
    if record.get("no_commits"):
        out["refused"] = "nothing to land: %s" % record["why"]
        return out, EXIT_REFUSED
    if not record["landed"]:
        out["refused"] = "not landed: %s" % record.get("why", "")
        return out, EXIT_REFUSED
    branch = task["branch"]
    tip = record["tip"]
    mode = task["config"]["mode"]
    owed = None if dry_run else undelivered(repo, slug)
    if owed:
        out["refused"] = owed
        return out, EXIT_REFUSED

    # 1. the worktree
    worktree = task["worktree"]
    if worktree is None or same_path(worktree, repo):
        out["steps"].append({"step": "worktree", "result": "none", "detail": "the task has no worktree of its own"})
    elif not worktree_registered(repo, worktree):
        out["steps"].append({"step": "worktree", "result": "gone", "detail": "%s is not a worktree of this repository" % worktree})
    else:
        files, byte_code = changes_and_byte_code(worktree)
        if files is None:
            out["steps"].append({"step": "worktree", "result": "refused", "detail": "git status failed in %s" % worktree})
            out["refused"] = "the worktree could not be read"
            return out, EXIT_REFUSED
        if files:
            out["steps"].append({"step": "worktree", "result": "refused", "detail": "%d changed or untracked file(s) in %s" % (len(files), worktree), "files": files[:20]})
            out["refused"] = "the worktree holds work that is not committed; it stays"
            return out, EXIT_REFUSED
        head = rev(worktree, "HEAD")
        if head is None or git(repo, "merge-base", "--is-ancestor", head, tip)[0] != 0:
            # a commit made on a detached HEAD or another branch: with the worktree its only trace may go
            out["steps"].append({"step": "worktree", "result": "refused", "detail": "%s is at %s, which is not in the checked commit %s" % (worktree, (head or "no commit")[:12], tip[:12])})
            out["refused"] = "the worktree is at a commit outside the task's branch; it stays"
            return out, EXIT_REFUSED
        if byte_code:
            out["byte_code"] = byte_code
        if dry_run:
            out["steps"].append({"step": "worktree", "result": "would remove", "detail": worktree})
        else:
            remove_byte_code(worktree, byte_code)
            code, _, err = git(repo, "worktree", "remove", worktree)
            if code != 0:
                out["steps"].append({"step": "worktree", "result": "refused", "detail": last_line(err) or "exit %s" % code})
                out["refused"] = "git did not remove the worktree; it stays"
                return out, EXIT_REFUSED
            out["steps"].append({"step": "worktree", "result": "removed", "detail": worktree})

    # 2. the remote branch, in direct-PR mode only; decided before the local branch
    #    goes, because the local tip is what proves the remote one is the landed commit
    remote = pick_remote(repo) if mode == "direct-PR" else None
    if mode != "direct-PR":
        remote_step = {"step": "remote-branch", "result": "none", "detail": "mode is %s" % mode}
    elif remote is None:
        remote_step = {"step": "remote-branch", "result": "none", "detail": "no remote"}
    else:
        code, listing, err = git(repo, "ls-remote", "--heads", remote, "refs/heads/" + branch)
        if code != 0:
            remote_step = {"step": "remote-branch", "result": "unknown", "detail": "could not ask %s: %s" % (remote, last_line(err) or "exit %s" % code)}
        elif not listing.strip():
            remote_step = {"step": "remote-branch", "result": "gone", "detail": "%s has no branch %s" % (remote, branch)}
        elif listing.split()[0] != tip:
            remote_step = {"step": "remote-branch", "result": "kept", "detail": "%s/%s is at %s, not at the checked commit %s" % (remote, branch, listing.split()[0][:12], tip[:12])}
        elif dry_run:
            remote_step = {"step": "remote-branch", "result": "would delete", "detail": "%s/%s" % (remote, branch)}
        else:
            code, _, err = git(repo, "push", remote, "--delete", branch)
            if code != 0:
                remote_step = {"step": "remote-branch", "result": "refused", "detail": last_line(err) or "exit %s" % code}
            else:
                remote_step = {"step": "remote-branch", "result": "deleted", "detail": "%s/%s" % (remote, branch)}

    # 3. the local branch, with -d only
    kept = False
    code, _, _ = git(repo, "merge-base", "--is-ancestor", tip, "HEAD")
    seen_merged = code == 0
    if not seen_merged and remote_step["result"] not in ("would delete", "deleted"):
        # git branch -d also accepts a branch that is merged into its own upstream
        upstream = rev(repo, branch + "@{upstream}")
        seen_merged = upstream is not None and git(repo, "merge-base", "--is-ancestor", tip, upstream)[0] == 0
    if dry_run:
        if seen_merged:
            out["steps"].append({"step": "branch", "result": "would delete", "detail": "git branch -d %s" % branch})
        else:
            kept = True
            out["steps"].append({"step": "branch", "result": "would keep", "detail": "git branch -d would refuse: %s is not an ancestor of the checked-out commit" % branch})
    else:
        code, _, err = git(repo, "branch", "-d", branch)
        if code != 0:
            kept = True
            out["steps"].append({"step": "branch", "result": "kept", "detail": last_line(err) or "exit %s" % code})
        else:
            out["steps"].append({"step": "branch", "result": "deleted", "detail": branch})
    out["steps"].append(remote_step)

    if remote_step["result"] in ("refused", "unknown"):
        out["refused"] = "the remote branch was not deleted: %s" % remote_step["detail"]
        return out, EXIT_REFUSED
    if kept:
        out["needs_user"] = "the local branch %s landed by rule %s, but git branch -d does not see it merged; it is deleted only on the user's word" % (branch, record["rule"])
        return out, EXIT_BRANCH_KEPT
    return out, EXIT_OK


# ---------------------------------------------------------------- command line


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def parse_gh(text):
    if text is None:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        raise LandError(EXIT_BAD_INPUT, "--gh-command must be a JSON list of strings")
    if not (isinstance(value, list) and value and all(isinstance(a, str) for a in value)):
        raise LandError(EXIT_BAD_INPUT, "--gh-command must be a JSON list of strings")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: landed check, base refresh and cleanup for one task.", epilog="Exit codes and rules: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "refresh", "cleanup"):
        part = sub.add_parser(name)
        part.add_argument("--repo", required=True, help="the repo root: the main checkout that holds .firstclaude/")
        if name != "refresh":
            part.add_argument("--slug", required=True)
            part.add_argument("--no-gh", action="store_true", help="do not ask gh about the pull request")
            part.add_argument("--gh-command", help='JSON list to run in place of gh, e.g. ["gh"]')
        if name == "cleanup":
            part.add_argument("--dry-run", action="store_true", help="print the steps, change nothing")
    args = parser.parse_args(argv)
    refused = fc_lease_lib.refused_command("fc_land.py", args.command)
    if refused:
        return refused
    repo = os.path.abspath(args.repo)
    try:
        if args.command == "refresh":
            record, code = refresh(repo)
        elif args.command == "check":
            record, _ = check(repo, args.slug, use_gh=not args.no_gh, gh_override=parse_gh(args.gh_command))
            code = EXIT_OK if record["landed"] else EXIT_NOT_LANDED
        else:
            record, code = cleanup(repo, args.slug, dry_run=args.dry_run, use_gh=not args.no_gh, gh_override=parse_gh(args.gh_command))
    except LandError as error:
        emit({"command": args.command, "error": error.message})
        return error.code
    if (args.command == "check" and code == EXIT_OK) or (args.command == "cleanup" and code in (EXIT_OK, EXIT_BRANCH_KEPT)):
        record["sweep"] = sweep_after(repo, dry_run=getattr(args, "dry_run", False))
    emit(record)
    return code


def sweep_after(repo, dry_run=False):
    """After a landing: the finished worktrees of the repo go (fc_sweep.py). Its failure is in the record, never in the exit code."""
    try:
        import fc_sweep  # it imports this module, so not at the top
        return fc_sweep.safely(repo, dry_run=dry_run)
    except Exception as error:   # noqa: BLE001 - the landing stays done
        return {"command": "sweep", "error": str(error), "line": "Worktrees: not swept: %s." % error}


if __name__ == "__main__":
    sys.exit(main())
