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

fc_secondmate_reconcile.py - ask a secondmate to reconcile its own books, at most once per home per cooldown window.
From bin/fm-secondmate-reconcile.sh.

  fc_secondmate_reconcile.py request --snapshot <file>|-    [--home <home>]
  fc_secondmate_reconcile.py process-requests               [--home <home>]
  fc_secondmate_reconcile.py notify --snapshot <file>|-     [--home <home>]
  fc_secondmate_reconcile.py nudged <mate-id>               [--home <home>]

request           queue one snapshot document: one pending file per target in state/reconcile-notify/, a newer one
                  replaces it. Sends nothing.
process-requests  deliver the queued requests; a skipped or failed one stays for a later pass. Nothing calls it on
                  its own yet: the watcher is other work.
notify            ask every home whose snapshot row names orphan_in_flight, unowned_current or terminal_in_flight.
                  Firstboat has no fleet snapshot command yet, so --snapshot is required. It reads the same
                  documents as firstmate, named fc-fleet-snapshot.v1 or fc-bearings.v1.
nudged            the epoch second of the last ask sent to <mate-id>.

The parent only asks: it never edits the mate's files, and it expects no reply.
notify prints {"lines": [...]}: "sent: <id> <kind>", "cooldown: <id> <age>", "skipped: <id> lock",
"stale: <id> <kind>", "failed: <id> <kind>", "sent-unrecorded: <id> <kind>" and "skipped-remote: <id> <kind>"
(remote rows are not ported; their request is retired).
FC_RECONCILE_COOLDOWN_SECONDS (14400), FC_RECONCILE_REQUEST_MAX_BYTES (1048576).
Exit 0 done; 1 a send or its record failed, a request is still queued, or no nudge yet; 2 bad usage or input.
"""

import argparse
import contextlib
import json
import os
import re
import stat
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402

Refused = fc_home.Refused

KINDS = ("orphan_in_flight", "unowned_current", "terminal_in_flight")
SCHEMAS = ("fc-fleet-snapshot.v1", "fc-bearings.v1")
# Deliberately free of the sampled details: a delayed snapshot may only ask for a look at the current books.
TEXT = ("A fleet snapshot found that your home's backlog and task metadata disagreed.\n\n"
        "Please check your current books and, if they still disagree, reconcile them to match reality. "
        "Nothing outside your home has been changed, and no reply is expected.")
WHOLE = re.compile(r"[0-9]+")


def bad(message):
    return Refused(message, 2)


def setting(name, default, at_least, what):
    value = os.environ.get(name) or str(default)
    if not WHOLE.fullmatch(value) or int(value) < at_least:
        raise bad("%s must be %s" % (name, what))
    return int(value)


def cooldown_seconds():
    return setting("FC_RECONCILE_COOLDOWN_SECONDS", 14400, 0, "a whole number of seconds")


def request_max_bytes():
    return setting("FC_RECONCILE_REQUEST_MAX_BYTES", 1048576, 1, "a positive whole number")


def nudge_path(state, mate):
    return os.path.join(state, "%s.reconcile-nudged" % mate)


def last_nudge(path):
    """The recorded epoch second, or None."""
    if not fc_home.regular(path):
        return None
    try:
        value = fc_home.read(path).strip()
    except OSError:
        return None
    return int(value) if WHOLE.fullmatch(value) else None


@contextlib.contextmanager
def taken(*paths):
    """Every lock at once without waiting: yields False, holding none, when one is busy."""
    held = []
    try:
        for path in paths:
            if not fc_home.try_lock(path):
                break
            held.append(path)
        yield len(held) == len(paths)
    finally:
        for path in reversed(held):
            fc_home.unlock(path)


def identity(meta, gen):
    """"" when the sampled spawn generation is still the mate's, else "stale" or "no-identity"."""
    current = fc_home.get(meta, "spawn_gen")
    if not gen or not current:
        return "no-identity"
    return "" if current == gen else "stale"


# --------------------------------------------------------------- documents


def load(data):
    """The one snapshot document in these bytes, or None."""
    try:
        document = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return document if isinstance(document, dict) and document.get("schema") in SCHEMAS else None


def entries(document):
    """The list of mate rows of either schema."""
    if document["schema"] == "fc-bearings.v1":
        found = document.get("secondmate_reconcile")
    else:
        current = document.get("secondmate_current")
        found = current.get("records") if isinstance(current, dict) else None
    return [row for row in found if isinstance(row, dict)] if isinstance(found, list) else []


def mismatch_kind(document, row):
    if document["schema"] == "fc-bearings.v1":
        return row.get("kind")
    inventory = row.get("reconcile_inventory")
    return inventory.get("kind") if isinstance(inventory, dict) else None


