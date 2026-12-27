#!/usr/bin/env python3
"""fb_watch.py - sleeps on the crew's boats without a model call and ends when firstboat is needed.

Usage, as a background command whose end wakes the first mate:
  python fb_watch.py [--interval 30] [--stall 15] [--max-minutes 120] [--takeover]
  python fb_watch.py --once      one sample as JSON; no lock, no renewal, nothing is changed

It prints one JSON line {"ok": true, "event", "boats", "evidence": {boat: {...}}, "other": [...]} and appends
it to events.log. Several events in one sample: the most urgent is "event", the rest are under "other".

Exit codes: 10 report, 11 question, 12 gone (the boat vanished or is broken, or Claude ended without a report),
13 stopped (by itself: the files are safe, resume it), 14 stalled (nothing changed for 15 minutes, or a dialog is on the screen that
only the owner may answer: that is told at the second look, "dialog" in the evidence), 15 unreachable (5 samples in a row),
16 limit (a renewal was refused for money), 17 timeout, 18 nothing to watch, 19 login (Claude's account was refused),
20 usedup (the boat's own Claude prints "You've hit your Fable limit, resets ...": firstboat restarts it on the next model,
Fable by Opus, Opus by Sonnet), 21 told (the owner typed a message to a boat in the live view and it arrived there: the evidence
holds each message; fb_task.py told reads them), 24 unread (a message to the crewmate stays unhandled in its inbox: rung again up to
the limit, or its Claude is busy or has ended; "reason" says which). 25 check (a timer of fb_watch_ticks.py has something: an old open
decision, idle work, a usage warning; the evidence holds the lines, each is a row in the wake queue already). Others: 0 --once, 2 bad input,
3 another watcher runs, 4 the state cannot be read, 5 another watcher took over.

What counts as a change (it restarts the quiet clock): the branch head, the number of uncommitted files, or the
text on Claude's screen WITHOUT spinner lines ("esc to interrupt"), retries ("attempt 3/10"), tips, the leading bullet, clock times,
durations and token counts. So a long command that shows only a running clock does stall, and the pane lines in
the evidence tell which it is. A commit is a change, never an event.
Each event is also one row in the wake queue (wake-queue.tsv in the boats' folder, fb_wake.py): the row stays until firstboat has
handled it and acknowledged it. While the owner is away (fb_afk_contract.py) a task that waits for
their open decision is not told as stalled: it is silent until they return. Each sample also delivers the escalations of the away
session when their batch is due (fb_afk_start.py tick). --takeover gives every shown row back, so the next drain shows the unhandled ones again.
One kind of dialog it answers by itself: those of the table fb_crew.ACCEPTED (now only the confirmation of a dynamic workflow, on the
owner's words "always auto accept"). It presses the key once, looks that the dialog is gone, and writes "accepted" with the boat and the
dialog's name to events.log and as a routine outcome, which firstboat's next drain shows once. That ends no watcher and wakes nobody.
A new report or question is told when a second look 3 seconds later shows the same text (it may be half written).

Before a new report of a boat is told, the watcher fetches it as `fb_crew.py fetch` does, which also stops the boat of finished work:
nobody has to be awake for that. It first waits, at most 2 minutes, for the end of the turn that wrote the report, because a boat whose
Claude works is not stopped. The evidence of the boat says "fetched": true with commits, commit, branch and report (the path of the
report on the laptop), and "stopped": true, or false with why_running. A fetch that was refused or failed says "fetched": false,
"refused" (its words) and "stopped": false: that boat runs on, and the event is told all the same. A Copilot is left as it is.

It is also the heartbeat of the boats: while Claude works on a boat, its automatic stop is moved to ttl seconds
from now (setting ttl, 1 hour unless the order named another time), at the latest when 10 minutes of it are used.
Works means: the task is sent or working, no new report or question is there, and the screen shows a running turn
(fb_common.claude_now: "esc to interrupt", or the running clock above the input box when a narrow window cuts the footer)
or helpers in the background that changed something in the last 30 minutes. A boat that is
idle, asked, finished or does not answer is never renewed; it stops by itself and keeps its files. The spending
limit comes first: fb_boat.extend_boat refuses, and that is the event limit.

It also runs the housekeeping (fb_boat.sweep): a boat whose task is over and that holds nothing unfetched is deleted at the
next sample, with one line in events.log and no event. One that has to stay is looked at again every 10 minutes.

<home>/watch.json holds what was already reported, so a restarted watcher repeats nothing. The line goes to
events.log before watch.json is saved: a watcher killed between the two repeats an event, and never loses one.
Python 3, standard library only.
"""

import argparse
import concurrent.futures
import contextlib
import json
import os
import re
import signal
import sys
import time

import fb_afk_contract
import fb_afk_start
import fb_boat
import fb_common
import fb_crew
import fb_inbox_watch
import fb_task
import fb_wake
import fb_watch_ticks
import fc_branch_outcome
from fb_common import FirstboatError

EXIT = {"report": 10, "question": 11, "gone": 12, "stopped": 13, "stalled": 14, "unreachable": 15, "limit": 16,
        "timeout": 17, "nothing": 18, "login": 19, "usedup": 20, "told": 21, "refused": 22, "blocked": 23, "unread": 24, "check": 25}
