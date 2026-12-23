#!/usr/bin/env python3
"""fc_task.py - change the Tasks, Backlog and History of a repo's crew.md in one call.

Firstboat used to edit these rows by hand; a chained edit that stopped half
way left a row in the wrong state. Every call here reads crew.md, checks the
change, and writes the whole file in one step (a temp file, then a rename), or
refuses and changes nothing.

  python fc_task.py add     --repo <root> --slug <slug> --kind ship|scout --crewmate <name>
                            [--worktree <path>] [--branch <branch>] [--from-backlog <item>]
      a new Tasks row in state sent, and the History line "sent to <crewmate>",
      with "; expected <n> min" when the task's brief has the header line
      "Expected minutes: <n>" (fc_brief.py new --expect-minutes).
      Worktree and Branch default to "-" (a scout). --from-backlog <item> (the
      Item text or its 1-based number) also takes that Backlog row out; it must
      wait on nothing.
  python fc_task.py state   --repo <root> --slug <slug> --to <state> [--note <text>]
                            [--kind ship] [--crewmate <name>] [--worktree <path>]
                            [--branch <branch>] [--pr <url>] [--sheet <abs path> ... --shows <text> | --no-sheet]
      a new State and its time, and the History line "<old> -> <new>" (plus
      "; <note>"). Only the moves the skill allows (below). At landed, dropped or
      taken back it says, under "pointers", which pointer files still name the
      task and the fc_pointer.py call that clears each; it clears nothing itself.
      --to reported for a ship needs --sheet (the before/after screenshot file,
      absolute, existing; repeatable) with --shows (the visible change the sheet
      shows), or --no-sheet (data, tests, docs or anything else the user does not
      see), else exit 2. A sheet without --shows is refused before it opens: a
      screenshot of an unchanged screen on the user's laptop reads as a broken
      change (2026-12-14). Each sheet is opened in the OS viewer (os.startfile,
      open, xdg-open); the line then carries "sheets": [paths] and a "note" to
      describe each panel to the user before any push question.
  python fc_task.py set     --repo <root> --slug <slug> [--crewmate ...] [--worktree ...]
                            [--branch ...] [--pr <url>] [--note <text>]
      other cells of the row, the state unchanged; with --note also a History line.
  python fc_task.py history --repo <root> --slug <slug> --line <text>
      one History line "- <time> <text>" under "## <slug>".
  python fc_task.py backlog-add  --repo <root> --item <text> --kind ship|scout --from <text>
                                 [--waits-on <text>]
      a Backlog row; Waits on defaults to "nothing".
  python fc_task.py backlog-wait --repo <root> --item <text or number> --waits-on <text>
      a new Waits on for that row ("nothing" once it can start).
  python fc_task.py backlog-take --repo <root> --item <text or number> --slug <slug>
                                 --crewmate <name> [--kind ...] [--worktree ...] [--branch ...]
      the same as add --from-backlog.
  python fc_task.py list    --repo <root>
      the tasks, the Backlog and the History headings, read only.

Every command takes --time "YYYY-MM-DD HH:MM" (default: now, local) and prints
one JSON line.

In a secondmate's home state and set also publish what they wrote on the parent channel
(reported, landed, dropped, a pull request); "parent" says it when that failed, and the
watcher tries again.

The moves (SKILL.md step 1.7, landing.md step 9):
  sent        -> working, orphaned, taken back, dropped
  working     -> reported, orphaned, taken back, dropped
  reported    -> landed (a ship), working (a ship), dropped,
                 sent (a scout promoted: --kind ship with --worktree and --branch)
  orphaned    -> sent, working, dropped
  taken back  -> sent, working, dropped
  landed, dropped: none; a scout is never landed.

The file is <repo>/.firstclaude/crew.md and must exist: its "First mate:" line
and its Crew table (in a repo of its own) are not this script's; it never
touches them. Missing "# Tasks", "# Backlog" or "# History" sections are added
in the shape of SKILL.md step 1.7, in that order. Every line it does not change
is written back byte for byte, with its own line ending (lines end at a
line feed only); a new line takes the
file's ending (CRLF when the file has one, else LF). A heading ends a table.

Exit codes:
  0  done
  2  bad input: bad slug, kind, state or time (a trailing line break included), a cell
     with | or a line break in it, an empty Crewmate, Worktree or Branch
  3  refused: a move the list above does not allow, a slug that is already there
     or is not, a Backlog item that is missing, ambiguous or still waits
  4  crew.md is missing, cannot be read or written, is not UTF-8 (UTF-16 included;
     a UTF-8 BOM is fine and kept), or a table in it is damaged
     (wrong columns, a row with another number of cells, a slug twice);
     nothing was changed
  6  another writer held crew.md.lock for more than 2 s; nothing was changed, run
     the call again. Every changing command holds that lock from its read to its
     rename (fc_text.py locked), so two at once both count; list takes none

Python 3, standard library only.
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_lease_lib  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

EXIT_OK = 0
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3
EXIT_FILE = 4
EXIT_LOCKED = 6

TASK_COLUMNS = ("Task", "Kind", "Crewmate", "Worktree", "Branch", "State", "Time", "PR")
BACKLOG_COLUMNS = ("Item", "Kind", "From", "Waits on")
STATES = ("sent", "working", "reported", "landed", "taken back", "orphaned", "dropped")
MOVES = {
    "sent": ("working", "orphaned", "taken back", "dropped"),
    "working": ("reported", "orphaned", "taken back", "dropped"),
    "reported": ("landed", "working", "dropped", "sent"),
    "orphaned": ("sent", "working", "dropped"),
    "taken back": ("sent", "working", "dropped"),
    "landed": (),
    "dropped": (),
}
POINTER_STATES = ("landed", "dropped", "taken back")
SAFE_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# ASCII digits only: \d also matches Arabic-Indic digits (fixes-review #9).
TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
# Every pattern check is a fullmatch: re.match with $ also passes a value ending in a
# line break, which then splits the row (review 2, findings 1 and 2).
SECTIONS = ("tasks", "backlog", "history")


class TaskError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def config_dir():
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    # Set but empty or blank counts as unset, as in fc_install.py's rule (3d05910).
    return value if value and value.strip() else os.path.join(os.path.expanduser("~"), ".claude")


def now(given):
    if given:
        if not fc_text.whole(TIME, given):
            raise TaskError(EXIT_BAD_INPUT, "--time must be YYYY-MM-DD HH:MM, got %r" % given)
        return given
    return time.strftime("%Y-%m-%d %H:%M")


def cell(label, value):
    if value is None:
        return None
    if "\n" in value or "\r" in value:
        raise TaskError(EXIT_BAD_INPUT, "%s cannot hold a line break" % label)
    value = " ".join(value.split())
    if "|" in value:
        raise TaskError(EXIT_BAD_INPUT, "%s cannot hold a | : %r" % (label, value))
    return value


def crew_cell(value):
    """--crewmate: a session name (fc_text.check_name), or None when not given."""
    if value is None:
        return None
    try:
        return fc_text.check_name(value)
    except fc_text.BadName as error:
        raise TaskError(EXIT_BAD_INPUT, "--crewmate: %s" % error)


def check_slug(slug):
    if not fc_text.whole(SAFE_SLUG, slug or ""):
        raise TaskError(EXIT_BAD_INPUT, "not a slug: %r (letters, digits, . _ -, at most 64)" % slug)
    return slug


def check_kind(kind):
    if kind not in ("ship", "scout"):
        raise TaskError(EXIT_BAD_INPUT, "kind must be ship or scout, got %r" % kind)
    return kind


# ------------------------------------------------------------------ the file


def crew_path(repo):
    return os.path.join(repo, ".firstclaude", "crew.md")


one_writer = fc_text.one_writer(crew_path, lambda busy, text: TaskError(EXIT_LOCKED if busy else EXIT_FILE, text))


class CrewFile(object):
    """crew.md as a list of [text, ending] pairs, so unchanged lines are written back as they were."""

    def __init__(self, repo):
        self.path = crew_path(repo)
        try:
            with open(self.path, "rb") as handle:
                raw = handle.read()
        except FileNotFoundError:
            raise TaskError(EXIT_FILE, "no %s: write its First mate: line first (SKILL.md step 1.7)" % self.path)
        except OSError as error:
            raise TaskError(EXIT_FILE, "cannot read %s: %s" % (self.path, error))
        # fc_text refuses UTF-16 and non-UTF-8; a UTF-8 BOM is no part of the first line
        # and is put back on write; lines end at \n only (review 2, findings 12, 15).
        try:
            text = fc_text.decode(raw, self.path)
        except fc_text.NotUtf8 as error:
            raise TaskError(EXIT_FILE, str(error))
        self.bom = raw.startswith(b"\xef\xbb\xbf")
        doc = fc_text.parse(text)
        self.lines = []
        for line, end in zip(doc.lines, doc.ends):
            self.lines.append([line, end])
        self.eol = "\r\n" if "\r\n" in text else "\n"

    # -- structure

    def heading(self, index):
        text = self.lines[index][0].strip()
        if text.startswith("# ") or text == "#":
            return text[1:].strip().lower()
        return None

    def section(self, name):
        """(heading index, end index) of '# <name>'; end is the next level-1 heading or the end."""
        start = None
        for index in range(len(self.lines)):
            title = self.heading(index)
            if title is None:
                continue
            if start is not None:
                return start, index
            if title == name:
                start = index
        if start is None:
            return None
        return start, len(self.lines)

    def table(self, name, columns):
        """(header index, last index, rows) of the first table in section <name>, or (None, None, []) for none.

        rows are (line index, cells). Refuses a damaged table."""
        span = self.section(name)
        if span is None:
            return None, None, []
        header = last = None
        rows = []
        for index in range(span[0] + 1, span[1]):
            text = self.lines[index][0].strip()
            if text.startswith("#"):
                break
            if not text.startswith("|"):
                if header is not None and text:
                    break
                if header is not None and not text:
                    break
                continue
            inner = text[1:]
            if inner.endswith("|"):
                inner = inner[:-1]
            cells = [c.strip() for c in inner.split("|")]
            if header is None:
                if [c.lower() for c in cells] != [c.lower() for c in columns]:
                    raise TaskError(EXIT_FILE, "the %s table has the columns %s, not %s" % (name.title(), cells, list(columns)))
                header = last = index
                continue
            last = index
            if all(set(c) <= set("-: ") for c in cells) and index == header + 1:
                continue
            if len(cells) != len(columns):
                raise TaskError(EXIT_FILE, "line %d of the %s table has %d cells, not %d" % (index + 1, name.title(), len(cells), len(columns)))
            rows.append((index, cells))
        return header, last, rows

    def new(self, text):
        return [text, self.eol]

    def ensure_section(self, name):
        """Add '# <name>' (with an empty table for tasks and backlog) when it is missing."""
        if self.section(name) is not None:
            return
        block = ["# " + name.title(), ""]
        if name == "tasks":
            block += ["| " + " | ".join(TASK_COLUMNS) + " |", "|" + "---|" * len(TASK_COLUMNS), ""]
        elif name == "backlog":
            block += ["| " + " | ".join(BACKLOG_COLUMNS) + " |", "|" + "---|" * len(BACKLOG_COLUMNS), ""]
        at = None
        for later in SECTIONS[SECTIONS.index(name) + 1:]:
            span = self.section(later)
            if span is not None:
                at = span[0]
                break
        if at is None:
            if self.lines and not self.lines[-1][1]:
                self.lines[-1][1] = self.eol
            if self.lines and self.lines[-1][0].strip():
                block = [""] + block
            if block[-1] == "":
                block = block[:-1]
            self.lines.extend(self.new(t) for t in block)
        else:
            if at > 0 and self.lines[at - 1][0].strip():
                block = [""] + block
            self.lines[at:at] = [self.new(t) for t in block]

    def need_section(self, name):
        span = self.section(name)
        if span is None:
            raise TaskError(EXIT_FILE, "no # %s section after adding it in %s" % (name.title(), self.path))
        return span

    def ensure_table(self, name, columns):
        """(last line index of the table, rows), adding the section and an empty table when missing."""
        self.ensure_section(name)
        header, last, rows = self.table(name, columns)
        if header is None or last is None:
            start = self.need_section(name)[0]
            lines = [self.new("| " + " | ".join(columns) + " |"), self.new("|" + "---|" * len(columns))]
            self.lines[start + 1:start + 1] = [self.new("")] + lines
            header, last, rows = self.table(name, columns)
        if last is None:
            raise TaskError(EXIT_FILE, "cannot find the %s table after adding it in %s" % (name.title(), self.path))
        return last, rows

    def row_text(self, cells):
        return "| " + " | ".join(cells) + " |"

    def save(self):
        for name in SECTIONS:
            self.ensure_section(name)
        data = ("\ufeff" if self.bom else "") + "".join(text + ending for text, ending in self.lines)
        tmp = "%s.%d.tmp" % (self.path, os.getpid())
        try:
            with open(tmp, "wb") as handle:
                handle.write(data.encode("utf-8"))
            os.replace(tmp, self.path)
        except OSError as error:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise TaskError(EXIT_FILE, "cannot write %s: %s" % (self.path, error))

    # -- tasks

    def tasks(self):
        header, last, rows = self.table("tasks", TASK_COLUMNS)
        seen = set()
        for _, cells in rows:
            if cells[0] in seen:
                raise TaskError(EXIT_FILE, "the Tasks table lists %s twice" % cells[0])
            seen.add(cells[0])
        return rows

    def find_task(self, slug):
        for index, cells in self.tasks():
            if cells[0] == slug:
                return index, cells
        raise TaskError(EXIT_REFUSED, "no task %s in %s" % (slug, self.path))

    def add_task(self, cells):
        self.tasks()
        last, rows = self.ensure_table("tasks", TASK_COLUMNS)
        for _, existing in rows:
            if existing[0] == cells[0]:
                raise TaskError(EXIT_REFUSED, "task %s is already in the Tasks table (state %s)" % (cells[0], existing[5]))
        self.lines.insert(last + 1, self.new(self.row_text(cells)))

    def put_task(self, index, cells):
        self.lines[index][0] = self.row_text(cells)

    # -- backlog

    def backlog(self):
        return self.table("backlog", BACKLOG_COLUMNS)[2]

    def find_item(self, item):
        rows = self.backlog()
        if item and fc_text.whole(r"[0-9]+", item):
            number = int(item)
            if 1 <= number <= len(rows):
                return rows[number - 1]
            raise TaskError(EXIT_REFUSED, "the Backlog has %d item(s), no number %d" % (len(rows), number))
        wanted = " ".join((item or "").split())
        found = [r for r in rows if r[1][0] == wanted]
        if not found:
            raise TaskError(EXIT_REFUSED, "no Backlog item %r" % wanted)
        if len(found) > 1:
            raise TaskError(EXIT_REFUSED, "the Backlog lists %r %d times; name it by number" % (wanted, len(found)))
        return found[0]

    # -- history

    def add_history(self, slug, line):
        self.ensure_section("history")
        start, end = self.need_section("history")
        sub = None
        for index in range(start + 1, end):
            if self.lines[index][0].strip() == "## " + slug:
                sub = index
                break
        if sub is not None:
            stop = end
            for index in range(sub + 1, end):
                if self.lines[index][0].strip().startswith("#"):
                    stop = index
                    break
            at = sub + 1
            for index in range(sub + 1, stop):
                if self.lines[index][0].strip():
                    at = index + 1
            self.terminate(at)
            self.lines.insert(at, self.new(line))
            return
        at = start + 1
        for index in range(start + 1, end):
            if self.lines[index][0].strip():
                at = index + 1
        self.terminate(at)
        block = ["", "## " + slug, line]
        if at < len(self.lines):
            block.append("")
        self.lines[at:at] = [self.new(t) for t in block]

    def terminate(self, at):
        """A line inserted at <at> needs the line before it to end in a line break."""
        if at > 0 and at - 1 < len(self.lines) and not self.lines[at - 1][1]:
            self.lines[at - 1][1] = self.eol


# ------------------------------------------------------------------ commands


def task_record(cells):
    return dict(zip([c.lower() for c in TASK_COLUMNS], cells))


def expected_minutes(repo, slug):
    """The header line `Expected minutes: <n>` of the task's brief, or None."""
    try:
        with open(os.path.join(repo, ".firstclaude", "briefs", slug + ".md"), "rb") as handle:
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith("## "):
            break
        found = re.match(r"Expected minutes: ([0-9]{1,4})(?![0-9])", line)
        if found:
            return int(found.group(1))
    return None


