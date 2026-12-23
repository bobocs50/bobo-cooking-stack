#!/usr/bin/env python3
"""fc_sweep.py - remove the finished worktrees of a repo, so that nobody has to remember fc_land.py cleanup.

Standard library only; Windows, macOS, Linux. Described in ../laptop-landing.md step 8.

  python fc_sweep.py --repo <root> [--base <branch>] [--dry-run]

Prints one JSON line: "removed", "stays" (each with "why" in plain words), and "line", one short sentence
for the user: how many went, what stays and why. It runs by itself after fc_land.py check (landed) and
cleanup, after fb_land.py land, and with the board (fb_task.py board); there a sweep that fails is named
in the JSON and never fails the landing.

Only the worktrees this crew made are looked at for removal ("ours"):
  - the worktrees named in the Worktree cell of any task in .firstclaude/crew.md,
  - the worktrees beside the repo whose branch starts with the branch-prefix (fc/) or whose folder is
    named <repo>-fc-<slug>, as laptop.md step 3.1 makes them,
  - fb_land.py's own temporary trees (<temp>/fb-land-*/tree) that a killed run left behind.
Every other linked worktree is listed as "not ours" and never removed.

One of ours is removed, with plain `git worktree remove` (never --force), only when all of this holds:
  - it is not locked, and it is not the caller's current folder;
  - it belongs to no open task: a row with that worktree or branch (or, with those cells empty, the
    branch <prefix><slug> or the folder <repo>-fc-<slug>) whose state is not landed or dropped (a
    reported scout is over too);
  - git status shows nothing changed or untracked, except Python byte code (fc_land.py cleanup's
    rule), and no ignored file except caches (__pycache__, .ruff_cache, .pytest_cache, *.pyc):
    git worktree remove would delete an ignored .env without asking;
  - its branch is landed by fc_land.py check's rules (ancestor, patch-each, patch-squash) on the
    local base or <remote>/<base>, and the branch has a commit of its own; a detached worktree only
    when its commit is in the base.
  - a program does not hold its folder. On Windows a folder a program stands in cannot be deleted:
    the folder is renamed and renamed back first, and when that fails it stays ("a program holds
    the folder") and the next sweep tries again. No program is ever stopped.
Its local branch then goes with `git branch -d` only when the branch tip is in the base itself;
a branch landed by a squash or rebase stays and is named (the user's word deletes it, landing.md
step 8.3). The base and the branch the main checkout is on are never deleted. Remote branches are
never touched.

Exit codes: 0 swept (whatever stays), 2 bad input (no folder, not a git repository), 4 no base branch
known (no --base and no readable .firstclaude/config.md).
"""

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_land  # noqa: E402
import fc_validate  # noqa: E402

CACHES = ("__pycache__", ".ruff_cache", ".pytest_cache")
CLOSED = ("landed", "dropped")
PROBE = ".fc-sweep-probe"


# ---------------------------------------------------------------- what git and crew.md say


def worktrees(repo):
    """The linked worktrees: [{path, head, branch, locked, prunable}], the main checkout left out."""
    out = fc_land.git_out(repo, "worktree", "list", "--porcelain")
    if out is None:
        raise fc_land.LandError(fc_land.EXIT_BAD_INPUT, "git worktree list failed in %s" % repo)
    found, entry = [], None
    for line in out.splitlines() + [""]:
        if line.startswith("worktree "):
            entry = {"path": os.path.normpath(line[len("worktree "):]), "head": None, "branch": None, "locked": False, "prunable": False}
            found.append(entry)
        elif entry is None:
            continue
        elif line.startswith("HEAD "):
            entry["head"] = line[5:].strip()
        elif line.startswith("branch refs/heads/"):
            entry["branch"] = line[len("branch refs/heads/"):]
        elif line.startswith("locked"):
            entry["locked"] = True
        elif line.startswith("prunable"):
            entry["prunable"] = True
        elif line.startswith("bare"):
            entry["bare"] = True
    return [one for one in found[1:] if not one.get("bare")]


