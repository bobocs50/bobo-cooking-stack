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

fc_backlog_handoff.py - hand queued backlog items over to a secondmate, whose own backlog holds them from then on.
From bin/fm-backlog-handoff.sh, the local route.

  fc_backlog_handoff.py [--home <home>] <mate id> <item id>...

Which items are in the mate's scope is firstboat's judgment. This script checks the rest: the mate's home is a real
seeded one, each item is under "## Queued" (work in flight and Done records stay), and its lines are ones the format
knows. The move itself is fc_tasks_axi.mv, the one owner of the format: whole blocks, all of them or none, and no item
torn from the one it waits for. Then the mate gets one marked message that new work is in its backlog.

Running it again is safe: an item already there is skipped. state/.backlog-handoff-<id>.wake-pending remembers the message
across a crash: prepared:<corr>:<batch> before the move, pending:<corr> after it, gone once the message is delivered.

Not ported: the outbox, its --resume-pending and the "confirmed" state (homes on another machine), and the warning about
a public reply still bound to a moved item (firstmate's public relay).

Exit codes: 0 done; 1 refused, or moved but the mate got no message (the error says which; run it again); 2 bad use.

Python 3, standard library only.
"""

import argparse
import contextlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_pending_reply as pending  # type: ignore[import-not-found]  # noqa: E402
import fc_secondmate  # type: ignore[import-not-found]  # noqa: E402
import fc_tasks_axi  # type: ignore[import-not-found]  # noqa: E402

Refused = fc_home.Refused
MESSAGE = "New routed work is in your backlog, data/backlog.md. Read it now, then act on the routed task."
SCAFFOLD = "## In flight\n\n## Queued\n\n## Done\n"
ITEM = re.compile(r"- \[[ x]\] +([^ \t]*)")


# ------------------------------------------------------------- the two backlogs


def check_file(label, path):
    if os.path.islink(path):
        raise Refused("%s must not be a symlink: %s" % (label, path))
    if os.path.exists(path) and not os.path.isfile(path):
        raise Refused("%s is not a regular file: %s" % (label, path))


def section_of(path, item):
    """The heading an item stands under, None when it is not there. Above the first heading is Queued."""
    section = "## Queued"
    for line in fc_home.lines(path) if os.path.isfile(path) else []:
        if re.match(r"##\s+", line):
            section = re.sub(r"^##\s+", "## ", line).rstrip()
            continue
        found = ITEM.match(line)
        if found and found.group(1) == item:
            return section
    return None


def odd_lines(path, item):
    """Lines below an item that are indented by one space or a tab: the format does not take them as its body."""
    inside, found = False, []
    for line in fc_home.lines(path):
        head = ITEM.match(line)
        if head or re.match(r"##\s+", line):
            if inside:
                break
            inside = bool(head) and head.group(1) == item
        elif inside and line.strip() and line[0].isspace() and not line.startswith("  "):
            found.append(line)
    return found


# ------------------------------------------------- the message, across a crash


def marker(home, mate):
    return os.path.join(home.state, ".backlog-handoff-%s.wake-pending" % mate)


def batch_id(items):
    return fc_home.sha256("".join(item + "\n" for item in sorted(items)))[:16]


def wake_state(home, mate):
    """(phase, corr, batch) of the marker, None without one."""
    path = marker(home, mate)
    if not os.path.lexists(path):
        return None
    found = re.fullmatch(r"(?:(prepared):([a-f0-9]{16}):([a-f0-9]{16})|(pending):([a-f0-9]{16}))\n?", fc_home.read(path)) if fc_home.regular(path) else None
    if not found:
        raise Refused("receiver wake state for secondmate %s is unsafe or invalid: %s" % (mate, path))
    return ("prepared", found.group(2), found.group(3)) if found.group(1) else ("pending", found.group(5), "")


def prepare(home, mate, batch):
    corr = pending.create(home, mate, MESSAGE)
    try:
        fc_home.write(marker(home, mate), "prepared:%s:%s\n" % (corr, batch), 0o600)
    except OSError:
        pending.discard(home.state, corr)
        raise


def discard_prepared(home, mate):
    corr = wake_state(home, mate)[1]
    if not pending.discard(home.state, corr):
        raise Refused("the prepared receiver wake %s for secondmate %s could not be cleared" % (corr, mate))
    fc_home.remove(marker(home, mate))


def promote(home, mate):
    fc_home.write(marker(home, mate), "pending:%s\n" % wake_state(home, mate)[1], 0o600)


def wake(home, mate):
    """Deliver the pending message, once. True when one was pending."""
    state = wake_state(home, mate)
    if state is None:
        return False
    phase, corr, _ = state
    if phase == "prepared":
        raise Refused("receiver wake for secondmate %s was prepared before its backlog became durable" % mate)
    if not fc_home.regular(pending.path(home.state, corr)) or pending.get(home.state, corr, "task_id") != mate:
        raise Refused("receiver wake for secondmate %s has no valid request record %s" % (mate, corr))
    pending.reconcile(home.state, corr)
    if not pending.get(home.state, corr, "delivered_epoch"):
        try:
            pending.send(home, mate, MESSAGE, corr)
        except Refused as error:
            raise Refused("the work is in the backlog of secondmate %s, but the receiver was not woken: %s. Run the same hand-over again"
                          % (mate, error.message))
    fc_home.remove(marker(home, mate))
    return True


# ------------------------------------------------------------------ the hand-over


def handoff(home, mate, items):
    fc_secondmate.check_id(mate)
    items = list(dict.fromkeys(items))
    with contextlib.ExitStack() as held:
        with fc_home.lock(fc_home.registry_lock(home.state)):
            held.enter_context(fc_home.lock(fc_home.handoff_lock(home.state, mate)))
        return _handoff(home, mate, items)


def _handoff(home, mate, items):
    if not os.path.isfile(home.registry):
        raise Refused("no secondmate registry at " + home.registry)
    entry = fc_secondmate.line_for(home.registry, mate)
    if not entry:
        raise Refused("secondmate %s has no home in %s" % (mate, home.registry))
    if entry["host"]:
        raise Refused("secondmate %s lives on another machine (%s); such homes are not supported here" % (mate, entry["host"]))
    path = fc_home.resolved(entry["home"])
    fc_secondmate.check_seeded(home, mate, path)
    backlog = os.path.join(path, "data", "backlog.md")
    check_file("main backlog", home.backlog)
    check_file("secondmate backlog", backlog)

    # every item is looked at before anything changes
    already = [item for item in items if section_of(backlog, item)]
    places = {item: section_of(home.backlog, item) for item in items if item not in already}
    move = [item for item, place in places.items() if place == "## Queued"]
    wrong = []
    for words, wanted in (("refusing to hand off in-flight backlog items", "## In flight"), ("refusing to hand off Done backlog items", "## Done"),
                          ("no backlog item matched these keys in " + home.backlog, None)):
        found = [item for item, place in places.items() if place == wanted]
        if found:
            wrong.append("%s: %s" % (words, " ".join(found)))
    other = [item for item, place in places.items() if place not in ("## Queued", "## In flight", "## Done", None)]
    if other:
        wrong.append("refusing to hand off non-queued backlog items: " + " ".join(other))
    if wrong:
        raise Refused("; ".join(wrong) + "; nothing was moved")

    batch, before = batch_id(items), wake_state(home, mate)
    if before and before[0] == "prepared" and before[2] != batch:
        raise Refused("a prepared receiver wake for secondmate %s belongs to a different routed batch; retry that original handoff before %s"
                      % (mate, " ".join(items)))
    result = {"mate": mate, "backlog": backlog, "moved": move, "already_present": already}
    if not move:
        if before and before[0] == "prepared":
            promote(home, mate)
        return dict(result, woken=wake(home, mate))

    odd = ["refusing to hand off %s: non-2-space continuation line: %s" % (item, line) for item in move for line in odd_lines(home.backlog, item)]
    if odd:
        raise Refused("; ".join(odd) + "; nothing was moved")
    if before and before[0] == "prepared":
        discard_prepared(home, mate)
    elif before:
        try:
            wake(home, mate)
        except Refused as error:
            raise Refused("previous receiver wake for secondmate %s is unresolved; nothing new was moved: %s" % (mate, error.message))
    prepare(home, mate, batch)
    made = not os.path.isfile(backlog)
    if made:
        fc_home.write(backlog, SCAFFOLD)
    try:
        fc_tasks_axi.mv(move, home.backlog, backlog)
    except (Refused, OSError) as error:
        if made:
            fc_home.remove(backlog)
        discard_prepared(home, mate)
        raise Refused("%s; nothing was moved" % (getattr(error, "message", None) or error))
    promote(home, mate)
    return dict(result, woken=wake(home, mate))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_backlog_handoff.py", description="Hand queued backlog items over to a secondmate.")
    parser.add_argument("--home")
    parser.add_argument("mate")
    parser.add_argument("items", nargs="+")
    given = parser.parse_args(argv)
    return fc_home.run(handoff, fc_home.Home(given.home), given.mate, given.items)


if __name__ == "__main__":
    sys.exit(main())
