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

fb_afk_return.py - deterministic away-mode return: the return brief and the catch-up gate (firstmate: bin/fm-afk-return.sh).

Usage:
  fb_afk_return.py                  Stop away mode, render the return brief, and open/check the gate.
  fb_afk_return.py begin            Same as the default command.
  fb_afk_return.py check            Re-render the brief and close the gate only after blockers resolve.
  fb_afk_return.py guard            Read-only consult: exit 3 while away mode is still active, exit 4 while return catch-up is pending.
  fb_afk_return.py catchup-summary  Read-only: <open blockers><TAB><first reason it is kept>; exit 1 when no gate is open.
Exit codes: 0 catch-up clear, 1 failed, 2 a usage error, 3 catch-up is pending (guard: away mode is active).

THE RETURN BRIEF (stdout, on begin and on every check) is rendered from records on disk, never from the conversation. Its order is
fixed: supervisor health across the away window first, then the captain's away instructions (their words verbatim, replaced ones too)
followed by the account of every action taken under them (each record of the window that opens with "per your away instructions:"),
then what is waiting on the captain, then what was tried and failed or could not be fixed, then landed work whose boat or worktree is
still there, then what was handled, then cost. Health is read BEFORE the shutdown so that the shutdown cannot read as a gap.

WHERE THE RECORDS ARE. firstmate reads one state folder and the outcome store of its supervision host; firstboat has neither, so:
  the outcome store      the history of the boat tasks (state.json), the History of each project's crew.md, and the decisions closed
                         under the words; what was escalated is the away-supervisor notes in the mailbox (fb_afk_start.py)
  the held backlog       the open questions of fb_task.py, the open and held rows of each decisions.md, the backlog tasks held for the
                         captain (fc_captain_hold.py), a yes to land
  the status logs        the task states; a secondmate's status log is read as firstmate reads it (fc_parent_channel.py)
  the watcher's beat     watch.lock and autoarm.json of each watcher that has something to watch
The part of firstmate's brief about the supervision host's engine is not here: firstboat has no such host.