URGENCY = ("gone", "login", "question", "blocked", "usedup", "limit", "stopped", "report", "refused", "told", "unread", "stalled", "unreachable")
# A Copilot of the laptop (fb_copilot.py) is watched in the same sample, by its own background process, never by a boat call:
# its event in the words of this watcher. Its name stands under "copilots" ("copilot <name>"), never under "boats".
COPILOT_EVENTS = {"done": "report", "died": "gone", "question": "question", "stalled": "stalled", "login": "login",
                  "refused": "refused", "blocked": "blocked"}
COPILOT = "copilot "
LAPTOP_CREW = (COPILOT, "codex ")      # a Codex (fb_copilot.py --agent codex) stands beside them as "codex <name>"
BUSY = ("sent", "working")
WAITING = ("question", "reported")
ENDED = ("stopped", "gone", "error")   # boat states
MISSES = 5               # samples in a row without an answer
CLEAN_AGAIN = 600        # seconds until a boat that could not be cleaned up is looked at again
USED = 600               # seconds of the automatic stop that may be used up before it is renewed
LOOK_AGAIN = 3           # seconds until the second look at a report or question that was just seen
TURN_LOOKS = 40          # looks, LOOK_AGAIN seconds apart, that wait for the end of the turn that wrote a report
BACKGROUND = 1800        # seconds without any change after which programs in the background no longer count as work
JUMP = 300               # seconds between two samples, at least, that mean the laptop slept
SUPERSEDED = 5
ANSWER = ("Claude on {0} waits at a dialog. The user answers it on the boat: `fb_boat.py view --boat {0}` opens its desktop. The terminal "
          "that shows Claude there only looks and takes no key, so they open a new terminal on that desktop. It goes to Claude by itself, "
          "and the key pressed there answers the dialog. Ctrl-B, then D leaves it.")
STATE_TRIES = 3

# ---------------------------------------------------------------- what is on the screen

NOISE_LINE = re.compile(r"(?i)esc to interr|^[·✢✳✶✻✽*]\s+\S[^…\n]*…\s*(?:\(.*)?$|\bretrying\b.*\battempt \d+/\d+|^\W*tip:|^\s*[^\w\s]\s*\w+(?:…|\.\.\.)\s*(?:\(.*)?$")
NOISE_PART = re.compile(r"(?i)\b\d{1,2}:\d\d(?::\d\d)?(?:\s?[ap]m)?\b|\b(?:\d+[dhm])+\d+[hms]\b|\b\d+(?:\.\d+)?\s?(?:ms|s|sec|m|min|h)\b"
                        r"|\b\d+(?:\.\d+)?k?\s+tokens\b|[⠀-⣿]")


def screen(pane):
    """The lines of the pane that count as a change when they differ."""
    lines = []
    for line in pane.splitlines():
        if not NOISE_LINE.search(line):
            text = " ".join(re.sub(r"^[^\w\s]\s+", "", NOISE_PART.sub("", line).strip()).split())
            if text:
                lines.append(text)
    return lines


def mark(look):
    pane = look.get("pane")
    return [screen(pane) if pane else look.get("pane_hash"), look.get("head"), look.get("dirty")]


RULE = re.compile("─{20,}")
HELPERS = re.compile(r"(?im)[·•]\s*\d+ (?:[a-z]+ )?(?:shells?|agents?|tasks?|monitors?|teammates?|workflows?)\b|^\s*◯")   # ◯: the row of a background agent


def works(task, boat, entry, look, now):
    """True only when Claude is seen at work in this look: see the docstring of this file."""
    if isinstance(look, Exception) or look["session"] != "alive" or task["state"] not in BUSY or look.get("question"):
        return False
    if look.get("report") and look["report"] != (boat.get("work") or {}).get("fetched_report"):
        return False    # done; a report that was fetched before is an old one, the crewmate works on a fix
    lines = [line for line in (look.get("pane") or "").splitlines() if line.strip()]
    rules = [index for index, line in enumerate(lines) if RULE.search(line)]
    footer = "\n".join(lines[rules[-1] + 1:] if rules else lines[-2:])    # below the input line, never the talk above it
    return fb_common.claude_now(lines) == fb_common.WORKS or bool(HELPERS.search(footer) and now - entry["changed"] < BACKGROUND)


def seen(working, look):
    """What this look says about the worker, in the words of fb_progress_sweep.py --looks."""
    if isinstance(look, Exception):
        return "unreadable"
    return "dead" if look["session"] != "alive" else "working" if working else "idle"


def at_work(look):
    """True while a turn of Claude runs, as fb_crew.fetch sees it."""
    return not isinstance(look, Exception) and look["session"] == "alive" and fb_common.claude_now(look["pane"].splitlines()) == fb_common.WORKS


SAYS = re.compile(r"^\s*([●⏺⎿∷❯])\s*(.*?)\s*$")
NO_LOGIN = re.compile(r"(?i)(?:please run /login|login expired|not logged in|invalid api key|oauth token (?:revoked|has expired)|"
                      r"(?:your )?session (?:has )?expired|(credit balance (?:is )?too low))\s*(?:[·.]|$)")


