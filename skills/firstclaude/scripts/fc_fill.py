#!/usr/bin/env python3
"""fc_fill.py - how full a crewmate's session is, and whether it is free for a task.

  python fc_fill.py --name <crewmate> [--max-age 30]
      prints "<name> <percent>% <age> min" and exits 0;
      exits 3 with a one-line reason when there is no record, it cannot be read,
      or it is older than --max-age minutes, so a stale number is never used.
  python fc_fill.py [--repo <repo root>] [--all] [--max-age 30]
      prints a table of every crewmate; exits 0, or 4 with one line when no Crew
      table is found or the repo's crew.md cannot be read (not UTF-8, e.g. UTF-16).
      Which Crew table:
        --repo given, or ./.firstclaude/crew.md exists: that repo's own table,
            | Crewmate | Fill | Age |, as before. Only when that crew.md holds no
            Crew table (its crew is the one crew below) the global one is read.
        --all, or run outside a repo: the one crew across all projects,
            <config dir>/firstclaude/crew.md (only "# Crew" with its table and the
            "Launch up to <N>" line; each repo's crew.md keeps Tasks, Backlog and
            History). Printed as | Crewmate | Fill | Age | Project | Task |: the
            project and task each crewmate holds right now, "-" when free.
  python fc_fill.py --free <crewmate> [--repo <repo root>]
      is this crewmate free anywhere? Run before a dispatch. One line, and
        exit 0  free: no open task in any project
        exit 1  it holds a task; the line names project, task and state
        exit 5  cannot tell: its pointer names a repo or a task that cannot be read,
                or the project registry or a project's crew.md cannot be read

What a crewmate holds comes from two places: its pointer file
<config dir>/firstclaude/crew/<name>.json (written at dispatch, it names the repo)
and the Tasks table of every registered project (fc_projects.py) plus --repo, so a
forgotten pointer does not make a busy crewmate look free. A task is held while
its State is sent, working or orphaned. A reported task waits on the first mate or
the user, not on its crewmate, which is free for the next one; while a fix for it
runs the row is working again (landing.md step 5.8).

The fill records are <config dir>/firstclaude/fill/<name>.json, written by
glendonize's status line script (CLAUDE_CONFIG_DIR, else ~/.claude). A session
without that status line has none. Exit 2 is a usage error. Reads only; Python 3,
standard library only.
"""

import argparse
import datetime
import json
import math
import os
import re
import sys
import time

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_text  # type: ignore[import-not-found]  # noqa: E402

# Checked with fullmatch: a trailing line break no longer passes (review 2).
# ASCII digits only: strptime also takes Arabic-Indic digits (fixes-review #9).
FILL_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}")
# A record this far ahead of the clock is not trusted (review 2, finding 23).
FUTURE_TOLERANCE_MIN = 5.0
HELD_STATES = ("sent", "working", "orphaned")


def config_dir():
    """CLAUDE_CONFIG_DIR, else ~/.claude. Set but empty counts as unset, read the way Claude Code reads it
    (asserted, not checked), so a reader finds what the session wrote; fc_install.py refuses that case."""
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    # Set but empty or blank counts as unset, as in fc_install.py's rule (3d05910).
    return value if value and value.strip() else os.path.join(os.path.expanduser("~"), ".claude")


def pointer_path(name):
    """<config dir>/firstclaude/crew/<stem>.json, the stem from fc_text.name_stem."""
    return os.path.join(config_dir(), "firstclaude", "crew", fc_text.name_stem(name) + ".json")


def fill_path(name):
    """<config dir>/firstclaude/fill/<stem>.json, the stem from fc_text.name_stem."""
    return os.path.join(config_dir(), "firstclaude", "fill", fc_text.name_stem(name) + ".json")


