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

fc_inactive_reconcile.py - what became of a home's crewmates reaches the parent channel by script.
From bin/fm-inactive-reconcile.sh, with the "PR ready" line of bin/fm-pr-check.sh.

  fc_inactive_reconcile.py scan --repo <root> [--startup]
      one pass, as every poll of fc_watch.py runs it. --startup skips the waiting time of the inactive scan.
  fc_inactive_reconcile.py report --repo <root> <task>
      deliver what this one task still owes, for a caller that is about to remove its worktree or its home:
      exit 0 delivered or nothing owed, 1 the parent channel could not be written, so that caller refuses.
  fc_inactive_reconcile.py acknowledge --repo <root> <fingerprint>
      the main home's captain was told (fb_wake.py ack does this for the row it removes).

LEDGER FIRST. In a secondmate's home, every pass publishes each task that has stated its own outcome. The ledger is the
project's crew.md (the row, and its last "-> <state>" line in the History) and, for a boat, its task in state.json:
  <state> [key=child-outcome-<task>-<state>-<fp8>]: child <task> <state>: <note> [pr=<url>] [mode=<mode>] [yolo=<posture>] [report=<path>]
  reported (a boat: checked) and landed are done, dropped is failed.
  done [key=child-pr-<task>]: child <task> PR ready: <url> [mode=<mode>] [yolo=<posture>]     an open pull request in the row
  done [key=merged-<task>]: merged <task> <url>                                               fc_merge_outcome.py
The scripts that write such a state (fc_task.py, fb_land.py, fb_pull.py, fb_task.py) run the same delivery at once; the
pass is what makes up for a write that failed. A main home has no parent channel and skips all of this.

INACTIVE SCAN. At most once per FC_INACTIVE_RECONCILE_SECS (900, from 60 to 1800), for a laptop task whose row still
says sent, working or reported although the watcher told its end that long ago and nothing has moved since: the report
file is there (done), the session died without one (failed), or its pull request is merged (done). A secondmate's home
sends the parent
  <state> [key=inactive-outcome-<mate>-<task>-<state>]: inactive terminal child=<task> fingerprint=<fp> [pr=<url>]
and a main home queues for its captain
  inactive terminal outcome awaiting captain presentation: child=<task> state=<state>
A pass ends after FC_INACTIVE_RECONCILE_BUDGET_SECS (10, from 1 to 30) and the next one goes on after the last task
visited; the first task is always visited. A task held for the captain is skipped.

RECEIPTS. <state>/terminal-outcomes/<fingerprint>.pending stays until the upward write is durable (.reported) or the
captain was told (.presented). A failed write queues one notice in this home, and the next pass tries again.

<state> is state/ of a secondmate's home. In the main home it is .firstclaude/ of the one repo that is watched, because
the queue and the tasks are there.

Different from firstmate, because the parts differ:
  - no status file per task: the ledger is the row and its History. fc_task.py replaces the file in one step, so there is
    no half written line to wait for, and a line is always one line.
  - fm-crew-state.sh is what fc_watch.py has seen (watch-state.json), so its evidence always outranks a crewmate's word.
  - "busy" cannot be asked of a terminal. Any sign of life younger than the waiting time withholds the verdict:
    a commit, a changed file, a report, the session's transcript, its fill record (fc_watch.signs_of_life).
  - the git gate for an unpushed copy is left out: a crewmate's worktree shares the project's git store, so its commits
    are never only in the copy.
  - one lock for a pass in place of a lock per task, and no outer kill: every step here has its own limit.
  - boats are in the ledger part only; fb_watch.py watches them for the rest.

