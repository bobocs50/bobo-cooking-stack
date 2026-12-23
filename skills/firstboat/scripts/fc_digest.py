#!/usr/bin/env python3
"""fc_digest.py - the start-up digest a firstboat session begins from.

Run by Claude Code's SessionStart hook (startup, resume, clear, compact, fork). Reads the
hook's JSON on stdin and looks for .firstclaude/crew.md in the session's cwd or a
folder above it. When none is there (a firstboat session that lives in its own folder), it
reads the project registry instead and prints one part per registered project whose
firstboat this session is (fc_projects.py); a registered folder that is gone is
named as missing. If this session is the firstboat named on crew.md's "First mate:"
line, it prints a short digest; Claude Code adds a SessionStart hook's plain stdout
to the session's context. The digest holds: the line to read SKILL.md again after a
compaction (Claude Code keeps only the start of a long skill), open tasks with state and age, the
scouts that reported (their end state) as one line, the
Backlog count, open or held decisions, away mode, whether a watcher lives, and the
crewmates whose recorded fill is at or above fresh-at or fresh-hard. Before that the
session takes the home's session lock (fc_session_lock.py); refused, the
diagnostic and what a read-only session may do stand below the line about SKILL.md.

The crew is the repo's own Crew table, or, when its crew.md holds none, the one crew
across all projects in <config dir>/firstclaude/crew.md (fc_fill.py).

A session that is not firstboat and not a crewmate either (its name is not in
the Crew table) gets one line instead: the crew's firstboat and how to take over.
A forked session (source "fork") that carries firstboat's name gets the
digest like a resumed one, plus one line saying it is a fork; any other forked
session gets nothing, not even the take-over line, because a fork of a crewmate
or of a bystander did not come to take the crew over.
A crewmate, a repo without .firstclaude/crew.md, or any error: prints nothing,
exit 0. It never blocks a session.

When this copy of the skill was installed by fc_install.py, the digest's first line
ends with "Skill version <hash> of <date>."; a working copy has no version and says
nothing.

The session's name is the one the status line and fc_watch_guard use: the "name"
of the <config dir>/sessions/*.json file whose "sessionId" equals the input's
"session_id" (an undocumented location), else the input's "session_name", else its
"session_title". An automatic title never hides the recorded name.

The "First mate:" line counts only in the Crew part of crew.md: under "# Crew", or,
without that heading, above the first heading or table (as fc_init.py writes it). A
cell is split at unescaped pipes ("\\|" is a pipe inside it), loses the backticks
around it, and prints a line separator (U+2028, a form feed, a carriage return) as a
space. Python 3, standard library only.
"""

import datetime
import glob
import json
import os
import re
import sys

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_text  # type: ignore[import-not-found]  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = (None, "startup", "resume", "clear", "compact", "fork")
FORK_LINE = "This session is a fork of another one: if that one is still open, only one of the two can be firstboat."
CLOSED = ("landed", "dropped")
# ASCII digits only: Python's strptime, int and float also take Arabic-Indic and other
# Unicode digits (fixes-review #9).
SCOUTS_NAMED = 10
STAMP_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
# Characters some viewers break a line at: printed as a space so a cell stays one line.
SEPARATORS = "\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"
CONFIG_DEFAULTS = {"fresh-at": 60, "fresh-hard": 85}


def config_dir():
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    # Set but empty or blank counts as unset, as in fc_install.py's rule (3d05910).
    return value if value and value.strip() else os.path.join(os.path.expanduser("~"), ".claude")


def read_text(path):
    """The file's text (a UTF-8 BOM taken off), or None when it is missing or unreadable."""
    try:
        with open(path, "rb") as handle:
            return fc_text.decode(handle.read(), path)
    except (OSError, fc_text.NotUtf8):
        return None


def lines_of(text):
    """The lines of text, split on \\n only: str.splitlines also splits at U+2028, U+0085
    or a form feed inside a cell and tears a table row in two (review 2)."""
    return list(fc_text.parse(text).lines)


def recorded_name(session_id):
    """The name in <config dir>/sessions/*.json for this session id, or None."""
    if not isinstance(session_id, str) or not session_id:
        return None
    for path in sorted(glob.glob(os.path.join(config_dir(), "sessions", "*.json"))):
        try:
            with open(path, encoding="utf-8-sig") as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("sessionId") == session_id and isinstance(record.get("name"), str):
            return record["name"].strip() or None
    return None