@one_writer
def add(repo, slug, kind, crewmate, worktree, branch, from_backlog, stamp, note=None):
    check_slug(slug)
    if kind is not None or from_backlog is None:
        check_kind(kind)
    crewmate = crew_cell(crewmate)
    if not crewmate:
        raise TaskError(EXIT_BAD_INPUT, "--crewmate is required")
    worktree = cell("--worktree", worktree) or "-"
    branch = cell("--branch", branch) or "-"
    crew = CrewFile(repo)
    taken = None
    if from_backlog is not None:
        index, item = crew.find_item(from_backlog)
        if item[3].strip().lower() not in ("nothing", "-", ""):
            raise TaskError(EXIT_REFUSED, "Backlog item %r still waits on %s" % (item[0], item[3]))
        taken = item
        if kind is None:
            kind = item[1]
            check_kind(kind)
        del crew.lines[index]
    cells = [slug, kind, crewmate, worktree, branch, "sent", stamp, ""]
    crew.add_task(cells)
    line = "- %s sent to %s" % (stamp, crewmate)
    expected = expected_minutes(repo, slug)
    if expected:
        line += "; expected %d min" % expected
    if taken is not None:
        line += "; from the Backlog: %s" % taken[0]
    if note:
        line += "; " + (cell("--note", note) or "")
    crew.add_history(slug, line)
    crew.save()
    record = {"command": "add", "file": crew.path, "task": task_record(cells), "history": line}
    if taken is not None:
        record["from_backlog"] = dict(zip([c.lower() for c in BACKLOG_COLUMNS], taken))
    return record


