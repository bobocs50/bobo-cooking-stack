#!/usr/bin/env python3
"""fc_projects.py - the list of projects one first mate works for.

Standard library only; Windows, macOS, Linux.

  python fc_projects.py add    --path <folder> [--name <name>] [--desc <text>]
  python fc_projects.py list
  python fc_projects.py find   -- <words of the request or a name> ...
                               (the -- keeps a word like --version from being read as an option)
  python fc_projects.py path   <name>
  python fc_projects.py remove --name <name> [--with-open-tasks]

The registry is one file, <config dir>/firstclaude/projects.md (config dir:
CLAUDE_CONFIG_DIR, else ~/.claude), one line per project:

  - <name> `<absolute path>` - <description> (added <YYYY-MM-DD>)

The path is the user's existing checkout; nothing is cloned. Every project keeps
its own <path>/.firstclaude/ folder with its landing mode and its tasks. This
script only reads the projects (is the folder there, does it hold a .git, does
its crew.md list open tasks); it never writes into one and runs no git.

find follows one rule: go on with one confident match, ask when two or none fit.
  1. A project whose name is the query, or stands in the query as a word of its
     own ("the flag in tally" names tally), is a match by "name". Two or more
     such names: ask.
  2. Otherwise a project whose name or folder name begins with a query word of
     three or more letters, or the other way round ("tal" or "tally-cli" for
     tally), is a match by "partial" when it is the only one. Two or more: ask.
     Everyday words (the, add, fix, for, ...) are not used for this.
  3. Otherwise projects whose description shares a word of four or more letters
     with the query are offered as candidates, never chosen: ask.
  4. Nothing fits: ask, with every project as a candidate.

Every subcommand but path prints one JSON line; path prints the bare path, for
use as --repo "$(python fc_projects.py path <name>)".

Exit codes:
  0  done (find: one match, in "match")
  1  find: ask the user, "candidates" lists what could fit; path: no such name
  2  bad input: bad name, a folder that does not exist or holds no .git
  3  remove refused: the project's crew.md still lists open tasks
  4  the registry file cannot be read or written
  7  add refused: the name or the path is already registered
"""

import argparse
import datetime
import json
import os
import re
import sys

EXIT_OK = 0
EXIT_ASK = 1
EXIT_BAD_INPUT = 2
EXIT_OPEN_TASKS = 3
EXIT_NO_FILE = 4
EXIT_CONFLICT = 7

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
LINE_RE = re.compile(r"^-\s+(\S+)\s+(?:\[[^\]]*\]\s+)?`([^`]+)`(?:\s+-\s+(.*?))?(?:\s+\(added\s+([0-9-]+)\))?\s*$")
WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
CLOSED_STATES = ("landed", "dropped")
# Words of a request that say nothing about which project is meant.
COMMON_WORDS = frozenset("the and for add fix new with from that this into make please can you our use get set put run all not out now how why what where when its".split())
HEADER = "# Projects\n\nOne line per project the first mate works for. Written by fc_projects.py; the paths are the user's own checkouts.\n\n"


class ProjectsError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def registry_path():
    return os.path.join(config_dir(), "firstclaude", "projects.md")


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def parse_line(line):
    found = LINE_RE.match(line.strip())
    if not found or not NAME_RE.match(found.group(1)):
        return None
    return {"name": found.group(1), "path": found.group(2).strip(), "desc": (found.group(3) or "").strip(), "added": found.group(4) or ""}


def read_projects(path=None):
    """The registered projects in file order. A missing file is an empty list.

    A line that is not a project line (the heading, a note, a blank) is skipped;
    of two lines with the same name the first one counts.
    """
    path = path or registry_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as error:
        raise ProjectsError(EXIT_NO_FILE, "cannot read %s: %s" % (path, error))
    projects = []
    seen = set()
    for line in lines:
        project = parse_line(line)
        if project and project["name"].lower() not in seen:
            seen.add(project["name"].lower())
            projects.append(project)
    return projects


def format_line(project):
    text = "- %s `%s`" % (project["name"], project["path"])
    if project.get("desc"):
        text += " - %s" % project["desc"]
    if project.get("added"):
        text += " (added %s)" % project["added"]
    return text


