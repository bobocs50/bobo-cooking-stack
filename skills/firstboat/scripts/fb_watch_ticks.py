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

fb_watch_ticks.py - what firstmate's watcher does by the clock and firstboat's two watchers now do too (firstmate: bin/fm-watch.sh, its
open_decision_reminder_tick, captain_hold_due_tick, progress_orphans_enqueue, the heartbeat and the check cadence).

No command of its own: fb_watch.py calls boats() and fc_watch.py calls crew() once in every sample. Each returns the lines that wake
firstboat, [] for none. Every line is by then a row in the wake queue (fb_wake.py, kind check), so a lost wake-up loses nothing:

  check: open decision overdue: <task> key=<key> age=<seconds>s       config/open-decision-reminders
  check: captain hold <task> recheck due <YYYY-MM-DD>                 config/open-decision-reminders
  check: usage-warner: <window> at <n>% (>=<m>%)                      config/usage-warner (fb_usage_warner.py)
  check: progress-orphan <id> <reason>                                config/progress-sweep (fb_progress_sweep.py)
  check: progress-sweep failed: <why>, check: <part> failed: <why>    a part that cannot do its work says so, once

The files are in config/ of firstboat's folder (FIRSTBOAT_HOME, else ~/.claude/firstboat); an empty file switches its part on. All are
off when absent, and then nothing is read, run or written. They hold for the boats and for every laptop project.

