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

fb_pipeline_spend.py - attribute a task's spend to the task and keep it in firstboat's own records (firstmate:
bin/fm-pipeline-spend.sh).

Usage:
  fb_pipeline_spend.py record <task>

record appends the task's spend as one JSON object on one line of data/pipeline-spend.jsonl in firstboat's folder, at most once per
task incarnation (task plus spawn_gen, the time it was added): repeating it appends nothing, so a retried cleanup never counts a task
twice. record_over() does the same for every task that is over and whose boat does not run any more; fb_boat.py clean and
fb_task.py state call it.
Exit status: 0 when a record was recorded or is there already, also when its no-mistakes source is unavailable; 1 when there is no
such task or the record could not be built or written; 2 for bad usage.

Two sources. The boat time (key boat) is always there: firstboat's own ledger of boats, as fb_money.per_task counts it. The rest is
firstmate's: the token usage of a no-mistakes pipeline, read only when the file config/pipeline-spend is in firstboat's folder.
Without that file nothing of no-mistakes is looked at.

No-mistakes source. It keeps each agent invocation in its local state database, one agent_invocations row per invocation; this
script reads it read-only (mode=ro) from $NM_HOME/state.sqlite, else ~/.no-mistakes/state.sqlite.

Attribution. A task's runs are the runs no-mistakes recorded for the repository and the task's branch fb/<task> since that branch
was created: the repository is the `repo:` line `no-mistakes axi` prints in the project, matched exactly against
repos.working_path; since is the oldest surviving reflog entry of the branch, null without a reflog, and then every run counts.

Counting. Every invocation counts, whatever its exit status. input, output and cache_read tokens sum the per-round delta_* columns,
because a resumed session's raw counters are cumulative for some agents; a row with no delta falls back to its raw counter only
when its session_mode is not `resumed`. cache_creation_tokens has no delta, so it counts only for a row whose counters are proven
per-invocation. A value no-mistakes did not record is unknown, never zero: a total with unknown > 0 is a lower bound.

Record schema:
  task, spawn_gen, recorded_at (UTC)
  boat                    {dollars, hours, unknown}: rented boat time; when unknown says why, dollars and hours are null
  source                  "no-mistakes-state", "unavailable" (reason says why; total is null, runs and purposes are empty), or
                          "off" without config/pipeline-spend (as unavailable, with no reason)
  repo, branch, since     the attribution above
  total                   a tally over every counted invocation
  runs[]                  {id, status, created_at} plus a tally, oldest first
  purposes[]              {purpose} plus a tally
A tally is {invocations, exit: {<exit status>: count}, duration_ms, input_tokens, output_tokens, cache_read_tokens,
cache_creation_tokens}, and each token field is {total, unknown}.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import fb_common
import fb_money
import fb_task

TIMEOUT = 30
COUNTERS = ("input", "output", "cache_read")
TOKENS = tuple(f + "_tokens" for f in COUNTERS) + ("cache_creation_tokens",)


class SpendError(Exception):
    pass


def ledger_path():
    return os.path.join(fb_common.home(), "data", "pipeline-spend.jsonl")


def enabled():
    return os.path.exists(os.path.join(fb_common.home(), "config", "pipeline-spend"))


