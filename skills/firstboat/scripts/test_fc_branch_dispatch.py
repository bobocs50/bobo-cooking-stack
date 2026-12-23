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

test_fc_branch_dispatch.py - the offer rule and the wake's text (fc_branch_dispatch.py), and the report surface
(fc_branch_report.py). Run: python test_fc_branch_dispatch.py

From firstmate's tests/fm-supervision-host-drain.test.sh and tests/fm-supervision-host.test.sh. Temp folders, no process of a crew.
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_branch_dispatch as dispatch  # noqa: E402
import fc_branch_outcome as store  # noqa: E402
import fc_branch_report as report  # noqa: E402

FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def home(tmp, decisions=()):
    path = tempfile.mkdtemp(dir=tmp)
    os.environ["FIRSTBOAT_HOME"] = path
    boats = [{"name": "boat-%d" % n, "id": "b%d" % n, "state": "running", "task": task} for n, task in enumerate(("parser", "login"), 1)]
    boats.append({"name": "boat-9", "id": "b9", "state": "running"})
    fb_common.write_text(os.path.join(path, "state.json"), json.dumps({
        "version": 1, "settings": {}, "projects": {}, "boats": boats, "tasks": [{"slug": one, "kind": "ship", "state": "working"} for one in ("parser", "login")],
        "decisions": [{"id": "D1", "task": one, "question": "?", "state": "open"} for one in decisions]}))
    return path


def repo(tmp):
    folder = os.path.join(tempfile.mkdtemp(dir=tmp), ".firstclaude")
    fb_common.write_text(os.path.join(folder, "crew.md"), "# Tasks\n\n| Task | State |\n|---|---|\n| api | working |\n")
    return folder


def event(kind, *names, **more):
    line = {"event": kind, "boats": [name for name in names if " " not in name], "evidence": more.get("evidence", {})}
    copilots = [name for name in names if " " in name]
    if copilots:
        line["copilots"] = copilots
    if more.get("other"):
        line["other"] = more["other"]
    return line


def queue(folder, line):
    """The rows a watcher writes for its line, and the line itself."""
    for part in [line] + line.get("other", []):
        alone = {key: value for key, value in part.items() if key != "other"}
        fb_wake.append(folder, part["event"], ",".join(part["boats"] + part.get("copilots", [])), json.dumps(alone, sort_keys=True))
    return json.dumps(line)


def verdict(folder, line, afk=False):
    return dispatch.branch_offer_for_wake(folder, queue(folder, line), afk)


def offers(tmp):
    for kind in dispatch.KINDS:
        found = verdict(home(tmp), event(kind, "boat-1"))
        check("%s is the session's, scoped to its task" % kind, found["eligible"] and found["tasks"] == ["parser"] and not found["unscoped"], found)
    for kind in dispatch.CHECKS + dispatch.DECISIONS:
        folder = home(tmp)
        found = verdict(folder, event(kind, "boat-1"))
        check("%s stays the captain's" % kind, not found["eligible"] and not found["rows"] and not found["corrupted"], found)
        found = dispatch.branch_offer_for_wake(folder, json.dumps(event(kind, "boat-1")), True)
        check("%s is taken while the user is away" % kind, found["eligible"] and found["rows"] == [1], found)
    check("an empty queue offers nothing", dispatch.scope_for_unread_wake(home(tmp))["status"] == "empty")
    check("a line that is no event is not offered", not dispatch.branch_offer_for_wake(home(tmp), "boom")["eligible"])

    folder = home(tmp)
    queue(folder, event("pr", "boat-1"))
    found = verdict(folder, event("stalled", "boat-2"))
    check("a check row in the queue does not stop another event, and is not claimed", found["eligible"] and found["rows"] == [2], found)
    found = verdict(home(tmp), event("stalled", "boat-1", other=[event("limit")]))
    check("a main-only part under other sends the whole event to main", not found["eligible"], found)
    found = verdict(home(tmp), event("report", "boat-1", "boat-2"))
    check("one event of two boats is two tasks", found["tasks"] == ["login", "parser"], found)

    folder = home(tmp, decisions=["parser"])
    check("a task with an open decision is the captain's", not verdict(folder, event("stalled", "boat-1"))["eligible"])
    found = verdict(folder, event("stalled", "boat-2"))
    check("another task is not held up by it", found["eligible"] and found["rows"] == [2], found)
    folder = home(tmp)
    queue(folder, event("question", "boat-1"))
    check("an unread question keeps the later events of its task with main", not verdict(folder, event("stopped", "boat-1"))["eligible"])

    for label, line in (("a boat nobody knows", event("stalled", "boat-7")), ("a boat without a task", event("gone", "boat-9")), ("a row that names nobody", event("stalled")),
                        ("an unknown kind", event("surprise", "boat-1"))):
        for afk in (False, True):
            found = verdict(home(tmp), line, afk)
            check("%s is unsafe%s" % (label, " while away too" if afk else ""), found["corrupted"] and not found["eligible"], found)

    found = verdict(home(tmp), event("report", "copilot fix"))
    check("a Copilot is its own id", found["eligible"] and found["tasks"] == ["copilot-fix"], found)
    folder = home(tmp)
    fb_wake.append(folder, "note", "20261223-a1", "{}")
    fb_wake.append(folder, "signal", "ios", "done: PR 4")
    fb_wake.append(folder, "signal", "web", "needs-decision: which one")
    found = dispatch.scope_for_unread_wake(folder)
    check("a note and a second mate's signal are taken, its question is not", found["tasks"] == ["20261223-a1", "ios"] and found["rows"] == [1, 2], found)

    folder = home(tmp)
    found = verdict(folder, event("timeout", evidence={"past_expected": ["parser"]}))
    check("a heartbeat is unscoped", found["eligible"] and found["heartbeat"] and found["unscoped"] and found["rows"] == [1], found)
    found = verdict(folder, event("stalled", "boat-1"))
    check("another wake leaves the heartbeat's row alone", found["rows"] == [2] and not found["unscoped"], found)
    check("a timeout with a pull request nobody could read is a check", not verdict(home(tmp), event("timeout", evidence={"prs_not_read": ["api"]}))["eligible"])

    folder = repo(tmp)
    fb_wake.append(folder, "stalled", "api", "{}")
    check("a laptop crewmate resolves through crew.md", dispatch.scope_for_unread_wake(folder)["tasks"] == ["api"])
    os.remove(os.path.join(folder, "crew.md"))
    check("a crew.md that is gone is unsafe", dispatch.scope_for_unread_wake(folder)["corrupted"])