Python 3, standard library only.
"""

import argparse
import contextlib
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_wake  # type: ignore[import-not-found]  # noqa: E402
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_merge_outcome  # type: ignore[import-not-found]  # noqa: E402
import fc_parent_channel as channel  # type: ignore[import-not-found]  # noqa: E402
import fc_watch  # type: ignore[import-not-found]  # noqa: E402

SCHEMA = "fc-terminal-outcome.v1"
MARKER, LOCK = ".inactive-outcome-reconcile", ".inactive-outcome-reconcile.lock"
LEDGER = {"reported": "done", "checked": "done", "landed": "done", "dropped": "failed"}
MOVE = re.compile(r"(?:- )?\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})? (?:[a-z ]+ -> [a-z ]+(?:;.*)?|sent to .*)")
MOVED = re.compile(r"(?:- )?\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})? .*?-> (%s)(?![a-z])(.*)" % "|".join(LEDGER))
FINGERPRINT = re.compile(r"[A-Fa-f0-9]+")
LOCK_WAIT = 10


# ------------------------------------------------------------- where it runs


class Scope(object):
    """One home: whose tasks, where the receipts are, which queue wakes it. mate is "" in a main home."""

    def __init__(self, repo):
        repo = os.path.abspath(repo)
        self.home, folder = None, repo
        while self.home is None:
            if os.path.lexists(os.path.join(folder, fc_home.MARKER)):
                self.home = folder
            elif os.path.dirname(folder) == folder:
                break
            folder = os.path.dirname(folder)
        self.code, name = channel.home_id(self.home) if self.home else (channel.MAIN_HOME, None)
        self.mate = name or ""
        self.queue = fc_home.queue_dir(self.home or repo)
        self.state = os.path.join(self.home, "state") if self.home else self.queue
        self.outcomes = os.path.join(self.state, "terminal-outcomes")
        self.repos = [repo]
        if self.home:
            self.repos = sorted(glob.glob(os.path.join(glob.escape(self.home), "projects", "*"))) + [self.home]


def setting(name, default, low, high):
    given = os.environ.get(name) or str(default)
    if not re.fullmatch(r"[0-9]+", given) or not low <= int(given) <= high:
        raise fc_home.Refused("%s must be a whole number from %d to %d" % (name, low, high), 2)
    return int(given)


def now():
    given = os.environ.get("FC_INACTIVE_RECONCILE_NOW", "")
    return int(given) if given.isdigit() else int(time.time())


# ----------------------------------------------------------------- the tasks


def note_of(line, state):
    """What the ledger line says after the arrow: "landed; merged by the user"."""
    found = MOVED.fullmatch(line)
    return channel.clean_note(state + (found.group(2) if found else "")).strip()


def ledger_line(lines, state, when):
    """The task's last move, when it is the one the row shows; else a line made of the row (a row changed by hand)."""
    moves = [line for line in lines if MOVE.fullmatch(line)]
    found = MOVED.fullmatch(moves[-1]) if moves else None
    return moves[-1] if found and found.group(1) == state else "%s -> %s" % (when, state)


def config_of(repo):
    folder = os.path.join(repo, ".firstclaude")
    return {name: channel.clean_note(fc_watch.config_cell(folder, name) or "") for name in ("mode", "yolo")}


def laptop_tasks(scope):
    import fc_task  # type: ignore[import-not-found]

    for repo in scope.repos:
        folder = os.path.join(repo, ".firstclaude")
        if not os.path.isfile(os.path.join(folder, "crew.md")):
            continue
        try:
            rows = fc_task.list_all(repo)["tasks"]
        except Exception:   # noqa: BLE001 - a damaged crew.md: its own watcher tells it, the other projects go on
            continue
        seen = fc_watch.load_json(os.path.join(folder, "watch-state.json"), {})
        seen = seen if isinstance(seen, dict) else {}
        for row in rows:
            slug = row.get("task", "")
            if not fc_home.valid_id(slug):
                continue
            lines = [line for line in fc_watch.history_of(folder, slug) if line]
            state = row.get("state", "").strip().lower()
            url = fc_merge_outcome.pr_url(row.get("pr"))
            book = seen.get("_pr") if isinstance(seen.get("_pr"), dict) else {}
            told = book.get(slug) if isinstance(book.get(slug), dict) else {}
            fired = told.get("fired") if told.get("url") == url else None
            kind = row.get("kind", "").strip().lower()
            path = os.path.join(folder, "reports", slug + ".md")
            yield dict(config_of(repo), id=slug, repo=repo, boat=False, kind=kind, state=state, row=row, lines=lines,
                       line=ledger_line(lines, state, row.get("time", "")), first=lines[0] if lines else "",
                       pr="" if kind == "scout" else url, merged=fired == "MERGED" or (state == "landed" and fired != "CLOSED"),
                       closed=fired == "CLOSED", seen=seen.get(slug) if isinstance(seen.get(slug), dict) else {},
                       report=os.path.relpath(path, scope.home or repo).replace("\\", "/") if fc_home.regular(path) else "")


