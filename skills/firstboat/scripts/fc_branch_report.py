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

fc_branch_report.py - the report surface of the supervision host's session (firstmate: bin/fm-branch-report.sh).

It records exactly one handled event in the outcome store (fc_branch_outcome.py owns it) and gives the host the receipt it needs
before it counts a wake as handled. While the current turn claims rows that name tasks, only these tasks may be reported: "fleet"
and a remembered task are refused before the store is touched. A heartbeat's turn is not scoped by task.

Usage:
  fc_branch_report.py --task <id|fleet> --verdict routine|captain --summary <text> [--silent true|false] [--wake <text>]

fc_branch_prompt.py owns the criteria of a verdict; --silent true is legal only for a routine outcome. --wake is the turn's own
wake unless given. Only the branch actor of a live turn may report: FM_SUPERVISION_ACTOR is "branch" and FM_BRANCH_REPORT_TURN
names the turn in <state>/.supervision-host-turn. Exit codes: 0 recorded, 1 the store failed (nothing recorded), 2 usage,
3 refused (actor, turn or scope).

An outcome that an away turn recorded after the user came back may be missing from the return brief, so a visible one is also
queued for the captain as a "check" row with the key supervision-host-return:<seq>. An outcome of an attended turn queues nothing:
a captain one reaches the captain through the host's exit and the drain's branch_outcomes, a routine one stays in the store.
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_branch_dispatch  # noqa: E402
import fc_branch_outcome  # noqa: E402
from fb_common import FirstboatError  # noqa: E402

TURN_FILE = ".supervision-host-turn"
RECEIPTS = ".supervision-host-receipts"
REFUSED = 3
OVER = "the wake this shell was handling is over; report only while handling a wake"


def refuse(why):
    raise FirstboatError(REFUSED, "report refused: " + why)


def read_turn(state):
    """The host's turn record {turn, rows, tasks, unscoped, wake, posture}, or {}."""
    path = os.path.join(state, TURN_FILE)
    try:
        data = {} if os.path.islink(path) else json.loads(fb_common.read_text(path))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def receipts(state, turn):
    """[(seq, verdict, task)] this turn recorded."""
    try:
        lines = fb_common.read_text(os.path.join(state, RECEIPTS)).splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    rows = [line.split("\t") for line in lines]
    return [(int(row[1]), row[2], row[3]) for row in rows if len(row) == 4 and row[0] == turn and row[1].isdigit()]


def report(state, task, verdict, summary, silent=False, wake=None):
    """Record one outcome; the words that say where it went."""
    task, summary = task.strip(), summary.strip()
    if not task or not summary:
        raise FirstboatError(2, "invalid report: --task, --verdict (routine|captain), and --summary are required")
    if silent and verdict != "routine":
        raise FirstboatError(2, "invalid report: --silent true requires the routine verdict")
    if os.environ.get("FM_SUPERVISION_ACTOR") != "branch":
        refuse("only the supervision branch reports outcomes; MAIN acts on them instead")
    turn = os.environ.get("FM_BRANCH_REPORT_TURN", "")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", turn):
        refuse("no supervision wake is being handled by this shell")
    record = read_turn(state)
    if record.get("turn") != turn:
        refuse(OVER)
    if not record.get("unscoped") and task not in record.get("tasks", []):
        refuse("the wake being handled (row %s) names %s, not %s; report only that task, never fleet or a task from memory"
               % (" ".join(str(row) for row in record.get("rows", [])), " ".join(record.get("tasks", [])) or "no task", task))
    try:
        seq = fc_branch_outcome.append(state, task, verdict, summary, record.get("wake", "") if wake is None else wake, silent)
    except (OSError, FirstboatError) as error:
        raise FirstboatError(getattr(error, "code", 1), "outcome store append failed (nothing recorded): %s" % error)
    try:
        with open(os.path.join(state, RECEIPTS), "a", encoding="utf-8", newline="\n") as handle:
            handle.write("%s\t%d\t%s\t%s\n" % (turn, seq, verdict, task))
    except OSError:
        raise FirstboatError(1, "recorded seq %d, but the host receipt could not be written; the host will hand this wake to MAIN" % seq)
    said = "recorded seq %d [%s]" % (seq, verdict)
    if silent:
        return said + "; silent outcome remains in the outcome store"
    away = fc_branch_dispatch.afk_posture_record_present()
    if record.get("posture") == "attended":
        if verdict == "captain" and not away:
            return said + "; MAIN processes it from its next drain"
        return said + "; it waits in the outcome store for MAIN"
    if away:
        return said + "; it waits in the outcome store for MAIN"
    try:
        fb_wake.append(state, "check", "supervision-host-return:%d" % seq,
                       "supervision-host outcome %d for %s [%s] was recorded after the captain returned, so the return brief may not show it; "
                       "relay it to the captain: %s" % (seq, task, verdict, summary))
    except (OSError, FirstboatError):
        return said + ", but the captain has returned and its relay to MAIN could not be queued; the host hands this turn to MAIN"
    return said + "; the captain has returned, so it is queued for MAIN to relay"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_branch_report.py", description="Record the outcome of the wake the supervision host's session is handling.")
    parser.add_argument("--task", required=True)
    parser.add_argument("--verdict", required=True, choices=("routine", "captain"))
    parser.add_argument("--summary", required=True)
    parser.add_argument("--silent", choices=("true", "false"), default="false")
    parser.add_argument("--wake")
    fb_wake.add_where(parser)
    args = parser.parse_args(argv)
    print(report(fb_wake.folder_of(args), args.task, args.verdict, args.summary, args.silent == "true", args.wake))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
