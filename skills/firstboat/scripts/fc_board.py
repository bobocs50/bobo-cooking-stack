#!/usr/bin/env python3
"""fc_board.py - one board over every registered project, for a firstboat session of several.

  python fc_board.py [--repo <root>] [--first-mate <name>] [--json]
  python fc_board.py --health [--repo <root>] [--first-mate <name>] [--stall 15] [--json]

Reads the project registry (fc_projects.py, <config dir>/firstclaude/projects.md),
plus the repo given by --repo or the one holding the current folder (a
.firstclaude/crew.md here or above) when the registry does not list it, so a repo
boards without any registry, and, in each project, .firstclaude/crew.md and .firstclaude/decisions.md. Prints a
count line and one table with a Project column, in this order:

  1. the open tasks (every Tasks row not landed or dropped, and no scout at
     reported, which is a scout's end state): kind, state,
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
{"projects": [...], "rows": [...], "counts": {...}, "tangles": [...]}.

Under the count line stands one TANGLE line for each project whose main checkout
was left on a task branch (fc_tangle_lib.py): the branch, the one it should be on,
the command that restores it, and the branch a boat would get from it.

--health is a second board: is each task's crewmate alive? One line per task in state
sent, working or orphaned (a reported row waits on firstboat, not on its
crewmate, and is left out) of --repo, or of every registered project, judged from what this machine already has, never from the crewmate's
screen (fc_watch.signs_of_life):

  fill     the age of the crewmate's fill record. glendonize's status line rewrites
           it at most once a minute while the session runs and its conversation
           changes; an old record means idle, waiting for its user, or closed (or no
           status line that records)
  commit   the newest commit by anyone on the row's Branch since the row's Time
  files    the newest uncommitted file in the row's Worktree since the row's Time
  report   its .firstclaude/reports/<slug>.md, when written since the row's Time

| Project | Task | Crewmate | State | Fill | Commit | Files | Report | Context | Health | Note |

Each sign is the minutes since it, or "-" when there is none (a scout has no branch
or worktree; a worktree that is gone has no files). Context is the fill record's
used percentage, with its tokens and the point where the session compacts when the
record has them. Health is one verdict:

  waiting on the owner?  the crewmate's terminal shows a dialog only the user can
           answer: fc_dialog.py's marker (Notification hook) is newer than the task's
           last dispatch and the session's transcript has not moved past it; the note says
           what it asks and for how long. It wins over every other verdict
  waiting  a wait the crewmate declared (fc_wait.py) still holds
  alive    a sign is younger than 5 minutes
  stalled  the state is working and every sign is older than --stall minutes
  quiet    neither: signs, but none recent (or a state other than working)
  unknown  no sign at all, or a slug or crewmate name the scripts refuse

A row with fresh signs is never stalled, however long the task. The Note column says
what could not be read: a worktree that is gone, a refused slug or name. Shared
signs: rows on the same branch and worktree share commit and files, so for them
fill and report are the ones that tell the crewmates apart.

Read-only: it writes nothing and starts nothing; it asks git only for the branch
of each main checkout, and --health runs only git log and git status, reading,
and messages nobody. A missing or broken
project never stops the board; it gets its row.

Exit codes:
  0  the board was printed
  1  no project is registered and no repo was given or found (one line says so)
  4  the registry file cannot be read, or --repo has no readable crew.md with a
     Tasks table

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
import fc_fill  # type: ignore[import-not-found]  # noqa: E402
import fc_projects  # type: ignore[import-not-found]  # noqa: E402
import fc_tangle_lib  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402
import fc_watch  # type: ignore[import-not-found]  # noqa: E402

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
    """(status, tasks, backlog, decisions, project row or None, firstboat) for one registered project."""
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
        if row.get("task") and row.get("state", "").lower() not in CLOSED and not fc_digest.scout_done(row):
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


def board(now=None, first_mate=None, repo=None):
    """The whole board as a dict; raises fc_projects.ProjectsError when the registry cannot be read.

    first_mate: leave out the projects whose crew.md names another firstboat session.
    repo: a repo the registry may not list; it is added to the projects.
    """
    now = now or datetime.datetime.now()
    projects = fc_projects.read_projects()
    if repo and not any(fc_fill.same_path(project["path"], repo) for project in projects):
        projects.append({"name": os.path.basename(os.path.abspath(repo)), "path": repo})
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
    tangles = [line for line in (fc_tangle_lib.tangle_line(project["path"]) for project in listed if project["status"] != "missing") if line]
    counts = {"projects": len(listed), "tasks": len(tasks), "backlog": len(backlog), "decisions": len(decisions),
              "missing": sum(1 for p in listed if p["status"] == "missing"), "broken": sum(1 for p in listed if p["status"] == "broken")}
    return {"projects": listed, "rows": tasks + backlog + decisions + trouble, "counts": counts, "tangles": tangles, "registered": len(projects), "first_mate": first_mate}


# The states where a crewmate is meant to be at work; a reported row waits on firstboat.
LIVE_STATES = ("sent", "working", "orphaned")
DIALOG_HEALTH = "waiting on the owner?"
HEALTH_COLUMNS = ("project", "task", "crewmate", "state", "fill", "commit", "files", "report", "context", "health", "note")
SIGNS = ("fill", "commit", "files", "report")


def short(count):
    """219000 -> 219k, 1000000 -> 1M."""
    if count >= 1000000:
        return ("%.1fM" % (count / 1000000.0)).replace(".0M", "M")
    return "%dk" % int(round(count / 1000.0))


def context_text(fill):
    """The context column from a fill record: "73% · 219k of ~300k", "22% · 219k of 1M", "41%" or "-"."""
    if not fill or fill.get("used") is None:
        return "-"
    text = "%d%%" % int(round(fill["used"]))
    tokens = fill.get("total_input_tokens")
    if tokens:
        if fill.get("compact_at"):
            text += " \u00b7 %s of ~%s" % (short(tokens), short(fill["compact_at"]))
        elif fill.get("context_window_size"):
            text += " \u00b7 %s of %s" % (short(tokens), short(fill["context_window_size"]))
        else:
            text += " \u00b7 %s" % short(tokens)
    return text


def health_row(project, repo, fc_dir, row, now, stall_s):
    """One --health line for an open Tasks row."""
    slug = row.get("task", "")
    state = row.get("state", "").strip().lower()
    out = {"project": project, "task": slug, "crewmate": row.get("crewmate", ""), "state": state,
           "fill": None, "commit": None, "files": None, "report": None, "context": "-", "health": "unknown", "note": ""}
    notes = []
    if not fc_text.whole(fc_watch.SAFE_SLUG, slug):
        out["note"] = "slug refused by fc_watch: letters, digits, dot, dash, underscore"
        return out
    if not fc_text.is_name(row.get("crewmate", "")):
        notes.append("crewmate name refused, so no fill record")
    life = fc_watch.signs_of_life(repo, fc_dir, row)
    ages = fc_watch.sign_ages(life, now)
    for key in SIGNS:
        out[key] = ages[key]
    out["context"] = context_text(life["fill"])
    wait, _ = fc_watch.read_wait(fc_dir, slug, now)
    out["health"] = fc_watch.life_verdict(state, life, now, stall_s, wait)
    if wait and now < wait["until"]:
        notes.append("waits on %s" % (wait.get("reason") or "something"))
    dialog = fc_watch.read_dialog(fc_dir, slug)
    since = fc_watch.dialog_floor(fc_dir, row)
    if dialog and (since is None or dialog["time"] >= since) and fc_watch.dialog_open(dialog):
        out["health"] = DIALOG_HEALTH
        waited = int(round(max(0.0, now - dialog["time"]) / 60.0))
        notes.append("dialog %s for %d min: %s" % (dialog.get("type") or "?", waited, dialog.get("message") or ""))
    if life["worktree"] and not life["worktree_exists"]:
        notes.append("worktree not found: %s" % life["worktree"])
    out["note"] = "; ".join(notes)
    return out


def repo_health(project, repo, now, stall_s):
    """(rows, error) for one repo's open tasks; error is a line when crew.md cannot be read."""
    fc_dir = os.path.join(repo, ".firstclaude")
    try:
        tasks = fc_watch.parse_tasks(os.path.join(fc_dir, "crew.md"))
    except (OSError, fc_watch.CrewUnreadable) as error:
        return [], "cannot read %s: %s" % (os.path.join(fc_dir, "crew.md"), error)
    if tasks is None:
        return [], "no Tasks table in %s" % os.path.join(fc_dir, "crew.md")
    rows = []
    for row in tasks:
        if row.get("task") and row.get("state", "").strip().lower() in LIVE_STATES:
            rows.append(health_row(project, repo, fc_dir, row, now, stall_s))
    return rows, None


