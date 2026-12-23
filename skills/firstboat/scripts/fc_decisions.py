#!/usr/bin/env python3
"""fc_decisions.py - the decisions put to the user, in .firstclaude/decisions.md.

  python fc_decisions.py add   --repo <root> --question <one sentence> [--task <slug>]
                               [--state open|held] [--options <text>]
                               [--recommendation <text>] [--evidence <text>]
      a new row with the next id (D1, D2, ...; never reused), the time asked and
      state open (held: noted while the user is away, ahoy.md step 6; with an away
      record it is also one escalation of fb_afk_start.py, for the return). With
      --options, --recommendation or --evidence also the block "## D<n>" of
      ahoy.md step 5 at the end of the file. The same question while it is still
      open or held is refused: one decision is counted once.
  python fc_decisions.py state --repo <root> --id D<n> --to <state> [--answer <text>]
      a new state, in place. The moves:
        held     -> open (it was shown to the user)
        open     -> open with --answer (the user said "later": the note goes in Answer)
        open, held -> answered, declined, moot: --answer is required (the user's own
                      words; for moot the reason), and Closed gets the time
        answered, declined, moot: closed for good
  python fc_decisions.py list  --repo <root> [--all]
      the open and held rows (--all: every row), read only.
  python fc_decisions.py away on --note <the user's words> --repo <root>
      away mode (ahoy.md step 6): writes .firstclaude/away.md, one line, the time
      and the user's words unchanged. A second "on" while away replaces the words
      and keeps the first time (/afk).
  python fc_decisions.py away off --repo <root>
      the user is back (ahoy.md step 1.2): prints the time away began, which the
      recap starts from, then deletes away.md. Not away: changed false, exit 0.
  python fc_decisions.py away show --repo <root>
      whether away.md exists, with its time and words; read only.

--repo defaults to the current folder; every command takes --time
"YYYY-MM-DD HH:MM" (default: now, local) and prints one JSON line. The table is

  | Id | Asked | Task | Question | State | Answer | Closed |

under "# Decisions" (fc_init.py writes it). Rows are never deleted. Every line a
command does not change stays byte for byte, line endings included; the file is
replaced in one step.

Exit codes:
  0  done
  2  bad input: a | or a line break in a cell, a bad id or state, a --time that
     is not YYYY-MM-DD HH:MM on any command, no --answer
  3  refused: a move the list above does not allow, an id that is not there, the
     same question already open or held
  4  decisions.md is missing, cannot be read or written, or has no Decisions
     table; away.md or .firstclaude/ cannot be read or written
  6  another writer held decisions.md.lock for more than 2 s; nothing was written,
     run the call again. add and state hold that lock from their read to their
     rename (fc_text.py locked), so two at once get two ids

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

import fc_lease_lib  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3
EXIT_NO_FILE = 4
EXIT_LOCKED = 6

COLUMNS = ("id", "asked", "task", "question", "state", "answer", "closed")
STATES = ("open", "held", "answered", "declined", "moot")
CLOSED = ("answered", "declined", "moot")
ID_RE = re.compile(r"^D([1-9][0-9]{0,5})$")
LINE_BREAKS = ("\n", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")
TIME_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}$")


class DecisionError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def path_of(repo):
    return os.path.join(os.path.abspath(repo or "."), ".firstclaude", "decisions.md")


def cell(label, value):
    value = str(value or "")
    if any(mark in value for mark in LINE_BREAKS):
        raise DecisionError(EXIT_BAD_INPUT, "%s holds a line break; a table cell is one line: %r" % (label, value))
    value = " ".join(value.split())
    if "|" in value:
        raise DecisionError(EXIT_BAD_INPUT, "%s cannot hold a |, which would end the table cell" % label)
    return value


one_writer = fc_text.one_writer(path_of, lambda busy, text: DecisionError(EXIT_LOCKED if busy else EXIT_NO_FILE, text))


def load(path):
    """(lines, doc, rows, last): rows are dicts with their line index under "line"."""
    try:
        doc = fc_text.read(path)
    except FileNotFoundError:
        raise DecisionError(EXIT_NO_FILE, "no %s: set the repo up first with fc_init.py" % path)
    except fc_text.NotUtf8 as error:
        raise DecisionError(EXIT_NO_FILE, str(error))
    except OSError as error:
        raise DecisionError(EXIT_NO_FILE, "cannot read %s: %s" % (path, error))
    lines = list(doc.lines)
    rows = []
    inside = False
    header = None
    last = -1
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#"):
            if header is not None:
                break
            inside = stripped.lstrip("#").strip().lower() == "decisions"
            continue
        if not inside:
            continue
        if not stripped.startswith("|"):
            if header is not None and stripped:
                break
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            if tuple(header) != COLUMNS:
                raise DecisionError(EXIT_NO_FILE, "the Decisions table of %s has the columns %s, not those of ahoy.md step 5" % (path, " | ".join(cells)))
            last = index
            continue
        last = index
        if all(set(c) <= set("-: ") for c in cells):
            continue
        if len(cells) != len(COLUMNS):
            raise DecisionError(EXIT_NO_FILE, "a row of %s has %d cells, not %d: %s" % (path, len(cells), len(COLUMNS), stripped[:80]))
        row = dict(zip(COLUMNS, cells))  # type: dict
        row["line"] = index
        rows.append(row)
    if header is None:
        raise DecisionError(EXIT_NO_FILE, "%s has no table under a `# Decisions` heading" % path)
    return lines, doc, rows, last


def save(path, lines, doc):
    """Write lines back through fc_text.py: the lines not changed keep their bytes and endings."""
    try:
        fc_text.write(path, doc, lines)
    except OSError as error:
        raise DecisionError(EXIT_NO_FILE, "cannot write %s: %s" % (path, error))


def row_line(row):
    return "| " + " | ".join(row.get(c, "") for c in COLUMNS) + " |"


def shown(row):
    return {c: row.get(c, "") for c in COLUMNS}


def now_or(stamp):
    if stamp is None:
        return time.strftime("%Y-%m-%d %H:%M")
    if not fc_text.whole(TIME_RE, stamp):
        raise DecisionError(EXIT_BAD_INPUT, "--time is YYYY-MM-DD HH:MM, not %r" % stamp)
    return stamp


def next_id(lines, rows):
    highest = 0
    for row in rows:
        found = fc_text.whole(ID_RE, row["id"])
        if found:
            highest = max(highest, int(found.group(1)))
    for line in lines:
        found = re.match(r"^##\s+D([0-9]+)\s*$", line.strip())
        if found:
            highest = max(highest, int(found.group(1)))
    return "D%d" % (highest + 1)


@one_writer
def add(repo, question, task=None, state="open", options=None, recommendation=None, evidence=None, stamp=None):
    question = cell("--question", question)
    if not question:
        raise DecisionError(EXIT_BAD_INPUT, "--question is one sentence, not empty")
    task = cell("--task", task) or "-"
    if state not in ("open", "held"):
        raise DecisionError(EXIT_BAD_INPUT, "a new decision is open (asked) or held (noted while the user is away), not %r" % state)
    stamp = now_or(stamp)
    path = path_of(repo)
    lines, doc, rows, last = load(path)
    for row in rows:
        if row["question"].lower() == question.lower() and row["state"] in ("open", "held"):
            raise DecisionError(EXIT_REFUSED, "the same question is already %s as %s; one decision is counted once" % (row["state"], row["id"]))
    new = {"id": next_id(lines, rows), "asked": stamp, "task": task, "question": question, "state": state, "answer": "", "closed": ""}
    lines.insert(last + 1, row_line(new))
    block = []
    for label, text in (("Options", options), ("Recommendation", recommendation), ("Evidence", evidence)):
        text = " ".join(str(text or "").split())
        if text:
            block.append("%s: %s" % (label, text))
    if block:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", "## " + new["id"]] + block
    save(path, lines, doc)
    return {"command": "add", "file": path, "decision": new, "block": bool(block)}


@one_writer
def set_state(repo, ident, to, answer=None, stamp=None):
    if not fc_text.whole(ID_RE, ident or ""):
        raise DecisionError(EXIT_BAD_INPUT, "an id is D<number>, not %r" % ident)
    if to not in STATES:
        raise DecisionError(EXIT_BAD_INPUT, "a state is one of %s, not %r" % (", ".join(STATES), to))
    answer = cell("--answer", answer)
    stamp = now_or(stamp)
    path = path_of(repo)
    lines, doc, rows, _ = load(path)
    row = next((r for r in rows if r["id"] == ident), None)
    if row is None:
        raise DecisionError(EXIT_REFUSED, "no decision %s in %s" % (ident, path))
    old = row["state"]
    if old in CLOSED:
        raise DecisionError(EXIT_REFUSED, "%s is %s, closed for good" % (ident, old))
    if to in CLOSED:
        if not answer:
            raise DecisionError(EXIT_BAD_INPUT, "%s needs --answer: the user's own words%s" % (to, ", or the reason it no longer arises" if to == "moot" else ""))
        row.update({"state": to, "answer": answer, "closed": stamp})
    elif to == "open" and old == "held":
        row["state"] = "open"
        if answer:
            row["answer"] = answer
    elif to == "open" and old == "open":
        if not answer:
            raise DecisionError(EXIT_REFUSED, "%s is already open; a note such as 'later' goes in --answer" % ident)
        row["answer"] = answer
    else:
        raise DecisionError(EXIT_REFUSED, "%s cannot go from %s to %s" % (ident, old, to))
    lines[row["line"]] = row_line(row)
    save(path, lines, doc)
    return {"command": "state", "file": path, "decision": shown(row), "was": old}


def list_rows(repo, every=False):
    path = path_of(repo)
    _, _, rows, _ = load(path)
    picked = [shown(r) for r in rows if every or r["state"] in ("open", "held")]
    return {"command": "list", "file": path, "decisions": picked, "open": sum(1 for r in rows if r["state"] == "open"), "held": sum(1 for r in rows if r["state"] == "held")}


def away_path(repo):
    return os.path.join(os.path.abspath(repo or "."), ".firstclaude", "away.md")


def read_away(path):
    """(time, words) of away.md, or None when the user is not away."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise DecisionError(EXIT_NO_FILE, "cannot read %s: %s" % (path, error))
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if TIME_RE.match(first[:16]):
        return first[:16], first[16:].strip()
    return "", first