def text_field(row, name):
    value = row.get(name)
    return "" if value is None or value is False else value


def rows(document):
    """(id, spawn_gen, host, kind) of every well-formed row that names a books problem."""
    found = []
    for row in entries(document):
        mate, gen, host, kind = row.get("id"), text_field(row, "spawn_gen"), text_field(row, "host"), mismatch_kind(document, row)
        if (isinstance(mate, str) and re.fullmatch(r"[A-Za-z0-9._-]+", mate)
                and isinstance(gen, str) and re.fullmatch(r"[A-Za-z0-9._-]*", gen)
                and isinstance(host, str) and not re.search(r"[\x00-\x1f\x7f]", host)
                and kind in KINDS):
            found.append((mate, gen, host, kind))
    return found


# ------------------------------------------------------------------ notify


def deliver(state, mate, gen, delivery):
    """Put the ask into the mate's inbox, under the metadata lock and only while it is still the sampled mate."""
    meta = os.path.join(state, mate + ".meta")
    with taken(os.path.join(state, ".meta-%s.lock" % mate)) as held:
        if not held or identity(meta, gen):
            return False
        home = fc_home.get(meta, "home")
        if fc_home.get(meta, "kind") != "secondmate" or fc_home.get(meta, "remote_host") or not os.path.isdir(home):
            return False
        return fc_home.send(home, fc_home.mark("delivery=%s %s" % (delivery, TEXT)), delivery)[0]


def record_nudge(state, mate, gen, delivered):
    """Start the cooldown; False when it could not be recorded."""
    meta, path = os.path.join(state, mate + ".meta"), nudge_path(state, mate)
    with taken(os.path.join(state, ".%s.reconcile.lock" % mate), os.path.join(state, ".control-%s.lock" % mate),
               os.path.join(state, ".meta-%s.lock" % mate)) as held:
        if not held or identity(meta, gen):
            return False
        delivered = max(delivered, last_nudge(path) or 0)
        try:
            fc_home.write(path, "%d\n" % delivered, 0o600)
        except OSError:
            return False
    return True


def notify_one(state, mate, gen, host, kind, cooldown):
    """The output line for one row."""
    if not gen and host:
        return "skipped-remote: %s %s" % (mate, kind)
    with taken(os.path.join(state, ".%s.reconcile.lock" % mate)) as held:
        if not held:
            return "skipped: %s lock" % mate
        last = last_nudge(nudge_path(state, mate))
        if last is not None:
            age = int(time.time()) - last
            # A clock that moved backwards must not silence the home forever.
            if 0 <= age < cooldown:
                return "cooldown: %s %d" % (mate, age)
        with taken(os.path.join(state, ".control-%s.lock" % mate), os.path.join(state, ".meta-%s.lock" % mate)) as both:
            if not both:
                return "skipped: %s lock" % mate
            reason = identity(os.path.join(state, mate + ".meta"), gen)
            if reason:
                return "%s: %s %s" % ("stale" if reason == "stale" else "failed", mate, kind)
    delivery = fc_home.sha256("%s:%s:%s" % (mate, gen, "none" if last is None else last))[:16]
    if not deliver(state, mate, gen, delivery):
        return "failed: %s %s" % (mate, kind)
    if not record_nudge(state, mate, gen, int(time.time())):
        return "sent-unrecorded: %s %s" % (mate, kind)
    return "sent: %s %s" % (mate, kind)


def notify(state, document):
    cooldown = cooldown_seconds()
    os.makedirs(state, exist_ok=True)
    lines = [notify_one(state, *row, cooldown=cooldown) for row in rows(document)]
    failed = any(line.startswith(("failed:", "sent-unrecorded:")) for line in lines)
    return {"lines": lines, "exit": 1 if failed else 0}


def notify_source(state, source):
    if not source:
        raise bad("notify requires --snapshot <file>|- (firstboat has no fleet snapshot command)")
    if source == "-":
        data = sys.stdin.buffer.read()
    else:
        if not os.path.isfile(source):
            raise bad("snapshot does not exist: %s" % source)
        with open(source, "rb") as handle:
            data = handle.read()
    document = load(data)
    if document is None:
        raise bad("input is not an fc-fleet-snapshot.v1 or fc-bearings.v1 document")
    return notify(state, document)


# ----------------------------------------------------------------- request


