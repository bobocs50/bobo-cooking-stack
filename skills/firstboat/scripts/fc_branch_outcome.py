#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fc_branch_outcome.py - the durable outcome store of the supervision host's session (firstmate: bin/fm-branch-outcome.sh).

CONTRACT (this file is the one owner of the store's format).
  - Store: <state>/branch-outcomes.jsonl, append-only, one JSON object a line: {"seq", "epoch", "task", "wake", "verdict":
    "routine"|"captain", "summary", "silent"}. A silent row is always routine. Every read and append checks the whole log as a
    sequence without a gap; a malformed, doubled or reordered row fails closed. No command rewrites or deletes a line.
  - Cursor: <state>/.branch-outcomes-cursor holds the highest seq the captain's drain (fb_wake.py) has shown. Rows above it
    are unread. A cursor beyond the end of the store fails closed.
  - Processed marker: <state>/.branch-outcomes-processed holds the highest seq whose captain rows the captain has acknowledged
    as handled. Shown is not handled: a captain row between the two marks is shown again at every drain. It moves only through
    mark-processed, which must name a captain row that is not yet processed, at or below the cursor.
  - The store is written before anybody is told, and every change runs under its lock.

Usage (where: --dir <folder>, --boats or --repo <root>, as in fb_wake.py):
  fc_branch_outcome.py append --task <id> --verdict routine|captain --summary <text> [--wake <text>] [--silent true|false]
  fc_branch_outcome.py unread                       every row above the cursor
  fc_branch_outcome.py mark-read --through <seq>    move the cursor, never backwards
  fc_branch_outcome.py unprocessed                  captain rows shown and not handled, at most 32, each with "recordedAgo"
  fc_branch_outcome.py mark-processed --through <seq>
  fc_branch_outcome.py present                      unread rows and unprocessed captain rows, each with "unread"; moves nothing
  fc_branch_outcome.py processed-init               check the two marks, change nothing
  fc_branch_outcome.py list [--recent <n>]          the last n rows (20)
  fc_branch_outcome.py lookup --seqs <n,...>        these rows in the order of the store, only when each one exists
  fc_branch_outcome.py startup-replay               the leading routine rows not yet read, silent ones skipped; marks them read
Rows are printed as JSON lines. Exit codes: 0 done, 1 refused or failed (nothing was changed), 2 a usage error.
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
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_lease_lib  # noqa: E402

STORE = "branch-outcomes.jsonl"
CURSOR = ".branch-outcomes-cursor"
PROCESSED = ".branch-outcomes-processed"
MAX_SAFE_SEQ = 9007199254740991
KEYS = {"seq", "epoch", "task", "wake", "verdict", "summary", "silent"}
VALID_ID = re.compile(r"[A-Za-z0-9._-]+")
UNPROCESSED_ROWS = 32
SUMMARY_SHOWN = 1024
ROUTINE_SHOWN = 10
LOCK_TRIES = 60


class StoreError(fb_common.FirstboatError):
    def __init__(self, message, code=1):
        super().__init__(code, message)


class Locked(fb_wake.Locked):
    """The store's lock; it waits longer than the queue's, because an outcome that is not stored is lost."""

    def __init__(self, state):
        super().__init__(state, STORE)

    def __enter__(self):
        for left in range(LOCK_TRIES, -1, -1):
            try:
                return super().__enter__()
            except fb_common.FirstboatError:
                if not left:
                    raise


def whole(value, least=0):
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= MAX_SAFE_SEQ


def valid(row):
    return (isinstance(row, dict) and set(row) == KEYS and whole(row["seq"], 1) and whole(row["epoch"]) and isinstance(row["silent"], bool)
            and all(isinstance(row[key], str) for key in ("task", "wake", "summary"))
            and (row["verdict"] == "routine" or (row["verdict"] == "captain" and not row["silent"])))


def read_store(state, what):
    """Every row, or StoreError "refusing <what> because ..."."""
    try:
        with open(os.path.join(state, STORE), "rb") as handle:
            text = handle.read().decode("utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):
        text = "x"
    try:
        if text and not text.endswith("\n"):
            raise ValueError
        rows = [json.loads(line) for line in text.split("\n")[:-1]]
        if any(not valid(row) or row["seq"] != at for at, row in enumerate(rows, 1)):
            raise ValueError
    except ValueError:
        raise StoreError("refusing %s because the outcome store is malformed or non-sequential" % what)
    return rows


def read_mark(state, name, label):
    try:
        text = fb_common.read_text(os.path.join(state, name)).rstrip("\n")
    except FileNotFoundError:
        return 0
    except (OSError, UnicodeDecodeError):
        raise StoreError("refusing operation because the %s is unreadable" % label)
    if not re.fullmatch(r"0|[1-9][0-9]*", text):
        raise StoreError("refusing operation because the %s is malformed" % label)
    if int(text) > MAX_SAFE_SEQ:
        raise StoreError("refusing operation because the %s is out of range" % label)
    return int(text)


def marks(state, rows, what):
    """(cursor, processed), checked against the store and each other."""
    cursor, processed = read_mark(state, CURSOR, "outcome cursor"), read_mark(state, PROCESSED, "processed marker")
    if cursor > len(rows):
        raise StoreError("refusing %s because the outcome cursor is ahead of the store" % what)
    if processed > cursor:
        raise StoreError("refusing %s because the processed marker is ahead of the read cursor" % what)
    return cursor, processed


def write_mark(state, name, seq):
    fb_common.write_text(os.path.join(state, name), "%d\n" % seq)


def recorded_ago(row, now=None):
    """How long ago the row was written: whole minutes under an hour, hours under two days, else days."""
    seconds = max(0, int((time.time() if now is None else now) - row["epoch"]))
    return "%dm" % (seconds // 60) if seconds < 3600 else "%dh" % (seconds // 3600) if seconds < 172800 else "%dd" % (seconds // 86400)


def clean(text):
    """One stored text: the secret filter has seen it and no control character but tab and line break is left."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", fb_common.scrub(str(text)))


def append(state, task, verdict, summary, wake="", silent=False):
    """Store one outcome; its seq."""
    if not VALID_ID.fullmatch(task or "") or not summary or verdict not in ("routine", "captain"):
        raise StoreError("an outcome needs --task, --verdict routine|captain and --summary", 2)
    if silent and verdict != "routine":
        raise StoreError("silent outcomes must have the routine verdict", 2)
    with Locked(state):
        rows = read_store(state, "append")
        if read_mark(state, CURSOR, "outcome cursor") > len(rows):
            raise StoreError("refusing append because the outcome cursor is invalid or ahead of the store")
        row = {"seq": len(rows) + 1, "epoch": int(time.time()), "task": task, "wake": clean(wake), "verdict": verdict, "summary": clean(summary), "silent": silent}
        with open(os.path.join(state, STORE), "ab") as handle:
            handle.write((json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
            handle.flush()
            os.fsync(handle.fileno())
    return row["seq"]


def unread(state):
    with Locked(state):
        rows = read_store(state, "read")
        return rows[marks(state, rows, "read")[0]:]


def mark_read(state, through):
    with Locked(state):
        rows = read_store(state, "cursor advancement")
        cursor, _ = marks(state, rows, "cursor advancement")
        if through > len(rows):
            raise StoreError("refusing cursor advancement beyond a valid stored outcome")
        if through > cursor:
            write_mark(state, CURSOR, through)


def unprocessed(state):
    with Locked(state):
        rows = read_store(state, "read")
        cursor, processed = marks(state, rows, "read")
    found = []
    for row in [row for row in rows[processed:cursor] if row["verdict"] == "captain"][:UNPROCESSED_ROWS]:
        note = "... [summary abbreviated; read the full outcome with fc_branch_outcome.py lookup --seqs %d]" % row["seq"]
        text = row["summary"] if len(row["summary"]) <= SUMMARY_SHOWN else row["summary"][:SUMMARY_SHOWN - len(note)] + note
        found.append(dict(row, summary=text, recordedAgo=recorded_ago(row)))
    return found


def present(state):
    with Locked(state):
        rows = read_store(state, "presentation")
        cursor, processed = marks(state, rows, "presentation")
    return [dict(row, unread=row["seq"] > cursor, **({"recordedAgo": recorded_ago(row)} if row["verdict"] == "captain" else {}))
            for row in rows if row["seq"] > cursor or (row["verdict"] == "captain" and row["seq"] > processed)]


def for_drain(state):
    """(what the captain's drain shows of the store, or None; the seq to mark read after it was printed, or None).

    firstmate's BRANCH OUTCOMES section (bin/fm-wake-drain.sh): captain outcomes oldest first, one entry per task with its newest
    words, at most UNPROCESSED_ROWS rows at a time; routine ones once, the newest ROUTINE_SHOWN; silent ones never."""
    if not os.path.exists(os.path.join(state, STORE)):
        return None, None
    try:
        rows = present(state)
    except fb_common.FirstboatError as error:
        return {"skipped": "%s; repair the store before relying on this section" % error}, None
    owed = [row for row in rows if row["verdict"] == "captain"]
    shown, tasks = owed[:UNPROCESSED_ROWS], {}
    for row in shown:
        older = tasks.pop(row["task"], None)
        text = row["summary"] if len(row["summary"]) <= SUMMARY_SHOWN else row["summary"][:SUMMARY_SHOWN] + "... (lookup --seqs %d)" % row["seq"]
        tasks[row["task"]] = {"seq": row["seq"], "task": row["task"], "summary": text, "recorded_ago": row["recordedAgo"]}
        if older:
            tasks[row["task"]]["older"] = older.get("older", []) + [older["seq"]]
    routine = [row for row in rows if row["verdict"] == "routine" and not row["silent"]]
    found = {}
    if shown:
        found = {"captain": list(tasks.values()), "note": "each says what was true when it was recorded: look at the task first, then act on it",
                 "acknowledge": 'fc_branch_outcome.py mark-processed --dir "%s" --through %d' % (state, shown[-1]["seq"])}
        if len(owed) > len(shown):
            found["held_back"] = len(owed) - len(shown)
    if routine:
        found["routine"] = [{"seq": row["seq"], "task": row["task"], "summary": row["summary"][:300]} for row in routine[-ROUTINE_SHOWN:]]
        if len(routine) > ROUTINE_SHOWN:
            found["routine_not_shown"] = len(routine) - ROUTINE_SHOWN
    return found or None, max([row["seq"] for row in rows if row["unread"]], default=None)


def mark_processed(state, through):
    what = "processed advancement"
    with Locked(state):
        rows = read_store(state, what)
        cursor, processed = marks(state, rows, what)
        if through > cursor:
            raise StoreError("refusing %s beyond the read cursor (%d)" % (what, cursor))
        if through <= processed:
            raise StoreError("refusing %s because seq %d is already processed" % (what, through))
        if rows[through - 1]["verdict"] != "captain":
            raise StoreError("refusing %s because seq %d is not an unprocessed captain outcome" % (what, through))
        write_mark(state, PROCESSED, through)


def listed(state, recent=20):
    with Locked(state):
        return read_store(state, "read")[-recent:]


def lookup(state, seqs):
    if not seqs or len(set(seqs)) != len(seqs):
        raise StoreError("--seqs is a list of different sequence numbers", 2)
    with Locked(state):
        rows = read_store(state, "lookup")
    if any(not 1 <= seq <= len(rows) for seq in seqs):
        raise StoreError("refusing lookup because one or more requested outcome sequences are missing")
    return [rows[seq - 1] for seq in seqs]


def startup_replay(state):
    with Locked(state):
        rows = read_store(state, "read")
        cursor, _ = marks(state, rows, "read")
        leading = []
        for row in rows[cursor:]:
            if row["verdict"] != "routine":
                break
            leading.append(row)
        if leading:
            write_mark(state, CURSOR, leading[-1]["seq"])
    return [row for row in leading if not row["silent"]]


def seq_number(text):
    if not re.fullmatch(r"0|[1-9][0-9]{0,15}", text) or int(text) > MAX_SAFE_SEQ:
        raise argparse.ArgumentTypeError("a sequence number is needed")
    return int(text)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_branch_outcome.py", description="The outcomes the supervision host's session recorded.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("append", "unread", "mark-read", "unprocessed", "mark-processed", "present", "processed-init", "list", "lookup", "startup-replay"):
        one = sub.add_parser(name)
        fb_wake.add_where(one)
        if name == "append":
            one.add_argument("--task", required=True)
            one.add_argument("--verdict", required=True, choices=("routine", "captain"))
            one.add_argument("--summary", required=True)
            one.add_argument("--wake", default="")
            one.add_argument("--silent", choices=("true", "false"), default="false")
        if name in ("mark-read", "mark-processed"):
            one.add_argument("--through", type=seq_number, required=True)
        if name == "list":
            one.add_argument("--recent", type=seq_number, default=20)
        if name == "lookup":
            one.add_argument("--seqs", required=True, type=lambda text: [seq_number(part) for part in text.split(",")])
    args = parser.parse_args(argv)
    fc_lease_lib.guard_command("fc_branch_outcome.py", args.command)
    state = fb_wake.folder_of(args)
    rows = []
    if args.command == "append":
        print(append(state, args.task, args.verdict, args.summary, args.wake, args.silent == "true"))
    elif args.command == "mark-read":
        mark_read(state, args.through)
    elif args.command == "mark-processed":
        mark_processed(state, args.through)
    elif args.command == "processed-init":
        with Locked(state):
            marks(state, read_store(state, "processed initialization"), "processed initialization")
    elif args.command == "list":
        rows = listed(state, args.recent or 20)
    elif args.command == "lookup":
        rows = lookup(state, args.seqs)
    elif args.command == "startup-replay":
        rows = startup_replay(state)
        if rows:
            print("BRANCH OUTCOMES (handled by the supervision host, not yet seen by this session):")
    else:
        rows = {"unread": unread, "unprocessed": unprocessed, "present": present}[args.command](state)
    for row in rows:
        fb_common.emit(row)
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
