#!/usr/bin/env python3
"""fc_projects.py - the list of projects one firstboat session works for.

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

find follows one rule: a project is chosen only when the request names it, and
only one (review 2, #26).
  1. A project is named when its name stands in the request as a whole word, in
     any letter case (a word ends at anything but a letter, a digit, - or _:
     "application" never names app, "tally-cli" never names tally), "how":
     "name"; or when its name or folder name is a folder in a path in the
     request (C:/work/tally/src), "how": "path". Exactly one project named: the
     match, exit 0. Two or more: ask, those offered.
  2. A name of letters only ("tally", "app", "notes") may be an everyday word, so
     a match by it is marked "guess": true, and firstboat confirms it with
     the user, unless the request also names the project plainly: the request is
     the name alone, a path holds it, or it reads "in <name>" or "the <name>
     repo" (or project, repository). A name with a digit, a dash, a dot or an
     underscore ("shop-web") is no everyday word: "guess": false.
  3. No project named: ask. Offered are the projects whose name a word of the
     request contains or begins ("shop" for shop-api and shop-web, "application"
     for app), else those whose description shares a word of four or more letters
     with the request, else every project. Never chosen.

Every subcommand but path prints one JSON line; path prints the bare path, for
use as --repo "$(python fc_projects.py path <name>)".

Exit codes:
  0  done (find: one match, in "match")
  1  find: ask the user, "candidates" lists what could fit; path: no such name
  2  bad input: bad name, a folder that does not exist or holds no .git
  3  remove refused: the project's crew.md still lists open tasks
  4  the registry file cannot be read or written, or is not UTF-8 (a UTF-16 file
     included; a UTF-8 BOM is fine and kept on write)
  5  remove refused: the project's crew.md exists but cannot be read or is not
     UTF-8, so its open tasks are unknown (--with-open-tasks removes it anyway)
  6  add or remove refused: another writer holds projects.md.lock (fc_text.locked)
     for more than 2 s; nothing written. A lock older than 30 s is taken over and
     the answer says so under "lock_note"
  7  add refused: the name or the path is already registered
"""

import argparse
import contextlib
import datetime
import json
import os
import re
import sys

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_text  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_ASK = 1
EXIT_BAD_INPUT = 2
EXIT_OPEN_TASKS = 3
EXIT_NO_FILE = 4
EXIT_CREW_UNREADABLE = 5
EXIT_LOCKED = 6
EXIT_CONFLICT = 7

# Checked with fullmatch: re.match with $ also passes a name ending in a line break
# (review 2, finding 5).
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
LINE_RE = re.compile(r"^-\s+(\S+)\s+(?:\[[^\]]*\]\s+)?`([^`]+)`(?:\s+-\s+(.*?))?(?:\s+\(added\s+([0-9-]+)\))?\s*$")
WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
CLOSED_STATES = ("landed", "dropped")
# A name of letters only may be an everyday word ("tally", "app"): a match by it is a guess.
EVERYDAY_NAME_RE = re.compile(r"[a-z]+")
# Words of a request that say nothing about which project is meant.
COMMON_WORDS = frozenset("the and for add fix new with from that this into make please can you our use get set put run all not out now how why what where when its".split())
HEADER = "# Projects\n\nOne line per project firstboat works for. Written by fc_projects.py; the paths are the user's own checkouts.\n\n"


class ProjectsError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def config_dir():
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    # Set but empty or blank counts as unset, as in fc_install.py's rule (3d05910).
    return value if value and value.strip() else os.path.join(os.path.expanduser("~"), ".claude")


def registry_path():
    return os.path.join(config_dir(), "firstclaude", "projects.md")


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def parse_line(line):
    found = LINE_RE.match(line.strip())
    if not found or not fc_text.whole(NAME_RE, found.group(1)):
        return None
    return {"name": found.group(1), "path": found.group(2).strip(), "desc": (found.group(3) or "").strip(), "added": found.group(4) or ""}


class Unreadable(Exception):
    pass