def read_fill(name, max_age):
    """Return (percent, age_minutes, None) for a fresh record, else (None, None, reason)."""
    if not fc_text.is_name(name):
        return None, None, "not a crewmate name: %r" % name
    path = fill_path(name)
    if not os.path.isfile(path):
        return None, None, "no fill recorded for %s (its status line may not record it)" % name
    try:
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        used = record["used_percentage"]
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            raise ValueError("used_percentage is not a number")
        if not math.isfinite(used) or not 0 <= used <= 100:
            raise ValueError("used_percentage %r is not a percentage" % used)
        if not fc_text.whole(FILL_TIME, str(record["time"])[:19]):
            raise ValueError("time %r is not YYYY-MM-DDTHH:MM:SS in ASCII digits" % record["time"])
        when = datetime.datetime.strptime(str(record["time"])[:19], "%Y-%m-%dT%H:%M:%S")
    except Exception as error:
        return None, None, "fill record for %s cannot be read: %s" % (name, str(error)[:80])
    age = (datetime.datetime.now() - when).total_seconds() / 60.0
    if age < -FUTURE_TOLERANCE_MIN:
        return None, None, "fill record for %s is dated %d min in the future, not used" % (name, int(-age))
    age = max(0.0, age)
    if age > max_age:
        return None, None, "fill for %s is %d min old (max %d), too old to use" % (name, int(age), max_age)
    return used, age, None


