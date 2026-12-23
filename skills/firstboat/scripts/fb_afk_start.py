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

fb_afk_start.py - the start of an away session (firstmate: bin/fm-afk-start.sh) and the batched digest of its escalations (firstmate:
escalate_add, escalate_digest_body, escalate_full_text_save, escalate_flush, inject_wedge_alarm and the batch part of housekeeping in
bin/fm-supervise-daemon.sh).

NO DAEMON. bin/fm-afk-start.sh execs firstmate's away daemon. firstboat has none and takes the path firstmate takes on a home that runs
no daemon: the away record (fb_afk_contract.py) is the posture, and the ordinary session goes on. What stays of the start is that a
fresh entry clears what an earlier away session left in the buffer below. The wake queue is never cleared.

ESCALATIONS. Whatever the owner has to hear while they are away is added here as one line, never written into the chat. The lines wait
in .subsuper-escalations in firstboat's folder until the oldest is FB_ESCALATE_BATCH_SECS old (default 90; 0: at once). Then all of
them become ONE single-line digest, a note in the mailbox of the boats' folder (fb_inbox.py, source away-supervisor) with its one row in
the wake queue (fb_wake.py). The digest is bounded: an item is cut at 2048 bytes, the digest at 8192, and one that was cut names a file
in .subsuper-digests/ that holds every event in full. Both watchers call tick(), so a digest needs nobody awake.
A digest that cannot be delivered stays in the buffer; after FB_MAX_DEFER_SECS (default 300) .subsuper-inject-wedged says so, and the
return brief leads with it.

Usage:
  fb_afk_start.py escalate <text>   add one event; refused (exit 1) while no away record stands: then tell the owner
  fb_afk_start.py flush             deliver the digest now
  fb_afk_start.py tick              deliver it only when it is due; what the watchers do
Exit codes: 0 done, 1 refused or not delivered (the buffer is kept), 2 a usage error.
"""

import contextlib
import hashlib
import os
import sys
import time

import fb_common

SOURCE = "away-supervisor"
ESCALATE_BATCH_SECS_DEFAULT = 90
MAX_DEFER_SECS_DEFAULT = 300
ESCALATE_DIGEST_BYTES = 8192
ESCALATE_ITEM_BYTES = 2048
ESCALATE_ITEM_MIN_BYTES = 128
ESCALATE_FULL_DIR = ".subsuper-digests"


def log(message):
    sys.stderr.write("fb-afk-start: %s\n" % message)


def state_file(name):
    return os.path.join(fb_common.home(), name)


def buffer_path():
    return state_file(".subsuper-escalations")


def wedge_path():
    return state_file(".subsuper-inject-wedged")


def remove(path):
    with contextlib.suppress(FileNotFoundError):
        fb_common.retry_permission(lambda: os.remove(path))


def seconds(name, default):
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def away():
    """An away record stands; a quiet one is an owner who is there."""
    import fb_afk_contract
    return fb_afk_contract.away_present()


def clear_stale_artifacts():
    """Only before a fresh away session: timing is what proves that these belong to an earlier one. Wake rows and notes stay."""
    with fb_common.locked(buffer_path()):
        for path in (buffer_path(), buffer_path() + ".since", wedge_path()):
            remove(path)


# ---------------------------------------------------------------- the buffer and its digest

def escalate_add(item):
    """One event into the buffer, on one line. The age of the batch counts from its first event, not from its last."""
    item = " - ".join(part.strip() for part in fb_common.scrub(str(item)).splitlines() if part.strip())
    if not item:
        return False
    path = buffer_path()
    with fb_common.locked(path):
        if not os.path.exists(path) or not os.path.getsize(path):
            fb_common.write_text(path + ".since", "%d\n" % time.time())
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(item + "\n")
    return True


def escalate_while_away(item):
    """For the scripts that hold something for the owner: an escalation when they are away, nothing when they are there. The caller's own
    work is done already, so a buffer that cannot be written is said on stderr and never fails it."""
    try:
        return away() and escalate_add(item)
    except (OSError, fb_common.FirstboatError) as error:
        log("the escalation could not be buffered (%s): %s" % (error, item))
        return False


def _utf8_prefix(raw, most):
    """The longest prefix of raw that fits in `most` bytes without splitting a character."""
    return raw[:most].decode("utf-8", "ignore").encode("utf-8")


def escalate_digest_body(items):
    """(the items joined with " | " inside the byte budget, True when one was cut or left out)."""
    body, bounded, shown, remaining = b"", False, 0, ESCALATE_DIGEST_BYTES
    for item in items:
        raw, sep = item.encode("utf-8"), b" | " if shown else b""
        room = remaining - len(sep)
        if room < ESCALATE_ITEM_MIN_BYTES:
            bounded = True
            continue
        most = min(ESCALATE_ITEM_BYTES, room)
        if len(raw) > most:
            cut = _utf8_prefix(raw, most)
            raw = cut + b" [+%d bytes]" % (len(raw) - len(cut))
            bounded = True
        body += sep + raw
        remaining -= len(sep) + len(raw)
        shown += 1
    if shown < len(items):
        body += b" | +%d more event(s)" % (len(items) - shown)
    return body.decode("utf-8"), bounded


def escalate_full_text_save(text, ident):
    """Every buffered event in full. Named by the digest's id: a retry of the same buffer uses the same file."""
    path = os.path.join(state_file(ESCALATE_FULL_DIR), "digest-%s" % ident)
    if not os.path.isfile(path):
        fb_common.write_text(path, text)
    return path