def request(state, source):
    if not source:
        raise bad("request requires --snapshot <file>|-")
    limit = request_max_bytes()
    folder = os.path.join(state, "reconcile-notify")
    try:
        if not os.path.lexists(folder):
            os.makedirs(state, exist_ok=True)
            with contextlib.suppress(FileExistsError):
                os.mkdir(folder, 0o700)
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            raise bad("cannot prepare the reconcile notify request directory")
        os.chmod(folder, 0o700)
    except OSError:
        raise bad("cannot prepare the reconcile notify request directory")
    if source == "-":
        data = sys.stdin.buffer.read(limit + 1)
    else:
        if not fc_home.regular(source):
            raise bad("snapshot does not exist or is unsafe: %s" % source)
        with open(source, "rb") as handle:
            data = handle.read(limit + 1)
    if len(data) > limit:
        raise bad("captured snapshot exceeds FC_RECONCILE_REQUEST_MAX_BYTES")
    document = load(data)
    if document is None:
        raise bad("input is not exactly one fc-fleet-snapshot.v1 or fc-bearings.v1 document")
    if not any(mismatch_kind(document, row) in KINDS for row in entries(document)):
        return {"result": "not-needed", "requested": []}
    published = []
    for mate, gen, host in sorted({row[:3] for row in rows(document)}):
        kept = [row for row in entries(document)
                if row.get("id") == mate and text_field(row, "spawn_gen") == gen and text_field(row, "host") == host]
        one = dict(document)
        if document["schema"] == "fc-bearings.v1":
            one["secondmate_reconcile"] = kept
        else:
            one["secondmate_current"] = dict(document["secondmate_current"], records=kept)
        final = os.path.join(folder, "request-%s.json" % fc_home.sha256(mate + "\n"))
        handle, pending = tempfile.mkstemp(prefix=".request.", dir=folder)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(json.dumps(one) + "\n")
            os.replace(pending, final)
        except OSError:
            fc_home.remove(pending)
            raise bad("cannot publish the reconcile notify request")
        if final not in published:
            published.append(final)
    if not published:
        raise bad("cannot identify reconcile notify targets")
    return {"result": "requested", "requested": published}


def queued(folder):
    """The claimed requests an earlier pass left behind, then the pending ones."""
    names = sorted(os.listdir(folder))
    found = [name for prefix in (".processing-request-", "request-") for name in names
             if name.startswith(prefix) and name.endswith(".json")]
    return [name for name in found if fc_home.regular(os.path.join(folder, name))]


def process_requests(state):
    folder = os.path.join(state, "reconcile-notify")
    processed = deferred = 0
    if os.path.isdir(folder) and not os.path.islink(folder) and queued(folder):
        with taken(os.path.join(state, ".reconcile-notify-process.lock")) as held:
            for name in queued(folder) if held else []:
                path = os.path.join(folder, name)
                if name.startswith(".processing-"):
                    claimed, original = path, os.path.join(folder, name[len(".processing-"):])
                else:
                    claimed, original = os.path.join(folder, ".processing-" + name), path
                    try:
                        os.replace(original, claimed)
                    except OSError:
                        continue
                if not fc_home.regular(claimed):
                    continue
                try:
                    found = notify_source(state, claimed)
                    retry = found["exit"] or any(line.startswith(("skipped:", "failed:", "sent-unrecorded:")) for line in found["lines"])
                except (Refused, OSError):
                    retry = True
                if not retry:
                    try:
                        fc_home.remove(claimed)
                        processed += 1
                    except OSError:
                        deferred += 1
                    continue
                deferred += 1
                # A link never replaces a newer request for the same target; that one then stands.
                try:
                    os.link(claimed, original)
                except OSError:
                    if not fc_home.regular(original):
                        continue
                with contextlib.suppress(OSError):
                    os.remove(claimed)
    return {"processed": processed, "deferred": deferred, "exit": 1 if deferred else 0}


def nudged(state, mate):
    if not mate or "/" in mate or os.sep in mate or mate.startswith("."):
        raise bad("not a task id: %s" % mate)
    path = nudge_path(state, mate)
    if not fc_home.regular(path):
        raise Refused("no reconcile nudge has been sent to %s" % mate)
    return {"mate": mate, "nudged": fc_home.read(path).strip()}


# ------------------------------------------------------------ command line


def command(args):
    cooldown_seconds()
    request_max_bytes()
    state = fc_home.Home(args.home).state
    if args.verb == "request":
        return request(state, args.snapshot)
    if args.verb == "process-requests":
        return process_requests(state)
    if args.verb == "notify":
        return notify_source(state, args.snapshot)
    return nudged(state, args.mate)


def main(argv=None):
    top = argparse.ArgumentParser(prog="fc_secondmate_reconcile.py", allow_abbrev=False)
    verbs = top.add_subparsers(dest="verb", required=True)
    for verb in ("request", "process-requests", "notify", "nudged"):
        one = verbs.add_parser(verb, allow_abbrev=False)
        one.add_argument("--home")
        if verb in ("request", "notify"):
            one.add_argument("--snapshot")
        if verb == "nudged":
            one.add_argument("mate")
    return fc_home.run(command, top.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