def load_lines(path):
    """(lines, bom) of a UTF-8 text file, lines without their \\n, split on \\n only.

    str.splitlines would also split at U+2028, U+0085 or a form feed inside a folder
    name (review 2, finding 4). A UTF-8 BOM is taken off and reported, so a write can
    put it back (finding 9). FileNotFoundError passes through; any other read error,
    a UTF-16 file or a byte that is not UTF-8 raises Unreadable with the reason.
    """
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except FileNotFoundError:
        raise
    except OSError as error:
        raise Unreadable("cannot read %s: %s" % (path, error))
    try:
        text = fc_text.decode(raw, path)
    except fc_text.NotUtf8 as error:
        raise Unreadable(str(error))
    return list(fc_text.parse(text).lines), raw.startswith(b"\xef\xbb\xbf")


def read_projects(path=None):
    """The registered projects in file order. A missing file is an empty list.

    A line that is not a project line (the heading, a note, a blank) is skipped;
    of two lines with the same name the first one counts.
    """
    path = path or registry_path()
    try:
        lines = load_lines(path)[0]
    except FileNotFoundError:
        return []
    except Unreadable as error:
        raise ProjectsError(EXIT_NO_FILE, str(error))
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


def write_lines(path, lines, bom=False):
    """Replace the registry in one step, so a reader never sees half a file."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(("\ufeff" if bom else "") + "\n".join(lines).rstrip("\n") + "\n")
        os.replace(tmp, path)
    except OSError as error:
        raise ProjectsError(EXIT_NO_FILE, "cannot write %s: %s" % (path, error))


def raw_lines(path):
    """(lines, bom) of the registry as it is, or the header lines for a new one."""
    try:
        return load_lines(path)
    except FileNotFoundError:
        return HEADER.rstrip("\n").split("\n") + [""], False
    except Unreadable as error:
        raise ProjectsError(EXIT_NO_FILE, str(error))


@contextlib.contextmanager
def registry_lock(registry):
    """fc_text.locked on the registry; a lock held by another writer is exit 6."""
    try:
        with fc_text.locked(registry) as note:
            yield note
    except fc_text.LockBusy as error:
        raise ProjectsError(EXIT_LOCKED, str(error))


def describe(project):
    """The project plus what its folder looks like right now (read only)."""
    out = dict(project)
    out["exists"] = os.path.isdir(project["path"])
    out["has_state"] = os.path.isfile(os.path.join(project["path"], ".firstclaude", "crew.md"))
    return out


def open_tasks(path):
    """Slugs of the tasks in <path>/.firstclaude/crew.md that are not landed or dropped, nor a scout at reported.

    Reads the first Tasks table; a heading after it ends it. No crew.md: no tasks.
    A crew.md that is there but cannot be read raises Unreadable: its tasks are
    unknown, never none (review 2, finding 10).
    """
    try:
        lines = load_lines(os.path.join(path, ".firstclaude", "crew.md"))[0]
    except FileNotFoundError:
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
        if row.get("state", "").lower() == "reported" and row.get("kind", "").lower() == "scout":
            continue  # a scout ends at reported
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
    if not fc_text.whole(NAME_RE, name or ""):
        raise ProjectsError(EXIT_BAD_INPUT, "bad name %r: letters, digits, dot, dash and underscore, at most 64" % name)
    desc = " ".join((desc or "").split())
    if "\n" in path or "\r" in path:
        raise ProjectsError(EXIT_BAD_INPUT, "a path with a line break cannot be stored in the registry")
    if "`" in path or "`" in desc:
        raise ProjectsError(EXIT_BAD_INPUT, "a backtick cannot be stored in the registry")
    registry = registry_path()
    # Several firstboat sessions share the registry: hold its lock from the read to the rename.
    with registry_lock(registry) as note:
        for project in read_projects(registry):
            if project["name"].lower() == name.lower():
                raise ProjectsError(EXIT_CONFLICT, "the name %s is already registered for %s" % (project["name"], project["path"]))
            if same_path(project["path"], path):
                raise ProjectsError(EXIT_CONFLICT, "%s is already registered as %s" % (path, project["name"]))
        project = {"name": name, "path": path.replace("\\", "/"), "desc": desc, "added": today or datetime.date.today().isoformat()}
        lines, bom = raw_lines(registry)
        while lines and not lines[-1].strip():
            lines.pop()
        lines.append(format_line(project))
        write_lines(registry, lines, bom)
    record = {"command": "add", "project": describe(project), "registry": registry}
    if note:
        record["lock_note"] = note
    return record


def list_projects():
    registry = registry_path()
    return {"command": "list", "registry": registry, "projects": [describe(p) for p in read_projects(registry)]}


def words(text):
    return [w.lower().strip("._-") for w in WORD_RE.findall(text or "")]


def whole_word(name):
    """A pattern for name standing alone: no letter, digit, - or _ right before or after it."""
    return r"(?<![\w-])" + re.escape(name) + r"(?![\w-])"


def path_folders(text):
    """The folder names of every path in text (a word holding / or \\), lower case."""
    folders = set()
    for token in text.split():
        if "/" in token or "\\" in token:
            for part in re.split(r"[\\/]+", token.strip("\"'`()<>,;")):
                if part:
                    folders.add(part.lower())
    return folders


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

    text = query.strip().lower()
    folders = path_folders(text)
    named = []
    for project in projects:
        name = project["name"].lower()
        folder = os.path.basename(os.path.normpath(project["path"])).lower()
        if name in folders or folder in folders:
            named.append((project, "path", False))
        elif re.search(whole_word(name), text):
            plain = text == name or re.search(r"(?<![\w-])in\s+" + re.escape(name) + r"(?![\w-])", text) or re.search(
                r"(?<![\w-])the\s+" + re.escape(name) + r"\s+(?:repo|repository|project)(?![\w-])", text)
            named.append((project, "name", not plain and EVERYDAY_NAME_RE.fullmatch(name) is not None))
    if len(named) == 1:
        project, how, guess = named[0]
        record.update({"match": describe(project), "how": how, "guess": guess})
        return record, EXIT_OK
    if len(named) > 1:
        record.update({"ask": True, "why": "the request names more than one project", "candidates": [describe(p) for p, _, _ in named]})
        return record, EXIT_ASK

    long_words = [w for w in asked if len(w) >= 3 and w not in COMMON_WORDS]
    inside = []
    for project in projects:
        labels = [project["name"].lower(), os.path.basename(os.path.normpath(project["path"])).lower()]
        if any(label.startswith(w) or (len(label) >= 3 and label in w) for w in long_words for label in labels):
            inside.append(project)
    if inside:
        record.update({"ask": True, "why": "no project is named as a whole word; a word of the request contains or begins these names", "candidates": [describe(p) for p in inside]})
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
    try:
        still_open = open_tasks(target["path"])
    except Unreadable as error:
        if not with_open_tasks:
            return {"command": "remove", "removed": False, "project": describe(target), "open_tasks": None,
                    "refused": "%s, so its open tasks are unknown; fix it, or pass --with-open-tasks on the user's word" % error}, EXIT_CREW_UNREADABLE
        still_open = None
    if still_open and not with_open_tasks:
        return {"command": "remove", "removed": False, "project": describe(target), "open_tasks": still_open,
                "refused": "its crew.md still lists %d open task(s); land or drop them, or pass --with-open-tasks on the user's word" % len(still_open)}, EXIT_OPEN_TASKS
    with registry_lock(registry) as lock_note:
        kept = []
        lines, bom = raw_lines(registry)
        for line in lines:
            project = parse_line(line)
            if project and project["name"].lower() == target["name"].lower():
                continue
            kept.append(line)
        write_lines(registry, kept, bom)
    record = {"command": "remove", "removed": True, "project": describe(target), "open_tasks": still_open,
              "note": "only the registry line is gone; the folder and its .firstclaude/ are untouched"}
    if lock_note:
        record["lock_note"] = lock_note
    return record, EXIT_OK


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: the list of projects one firstboat session works for.",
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
            # Bytes, so a path outside the console code page prints (review 2, finding 8).
            sys.stdout.buffer.write((found + "\n").encode("utf-8"))
            sys.stdout.flush()
            return EXIT_OK
        record, code = remove(args.name, args.with_open_tasks)
        emit(record)
        return code
    except ProjectsError as error:
        emit({"command": args.command, "error": error.message})
        return error.code


if __name__ == "__main__":
    sys.exit(main())