def pointers_for(repo, slug):
    """Pointer files that name this task, with the call that clears each."""
    found = []
    here = os.path.normcase(os.path.abspath(repo))
    for path in sorted(glob.glob(os.path.join(config_dir(), "firstclaude", "crew", "*.json"))):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("slug") != slug:
            continue
        if os.path.normcase(os.path.abspath(str(data.get("repo", "")))) != here:
            continue
        name = data.get("name") if fc_text.is_name(data.get("name")) else os.path.splitext(os.path.basename(path))[0]
        found.append({"name": name, "file": path,
                      "clear": 'python "%s" clear --name %s --slug %s --repo "%s"' % (os.path.join(HERE, "fc_pointer.py"), fc_text.name_arg(name), slug, repo)})
    return found


def change_cells(cells, crewmate, worktree, branch, pr):
    changed = {}
    for column, value in (("crewmate", crewmate), ("worktree", worktree), ("branch", branch), ("pr", pr)):
        value = crew_cell(value) if column == "crewmate" and value else cell("--" + column, value)
        if value is None:
            continue
        if not value and column != "pr":
            # A Crewmate, Worktree or Branch cell is never blanked (review 2, finding 11).
            raise TaskError(EXIT_BAD_INPUT, "--%s cannot be empty" % column)
        position = [c.lower() for c in TASK_COLUMNS].index(column)
        if cells[position] != value:
            cells[position] = value
            changed[column] = value
    return changed