def refusal(look):
    """(which refusal this is, Claude's line about it, True when only the credit is used up) when the talk above the input
    line ends with the API refusing Claude's account, else None. The count in the first part tells a new refusal from the old one."""
    lines = [line for line in (look.get("pane") or "").splitlines() if line.strip()]
    rules = [index for index, line in enumerate(lines) if RULE.search(line)]
    if len(rules) < 2 or fb_common.claude_now(lines) == fb_common.WORKS:
        return None
    said = [found.groups() for found in map(SAYS.match, lines[:rules[-2]]) if found]
    refused = [NO_LOGIN.match(text) if mark != "❯" else None for mark, text in said]
    if not refused or not refused[-1]:
        return None
    text = fb_common.scrub(said[-1][1])
    return "%d %s" % (len([1 for one in refused if one]), text), text, bool(refused[-1].group(1))


USED_UP = re.compile(r"(?i)you(?:'|’)ve hit your (\w+) limit[^\n]*")


def used_up(look):
    """The line of Claude's screen that says a model's limit is used up, or ''."""
    found = USED_UP.search(look.get("pane") or "")
    return found.group(0).strip() if found else ""


def last_lines(look, count=15):
    return [fb_common.scrub(line.rstrip()) for line in (look.get("pane") or "").splitlines() if line.strip()][-count:]


# ---------------------------------------------------------------- what was already reported

FRESH = {"task": "", "reported": {}, "seen": {}, "mark": None, "changed": 0.0, "quiet": 0.0, "stalls": 0,
         "misses": 0, "dead": "", "over": "", "login": "", "refused": 0.0, "pressed": ""}
# pressed: "<name> <words>" of the dialog that got its key and was not yet seen to be gone; the name is STAYS when it was seen to stay
STAYS = "stays"


def fresh(task, now):
    return dict(FRESH, reported={}, seen={}, task=task, changed=now, quiet=now)


def sane(entry):
    """Every field there and of its kind; a damaged entry is dropped, so that boat starts over."""
    if not isinstance(entry, dict) or set(entry) | {"pressed"} != set(FRESH):    # pressed: not there before 2026-12-27
        return False
    return all(value is None or isinstance(value, list) if key == "mark"
               else isinstance(value, (int, float)) if isinstance(FRESH[key], float)
               else isinstance(value, type(FRESH[key])) for key, value in entry.items())


def memory_path():
    return os.path.join(fb_common.home(), "watch.json")


def read_told():
    """The ids of the owner's messages the watcher has told already."""
    try:
        return set(json.loads(fb_common.read_text(memory_path())).get("told", []))
    except (OSError, ValueError, TypeError, AttributeError):
        return set()


def read_memory():
    """(seconds of the last sample, {boat id: entry}); a missing or damaged file is an empty one."""
    try:
        data = json.loads(fb_common.retry_permission(lambda: fb_common.read_text(memory_path())))
        return float(data["last"]), {key: dict(FRESH, **entry) for key, entry in data["boats"].items() if sane(entry)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 0.0, {}


# ---------------------------------------------------------------- one watcher at a time

class Lock:
    """<home>/watch.lock: {"pid", "token", "interval", "beat"}. Dead when its beat is old; pids are never asked."""

    def __init__(self, interval):
        self.path = os.path.join(fb_common.home(), "watch.lock")
        self.mine = {"pid": os.getpid(), "token": "%d-%d" % (os.getpid(), time.time_ns()), "interval": interval}

    def read(self):
        try:
            row = json.loads(fb_common.retry_permission(lambda: fb_common.read_text(self.path)))
            float(row["beat"]), float(row["interval"]), row["token"]
            return row
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def write(self):
        fb_common.write_text(self.path, json.dumps(dict(self.mine, beat=time.time())) + "\n")

    def holder(self):
        """The row of a living watcher, or None."""
        row = self.read()
        if row and abs(time.time() - float(row["beat"])) <= max(120, 3 * float(row["interval"])):
            return row
        return None

    def take(self, takeover):
        with fb_common.locked(self.path):
            row = self.holder()
            if row and not takeover:
                raise FirstboatError(fb_common.REFUSED, "a watcher runs already; do nothing, or use --takeover",
                                     pid=row.get("pid"))
            self.write()

    def beat(self):
        """Say that this watcher lives; ends it when another one took the lock."""
        try:
            with fb_common.locked(self.path, wait=5):
                row = self.read()
                if row and row["token"] != self.mine["token"]:
                    raise FirstboatError(SUPERSEDED, "another watcher took over; this one ends")
                self.write()
        except OSError:
            pass  # the next beat tries again
        except FirstboatError as error:
            if error.code != fb_common.LOCK_BUSY:
                raise

    def drop(self):
        with contextlib.suppress(OSError, FirstboatError):
            with fb_common.locked(self.path, wait=5):
                row = self.read()
                if row and row["token"] == self.mine["token"]:
                    fb_common.retry_permission(lambda: os.remove(self.path))


# ---------------------------------------------------------------- the state

def steady(action, pause=1.0):
    """A state that is locked or damaged gets a few tries, then exit 4."""
    for attempt in range(STATE_TRIES):
        try:
            return action()
        except (FirstboatError, OSError) as error:
            if isinstance(error, FirstboatError) and error.code not in (fb_common.BAD_STATE, fb_common.LOCK_BUSY):
                raise
            if attempt == STATE_TRIES - 1:
                raise FirstboatError(fb_common.BAD_STATE, "the state cannot be used after %d tries: %s" % (STATE_TRIES, error))
            time.sleep(pause)


def crew(state):
    """[(task, its newest boat)] for every open task; a boat deleted on purpose is not watched."""
    pairs = []
    for task in state["tasks"]:
        if task["state"] in BUSY + WAITING:
            rows = [boat for boat in state["boats"] if boat.get("task") == task["slug"] and boat.get("kind") != "template"]
            if rows and rows[-1]["state"] != "deleted" and rows[-1].get("id"):
                pairs.append((task, rows[-1]))
    return pairs


def deadline(boat):
    runs = boat.get("runs") or []
    return runs[-1].get("deadline") if runs else None


def together(jobs, beat=lambda: None):
    """{key: what its function returned, or the error it raised}; all at the same time, so a slow boat holds no other."""
    answers = {}
    if not jobs:
        return answers
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(32, len(jobs))) as pool:
        waiting = {pool.submit(job): key for key, job in jobs.items()}
        while waiting:
            for future in concurrent.futures.wait(waiting, timeout=10, return_when=concurrent.futures.FIRST_COMPLETED)[0]:
                key = waiting.pop(future)
                try:
                    answers[key] = future.result()
                except (FirstboatError, OSError) as error:
                    answers[key] = error
            beat()
    return answers