def write_lines(path, lines):
    """Replace the registry in one step, so a reader never sees half a file."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines).rstrip("\n") + "\n")
        os.replace(tmp, path)
    except OSError as error:
        raise ProjectsError(EXIT_NO_FILE, "cannot write %s: %s" % (path, error))


def raw_lines(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().splitlines()
    except FileNotFoundError:
        return HEADER.rstrip("\n").split("\n") + [""]
    except (OSError, UnicodeDecodeError) as error:
        raise ProjectsError(EXIT_NO_FILE, "cannot read %s: %s" % (path, error))


def describe(project):
    """The project plus what its folder looks like right now (read only)."""
    out = dict(project)
    out["exists"] = os.path.isdir(project["path"])
    out["has_state"] = os.path.isfile(os.path.join(project["path"], ".firstclaude", "crew.md"))
    return out


def open_tasks(path):
    """Slugs of the tasks in <path>/.firstclaude/crew.md that are not landed or dropped.

    Reads the first Tasks table; a heading after it ends it. No crew.md: no tasks.
    """
    try:
        with open(os.path.join(path, ".firstclaude", "crew.md"), "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    slugs = []
    inside = False
    header = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if header is not None:
                break
            inside = stripped.lstrip("#").strip().lower() == "tasks"
            continue
        if not inside or not stripped.startswith("|"):
            continue
        cells = [c.strip().strip("`").strip() for c in stripped.strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        row = dict(zip(header, cells))
        if row.get("task") and row.get("state", "").lower() not in CLOSED_STATES:
            slugs.append(row["task"])
    return slugs


# ---------------------------------------------------------------- commands


def default_name(path):
    base = os.path.basename(os.path.normpath(path))
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-.")
    return name[:64]


def add(path, name=None, desc="", today=None):
    if not path or not os.path.isdir(path):
        raise ProjectsError(EXIT_BAD_INPUT, "no such folder: %s" % path)
    path = os.path.abspath(path)
    if not os.path.exists(os.path.join(path, ".git")):
        raise ProjectsError(EXIT_BAD_INPUT, "%s holds no .git: register the root of a checkout" % path)
    name = name or default_name(path)
    if not NAME_RE.match(name or ""):
        raise ProjectsError(EXIT_BAD_INPUT, "bad name %r: letters, digits, dot, dash and underscore, at most 64" % name)
    desc = " ".join((desc or "").split())
    if "`" in path or "`" in desc:
        raise ProjectsError(EXIT_BAD_INPUT, "a backtick cannot be stored in the registry")
    registry = registry_path()
    for project in read_projects(registry):
        if project["name"].lower() == name.lower():
            raise ProjectsError(EXIT_CONFLICT, "the name %s is already registered for %s" % (project["name"], project["path"]))
        if same_path(project["path"], path):
            raise ProjectsError(EXIT_CONFLICT, "%s is already registered as %s" % (path, project["name"]))
    project = {"name": name, "path": path.replace("\\", "/"), "desc": desc, "added": today or datetime.date.today().isoformat()}
    lines = raw_lines(registry)
    while lines and not lines[-1].strip():
        lines.pop()
    lines.append(format_line(project))
    write_lines(registry, lines)
    return {"command": "add", "project": describe(project), "registry": registry}


def list_projects():
    registry = registry_path()
    return {"command": "list", "registry": registry, "projects": [describe(p) for p in read_projects(registry)]}


def words(text):
    return [w.lower().strip("._-") for w in WORD_RE.findall(text or "")]


def find(query, projects=None):
    """(record, exit code): one match, or the candidates to ask the user about."""
    projects = read_projects() if projects is None else projects
    record = {"command": "find", "query": query, "match": None, "how": None, "ask": False, "candidates": []}
    asked = [w for w in words(query) if w]
    if not asked:
        raise ProjectsError(EXIT_BAD_INPUT, "nothing to look for")
    if not projects:
        record.update({"ask": True, "why": "no project is registered"})
        return record, EXIT_ASK

    whole = query.strip().lower()
    named = [p for p in projects if p["name"].lower() == whole or p["name"].lower().strip("._-") in asked]
    if len(named) == 1:
        record.update({"match": describe(named[0]), "how": "name"})
        return record, EXIT_OK
    if len(named) > 1:
        record.update({"ask": True, "why": "the request names more than one project", "candidates": [describe(p) for p in named]})
        return record, EXIT_ASK

    long_words = [w for w in asked if len(w) >= 3 and w not in COMMON_WORDS]
    partial = []
    for project in projects:
        labels = [project["name"].lower(), os.path.basename(os.path.normpath(project["path"])).lower()]
        if any(label.startswith(w) or (len(label) >= 3 and w.startswith(label)) for w in long_words for label in labels):
            partial.append(project)
    if len(partial) == 1:
        record.update({"match": describe(partial[0]), "how": "partial"})
        return record, EXIT_OK
    if len(partial) > 1:
        record.update({"ask": True, "why": "more than one project name fits", "candidates": [describe(p) for p in partial]})
        return record, EXIT_ASK

    longer = set(w for w in asked if len(w) >= 4)
    by_desc = [p for p in projects if longer & set(w for w in words(p["desc"]) if len(w) >= 4)]
    if by_desc:
        record.update({"ask": True, "why": "no project is named; these descriptions share a word with the request", "candidates": [describe(p) for p in by_desc]})
        return record, EXIT_ASK
    record.update({"ask": True, "why": "no project fits", "candidates": [describe(p) for p in projects]})
    return record, EXIT_ASK


def path_of(name):
    for project in read_projects():
        if project["name"].lower() == (name or "").lower():
            return project["path"]
    return None


def remove(name, with_open_tasks=False):
    registry = registry_path()
    target = None
    for project in read_projects(registry):
        if project["name"].lower() == (name or "").lower():
            target = project
    if target is None:
        raise ProjectsError(EXIT_BAD_INPUT, "no project named %s" % name)
    still_open = open_tasks(target["path"])
    if still_open and not with_open_tasks:
        return {"command": "remove", "removed": False, "project": describe(target), "open_tasks": still_open,
                "refused": "its crew.md still lists %d open task(s); land or drop them, or pass --with-open-tasks on the user's word" % len(still_open)}, EXIT_OPEN_TASKS
    kept = []
    for line in raw_lines(registry):
        project = parse_line(line)
        if project and project["name"].lower() == target["name"].lower():
            continue
        kept.append(line)
    write_lines(registry, kept)
    return {"command": "remove", "removed": True, "project": describe(target), "open_tasks": still_open,
            "note": "only the registry line is gone; the folder and its .firstclaude/ are untouched"}, EXIT_OK


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: the list of projects one first mate works for.",
                                     epilog="File shape, the matching rule and exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    part = sub.add_parser("add")
    part.add_argument("--path", required=True, help="the root of the user's existing checkout")
    part.add_argument("--name", help="short name (default: the folder's name)")
    part.add_argument("--desc", default="", help="one line on what the project is")
    sub.add_parser("list")
    part = sub.add_parser("find")
    part.add_argument("query", nargs="+", help="a name, or the words of the user's request")
    part = sub.add_parser("path")
    part.add_argument("name")
    part = sub.add_parser("remove")
    part.add_argument("--name", required=True)
    part.add_argument("--with-open-tasks", action="store_true", help="remove the line although crew.md lists open tasks")
    args = parser.parse_args(argv)
    try:
        if args.command == "add":
            emit(add(args.path, args.name, args.desc))
            return EXIT_OK
        if args.command == "list":
            emit(list_projects())
            return EXIT_OK
        if args.command == "find":
            record, code = find(" ".join(args.query))
            emit(record)
            return code
        if args.command == "path":
            found = path_of(args.name)
            if found is None:
                return EXIT_ASK
            sys.stdout.write(found + "\n")
            return EXIT_OK
        record, code = remove(args.name, args.with_open_tasks)
        emit(record)
        return code
    except ProjectsError as error:
        emit({"command": args.command, "error": error.message})
        return error.code


if __name__ == "__main__":
    sys.exit(main())