def boat_tasks(scope):
    """The boats' tasks whose project lies in this home. The boats' folder is shared by every home of one user."""
    import fb_common  # type: ignore[import-not-found]

    if not scope.home or not os.path.isfile(fb_common.state_path()):
        return
    try:
        state = fb_common.load()
    except fb_common.FirstboatError:
        return   # fb_watch.py tells a damaged state.json
    for task in state["tasks"]:
        repo = (state["projects"].get(task.get("project")) or {}).get("path")
        if not repo or not fc_home.is_ancestor(scope.home, repo):
            continue
        lines, pull = task.get("history") or [], task.get("pull_request") or {}
        yield {"id": task["slug"], "repo": repo, "boat": True, "kind": task.get("kind"), "state": task["state"], "row": None, "lines": lines,
               "line": ledger_line(lines, task["state"], ""), "first": lines[0] if lines else "", "pr": fc_merge_outcome.pr_url(pull.get("url")),
               "merged": pull.get("state") == "merged" and task["state"] == "landed", "closed": pull.get("state") in ("closed", "merged"),
               "seen": {}, "report": "", "mode": "", "yolo": ""}


def tasks_of(scope):
    return list(laptop_tasks(scope)) + list(boat_tasks(scope))


def incarnation(task):
    """The one life of a task name: where it stands and how it began. A name used again begins with another line."""
    return "legacy-" + fc_home.sha256("%s|%s|%s" % (fc_home.key(task["repo"]), task["boat"], task["first"]))[:32]


# -------------------------------------------------------------- the receipts


def record_path(scope, fingerprint, phase):
    return os.path.join(scope.outcomes, "%s.%s" % (fingerprint, phase))


def ensure_record(scope, task, state, key, fingerprint, phase, pr, head=""):
    """The pending record to deliver, or None when this outcome has its receipt."""
    if any(os.path.isfile(record_path(scope, fingerprint, done)) for done in ("presented", "reported")):
        return None
    pending = record_path(scope, fingerprint, "pending")
    if fc_home.regular(pending):
        return pending
    if os.path.islink(scope.outcomes):
        raise OSError("%s is a link" % scope.outcomes)
    fields = [("schema", SCHEMA), ("fingerprint", fingerprint), ("task_id", task["id"]), ("incarnation", incarnation(task)), ("state", state),
              ("outcome_key", key), ("origin", "direct"), ("phase", phase), ("pr", pr), ("created_epoch", now()), ("notice_emitted", 0)]
    fc_home.write(pending, "".join("%s=%s\n" % pair for pair in fields + ([("status_head", head)] if head else [])), 0o600)
    return pending


def mark_reported(pending):
    os.replace(pending, pending[:-len(".pending")] + ".reported")


def publish_actionable(scope, key, payload):
    """One wake in this home's own queue, unless a row with that key waits there."""
    if any(row["kind"] == "check" and row["key"] == key for row in fb_wake.read_rows(scope.queue)):
        return
    fb_wake.append(scope.queue, "check", key, payload)


def notice_failed(scope, pending, payload):
    """Say once per record that the parent could not be reached, and name the binding when it is the cause."""
    if fc_home.get(pending, "notice_emitted") == "1":
        return
    if channel.destination(scope.home)[0] == channel.NO_BINDING:
        payload += " (missing or unreadable parent binding .fc-secondmate-parent)"
    publish_actionable(scope, "inactive-reconcile:" + fc_home.get(pending, "fingerprint"), payload)
    fc_home.put(pending, notice_emitted=1)


def deliver(scope, pending, line, payload):
    if channel.report(scope.home, line):
        notice_failed(scope, pending, payload)
        return False
    mark_reported(pending)
    return True