def merged(tmp):
    """The events of the mailbox and of the timers: their rows were in the queue before the event, under keys of their own."""
    import fb_watch_ticks
    import fc_supervision_host
    import fc_watch

    def dropped(folder, line):
        host = fc_supervision_host.Host.__new__(fc_supervision_host.Host)
        host.state = folder
        return host.handled_before(line)

    def line(event, evidence):
        return json.dumps({"event": event, "slugs": [], "evidence": evidence})

    folder = repo(tmp)
    seq = fb_wake.append(folder, "check", "progress-orphan:api", "progress-orphan api queued-ready")["seq"]
    for name, evidence in (("check", fb_watch_ticks.evidence(folder, ["progress-orphan api queued-ready"])), ("note", fc_watch.mail(folder))):
        text = line(name, evidence)
        check("a check row in the event %s reaches main" % name, not dropped(folder, text) and not dispatch.branch_offer_for_wake(folder, text)["eligible"], text)
    fb_wake.drain(folder, "captain")
    fb_wake.ack(folder, "captain", [seq])
    check("once it is acknowledged the event is old", dropped(folder, text))

    import fb_watch
    known = dispatch.KINDS + dispatch.CHECKS + dispatch.DECISIONS + getattr(dispatch, "INBOX", ()) + dispatch.OWN_ID + dispatch.IDLE + (dispatch.HEARTBEAT,)
    check("every event of both watchers has its place", set(fc_watch.EXIT) | set(fb_watch.EXIT) <= set(known), sorted((set(fc_watch.EXIT) | set(fb_watch.EXIT)) - set(known)))
    for kind in ("doorbell", "unread"):
        folder = home(tmp)
        check("%s goes to main" % kind, not verdict(folder, event(kind, "boat-1"))["eligible"])
        found = verdict(folder, event("stalled", "boat-2"))
        check("%s in the queue does not stop another event" % kind, found["eligible"] and found["rows"] == [2], found)
        check("%s goes to main while the user is away too" % kind, dispatch.scope_for_unread_wake(folder, afk=True)["corrupted"])

    import fb_afk_start
    folder = home(tmp)
    fb_afk_start.inject("Supervisor escalate (1 event(s)): login refused", "x1")
    found = dispatch.scope_for_unread_wake(folder, afk=True)
    check("the away session's own digest waits for the return: nothing to claim, and nobody is woken", found["rows"] == [] and not found["corrupted"], found)
    queue(folder, event("stalled", "boat-1"))
    found = dispatch.scope_for_unread_wake(folder, afk=True)
    check("the other rows are taken beside it", found["rows"] == [2] and found["tasks"] == ["parser"], found)

    folder = repo(tmp)
    fb_wake.append(folder, "note", "20261223-a1", "hello")
    text = line("note", fc_watch.mail(folder))
    found = dispatch.branch_offer_for_wake(folder, text)
    check("the event note with a note is the session's", not dropped(folder, text) and found["eligible"] and found["tasks"] == ["20261223-a1"], found)
    fb_wake.append(folder, "check", "merged-api-1", "merge landed")
    check("with an outcome beside it, the whole event is main's", not dispatch.branch_offer_for_wake(folder, line("note", fc_watch.mail(folder)))["eligible"])