REMINDERS. An open decision older than FB_OPEN_DECISION_OVERDUE_SECS (1800) is told again; repeats start at that delay, double after each
repeat and stay at FB_OPEN_DECISION_BACKOFF_MAX_SECS (14400). At most the oldest due one per sample and place. Both settings are whole
numbers of at most nine digits, the second at least the first; anything else refuses the tick rather than making an endless loop.
.open-decision-reminders keeps <task> TAB <key> TAB <opened> TAB <last reminder> TAB <next delay>, so a restart keeps the pace. An
answered decision loses its row at the next sample; asked again it is a new one. What counts as an open decision:
  boats    each open row of state.json, and a crewmate's question that firstboat has neither answered nor put to the owner
  crew     each open row of decisions.md, and what the secondmates still have open in <home>/state/*.status
Exempt: a decision while the owner is away, one in state held, one the owner put off (open with a note in Answer), a task whose status
log declares a wait, a task held for the captain in the backlog, and a relayed captain-hold- key until its [until=] date (00:00 UTC).
A hold of the home's own data/backlog.md with a hold-until date wakes once when that date arrives; the backlog is read at most every five
minutes for it.

HEARTBEAT. The sweep runs every FB_HEARTBEAT seconds (600), doubled after each quiet run up to FB_HEARTBEAT_MAX (7200). An orphan, or any
other event of the watcher, sets the pace back. An orphan is queued once; while it stays one it wakes again at every heartbeat. The
sweep is a process of its own, ended after FB_PROGRESS_SWEEP_TIMEOUT_SECS (20).

Different from firstmate: a part that fails is told once and the watcher goes on (firstmate's ends), because this watcher also keeps the
boats alive; the status logs are read whole, without firstmate's byte cursors; times are kept as text, not as a file's mtime.
Python 3, standard library only.
"""

import calendar
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_progress_sweep  # noqa: E402
import fb_usage_warner  # noqa: E402
import fb_wake  # noqa: E402
from fb_common import FirstboatError  # noqa: E402

CAPTAIN_HOLD_DUE_READ_SECS = 300
DATE = re.compile(r"[0-9]{4}-[01][0-9]-[0-3][0-9]")


class TickError(Exception):
    """A part cannot do its work; the text says why."""


def config_on(name):
    return os.path.exists(os.path.join(fb_common.home(), "config", name))


def seconds(name, default):
    """A positive whole number from the environment, else the default."""
    text = os.environ.get(name, "")
    return int(text) if re.fullmatch(r"0*[1-9][0-9]{0,8}", text) else default


def read_number(path):
    try:
        text = fb_common.read_text(path).strip()
    except (OSError, UnicodeDecodeError):
        return 0
    return int(text) if re.fullmatch(r"[0-9]{1,12}", text) else 0


def utc_midnight(date):
    try:
        return calendar.timegm(time.strptime(date, "%Y-%m-%d"))
    except ValueError:
        return None


# ---------------------------------------------------------------- open-decision reminders

class Decision(object):
    """One open decision: when it was opened (None: unknown) and exempt(), asked only when a reminder would be due."""

    def __init__(self, task, key, opened, exempt=lambda: False):
        self.task, self.key, self.opened, self.exempt = task or "-", key, opened, exempt


def reminder_settings():
    values = []
    for name, default in (("FB_OPEN_DECISION_OVERDUE_SECS", "1800"), ("FB_OPEN_DECISION_BACKOFF_MAX_SECS", "14400")):
        text = os.environ.get(name) or default
        if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
            raise TickError("invalid open-decision reminder settings")
        values.append(int(text))
    if values[1] < values[0]:
        raise TickError("open-decision backoff cap is below threshold")
    return values


def ledger_rows(path):
    """{(task, key, opened): (last, delay)}; a damaged row is left out."""
    if os.path.islink(path) or (os.path.exists(path) and not os.path.isfile(path)):
        raise TickError("%s is not a plain file" % path)
    try:
        lines = fb_common.read_text(path).splitlines()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as error:
        raise TickError("cannot read %s: %s" % (path, error))
    found = {}
    for line in lines:
        cells = line.split("\t")
        if len(cells) == 5 and re.fullmatch(r"[0-9]{1,12}", cells[2]) and re.fullmatch(r"[0-9]{1,12}", cells[3]) and re.fullmatch(r"[0-9]{1,9}", cells[4]):
            found.setdefault((cells[0], cells[1], int(cells[2])), (int(cells[3]), int(cells[4])))
    return found


def open_decision_reminder_tick(folder, decisions, now, queue=None):
    """Queue at most the oldest due decision; folder keeps the ledger, queue (default: folder) takes the row. Returns its line or ""."""
    threshold, cap = reminder_settings()
    ledger = os.path.join(folder, ".open-decision-reminders")
    old = ledger_rows(ledger)
    now, rows, due, reason = int(now), {}, None, ""
    for one in decisions:
        if one.opened is None:
            continue
        ident = (fb_wake.clean(one.task), fb_wake.clean(one.key), int(one.opened))
        last, delay = old.get(ident, (0, threshold))
        delay = min(max(delay, threshold), cap)
        rows[ident] = (last, delay)
        if now - ident[2] < threshold or (last and now - last < delay) or one.exempt():
            continue
        if due is None or ident[2] < due[2]:
            due = ident
    if due:
        last, delay = rows[due]
        reason = "check: open decision overdue: %s key=%s age=%ds" % (due[0], due[1], now - due[2])
        fb_wake.append(queue or folder, "check", "open-decision:%s:%s" % due[:2], reason, now)
        rows[due] = (now, min(delay * 2, cap) if last else delay)
    if rows != old:
        fb_common.write_text(ledger, "".join("%s\t%s\t%d\t%d\t%d\n" % (ident + rows[ident]) for ident in rows))
    return reason


def boat_decisions(state):
    """The open decisions of the boats' side."""
    import fb_afk_contract
    away = fb_afk_contract.away_caps() is not None
    asked = [row for row in state["decisions"] if row.get("state") == "open"]
    found = [Decision(row.get("task"), row["id"], fb_progress_sweep.epoch(row.get("asked")), lambda: away) for row in asked]
    for task in state["tasks"]:
        if task["state"] == "question" and not any(row.get("task") == task["slug"] for row in asked):
            since = [line for line in task.get("history") or [] if "-> question" in line]
            found.append(Decision(task["slug"], "question", fb_progress_sweep.epoch(since[-1]) if since else None))
    return found


def repo_decisions(repo):
    """The open decisions of a laptop project. "held" was noted for a user who is away; a note in Answer is the user's "later"."""
    import fc_decisions
    try:
        rows = fc_decisions.load(fc_decisions.path_of(repo))[2]
    except fc_decisions.DecisionError:
        return []

    def away():
        try:
            return fc_decisions.read_away(fc_decisions.away_path(repo)) is not None
        except fc_decisions.DecisionError:
            return True
    return [Decision(row["task"], row["id"], fb_progress_sweep.epoch(row["asked"]), away) for row in rows if row["state"] == "open" and not row["answer"]]


def open_decision_hold_deferred(until, now):
    """True while a relayed captain hold stays exempt: undated, or before 00:00 UTC on its date. A malformed date re-arms it."""
    if until == "-":
        return True
    rearm = utc_midnight(until) if DATE.fullmatch(until) else None
    return rearm is not None and now < rearm


def home_decisions(home, now):
    """What the status logs of this home still hold open, its own outbound parent channel left out."""
    import fc_captain_hold
    import fc_parent_channel
    exclude = fc_parent_channel.destination(home.path)[1]

    def exempt(path, task, key, until):
        if key.startswith("captain-hold-") and open_decision_hold_deferred(until, now):
            return True
        if fb_progress_sweep.declared_wait(path):
            return True
        try:
            return fc_captain_hold.open_call(home, task)["open"]
        except fc_captain_hold.Refused:
            return False       # a hold that cannot be proven is no hold
    found = []
    for path in sorted(glob.glob(os.path.join(glob.escape(home.state), "*.status"))):
        if exclude and os.path.abspath(path) == os.path.abspath(exclude):
            continue
        task = os.path.basename(path)[:-len(".status")]
        for key, _, _, _, opened, until in fc_parent_channel.fold_timed(path):
            found.append(Decision(task, key, opened, lambda path=path, task=task, key=key, until=until: exempt(path, task, key, until)))
    return found


# ---------------------------------------------------------------- captain holds whose date has arrived

def captain_hold_due_tick(home, queue, now):
    """The lines of the holds in data/backlog.md whose hold-until date arrived; each (task, date) once, over restarts too."""
    import fc_tasks_axi
    now = int(now)
    checked = os.path.join(home.state, ".captain-hold-due-checked")
    last = read_number(checked)
    if last and 0 <= now - last < CAPTAIN_HOLD_DUE_READ_SECS:
        return []
    ledger = os.path.join(home.state, ".captain-hold-due")
    try:
        old = fb_common.read_text(ledger).splitlines()
    except FileNotFoundError:
        old = []
    fb_common.write_text(checked, "%d\n" % now)      # a failed read counts as an attempt
    try:
        items = fc_tasks_axi.listing(home.backlog)
    except (fc_tasks_axi.Refused, OSError, UnicodeError):
        return []
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    kept = ["%s\t%s" % (row["id"], row["hold_until"]) for row in items if row["state"] != "done" and row["hold_kind"] == "captain"
            and DATE.fullmatch(row["hold_until"]) and row["hold_until"] <= today]
    said = []
    for pair in kept:
        if pair not in old:
            task, until = pair.split("\t")
            said.append("check: captain hold %s recheck due %s" % (task, until))
            fb_wake.append(queue, "check", "captain-hold-due:%s:%s" % (task, until), said[-1], now)
    if kept != old:
        fb_common.write_text(ledger, "".join(pair + "\n" for pair in kept))
    return said


# ---------------------------------------------------------------- the heartbeat and its sweep

def progress_orphans_enqueue(folder, argv, now):
    """Run the sweep and queue each orphan once. Returns the line that wakes, "" when there is nothing to report."""
    queued = set(row["key"] for row in fb_wake.read_rows(folder) if row["kind"] == "check")
    bound = seconds("FB_PROGRESS_SWEEP_TIMEOUT_SECS", 20)
    code, out, err = fb_usage_warner.fm_run_timed(bound, [sys.executable, os.path.join(HERE, "fb_progress_sweep.py")] + argv)
    if code != 0:
        why = "timed out after %ds" % bound if code == 124 else ((err.strip() or out.strip()).splitlines() or ["exit %s" % code])[-1]
        reason = "check: progress-sweep failed: %s" % why
        if "progress-sweep-error" not in queued:
            fb_wake.append(folder, "check", "progress-sweep-error", reason, now)
        return reason
    lines = []
    for row in out.splitlines():
        verdict, ident, why = (row.split("\t") + ["", ""])[:3]
        if verdict != "orphan" or not ident:
            continue
        lines.append("check: progress-orphan %s %s" % (ident, why))
        if fb_wake.clean("progress-orphan:" + ident) not in queued:
            fb_wake.append(folder, "check", "progress-orphan:" + ident, lines[-1], now)
    return lines[0] + (" (+%d more)" % (len(lines) - 1) if lines[1:] else "") if lines else ""


def heartbeat_tick(folder, argv, now):
    """The sweep when its time has come: "" when it is not due or found nothing."""
    last_path, streak_path = os.path.join(folder, ".last-heartbeat"), os.path.join(folder, ".heartbeat-streak")
    if not os.path.exists(last_path):
        fb_common.write_text(last_path, "%d\n" % now)      # the first sweep comes one heartbeat after the start
        return ""
    streak = read_number(streak_path)
    wait = min(seconds("FB_HEARTBEAT", 600) * 2 ** min(streak, 12), seconds("FB_HEARTBEAT_MAX", 7200))
    if 0 <= now - read_number(last_path) < wait:
        return ""
    reason = progress_orphans_enqueue(folder, argv, now)
    fb_common.write_text(last_path, "%d\n" % now)
    fb_common.write_text(streak_path, "%d\n" % (0 if reason else streak + 1))
    return reason


def evidence(folder, lines):
    """What a `check` event carries: the lines, and the keys of the rows they are in the queue, by which the supervision host finds them."""
    try:
        rows, claims = fb_wake.read_rows(folder), fb_wake.read_claims(folder)
    except (FirstboatError, OSError):
        rows, claims = [], {}    # a damaged queue is told by the next drain
    return {"lines": lines, "keys": [row["key"] for row in rows if row["kind"] == "check" and str(row["seq"]) not in claims]}


def something_happened(folder):
    """Another event of the watcher sets the heartbeat back to its base pace."""
    path = os.path.join(folder, ".heartbeat-streak")
    if read_number(path):
        fb_common.write_text(path, "0\n")


# ---------------------------------------------------------------- the usage warning

def usage_tick(folder, now):
    """The usage check, at most every FB_CHECK_INTERVAL seconds for all watchers together."""
    if not fb_usage_warner.config_thresholds():
        return []
    path = os.path.join(fb_common.home(), ".last-check")
    if 0 <= now - read_number(path) < seconds("FB_CHECK_INTERVAL", 300):
        return []
    fb_common.write_text(path, "%d\n" % now)
    said = ["check: " + line for line in fb_usage_warner.action_check()]
    for line in said:
        fb_wake.append(folder, "check", "usage-warner", line, now)
    return said


# ---------------------------------------------------------------- the calls of the watchers

def guarded(folder, name, action, now):
    """The lines of one part. A failure becomes one line, told once until it changes; the watcher goes on."""
    path = os.path.join(folder, ".watch-ticks-failed")
    try:
        failed = json.loads(fb_common.read_text(path))
        failed = failed if isinstance(failed, dict) else {}
    except (OSError, ValueError):
        failed = {}
    try:
        found = action()
        said, why = ([found] if isinstance(found, str) else list(found)), ""
    except Exception as error:   # noqa: BLE001 - the watcher keeps the boats alive; no reminder may end it
        if isinstance(error, FirstboatError) and error.code == fb_common.LOCK_BUSY:
            return []            # another watcher is at it; the next sample tries again
        said, why = [], str(error) or type(error).__name__
    if why != failed.get(name, ""):
        try:
            if why:
                said = ["check: %s failed: %s" % (name, fb_common.scrub(why)[:300])]
                fb_wake.append(folder, "check", name + "-error", said[0], now)
            fb_common.write_text(path, json.dumps(dict(failed, **{name: why})) + "\n")
        except (FirstboatError, OSError):
            return []
    return [line for line in said if line]


def boats(looks, now=None):
    """Everything that is due for the boats. looks: {boat: working, idle, dead or unreadable}, as this sample saw them."""
    folder, now, said = fb_common.home(), time.time() if now is None else now, []
    if config_on("open-decision-reminders"):
        said += guarded(folder, "open-decision reminder check", lambda: open_decision_reminder_tick(folder, boat_decisions(fb_common.load()), now), now)
    said += guarded(folder, "usage check", lambda: usage_tick(folder, now), now)
    if config_on("progress-sweep"):
        said += guarded(folder, "progress sweep", lambda: heartbeat_tick(folder, ["--boats", "--looks", json.dumps(looks)], now), now)
    return said


def crew(repo, now=None):
    """Everything that is due for a laptop project, and for the home its firstboat works in."""
    folder, now, said = os.path.join(repo, ".firstclaude"), time.time() if now is None else now, []
    if config_on("open-decision-reminders"):
        said += guarded(folder, "open-decision reminder check", lambda: open_decision_reminder_tick(folder, repo_decisions(repo), now), now)
        said += guarded(folder, "captain-hold due check", lambda: home_ticks(folder, now), now)
    said += guarded(folder, "usage check", lambda: usage_tick(folder, now), now)
    if config_on("progress-sweep"):
        said += guarded(folder, "progress sweep", lambda: heartbeat_tick(folder, ["--repo", repo], now), now)
    return said


def home_ticks(folder, now):
    """The status logs and the dated holds of the home. Several projects' watchers share them, so one at a time."""
    import fc_home
    home = fc_home.Home()
    if not os.path.isdir(home.state) and not os.path.isfile(home.backlog):
        return []
    with fb_common.locked(os.path.join(home.state, ".watch-ticks"), wait=0):
        return [open_decision_reminder_tick(home.state, home_decisions(home, now), now, queue=folder)] + captain_hold_due_tick(home, folder, now)


# ---------------------------------------------------------------- is there a reason to go on watching?

def boats_keep():
    """True when no boat is left to watch and a part above still has something to look after."""
    sweep, remind = config_on("progress-sweep"), config_on("open-decision-reminders")
    if not (sweep or remind):
        return False
    import fb_task
    state = fb_common.load()
    return bool(sweep and any(not fb_task.is_over(task) for task in state["tasks"])
                or remind and any(row.get("state") == "open" for row in state["decisions"]))


def crew_keep(repo):
    """The same for a laptop project."""
    try:
        if config_on("progress-sweep"):
            source = fb_progress_sweep.Laptop(repo)
            if source.backlog or source.in_flight():
                return True
        return config_on("open-decision-reminders") and bool(repo_decisions(repo))
    except fb_progress_sweep.Unreadable:
        return True      # the sweep of the next heartbeat says what cannot be read