SHEET_NOTE = "Describe each panel to the user before any push question."


def check_sheets(sheets, no_sheet, task_kind, shows=None):
    """The sheet paths a move to reported carries; a ship must give --sheet with --shows, or --no-sheet.
    A sheet opens on the user's screen, so it is only for a change the user sees and only showing that change."""
    if sheets and no_sheet:
        raise TaskError(EXIT_BAD_INPUT, "give --sheet or --no-sheet, not both")
    if shows is not None and not sheets:
        raise TaskError(EXIT_BAD_INPUT, "--shows goes with --sheet")
    if not sheets and not no_sheet and task_kind == "ship":
        raise TaskError(EXIT_BAD_INPUT, "a ship reports with --sheet <abs path of its before/after screenshots> --shows <the visible change> or --no-sheet when nothing the user sees changed")
    cell("--shows", shows)
    if sheets and not (shows or "").strip():
        raise TaskError(EXIT_BAD_INPUT, "a sheet opens on the user's screen only for a visible change: add --shows <the change it shows on screen>, or report with --no-sheet when the change is data, tests, docs or anything else the user does not see")
    for path in sheets:
        if not os.path.isabs(path) or not os.path.isfile(path):
            raise TaskError(EXIT_BAD_INPUT, "--sheet must be the absolute path of an existing file, got %r" % path)
    return list(sheets)