def texts(tmp):
    plain = dispatch.branch_wake_prompt("{...}\n", "the report command")
    check("the wake's text", plain == "FIRSTBOAT SUPERVISION WAKE: {...}\n\nHandle this per your operating procedure and finish with the report command.", plain)
    fed = dispatch.branch_wake_prompt("x", "r", mirror="[captain] keep the old API\n")
    check("the mirror stands at its head", fed.startswith(dispatch.MAIN_DIALOG_MIRROR_HEADER + "\n[captain] keep the old API\n\nFIRSTBOAT"), fed)
    away = dispatch.branch_wake_prompt("x", "r", dispatch.away_posture_tail("  your words (verbatim):\n    merge it\n"))
    check("the away tail ends with the record", "POSTURE: AWAY" in away and away.endswith("    merge it") and "widen nothing" in away)
    check("without a read-back it says so", dispatch.away_posture_tail("").endswith(dispatch.NO_READBACK))
    done = subprocess.run([sys.executable, os.path.join(HERE, "fc_branch_dispatch.py"), "wake-prompt", "--report", "r", "--mirror-file", os.path.join(tmp, "none")],
                          input="x", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", timeout=60)
    check("a feed that cannot be read ends with 3", done.returncode == 3, done.stdout)


def reporting(tmp):
    folder = home(tmp)

    def turn(**more):
        fb_common.write_text(os.path.join(folder, report.TURN_FILE), json.dumps(dict({
            "turn": "t1", "rows": [1], "tasks": ["parser"], "unscoped": False, "wake": "stalled", "posture": "attended"}, **more)))

    def code(*args, **more):
        try:
            return report.report(folder, *args, **more)
        except fb_common.FirstboatError as error:
            return error.code

    os.environ.pop("FM_SUPERVISION_ACTOR", None)
    turn()
    check("the captain does not report", code("parser", "routine", "x") == 3)
    os.environ["FM_SUPERVISION_ACTOR"] = "branch"
    check("nor a shell without a turn", code("parser", "routine", "x") == 3)
    os.environ["FM_BRANCH_REPORT_TURN"] = "t0"
    check("nor one whose turn is over", code("parser", "routine", "x") == 3)
    os.environ["FM_BRANCH_REPORT_TURN"] = "t1"
    check("fleet and a remembered task are refused", code("fleet", "routine", "x") == 3 and code("login", "routine", "x") == 3 and store.listed(folder) == [])
    check("bad input is 2", code("parser", "routine", " ") == 2 and code("parser", "captain", "x", silent=True) == 2)
    said = code("parser", "routine", "nudged")
    check("a routine outcome is recorded with the turn's wake", said == "recorded seq 1 [routine]; it waits in the outcome store for MAIN" and store.listed(folder)[0]["wake"] == "stalled", said)
    check("a captain one says where it goes", code("parser", "captain", "ready").endswith("MAIN processes it from its next drain"))
    check("the host finds both receipts", report.receipts(folder, "t1") == [(1, "routine", "parser"), (2, "captain", "parser")] and report.receipts(folder, "t2") == [])
    turn(unscoped=True)
    check("a heartbeat may report fleet", code("fleet", "routine", "all quiet", silent=True).endswith("silent outcome remains in the outcome store"))
    turn(posture="away")
    check("after the return a visible outcome is queued", code("parser", "routine", "restarted").endswith("queued for MAIN to relay"))
    rows = fb_wake.read_rows(folder)
    check("as a check row with its number", [(row["kind"], row["key"]) for row in rows] == [("check", "supervision-host-return:4")] and "restarted" in rows[0]["payload"], rows)
    code("parser", "routine", "same", silent=True)
    check("a silent one is not", len(fb_wake.read_rows(folder)) == 1)
    fb_common.write_text(os.path.join(folder, ".afk-contract"), "entered: 2026-12-23T10:00:00Z\n")
    check("while the user is away it waits", code("parser", "captain", "ready").endswith("waits in the outcome store for MAIN") and len(fb_wake.read_rows(folder)) == 1)
    fb_common.write_text(os.path.join(folder, ".afk-contract"), "mode: quiet\n")
    check("quiet mode is a present user", not dispatch.afk_posture_record_present())
    with open(os.path.join(folder, store.STORE), "a", encoding="utf-8") as handle:
        handle.write("{")
    check("a damaged store records nothing and gives no receipt", code("parser", "routine", "x") == 1 and len(report.receipts(folder, "t1")) == 6, report.receipts(folder, "t1"))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        for part in (offers, merged, texts, reporting):
            part(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