def utc(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def tally():
    t = {"invocations": 0, "exit": {}, "duration_ms": 0}
    for field in TOKENS:
        t[field] = {"total": 0, "unknown": 0}
    return t


def add(t, row, tokens):
    t["invocations"] += 1
    t["exit"][row["exit_status"]] = t["exit"].get(row["exit_status"], 0) + 1
    t["duration_ms"] += row["duration_ms"] or 0
    for field in TOKENS:
        if tokens[field] is None:
            t[field]["unknown"] += 1
        else:
            t[field]["total"] += tokens[field]


def invocation_tokens(row):
    resumed = row["session_mode"] == "resumed"
    proven = True  # every per-round delta recorded and equal to its raw counter
    tokens = {}
    for counter in COUNTERS:
        raw, delta = row[counter + "_tokens"], row["delta_" + counter + "_tokens"]
        if delta is None:
            proven = False
            tokens[counter + "_tokens"] = None if resumed else raw
        else:
            proven = proven and raw == delta
            tokens[counter + "_tokens"] = delta
    per_invocation = not resumed or proven
    tokens["cache_creation_tokens"] = row["cache_creation_tokens"] if per_invocation else None
    return tokens


def read_spend(database, repo, branch, since):
    path = Path(database)
    if not path.is_absolute():
        raise ValueError("state database path %s is not absolute" % database)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=TIMEOUT)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        columns = {r["name"] for r in db.execute("PRAGMA table_info(agent_invocations)")}
        if not columns:
            raise ValueError("no agent_invocations table")
        repo_rows = db.execute("SELECT id FROM repos WHERE working_path = ?", (repo,)).fetchall()
        if len(repo_rows) != 1:
            raise ValueError("no repository %s" % repo)
        runs = db.execute(
            "SELECT id, status, created_at FROM runs WHERE repo_id = ? AND branch = ? AND created_at >= ? "
            "ORDER BY created_at, id",
            (repo_rows[0]["id"], branch, since or 0),
        ).fetchall()
        wanted = ("run_id", "purpose", "session_mode", "exit_status", "duration_ms") + TOKENS + tuple(
            "delta_" + c + "_tokens" for c in COUNTERS
        )
        select = ", ".join(c if c in columns else "NULL AS " + c for c in wanted)
        invocations = []
        for run in runs:
            invocations.extend(db.execute(
                "SELECT %s FROM agent_invocations WHERE run_id = ? ORDER BY started_at, id" % select,
                (run["id"],),
            ).fetchall())
    total = tally()
    per_run = {run["id"]: tally() for run in runs}
    per_purpose = {}
    for row in invocations:
        tokens = invocation_tokens(row)
        add(total, row, tokens)
        add(per_run[row["run_id"]], row, tokens)
        add(per_purpose.setdefault(row["purpose"], tally()), row, tokens)
    return {
        "total": total,
        "runs": [
            dict({"id": run["id"], "status": run["status"], "created_at": utc(run["created_at"])}, **per_run[run["id"]])
            for run in runs
        ],
        "purposes": [dict({"purpose": name}, **per_purpose[name]) for name in sorted(per_purpose)],
    }


def nm_state_db(copy):
    """Path of no-mistakes' state database as its own program would see it from the task copy."""
    return os.path.join(copy, os.environ.get("NM_HOME") or os.path.join(os.path.expanduser("~"), ".no-mistakes"), "state.sqlite")