def open_sheet(path, opener):
    """Open one sheet in the viewer; an error text when that failed, else None."""
    try:
        if opener is not None:
            subprocess.run(opener + [path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=True)
        elif os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return str(error)
    return None


@one_writer
def change_state(repo, slug, to, note, kind, crewmate, worktree, branch, pr, stamp, sheets, no_sheet, shows):
    check_slug(slug)
    if to not in STATES:
        raise TaskError(EXIT_BAD_INPUT, "state must be one of %s, got %r" % (", ".join(STATES), to))
    crew = CrewFile(repo)
    index, cells = crew.find_task(slug)
    old = cells[5].strip().lower()
    task_kind = cells[1].strip().lower()
    if old not in MOVES:
        raise TaskError(EXIT_FILE, "task %s has an unknown state %r" % (slug, cells[5]))
    if to not in MOVES[old]:
        raise TaskError(EXIT_REFUSED, "%s cannot go from %s to %s (allowed: %s)" % (slug, old, to, ", ".join(MOVES[old]) or "none"))
    if kind is not None:
        check_kind(kind)
    if old == "reported" and to == "landed" and task_kind != "ship":
        raise TaskError(EXIT_REFUSED, "%s is a scout: a scout ends at reported and is never landed" % slug)
    if old == "reported" and to == "working" and task_kind != "ship":
        raise TaskError(EXIT_REFUSED, "%s is a scout: it goes back to work only promoted (--to sent --kind ship)" % slug)
    if old == "reported" and to == "sent":
        if task_kind != "scout" or kind != "ship" or not worktree or not branch:
            raise TaskError(EXIT_REFUSED, "reported -> sent is the promotion of a scout: give --kind ship, --worktree and --branch (landing.md step 9.4)")
    if kind is not None and kind != task_kind and not (old == "reported" and to == "sent"):
        raise TaskError(EXIT_REFUSED, "the kind changes only when a scout is promoted")
    if shows is not None and to != "reported":
        raise TaskError(EXIT_BAD_INPUT, "--shows goes with --to reported --sheet")
    paths = check_sheets(sheets, no_sheet, task_kind, shows) if to == "reported" else []
    changed = change_cells(cells, crewmate, worktree, branch, pr)
    if kind is not None and kind != task_kind:
        cells[1] = kind
        changed["kind"] = kind
    cells[5] = to
    cells[6] = stamp
    crew.put_task(index, cells)
    line = "- %s %s -> %s" % (stamp, old, to)
    if old == "reported" and to == "sent":
        line += "; promoted to ship"
    if note:
        line += "; " + (cell("--note", note) or "")
    if paths:
        line += "; sheet shows " + (cell("--shows", shows) or "")
    crew.add_history(slug, line)
    crew.save()
    record = {"command": "state", "file": crew.path, "task": task_record(cells), "from": old, "history": line, "changed": changed}
    if to in POINTER_STATES:
        record["pointers"] = pointers_for(repo, slug)
    if paths:
        record["sheets"] = paths
    return record


def state(repo, slug, to, note, kind, crewmate, worktree, branch, pr, stamp, sheets=(), no_sheet=False, opener=None, shows=None):
    record = change_state(repo, slug, to, note, kind, crewmate, worktree, branch, pr, stamp, sheets, no_sheet, shows)
    paths = record.get("sheets")
    if paths:
        # after the lock is gone: a viewer may take its time
        failed = {}
        for path in paths:
            problem = open_sheet(path, opener)
            if problem is not None:
                failed[path] = problem
        record["shows"] = (shows or "").strip()
        record["note"] = SHEET_NOTE
        if failed:
            record["open_failed"] = failed
    return record


@one_writer
def set_cells(repo, slug, crewmate, worktree, branch, pr, note, stamp):
    check_slug(slug)
    crew = CrewFile(repo)
    index, cells = crew.find_task(slug)
    changed = change_cells(cells, crewmate, worktree, branch, pr)
    if not changed and not note:
        raise TaskError(EXIT_BAD_INPUT, "nothing to change: give a cell that differs, or --note")
    crew.put_task(index, cells)
    line = None
    if note:
        line = "- %s %s" % (stamp, cell("--note", note) or "")
        crew.add_history(slug, line)
    crew.save()
    return {"command": "set", "file": crew.path, "task": task_record(cells), "changed": changed, "history": line}


@one_writer
def history(repo, slug, text, stamp):
    check_slug(slug)
    text = cell("--line", text)
    if not text:
        raise TaskError(EXIT_BAD_INPUT, "--line is empty")
    crew = CrewFile(repo)
    crew.tasks()
    line = "- %s %s" % (stamp, text)
    crew.add_history(slug, line)
    crew.save()
    return {"command": "history", "file": crew.path, "slug": slug, "history": line}


@one_writer
def backlog_add(repo, item, kind, source, waits_on):
    item = cell("--item", item)
    if not item or item.isdigit():
        raise TaskError(EXIT_BAD_INPUT, "--item must be words, not empty and not only a number")
    check_kind(kind)
    source = cell("--from", source) or "-"
    waits_on = cell("--waits-on", waits_on) or "nothing"
    crew = CrewFile(repo)
    crew.tasks()
    last, rows = crew.ensure_table("backlog", BACKLOG_COLUMNS)
    if any(r[1][0] == item for r in rows):
        raise TaskError(EXIT_REFUSED, "the Backlog already lists %r" % item)
    cells = [item, kind, source, waits_on]
    crew.lines.insert(last + 1, crew.new(crew.row_text(cells)))
    crew.save()
    return {"command": "backlog-add", "file": crew.path, "item": dict(zip([c.lower() for c in BACKLOG_COLUMNS], cells))}


@one_writer
def backlog_wait(repo, item, waits_on):
    waits_on = cell("--waits-on", waits_on)
    if not waits_on:
        raise TaskError(EXIT_BAD_INPUT, "--waits-on is empty; nothing means it can start")
    crew = CrewFile(repo)
    crew.tasks()
    index, cells = crew.find_item(item)
    cells[3] = waits_on
    crew.lines[index][0] = crew.row_text(cells)
    crew.save()
    return {"command": "backlog-wait", "file": crew.path, "item": dict(zip([c.lower() for c in BACKLOG_COLUMNS], cells))}


def list_all(repo):
    crew = CrewFile(repo)
    tasks = [task_record(cells) for _, cells in crew.tasks()]
    backlog = [dict(zip([c.lower() for c in BACKLOG_COLUMNS], cells)) for _, cells in crew.backlog()]
    slugs = []
    span = crew.section("history")
    if span is not None:
        for index in range(span[0] + 1, span[1]):
            text = crew.lines[index][0].strip()
            if text.startswith("## "):
                slugs.append(text[3:].strip())
    return {"command": "list", "file": crew.path, "tasks": tasks, "backlog": backlog, "history": slugs}


def parse_opener(text):
    if text is None:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    if not (isinstance(value, list) and value and all(isinstance(a, str) for a in value)):
        raise TaskError(EXIT_BAD_INPUT, "--opener must be a JSON list of strings")
    return value


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def told_parent(repo, record):
    """In a secondmate's home an outcome this call wrote (reported, landed, dropped, a pull request) goes to the parent channel
    here and now (fc_inactive_reconcile.py); "parent" is there only when it did not arrive."""
    import fc_inactive_reconcile  # it reads this file's tables, so not at the top
    why = fc_inactive_reconcile.published(repo, record["task"]["task"])
    return dict(record, parent=why) if why else record


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: change the Tasks, Backlog and History of a repo's crew.md in one call.",
                                     epilog="The moves, the file's shape and the exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(part):
        part.add_argument("--repo", required=True, help="the repo root that holds .firstclaude/crew.md")
        part.add_argument("--time", help='"YYYY-MM-DD HH:MM" (default: now, local)')

    def cells(part):
        part.add_argument("--crewmate")
        part.add_argument("--worktree")
        part.add_argument("--branch")

    part = sub.add_parser("add", help="a new task in state sent")
    common(part)
    part.add_argument("--slug", required=True)
    part.add_argument("--kind", required=True, help="ship or scout")
    cells(part)
    part.add_argument("--from-backlog", metavar="ITEM", help="take this Backlog item (its text or number)")
    part.add_argument("--note", help="added to the History line")

    part = sub.add_parser("state", help="a new state, its time and its History line")
    common(part)
    part.add_argument("--slug", required=True)
    part.add_argument("--to", required=True, help=", ".join(STATES))
    part.add_argument("--note", help="added to the History line")
    part.add_argument("--kind", help="ship, only to promote a scout")
    cells(part)
    part.add_argument("--pr", help="the pull request URL")
    part.add_argument("--sheet", action="append", default=[], help="to reported: the absolute path of a before/after sheet; repeatable")
    part.add_argument("--shows", help="with --sheet: the visible change the sheet shows; a sheet without it is refused")
    part.add_argument("--no-sheet", action="store_true", help="to reported: nothing the user sees changed (data, tests, docs)")
    part.add_argument("--opener", help=argparse.SUPPRESS)

    part = sub.add_parser("set", help="other cells of a task, the state unchanged")
    common(part)
    part.add_argument("--slug", required=True)
    cells(part)
    part.add_argument("--pr", help="the pull request URL")
    part.add_argument("--note", help="also a History line")

    part = sub.add_parser("history", help="one History line")
    common(part)
    part.add_argument("--slug", required=True)
    part.add_argument("--line", required=True)

    part = sub.add_parser("backlog-add", help="a Backlog row")
    common(part)
    part.add_argument("--item", required=True)
    part.add_argument("--kind", required=True, help="ship or scout")
    part.add_argument("--from", dest="source", required=True, help="the order, a remark, a report, a finding")
    part.add_argument("--waits-on", help='default "nothing"')

    part = sub.add_parser("backlog-wait", help="a new Waits on for a Backlog row")
    common(part)
    part.add_argument("--item", required=True, help="its text or number")
    part.add_argument("--waits-on", required=True)

    part = sub.add_parser("backlog-take", help="a Backlog row becomes a task in state sent")
    common(part)
    part.add_argument("--item", required=True, help="its text or number")
    part.add_argument("--slug", required=True)
    part.add_argument("--kind", help="default: the item's kind")
    cells(part)
    part.add_argument("--note", help="added to the History line")

    part = sub.add_parser("list", help="the tasks, the Backlog and the History headings")
    part.add_argument("--repo", required=True)

    args = parser.parse_args(argv)
    refused = fc_lease_lib.refused_command("fc_task.py", args.command)
    if refused:
        return refused
    try:
        repo = os.path.abspath(args.repo)
        if not os.path.isdir(repo):
            raise TaskError(EXIT_BAD_INPUT, "no such repo folder: %s" % args.repo)
        stamp = now(getattr(args, "time", None))
        if args.command == "add":
            emit(add(repo, args.slug, args.kind, args.crewmate, args.worktree, args.branch, args.from_backlog, stamp, args.note))
        elif args.command == "state":
            emit(told_parent(repo, state(repo, args.slug, args.to, args.note, args.kind, args.crewmate, args.worktree, args.branch, args.pr, stamp, args.sheet, args.no_sheet, parse_opener(args.opener), args.shows)))
        elif args.command == "set":
            emit(told_parent(repo, set_cells(repo, args.slug, args.crewmate, args.worktree, args.branch, args.pr, args.note, stamp)))
        elif args.command == "history":
            emit(history(repo, args.slug, args.line, stamp))
        elif args.command == "backlog-add":
            emit(backlog_add(repo, args.item, args.kind, args.source, args.waits_on))
        elif args.command == "backlog-wait":
            emit(backlog_wait(repo, args.item, args.waits_on))
        elif args.command == "backlog-take":
            emit(add(repo, args.slug, args.kind, args.crewmate, args.worktree, args.branch, args.item, stamp, args.note))
        else:
            emit(list_all(repo))
        return EXIT_OK
    except TaskError as error:
        emit({"command": args.command, "error": error.message, "exit": error.code})
        return error.code


if __name__ == "__main__":
    sys.exit(main())