THE GATE. A crew task that cannot go on and that is firstboat's to repair is a blocker: a question nobody answered, a begun task whose
boat stands still or is gone, an orphaned laptop task, a secondmate's open `blocked:`. It must be repaired, or reclassified by putting
it to the captain as an open decision for that task, before an ordinary request may proceed. A decision of the captain is no blocker.
The gate, .afk-return-catchup in firstboat's folder, is written BEFORE the shutdown, so a crash in between fails closed. It keeps the
evidence until every blocker is closed and `check` succeeds. Repeated begin and check calls change nothing. A wake row is
acknowledged by whoever handled it, never here: a clear return prints the command.
"""

import contextlib
import glob
import json
import os
import re
import sys
import time

import fb_afk_contract
import fb_afk_launch
import fb_afk_start
import fb_common
import fb_inbox
import fb_money
import fb_task
import fb_wake

SCHEMA = "fb-afk-return.v1"
RETURN_GRACE = 300
ACTOR = "captain"
AWAY_ACTION_MARKER = "per your away instructions:"
WAKE_CHARS = 300
DRAIN_FAILED = "durable wake drain failed; retry catch-up before ordinary work"
STOP_FAILED = "away-mode shutdown failed; lifecycle state preserved for retry"
PUBLISH_FAILED = "recovery evidence publication failed; retry catch-up before ordinary work"
# what of the lifecycle evidence belongs under "Supervisor health"
RECORD_TROUBLE = ("status file unreadable:", "away-posture record unreadable:", "away-posture record missing:", "archived away-posture record",
                  "superseded away-posture record")


def say(message):
    sys.stderr.write(message + "\n")


def clean_field(text):
    return re.sub(r"[\t\r\n]", " ", str(text))


# ---------------------------------------------------------------- the gate file: tab-separated rows

def gate_path():
    return fb_afk_launch.gate_path()


def gate_rows():
    try:
        text = fb_common.retry_permission(lambda: fb_common.read_text(gate_path()))
    except FileNotFoundError:
        return []
    return [line.split("\t") for line in text.split("\n") if line]


def gate_epoch(*tags):
    """The first window or contract row of the gate, as a number, else None."""
    value = next((row[1] for row in gate_rows() if row[0] in tags and len(row) > 1), "")
    return int(value) if re.fullmatch(r"[0-9]+", value) else None


def write_gate(phase, window, contract, rows):
    started = next((row[1] for row in gate_rows() if row[0] == "started" and len(row) > 1), "") or "%d" % time.time()
    head = [["schema", SCHEMA], ["started", started], ["phase", phase]]
    head += [[tag, "%d" % value] for tag, value in (("window", window), ("contract", contract)) if value is not None]
    fb_common.write_text(gate_path(), "".join("\t".join(row) + "\n" for row in head + rows))


class Evidence:
    """The rows that outlive one call: ["evidence", kind, text] and ["superseded", path]. Each stands there once."""

    def __init__(self):
        self.rows = [row for row in gate_rows() if row[0] == "evidence" and len(row) == 3 or row[0] == "superseded" and len(row) == 2]

    def add(self, kind, text):
        for line in text.split("\n"):
            row = ["evidence", kind, clean_field(line)]
            if line and row not in self.rows:
                self.rows.append(row)

    def remove(self, kind, prefix):
        self.rows = [row for row in self.rows if not (row[0] == "evidence" and row[1] == kind and row[2].startswith(prefix))]

    def texts(self, kind):
        return [row[2] for row in self.rows if row[0] == "evidence" and row[1] == kind]

    def superseded(self):
        return [row[1] for row in self.rows if row[0] == "superseded"]

    def keep_superseded(self, path):
        if ["superseded", path] not in self.rows:
            self.rows.append(["superseded", path])

    def drop_superseded(self, path):
        self.rows = [row for row in self.rows if row != ["superseded", path]]


def gate_blockers():
    return [row for row in gate_rows() if row[0] == "blocker" and len(row) == 4]


def retention_reasons():
    return [row[2] for row in gate_rows() if row[0] == "evidence" and len(row) == 3 and row[1] == "lifecycle"]


def print_blockers(rows):
    for _tag, task, key, summary in rows:
        say("firstboat-actionable blocker: %s [key=%s] %s" % (task, key, summary))


def catchup_summary():
    """(open blockers, the first reason the gate is kept for or "") while a gate is open, else None."""
    if not os.path.exists(gate_path()):
        return None
    return len(gate_blockers()), (retention_reasons() or [""])[0]


def guard():
    if os.path.isfile(fb_afk_contract.contract_path()) or away_flags():
        say("fb-afk-return: away mode is still active; run fb_afk_return.py before ordinary captain work")
        return 3
    if not os.path.exists(gate_path()):
        return 0
    if gate_blockers():
        say("fb-afk-return: return catch-up is pending; remediate or durably reclassify every listed blocker, then run fb_afk_return.py check")
        print_blockers(gate_blockers())
    else:
        say("fb-afk-return: return catch-up is pending with no open blocker; clear the retention reason below, then run fb_afk_return.py check")
        for text in retention_reasons() or ["the durable gate recorded no retention reason"]:
            say("catch-up retained: " + text)
    return 4


# ---------------------------------------------------------------- the records of the crew

def load_state():
    try:
        return fb_common.load()
    except (OSError, fb_common.FirstboatError):
        return None


def away_flags():
    """[(project, time it began or "")] of every away.md, the laptop crew's away flag. One that cannot be read counts."""
    import fc_decisions
    found = []
    for project in fb_task.laptop_projects(load_state() or {"projects": {}}):
        try:
            flag = fc_decisions.read_away(fc_decisions.away_path(project["path"]))
        except fc_decisions.DecisionError:
            flag = ("", "")
        if flag is not None:
            found.append((project, flag[0]))
    return found