def name_candidates(event):
    """The session's possible names, best first: the recorded name, session_name, session_title."""
    found = []
    for value in (recorded_name(event.get("session_id")), event.get("session_name"), event.get("session_title")):
        if isinstance(value, str) and value.strip() and value.strip() not in found:
            found.append(value.strip())
    return found


def session_name(event):
    names = name_candidates(event)
    return names[0] if names else None


def flat(text):
    """text on one line: every line separator becomes a space."""
    out = []
    for char in str(text):
        out.append(" " if char in SEPARATORS or char == "\n" else char)
    return "".join(out)


def scout_done(row):
    """A scout at reported: that is its end state (landing.md step 9), so it is no open task."""
    return row.get("kind", "").strip().lower() == "scout" and row.get("state", "").strip().lower() == "reported"


def split_cells(line):
    """The cells of a table row: split at pipes that are not escaped, "\\|" kept as a
    pipe, each cell stripped of spaces and of the backticks around it, on one line."""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells = []
    current = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body) and body[index + 1] == "|":
            current.append("|")
            index += 2
            continue
        if char == "|":
            cells.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    cells.append("".join(current))
    clean = []
    for cell in cells:
        clean.append(flat(cell).strip().strip("`").strip())
    return clean


def crew_part(lines):
    """The lines of the Crew part: under a "# Crew" heading up to the next heading, or,
    without one, the lines above the first heading or table (fc_init.py's rule)."""
    heading = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") and stripped.lstrip("#").strip().lower() == "crew":
            heading = index
            break
    part = []
    for line in lines[(heading + 1) if heading is not None else 0:]:
        stripped = line.strip()
        if stripped.startswith("#") or (heading is None and stripped.startswith("|")):
            break
        part.append(line)
    return part


def find_repo(start):
    if not isinstance(start, str) or not start:
        return None
    folder = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(folder, ".firstclaude", "crew.md")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def table(lines, heading):
    """Rows (dicts by lower-case header) of the first table under '# <heading>'.
    A later heading ends the table; it never erases rows already read."""
    rows = []
    inside = False
    header = None
    done = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if header is not None:
                done = True
            inside = not done and stripped.lstrip("#").strip().lower() == heading
            continue
        if not inside or not stripped.startswith("|"):
            continue
        cells = split_cells(stripped)
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        rows.append(dict(zip(header, cells)))
    return rows


def config_values(fc_dir):
    values = dict(CONFIG_DEFAULTS)
    text = read_text(os.path.join(fc_dir, "config.md")) or ""
    for line in lines_of(text):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].lower() in values and fc_text.whole(r"[0-9]+", cells[1]):
            values[cells[0].lower()] = int(cells[1])
    return values


