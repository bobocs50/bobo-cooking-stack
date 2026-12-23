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

fb_inbox_watch.py - the watchers' part of the steering inbox: ring again until it is read, then escalate.
From bin/fm-watch.sh (inbox_steer_check, inbox_steer_escalate_unavailable). fb_task_inbox.py owns the ladder; this file asks it
what is due, looks at the crewmate, and rings or wakes firstboat. fb_watch.py calls check_boat for each running boat with an
unhandled message, fc_watch.py calls check_laptop for each open task.

A dead session is never typed into: its message is escalated at once. A busy one is deferred, at most FM_TASK_INBOX_BUSY_MAX
(2) due looks in a row, then escalated as stuck-busy; with the file <firstboat home>/config/task-inbox-busy-bound the limit is
FM_BUSY_TURN_MAX_SECS (3600) since the first of them instead. Every escalation goes to the wake queue first and is marked
second (Wake.mark), so a crash repeats one and never loses it.

A laptop crewmate has no screen a script can type into: a due ring is there the event `doorbell`, whose line firstboat sends with
SendMessage. So a re-ring costs firstboat a turn, where firstmate's watcher rings in silence.

A message whose doorbell cannot be rung is held (.steer-held.json in the watcher's folder says since when and why); raise_alarm
calls fb_wedge_alarm.py once it is held for FM_MAX_DEFER_SECS (300).

Python 3, standard library only.
"""

import contextlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # type: ignore[import-not-found]  # noqa: E402
import fb_send  # type: ignore[import-not-found]  # noqa: E402
import fb_task_inbox  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402
import fb_wedge_alarm  # type: ignore[import-not-found]  # noqa: E402
from fb_task_inbox import NotWritten  # type: ignore[import-not-found]  # noqa: E402

BUSY_TURN_MAX_SECS = "3600"
HELD = ".steer-held.json"


class Wake(object):
    """One wake for firstboat: reason, and mark(), to be called after the wake stands in the queue."""

    def __init__(self, reason, record, mark=lambda: None):
        self.reason, self.record, self.mark = reason, record, mark


# ---------------------------------------------------------------- held messages

def held_path(state):
    return os.path.join(state, HELD)


def read_held(state):
    """{task: {"record", "since", "why"}}; a damaged file is an empty one."""
    try:
        data = json.loads(fb_common.read_text(held_path(state)))
        return {task: row for task, row in data.items() if isinstance(row, dict) and isinstance(row.get("since"), (int, float))}
    except (OSError, ValueError, AttributeError):
        return {}


def write_held(state, held):
    if held:
        fb_common.write_text(held_path(state), json.dumps(held, sort_keys=True) + "\n")
    else:
        fb_task_inbox.drop(held_path(state))


def hold(state, task, record, why, now=None):
    """Note that this message could not be rung. Best-effort, as the alarm is: it never fails a send or a check."""
    with contextlib.suppress(OSError), fc_text.locked(held_path(state)):    # several boats are looked at, and told, at once
        held = read_held(state)
        row = held.get(task) or {"since": time.time() if now is None else now}
        held[task] = dict(row, record=os.path.basename(record), why=why)
        write_held(state, held)


def delivered(state, task):
    if task in read_held(state):
        with contextlib.suppress(OSError), fc_text.locked(held_path(state)):
            held = read_held(state)
            held.pop(task, None)
            write_held(state, held)


def raise_alarm(state, tasks, log, now=None):
    """The alarm for the longest held message among the tasks still watched. Once none is held, the marker goes."""
    now = time.time() if now is None else now
    before = read_held(state)
    held = {task: row for task, row in before.items() if task in tasks}
    for task in set(before) - set(held):
        delivered(state, task)    # its task is over
    if not held:
        fb_wedge_alarm.clear(state)
        return False
    since, why = min((row["since"], str(row.get("why"))) for row in held.values())
    if now - since < fb_wedge_alarm.max_defer_secs():
        return False
    items = ["%s: %s (%s)" % (task, row.get("record"), row.get("why")) for task, row in sorted(held.items())]
    return fb_wedge_alarm.inject_wedge_alarm(state, int(now - since), why, items, log, now)


# ---------------------------------------------------------------- the check

def escalate_unavailable(name, inbox, record):
    return escalate(inbox, record, "stale: %s (unread firstboat instruction: %s is unhandled and the worker's agent has exited or its endpoint is "
                    "missing, so the doorbell was not typed; recover the worker)" % (name, record))


def escalate(inbox, record, reason):
    if not inbox.step("present", record):    # acknowledged meanwhile
        inbox.step("due_action")
        return []
    return [Wake(reason, record, lambda: inbox.step("record_escalated", record))]


def busy_reason(name, inbox, record, now):
    """None while a busy worker may still be waited for, else why not."""
    folder = os.path.dirname(record)
    try:
        count, since = inbox.step("record_busy", record)
    except NotWritten:
        if not inbox.step("present", record):
            return None
        return ("stale: %s (steering-inbox busy bookkeeping unwritable: %s/.busy-state cannot be written while %s stays unhandled; inspect the "
                "inbox directory)" % (name, folder, record))
    if count <= 0:
        return None
    if os.path.isfile(os.path.join(fb_task_inbox.config_dir(), "task-inbox-busy-bound")):
        age, limit = int(now) - since, os.environ.get("FM_BUSY_TURN_MAX_SECS") or BUSY_TURN_MAX_SECS
        if fb_task_inbox.digits(limit) and age < int(limit):    # a limit that is no number alerts at once instead of never
            return None
        return ("stale: %s (unread firstboat instruction: stuck-busy after %ds and %d consecutive busy-deferred due doorbells; %s stays unhandled "
                "and no doorbell was typed; inspect the worker)" % (name, age, count, record))
    if count < fb_task_inbox.busy_max():
        return None
    return ("stale: %s (unread firstboat instruction: stuck-busy after %d consecutive busy-deferred due doorbells; %s stays unhandled and no "
            "doorbell was typed; inspect the worker)" % (name, count, record))


def inbox_steer_check(state, inbox, end, log, now=None):
    """One cheap check of one crewmate's inbox. end is the crewmate: name, task, state() ("dead" or "missing" when its Claude has ended),
    busy(), deciding() (a question of its own is open) and ring(record), which returns (a code of fb_send, why). Returns the wakes."""
    now = time.time() if now is None else now
    verb, record, count = inbox.step("due_action")
    if verb == "quiet" or verb == "retry" and end.deciding():
        return []
    if end.state() in ("dead", "missing"):
        if verb == "retry":
            quietly(lambda: inbox.step("clear_retry", record))
            return []
        hold(state, end.task, record, "Claude has ended", now)
        return escalate_unavailable(end.name, inbox, record)
    if end.busy():
        if verb == "retry":
            return []
        hold(state, end.task, record, "the worker is busy", now)
        reason = busy_reason(end.name, inbox, record, now)
        return escalate(inbox, record, reason) if reason else []
    if verb != "retry" and not quietly(lambda: inbox.step("clear_busy")):
        return escalate(inbox, record, "stale: %s (steering-inbox busy bookkeeping unwritable: %s/.busy-state cannot be reset after a non-busy "
                        "check; inspect the inbox directory)" % (end.name, os.path.dirname(record)))
    if verb == "escalate":
        return escalate(inbox, record, "stale: %s (unread firstboat instruction: %s still unhandled after %d doorbell delivery attempts with an idle "
                        "worker; inspect the worker)" % (end.name, record, count))
    code, why = end.ring(record)
    log("steer-inbox %s: %s %s result=%d" % ("retry ring" if verb == "retry" else "delivery attempt", end.task, os.path.basename(record), code))
    if verb == "retry":
        if not quietly(lambda: inbox.step("clear_retry", record)) and inbox.step("present", record):
            return [Wake("stale: %s (steering-inbox retry mark unremovable: %s/.retry-ring cannot be removed, so %s would ring on every poll - "
                         "inspect the inbox directory)" % (end.name, os.path.dirname(record), record), record)]
        return []
    if code == fb_send.ENDED:
        hold(state, end.task, record, "Claude has ended", now)
        return escalate_unavailable(end.name, inbox, record)
    if code == fb_send.RUNG:
        delivered(state, end.task)
    else:
        hold(state, end.task, record, why, now)
    if not quietly(lambda: inbox.step("record_ring", record)):
        if not inbox.step("present", record):
            inbox.step("due_action")
            return []
        return [Wake("stale: %s (steering-inbox ladder bookkeeping unwritable: %s/.ring-state cannot be written while %s stays unhandled; the "
                     "doorbell cannot advance toward escalation - inspect the inbox directory)" % (end.name, os.path.dirname(record), record), record)]
    return []


def quietly(step):
    try:
        step()
    except NotWritten:
        return False
    return True


# ---------------------------------------------------------------- a boat

class BoatEnd(object):
    """A crewmate on a boat, from the watcher's look at it (fb_boat.probe)."""

    def __init__(self, client, boat, look):
        self.client, self.boat, self.look = client, boat, look
        self.name, self.task = boat["name"], boat["task"]

    def state(self):
        return {"dead": "dead", "none": "missing"}.get(self.look["session"], "alive")

    def busy(self):
        return fb_common.claude_now((self.look.get("pane") or "").splitlines()) == fb_common.WORKS

    def deciding(self):
        return bool(self.look.get("question"))

    def ring(self, record):
        import fb_crew  # type: ignore[import-not-found]
        return fb_crew.ring_again(self.client, self.boat, fb_send.BoatInbox(self.client, self.boat, self.task).doorbell())


def check_boat(client, boat, look, log, now=None):
    """The wakes for one running boat. A boat that waits for the answer to its question is not rung: only the answer is due there."""
    if not look.get("inbox"):
        delivered(fb_common.home(), boat["task"])
        return []
    if look.get("question"):
        return []
    return inbox_steer_check(fb_common.home(), fb_send.BoatInbox(client, boat, boat["task"]), BoatEnd(client, boat, look), log, now)


# ---------------------------------------------------------------- the laptop's crew

class LaptopEnd(object):
    """A crewmate in a terminal of this machine. Its Claude has ended when its recorded process is dead; it is busy when its session
    wrote its transcript within the grace; anything else is not known and is rung."""

    def __init__(self, sample, written, now):
        self.name, self.task, self.sample, self.written, self.now = sample["crewmate"], sample["slug"], sample, written, now
        self.lines = []

    def state(self):
        return "dead" if self.sample.get("pid") is not None and self.sample.get("pid_alive") is False else "unknown"

    def busy(self):
        written = self.written()
        return written is not None and 0 <= self.now - written < fb_task_inbox.grace_secs()

    def deciding(self):
        return False

    def ring(self, record):
        line = fb_task_inbox.doorbell_line(record, short=False)
        if line is None:
            return fb_send.FAILED, "the inbox name holds control characters"
        self.lines.append({"crewmate": self.name, "record": record, "doorbell": line})
        return fb_send.RUNG, ""


def check_laptop(fc_dir, sample, written, log, now):
    """([(event, evidence)], [mark to call once the events stand in the wake queue]) for one open task. written() is the time of the
    crewmate's last transcript line, or None; it is asked only when a message is due."""
    root, task = os.path.join(fc_dir, fb_send.LAPTOP_INBOX), sample["slug"]
    if not os.path.isdir(os.path.join(root, task)):
        return [], []
    inbox, end = fb_task_inbox.Inbox(root, task, now), LaptopEnd(sample, written, now)
    try:
        wakes = inbox_steer_check(fc_dir, inbox, end, log, now)
    except (OSError, NotWritten) as error:    # the next look tries again; the watcher goes on
        log("steer-inbox %s: %s" % (task, error))
        return [], []
    if fb_task_inbox.oldest_unhandled(root, task) is None:
        delivered(fc_dir, task)
    events = [("doorbell", line) for line in end.lines[:1]]
    events += [("unread", {"crewmate": end.name, "record": wake.record, "reason": wake.reason}) for wake in wakes[:1]]
    return events, [wake.mark for wake in wakes]