# -------------------------------------------------------------- ledger first


def claim_inactive(scope, task, state, fingerprint, head):
    """True when the inactive scan already told this very end, just before the ledger got its line: not told twice."""
    for path in sorted(glob.glob(os.path.join(glob.escape(scope.outcomes), "*.reported"))):
        if not fc_home.regular(path) or not fc_home.get(path, "outcome_key").startswith("inactive-outcome-"):
            continue
        wanted = {"task_id": task["id"], "incarnation": incarnation(task), "state": state, "status_head": head}
        if any(fc_home.get(path, name) != value for name, value in wanted.items()):
            continue
        claim = fc_home.get(path, "ledger_claim")
        if not claim:
            fc_home.put(path, ledger_claim=fingerprint)
        if claim in ("", fingerprint):
            return True
    return False


def with_fields(line, task, names):
    return line + "".join(" %s=%s" % (name, task[name]) for name in names if task[name])


def report_ledger(scope, task):
    """The outcome the task's own ledger states. True: delivered, or nothing is owed."""
    state = LEDGER.get(task["state"])
    if task["boat"] and task["state"] == "reported":
        return True   # on a boat that is the crewmate's claim; checked is the proven one
    if not state or (task["state"] == "landed" and task["pr"] and task["merged"]):   # a merged pull request is report_merged's
        return True
    fingerprint = fc_home.sha256("|".join((incarnation(task), task["id"], state, "ledger", task["line"])))[:32]
    key = "child-outcome-%s-%s-%s" % (task["id"], state, fingerprint[:8])
    pending = ensure_record(scope, task, state, key, fingerprint, "upstream", task["pr"])
    if pending is None:
        return True
    before = task["lines"][task["lines"].index(task["line"]) - 1] if task["line"] in task["lines"][1:] else ""
    if claim_inactive(scope, task, state, fingerprint, fc_home.sha256(before)[:32]):
        mark_reported(pending)
        return True
    line = "%s [key=%s]: child %s %s: %s" % (state, key, task["id"], state, note_of(task["line"], task["state"]))
    return deliver(scope, pending, with_fields(line, task, ("pr", "mode", "yolo", "report")), "child outcome needs parent report: child=%s state=%s" % (task["id"], state))


def report_ready(scope, task):
    """The open pull request in the row (fm-pr-check.sh)."""
    if not task["pr"] or task["merged"] or task["closed"] or task["state"] not in ("reported", "checked"):
        return True
    fingerprint = fc_home.sha256("|".join((incarnation(task), task["id"], "pr-ready", task["pr"])))[:32]
    key = "child-pr-" + task["id"]
    pending = ensure_record(scope, task, "done", key, fingerprint, "upstream", task["pr"])
    if pending is None:
        return True
    line = "done [key=%s]: child %s PR ready: %s" % (key, task["id"], task["pr"])
    return deliver(scope, pending, with_fields(line, task, ("mode", "yolo")), "actionable: PR %s is registered but its ready line did not reach the parent channel" % task["pr"])


def report_merged(scope, task):
    if not task["pr"] or not task["merged"]:
        return True
    if fc_merge_outcome.report(scope.home, scope.state, task["id"], task["pr"], "self", queue=scope.queue) == fc_merge_outcome.OK:
        return True
    fingerprint = fc_home.sha256("|".join((incarnation(task), task["id"], "merged", task["pr"])))[:32]
    pending = ensure_record(scope, task, "done", "merged-" + task["id"], fingerprint, "upstream", task["pr"])
    if pending:   # it holds that the notice was given; the mark of fc_merge_outcome.py is the receipt
        notice_failed(scope, pending, "actionable: merged %s but could not report it upward" % task["pr"])
    return False


def report_task(scope, task):
    """Everything one task owes the parent. True when nothing is left undelivered."""
    return all([report_ledger(scope, task), report_ready(scope, task), report_merged(scope, task)])


