#!/usr/bin/env python3
"""fc_crew.py - keep a Crew table and its Launch line, so nobody edits them by hand.

Two places hold a Crew table, and every command works on either:
  - the one crew across all projects: <config dir>/firstclaude/crew.md
    (config dir: CLAUDE_CONFIG_DIR, else ~/.claude), beside the project registry,
    holding only "# Crew", the table and the Launch line. The default.
  - with --repo <root>: the Crew table in <root>/.firstclaude/crew.md, for a
    firstboat of that repo alone. That crew.md must exist and hold a Crew table
    (fc_init.py --crew local writes one); a crew.md without one belongs to the
    one crew, and --repo refuses rather than split the crew in two. Only the Crew
    table and the Launch line are rewritten; the First mate: line, Tasks, Backlog
    and History stay byte for byte, line endings included.

The table is

  | Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |

and the line is "Launch up to <N>". fc_fill.py, fc_digest.py and fc_launch.py read them.

  python fc_crew.py add     --name <crewmate> [--ref <ref>] [--session-id <id>]
                            [--opened user|launched] [--tasks-done <n>]
      a new row (Opened user, Chosen now, Tasks done 0 unless given), or, for a
      name already in the table, an update of exactly the cells given.
  python fc_crew.py remove  --name <crewmate> [--with-open-task]
      takes the row out. Refused while the crewmate holds an open task in any
      project, or while that cannot be told (fc_fill.py's free check).
  python fc_crew.py set-cap <N>
      writes "Launch up to <N>": how many terminals firstboat may have
      open at once that it launched itself; 0 means none.
  python fc_crew.py list
  (each with [--repo <root>])

Every subcommand prints one JSON line with the crew and the cap as they now
stand. A missing global file is created by add or set-cap; a repo's crew.md never is. Lines of the file that are
not the Crew table or the Launch line are kept as they are. The file is
replaced in one step. The global file is shared by every firstboat session and a repo's
is also written by fc_task.py, so add, remove and set-cap hold <file>.lock from
the read to the rename (fc_text.py locked: 2 s of waiting, a lock older than
30 s taken over with a "lock_note").

Exit codes:
  0  done
  2  bad input: bad name, a cell with | in it, no such crewmate to remove,
     --repo on a crew.md without a Crew table
  3  remove refused: the crewmate holds an open task, or that cannot be told
  4  the file cannot be read or written; --repo on a repo without .firstclaude/crew.md
  6  the file is locked by another writer for more than 2 s; nothing written

Python 3, standard library only.
"""

import argparse
import contextlib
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
EXIT_BAD_INPUT = 2
EXIT_OPEN_TASK = 3
EXIT_NO_FILE = 4
EXIT_LOCKED = 6

COLUMNS = ("Crewmate", "Ref", "Session ID", "Opened", "Chosen", "Tasks done")
LAUNCH_RE = re.compile(r"^Launch up to\s+([0-9]+)\s*$", re.IGNORECASE)
FIRST_MATE = re.compile(r"^First mate:", re.IGNORECASE)


class CrewError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def is_crew_heading(line):
    stripped = line.strip()
    return stripped.startswith("#") and stripped.lstrip("#").strip().lower() == "crew"


def is_rule(cells):
    return all(set(c) <= set("-: ") for c in cells)


