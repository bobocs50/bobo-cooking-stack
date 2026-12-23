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

fc_pending_reply.py - a request to a secondmate stays open until its answer stands on the parent channel.
From bin/fm-pending-reply-lib.sh and the marked-request part of bin/fm-send.sh.

Each routed request gets an id of 16 hex digits and a record in <home>/state/pending-replies/<id>. The message carries
corr=<id>; only a line with that token in the asked mate's own status file answers it. That the message was delivered
is no answer.

  fc_pending_reply.py send [--home <home>] <mate id> "<request>"     a "-" reads the request from stdin
  fc_pending_reply.py list [--home <home>] [--all]                   looks for answers first, then prints the open ones

Not ported: the automatic repeat of an unanswered request and its escalation. Both start from "the mate's turn is over",
which firstmate reads from the pane; a laptop terminal has none, and the tick belongs to the watcher.

Exit codes: 0 done; 1 refused or not delivered; 2 bad use.

Python 3, standard library only.
"""

import argparse
import os
import re
import secrets
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_parent_channel as channel  # type: ignore[import-not-found]  # noqa: E402

SCHEMA = "fc-pending-reply.v1"
GRACE = 120
CORR = re.compile(r"[a-f0-9]{16}")
UNDELIVERED = ("awaiting_report", "delivery_unknown", "escalated")


def folder(state):
    return os.path.join(state, "pending-replies")


def path(state, corr):
    return os.path.join(folder(state), corr)


def confirmation(state, corr):
    return os.path.join(folder(state), ".delivery-confirmed-" + corr)


def lock(state, corr):
    return fc_home.lock(os.path.join(state, ".pending-reply-%s.lock" % corr))


def get(state, corr, name):
    return fc_home.get(path(state, corr), name)


def put(state, corr, **values):
    fc_home.put(path(state, corr), **values)


def summarize(text):
    """The request on one line of at most 120 characters, control characters and an old marker taken off."""
    text = re.sub(r"[\x00-\x1f\x7f]", "", re.sub(r"[\t\r\n]", " ", text)).strip()
    if text.startswith(fc_home.FROM_FIRSTBOAT):
        text = text[len(fc_home.FROM_FIRSTBOAT):]
    text = re.sub(r"^corr=[A-Fa-f0-9]{16}\s*", "", text)
    return text if len(text) <= 120 else text[:117] + "..."


def embed(text, corr):
    """The message with the marker and this id in front; another id that stood there is replaced."""
    body = fc_home.mark(text)[len(fc_home.FROM_FIRSTBOAT):]
    return "%scorr=%s %s" % (fc_home.FROM_FIRSTBOAT, corr, re.sub(r"^corr=[A-Fa-f0-9]{16}[ \t]*", "", body))


def create(home, mate, request):
    """A new record; nothing is sent. Returns the id."""
    os.makedirs(folder(home.state), mode=0o700, exist_ok=True)
    corr = secrets.token_hex(8)
    while os.path.lexists(path(home.state, corr)):
        corr = secrets.token_hex(8)
    put(home.state, corr, schema=SCHEMA, corr_id=corr, task_id=mate, parent_home=home.path, parent_status=home.status(mate),
        request_summary=summarize(request), created_epoch=int(time.time()), delivered_epoch="", phase="awaiting_report",
        resolved_epoch="", resolved_via="", grace_secs=GRACE)
    return corr


def reusable(state, corr, mate):
    """True when a second send may carry this id: the request is the mate's and not answered."""
    if not CORR.fullmatch(corr or "") or not os.path.isfile(path(state, corr)) or get(state, corr, "task_id") != mate:
        return False
    phase = get(state, corr, "phase")
    return phase == "awaiting_report" or (phase in UNDELIVERED and not get(state, corr, "delivered_epoch"))


def prepare(state, corr):
    """Written before the send: a crash inside the send leaves "attempted", never a silent nothing."""
    if not get(state, corr, "delivered_epoch") and not os.path.isfile(confirmation(state, corr)):
        fc_home.write(confirmation(state, corr), "attempted=%d\n" % time.time(), 0o600)