def ask(boats, client, beat=lambda: None):
    return together({boat["id"]: (lambda boat=boat: fb_boat.probe(client, boat)) for boat in boats}, beat)


def about_money(error):
    """Our own spending limit, or a payment or plan limit of the boat service."""
    return error.code == fb_common.LIMIT_REACHED or getattr(error, "status", None) == 402 or getattr(error, "reason", "") == "limit_reached"


# ---------------------------------------------------------------- the watcher

class Watcher:
    def __init__(self, interval, stall, client=None, beat=lambda: None, clock=time.time):
        self.interval, self.stall, self.beat, self.clock = interval, stall * 60, beat, clock
        self.client = client or no_boats() or fb_boat.Client()
        self.last, self.boats = read_memory()
        self.told = read_told()
        self.first = True
        self.events, self.saw = {}, {}   # saw: {boat: what the last sample saw of its Claude}, for the sweep of idle work
        self.second = False   # a report or question was seen for the first time: look again soon
        self.steers = []      # the unread messages of this sample, to be marked as told once they are queued
        self.swept = {}   # {token: when the cleaner last looked at this boat}

    def tell_again(self):
        """After a takeover firstboat may have lost what the last watcher told: every report that was not fetched,
        every open question and every end is told once more."""
        fetched = {boat.get("id"): (boat.get("work") or {}).get("fetched_report") for boat in steady(fb_common.load)["boats"]}
        for ident, entry in self.boats.items():
            entry.update(reported={"report": fetched[ident]} if fetched.get(ident) else {}, seen={}, dead="", over="", login="", misses=0)
        self.told = set()

    def add(self, event, boat, **evidence):
        self.events.setdefault(event, {})[boat["name"]] = evidence

    def steer(self, rows, now):
        """Ring again for messages nobody has handled, and tell the ones that ran out of tries (fb_inbox_watch.py)."""
        def log(text):
            fb_common.log_event({"event": "steer", "text": text})

        def check(boat, look):
            try:
                return fb_inbox_watch.check_boat(self.client, boat, look, log, now)
            except (FirstboatError, OSError, fb_inbox_watch.NotWritten):
                return []    # the next sample tries again
        self.steers = []
        seen = [(boat, look) for boat, look in rows if not isinstance(look, Exception)]
        found = together({boat["name"]: lambda boat=boat, look=look: check(boat, look) for boat, look in seen if look.get("inbox")}, self.beat)
        for boat, look in seen:
            for wake in found[boat["name"]] if look.get("inbox") else check(boat, look):
                self.add("unread", boat, task=boat["task"], record=wake.record, reason=wake.reason)
                self.steers.append(wake)
        fb_inbox_watch.raise_alarm(fb_common.home(), {boat["task"] for boat, _ in rows}, log, now)

    def save(self):
        """After the events stand in the wake queue."""
        for wake in self.steers:
            with contextlib.suppress(FirstboatError, OSError, fb_inbox_watch.NotWritten):
                wake.mark()    # not marked: it is told once more, never lost
        self.steers = []
        self.remember()

    def remember(self):
        fb_common.write_text(memory_path(), json.dumps({"last": self.last, "boats": self.boats, "told": sorted(self.told)}, indent=1) + "\n")

    def skip_gap(self, now):
        """Time nobody watched is not quiet time: after a sleep the clocks start again, between two watchers they pause."""
        gap = now - self.last
        if self.last and not 0 <= gap <= max(JUMP, 10 * self.interval):
            for entry in self.boats.values():
                entry.update(changed=min(now, entry["changed"]), quiet=now)   # not changed: a gap is no sign of work
        elif self.last and self.first:
            for entry in self.boats.values():
                entry.update(changed=min(now, entry["changed"] + gap), quiet=min(now, entry["quiet"] + gap))
        self.last, self.first = now, False

    def entry(self, task, boat, now):
        entry = self.boats.get(boat["id"])
        if not entry or entry["task"] != task["slug"]:
            entry = self.boats[boat["id"]] = fresh(task["slug"], now)
        return entry

    def sample(self):
        """One look at everything. Returns {event: {boat: evidence}} and the number of boats still to be watched."""
        now = self.clock()
        self.events = {}
        self.second = False
        self.skip_gap(now)
        listed, fell = self.sync()
        state = steady(fb_common.load)
        self.held = {row["task"] for row in state["decisions"] if row["state"] == "open"} if fb_afk_contract.away_present() else set()
        rows = [(task, boat, self.entry(task, boat, now)) for task, boat in crew(state)]
        running = [row for row in rows if row[1]["state"] == "running"]
        looks = ask([boat for _, boat, _ in running], self.client, self.beat)
        self.beat()
        self.answer_dialogs(running, looks)
        for task, boat, entry in rows:
            if boat["state"] == "running":
                self.judge(task, boat, entry, looks[boat["id"]], now)
            elif boat["state"] in ENDED:
                self.ended(task, boat, entry, boat["id"] in fell)
        self.steer([(boat, looks[boat["id"]]) for _, boat, _ in running], now)
        self.renew([row for row in running if works(*row, looks[row[1]["id"]], now)], float(state["settings"]["ttl"]), now)
        if running and not listed and all(isinstance(look, Exception) for look in looks.values()):
            for evidence in self.events.get("unreachable", {}).values():
                evidence.update(network=True)
        if listed:
            self.clean(now)
        self.owner_told(state)
        self.saw = {boat["name"]: seen(works(task, boat, entry, looks[boat["id"]], now), looks[boat["id"]]) for task, boat, entry in running}
        copilots = self.copilots()
        # kept while the boat is there, also when its task is checked: it may be sent back
        there = {boat.get("id") for boat in state["boats"] if boat["state"] != "deleted"}
        self.boats = {ident: entry for ident, entry in self.boats.items() if ident in there}
        return self.events, len([1 for _, boat, _ in rows if boat["state"] not in ENDED]) + copilots

    def answer_dialogs(self, running, looks):
        """Press the key of each dialog of fb_crew.ACCEPTED, once. It stands before anything of this sample is judged: what is kept on the
        disk before the key holds nothing yet that was not told. A dialog that stays after its key is left to the owner."""
        for task, boat, entry in running:
            look = looks[boat["id"]]
            if isinstance(look, Exception):
                continue
            dialog = fb_crew.open_dialog(look.get("pane") or "") if look["session"] == "alive" else None
            name, _, words = entry["pressed"].partition(" ")
            if name:
                if dialog and fb_crew.same_dialog(words, dialog["text"]):
                    continue
                entry["pressed"] = ""
                if look["session"] == "alive" and name != STAYS:    # after STAYS somebody else answered it, perhaps with No
                    self.accepted(task, boat, name)
            if not dialog or not dialog["ready"]:
                continue

            def note(words, name=dialog["name"], entry=entry):
                entry["pressed"] = "%s %s" % (name, words) if words else ""
                self.remember()
            try:
                done = fb_crew.accept(self.client, boat, note)
            except (FirstboatError, OSError):
                continue    # whether the key arrived is not known: the next look tells
            self.beat()
            if done["pressed"]:
                looks[boat["id"]] = dict(look, pane=fb_common.scrub(fb_common.plain(done["pane"])).rstrip())
                if done["gone"]:
                    entry["pressed"] = ""
                    self.accepted(task, boat, done["name"])
                else:
                    entry["pressed"] = STAYS + " " + entry["pressed"].partition(" ")[2]

    def accepted(self, task, boat, name):
        """One line in events.log and one routine outcome for firstboat's next drain. No event of the sample: nobody is woken."""
        option = fb_crew.ACCEPTED[name]["option"] if name in fb_crew.ACCEPTED else ""
        fb_common.log_event({"ok": True, "event": "accepted", "boats": [boat["name"]],
                             "evidence": {boat["name"]: {"task": task["slug"], "dialog": name, "option": option}}})
        with contextlib.suppress(FirstboatError, OSError):    # a damaged store: events.log has it
            fc_branch_outcome.append(fb_common.home(), task["slug"], "routine", "%s: the dialog '%s' was accepted by itself (%s)"
                                     % (boat["name"], name, option), wake="accepted")

    def copilots(self):
        """The Copilots of the laptop in the same sample (fb_copilot.peek): their events, and how many still work. A Copilot that
        does not answer costs at most a few seconds, and nothing it does stops the watch of the boats."""
        try:
            import fb_copilot
            found, working = fb_copilot.peek(self.stall / 60)
        except Exception:   # noqa: BLE001 - the boats come first
            return 0
        for name, record in found:
            evidence = {key: value for key, value in record.items() if key not in ("ok", "name", "event", "crewmate")}
            self.add(COPILOT_EVENTS.get(record["event"], "gone"), {"name": record.get("crewmate") or COPILOT + name},
                     copilot=record["event"], **evidence)
        return working

    def bring_home(self):
        """Fetch each boat whose new report is about to be told, which stops it, and put what happened into its evidence."""
        reports = {name: evidence for name, evidence in self.events.get("report", {}).items() if not name.startswith(LAPTOP_CREW)}
        if reports:
            self.wait_for_the_turn(reports)
        for name, evidence in reports.items():    # one after another: two of them may belong to the same project
            evidence.update(together({name: lambda slug=evidence["task"]: self.fetch(slug)}, self.beat)[name])

    def wait_for_the_turn(self, names):
        """The report is the crewmate's last step, but its turn goes on for a moment, and fetch does not stop a boat at work."""
        boats = [boat for boat in steady(fb_common.load)["boats"] if boat["name"] in names and boat["state"] == "running"]
        for _ in range(TURN_LOOKS):
            looks = ask(boats, self.client, self.beat)
            boats = [boat for boat in boats if at_work(looks[boat["id"]])]
            if not boats:
                return
            time.sleep(LOOK_AGAIN)
            self.beat()

    def fetch(self, slug):
        """The fetch in words for the evidence. Never raises: whatever goes wrong, the report is told."""
        try:
            done = fb_crew.fetch(slug, self.client)
        except Exception as error:   # noqa: BLE001
            hint = getattr(error, "extra", {}).get("hint")
            return dict({"fetched": False, "refused": str(error) or type(error).__name__, "stopped": False}, **{"hint": hint} if hint else {})
        return dict({"fetched": True}, **{key: value for key, value in done.items() if key not in ("task", "boat")})

    def owner_told(self, state):
        """Each message the owner typed to a boat in the live view, once, until firstboat has read it (fb_task.py told)."""
        unread = fb_task.unread(state)
        for row in unread:
            if row["id"] not in self.told:
                self.told.add(row["id"])
                messages = self.events.setdefault("told", {}).setdefault(row["boat"], {"messages": []})["messages"]
                messages.append({key: row[key] for key in ("id", "task", "time", "text")})
        self.told &= {row["id"] for row in unread}   # a read one is forgotten

    def sync(self):
        """(the list of boats answered, ids of the boats that ran until now and are stopped)."""
        if self.client is NO_BOATS:
            return False, set()
        ran = {boat["id"] for boat in steady(fb_common.load)["boats"]
               if boat["state"] == "running" or boat["state"] == "stopping" and boat.get("call") != "stop"}   # seen while it stopped by itself
        changed = together({"sync": lambda: steady(lambda: fb_boat.sync(self.client))}, self.beat)["sync"]
        if isinstance(changed, FirstboatError) and changed.code not in (fb_common.BAD_STATE, fb_common.BAD_INPUT):
            return False, set()   # the network or the service is away; the probes count it per boat
        if isinstance(changed, Exception):
            raise changed
        return True, {boat["id"] for boat in changed if boat["state"] == "stopped" and boat["id"] in ran}

    def clean(self, now):
        due = {row["token"] for row in fb_boat.may_go(steady(fb_common.load)) if not 0 <= now - self.swept.get(row["token"], -CLEAN_AGAIN) < CLEAN_AGAIN}
        if due:
            self.swept.update(dict.fromkeys(due, now))
            together({"clean": lambda: fb_boat.sweep(self.client, due)}, self.beat)   # what fails is tried again later

    def renew(self, working, ttl, now):
        due = {}
        for task, boat, entry in working:
            until = deadline(boat)
            if until is not None and until - now < max(ttl - USED, ttl / 2) and now - entry["refused"] >= min(ttl / 10, 360):
                due[boat["name"]] = (task, boat, entry, until)
        answers = together({name: (lambda name=name: fb_boat.extend_boat(name, self.client)) for name in due}, self.beat)
        for name, (task, boat, entry, until) in due.items():
            error = answers[name]
            if not isinstance(error, Exception):
                entry["refused"] = 0.0
            elif isinstance(error, FirstboatError) and about_money(error):
                if not entry["refused"]:
                    self.add("limit", boat, task=task["slug"], error=str(error), stops_at=fb_common.stamp(until),
                             minutes_left=round((until - now) / 60))
                entry["refused"] = now   # asked again now and then, told once
            # any other failure: the next sample tries again

    def ended(self, task, boat, entry, fell):
        """The boat does not run. Each end of a run is told once. A stop on purpose is not told: it is a stop by itself
        when this watcher saw a running boat fall, or when the run lasted to its deadline."""
        entry["refused"] = 0.0   # the next run may reach the spending limit again, and that is told again
        run = "%s %d" % (boat["state"], len(boat.get("runs") or []))
        if entry["over"] == run:
            return
        entry["over"] = run
        if boat["state"] != "stopped":
            self.add("gone", boat, task=task["slug"], why="the boat is %s" % boat["state"], note=boat.get("note", ""))
        elif task["state"] != "reported" and (fell or run_is_full(boat)):   # reported: the work is done, fetch stops the boat
            self.add("stopped", boat, task=task["slug"], task_state=task["state"], note=boat.get("note", ""))

    def judge(self, task, boat, entry, look, now):
        if isinstance(look, Exception):
            entry["misses"] += 1
            if entry["misses"] == MISSES:
                self.add("unreachable", boat, task=task["slug"], samples=MISSES, error=str(look))
            return
        entry["misses"] = 0
        alive = look["session"] == "alive"
        writing = False
        for name in ("report", "question"):
            writing = self.file(name, task, boat, entry, look, alive) or writing
        seen = mark(look)
        if seen[2] == -1 and entry["mark"]:
            seen[2] = entry["mark"][2]   # git could not say
        if entry["mark"] != seen:
            changed = entry["mark"] is not None
            entry.update(mark=seen, changed=now, quiet=now, stalls=0)
            if changed and alive and task["state"] == "sent":
                self.move(task, "working")
        self.session(task, boat, entry, look, alive, writing)
        self.login(task, boat, entry, refusal(look) if alive and task["state"] in BUSY and not writing else None)
        line = used_up(look) if alive and task["state"] in BUSY else ""
        if not line:
            entry["reported"].pop("usedup", None)    # gone from the screen: a later one is new
        elif entry["reported"].get("usedup") != line:
            entry["reported"]["usedup"] = line
            self.add("usedup", boat, task=task["slug"], line=fb_common.scrub(line), model=fb_task.model_of(task),
                     pane=last_lines(look))
        waits = alive and task["state"] in BUSY and not writing and task["slug"] not in self.held
        dialog = self.dialog(entry, look if waits else {})
        if waits and (dialog.get("new") or now - entry["quiet"] >= self.stall):
            entry["stalls"] += 1
            entry["quiet"] = now
            self.add("stalled", boat, task=task["slug"], repeat=entry["stalls"], head=look.get("head"), dirty=look.get("dirty"),
                     minutes_quiet=round((now - entry["changed"]) / 60), pane=last_lines(look),
                     **({"dialog": dialog["name"], "say": ANSWER.format(boat["name"])} if dialog else {}))

    def dialog(self, entry, look):
        """The dialog on the screen that waits for the owner, {} without one. "new": it stood there at the look before too, and was not
        told yet. The first look alone does not count: it may be a start question that a restart answers in this moment."""
        found = fb_crew.open_dialog(look.get("pane") or "")
        if not found:
            entry["seen"].pop("dialog", None)
            entry["reported"].pop("dialog", None)
            return {}
        words = NOISE_PART.sub("", found["text"])
        if fb_crew.same_dialog(entry["reported"].get("dialog"), words):
            return found
        if not fb_crew.same_dialog(entry["seen"].get("dialog"), words):
            entry["seen"]["dialog"] = words
            self.second = True
            return found
        entry["reported"]["dialog"] = words
        return dict(found, new=True)

    def file(self, name, task, boat, entry, look, alive):
        """Tell a new report or question once it is whole. Returns True while a new one is there."""
        digest = look.get(name)
        if not digest:
            entry["reported"].pop(name, None)   # taken away: the same text later is a new one
            entry["seen"].pop(name, None)
            return False
        if digest == "unreadable" or entry["reported"].get(name) == digest:
            return False
        if name == "report" and digest == (boat.get("work") or {}).get("fetched_report"):
            entry["reported"][name] = digest    # firstboat has it already
            return False
        if alive and entry["seen"].get(name) != digest:
            entry["seen"][name] = digest        # perhaps half written: the second look decides
            self.second = True
            return True
        entry["reported"][name] = digest
        self.move(task, "working")
        if name == "question":
            self.move(task, "question")
        self.add(name, boat, task=task["slug"], task_state=task["state"], sha256=digest, head=look.get("head"), dirty=look.get("dirty"), session=look["session"])
        return True

    def session(self, task, boat, entry, look, alive, writing):
        claude = boat.get("claude")
        if alive:
            entry["dead"] = ""
        elif claude and task["state"] in BUSY and not writing:
            run = "%s %s %d" % (claude.get("started"), claude.get("restarts"), len(boat.get("runs") or []))
            if entry["dead"] != run:
                entry["dead"] = run
                self.add("gone", boat, task=task["slug"], why="Claude's session is %s, the boat runs" % look["session"],
                         head=look.get("head"), dirty=look.get("dirty"), pane=last_lines(look))

    def login(self, task, boat, entry, refused):
        """Claude's account was refused: told once for each refusal. The boat does not see it before Claude tries."""
        which, line, credit = refused or ("", "", False)
        if which and which != entry["login"]:
            say = ("The account of Claude on {0} has no credit: '{1}'. Start no more boats, they use the same account. The user adds credit, "
                   "or signs in with another account through `fb_boat.py view --boat {0}`." if credit else
                   "Claude on {0} is not signed in: '{1}'. Start no more boats, the template may hold the same login. The user signs in "
                   "through `fb_boat.py view --boat {0}`.").format(boat["name"], line)
            self.add("login", boat, task=task["slug"], claude=line, say=say)
        entry["login"] = which

    def move(self, task, to):
        """sent -> working -> question. Another script may have moved the task meanwhile: then its move wins."""
        def step():
            with fb_common.change() as state:
                now_in = fb_common.find_task(state, task["slug"])["state"]
                if now_in == task["state"] and to in fb_task.NEXT.get(now_in, ()):
                    fb_task.set_state(state, task["slug"], to, "seen by the watcher")
                    return to
                return now_in
        if task["state"] == "sent" or to == "question":
            task["state"] = steady(step)