def window_start_epoch():
    """When the away window began: the gate's row, else the standing record, else the oldest away flag, else None."""
    epoch = gate_epoch("window", "contract")
    if epoch is None and os.path.isfile(fb_afk_contract.contract_path()):
        epoch = record_epoch(fb_afk_contract.contract_path())
    if epoch is None:
        times = [when for _project, when in away_flags() if when]
        with contextlib.suppress(ValueError, OverflowError):
            epoch = int(time.mktime(time.strptime(min(times), "%Y-%m-%d %H:%M"))) if times else None
    return epoch


def record_epoch(path):
    try:
        value = fb_afk_contract.read_field(path, "entered_epoch")
    except (OSError, UnicodeDecodeError, fb_afk_contract.ContractError):
        return None
    return int(value) if re.fullmatch(r"[0-9]+", value) else None


def record_valid(path):
    try:
        fb_afk_contract.validate(path)
        return True
    except (OSError, UnicodeDecodeError, fb_afk_contract.ContractError) as error:
        say("fb-afk-return: %s" % error)
        return False


class Crew:
    """One read of everything the brief is made of. unreadable: the first record that could not be read, or ""."""

    def __init__(self):
        import fc_decisions
        self.unreadable, self.held_trouble = "", ""
        self.state = load_state()
        if self.state is None:
            self.unreadable = fb_common.state_path()
            self.state = {"projects": {}, "tasks": [], "boats": [], "decisions": [], "settings": {}}
        self.projects = fb_task.laptop_projects(self.state)
        self.rows, self.decisions = [], []   # [(project, crew.md row)], [(project, decisions.md row)]
        for project in self.projects:
            crew = os.path.join(project["path"], ".firstclaude", "crew.md")
            if os.path.exists(crew):
                try:
                    self.rows += [(project, row) for row in fb_task.read_crew(project["path"])]
                except Exception:   # noqa: BLE001 - whatever is wrong with the table, the gate names the file
                    self.unreadable = self.unreadable or crew
            path = fc_decisions.path_of(project["path"])
            if os.path.exists(path):
                try:
                    self.decisions += [(project, row) for row in fc_decisions.load(path)[2]]
                except fc_decisions.DecisionError as error:
                    self.held_trouble = self.held_trouble or "%s: %s" % (path, clean_field(error.message))
        self.backlog = self.held_backlog()
        self.mates = self.secondmates()

    def held_backlog(self):
        """The tasks of data/backlog.md that are held for the captain."""
        import fc_captain_hold
        import fc_home
        import fc_tasks_axi
        path = fc_home.Home().backlog
        if not os.path.lexists(path):
            return []
        try:
            return [(row["id"], clean_field(fc_captain_hold.reason_decode(row["hold_reason"] or ""))) for row in fc_tasks_axi.listing(path)
                    if row["held"] and row["state"] != "done" and fc_captain_hold.captains(row)]
        except (OSError, UnicodeError, fc_home.Refused) as error:
            self.held_trouble = self.held_trouble or "%s: %s" % (path, clean_field(error))
            return []

    def secondmates(self):
        """[(name, its status file, [(key, verb, note)] still open)]."""
        import fc_home
        import fc_parent_channel
        found = []
        for path in sorted(glob.glob(os.path.join(glob.escape(fc_home.Home().state), "*.status"))):
            name = os.path.basename(path)[:-len(".status")]
            try:
                if not fc_home.regular(path):   # a link or a folder: not followed, and never shown
                    raise OSError("not a regular file")
                found.append((name, path, [row[:3] for row in fc_parent_channel.fold(path)]))
            except (OSError, UnicodeDecodeError):
                self.unreadable = self.unreadable or path
        return found

    def laptop_open(self, project, slug):
        return any(row["task"] == slug and row["state"] in ("open", "held") for one, row in self.decisions if one is project)

    def blockers(self):
        """["blocker", task, key, summary] of each task that cannot go on and waits for firstboat, not for the captain."""
        found = []
        for task in self.state["tasks"]:
            slug = task["slug"]
            if task["state"] not in ("sent", "working", "question") or any(
                    row["task"] == slug and row["state"] == "open" for row in self.state["decisions"]):
                continue
            boat = fb_common.task_boat(self.state, slug)
            if boat is None:
                found.append(["blocker", slug, "boat-gone", "the task is %s and its boat is gone" % task["state"]])
            elif boat["state"] == "stopped":
                found.append(["blocker", slug, "boat-stopped", "the task is %s and %s is stopped" % (task["state"], boat["name"])])
            elif task["state"] == "question":
                found.append(["blocker", slug, "question", "a question of %s waits for an answer (fb_crew.py read)" % boat["name"]])
        for project, row in self.rows:
            if row["state"] == "orphaned" and not self.laptop_open(project, row.get("task")):
                found.append(["blocker", row.get("task", ""), "orphaned", "its crewmate %s in %s is gone" % (row.get("crewmate") or "-", project["name"])])
        for name, _path, rows in self.mates:
            found += [["blocker", name, key, clean_field(note)] for key, verb, note in rows if verb == "blocked"]
        return found

    def outcomes(self, since):
        """[(task, text)]: what the records say was done since then, oldest first for each task."""
        start = fb_common.stamp(since) if since is not None else "9999"
        found = []
        for task in self.state["tasks"]:
            for line in task.get("history") or []:
                if line[:19] >= start:
                    found.append((task["slug"], line[20:]))
        import fc_watch
        for project, row in self.rows:
            folder = os.path.join(project["path"], ".firstclaude")
            for line in fc_watch.history_of(folder, row.get("task", "")):
                when = fc_watch.HISTORY_TIME.match(line)
                if when and when.group(1) >= start[:16]:    # History has minutes only
                    found.append((row.get("task", ""), line[len(when.group(0)):].strip()))
        closed = [(row, row.get("answered", ""), start) for row in self.state["decisions"]]
        closed += [(row, row.get("closed", ""), start[:16]) for _project, row in self.decisions]
        for row, when, after in closed:
            if when >= after and str(row.get("answer", "")).startswith(AWAY_ACTION_MARKER):
                found.append((row.get("task") or row["id"], row["answer"]))
        return found