def _delivered(state, corr, epoch):
    values = {}
    if not get(state, corr, "delivered_epoch"):
        values["delivered_epoch"] = epoch
    if get(state, corr, "phase") == "delivery_unknown":
        values["phase"] = "awaiting_report"
    if values:
        put(state, corr, **values)
    fc_home.remove(confirmation(state, corr))


def confirm(state, corr):
    """The send came back fine."""
    now = int(time.time())
    with lock(state, corr):
        fc_home.write(confirmation(state, corr), "confirmed=%d\n" % now, 0o600)
        if os.path.isfile(path(state, corr)):
            _delivered(state, corr, now)


def _entry(state, corr):
    """("attempted" or "confirmed", its time) of the note beside the record, or ("", 0)."""
    if not fc_home.regular(confirmation(state, corr)):
        return "", 0
    found = re.fullmatch(r"(attempted|confirmed)=([0-9]+)\s*", fc_home.read(confirmation(state, corr)))
    return (found.group(1), int(found.group(2))) if found else ("", 0)


def reconcile(state, corr):
    """True when the record now knows what became of the send: delivered, or unknown after the grace."""
    with lock(state, corr):
        if not os.path.isfile(path(state, corr)):
            return False
        if get(state, corr, "delivered_epoch"):
            fc_home.remove(confirmation(state, corr))
            return True
        word, epoch = _entry(state, corr)
        if word == "confirmed":
            _delivered(state, corr, epoch)
            return True
        grace = get(state, corr, "grace_secs")
        if word != "attempted" or time.time() - epoch < (int(grace) if grace.isdigit() else GRACE) or get(state, corr, "phase") != "awaiting_report":
            return False
        put(state, corr, phase="delivery_unknown")
        return True


def unresolved_attempt(state, corr):
    """True when a send was started and nobody knows whether it arrived."""
    return fc_home.regular(path(state, corr)) and not get(state, corr, "delivered_epoch") and _entry(state, corr)[0] == "attempted"


def reset_undelivered(state, corr):
    """The send is known to have failed: the id may be sent again. False when it was delivered after all."""
    with lock(state, corr):
        if not fc_home.regular(path(state, corr)) or get(state, corr, "delivered_epoch") or get(state, corr, "phase") not in UNDELIVERED:
            return False
        if not os.path.lexists(confirmation(state, corr)):
            return get(state, corr, "phase") == "awaiting_report"
        if _entry(state, corr)[0] != "attempted":
            return False
        put(state, corr, phase="awaiting_report")
        fc_home.remove(confirmation(state, corr))
        return True


def discard(state, corr):
    """Drop the record of a request that never arrived, so that it does not count as a missed answer."""
    if get(state, corr, "delivered_epoch"):
        return False
    fc_home.remove(confirmation(state, corr))
    fc_home.remove(path(state, corr))
    return True


def answer(state, corr):
    """The first line of the asked mate's own status file that carries this id, or None."""
    status = get(state, corr, "parent_status")
    if not os.path.isfile(status):
        return None
    token = re.compile(r"(?<![A-Za-z0-9_])corr=%s(?![A-Za-z0-9_])" % corr)
    return next((line for line in fc_home.lines(status) if token.search(line) and "pending-reply-missed" not in line), None)


def via(line):
    if re.search(r"data/.*report|report\.md|document|pointer", line):
        return "document"
    return "helper" if "via-helper" in line else "status"


def child_result(line):
    """(child, state, overall) from the closing words the report command writes; a quoted one inside the text is none."""
    found = re.search(r"[( ]via-helper child=([A-Za-z0-9._-]+) child-state=([a-z]+)\)$", line)
    if not found or found.group(1) == "-":
        return "-", "unknown", "unknown"
    state = found.group(2)
    overall = "finished" if state == "done" else "unfinished" if state in ("working", "parked", "blocked", "paused", "failed") else "unknown"
    return found.group(1), state, overall


