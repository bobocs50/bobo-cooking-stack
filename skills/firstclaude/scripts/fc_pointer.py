#!/usr/bin/env python3
"""fc_pointer.py - write, show and clear a crewmate's pointer file.

The pointer tells a crewmate, after a compaction, which task it holds and which
brief to read (fc_after_compact.py), and tells the first mate which project a
crewmate works in (fc_fill.py). It is <config dir>/firstclaude/crew/<name>.json
(config dir: CLAUDE_CONFIG_DIR, else ~/.claude):

  {"name": ..., "repo": ..., "slug": ..., "brief": ..., "worktree": ...,
   "first_mate": ..., "time": "YYYY-MM-DD HH:MM"}

Nobody writes that JSON by hand. fc_launch.py spawn writes it for a crewmate it
launches; for a crewmate in a terminal the user opened, the first mate runs:

  python fc_pointer.py set   --name <crewmate> --repo <repo root> --slug <slug>
                             [--brief <path>] [--worktree <path>] [--force]
      at dispatch. --brief defaults to <repo>/.firstclaude/briefs/<slug>.md.
      first_mate is read from the "First mate:" line of <repo>/.firstclaude/crew.md.
  python fc_pointer.py clear --name <crewmate> [--slug <slug>] [--repo <repo root>] [--force]
      when the task ends. With --slug (and --repo) it clears only a pointer that
      names that task, so a pointer already written for the next one survives.
      A pointer that cannot be read is removed only with --force.
  python fc_pointer.py show  --name <crewmate>

A crewmate holds one open task across all projects. set refuses a second one: it
reads the crewmate's present pointer and the Tasks table of every registered
project (fc_fill.py's free check), leaving out the task being set, which may
already stand as sent in its own table. A pointer for a task that is over
(landed, dropped, taken back, a reported scout) is replaced without a word.

Every subcommand prints one JSON line. The file is written in one step
(a temp file, then a rename), so a reader never sees half of it.

Exit codes:
  0  done (clear: also when there was no pointer; read "cleared")
  1  show: no pointer for this name
  2  bad input: bad name or slug, no such repo, brief or worktree
  5  set: the present pointer cannot be checked (unreadable, or its repo or task
     is gone); look, then clear it or pass --force
     clear: the pointer cannot be read; look, then pass --force
  7  set: the crewmate holds another open task, the line names it and its project;
     clear: the pointer names another task than --slug, nothing was removed

Python 3, standard library only.
"""

import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fc_fill  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_NONE = 1
EXIT_BAD_INPUT = 2
EXIT_CANNOT_TELL = 5
EXIT_HELD = 7

SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
FIRST_MATE = re.compile(r"^First mate:\s*([A-Za-z0-9._-]{1,80})(?:\s|$)", re.IGNORECASE)


class PointerError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def pointer_path(name):
    return os.path.join(fc_fill.config_dir(), "firstclaude", "crew", name + ".json")


def read_pointer(name):
    """(pointer, exists): the dict when it can be read and names a repo and a slug, else None."""
    path = pointer_path(name)
    if not os.path.isfile(path):
        return None, False
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None, True
    if isinstance(data, dict) and isinstance(data.get("repo"), str) and data["repo"] and isinstance(data.get("slug"), str) and data["slug"]:
        return data, True
    return None, True


def first_mate_of(repo):
    """The name on the "First mate:" line of <repo>/.firstclaude/crew.md, or None."""
    for line in fc_fill.read_lines(os.path.join(repo, ".firstclaude", "crew.md")) or []:
        found = FIRST_MATE.match(line.strip())
        if found:
            return found.group(1)
    return None


def task_status(repo, slug):
    """held, closed, unlisted or unreadable, for the slug's row in the repo's Tasks table."""
    lines = fc_fill.read_lines(os.path.join(repo, ".firstclaude", "crew.md"))
    rows = fc_fill.table_rows(lines, "tasks") if lines is not None else None
    if rows is None:
        return "unreadable"
    for row in rows:
        if row.get("task") == slug:
            return "held" if fc_fill.is_held(row) else "closed"
    return "unlisted"


def same_task(pointer, repo, slug):
    return pointer.get("slug") == slug and fc_fill.same_path(pointer.get("repo", ""), repo)


def check(name, repo, slug, force=False):
    """Raise PointerError when the crewmate must not get this task; return quietly otherwise.

    Nothing is written. fc_launch.py spawn calls it before it opens a terminal.
    """
    if not fc_text.whole(SAFE_NAME, name or ""):
        raise PointerError(EXIT_BAD_INPUT, "not a crewmate name: %r" % name)
    if not fc_text.whole(SLUG_RE, slug or ""):
        raise PointerError(EXIT_BAD_INPUT, "bad slug %r: letters, digits, . _ - only" % slug)
    if not repo or not os.path.isdir(repo):
        raise PointerError(EXIT_BAD_INPUT, "no such repo folder: %s" % repo)
    path = pointer_path(name)
    present, exists = read_pointer(name)
    hint = '; clear it with `python fc_pointer.py clear --name %s` once you know it is over' % name
    if exists and present is None and not force:
        raise PointerError(EXIT_CANNOT_TELL, "the pointer of %s cannot be read: %s; look at it, then clear it with `python fc_pointer.py clear --name %s --force`, or pass --force here" % (name, path, name))
    if present is not None and not same_task(present, repo, slug):
        status = task_status(present["repo"], present["slug"])
        if status == "held":
            raise PointerError(EXIT_HELD, "%s already holds the open task %s in %s; one crewmate holds one open task"
                               % (name, present["slug"], fc_fill.project_name(present["repo"], fc_fill.registered_projects())))
        if status != "closed" and not force:
            why = "which that repo does not list" if status == "unlisted" else "whose crew.md cannot be read"
            raise PointerError(EXIT_CANNOT_TELL, "the pointer of %s names task %s in %s, %s%s" % (name, present["slug"], present["repo"], why, hint))
    held, _ = fc_fill.holdings(name, [repo])
    others = [h for h in held if not (h["task"] == slug and fc_fill.same_path(h["repo"], repo))]
    if others:
        listed = "; ".join("%s in %s (%s)" % (h["task"], h["project"], h["state"]) for h in others)
        raise PointerError(EXIT_HELD, "%s already holds %d open task(s): %s; one crewmate holds one open task" % (name, len(others), listed))