def read_record(name):
    """The crewmate's fill record as a sign of life, or None without a readable one.

    {"time": epoch seconds, "used": percent or None, "total_input_tokens",
    "context_window_size", "compact_at": each a number or None}. Unlike read_fill it
    keeps an old record: its age is the evidence. glendonize's status line rewrites
    the record each time it runs and the minute or the value changed, so at most once
    a minute; Claude Code runs the status line when the conversation changes. An old
    record means the session has said nothing since: idle, waiting for its user, or
    closed (or a status line that does not record).
    """
    if not fc_text.is_name(name):
        return None
    path = fill_path(name)
    try:
        with open(path, "rb") as handle:
            record = json.loads(fc_text.decode(handle.read(), path))
        if not fc_text.whole(FILL_TIME, str(record["time"])[:19]):
            return None
        when = time.mktime(time.strptime(str(record["time"])[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:
        return None
    if not isinstance(record, dict):
        return None

    def number(key, low=0, high=None):
        value = record.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        if value < low or (high is not None and value > high):
            return None
        return value

    return {"time": when, "used": number("used_percentage", 0, 100), "total_input_tokens": number("total_input_tokens"),
            "context_window_size": number("context_window_size"), "compact_at": number("compact_at")}


def global_crew_path():
    """The one Crew table across all projects, beside the project registry."""
    return os.path.join(config_dir(), "firstclaude", "crew.md")


def read_lines(path):
    """The lines of a UTF-8 file (a BOM taken off), split on \\n only, or None when it is
    missing or unreadable; unreadable() tells the two apart."""
    try:
        with open(path, "rb") as handle:
            text = fc_text.decode(handle.read(), path)
    except (OSError, fc_text.NotUtf8):
        return None
    return list(fc_text.parse(text).lines)


def unreadable(path):
    """True when the file is there but cannot be read as UTF-8 (a UTF-16 file, a Latin-1
    byte): its rows are unknown, never none (review 2)."""
    return os.path.isfile(path) and read_lines(path) is None


def table_rows(lines, heading):
    """Rows (dicts by lower-case header) of the first table under '# <heading>', or None
    when there is no such table. A later heading ends it."""
    rows = []
    inside = False
    header = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if header is not None:
                break
            inside = stripped.lstrip("#").strip().lower() == heading
            continue
        if not inside or not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        rows.append(dict(zip(header, cells)))
    return rows if header is not None else None


def crew_names_in(path):
    """Names in the Crew table of the crew.md at path, or None when there is none."""
    lines = read_lines(path)
    if lines is None:
        return None
    rows = table_rows(lines, "crew")
    if rows is None:
        return None
    return [row["crewmate"] for row in rows if row.get("crewmate")]


def crew_names(repo):
    """Names in the Crew table of <repo>/.firstclaude/crew.md, or None when there is none."""
    return crew_names_in(os.path.join(repo, ".firstclaude", "crew.md"))


def global_crew_names():
    """Names in the one Crew table across all projects, or None when there is none."""
    return crew_names_in(global_crew_path())


def launch_cap(path=None):
    """N of the "Launch up to <N>" line of a crew.md (default: the global one); 0 without it.

    Only the Crew part counts: the "# Crew" section, or, in a file without that
    heading, the lines before the first heading. A look-alike line elsewhere is
    no cap."""
    lines = read_lines(path or global_crew_path()) or []
    headings = [line.strip().lstrip("#").strip().lower() for line in lines if line.strip().startswith("#")]
    section = None if "crew" in headings else "crew"
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            section = stripped.lstrip("#").strip().lower()
            continue
        found = re.match(r"^Launch up to\s+([0-9]+)\s*$", stripped, re.IGNORECASE)
        if found and section == "crew":
            return int(found.group(1))
    return 0


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def read_registry():
    """The project registry (fc_projects.py), or None when it cannot be read."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import fc_projects  # type: ignore[import-not-found]

        return fc_projects.read_projects()
    except Exception:
        return None


def registered_projects():
    """The project registry (fc_projects.py); [] when it cannot be read."""
    projects = read_registry()
    return projects if projects is not None else []


def project_name(repo, projects):
    """The registered name of the repo, else its folder name."""
    for project in projects:
        if same_path(project["path"], repo):
            return project["name"]
    return os.path.basename(os.path.normpath(repo)) or repo


def is_held(row):
    """Does this Tasks row still occupy its crewmate?"""
    return row.get("state", "").strip().lower() in HELD_STATES


def holdings(name, extra_repos=()):
    """What the crewmate holds across all projects: (held, unknown).

    held: dicts with project, repo, task, state, one per open task. unknown:
    one-line reasons why a pointer could not be checked.
    """
    projects = read_registry()
    held = []
    unknown = []
    seen = set()
    if projects is None:
        unknown.append("the project registry cannot be read")
        projects = []

    def add(repo, row):
        key = (os.path.normcase(os.path.realpath(repo)), row.get("task"))
        if key not in seen:
            seen.add(key)
            held.append({"project": project_name(repo, projects), "repo": repo, "task": row.get("task"), "state": row.get("state", "").strip().lower()})

    pointer_file = pointer_path(name)
    if os.path.isfile(pointer_file):
        pointer = None
        try:
            with open(pointer_file, encoding="utf-8") as handle:
                pointer = json.load(handle)
        except (OSError, ValueError):
            pass
        repo = pointer.get("repo") if isinstance(pointer, dict) else None
        slug = pointer.get("slug") if isinstance(pointer, dict) else None
        if not (isinstance(repo, str) and repo and isinstance(slug, str) and slug):
            unknown.append("the pointer of %s cannot be read: %s" % (name, pointer_file))
        else:
            lines = read_lines(os.path.join(repo, ".firstclaude", "crew.md"))
            rows = table_rows(lines, "tasks") if lines is not None else None
            if rows is None:
                unknown.append("the pointer of %s names task %s in %s, whose crew.md cannot be read" % (name, slug, repo))
            else:
                match = [row for row in rows if row.get("task") == slug]
                if not match:
                    unknown.append("the pointer of %s names task %s, which %s does not list" % (name, slug, repo))
                elif is_held(match[0]):
                    add(repo, match[0])

    repos = [project["path"] for project in projects] + [repo for repo in extra_repos if repo]
    for repo in repos:
        crew_file = os.path.join(repo, ".firstclaude", "crew.md")
        lines = read_lines(crew_file)
        if lines is None:
            if unreadable(crew_file):
                unknown.append("%s cannot be read (not UTF-8?)" % crew_file)
            continue
        for row in table_rows(lines, "tasks") or []:
            if row.get("task") and row.get("crewmate") == name and is_held(row):
                add(repo, row)
    return held, unknown


def free_check(name, extra_repos=()):
    """(exit code, one line): 0 free, 1 holds a task, 5 cannot tell."""
    if not fc_text.is_name(name):
        return 2, "not a crewmate name: %r" % name
    held, unknown = holdings(name, extra_repos)
    if held:
        listed = "; ".join("%s in %s (%s)" % (h["task"], h["project"], h["state"]) for h in held)
        return 1, "%s holds %d open task(s): %s" % (name, len(held), listed)
    if unknown:
        return 5, "cannot tell whether %s is free: %s" % (name, "; ".join(unknown))
    return 0, "%s is free: no open task in any project" % name


def fill_cells(name, max_age):
    used, age, reason = read_fill(name, max_age)
    if reason or used is None or age is None:
        return "-", reason
    return "%d%%" % int(round(used)), "%d min" % int(age)


def main():
    # UTF-8 whatever the console code page: a reason quoting a name or a time outside
    # cp1252 crashed the print (fixes-review #9).
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser(description="A crewmate's context fill and whether it is free, from its records.",
                                     epilog="Which Crew table is read and the exit codes: see the top of this file.")
    parser.add_argument("--name", help="the crewmate's session name: print its fill")
    parser.add_argument("--free", metavar="NAME", help="is this crewmate free in every project? exit 0 free, 1 holds a task, 5 cannot tell")
    parser.add_argument("--repo", help="repo root holding .firstclaude/ (table mode; default: the current folder if it has one)")
    parser.add_argument("--all", action="store_true", help="table mode: the one crew across all projects, with the project and task each holds")
    parser.add_argument("--max-age", type=int, default=30, help="minutes after which a record is too old (default 30)")
    args = parser.parse_args()
    if args.max_age < 0:
        parser.error("--max-age must be 0 or more")
    if args.name is not None and args.free is not None:
        parser.error("--name and --free do not go together")
    if args.free is not None:
        code, line = free_check(args.free, [args.repo] if args.repo else [])
        if code == 2:
            parser.error(line)
        print(line)
        return code
    if args.name is not None:
        used, age, reason = read_fill(args.name, args.max_age)
        if reason or used is None or age is None:
            print(reason)
            return 3
        print("%s %d%% %d min" % (args.name, int(round(used)), int(age)))
        return 0

    repo = args.repo
    if repo is None and not args.all and os.path.isfile(os.path.join(".", ".firstclaude", "crew.md")):
        repo = "."
    names = None
    if repo is not None and not args.all:
        crew_file = os.path.join(repo, ".firstclaude", "crew.md")
        if unreadable(crew_file):
            print("cannot read %s: it is not UTF-8 (UTF-16?); save it as UTF-8" % crew_file)
            return 4
        names = crew_names(repo)
        if names is not None:
            print("| Crewmate | Fill | Age |")
            print("|---|---|---|")
            for name in names:
                print("| %s | %s | %s |" % ((name,) + fill_cells(name, args.max_age)))
            return 0
    names = global_crew_names()
    if names is None:
        if repo is not None and not args.all:
            print("no Crew table in %s" % os.path.join(repo, ".firstclaude", "crew.md"))
        else:
            print("no Crew table in %s" % global_crew_path())
        return 4
    print("| Crewmate | Fill | Age | Project | Task |")
    print("|---|---|---|---|---|")
    for name in names:
        held, unknown = holdings(name, [repo] if repo else []) if fc_text.is_name(name) else ([], [])
        project = ", ".join(h["project"] for h in held) or ("?" if unknown else "-")
        task = ", ".join("%s (%s)" % (h["task"], h["state"]) for h in held) or ("?" if unknown else "-")
        print("| %s | %s | %s | %s | %s |" % ((name,) + fill_cells(name, args.max_age) + (project, task)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