def try_resolve(state, corr):
    """True when the request is answered, now or before. An answer also proves the delivery."""
    with lock(state, corr):
        if not os.path.isfile(path(state, corr)):
            return False
        if get(state, corr, "phase") == "resolved":
            return True
        if not get(state, corr, "delivered_epoch") and not _entry(state, corr)[0]:
            return False
        line = answer(state, corr)
        if line is None:
            return False
        now = int(time.time())
        values = {"phase": "resolved", "resolved_epoch": now, "resolved_via": via(line)}
        if os.path.exists(os.path.join(get(state, corr, "parent_home"), "config", "reply-child-state")):
            values["reply_child_id"], values["reply_child_state"], values["reply_overall"] = child_result(line)
        if not get(state, corr, "delivered_epoch"):
            values["delivered_epoch"] = now
        put(state, corr, **values)
        fc_home.remove(confirmation(state, corr))
        return True


def records(state, mate=None):
    """The ids of all records, of one mate when named."""
    try:
        names = sorted(name for name in os.listdir(folder(state)) if CORR.fullmatch(name))
    except OSError:
        return []
    return [name for name in names if mate is None or get(state, name, "task_id") == mate]


def mate_home(home, mate):
    """The home folder of a launched secondmate, from its .meta."""
    meta = home.meta(mate)
    if not fc_home.valid_id(mate) or not fc_home.regular(meta) or fc_home.get(meta, "kind") != "secondmate":
        raise fc_home.Refused("%s is not a launched secondmate of this home" % mate)
    found = fc_home.get(meta, "home")
    if channel.home_id(found) != (0, mate):
        raise fc_home.Refused("the home of %s at %s does not carry its marker" % (mate, found))
    return found


def send(home, mate, request, corr=None):
    """Send one marked request and leave its record open. Returns the id; a send that failed leaves no record."""
    if not request.strip():
        raise fc_home.Refused("the request is empty", 2)
    target = mate_home(home, mate)
    mine = corr is None
    if mine:
        corr = create(home, mate, request)
    elif not reusable(home.state, corr, mate):
        raise fc_home.Refused("the request id %s cannot be sent again to %s" % (corr, mate))
    elif unresolved_attempt(home.state, corr):
        raise fc_home.Refused("delivery for %s is unresolved; refusing to resend correlation %s" % (mate, corr))
    prepare(home.state, corr)
    sent, said = fc_home.send(target, embed(request, corr), corr)
    if not sent:
        reset_undelivered(home.state, corr)
        if mine:
            discard(home.state, corr)
        raise fc_home.Refused("the request did not reach %s: %s" % (mate, fc_home.first_line(said)))
    confirm(home.state, corr)
    return corr


def listing(home, every=False):
    rows = []
    for corr in records(home.state):
        reconcile(home.state, corr)
        try_resolve(home.state, corr)
        phase = get(home.state, corr, "phase")
        if every or phase != "resolved":
            row = {"corr": corr, "mate": get(home.state, corr, "task_id"), "phase": phase, "request": get(home.state, corr, "request_summary")}
            if phase == "resolved":
                row["answer"] = answer(home.state, corr)
            rows.append(row)
    return {"requests": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_pending_reply.py", description="Requests to secondmates and their answers.")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("send")
    one.add_argument("--home")
    one.add_argument("mate")
    one.add_argument("request")
    one = commands.add_parser("list")
    one.add_argument("--home")
    one.add_argument("--all", action="store_true")
    given = parser.parse_args(argv)
    home = fc_home.Home(given.home)
    if given.command == "list":
        return fc_home.run(listing, home, given.all)
    request = sys.stdin.buffer.read().decode("utf-8", "surrogateescape") if given.request == "-" else given.request
    return fc_home.run(lambda: {"corr": send(home, given.mate, request)})


if __name__ == "__main__":
    sys.exit(main())