# ---------------------------------------------------------------- supervisor health, read before anything is shut down

def file_age(path, now):
    try:
        return max(0, int(now - os.path.getmtime(path)))
    except OSError:
        return None


def watch_targets():
    """[(name, fc_autoarm target, the file its watcher writes at each look)] of every watcher that has something to watch."""
    import fc_autoarm
    found = []
    if fc_autoarm.boats_open():
        found.append(("the boats", fc_autoarm.Target("boats", fb_common.home()), os.path.join(fb_common.home(), "watch.json")))
    for project in fb_task.laptop_projects(load_state() or {"projects": {}}):
        folder = os.path.join(project["path"], ".firstclaude")
        try:
            is_open = fc_autoarm.crew_open(project["path"])
        except Exception:   # noqa: BLE001 - an unreadable crew.md is named by the status scan
            is_open = False
        if is_open:
            found.append((project["name"], fc_autoarm.Target("crew", folder, project["path"]), os.path.join(folder, "watch-state.json")))
    return found


def health_snapshot(evidence):
    import fc_autoarm
    now, gaps, notes, watched = time.time(), [], [], 0
    for name, target, beat in watch_targets():
        watched += 1
        if target.holder()[0]:
            continue
        claim, age = fc_autoarm.read_claim(target), file_age(beat, now)
        if claim and not claim.get("open") and age is not None and age < RETURN_GRACE:
            notes.append("a wake was being handled at return (the watcher of %s had just ended with an event); not a gap" % name)
            continue
        gaps.append("GAP: the watcher of %s was not running at return" % name)
        if age is not None and age >= RETURN_GRACE:
            gaps.append("GAP: the watcher beat of %s was %ds old at return (grace %ds)" % (name, age, RETURN_GRACE))
    if os.path.isfile(fb_afk_start.wedge_path()):
        with contextlib.suppress(OSError, UnicodeDecodeError):
            gaps.append("delivery wedged: " + fb_common.read_text(fb_afk_start.wedge_path()).split("\n")[0])
    if not gaps:
        gaps = ["supervision ran with no detected gap (every watcher that had work to watch was alive at return)" if watched
                else "no detected gap: nothing was left to watch at return"]
    evidence.add("health", "\n".join(gaps + notes))