def write(name, repo, slug, brief, worktree=None):
    """Write the pointer in one step and return it. No check; call check() first."""
    pointer = {"name": name, "repo": repo, "slug": slug, "brief": brief, "worktree": worktree or "",
               "first_mate": first_mate_of(repo) or "", "time": time.strftime("%Y-%m-%d %H:%M")}
    path = pointer_path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(pointer, handle, indent=2)
        handle.write("\n")
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            break
        except OSError:
            if attempt == 9:
                raise
            time.sleep(0.1)
    return pointer


def set_pointer(name, repo, slug, brief=None, worktree=None, force=False):
    """Check, then write. Returns the record for the JSON line."""
    repo = os.path.abspath(repo) if repo else repo
    check(name, repo, slug, force=force)
    brief = os.path.abspath(brief) if brief else os.path.join(repo, ".firstclaude", "briefs", slug + ".md")
    if not os.path.isfile(brief):
        raise PointerError(EXIT_BAD_INPUT, "brief does not exist: %s" % brief)
    if worktree:
        worktree = os.path.abspath(worktree)
        if not os.path.isdir(worktree):
            raise PointerError(EXIT_BAD_INPUT, "worktree does not exist: %s" % worktree)
    replaced = os.path.isfile(pointer_path(name))
    pointer = write(name, repo, slug, brief, worktree)
    status = task_status(repo, slug)
    record = {"command": "set", "written": True, "replaced": replaced, "path": pointer_path(name), "pointer": pointer, "task": status}
    if status != "held":
        record["note"] = "the Tasks table of %s does not list %s as an open task yet; set its row, or fc_fill.py --free cannot check this pointer" % (repo, slug)
    return record


def clear(name, slug=None, repo=None, force=False):
    """Remove the pointer. With a slug (and a repo) only when it names that task.

    A pointer that cannot be read may name another task, so it is removed only with force.
    """
    if not fc_text.whole(SAFE_NAME, name or ""):
        raise PointerError(EXIT_BAD_INPUT, "not a crewmate name: %r" % name)
    path = pointer_path(name)
    present, exists = read_pointer(name)
    if not exists:
        return {"command": "clear", "cleared": False, "path": path, "note": "no pointer for %s" % name}
    if present is None and not force:
        raise PointerError(EXIT_CANNOT_TELL, "the pointer of %s cannot be read, so it may name another task: %s; look at it, then pass --force; nothing was removed" % (name, path))
    if present is not None and slug:
        other_repo = repo and not fc_fill.same_path(present["repo"], repo)
        if present["slug"] != slug or other_repo:
            raise PointerError(EXIT_HELD, "the pointer of %s names task %s in %s, not %s; nothing was removed" % (name, present["slug"], present["repo"], slug))
    os.remove(path)
    record = {"command": "clear", "cleared": True, "path": path, "was": present}
    if present is None:
        record["note"] = "it could not be read; removed"
    return record


def show(name):
    if not fc_text.whole(SAFE_NAME, name or ""):
        raise PointerError(EXIT_BAD_INPUT, "not a crewmate name: %r" % name)
    present, exists = read_pointer(name)
    if not exists:
        return {"command": "show", "pointer": None, "path": pointer_path(name)}, EXIT_NONE
    record = {"command": "show", "pointer": present, "path": pointer_path(name)}
    if present is None:
        record["note"] = "it cannot be read"
    else:
        record["task"] = task_status(present["repo"], present["slug"])
    return record, EXIT_OK


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: write, show and clear a crewmate's pointer file.",
                                     epilog="What set refuses and the exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    part = sub.add_parser("set", help="at dispatch: the crewmate now holds this task")
    part.add_argument("--name", required=True, help="the crewmate's session name")
    part.add_argument("--repo", required=True, help="the root of the task's repo")
    part.add_argument("--slug", required=True, help="the task's slug")
    part.add_argument("--brief", help="the brief (default <repo>/.firstclaude/briefs/<slug>.md)")
    part.add_argument("--worktree", help="the task's worktree; leave out for a scout without one")
    part.add_argument("--force", action="store_true", help="replace a present pointer that cannot be checked; never one for an open task")
    part = sub.add_parser("clear", help="at the task's end")
    part.add_argument("--name", required=True)
    part.add_argument("--slug", help="clear only a pointer that names this task")
    part.add_argument("--repo", help="with --slug: the task's repo")
    part.add_argument("--force", action="store_true", help="remove a pointer that cannot be read")
    part = sub.add_parser("show")
    part.add_argument("--name", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "set":
            emit(set_pointer(args.name, args.repo, args.slug, args.brief, args.worktree, args.force))
            return EXIT_OK
        if args.command == "clear":
            emit(clear(args.name, args.slug, args.repo, args.force))
            return EXIT_OK
        record, code = show(args.name)
        emit(record)
        return code
    except PointerError as error:
        emit({"command": args.command, "error": error.message, "exit": error.code})
        return error.code


if __name__ == "__main__":
    sys.exit(main())