def inject(message, ident):
    """firstmate types the digest into the captain's pane. Here it is a note in the mailbox, which queues its one wake row; the request id
    makes a repeat after a crash the same note."""
    import fb_inbox
    fb_inbox.note(fb_common.home(), message, SOURCE, "fb-digest-" + ident)


def escalate_flush():
    """The buffer as one digest. (True, "") when it was delivered or empty; (False, why) with the buffer kept."""
    path = buffer_path()
    try:
        with fb_common.locked(path):
            if not os.path.exists(path) or not os.path.getsize(path):
                return True, ""
            text = fb_common.read_text(path)
            items = text.rstrip("\n").split("\n")
            since = fb_common.read_text(path + ".since") if os.path.isfile(path + ".since") else ""
            ident = hashlib.sha256((since + text).encode("utf-8")).hexdigest()[:20]
            body, bounded = escalate_digest_body(items)
            if bounded:
                body += " (digest bounded; full text of every event: %s)" % escalate_full_text_save(text, ident)
            inject("Supervisor escalate (%d event(s)): %s (held for the captain's return)" % (len(items), body), ident)
            for done in (path, path + ".since", wedge_path()):
                remove(done)
        return True, ""
    except (OSError, UnicodeDecodeError, fb_common.FirstboatError) as error:
        return False, str(error) or type(error).__name__


def _oldest_line_age(now):
    """Seconds since the first event of the batch; very old when nothing says when."""
    try:
        return now - int(fb_common.read_text(buffer_path() + ".since"))
    except (OSError, ValueError):
        return 999999


def inject_wedge_alarm(age, why):
    """At most once in a max-defer window: the marker is the throttle."""
    with contextlib.suppress(OSError):
        if time.time() - os.path.getmtime(wedge_path()) < seconds("FB_MAX_DEFER_SECS", MAX_DEFER_SECS_DEFAULT):
            return
    fb_common.write_text(wedge_path(), "fb away-mode inject WEDGED: %ds undelivered as of %s; last delivery failure: %s\n"
                         % (age, fb_common.stamp(), " ".join(why.split())))


def tick():
    """The batch part of firstmate's housekeeping: deliver when due, and say so on disk when that fails for too long. Never raises."""
    try:
        if not os.path.exists(buffer_path()) or not away():
            return
        age = _oldest_line_age(time.time())
        if age < seconds("FB_ESCALATE_BATCH_SECS", ESCALATE_BATCH_SECS_DEFAULT):
            return
        done, why = escalate_flush()
        most = seconds("FB_MAX_DEFER_SECS", MAX_DEFER_SECS_DEFAULT)
        if not done and 0 < most <= age:
            inject_wedge_alarm(age, why)
    except (OSError, fb_common.FirstboatError):
        pass   # the buffer is on disk: the next tick or the return tries again


# ---------------------------------------------------------------- what the return reads

def delivered(since):
    """The digests of this away window from the mailbox, oldest first, answered ones too; without a window the unanswered ones."""
    import fb_inbox
    inbox = fb_inbox.inbox_dir(fb_common.home())
    notes = fb_inbox.notes_in(inbox) + (fb_inbox.notes_in(os.path.join(inbox, "handled")) if since is not None else [])
    start = fb_common.stamp(since) if since is not None else ""
    return sorted((note for note in notes if note.get("source") == SOURCE and note.get("at", "") >= start), key=lambda note: note["id"])


def usage():
    return __doc__[__doc__.index("Usage:"):]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    fb_common.utf8_output()
    if argv and (argv[0] == "help" or "--help" in argv or "-h" in argv):
        sys.stdout.write(usage())
        return 0
    try:
        if argv[:1] == ["escalate"] and len(argv) == 2 and argv[1].strip():
            if not away():
                log("no away record stands: the captain is here, so tell them")
                return 1
            escalate_add(argv[1])
            tick()
            sys.stdout.write("held for the captain's return\n")
            return 0
        if argv == ["flush"]:
            done, why = escalate_flush()
            if not done:
                log("the digest was not delivered, the buffer is kept: %s" % why)
            return 0 if done else 1
        if argv == ["tick"]:
            tick()
            return 0
    except (OSError, fb_common.FirstboatError) as error:
        log(error)
        return 1
    sys.stderr.write(usage())
    return 2


if __name__ == "__main__":
    sys.exit(main())