def task_rows(repo):
    """The rows of the Tasks table in .firstclaude/crew.md, [] without the file. Raises LandError when it cannot be read."""
    path = os.path.join(repo, ".firstclaude", "crew.md")
    if not os.path.exists(path):
        return []
    try:
        return fc_land.read_tables(path).get("tasks", [])
    except (OSError, UnicodeDecodeError) as error:
        raise fc_land.LandError(fc_land.EXIT_NO_STATE, "cannot read .firstclaude/crew.md: %s" % error)


def is_open(row):
    state = row.get("state", "").strip().lower()
    if state in CLOSED:
        return False
    return not (row.get("kind", "").lower() == "scout" and state == "reported")


def base_refs(repo, base):
    refs = []
    if fc_land.rev(repo, "refs/heads/" + base) is not None:
        refs.append(base)
    remote = fc_land.pick_remote(repo)
    if remote and fc_land.rev(repo, "refs/remotes/%s/%s" % (remote, base)) is not None:
        refs.append("%s/%s" % (remote, base))
    return refs


def in_base(repo, commit, refs):
    return any(fc_land.git(repo, "merge-base", "--is-ancestor", commit, ref)[0] == 0 for ref in refs)


def inside(path, folder):
    """Is path the folder or below it?"""
    path, folder = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


# ---------------------------------------------------------------- the rules


def ours(repo, tree, prefix, named):
    """Did this crew make the worktree? Its path in a task row, an fc/ worktree beside the repo, or fb_land.py's temporary tree."""
    path = tree["path"]
    if any(fc_land.same_path(path, other) for other in named):
        return True
    beside = fc_land.same_path(os.path.dirname(path), os.path.dirname(os.path.abspath(repo)))
    if beside and ((tree["branch"] or "").startswith(prefix) or os.path.basename(path).startswith(os.path.basename(os.path.abspath(repo)) + "-fc-")):
        return True
    return os.path.basename(path) == "tree" and os.path.basename(os.path.dirname(path)).startswith("fb-land-")


def unsaved(path):
    """(what would be lost, untracked byte code to delete first); what is None when nothing is."""
    files, byte_code = fc_validate.worktree_changes(path)
    if files is None:
        return "git status failed there", []
    if files:
        return "unsaved files: %s" % ", ".join(files[:3]), byte_code
    code, out, _ = fc_land.git(path, "status", "--porcelain", "--ignored=matching", "--untracked-files=normal")
    if code != 0:
        return "git status failed there", []
    ignored = [line[3:] for line in out.splitlines() if line.startswith("!! ")]
    kept = [name for name in ignored if not cache(name)]
    if kept:
        return "ignored files git would delete: %s" % ", ".join(kept[:3]), byte_code
    return None, byte_code


def cache(name):
    parts = [part for part in name.strip().strip('"').replace("\\", "/").split("/") if part]
    return bool(parts) and (any(part in CACHES for part in parts) or parts[-1].endswith(".pyc"))


def landed(repo, tree, refs):
    """None when the worktree's commit is in the base by fc_land.py check's rules, else why not, in plain words."""
    head = tree["head"]
    if not head:
        return "no commit"
    if not tree["branch"]:
        return None if in_base(repo, head, refs) else "commits not in the base"
    created = fc_land.git_out(repo, "reflog", "show", "--format=%H", "refs/heads/" + tree["branch"])
    created = created.split()[-1] if created and created.split() else None
    if created == head:
        return "nothing committed yet"   # fc_land.py check: a branch with no commit of its own is never landed
    for ref in refs:
        if fc_land.landed_on(repo, head, ref)[0]:
            return None
    return "commits not in the base"