def health(now, stall_s, repo=None, first_mate=None):
    """The --health board as a dict; raises fc_projects.ProjectsError when the registry cannot be read."""
    if repo is not None:
        rows, error = repo_health(os.path.basename(os.path.abspath(repo)), repo, now, stall_s)
        return {"rows": rows, "errors": [error] if error else [], "registered": 1, "repo": repo, "stall_minutes": stall_s / 60.0}
    rows, errors = [], []
    projects = fc_projects.read_projects()
    for project in projects:
        crew_path = os.path.join(project["path"], ".firstclaude", "crew.md")
        if not os.path.isfile(crew_path):
            continue
        if first_mate:
            text = fc_digest.read_text(crew_path)
            if text is not None and fc_digest.first_mate_of(fc_digest.lines_of(text)) != first_mate:
                continue
        its_rows, error = repo_health(project["name"], project["path"], now, stall_s)
        rows += its_rows
        if error:
            errors.append(error)
    return {"rows": rows, "errors": errors, "registered": len(projects), "repo": None, "stall_minutes": stall_s / 60.0}


def render_health(data):
    words = {}
    for row in data["rows"]:
        words[row["health"]] = words.get(row["health"], 0) + 1
    head = "firstclaude health: %d task(s) sent, working or orphaned%s; stalled means working with every sign older than %g min." % (
        len(data["rows"]), "".join(", %d %s" % (words[w], w) for w in (DIALOG_HEALTH, "stalled", "unknown", "quiet", "waiting", "alive") if w in words),
        data["stall_minutes"])
    out = [head]
    for error in data["errors"]:
        out.append("Not readable: %s" % error)
    out += ["", "| Project | Task | Crewmate | State | Fill | Commit | Files | Report | Context | Health | Note |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for row in data["rows"]:
        cells = []
        for column in HEALTH_COLUMNS:
            value = row[column]
            if column in SIGNS:
                value = "-" if value is None else "%d min" % int(value)
            cells.append(cell(value))
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def cell(text):
    return str(text).replace("|", "/").replace("\n", " ").strip()


def render(data):
    counts = data["counts"]
    head = "firstclaude board: %d project(s), %d open task(s), %d backlog item(s), %d open decision(s)." % (
        counts["projects"], counts["tasks"], counts["backlog"], counts["decisions"])
    if data.get("first_mate"):
        head += " Only the projects of firstboat %s (%d registered)." % (data["first_mate"], data.get("registered", counts["projects"]))
    if counts["missing"] or counts["broken"]:
        head += " Not readable: %d missing, %d broken." % (counts["missing"], counts["broken"])
    out = [head] + data["tangles"] + ["", "| Project | Type | Item | Kind | State | Crewmate | Age | Note |", "|---|---|---|---|---|---|---|---|"]
    for row in data["rows"]:
        out.append("| " + " | ".join(cell(row[column]) for column in COLUMNS) + " |")
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: one board over every registered project.",
                                     epilog="Row order, the columns and exit codes: see the top of this file.")
    parser.add_argument("--json", action="store_true", help="one JSON line instead of the table")
    parser.add_argument("--first-mate", metavar="NAME", help="only the projects whose crew.md names this firstboat session")
    parser.add_argument("--health", action="store_true", help="is each open task's crewmate alive: signs of life per task")
    parser.add_argument("--repo", metavar="ROOT", help="board this repo too, registered or not (default: the repo holding the current folder); --health: only this repo")
    parser.add_argument("--stall", type=fc_text.arg_number, default=15.0, metavar="MIN",
                        help="--health: working with every sign older than this is stalled (default 15)")
    parser.add_argument("--test-clock", type=float, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if args.health:
        return main_health(args)
    try:
        data = board(first_mate=args.first_mate, repo=args.repo or fc_watch.find_repo_upward(os.getcwd()))
    except fc_projects.ProjectsError as error:
        print(json.dumps({"error": error.message}) if args.json else error.message)
        return EXIT_NO_FILE
    if not data["registered"]:
        message = "no project is registered in %s" % fc_projects.registry_path()
        print(json.dumps({"error": message, "projects": [], "rows": []}) if args.json else message)
        return EXIT_NONE
    sys.stdout.write((json.dumps(data, sort_keys=True) if args.json else render(data)) + "\n")
    return EXIT_OK


def main_health(args):
    now = args.test_clock if args.test_clock is not None else __import__("time").time()
    try:
        data = health(now, float(args.stall) * 60.0, args.repo, args.first_mate)
    except fc_projects.ProjectsError as error:
        print(json.dumps({"error": error.message}) if args.json else error.message)
        return EXIT_NO_FILE
    if args.repo is not None and data["errors"]:
        print(json.dumps({"error": data["errors"][0]}) if args.json else data["errors"][0])
        return EXIT_NO_FILE
    if not data["registered"]:
        message = "no project is registered in %s" % fc_projects.registry_path()
        print(json.dumps({"error": message, "rows": []}) if args.json else message)
        return EXIT_NONE
    sys.stdout.write((json.dumps(data, sort_keys=True) if args.json else render_health(data)) + "\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