def nm_overview(program, copy):
    """What `no-mistakes axi` prints in the task copy, or "" when it does not answer in time."""
    try:
        return subprocess.run([program, "axi"], cwd=copy, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=TIMEOUT, encoding="utf-8", errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def attribution(copy, branch):
    """(repo, branch, since, reason): reason says why the runs cannot be found."""
    if not copy or not os.path.isdir(copy):
        return "", "", None, "the task copy %s is gone" % (copy or "<unrecorded>")
    if fb_common.git(copy, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch, check=False).returncode != 0:
        return "", "", None, "the task copy has no branch %s" % branch
    program = shutil.which("no-mistakes")
    if not program:
        return "", branch, None, "no-mistakes is not installed"
    # `--format=%gd --date=unix` prints <branch>@{<epoch>} newest first; the last line is the oldest surviving entry
    log = fb_common.git(copy, "reflog", "show", "--date=unix", "--format=%gd", "refs/heads/" + branch, "--", check=False).stdout.split()
    found = re.search(r"@\{([0-9]+)\}$", log[-1]) if log else None
    lines = nm_overview(program, copy).splitlines()
    repo = next((line[len("repo:"):].strip() for line in lines if line.startswith("repo:")), "")
    if len(repo) > 1 and repo[0] == repo[-1] == '"':
        repo = repo[1:-1].strip()
    reason = ""
    if not repo:
        first = next((line for line in lines if line.startswith("error:")), "") or next((line for line in lines if line.strip()), "")
        reason = "no-mistakes resolved no repository for the task copy" + (": " + first if first else "")
    return repo, branch, int(found.group(1)) if found else None, reason


def build(state, task, now):
    [(_task, dollars, hours, unknown)] = fb_money.per_task(state, now, [task])
    row = {"task": task["slug"], "spawn_gen": task.get("created") or None, "recorded_at": utc(now),
           "boat": {"dollars": None if unknown else round(dollars, 4), "hours": None if unknown else round(hours, 2), "unknown": unknown or None},
           "source": "off", "reason": None, "repo": None, "branch": None, "since": None, "total": None, "runs": [], "purposes": []}
    if not enabled():
        return row
    copy = (state["projects"].get(task.get("project")) or {}).get("path") or ""
    repo, branch, since, reason = attribution(copy, "fb/" + task["slug"])
    row.update(source="no-mistakes-state", repo=repo or None, branch=branch or None, since=utc(since) if since else None)
    if not reason:
        try:
            row.update(read_spend(nm_state_db(copy), repo, branch, since))
        except (ValueError, OSError, sqlite3.Error) as error:
            reason = "cannot read no-mistakes state: %s" % error
    if reason:
        row.update(source="unavailable", reason=reason)
    return row


def parse(text):
    """The records of a ledger; a line that a crash cut off is left out."""
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def recorded():
    """Every record of the ledger, oldest first; none when there is no ledger."""
    try:
        return parse(fb_common.read_text(ledger_path()))
    except FileNotFoundError:
        return []


def same(row, task):
    return row.get("task") == task["slug"] and row.get("spawn_gen") == (task.get("created") or None)


def append(row):
    """True when the line was written, False when this incarnation is in the ledger already."""
    ledger = ledger_path()
    with fb_common.locked(ledger):
        if os.path.islink(ledger):
            raise SpendError("cannot write %s: it is a link" % ledger)
        try:
            content = fb_common.read_text(ledger)
        except FileNotFoundError:
            content = ""
        if any(old.get("task") == row["task"] and old.get("spawn_gen") == row["spawn_gen"] for old in parse(content)):
            return False
        with os.fdopen(os.open(ledger, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8", newline="\n") as handle:
            handle.write(("\n" if content and not content.endswith("\n") else "") + json.dumps(row, separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    return True


def record(slug, now=None):
    """True when the task was recorded now, False when it was before."""
    state = fb_common.load()
    task = next((task for task in state["tasks"] if task["slug"] == slug), None)
    if task is None:
        raise SpendError("no task record for %s" % slug)
    return append(build(state, task, time.time() if now is None else now))


def final(state, task):
    """The task is over and its boat costs nothing for it any more. A scout may be asked again while its boat is there."""
    if not fb_task.is_over(task):
        return False
    boat = fb_common.task_boat(state, task["slug"])
    return boat is None or (boat["state"] == "stopped" and task["state"] in ("landed", "dropped"))


def record_over():
    """Record every task that is final and not in the ledger yet. Whatever happens, the caller goes on: a failure is one line in events.log."""
    done = []
    try:
        state = fb_common.load()
        old = recorded()
        for task in state["tasks"]:
            if final(state, task) and not any(same(row, task) for row in old) and record(task["slug"]):
                done.append(task["slug"])
    except Exception as error:   # noqa: BLE001 - a cleaning, a landing or a drop must not fail because of its cost record
        try:
            fb_common.log_event({"event": "warning", "why": "could not record a task's spend; cleanup continues: %s" % error})
        except OSError:
            pass
    return done


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    fb_common.utf8_output()
    usage = __doc__[__doc__.index("fb_pipeline_spend.py - "):]
    if argv and argv[0] in ("-h", "--help"):
        sys.stdout.write(usage)
        return 0
    if len(argv) != 2 or argv[0] != "record":
        sys.stderr.write(usage)
        return 2
    if not fb_common.SLUG.fullmatch(argv[1]):
        sys.stderr.write("fb_pipeline_spend: invalid task id\n")
        return 2
    try:
        print("%s %s" % ("recorded" if record(argv[1]) else "already recorded", argv[1]))
        return 0
    except (SpendError, OSError, fb_common.FirstboatError) as error:
        sys.stderr.write("fb_pipeline_spend: %s\n" % error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