def held(path):
    """Why the folder cannot be deleted now (a program stands in it), or None. Renamed and renamed back, nothing deleted."""
    probe = path.rstrip("/\\") + PROBE
    try:
        os.rename(path, probe)
    except OSError as error:
        return "a program holds the folder (%s); the next sweep tries again" % (error.strerror or error)
    try:
        os.rename(probe, path)
    except OSError as error:
        raise fc_land.LandError(fc_land.EXIT_REFUSED, "the worktree %s was renamed to %s and could not be renamed back: %s" % (path, probe, error))
    return None


def belongs(repo, tree, row, prefix):
    """Is the worktree the task's? Its Worktree or Branch cell, or, for a row whose cells are not filled yet, the names
    laptop.md step 3.1 gives it: <prefix><slug> and <repo>-fc-<slug>."""
    path, slug = tree["path"], row.get("task", "")
    cell = fc_land.resolve_worktree(repo, row.get("worktree", ""))
    branch = row.get("branch", "")
    if (cell and fc_land.same_path(cell, path)) or (tree["branch"] and branch.lower() not in fc_land.NO_VALUE and branch == tree["branch"]):
        return True
    return bool(slug) and (tree["branch"] == prefix + slug or os.path.basename(path) == "%s-fc-%s" % (os.path.basename(os.path.abspath(repo)), slug))


def why_it_stays(repo, tree, prefix, named, open_tasks, refs, here, dry_run=False, rows=()):
    """(why the worktree stays, byte code to delete first); why is None when it goes."""
    path = tree["path"]
    if not ours(repo, tree, prefix, named):
        return "not ours", []
    if tree["prunable"] or not os.path.isdir(path):
        return "its folder is gone; git worktree prune forgets it", []
    if tree["locked"]:
        return "locked", []
    if inside(here, path):
        return "the current folder", []
    for row in open_tasks:
        if belongs(repo, tree, row, prefix):
            return "open task %s" % row.get("task", "?"), []
    lost, byte_code = unsaved(path)
    if lost:
        return lost, []
    not_landed = landed(repo, tree, refs)
    if not_landed:
        return not_landed, []
    if not dry_run:
        for row in rows:
            owed = fc_land.undelivered(repo, row.get("task", "")) if belongs(repo, tree, row, prefix) else None
            if owed:
                return owed, []
    return (None if dry_run else held(path)), byte_code