# ---------------------------------------------------------------- the return brief

def format_duration(seconds):
    if seconds >= 3600:
        return "%dh%02dm" % (seconds // 3600, seconds % 3600 // 60)
    return "%dm" % (seconds // 60) if seconds >= 60 else "%ds" % seconds


def archived_record(epoch):
    path = os.path.join(fb_afk_contract.archive_dir(), "%d.afk-contract" % epoch) if epoch is not None else ""
    return path if path and os.path.isfile(path) else ""


def superseded_records(epoch):
    return sorted(glob.glob(os.path.join(glob.escape(fb_afk_contract.archive_dir()), "%d-superseded-*.afk-contract" % epoch)))


def words_lines(record, superseded=""):
    try:
        words = fb_afk_contract.read_words(record)
    except (OSError, UnicodeDecodeError, fb_afk_contract.ContractError):
        return ["  your words are unreadable in %s; catch-up stays gated until the record is restored" % record]
    if not words:
        return []
    head = "  your words superseded at %s:" % superseded if superseded else "  your words at entry:"
    return [head] + ["    " + line for line in (words[:-1] if words.endswith("\n") else words).split("\n")]


def section(title, lines):
    return [title] + (lines or ["  (nothing)"])


def render_return_brief(crew, evidence, blockers, since, escalations):
    now = int(time.time())
    window = " (away %s -> %s, %s)" % (fb_afk_contract.iso(since), fb_afk_contract.iso(now), format_duration(max(0, now - since))) if since is not None else ""
    out = ["=== Return brief%s ===" % window]

    # 1. health, first, always.
    out.append("Supervisor health:")
    out += ["  - " + text for text in evidence.texts("health")]
    out += ["  - " + text for text in evidence.texts("lifecycle") if text.startswith(RECORD_TROUBLE)]

    # 2. the captain's instructions, verbatim, then the account.
    out.append("Your instructions:")
    outcomes, record = crew.outcomes(since), archived_record(since)
    if record:
        words = []
        for path in superseded_records(since):
            stamp = re.search(r"-superseded-([0-9]+)", os.path.basename(path))
            words += words_lines(path, fb_afk_contract.iso(int(stamp.group(1))) if stamp else "unknown")
        words += words_lines(record)
        out += words or ["  (no away instructions recorded)"]
        acted = [row for row in outcomes if row[1].startswith(AWAY_ACTION_MARKER)]
        out += ["  the away session acted on them:"] + ["    - %s: %s" % row for row in acted] if acted else ["  the away session took no action under them."]
    else:
        out.append("  (no away-posture record for this window; away flag only)")

    # 3. waiting on the captain.
    waiting = ["  - %s %s: %s" % (row["id"], row["task"] or "-", clean_field(row["question"])) for row in crew.state["decisions"] if row["state"] == "open"]
    waiting += ["  - %s %s (%s, %s): %s" % (row["id"], row["task"] or "-", project["name"], row["state"], row["question"])
                for project, row in crew.decisions if row["state"] in ("open", "held")]
    waiting += ["  - %s: held in the backlog: %s" % row for row in crew.backlog]
    for task in crew.state["tasks"]:
        if task["state"] == "checked" and not fb_task.is_over(task):
            pull = (task.get("pull_request") or {}).get("url") if fb_task.pr_open(task) else ""
            waiting.append("  - %s: %s" % (task["slug"], "your merge on GitHub: %s" % pull if pull else "checked, waits for your yes to land"))
    waiting += ["  - %s [key=%s] needs your decision: %s" % (name, key, clean_field(note))
                for name, _path, rows in crew.mates for key, verb, note in rows if verb == "needs-decision"]
    if crew.held_trouble:
        waiting.append("  held listing unavailable: %s; catch-up stays gated" % crew.held_trouble)
    if escalations:
        waiting += ["  escalated by the away session:"] + ["    - %s: %s" % (note["at"], clean_field(note["text"])) for note in escalations]
    out += section("Waiting on you:", waiting)

    # 4. tried and failed, or could not be fixed.
    failed = ["  - %s [key=%s] still blocked, firstboat remediates before ordinary work: %s" % tuple(row[1:]) for row in blockers]
    if since is not None:
        failed += ["  - %s: dropped%s" % (slug, text.partition("-> dropped")[2]) for slug, text in outcomes if "-> dropped" in text]
    import fc_home
    import fc_parent_channel
    for name, path, _rows in crew.mates:
        lines = [line for line in fc_home.lines(path) if line.strip()]
        if lines and fc_parent_channel.verb(lines[-1]) == "failed":
            failed.append("  - %s: %s" % (name, clean_field(lines[-1])))
    out += section("Tried and failed, or could not be fixed:", failed)

    # 5. landed, cleanup due. It never holds the gate.
    landed = []
    for task in crew.state["tasks"]:
        boat = fb_common.task_boat(crew.state, task["slug"]) if task["state"] == "landed" else None
        if boat:
            landed.append("  - %s: landed and %s is still there; `fb_boat.py clean` deletes it once catch-up clears" % (task["slug"], boat["name"]))
    import fc_watch
    for project, row in crew.rows:
        folder = fc_watch.resolve_worktree(project["path"], row.get("worktree", "")) if row["state"] == "landed" else None
        if folder and os.path.isdir(folder):
            landed.append("  - %s: landed and its worktree in %s is still there; `fb_task.py board` removes it once catch-up clears"
                          % (row.get("task", ""), project["name"]))
    out += section("Landed, cleanup due:", landed)

    # 6. handled while away.
    out.append("Handled while away:")
    out.append("  %d outcome(s) handled by the away session (%d routine, %d escalated above)" % (len(outcomes) + len(escalations), len(outcomes), len(escalations)))
    out += ["  the latest routine ones:"] + ["    - %s: %s" % row for row in outcomes[-5:]] if outcomes else ["  (no routine outcomes recorded for this window)"]

    # 7. cost.
    live = sum(1 for task in crew.state["tasks"] if not fb_task.is_over(task) and task["state"] != "waiting")
    live += sum(1 for _project, row in crew.rows if row["state"] in ("sent", "working"))
    cost = "Cost: %d outcome(s) recorded (%d routine, %d captain); %d task(s) live at return." % (len(outcomes) + len(escalations), len(outcomes), len(escalations), live)
    if since is not None and crew.state["boats"]:
        dollars, hours, missing = fb_money.total(fb_money.pieces(crew.state, now), since, now)
        cost += " Rented boats in this window: %s, %.1f boat hours." % (fb_money.money(dollars, missing), hours)
    out.append(cost)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the reconcile

def retained_record(evidence):
    """The path of a live record that an earlier call found damaged or gone: it stays required until it is there and valid."""
    for text in evidence.texts("lifecycle"):
        found = re.fullmatch(r"away-posture record (?:unreadable|missing): (.*); catch-up stays gated", text)
        if found:
            return found.group(1)
    return ""


def drain_queues(evidence, projects):
    """Every wake row not yet handled, as evidence. The acknowledgement commands for whoever handles them, or None when a queue failed."""
    commands, failed = [], False
    where = [("--boats", fb_common.home(), "")]
    where += [('--repo "%s"' % one["path"], os.path.join(one["path"], ".firstclaude"), one["name"] + " ") for one in projects]
    for option, folder, name in where:
        if not os.path.isfile(fb_wake.path_of(folder)):
            continue
        try:
            rows = fb_wake.drain(folder, ACTOR)["rows"]
        except (OSError, fb_common.FirstboatError) as error:
            say("fb-afk-return: %s" % error)
            failed = True
            continue
        for row in rows:
            if not escalation_row(row):   # the brief shows those in full
                evidence.add("wake", "%s%s %d %s %s %s" % (name, row["time"], row["seq"], row["kind"], row["key"], row["payload"][:WAKE_CHARS]))
        if rows:
            commands.append("WAKE_ACK_REQUIRED: after handling completes, run fb_wake.py ack %s --actor %s %s"
                            % (option, ACTOR, " ".join("--seq %d" % row["seq"] for row in rows)))
    if failed:
        evidence.add("lifecycle", DRAIN_FAILED)
        return None
    evidence.remove("lifecycle", DRAIN_FAILED)
    return commands


def escalation_row(row):
    if row["kind"] != "note":
        return False
    try:
        return json.loads(row["payload"]).get("source") == fb_afk_start.SOURCE
    except (ValueError, AttributeError):
        return False


def check_records(evidence, contract):
    """The record of this window, archived or still live, and every replaced one must be readable. False keeps the gate."""
    good, live = True, fb_afk_contract.contract_path()
    if os.path.isfile(live):
        if record_valid(live):
            evidence.remove("lifecycle", "away-posture record unreadable:")
            return True
        evidence.add("lifecycle", "away-posture record unreadable: %s; catch-up stays gated" % live)
        return False
    if contract is None:
        return True
    archived = archived_record(contract)
    if not archived or not record_valid(archived):
        evidence.add("lifecycle", "archived away-posture record %s for entered_epoch %d; catch-up stays gated" % ("unreadable" if archived else "missing", contract))
        good = False
    else:
        for prefix in ("away-posture record unreadable:", "archived away-posture record missing", "archived away-posture record unreadable"):
            evidence.remove("lifecycle", prefix)
    for path in dict.fromkeys(evidence.superseded() + superseded_records(contract)):
        for word in ("missing", "unreadable"):
            evidence.remove("lifecycle", "superseded away-posture record %s: %s; catch-up stays gated" % (word, path))
        there = os.path.isfile(path)
        if there and record_valid(path):
            evidence.drop_superseded(path)
            continue
        evidence.keep_superseded(path)
        evidence.add("lifecycle", "superseded away-posture record %s: %s; catch-up stays gated" % ("unreadable" if there else "missing", path))
        good = False
    return good


def publish(text):
    """False when nobody can have read it."""
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
        return True
    except (OSError, ValueError):
        sys.stdout = open(os.devnull, "w", encoding="utf-8")   # so that the end of the program does not try it again
        return False


def return_reconcile(window, contract):
    evidence, good = Evidence(), True
    if not evidence.texts("health"):   # a repeated begin or check keeps the first look
        health_snapshot(evidence)

    retained = retained_record(evidence)
    if retained:
        there = os.path.isfile(retained)
        epoch = record_epoch(retained) if there and record_valid(retained) else None
        for word in ("missing", "unreadable"):
            evidence.remove("lifecycle", "away-posture record %s: %s; catch-up stays gated" % (word, retained))
        if epoch is None:
            evidence.add("lifecycle", "away-posture record %s: %s; catch-up stays gated" % ("unreadable" if there else "missing", retained))
            good = False
        else:
            window = contract = epoch
            write_gate("stopping-and-draining", window, contract, evidence.rows)

    evidence.remove("lifecycle", STOP_FAILED)
    if os.path.isfile(fb_afk_contract.contract_path()) or away_flags():
        if fb_afk_launch.main(["stop"]):
            evidence.add("lifecycle", STOP_FAILED)
            good = False

    crew = Crew()
    commands = drain_queues(evidence, crew.projects)
    good = commands is not None and good
    good = check_records(evidence, contract) and good

    with contextlib.suppress(FileNotFoundError):   # what the shutdown could not deliver
        evidence.add("escalation", fb_common.read_text(fb_afk_start.buffer_path()))
    try:
        escalations = fb_afk_start.delivered(window)
        evidence.remove("lifecycle", "outcome store unreadable")
    except (OSError, fb_common.FirstboatError) as error:
        escalations, good = [], False
        evidence.add("lifecycle", "outcome store unreadable, catch-up stays gated: %s" % error)
    evidence.remove("lifecycle", "status file unreadable:")
    if crew.unreadable:
        evidence.add("lifecycle", "status file unreadable: %s; catch-up stays gated" % crew.unreadable)
        good = False
    evidence.remove("lifecycle", "held set unreadable:")
    if crew.held_trouble:
        evidence.add("lifecycle", "held set unreadable: %s; catch-up stays gated" % crew.held_trouble)
        good = False

    blockers = crew.blockers()
    evidence.remove("lifecycle", PUBLISH_FAILED)
    shown = publish(render_return_brief(crew, evidence, blockers, window, escalations))
    if good and not blockers and shown:
        shown = publish("".join("catch-up %s: %s\n" % tuple(row[1:]) for row in evidence.rows if row[0] == "evidence"))
    if not shown:
        evidence.add("lifecycle", PUBLISH_FAILED)
    if not good or blockers or not shown:
        write_gate("blocked", window, contract, evidence.rows + blockers)
        say("fb-afk-return: catch-up must finish before the captain request")
        for row in evidence.rows:
            if row[0] == "evidence":
                say("catch-up %s: %s" % tuple(row[1:]))
        print_blockers(blockers)
        say("fb-afk-return: handle each blocker now, or reclassify it by putting it to the captain as a decision for that task (fb_task.py ask, "
            "fc_decisions.py add; a secondmate's with resolved [key=...]), then run fb_afk_return.py check")
        return 3

    for command in commands:
        say(command)
    for note in escalations:   # told now: answered, so that the mailbox does not show them as waiting
        with contextlib.suppress(OSError, fb_common.FirstboatError):
            fb_inbox.reply(fb_common.home(), note["id"], "shown in the return brief")
    fb_afk_start.remove(gate_path())
    fb_afk_start.clear_stale_artifacts()
    publish("fb-afk-return: catch-up clear; ordinary captain work may proceed\n")
    return 0


def begin():
    with fb_common.locked(gate_path()):
        window, contract = window_start_epoch(), gate_epoch("contract")
        if contract is None and os.path.isfile(fb_afk_contract.contract_path()):
            contract = record_epoch(fb_afk_contract.contract_path())
        write_gate("stopping-and-draining", window, contract, Evidence().rows)   # fail closed before anything is changed
        return return_reconcile(window, contract)


def usage():
    return __doc__[__doc__.index("Usage:"):__doc__.index("THE RETURN BRIEF")]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    mode = argv[0] if argv else "begin"
    if mode in ("-h", "--help", "help") or "--help" in argv:
        sys.stdout.write(usage())
        return 0
    try:
        if len(argv) < 2:
            if mode in ("begin", "check"):
                return begin()
            if mode == "guard":
                return guard()
            if mode == "catchup-summary":
                found = catchup_summary()
                if found:
                    sys.stdout.write("%d\t%s\n" % found)
                return 0 if found else 1
    except (OSError, UnicodeDecodeError, fb_common.FirstboatError) as error:
        say("fb-afk-return: %s" % error)
        return 1
    sys.stderr.write(usage())
    return 2


if __name__ == "__main__":
    sys.exit(main())