def split(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def read_lines(path):
    """The file's lines without their endings, split on \\n only (fc_text.py); [] for a missing file."""
    try:
        return list(fc_text.read(path).lines)
    except FileNotFoundError:
        return []
    except fc_text.NotUtf8 as error:
        raise CrewError(EXIT_NO_FILE, str(error))
    except OSError as error:
        raise CrewError(EXIT_NO_FILE, "cannot read %s: %s" % (path, error))


def crew_file(repo=None):
    """The crew.md a command works on: the global one, or with repo that repo's, which must hold a Crew table."""
    if not repo:
        return fc_fill.global_crew_path()
    path = os.path.join(os.path.abspath(repo), ".firstclaude", "crew.md")
    if not os.path.isfile(path):
        raise CrewError(EXIT_NO_FILE, "no %s: set the repo up first (fc_init.py)" % path)
    if load(path)[4] is None:
        raise CrewError(EXIT_BAD_INPUT, "%s holds no Crew table: this repo uses the one crew across all projects, so leave out --repo" % path)
    return path


def applies_to(repo):
    """The crew.md whose Crew table and Launch line count for a task in repo:
    the repo's own when its crew.md holds a Crew table, else the global one. A repo
    crew.md that exists but cannot be read raises CrewError (exit 4) naming it: whether
    it holds a Crew table, and so which cap counts, cannot be told."""
    if repo:
        path = os.path.join(os.path.abspath(repo), ".firstclaude", "crew.md")
        if os.path.isfile(path) and load(path)[4] is not None:
            return path
    return fc_fill.global_crew_path()


def load(path):
    """(lines, columns, rows, cap, table span, launch index) of the file; a missing file is empty.

    table span is (first, last) line index of the Crew table, or None; rows are
    dicts by lower-case column name.
    """
    lines = read_lines(path)
    columns = list(COLUMNS)
    rows = []
    span = None
    launch = None
    cap = 0
    inside = False
    done = False
    section = "crew" if not any(is_crew_heading(line) for line in lines) else None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#"):
            section = stripped.lstrip("#").strip().lower()
            if span is not None:
                done = True
            inside = not done and section == "crew"
            continue
        found = LAUNCH_RE.match(stripped)
        if found and launch is None and section == "crew":
            launch, cap = index, int(found.group(1))
        if not inside or done:
            continue
        if not stripped.startswith("|"):
            if span is not None and stripped:
                done = True
            continue
        cells = split(stripped)
        if span is None:
            columns = cells
            span = (index, index)
            continue
        span = (span[0], index)
        if not is_rule(cells):
            rows.append(dict(zip([c.lower() for c in columns], cells)))
    return lines, columns, rows, cap, span, launch


def save(path, lines, columns, rows, cap, span, launch):
    table = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for row in rows:
        table.append("| " + " | ".join(row.get(c.lower(), "") for c in columns) + " |")
    lines = list(lines)
    if span is not None:
        lines[span[0]:span[1] + 1] = table
        shift = len(table) - (span[1] - span[0] + 1)
        end = span[0] + len(table)
        if launch is not None and launch > span[1]:
            launch += shift
    else:
        heading = next((i for i, line in enumerate(lines) if line.strip().startswith("#") and line.strip().lstrip("#").strip().lower() == "crew"), None)
        if heading is None:
            at = 0
            lines[0:0] = ["# Crew", ""] + table + ([""] if lines else [])
            end = 2 + len(table)
            shift = end + 1
        else:
            at = heading + 1
            for index in range(heading + 1, len(lines)):
                stripped = lines[index].strip()
                if stripped.startswith("#"):
                    break
                if FIRST_MATE.match(stripped):
                    at = index + 1
                    break
            lines[at:at] = [""] + table
            end = at + 1 + len(table)
            shift = 1 + len(table)
        if launch is not None and launch >= at:
            launch += shift
    if launch is not None:
        lines[launch] = "Launch up to %d" % cap
    else:
        lines[end:end] = ["", "Launch up to %d" % cap]
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            doc = fc_text.read(path)
        except FileNotFoundError:
            doc = fc_text.parse("")
        fc_text.write(path, doc, lines)
    except fc_text.NotUtf8 as error:
        raise CrewError(EXIT_NO_FILE, str(error))
    except OSError as error:
        raise CrewError(EXIT_NO_FILE, "cannot write %s: %s" % (path, error))


def cell(label, value):
    value = " ".join(str(value).split())
    if "|" in value:
        raise CrewError(EXIT_BAD_INPUT, "%s cannot hold a | : %r" % (label, value))
    return value


@contextlib.contextmanager
def guard(path):
    """crew.md is locked from its read to its rename: every firstboat session shares the global one, and fc_task.py writes a repo's."""
    if not fc_fill.same_path(path, fc_fill.global_crew_path()) and not os.path.isfile(path):
        # a repo without one is refused by the read; no folder is made for its lock
        yield None
        return
    try:
        with fc_text.locked(path) as note:
            yield note
    except fc_text.LockBusy as error:
        raise CrewError(EXIT_LOCKED, str(error))
    except OSError as error:
        raise CrewError(EXIT_NO_FILE, "cannot lock or write %s: %s" % (path, error))


def noted(record, note):
    if note:
        record["lock_note"] = note
    return record


def state(path, rows, cap, **extra):
    record = {"file": path, "crew": rows, "launch_up_to": cap}
    record.update(extra)
    return record


def crew_name(name):
    try:
        return fc_text.check_name(name)
    except fc_text.BadName as error:
        raise CrewError(EXIT_BAD_INPUT, str(error).replace("session name", "crewmate name", 1))


def add(name, ref=None, session_id=None, opened=None, tasks_done=None, repo=None, path=None):
    name = crew_name(name)
    if opened is not None and opened not in ("user", "launched"):
        raise CrewError(EXIT_BAD_INPUT, "--opened is user or launched, not %r" % opened)
    if tasks_done is not None and tasks_done < 0:
        raise CrewError(EXIT_BAD_INPUT, "--tasks-done must be 0 or more")
    path = path or crew_file(repo)
    with guard(path) as note:
        return noted(add_locked(path, name, ref, session_id, opened, tasks_done), note)


def add_locked(path, name, ref, session_id, opened, tasks_done):
    lines, columns, rows, cap, span, launch = load(path)
    given = {}
    if ref is not None:
        given["ref"] = cell("--ref", ref).strip("[]")
    if session_id is not None:
        given["session id"] = cell("--session-id", session_id)
    if opened is not None:
        given["opened"] = opened
    if tasks_done is not None:
        given["tasks done"] = str(tasks_done)
    present = next((row for row in rows if row.get("crewmate") == name), None)
    if present is not None:
        present.update(given)
        row, added = present, False
    else:
        row = {"crewmate": name, "ref": "", "session id": "", "opened": "user", "chosen": time.strftime("%Y-%m-%d %H:%M"), "tasks done": "0"}
        row.update(given)
        rows.append(row)
        added = True
    for key in row:
        if key not in [c.lower() for c in columns]:
            columns.append(next(c for c in COLUMNS if c.lower() == key))
    save(path, lines, columns, rows, cap, span, launch)
    return state(path, rows, cap, command="add", added=added, updated=(not added and bool(given)), row=row)


def remove(name, with_open_task=False, repo=None):
    name = crew_name(name)
    path = crew_file(repo)
    with guard(path) as note:
        lines, columns, rows, cap, span, launch = load(path)
        if not any(row.get("crewmate") == name for row in rows):
            raise CrewError(EXIT_BAD_INPUT, "no crewmate named %s in %s" % (name, path))
        code, line = fc_fill.free_check(name, [os.path.abspath(repo)] if repo else [])
        if code != 0 and not with_open_task:
            raise CrewError(EXIT_OPEN_TASK, "%s; not removed (hand the task on or end it first, or pass --with-open-task on the user's word)" % line)
        rows = [row for row in rows if row.get("crewmate") != name]
        save(path, lines, columns, rows, cap, span, launch)
    return noted(state(path, rows, cap, command="remove", removed=name, free=line), note)


def set_cap(number, repo=None):
    if number < 0:
        raise CrewError(EXIT_BAD_INPUT, "the cap must be 0 or more")
    path = crew_file(repo)
    with guard(path) as note:
        lines, columns, rows, _, span, launch = load(path)
        save(path, lines, columns, rows, number, span, launch)
    return noted(state(path, rows, number, command="set-cap"), note)


def list_crew(repo=None):
    path = crew_file(repo)
    _, _, rows, cap, span, _ = load(path)
    return state(path, rows, cap, command="list", exists=os.path.isfile(path), has_table=span is not None)


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: keep the one Crew table across all projects.",
                                     epilog="The file's shape and the exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    part = sub.add_parser("add", help="a new crewmate, or new cells for one already listed")
    part.add_argument("--name", required=True, help="the crewmate's session name, as ListAgents shows it")
    part.add_argument("--ref", help="its ListAgents ref")
    part.add_argument("--session-id", help="its session id")
    part.add_argument("--opened", help="user (default for a new row) or launched")
    part.add_argument("--tasks-done", type=fc_text.arg_number, help="its Tasks done count")
    part = sub.add_parser("remove", help="take a crewmate out of the table")
    part.add_argument("--name", required=True)
    part.add_argument("--with-open-task", action="store_true", help="remove it although it holds an open task")
    part = sub.add_parser("set-cap", help="write the line Launch up to <N>")
    part.add_argument("number", type=fc_text.arg_number)
    sub.add_parser("list")
    for part in sub.choices.values():
        part.add_argument("--repo", help="the Crew table in <repo>/.firstclaude/crew.md instead of the one across all projects")
    args = parser.parse_args(argv)
    try:
        if args.command == "add":
            emit(add(args.name, args.ref, args.session_id, args.opened, args.tasks_done, repo=args.repo))
        elif args.command == "remove":
            emit(remove(args.name, args.with_open_task, repo=args.repo))
        elif args.command == "set-cap":
            emit(set_cap(args.number, repo=args.repo))
        else:
            emit(list_crew(repo=args.repo))
        return EXIT_OK
    except CrewError as error:
        emit({"command": args.command, "error": error.message, "exit": error.code})
        return error.code


if __name__ == "__main__":
    sys.exit(main())