def drop_branch(repo, tree, refs, base, dry_run):
    """The local branch of a removed worktree: deleted with -d only when its tip is in the base. A result dict, or None."""
    branch = tree["branch"]
    if not branch:
        return None
    current = fc_land.git_out(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch in (base, current):
        return {"branch": branch, "result": "kept", "why": "the base or the branch of the main checkout"}
    if not in_base(repo, tree["head"], refs):
        return {"branch": branch, "result": "kept", "why": "landed as a squash or rebase: deleted only on your word"}
    if dry_run:
        return {"branch": branch, "result": "would delete"}
    code, _, err = fc_land.git(repo, "branch", "-d", branch)
    if code != 0:
        return {"branch": branch, "result": "kept", "why": fc_land.last_line(err) or "exit %s" % code}
    return {"branch": branch, "result": "deleted"}


# ---------------------------------------------------------------- the sweep


def settings(repo, base):
    """(base, branch-prefix): --base wins; else config.md; prefix fc/ without one."""
    try:
        config = fc_land.read_config(repo)
    except fc_land.LandError:
        if not base:
            raise fc_land.LandError(fc_land.EXIT_NO_STATE, "no base branch: .firstclaude/config.md cannot be read and no --base was given")
        return base, "fc/"
    return base or config["base"], config["prefix"]


def sweep(repo, base=None, dry_run=False, here=None):
    """The record of one sweep. Raises fc_land.LandError for bad input or missing state."""
    repo = os.path.abspath(repo)
    fc_land.check_repo(repo)
    base, prefix = settings(repo, base)
    refs = base_refs(repo, base)
    if not refs:
        raise fc_land.LandError(fc_land.EXIT_NO_STATE, "the base branch %s does not exist in this repository" % base)
    rows = task_rows(repo)
    named = [path for path in (fc_land.resolve_worktree(repo, row.get("worktree", "")) for row in rows) if path]
    open_tasks = [row for row in rows if is_open(row)]
    here = os.getcwd() if here is None else here
    record = {"command": "sweep", "repo": repo, "base": base, "dry_run": bool(dry_run), "removed": [], "stays": []}
    for tree in worktrees(repo):
        why, byte_code = why_it_stays(repo, tree, prefix, named, open_tasks, refs, here, dry_run, rows)
        item = {"path": tree["path"], "branch": tree["branch"]}
        if why:
            record["stays"].append(dict(item, why=why))
            continue
        if not dry_run:
            fc_land.remove_byte_code(tree["path"], byte_code)
            code, _, err = fc_land.git(repo, "worktree", "remove", tree["path"])
            if code != 0:
                detail = fc_land.last_line(err) or "exit %s" % code
                if os.path.isdir(tree["path"]):
                    detail = "a program holds the folder (%s); the next sweep tries again" % detail
                record["stays"].append(dict(item, why=detail))
                continue
        branch = drop_branch(repo, tree, refs, base, dry_run)
        if branch:
            item["branch_result"] = branch
        record["removed"].append(item)
    record["line"] = line(record)
    return record


def short(why):
    """The reason of a worktree that stays, in the words of the one line: "unsaved files", "open task", "not ours", ..."""
    if why.startswith(("unsaved files", "ignored files")):
        return "unsaved files"
    if why.startswith("open task"):
        return "open task"
    if why.startswith("a program holds the folder"):
        return "a program holds the folder"
    if "has not reached the parent channel" in why:
        return "outcome not yet at the parent"
    return why.split(";")[0].split(" (")[0]


def line(record):
    """One short sentence for the user: how many went, what stays and why."""
    went = len(record["removed"])
    head = "Worktrees: %d %s" % (went, "would go" if record["dry_run"] else "removed") if went else "Worktrees: none to remove"
    kept = [one["branch_result"]["branch"] for one in record["removed"] if one.get("branch_result", {}).get("result") == "kept"]
    if kept:
        head += " (branch kept, landed as a squash or rebase: %s)" % ", ".join(kept)
    counts = {}
    for one in record["stays"]:
        reason = short(one["why"])
        counts[reason] = counts.get(reason, 0) + 1
    if not counts:
        return head + "."
    order = sorted(counts, key=lambda reason: (reason == "not ours", -counts[reason], reason))
    return "%s; %d stay: %s." % (head, len(record["stays"]), ", ".join("%d %s" % (counts[reason], reason) for reason in order))


def safely(repo, **options):
    """sweep() for a caller that must not fail because of it: a failure is a record with "error" and a line."""
    try:
        return sweep(repo, **options)
    except fc_land.LandError as error:
        return {"command": "sweep", "error": error.message, "line": "Worktrees: not swept: %s." % error.message}
    except Exception as error:   # noqa: BLE001 - the landing it follows stays done
        return {"command": "sweep", "error": "%s: %s" % (type(error).__name__, error), "line": "Worktrees: not swept: %s." % error}


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: remove the finished worktrees of a repo.", epilog="Rules: see the top of this file.")
    parser.add_argument("--repo", required=True, help="the repo root: the main checkout")
    parser.add_argument("--base", help="the base branch; default: base in .firstclaude/config.md")
    parser.add_argument("--dry-run", action="store_true", help="say what would go, change nothing")
    args = parser.parse_args(argv)
    try:
        record = sweep(args.repo, base=args.base, dry_run=args.dry_run)
    except fc_land.LandError as error:
        fc_land.emit({"command": "sweep", "error": error.message})
        return error.code
    fc_land.emit(record)
    return 0


if __name__ == "__main__":
    sys.exit(main())