def ledger_pass(scope):
    """Every task's ledger. Returns the names that are still undelivered; each has its notice, none stops the others."""
    owed = []
    for task in tasks_of(scope):
        try:
            if not report_task(scope, task):
                owed.append(task["id"])
        except (OSError, fb_wake.FirstboatError):
            owed.append(task["id"])
    return owed


# ------------------------------------------------------------ inactive scan


def crew_state(task):
    """(done or failed, its pull request) as fc_watch.py has seen and told it, else (None, "")."""
    seen, folder = task["seen"], os.path.join(task["repo"], ".firstclaude")
    if task["state"] == "reported":
        return ("done", task["pr"]) if task["pr"] and task["merged"] else (None, "")
    if task["state"] not in ("sent", "working"):
        return None, ""
    since = fc_watch.row_since(task["row"])
    try:
        written = os.stat(os.path.join(folder, "reports", task["id"] + ".md")).st_mtime
    except OSError:
        written = None
    if written is not None and seen.get("report_fired") and (since is None or written >= since):
        return "done", ""
    record = fc_watch.read_pid_record(folder, task["id"])
    if record and record["pid"] is not None and seen.get("gone_pid") == record["pid"] and not record["stop_requested"] \
            and record["name"] in (None, task["row"].get("crewmate", "").strip()):
        return "failed", ""
    return None, ""


def last_activity_age(task):
    """Seconds since anything of the task moved: its row, what the watcher saw or told, any sign of life."""
    seen = task["seen"]
    times = [seen.get("last_change"), seen.get("report_fired_at"), fc_watch.row_since(task["row"]),
             fc_watch.signs_of_life(task["repo"], os.path.join(task["repo"], ".firstclaude"), task["row"])["newest"]]
    times = [value for value in times if isinstance(value, (int, float)) and not isinstance(value, bool)]
    return max(0, now() - max(times)) if times else 0


def captain_held(scope, task):
    path = os.path.join(scope.state, task["id"] + ".status")
    lines = fc_home.lines(path) if scope.home and fc_home.regular(path) else []
    return bool(lines) and channel.verb(lines[-1]) == "captain-held"


def reconcile(scope, task, secs):
    state, pr = crew_state(task)
    if not state or captain_held(scope, task) or last_activity_age(task) < secs:
        return
    record = fc_watch.read_pid_record(os.path.join(task["repo"], ".firstclaude"), task["id"]) or {}
    life = "%s|%s|%s" % (incarnation(task), record.get("pid"), record.get("pid_token"))
    fingerprint = fc_home.sha256("|".join((life, task["id"], state, pr)))[:32]
    key = "inactive-outcome-%s-%s-%s" % (scope.mate or "main", task["id"], state)
    head = fc_home.sha256(task["lines"][-1] if task["lines"] else "")[:32]
    pending = ensure_record(scope, task, state, key, fingerprint, "upstream" if scope.mate else "presentation", pr, head)
    if pending is None:
        return
    tail = " pr=" + pr if pr else ""
    if scope.mate:
        deliver(scope, pending, "%s [key=%s]: inactive terminal child=%s fingerprint=%s%s" % (state, key, task["id"], fingerprint, tail),
                "inactive terminal outcome needs parent report: child=%s state=%s" % (task["id"], state))
    else:
        publish_actionable(scope, "inactive-outcome:" + fingerprint,
                           "inactive terminal outcome awaiting captain presentation: child=%s state=%s%s" % (task["id"], state, tail))


def write_marker(scope, cursor):
    path = os.path.join(scope.state, MARKER)
    if os.path.islink(path):
        os.remove(path)
    fc_home.write(path, "epoch=%d\ncursor=%s\n" % (now(), cursor), 0o600)


def inactive_pass(scope, secs, budget):
    marker = os.path.join(scope.state, MARKER)
    cursor = fc_home.get(marker, "cursor")
    write_marker(scope, cursor)
    if scope.code == channel.BAD_MARKER:
        publish_actionable(scope, "inactive-reconcile-diagnostic:invalid-secondmate-home",
                           "inactive terminal outcomes remain unreconciled: invalid .fc-secondmate-home marker")
        return
    deadline = time.time() + budget
    tasks = sorted(laptop_tasks(scope), key=lambda task: (task["id"], task["repo"]))
    for count, task in enumerate([task for task in tasks if task["id"] > cursor] + [task for task in tasks if task["id"] <= cursor]):
        if count and time.time() >= deadline:
            return   # the marker holds the last one visited: the next pass goes on after it
        write_marker(scope, task["id"])
        reconcile(scope, task, secs)
    write_marker(scope, "")