NO_BOATS = object()   # the client of a watcher with no boat program and no boat: it watches the Copilots only


def no_boats():
    """NO_BOATS when there is no boat program and the ledger holds no boat (a crew of Copilots alone), else None."""
    state = steady(fb_common.load)
    if fb_boat.program_found()[0] is None and not [boat for boat in state["boats"] if boat["state"] != "deleted"]:
        return NO_BOATS
    return None


def run_is_full(boat):
    run = (boat.get("runs") or [{}])[-1]
    return run.get("until") is not None and run["until"] == run.get("deadline")


def speak(events, beat=lambda: None, save=lambda: None):
    """Log, remember, print: in this order, so a crash repeats an event and never loses it."""
    names = [name for name in URGENCY if name in events] or list(events)
    parts = []
    for name in names:
        part = {"event": name, "boats": [] if name == "check" else sorted(one for one in events[name] if not one.startswith(LAPTOP_CREW)), "evidence": events[name]}
        copilots = sorted(one for one in events[name] if one.startswith(LAPTOP_CREW))
        parts.append(dict(part, copilots=copilots) if copilots else part)
    line = dict({"ok": True}, **parts[0])
    if parts[1:]:
        line["other"] = parts[1:]
    beat()
    fb_common.log_event(line)
    for part in parts:
        if part["event"] == "check":
            continue    # fb_watch_ticks.py has queued each of its lines
        fb_wake.append(fb_common.home(), part["event"], ",".join(part["boats"] + part.get("copilots", [])), json.dumps(part, sort_keys=True))
    save()
    fb_common.emit(line)
    return EXIT[names[0]]


