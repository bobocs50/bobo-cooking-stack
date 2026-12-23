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

fb_progress_sweep.py - which of this home's tasks are orphaned (firstmate: bin/fm-progress-sweep.sh).

Every task that should be progressing - in flight, or queued and dispatchable now - must at every moment carry exactly one typed
reason it is not progressing. A task with none is an orphan, and firstboat must act on it. This command is the single owner of that
predicate: the watchers' heartbeat (fb_watch_ticks.py) turns each orphan into a `check: progress-orphan` wake in a home with the
opt-in config/progress-sweep flag.

It is a pure read of structured state only, and never parses prose. Three places hold firstboat's tasks, and each is one class below:
  - Boats: state.json, the tasks with a boat (fb_task.py), its open decisions, the maximum of boats and the away record's cap;
  - Laptop: <repo>/.firstclaude/, crew.md's Tasks and Backlog, decisions.md, the declared waits, the pid records and the signs of life
    of fc_watch.py;
  - Backlog: <home>/data/backlog.md through fc_tasks_axi.py, with state/<id>.meta and state/<id>.status beside it.
It writes nothing and makes no network call: what a boat does now comes from the watcher that calls it (--looks).

Typed reasons an in-flight row is progressing, checked in this order:
  blocked-by      an open blocked-by edge on an open item
  hold-<kind>     an active hold: hold-captain while a decision about the task waits for the owner, hold-external while its pull
                  request is open; plain hold for a dated hold with no kind
  paused          a wait the crewmate declared (fc_wait.py) still runs, or the status log's current declared paused: wait
  captain-held    the status log's verified captain-held transfer
  grace           under FB_PROGRESS_GRACE_SECS (default 600) since the newest of the task's record, its brief or its report - so a
                  just-answered worker has time to restart
  working         the worker is seen at work (never from the task's recorded state alone)
  endpoint-unreadable
                  the boat did not answer, or it is starting or stopping, so the next sweep looks again rather than calling the
                  worker dead
  lane-capacity-full
                  a begun task on a stopped boat, and no place is free to wake it
  idle-watched    a live, idle worker whose task is not finished; the stall clock of the watcher owns it
Orphan reasons for an in-flight row, past every typed reason above:
  no-task-record  the task is in flight but no boat (or no crew.md row) holds it
  worker-dead     the boat is stopped or gone, its Claude ended, the crewmate's process is dead, or the row says orphaned or taken back
                  (worker-dead-after-done when the task is reported: finished work nobody has checked or landed)
  ready-to-land   the finished work is within firstboat's merge authority (config.md says yolo on)
  finished-needs-landing-call
                  finished work whose landing needs the captain's word
  terminal-<verb> the worker is idle on a question nobody answered within the grace window
  stopped-<verb>  the worker is parked at a dialog
A queued row that waits on nothing is progressing only while capacity is genuinely full:
  away-capacity-full     the away record's cap on boats is reached
  lane-capacity-full     every place for a boat is taken; on the laptop: every crewmate holds a task and no terminal may be opened
otherwise it is the orphan queued-ready, or blocked-by-dropped when it waits on a task that was dropped. A capacity read that fails or
cannot be determined never counts as full.

Rows of secondmates are out of scope. A cleanup or merge refusal is never an orphan to clear by force; the clearing action for it is a
decision for the owner.

  python fb_progress_sweep.py [--all] [--boats | --repo <root>] [--looks <json>] [--home <home>]
      --boats (the default) reads the boats' tasks, --repo a laptop project and the home's own backlog.
      --looks {"<boat>": "working"|"idle"|"dead"|"unreadable"}: what the watcher saw a moment ago.
Output: one TAB-separated line per row, `orphan<TAB><id><TAB><reason>`; with --all, progressing rows are also printed as
`progressing<TAB><id><TAB><reason>`. Exit 0 when the sweep completed (orphans or not), 1 when a structured source could not be read
(the reason is on stderr), 2 on bad usage.

Not ported: project-capacity-full (firstboat has no capacity per project) and the probes of terminal multiplexers.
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
import fb_common  # noqa: E402

NO_ANCHOR = 999999
TERMINAL = ("done", "needs-decision", "blocked", "failed")    # status_is_terminal_verb
NAME_WIDTH = 100


class Unreadable(Exception):
    """A structured source could not be read."""


def grace_secs():
    text = os.environ.get("FB_PROGRESS_GRACE_SECS", "600")
    return int(text) if re.fullmatch(r"[0-9]+", text) else 600


def epoch(text):
    """Local "YYYY-MM-DD HH:MM[:SS]" at the start of a text as seconds, or None."""
    found = re.match(r"([0-9]{4}-[0-9]{2}-[0-9]{2}) ([0-9]{2}:[0-9]{2})(:[0-9]{2})?", text or "")
    if not found:
        return None
    try:
        return time.mktime(time.strptime("%s %s%s" % (found.group(1), found.group(2), found.group(3) or ":00"), "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


def mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def one_name(text):
    """An id for the wake row: one line, no tab, bounded."""
    return " ".join(str(text).split())[:NAME_WIDTH]


class Source(object):
    """Where rows come from. Each method answers one read of firstmate's loop for one row (a dict with "id")."""

    def in_flight(self):
        return []

    def ready(self):
        return []

    def blocked(self, row):
        return False

    def hold(self, row):
        """None without an active hold, else its kind ("" when it has none)."""
        return None

    def wait(self, row):
        """paused, captain-held or ""."""
        return ""

    def anchors(self, row):
        """The times that bound the grace window; None for one that is not there."""
        return []

    def recorded(self, row):
        return True

    def verb(self, row):
        """working, paused, parked, done, blocked, failed or unknown, from a live source."""
        return "unknown"

    def endpoint(self, row):
        """alive, dead or unreadable."""
        return "alive"

    def last(self, row):
        """The verb of the row's current declaration."""
        return ""

    def may_land(self, row):
        return False

    def no_room(self, row):
        """The capacity reason that keeps a dead worker from being started again, or ""."""
        return ""

    def full(self):
        """The capacity reason that holds every queued row, or ""."""
        return ""


def newest_anchor_age(times, now):
    """Seconds since the newest grace anchor, NO_ANCHOR when none exists."""
    ages = [max(0, now - when) for when in times if when is not None]
    return min(ages + [NO_ANCHOR])


def judge(source, row, now, grace):
    """(orphan or progressing, reason) of one in-flight row, in firstmate's order."""
    if source.blocked(row):
        return "progressing", "blocked-by"
    kind = source.hold(row)
    if kind is not None:
        return "progressing", "hold-" + kind if kind not in ("", "-") else "hold"
    wait = source.wait(row)
    if wait:
        return "progressing", wait
    if newest_anchor_age(source.anchors(row), now) < grace:
        return "progressing", "grace"
    if not source.recorded(row):
        return "orphan", "no-task-record"
    verb = source.verb(row)
    if verb in ("working", "paused"):
        return "progressing", verb
    last = source.last(row)
    endpoint = source.endpoint(row)
    if endpoint == "unreadable":
        # A failed read is not a death: the next sweep looks again instead of claiming the worker died.
        return "progressing", "endpoint-unreadable"
    if endpoint != "alive":
        if last == "done":
            return "orphan", "worker-dead-after-done"
        room = source.no_room(row)
        return ("progressing", room) if room else ("orphan", "worker-dead")
    if verb == "done":
        return "orphan", "ready-to-land" if source.may_land(row) else "finished-needs-landing-call"
    if last in TERMINAL:
        return "orphan", "terminal-" + last
    if verb in ("parked", "blocked", "failed"):
        return "orphan", "stopped-" + verb
    return "progressing", "idle-watched"


def sweep(sources, now=None):
    """[(orphan or progressing, id, reason)] of every row."""
    now = time.time() if now is None else now
    grace = grace_secs()
    found = []
    for source in sources:
        for row in source.in_flight():
            found.append((judge(source, row, now, grace), row))
        full = None
        for row in source.ready():
            full = source.full() if full is None else full
            found.append(((("progressing", full) if full else ("orphan", row.get("why") or "queued-ready")), row))
    return [(verdict[0], one_name(row["id"]), verdict[1]) for verdict, row in found]


# ---------------------------------------------------------------- the boats' tasks: state.json

class Boats(Source):
    LAST = {"question": "needs-decision", "reported": "done", "checked": "done"}

    def __init__(self, looks=None):
        import fb_task
        self.tasks = fb_task
        self.looks = looks or {}
        try:
            self.state = fb_common.load()
        except (fb_common.FirstboatError, OSError) as error:
            raise Unreadable("cannot read the boats' tasks: %s" % error)

    def row(self, task):
        boats = [boat for boat in self.state["boats"] if boat.get("task") == task["slug"] and boat.get("kind") != "template"]
        return {"id": task["slug"], "task": task, "boat": boats[-1] if boats else None}

    def in_flight(self):
        return [self.row(task) for task in self.state["tasks"] if task["state"] != "waiting" and not self.tasks.is_over(task)]

    def hold(self, row):
        if any(one.get("task") == row["id"] and one.get("state") == "open" for one in self.state["decisions"]):
            return "captain"
        return "external" if self.tasks.pr_open(row["task"]) else None

    def anchors(self, row):
        history = row["task"].get("history") or []
        started = ((row["boat"] or {}).get("claude") or {}).get("started")
        return [epoch(history[-1]) if history else epoch(row["task"].get("created")), mtime(self.tasks.brief_path(row["id"])),
                started if isinstance(started, (int, float)) else None]

    def recorded(self, row):
        return row["task"]["state"] == "checked" or row["boat"] is not None    # checked work is on the laptop, its boat may go

    def look(self, row):
        return self.looks.get((row["boat"] or {}).get("name"), "")

    def verb(self, row):
        if row["task"]["state"] in ("reported", "checked"):
            return "done"
        return "working" if self.look(row) == "working" and row["boat"]["state"] == "running" else "unknown"

    def last(self, row):
        return self.LAST.get(row["task"]["state"], "working")

    def endpoint(self, row):
        if row["task"]["state"] == "checked":
            return "alive"
        there = row["boat"]["state"]
        if there == "running":
            return self.look(row) if self.look(row) in ("dead", "unreadable") else "alive"
        if there == "stopped" and row["task"]["state"] == "question":
            return "alive"       # a boat that asked stops by itself and keeps its files: the answer is what is missing
        return "unreadable" if there in ("starting", "stopping", "unknown") else "dead"

    def no_room(self, row):
        return self.full() if self.tasks.to_wake(self.state, row["task"]) else ""

    def ready(self):
        plan = self.tasks.plan(self.state)
        waits = set(item["task"] for item in plan["waiting"]) | set(plan["undecided"])
        dropped = set(item["task"] for item in plan["blocked"])
        return [{"id": task["slug"], "why": "blocked-by-dropped" if task["slug"] in dropped else ""} for task in self.state["tasks"]
                if task["state"] == "waiting" and task["slug"] not in waits]

    def full(self):
        import fb_afk_contract
        caps = fb_afk_contract.away_caps()
        if caps and caps["workers"] > 0 and fb_afk_contract.live_ordinary_workers(self.state) >= caps["workers"]:
            return "away-capacity-full"
        return "" if self.tasks.free_places(self.state) else "lane-capacity-full"


# ---------------------------------------------------------------- a laptop project: .firstclaude/

class Laptop(Source):
    IN_FLIGHT = ("sent", "working", "reported", "orphaned", "taken back")

    def __init__(self, repo, now=None):
        import fc_decisions
        import fc_task
        import fc_watch
        self.watch, self.repo, self.fc_dir = fc_watch, repo, os.path.join(repo, ".firstclaude")
        self.now = time.time() if now is None else now
        try:
            crew = fc_task.list_all(repo)
        except (fc_task.TaskError, OSError) as error:
            raise Unreadable("cannot read crew.md of %s: %s" % (repo, getattr(error, "message", error)))
        self.rows, self.backlog = crew["tasks"], crew["backlog"]
        try:
            self.decisions = fc_decisions.load(fc_decisions.path_of(repo))[2]
        except fc_decisions.DecisionError:
            self.decisions = []     # no decisions.md yet

    def state_of(self, row):
        return row.get("state", "").strip().lower()

    def in_flight(self):
        return [dict(row, id=row["task"]) for row in self.rows if self.state_of(row) in self.IN_FLIGHT
                and not (row.get("kind", "").strip().lower() == "scout" and self.state_of(row) == "reported")
                and self.watch.fc_text.whole(self.watch.SAFE_SLUG, row["task"])]

    def hold(self, row):
        if any(one.get("task") == row["id"] and one.get("state") in ("open", "held") for one in self.decisions):
            return "captain"
        return "external" if self.watch.pr_rows([row]) else None

    def wait(self, row):
        wait = self.watch.read_wait(self.fc_dir, row["id"], self.now)[0]
        return "paused" if wait and self.now < wait["until"] else ""

    def anchors(self, row):
        return [self.watch.row_since(row), mtime(os.path.join(self.fc_dir, "briefs", row["id"] + ".md")),
                mtime(os.path.join(self.fc_dir, "reports", row["id"] + ".md"))]

    def parked(self, row):
        dialog, since = self.watch.read_dialog(self.fc_dir, row["id"]), self.watch.row_since(row)
        return bool(dialog) and (since is None or dialog["time"] >= since) and self.watch.dialog_open(dialog)

    def verb(self, row):
        state = self.state_of(row)
        if state == "reported":
            return "done"
        if state not in ("sent", "working"):
            return "unknown"
        if self.parked(row):
            return "parked"
        life = self.watch.signs_of_life(self.repo, self.fc_dir, row)
        return "working" if self.watch.life_verdict(state, life, self.now, float("inf")) == "alive" else "unknown"

    def last(self, row):
        return "done" if self.state_of(row) == "reported" else "working"

    def endpoint(self, row):
        state = self.state_of(row)
        if state == "reported":
            return "alive"       # its work is a branch on this machine; the terminal is not needed any more
        if state in ("orphaned", "taken back"):
            return "dead"
        record = self.watch.read_pid_record(self.fc_dir, row["id"])
        if not record or not record["pid"] or record["name"] not in (None, row.get("crewmate")):
            return "alive"       # a terminal the user opened has no record: the stall clock owns it
        return "alive" if self.watch.task_pid_alive(record["pid"], record["pid_token"]) else "dead"

    def may_land(self, row):
        return (self.watch.config_cell(self.fc_dir, "yolo") or "").lower() == "on"

    def ready(self):
        found = []
        for item in self.backlog:
            verdict = self.waits(item.get("waits on", "").strip())
            if verdict != "pending":
                found.append({"id": item.get("item", ""), "why": "blocked-by-dropped" if verdict == "dropped" else ""})
        return found

    def waits(self, on):
        """done, dropped or pending for the Waits on cell; what names nothing known is pending."""
        if on.lower() in ("", "-", "nothing"):
            return "done"
        if on.startswith("boat:"):
            import fb_task
            try:
                state = fb_common.load()
            except (fb_common.FirstboatError, OSError):
                return "pending"
            return fb_task.dep_status(state, {}, on[len("boat:"):])
        for one in self.decisions:
            if one["id"] == on:
                return "done" if one["state"] in ("answered", "declined", "moot") else "pending"
        for row in self.rows:
            if row["task"] == on:
                state = self.state_of(row)
                done = "reported" if row.get("kind", "").strip().lower() == "scout" else "landed"
                return "done" if state == done else "dropped" if state == "dropped" else "pending"
        return "pending"

    def full(self):
        """Every crewmate the user opened holds a task somewhere, and the launch cap is reached."""
        import fc_crew
        import fc_fill
        import fc_launch
        try:
            path = fc_crew.applies_to(self.repo)
            crew, cap = fc_crew.load(path)[2:4]
            launched = fc_launch.alive_launched(self.fc_dir, "", every_project=fc_fill.same_path(path, fc_fill.global_crew_path()))
            names = [row.get("name", "") for row in crew]
            free = [name for name in names if name and not name.startswith("fc-") and not fc_fill.holdings(name, [self.repo])[0]]
        except Exception:   # noqa: BLE001 - a capacity that cannot be told never counts as full
            return ""
        return "lane-capacity-full" if crew and not free and len(launched) >= cap else ""


# ---------------------------------------------------------------- the home's own backlog: data/backlog.md

class Backlog(Source):
    def __init__(self, home=None):
        import fc_home
        import fc_parent_channel
        import fc_tasks_axi
        self.files, self.lines = fc_home, fc_parent_channel
        self.home = fc_home.Home(home)
        self.items = []
        if not os.path.isdir(self.home.data):
            return
        try:
            self.items = fc_tasks_axi.listing(self.home.backlog)
        except (fc_home.Refused, OSError, UnicodeError) as error:
            raise Unreadable("cannot read the backlog rows of %s: %s" % (self.home.backlog, error))

    def crew_slugs(self):
        """The tasks that a crew.md of this home's projects names: the sweep of that project owns them."""
        import fc_fill
        import fc_task
        import glob
        folders = [project["path"] for project in fc_fill.registered_projects()]
        folders += [os.path.dirname(path) for path in glob.glob(os.path.join(glob.escape(self.home.projects), "*", ".firstclaude"))]
        found = set()
        for folder in folders:
            try:
                found.update(row["task"] for row in fc_task.list_all(folder)["tasks"])
            except (fc_task.TaskError, OSError):
                continue
        return found

    def in_flight(self):
        rows = [row for row in self.items if row["state"] == "in_flight" and row["kind"] != "secondmate"
                and self.files.get(self.home.meta(row["id"]), "kind") != "secondmate"]
        crew = self.crew_slugs() if rows else set()
        return [row for row in rows if row["id"] not in crew]

    def blocked(self, row):
        return bool(row["blocked_by"])

    def hold(self, row):
        return row["hold_kind"] if row["held"] else None

    def wait(self, row):
        return declared_wait(self.home.status(row["id"]))

    def anchors(self, row):
        return [mtime(self.home.status(row["id"])), mtime(self.home.meta(row["id"]))]

    def recorded(self, row):
        return self.files.regular(self.home.meta(row["id"]))

    def last(self, row):
        path = self.home.status(row["id"])
        held = self.lines.fold(path)
        if held:
            return held[-1][1]
        said = [self.lines.verb(line) for line in status_lines(path)]
        return said[-1] if said else ""

    def endpoint(self, row):
        return "unreadable"      # a task record here names no boat and no process that could be asked

    def ready(self):
        return [{"id": row["id"]} for row in self.items if row["state"] == "queued" and not row["blocked_by"] and not row["held"]
                and row["kind"] not in ("secondmate", "public-followup")]


def status_lines(path):
    import fc_home
    return [line for line in fc_home.lines(path) if ":" in line and line.strip()] if fc_home.regular(path) else []


def declared_wait(path):
    """paused or captain-held while the status log's current declaration is one, else "" (status_declared_wait_line).

    A resolved line ends a pause only for the pause's own key; any other later event does. captain-held counts only as the last one."""
    import fc_parent_channel as channel
    keys = set()
    for number, line in enumerate(reversed(status_lines(path))):
        word = channel.verb(line)
        if word == "captain-held" and number == 0:
            return "captain-held"
        if word == "resolved":
            keys.add(channel.key(line, ""))
            continue
        return "paused" if word == "paused" and channel.key(line, "") not in keys else ""
    return ""


# ---------------------------------------------------------------- command line

def main(argv=None):
    fb_common.utf8_output()
    parser = argparse.ArgumentParser(prog="fb_progress_sweep.py", description="Which tasks are idle with no typed reason.")
    parser.add_argument("--all", action="store_true", help="also print the rows that carry a reason")
    parser.add_argument("--boats", action="store_true", help="the tasks of the boats (the default)")
    parser.add_argument("--repo", help="a laptop project (the folder that holds .firstclaude/), and the home's data/backlog.md")
    parser.add_argument("--home", help="the home of that backlog (default: fc_home.py)")
    parser.add_argument("--looks", default="{}", help="JSON: what the watcher saw of each boat")
    args = parser.parse_args(argv)
    if args.boats and args.repo:
        parser.error("--boats and --repo do not go together")
    try:
        looks = json.loads(args.looks)
        assert isinstance(looks, dict)
    except (ValueError, AssertionError):
        parser.error("--looks is a JSON object")
    try:
        found = sweep([Laptop(os.path.abspath(args.repo)), Backlog(args.home)] if args.repo else [Boats(looks)])
    except Unreadable as error:
        sys.stderr.write("fb-progress-sweep: %s\n" % error)
        return 1
    for verdict, name, reason in found:
        if args.all or verdict == "orphan":
            sys.stdout.write("%s\t%s\t%s\n" % (verdict, name, reason))
    return 0


if __name__ == "__main__":
    sys.exit(main())