def age(cell, now):
    if not isinstance(cell, str) or not fc_text.whole(STAMP_RE, cell.strip()[:16]):
        return "age unknown"
    try:
        when = datetime.datetime.strptime(cell.strip()[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return "age unknown"
    minutes = max(0, int((now - when).total_seconds() // 60))
    if minutes < 120:
        return "%d min" % minutes
    if minutes < 48 * 60:
        return "%d h" % (minutes // 60)
    return "%d days" % (minutes // 1440)


def watcher_state(fc_dir):
    if not os.path.exists(os.path.join(fc_dir, "watch.lock")):
        return "no watcher running"
    try:
        sys.path.insert(0, HERE)
        import fc_watch  # type: ignore[import-not-found]

        return "watcher running" if fc_watch.lock_holder(os.path.join(fc_dir, "watch.lock")) else "watcher not running (stale lock)"
    except Exception:
        return "watcher state unknown"


def fills(names, values):
    """(name, percent) for crewmates with a fresh fill at or above fresh-at."""
    try:
        sys.path.insert(0, HERE)
        import fc_fill  # type: ignore[import-not-found]
    except Exception:
        return []
    found = []
    for name in names:
        try:
            used, _, reason = fc_fill.read_fill(name, 30)
        except Exception:
            continue
        if reason is None and used is not None and used >= values["fresh-at"]:
            found.append((name, int(round(used))))
    return found


def version_note():
    """ ' Skill version <hash> of <date>.' for an installed copy (fc_install.py), else ''."""
    try:
        sys.path.insert(0, HERE)
        import fc_install  # type: ignore[import-not-found]

        version = fc_install.read_version()
        return " Skill version %s." % fc_install.version_text(version) if version else ""
    except Exception:
        return ""


def global_crew():
    """Names in the one Crew table across all projects (fc_fill.py); [] when there is none."""
    try:
        sys.path.insert(0, HERE)
        import fc_fill  # type: ignore[import-not-found]

        return fc_fill.global_crew_names() or []
    except Exception:
        return []


def reread_line():
    """Claude Code keeps only the first part of a long skill when it compacts a session."""
    return ("After a compaction only the first part of the skill is left in your context: read %s and %s again, the whole files, before you act."
            % (os.path.join(os.path.dirname(HERE), "SKILL.md"), os.path.join(os.path.dirname(HERE), "laptop.md")))


def crew_of(lines):
    """The crewmates of a repo: its own Crew table, else the one crew across all projects."""
    own = [r.get("crewmate") for r in table(lines, "crew") if r.get("crewmate")]
    return own or global_crew()


def fill_lines(names, values):
    out = []
    for name, used in fills(names, values):
        level = "fresh-hard" if used >= values["fresh-hard"] else "fresh-at"
        out.append("%s is %d%% full (at or above %s)." % (name, used, level))
    return out


def digest(repo, me, lines, now, with_fills=True):
    fc_dir = os.path.join(repo, ".firstclaude")
    values = config_values(fc_dir)
    out = ["firstclaude digest: you are firstboat %s of the crew in %s (laptop.md step 8 reads the rest).%s" % (me, repo, version_note() if with_fills else "")]
    if with_fills:
        out.append(reread_line())

    tasks = [r for r in table(lines, "tasks") if r.get("task") and r.get("state", "").lower() not in CLOSED]
    scouts = [row["task"] for row in tasks if scout_done(row)]
    tasks = [row for row in tasks if not scout_done(row)]
    if tasks:
        out.append("Open tasks:")
        for row in tasks:
            out.append("- %s (%s, %s): %s for %s" % (row.get("task"), row.get("kind", "?"), row.get("crewmate") or "no crewmate",
                                                       row.get("state", "?"), age(row.get("time", ""), now)))
    else:
        out.append("Open tasks: none.")
    if scouts:
        # the newest rows stand last in the table
        more = "the last %d: " % SCOUTS_NAMED if len(scouts) > SCOUTS_NAMED else ""
        out.append("Scouts reported: %d (%s%s)" % (len(scouts), more, ", ".join(scouts[-SCOUTS_NAMED:])))

    backlog = [r for r in table(lines, "backlog") if r.get("item")]
    ready = [r for r in backlog if r.get("waits on", "").strip().lower() in ("nothing", "-", "")]
    out.append("Backlog: %d items, %d ready." % (len(backlog), len(ready)))

    decisions = []
    text = read_text(os.path.join(fc_dir, "decisions.md"))
    if text:
        for row in table(lines_of(text), "decisions"):
            if row.get("state", "").lower() in ("open", "held"):
                decisions.append("- %s (%s): %s" % (row.get("id", "?"), row.get("state").lower(), row.get("question", "")))
    out.append("Decisions open or held: %s" % ("none." if not decisions else str(len(decisions)) + "."))
    out.extend(decisions)

    away = read_text(os.path.join(fc_dir, "away.md"))
    if away is not None:
        first = next((l.strip() for l in lines_of(away) if l.strip()), "")
        out.append("Away mode is on (away.md: %s); the user's next real message ends it." % first[:80])

    out.append(watcher_state(fc_dir).capitalize() + ".")

    if with_fills:
        out.extend(fill_lines(crew_of(lines), values))
    return "\n".join(out)


def first_mate_of(lines):
    """The name on the "First mate:" line of the Crew part, or None."""
    for line in crew_part(lines):
        if line.strip().lower().startswith("first mate:"):
            return fc_text.first_mate_name(line)
    return None


def lock_lines():
    """The session starts: this firstboat takes the home's session lock (fc_session_lock.py). [] when it has it, else the exact
    diagnostic and what a session without the lock may do."""
    try:
        import fb_common  # type: ignore[import-not-found]
        import fc_session_lock  # type: ignore[import-not-found]

        done, text = fc_session_lock.fm_lock_acquire(fb_common.home())
    except Exception as error:
        done, text = False, "error: cannot verify session lock ownership (%s); operate read-only until resolved" % flat(error)
    if done:
        return []
    return ["Session lock: %s" % text,
            "Tell the user this line as it is. Until it is resolved this session is read-only: the board, /firstboat help and /firstboat cost "
            "work; start, send, change, land and delete nothing (laptop.md step 8)."]


def registry_message(event, now=None):
    """The digest of a firstboat session that sits outside every repo: one part per project of
    the registry (fc_projects.py) whose crew.md names this session as its firstboat.
    A session that is no project's firstboat gets nothing."""
    me = session_name(event)
    if not me:
        return None
    try:
        sys.path.insert(0, HERE)
        import fc_projects  # type: ignore[import-not-found]

        projects = fc_projects.read_projects()
    except Exception:
        return None
    parts = []
    idle = []
    missing = []
    unreadable = []
    crew = []
    values = dict(CONFIG_DEFAULTS)
    for project in projects:
        if not os.path.isdir(project["path"]):
            missing.append(project["name"])
            continue
        crew_file = os.path.join(project["path"], ".firstclaude", "crew.md")
        text = read_text(crew_file)
        if text is None and os.path.isfile(crew_file):
            # There but unreadable (not UTF-8): its tasks are unknown, never none (review 2, #27).
            unreadable.append(project["name"])
            continue
        if not text:
            idle.append(project["name"])
            continue
        lines = lines_of(text)
        if first_mate_of(lines) != me:
            continue
        parts.append((project["name"], digest(os.path.normpath(project["path"]), me, lines, now or datetime.datetime.now(), with_fills=False)))
        crew += [name for name in crew_of(lines) if name not in crew]
        theirs = config_values(os.path.join(project["path"], ".firstclaude"))
        values = {key: min(values[key], theirs[key]) for key in values}
    if not parts:
        return None
    out = ["firstclaude: you are firstboat %s for %d registered project(s): %s. Name the project in every message to the user and pass --repo on every script call.%s"
           % (me, len(parts), ", ".join(name for name, _ in parts), version_note()), reread_line()] + lock_lines()
    for name, text in parts:
        out.append("")
        out.append("Project %s" % name)
        out.append(text)
    full = fill_lines(crew, values)
    if full:
        out.append("")
        out.extend(full)
    if idle:
        out.append("")
        out.append("Registered without a crew yet: %s." % ", ".join(idle))
    if missing:
        out.append("")
        out.append("Registered but missing (the folder is gone): %s." % ", ".join(missing))
    if unreadable:
        out.append("")
        out.append("Cannot read the crew.md of: %s (not UTF-8?); its tasks are unknown, fix the file." % ", ".join(unreadable))
    if event.get("source") == "fork":
        out.insert(1, FORK_LINE)
    return "\n".join(out)


def message(event, now=None):
    if event.get("source") not in SOURCES:
        return None
    repo = find_repo(event.get("cwd"))
    if not repo:
        return registry_message(event, now)
    text = read_text(os.path.join(repo, ".firstclaude", "crew.md"))
    if not text:
        return None
    lines = lines_of(text)
    first_mate = first_mate_of(lines)
    if not first_mate:
        return None
    me = session_name(event)
    if me and me == first_mate:
        parts = lines_of(digest(repo, me, lines, now or datetime.datetime.now()))
        parts[2:2] = lock_lines()   # below the line to read SKILL.md again
        if event.get("source") == "fork":
            parts.insert(1, FORK_LINE)
        return "\n".join(parts)
    if event.get("source") == "fork":
        return None
    crew = crew_of(lines)
    crew += [r.get("crewmate") for r in table(lines, "tasks")]
    if me and me in crew:
        return None
    if me and fc_text.is_name(me) and os.path.isfile(os.path.join(config_dir(), "firstclaude", "crew", fc_text.name_stem(me) + ".json")):
        return None
    return ("firstclaude: this repo has a crew whose firstboat is %s. If you are taking over as its firstboat, "
            "type /firstboat ahoy; laptop.md step 8 then re-announces you to the crew." % first_mate)


def main():
    # Bytes in, bytes out: a hook's pipes use the console code page (cp1252 here), so a
    # character outside it made the write fail and the hook went silent (review 2, #6).
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
        event = json.loads(raw) if raw.strip() else {}
        if isinstance(event, dict):
            text = message(event)
            if text:
                sys.stdout.buffer.write((text + "\n").encode("utf-8"))
                sys.stdout.flush()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