def scan(repo, startup=False, wait=0):
    """One pass. {"owed": names still undelivered}, or {"busy": True} when another pass of this home runs."""
    scope = Scope(repo)
    secs = setting("FC_INACTIVE_RECONCILE_SECS", 900, 60, 1800)
    budget = setting("FC_INACTIVE_RECONCILE_BUDGET_SECS", 10, 1, 30)
    try:
        with fc_home.lock(os.path.join(scope.state, LOCK), wait):
            owed = ledger_pass(scope) if scope.mate else []
            age = now() - int(fc_home.get(os.path.join(scope.state, MARKER), "epoch") or 0)
            if startup or not 0 <= age < secs:
                inactive_pass(scope, secs, budget)
            return {"owed": owed}
    except fc_home.Busy:
        return {"busy": True}


def quietly(repo):
    """scan() for a watcher: its failure is one line on stderr and never the end of the watch."""
    try:
        scan(repo)
    except Exception as error:   # noqa: BLE001
        sys.stderr.write("fc_inactive_reconcile: %s\n" % (getattr(error, "message", None) or error))


# --------------------------------------------------------- the other callers


def report(repo, slug):
    """What this one task still owes, delivered now. True: nothing is left. A main home owes nobody."""
    scope = Scope(repo)
    if scope.code == channel.MAIN_HOME:
        return True
    if not scope.mate:
        return False
    with fc_home.lock(os.path.join(scope.state, LOCK), LOCK_WAIT):
        return all([report_task(scope, task) for task in tasks_of(scope) if task["id"] == slug])


def published(repo, slug):
    """report() for a script that has just written an outcome: None, or the sentence to put into its own record. The
    outcome itself is written, so this never fails the caller; the next pass tries again."""
    try:
        if report(repo, slug):
            return None
        why = "the channel cannot be written, or .fc-secondmate-parent is missing or unreadable"
    except Exception as error:   # noqa: BLE001
        why = getattr(error, "message", None) or str(error)
    return "actionable: the outcome of %s did not reach the parent channel (%s); the watcher tries again" % (slug, why)


def undelivered(repo, slug):
    """Why a cleanup must not go on now, or None."""
    if published(repo, slug) is None:
        return None
    return "%s's final outcome has not reached the parent channel; retaining every durable task record so a rerun can retry the delivery" % slug


def acknowledge(folder, fingerprint):
    """The captain saw the row: its record is presented. folder is the .firstclaude/ the queue lies in."""
    pending = os.path.join(folder, "terminal-outcomes", fingerprint + ".pending")
    if FINGERPRINT.fullmatch(fingerprint) and fc_home.regular(pending) and fc_home.get(pending, "phase") == "presentation":
        os.replace(pending, pending[:-len(".pending")] + ".presented")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_inactive_reconcile.py", description="Crewmates' outcomes to the parent channel.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("scan", "report", "acknowledge"):
        one = commands.add_parser(name)
        one.add_argument("--repo", required=True, help="the project, or a home")
        if name == "scan":
            one.add_argument("--startup", action="store_true")
        else:
            one.add_argument("task" if name == "report" else "fingerprint")
    given = parser.parse_args(argv)
    try:
        code, record = 0, {}
        if given.command == "scan":
            record = scan(given.repo, given.startup, LOCK_WAIT)
        elif given.command == "report":
            why = undelivered(given.repo, given.task)
            code, record = (1, {"error": why}) if why else (0, {})
        else:
            acknowledge(Scope(given.repo).queue, given.fingerprint)
    except fc_home.Refused as error:
        code, record = error.code, {"error": error.message}
    with contextlib.suppress(BrokenPipeError):
        print(json.dumps(dict(record, command=given.command, ok=code == 0), sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
