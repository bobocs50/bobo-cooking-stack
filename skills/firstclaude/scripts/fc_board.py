#!/usr/bin/env python3
"""fc_board.py - one board over every registered project, for a first mate of several.

  python fc_board.py [--first-mate <name>] [--json]

Reads the project registry (fc_projects.py, <config dir>/firstclaude/projects.md)
and, in each project, .firstclaude/crew.md and .firstclaude/decisions.md. Prints a
count line and one table with a Project column, in this order:

  1. the open tasks (every Tasks row not landed or dropped): kind, state,
     crewmate, age of the state, and the pull request URL in Note;
  2. the Backlog items: kind, "ready" or "waits on <what>", who it came from;
  3. the decisions that are open or held: state, age since asked, the question;
  4. one row per project that could not be read: "missing" (the registered
     folder is gone), "broken" (its crew.md cannot be read or has no Tasks
     table) or "no crew yet" (no .firstclaude/crew.md).

| Project | Type | Item | Kind | State | Crewmate | Age | Note |

--first-mate <name> shows only the projects whose crew.md names that session on
its "First mate:" line, as the start-up digest does. A project that could not
be read has no such line to go by and stays on the board with its row.

Type is task, backlog, decision or project. --json prints one JSON line instead:
{"projects": [...], "rows": [...], "counts": {...}}.

Read-only: it writes nothing, runs no git and starts nothing. A missing or broken
project never stops the board; it gets its row.

Exit codes:
  0  the board was printed
  1  no project is registered (one line says so)
  4  the registry file cannot be read

Python 3, standard library only.
"""

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fc_digest  # type: ignore[import-not-found]  # noqa: E402
import fc_projects  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_NONE = 1
EXIT_NO_FILE = 4
CLOSED = ("landed", "dropped")
COLUMNS = ("project", "type", "item", "kind", "state", "crewmate", "age", "note")


def has_table(lines, heading):
    """Is there a '# <heading>' section with a table header line under it?"""
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            inside = stripped.lstrip("#").strip().lower() == heading
            continue
        if inside and stripped.startswith("|"):
            return True
    return False


def entry(project, kind_of_row, item="-", kind="-", state="-", crewmate="-", age="-", note=""):
    return {"project": project, "type": kind_of_row, "item": item or "-", "kind": kind or "-", "state": state or "-",
            "crewmate": crewmate or "-", "age": age or "-", "note": note or ""}


def read_project(project, now):
    """(status, tasks, backlog, decisions, project row or None, first mate) for one registered project."""
    name = project["name"]
    path = project["path"]
    if not os.path.isdir(path):
        return "missing", [], [], [], entry(name, "project", state="missing", note="folder not found: %s" % path), None
    crew_path = os.path.join(path, ".firstclaude", "crew.md")
    if not os.path.isfile(crew_path):
        return "no crew yet", [], [], [], entry(name, "project", state="no crew yet"), None
    text = fc_digest.read_text(crew_path)
    if text is None:
        return "broken", [], [], [], entry(name, "project", state="broken", note="cannot read %s" % crew_path), None
    lines = fc_digest.lines_of(text)
    mate = fc_digest.first_mate_of(lines)
    if not has_table(lines, "tasks"):
        return "broken", [], [], [], entry(name, "project", state="broken", note="no Tasks table in %s" % crew_path), mate

    tasks = []
    for row in fc_digest.table(lines, "tasks"):
        if row.get("task") and row.get("state", "").lower() not in CLOSED:
            tasks.append(entry(name, "task", row["task"], row.get("kind"), row.get("state", "").lower(), row.get("crewmate"),
                               fc_digest.age(row.get("time", ""), now), row.get("pr", "")))
    backlog = []
    for row in fc_digest.table(lines, "backlog"):
        if row.get("item"):
            waits = row.get("waits on", "").strip()
            state = "ready" if waits.lower() in ("nothing", "-", "") else "waits on %s" % waits
            note = "from %s" % row["from"] if row.get("from") else ""
            backlog.append(entry(name, "backlog", row["item"], row.get("kind"), state, note=note))
    decisions = []
    text = fc_digest.read_text(os.path.join(path, ".firstclaude", "decisions.md"))
    for row in fc_digest.table(fc_digest.lines_of(text), "decisions") if text else []:
        state = row.get("state", "").lower()
        if state in ("open", "held"):
            question = row.get("question", "")
            task = row.get("task", "").strip()
            note = "%s: %s" % (task, question) if task and task != "-" else question
            decisions.append(entry(name, "decision", row.get("id") or "?", state=state, age=fc_digest.age(row.get("asked", ""), now), note=note))
    return "ok", tasks, backlog, decisions, None, mate


def board(now=None, first_mate=None):
    """The whole board as a dict; raises fc_projects.ProjectsError when the registry cannot be read.

    first_mate: leave out the projects whose crew.md names another first mate.
    """
    now = now or datetime.datetime.now()
    projects = fc_projects.read_projects()
    tasks, backlog, decisions, trouble, listed = [], [], [], [], []
    for project in projects:
        try:
            status, its_tasks, its_backlog, its_decisions, row, mate = read_project(project, now)
        except Exception as error:
            status, its_tasks, its_backlog, its_decisions, mate = "broken", [], [], [], None
            row = entry(project["name"], "project", state="broken", note=str(error)[:120])
        if first_mate and mate != first_mate and (status == "ok" or mate):
            continue
        listed.append({"name": project["name"], "path": project["path"], "status": status, "first_mate": mate})
        tasks += its_tasks
        backlog += its_backlog
        decisions += its_decisions
        if row:
            trouble.append(row)
    counts = {"projects": len(listed), "tasks": len(tasks), "backlog": len(backlog), "decisions": len(decisions),
              "missing": sum(1 for p in listed if p["status"] == "missing"), "broken": sum(1 for p in listed if p["status"] == "broken")}
    return {"projects": listed, "rows": tasks + backlog + decisions + trouble, "counts": counts, "registered": len(projects), "first_mate": first_mate}


def cell(text):
    return str(text).replace("|", "/").replace("\n", " ").strip()


def render(data):
    counts = data["counts"]
    head = "firstclaude board: %d project(s), %d open task(s), %d backlog item(s), %d open decision(s)." % (
        counts["projects"], counts["tasks"], counts["backlog"], counts["decisions"])
    if data.get("first_mate"):
        head += " Only the projects of first mate %s (%d registered)." % (data["first_mate"], data.get("registered", counts["projects"]))
    if counts["missing"] or counts["broken"]:
        head += " Not readable: %d missing, %d broken." % (counts["missing"], counts["broken"])
    out = [head, "", "| Project | Type | Item | Kind | State | Crewmate | Age | Note |", "|---|---|---|---|---|---|---|---|"]
    for row in data["rows"]:
        out.append("| " + " | ".join(cell(row[column]) for column in COLUMNS) + " |")
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: one board over every registered project.",
                                     epilog="Row order, the columns and exit codes: see the top of this file.")
    parser.add_argument("--json", action="store_true", help="one JSON line instead of the table")
    parser.add_argument("--first-mate", metavar="NAME", help="only the projects whose crew.md names this first mate")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        data = board(first_mate=args.first_mate)
    except fc_projects.ProjectsError as error:
        print(json.dumps({"error": error.message}) if args.json else error.message)
        return EXIT_NO_FILE
    if not data["registered"]:
        message = "no project is registered in %s" % fc_projects.registry_path()
        print(json.dumps({"error": message, "projects": [], "rows": []}) if args.json else message)
        return EXIT_NONE
    sys.stdout.write((json.dumps(data, sort_keys=True) if args.json else render(data)) + "\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
