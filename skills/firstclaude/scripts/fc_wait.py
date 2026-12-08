#!/usr/bin/env python3
"""fc_wait.py - a crewmate declares that it is waiting on purpose.

A crewmate that starts something long (a build, a full test run, a download) and
will change nothing in its worktree meanwhile says so with this script. While the
wait runs, fc_watch.py does not call the task `stalled`. The wait ends by itself
at its time; the stall clock then starts from there. The task's next report (a
commit on its branch or its report file, made after the declaration) ends it too:
the watcher then removes the file.

  fc_wait.py declare --repo <repo root> --slug <slug> --minutes <n> --reason "<what you wait on>"
  fc_wait.py clear   --repo <repo root> --slug <slug>
  fc_wait.py status  --repo <repo root> [--slug <slug>]

`declare` writes <repo root>/.firstclaude/waits/<slug>.json; a second declare for
the slug replaces the first. More minutes than the cap (the `wait-cap` row of
.firstclaude/config.md, 60 without one) are cut to the cap, and the answer says so.
`clear` removes the file; clearing a wait that does not exist is not an error.
`status` lists every wait on file: running or ended, its reason and its end.

--repo is the checkout that holds .firstclaude/crew.md (the first mate's repo
root), not the task's worktree. Without it the script looks in the current folder
and above, then in the main checkout of the current worktree.

Every call prints one JSON line. Exit codes:
  0  done
  2  bad arguments (minutes not above 0, no reason, a slug that is not a plain name)
  4  no .firstclaude/crew.md found, or its Tasks table has no row for the slug

It writes only under <repo root>/.firstclaude/waits/. Standard library only.
"""

import argparse
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fc_watch  # noqa: E402

EXIT_USAGE = 2
EXIT_NO_STATE = 4
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
REASON_MAX = 200


class WaitError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code


def find_repo(given):
    """The checkout that holds .firstclaude/crew.md, or None."""
    found = fc_watch.find_repo_upward(given or os.getcwd())
    if found or given:
        return found
    common = fc_watch.git(os.getcwd(), "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common and common.strip():
        main = os.path.dirname(os.path.normpath(common.strip()))
        if os.path.isfile(os.path.join(main, ".firstclaude", "crew.md")):
            return main
    return None


def task_row(fc_dir, slug):
    try:
        rows = fc_watch.parse_tasks(os.path.join(fc_dir, "crew.md"))
    except (OSError, UnicodeDecodeError) as error:
        raise WaitError(EXIT_NO_STATE, "cannot read .firstclaude/crew.md: %s" % error)
    for row in rows or []:
        if row.get("task") == slug:
            return row
    raise WaitError(EXIT_NO_STATE, "no row for %r in the Tasks table of .firstclaude/crew.md" % slug)


def declare(fc_dir, slug, minutes, reason, now):
    if not math.isfinite(minutes) or minutes <= 0:
        raise WaitError(EXIT_USAGE, "--minutes must be a number above 0")
    reason = " ".join(reason.split())[:REASON_MAX]
    if not reason:
        raise WaitError(EXIT_USAGE, "--reason must say what you wait on")
    row = task_row(fc_dir, slug)
    cap = fc_watch.wait_cap_minutes(fc_dir)
    granted = min(minutes, cap)
    until = now + granted * 60.0
    # The file keeps the end that was asked for; fc_watch.read_wait cuts it to the cap,
    # so a cut wait reads as capped there too.
    asked_until = now + min(minutes, 1e6) * 60.0
    os.makedirs(os.path.join(fc_dir, "waits"), exist_ok=True)
    fc_watch.save_json(
        fc_watch.wait_path(fc_dir, slug),
        {
            "slug": slug,
            "reason": reason,
            "declared": now,
            "until": asked_until,
            "declared_time": fc_watch.stamp(now),
            "until_time": fc_watch.stamp(until),
            "minutes": granted,
            "asked_minutes": minutes,
        },
    )
    return {
        "event": "wait",
        "slug": slug,
        "reason": reason,
        "minutes": granted,
        "asked_minutes": minutes,
        "capped": minutes > cap,
        "cap_minutes": cap,
        "until": fc_watch.stamp(until),
        "state": row.get("state", ""),
    }


def clear(fc_dir, slug):
    try:
        os.remove(fc_watch.wait_path(fc_dir, slug))
        existed = True
    except FileNotFoundError:
        existed = False
    return {"event": "wait-cleared", "slug": slug, "existed": existed}


def status(fc_dir, only, now):
    try:
        names = sorted(os.listdir(os.path.join(fc_dir, "waits")))
    except OSError:
        names = []
    waits, broken = [], []
    for name in names:
        slug, ext = os.path.splitext(name)
        if ext != ".json" or (only and slug != only):
            continue
        wait, bad = fc_watch.read_wait(fc_dir, slug, now)
        if wait:
            waits.append(dict(fc_watch.describe_wait(wait, now), slug=slug))
        elif bad:
            broken.append(slug)
    return {
        "event": "waits",
        "time": fc_watch.stamp(now),
        "cap_minutes": fc_watch.wait_cap_minutes(fc_dir),
        "waits": waits,
        "broken": broken,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Declare, clear or list a crewmate's wait, so that fc_watch.py does not "
        "call a task stalled while it waits on purpose.",
        epilog="Exit codes: 0 done, 2 bad arguments, 4 no .firstclaude/crew.md or no row for the slug.",
    )
    sub = parser.add_subparsers(dest="command")
    sub.required = True
    for name, text in (
        ("declare", "say that the task waits for --minutes on --reason"),
        ("clear", "end the task's wait now"),
        ("status", "list the waits on file"),
    ):
        part = sub.add_parser(name, help=text, description=text)
        part.add_argument("--repo", default=None, help="checkout that holds .firstclaude/ (the first mate's repo root)")
        part.add_argument("--slug", required=name != "status", default=None, help="the task's slug")
        part.add_argument("--now", type=float, default=None, help=argparse.SUPPRESS)
        if name == "declare":
            part.add_argument("--minutes", type=float, required=True, help="how long the wait may take")
            part.add_argument("--reason", required=True, help="what you wait on, one line")
    args = parser.parse_args(argv)
    now = time.time() if args.now is None else args.now
    try:
        if args.slug is not None and not SLUG.match(args.slug):
            raise WaitError(EXIT_USAGE, "--slug must be a plain task name, found %r" % args.slug)
        repo = find_repo(args.repo)
        if repo is None:
            raise WaitError(EXIT_NO_STATE, ".firstclaude/crew.md not found; name the first mate's repo root with --repo")
        fc_dir = os.path.join(repo, ".firstclaude")
        if args.command == "declare":
            record = declare(fc_dir, args.slug, args.minutes, args.reason, now)
        elif args.command == "clear":
            record = clear(fc_dir, args.slug)
        else:
            record = status(fc_dir, args.slug, now)
    except WaitError as error:
        fc_watch.emit({"event": "error", "error": str(error)})
        return error.code
    record["repo"] = repo
    fc_watch.emit(record)
    return 0


if __name__ == "__main__":
    sys.exit(main())