def watch(args):
    lock = Lock(args.interval)
    lock.take(args.takeover)
    try:
        watcher = Watcher(args.interval, args.stall, beat=lock.beat)
        if args.takeover:
            fb_wake.release(fb_common.home())
            watcher.tell_again()
        end = time.time() + args.max_minutes * 60
        while True:
            lock.beat()
            fb_afk_start.tick()
            events, left = watcher.sample()
            if events:
                fb_watch_ticks.something_happened(fb_common.home())
            else:
                lines = fb_watch_ticks.boats(watcher.saw)
                lock.beat()
                events = {"check": fb_watch_ticks.evidence(fb_common.home(), lines)} if lines else {}
            if not events and not left and not fb_watch_ticks.boats_keep():
                events = {"nothing": {}}
            if not events and time.time() >= end:
                events = {"timeout": {}}
            if events:
                watcher.bring_home()
                return speak(events, lock.beat, watcher.save)
            watcher.save()
            time.sleep(LOOK_AGAIN if watcher.second else args.interval)
    finally:
        lock.drop()


def once(args):
    state = steady(fb_common.load)
    _, memory = read_memory()
    pairs = crew(state)
    looks = ask([boat for _, boat in pairs if boat["state"] == "running"], fb_boat.Client())
    rows = []
    for task, boat in pairs:
        row = {"boat": boat["name"], "state": boat["state"], "task": task["slug"], "task_state": task["state"]}
        if deadline(boat) and boat["state"] == "running":
            row["minutes_left"] = round((deadline(boat) - time.time()) / 60)
        look, entry = looks.get(boat["id"]), memory.get(boat["id"])
        if isinstance(look, Exception):
            row["error"] = str(look)
        elif look:
            row.update({key: value for key, value in look.items() if key != "pane"}, pane=last_lines(look))
        if entry and entry["task"] == task["slug"]:
            row["minutes_quiet"] = round((time.time() - entry["changed"]) / 60)
            if look:
                row["works"] = works(task, boat, entry, look, time.time())
        rows.append(row)
    holder = Lock(args.interval).holder()
    fb_common.emit({"ok": True, "once": True, "watcher": holder and holder.get("pid"), "boats": rows})
    return 0


def positive(text):
    value = float(text)
    if not 0 < value < 1e6:
        raise argparse.ArgumentTypeError("a number above 0 is needed")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description="Watch the crew's boats; end when firstboat is needed.")
    parser.add_argument("--interval", type=positive, default=30, help="seconds between two samples")
    parser.add_argument("--stall", type=positive, default=15, help="quiet minutes until a task counts as stalled")
    parser.add_argument("--max-minutes", type=positive, default=120)
    parser.add_argument("--once", action="store_true", help="one sample, nothing is changed")
    parser.add_argument("--takeover", action="store_true", help="replace a running watcher, and tell again what was not handled")
    args = parser.parse_args(argv)
    if args.once:
        return once(args)
    fb_common.refuse_at_night("fb_watch.py")   # the night boat watches; the laptop's watcher ends when the night is given
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # so that the lock goes away
    return watch(args)


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