def silent_tasks(repo):
    """The tasks with an open or held decision while the user is away: nobody can go on with them, so no watcher tells of them until the
    return. Empty while the user is there, and when a file cannot be read."""
    try:
        import fb_afk_contract  # type: ignore[import-not-found]
        if read_away(away_path(repo)) is None and not fb_afk_contract.away_present():
            return set()
        return {row["task"] for row in load(path_of(repo))[2] if row["state"] in ("open", "held")} - {"-"}
    except (DecisionError, OSError):
        return set()


def away(repo, action, note=None, stamp=None):
    path = away_path(repo)
    if not os.path.isdir(os.path.dirname(path)):
        raise DecisionError(EXIT_NO_FILE, "no %s: set the repo up first with fc_init.py" % os.path.dirname(path))
    current = read_away(path)
    if action == "show":
        record = {"command": "away", "action": "show", "file": path, "away": current is not None}
        if current is not None:
            record.update({"since": current[0], "words": current[1]})
        return record
    if action == "off":
        if current is None:
            return {"command": "away", "action": "off", "file": path, "changed": False, "note": "the user was not away"}
        try:
            os.remove(path)
        except OSError as error:
            raise DecisionError(EXIT_NO_FILE, "cannot delete %s: %s" % (path, error))
        return {"command": "away", "action": "off", "file": path, "changed": True, "since": current[0], "words": current[1]}
    words = " ".join(str(note or "").split())
    if not words:
        raise DecisionError(EXIT_BAD_INPUT, "away on needs --note: the user's words, unchanged (an empty /afk: --note afk)")
    since = current[0] if current is not None and current[0] else now_or(stamp)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("%s %s\n" % (since, words))
        os.replace(tmp, path)
    except OSError as error:
        raise DecisionError(EXIT_NO_FILE, "cannot write %s: %s" % (path, error))
    return {"command": "away", "action": "on", "file": path, "changed": True, "since": since, "words": words, "again": current is not None}


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def build_parser():
    parser = argparse.ArgumentParser(description="firstclaude: the decisions put to the user, in .firstclaude/decisions.md.",
                                     epilog="The moves and the exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    part = sub.add_parser("add", help="a new decision")
    part.add_argument("--question", required=True)
    part.add_argument("--task", help="the task's slug, if it belongs to one")
    part.add_argument("--state", default="open", help="open (asked now) or held (the user is away)")
    part.add_argument("--options", help="Options line of the ## block: <A>, leads to ...; <B>, leads to ...")
    part.add_argument("--recommendation", help="Recommendation line of the ## block")
    part.add_argument("--evidence", help="Evidence line of the ## block: a report, a brief or a pull request URL")
    part = sub.add_parser("state", help="a new state for a decision")
    part.add_argument("--id", required=True)
    part.add_argument("--to", required=True)
    part.add_argument("--answer", help="the user's own words, the reason for moot, or a note such as 'later'")
    part = sub.add_parser("list", help="the open and held decisions")
    part.add_argument("--all", action="store_true", help="every row")
    part = sub.add_parser("away", help="away mode: on, off, show")
    part.add_argument("action", choices=("on", "off", "show"))
    part.add_argument("--note", help="away on: the user's words, unchanged")
    return parser, sub


def main(argv=None):
    parser, sub = build_parser()
    for part in sub.choices.values():
        part.add_argument("--repo", default=".", help="the repo root (default: the current folder)")
        part.add_argument("--time", help="YYYY-MM-DD HH:MM (default: now)")
    args = parser.parse_args(argv)
    refused = fc_lease_lib.refused_command("fc_decisions.py", args.command)
    if refused:
        return refused
    try:
        if args.time is not None:
            now_or(args.time)
        if args.command == "add":
            record = add(args.repo, args.question, args.task, args.state, args.options, args.recommendation, args.evidence, args.time)
            if args.state == "held":
                import fb_afk_start  # type: ignore[import-not-found]
                new = record["decision"]
                fb_afk_start.escalate_while_away("%s %s: needs-decision [%s]: %s" % (
                    os.path.basename(os.path.abspath(args.repo)), new["task"], new["id"], new["question"]))
            emit(record)
        elif args.command == "state":
            emit(set_state(args.repo, args.id, args.to, args.answer, args.time))
        elif args.command == "away":
            emit(away(args.repo, args.action, args.note, args.time))
        else:
            emit(list_rows(args.repo, args.all))
        return EXIT_OK
    except DecisionError as error:
        emit({"command": args.command, "error": error.message, "exit": error.code})
        return error.code


if __name__ == "__main__":
    sys.exit(main())
