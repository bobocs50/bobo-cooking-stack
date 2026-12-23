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

fc_secondmate_restart.py - restart secondmates onto the current skill, their open records written down first.
From bin/fm-secondmate-restart.sh and bin/fm-secondmate-restart-lib.sh.

  fc_secondmate_restart.py [--home <home>] <mate id>...

A running session holds the pages it has read, and nothing reloads them; only a new session surely reads the new ones.
The price is the chat, so there are two steps, and the first one is a gate:
  1. Every mate is asked, in one marked request, to write down the open work that only its chat holds. All requests go
     out before any restart.
  2. A mate is restarted when its own answer to that request stands on the parent channel, never because time passed. No
     answer in time: the chat is kept, the request stays open, and the mate is only told to read the pages again.
Restarts run beside each other and beside the waiting. fc_secondmate.py restart does one: every check that can refuse
comes before the old session is stopped. What fails after that is reported as unknown.

FC_SECONDMATE_PERSIST_WAIT   seconds to wait for a mate's answer (900)
FC_SECONDMATE_PERSIST_POLL   seconds between two looks (5)

Not ported: mates on another machine, and the pins for harness, model and effort; a restart keeps the recorded settings.

Exit codes: 0 every mate restarted; 3 one was only nudged or not reached; 1 no such home; 2 bad use.

Python 3, standard library only.
"""

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_pending_reply as pending  # type: ignore[import-not-found]  # noqa: E402
import fc_secondmate  # type: ignore[import-not-found]  # noqa: E402

Refused = fc_home.Refused
PERSIST = (
    "Firstboat was updated and I am about to restart your session so it comes up on the current instructions and launch-time settings, which "
    "drops your conversation but keeps every durable record. Before that, persist the open work you are holding only in this conversation, and "
    "nothing else: file a task for each open record that exists only in this conversation, including any captain call you had formed but never "
    "registered, and correct any task whose status no longer reflects what you now know. Do NOT run the memory, learnings, or captain-preference "
    "sweeps. Then reply on your parent channel saying it is done, or saying what you deliberately left alone and why.")
NUDGE = "Firstboat was updated to the latest. Please read skills/firstboat/SKILL.md in your home again to pick up the new instructions."


def capable(home, mate):
    """Refused when a restart of this mate could not be proven; nothing has been touched yet."""
    meta = home.meta(mate)
    if not fc_home.regular(meta):
        raise Refused("no durable record for this secondmate in this home")
    if fc_home.get(meta, "kind") != "secondmate":
        raise Refused("the durable record is not a secondmate's")
    if fc_home.get(meta, "harness") != "claude":
        raise Refused("its worker runtime '%s' has no verified restart mechanics for a secondmate" % (fc_home.get(meta, "harness") or "none"))
    state = fc_secondmate.session_state(home, mate)
    if state != "alive":
        raise Refused("it has no live session that could be proven stopped and back (%s)" % state)


def nudge(home, mate, why):
    """The ordinary "read it again". It is a partial reload and never reported as more."""
    try:
        path = pending.mate_home(home, mate)
        fc_secondmate.bring_up_to_date(path)
        pending.send(home, mate, NUDGE)
    except (Refused, OSError) as error:
        return {"id": mate, "result": "unreached",
                "why": "%s; the re-read message could not be delivered either: %s" % (why, getattr(error, "message", None) or error)}
    return {"id": mate, "result": "nudged", "why": why}


def start(home, mate):
    argv = [sys.executable, os.path.join(HERE, "fc_secondmate.py"), "restart", "--home", home.path, mate]
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def outcome(mate, worker):
    """What a finished restart says. A worker that died without a word is unknown, never a success."""
    said = worker.communicate()[0].decode("utf-8", "replace").strip()
    try:
        record = json.loads(said.splitlines()[-1])
    except (ValueError, IndexError):
        record = {}
    if worker.returncode == 0 and record.get("ok"):
        return dict({"id": mate, "result": "restarted", "pid": record.get("pid")}, **({"note": record["note"]} if record.get("note") else {}))
    why = record.get("error") or fc_home.first_line(said) or "the restart worker exited before publishing an outcome"
    return {"id": mate, "result": "unreached", "why": "the restart outcome is unknown: " + why}


def restart(home, mates, wait, poll):
    if not os.path.isdir(home.state):
        raise Refused("state dir %s is missing; secondmates cannot be resolved for %s" % (home.state, home.path))
    rows, asked, running = {}, {}, {}
    refused = {}
    for mate in mates:
        try:
            capable(home, mate)
        except Refused as error:
            refused[mate] = error.message
            continue
        try:
            asked[mate] = (pending.send(home, mate, PERSIST), time.time() + wait)
        except (Refused, OSError) as error:
            refused[mate] = "the request to write down its open work could not be delivered: %s" % (getattr(error, "message", None) or error)
    for mate, why in refused.items():
        rows[mate] = nudge(home, mate, why)
    while asked or running:
        looked = time.time()
        for mate in list(asked):  # every answer that is there comes before any timeout
            if pending.try_resolve(home.state, asked[mate][0]):
                del asked[mate]
                running[mate] = start(home, mate)
        for mate in list(asked):
            corr, deadline = asked[mate]
            if looked < deadline:
                continue
            del asked[mate]
            if pending.try_resolve(home.state, corr):  # it came between the look and the timeout
                running[mate] = start(home, mate)
            else:
                rows[mate] = nudge(home, mate, "it did not confirm within %ds that its open work is written down, so its conversation was not spent" % wait)
        for mate in list(running):
            if running[mate].poll() is not None:
                rows[mate] = outcome(mate, running.pop(mate))
        if asked or running:
            left = [deadline - time.time() for _, deadline in asked.values()]
            time.sleep(max(0.05, min(left + [poll, 0.5 if running else poll])))
    counts = {name: sum(row["result"] == name for row in rows.values()) for name in ("restarted", "nudged", "unreached")}
    return dict({"secondmates": [rows[mate] for mate in mates]}, exit=0 if counts["restarted"] == len(mates) else 3, **counts)


def seconds(name, default, least):
    text = os.environ.get(name) or str(default)
    if not text.isdigit() or int(text) < least:
        raise Refused("%s must be a whole number of at least %d: %s" % (name, least, text), 2)
    return int(text)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_secondmate_restart.py", description="Restart secondmates, their open records written down first.")
    parser.add_argument("--home")
    parser.add_argument("mates", nargs="+")
    given = parser.parse_args(argv)
    for mate in given.mates:
        if not fc_home.valid_id(mate):
            parser.error("invalid secondmate id: " + mate)
    return fc_home.run(lambda: restart(fc_home.Home(given.home), list(dict.fromkeys(given.mates)), seconds("FC_SECONDMATE_PERSIST_WAIT", 900, 0),
                                       seconds("FC_SECONDMATE_PERSIST_POLL", 5, 1)))


if __name__ == "__main__":
    sys.exit(main())
