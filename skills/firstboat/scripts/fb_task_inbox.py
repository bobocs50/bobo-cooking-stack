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

fb_task_inbox.py - the per-task steering inbox: durable records plus a constant doorbell.
From bin/fm-task-inbox-lib.sh, function by function, under the same names without fm_task_inbox_.

ONE owner of the steering-inbox contract: the record format, sequence allocation, the idempotent re-enqueue dedup, the
handled/ acknowledgement, the self-describing doorbell line, and the re-ring ladder policy. fb_send.py writes and rings,
fb_inbox_watch.py (called by fb_watch.py and fc_watch.py) polls and re-rings, the brief templates tell the worker how to
read and acknowledge; none of them restates the format.

The payload moves to the filesystem, which is reliable; the terminal carries only a short constant line, which need not be
reliable because ringing it again is free. A duplicated doorbell is a no-op (the worker finds the inbox handled), a swallowed
one is detected by the missing acknowledgement and rung again on a bounded schedule.

Layout under <root> (a boat: ~/firstboat/inbox on the boat itself; the laptop's crew: <repo>/.firstclaude/crew-inbox):
  <task>/NNN.msg       one durable steer, numeric sequence, atomic rename
  <task>/handled/      the worker's `mv` here IS the acknowledgement
  <task>/.seq.lock     serializes sequence allocation across writers
  <task>/.ring-state   re-ring ladder: "<msg>\\t<count>\\t<epoch>"
  <task>/.busy-state   consecutive busy deferrals: "<msg>\\t<count>\\t<since-epoch>"
  <task>/.escalated    oldest message already surfaced as unread, so later polls do not surface it again
  <task>/.retry-ring   name of a fire-and-forget record still owed its one retry ring

Record format:
  schema=fm-task-inbox.v1
  at=<utc timestamp>
  body-terminator=1          the writer added exactly one final newline
  delivery=fire-and-forget   only when the re-ring ladder must ignore it
  request=<id>               only from a transport that can fail with completion unknown (a boat); see write_idempotent
  --
  <exact message text; newlines are legal>

Sequence numbers are never reused within a task: allocation scans the inbox and handled/. Concurrent writers serialize on
.seq.lock; the worst racing outcome is ordering, never loss.

Ladder (due_action): an unhandled message older than the grace is due one delivery attempt per grace period; after the
maximum of attempts without an acknowledgement it escalates. Due actions deferred because the worker is busy consume a
separate durable budget. The wake is queued before .escalated is written: a crash may repeat a wake and never loses one.

  python fb_task_inbox.py write --root R --task T --text-file F [--request ID] [--fire-and-forget]
  python fb_task_inbox.py call --root R --task T <function> [<record>]     one ladder step, for a caller on another machine
Both print one JSON line; exit 0 done, 1 not done. fb_send.py puts this file and fc_text.py on a boat and calls them there.

Tunables (env): FM_TASK_INBOX_GRACE_SECS (90), FM_TASK_INBOX_RING_MAX (3), FM_TASK_INBOX_BUSY_MAX (2),
FM_TASK_INBOX_LOCK_WAIT_SECS (5). The switch wait-no-turns is a file in <firstboat home>/config (FM_CONFIG_OVERRIDE).

Python 3, standard library only.
"""

import argparse
import contextlib
import json
import os
import re
import shlex
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_text  # type: ignore[import-not-found]  # noqa: E402

SCHEMA = "fm-task-inbox.v1"
GRACE_DEFAULT = 90
RING_MAX_DEFAULT = 3
BUSY_MAX_DEFAULT = 2
LOCK_WAIT_DEFAULT = 5
DOORBELL_HEAD = ": Firstboat instruction waiting:"
FIRE_AND_FORGET = "fire-and-forget"
REQUEST = re.compile(r"[A-Za-z0-9-]{1,64}")
TASK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")    # a folder name and nothing else: checked before any path is built from it
NEVER = 999999    # the age of a file that is not there


class NotWritten(Exception):
    """The record or its bookkeeping could not be written; nothing partial is left."""


def digits(text):
    return bool(re.fullmatch(r"[0-9]+", text or ""))


def number(name, default):
    text = os.environ.get(name, "")
    return int(text) if digits(text) else default


def grace_secs():
    return number("FM_TASK_INBOX_GRACE_SECS", GRACE_DEFAULT)


def ring_max():
    return number("FM_TASK_INBOX_RING_MAX", RING_MAX_DEFAULT)


def busy_max():
    text = os.environ.get("FM_TASK_INBOX_BUSY_MAX", "")
    if not digits(text) or len(text) > 9 or int(text) == 0:
        return BUSY_MAX_DEFAULT
    return int(text)


def config_dir():
    """firstmate's config/: the same folder as the other switches of firstboat's home."""
    home = os.environ.get("FIRSTBOAT_HOME") or os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "firstboat")
    return os.environ.get("FM_CONFIG_OVERRIDE") or os.path.join(home, "config")


# ---------------------------------------------------------------- small files

def first_line(path):
    """The first line of a bookkeeping file, "" when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.readline().rstrip("\n")
    except OSError:
        return ""


def put_line(path, line):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")


def path_age(path, now):
    try:
        return int(now) - int(os.stat(path).st_mtime)
    except OSError:
        return NEVER


def drop(path):
    """rm -f: True when it is gone."""
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


# ---------------------------------------------------------------- the records

def inbox_dir(root, task):
    return os.path.join(root, task)


def handled_dir(root, task):
    return os.path.join(root, task, "handled")


def seq_of(name):
    """Numeric sequence of one record's name, or None for a name that is no record."""
    found = re.fullmatch(r"([0-9]+)\.msg", name)
    return int(found.group(1)) if found else None


def records(folder):
    """The paths of the records in one folder, in numeric order."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return [os.path.join(folder, name) for _, name in sorted((seq_of(name), name) for name in names if seq_of(name) is not None)]


def next_seq(folder):
    """Next unused sequence, scanning the inbox AND handled/. The caller holds .seq.lock."""
    used = [seq_of(os.path.basename(path)) for one in (folder, os.path.join(folder, "handled")) for path in records(one)]
    return "%03d" % (max(used + [0]) + 1)


@contextlib.contextmanager
def lock_acquire(folder):
    try:
        with fc_text.locked(os.path.join(folder, ".seq"), wait=number("FM_TASK_INBOX_LOCK_WAIT_SECS", LOCK_WAIT_DEFAULT)):
            yield
    except fc_text.LockBusy as error:
        raise NotWritten(str(error))


def write_record_locked(folder, text, delivery_mode="", request=""):
    """Write one record into the next sequence slot: temp-write, then atomic rename. The caller holds .seq.lock."""
    body = text.encode("utf-8")
    head = ["schema=" + SCHEMA, "at=" + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())]
    if not body.endswith(b"\n"):
        head.append("body-terminator=1")
        body += b"\n"
    if delivery_mode == FIRE_AND_FORGET:
        head.append("delivery=" + FIRE_AND_FORGET)
    if request:
        head.append("request=" + request)
    record = os.path.join(folder, next_seq(folder) + ".msg")
    handle, staging = tempfile.mkstemp(prefix=".staging.", dir=folder)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write("\n".join(head + ["--", ""]).encode("utf-8") + body)
            out.flush()
            os.fsync(out.fileno())
        os.replace(staging, record)
    except OSError:
        drop(staging)
        raise
    return record


def write(root, task, text, delivery_mode="", request=""):
    """Durably enqueue one steer. Returns the record's path; NotWritten leaves no partial record."""
    folder = inbox_dir(root, task)
    try:
        os.makedirs(handled_dir(root, task), exist_ok=True)
        with lock_acquire(folder):
            return write_record_locked(folder, text, delivery_mode, request)
    except OSError as error:
        raise NotWritten("%s: %s" % (folder, error))


def write_idempotent(root, task, text, delivery_mode="", request=""):
    """Durably enqueue one steer at most once: a record with the exact same body and delivery mode, unhandled or in handled/,
    is returned instead of a new one. For a transport that can fail with completion unknown: running the same enqueue again
    lands on the same record. firstmate tells two requests with equal words apart by a correlation token inside the body;
    here that is the header request=<id>: with a request id only a record with that id is the same request."""
    folder = inbox_dir(root, task)
    want = text.encode("utf-8")
    try:
        os.makedirs(handled_dir(root, task), exist_ok=True)
        with lock_acquire(folder):
            # handled/ is listed only AFTER the pending records: an acknowledgement in between must stay visible
            for scan in (folder, os.path.join(folder, "handled")):
                for path in records(scan):
                    there, raw = follow(path)
                    if raw is None or is_fire_and_forget(there) != (delivery_mode == FIRE_AND_FORGET):
                        continue
                    if header(raw, "request") == request if request else body_of(raw) == want:
                        moved = os.path.join(folder, "handled", os.path.basename(path))
                        return moved if os.path.exists(moved) else there
            return write_record_locked(folder, text, delivery_mode, request)
    except OSError as error:
        raise NotWritten("%s: %s" % (folder, error))


def follow(path):
    """(path, bytes) of a record, also when the worker moves it to handled/ at this moment; (path, None) when it is gone."""
    for one in (path, os.path.join(os.path.dirname(path), "handled", os.path.basename(path))):
        try:
            with open(one, "rb") as handle:
                return one, handle.read()
        except OSError:
            continue
    return path, None


def head_of(raw):
    """(header lines, offset of the body), or None when the separator is not there."""
    lines, offset = [], 0
    while True:
        end = raw.find(b"\n", offset)
        if end < 0:
            return None
        line, offset = raw[offset:end], end + 1
        if line == b"--":
            return lines, offset
        lines.append(line.decode("utf-8", "replace"))


def header(raw, name):
    head = head_of(raw)
    return next((line[len(name) + 1:] for line in (head[0] if head else ()) if line.startswith(name + "=")), "")


def body_of(raw):
    """The exact enqueued bytes, or None for a file that is no record."""
    head = head_of(raw)
    if head is None:
        return None
    text = raw[head[1]:]
    if "body-terminator=1" in head[0]:
        return text[:-1] if text else None
    return text


def body(record):
    """The exact enqueued text back out of a record."""
    try:
        with open(record, "rb") as handle:
            found = body_of(handle.read())
    except OSError as error:
        raise NotWritten(str(error))
    if found is None:
        raise NotWritten("%s is no record" % record)
    return found.decode("utf-8")


def is_fire_and_forget(record):
    _, raw = follow(record)
    return raw is not None and header(raw, "delivery") == FIRE_AND_FORGET


def oldest_unhandled(root, task):
    """Oldest escalation-tracked unhandled record, or None."""
    return next((path for path in records(inbox_dir(root, task)) if not is_fire_and_forget(path)), None)


def doorbell_line(record, short=True):
    """The constant self-describing line for the inbox that holds a record. The leading `: ` is the shell's no-op, so the line typed
    into a bare shell runs nothing. short: the home folder is written as ~, so on a boat the line fits a narrow input box. None for an
    inbox name with control characters: they never reach a terminal."""
    folder = os.path.dirname(os.path.abspath(record))
    if os.path.basename(folder) == "handled":
        folder = os.path.dirname(folder)
    if not folder.isprintable():
        return None
    home = os.path.realpath(os.path.expanduser("~"))
    real = os.path.realpath(folder)
    if short and real.startswith(home + os.sep):
        shown = "~/" + shlex.quote(real[len(home) + 1:].replace("\\", "/"))
    else:
        shown = shlex.quote(folder.replace("\\", "/"))
    return doorbell_text(shown)


def doorbell_text(shown):
    return "%s list %s/*.msg, read and act on each in numeric order, then mv each into its handled/." % (DOORBELL_HEAD, shown)


# ---------------------------------------------------------------- the re-ring ladder

def present(root, task, record):
    """Whether the record still waits (its inbox may be gone altogether)."""
    return os.path.isfile(record)


def triple(line):
    return (line.split("\t") + ["", "", ""])[:3]


def record_busy(root, task, record, now=None):
    """[count, since epoch], persisted before it is returned, so a fresh watcher continues the same bounded wait. [0, 0] for a record
    that is gone; NotWritten when the count cannot be kept."""
    folder, base = inbox_dir(root, task), os.path.basename(record)
    now = int(time.time() if now is None else now)
    previous, count, since = triple(first_line(os.path.join(folder, ".busy-state")))
    if previous != base or not digits(count):
        count, since = "0", ""
    if not os.path.isfile(record):
        return [0, 0]
    if not digits(since) or len(since) > 10 or int(since) == 0 or int(since) > now:
        since = str(now)
    try:
        put_line(os.path.join(folder, ".busy-state"), "%s\t%d\t%d" % (base, int(count) + 1, int(since)))
    except OSError as error:
        if not os.path.isfile(record):
            return [0, 0]
        raise NotWritten(str(error))
    return [int(count) + 1, int(since)]


def clear_busy(root, task):
    if not drop(os.path.join(inbox_dir(root, task), ".busy-state")):
        raise NotWritten(".busy-state cannot be removed")


def mark_retry(root, task, record):
    """Owe a fire-and-forget record its one retry ring. A newer mark replaces an older one: a ring names the whole inbox."""
    try:
        put_line(os.path.join(inbox_dir(root, task), ".retry-ring"), os.path.basename(record))
    except OSError as error:
        raise NotWritten(str(error))


def clear_retry(root, task, record):
    """Spend the retry mark after its ring, only while it still names that record."""
    mark = os.path.join(inbox_dir(root, task), ".retry-ring")
    if first_line(mark) == os.path.basename(record) and not drop(mark):
        raise NotWritten(".retry-ring cannot be removed")


def due_action(root, task, now=None):
    """The ladder decision for one task, one of
      ["quiet", "", 0]           nothing due (healthy, within grace or spacing, or already escalated)
      ["ring", record, 0]        one doorbell re-ring is due
      ["escalate", record, n]    the attempts are spent; surface it
      ["retry", record, 0]       a fire-and-forget record's one retry ring is due
    An empty inbox also resets the bookkeeping, so the next message starts a fresh ladder."""
    folder = inbox_dir(root, task)
    now = time.time() if now is None else now
    quiet = ["quiet", "", 0]
    oldest = oldest_unhandled(root, task)
    if oldest is None:
        for name in (".ring-state", ".escalated", ".busy-state"):
            drop(os.path.join(folder, name))
        if os.path.exists(os.path.join(config_dir(), "wait-no-turns")):
            mark = os.path.join(folder, ".retry-ring")
            base = first_line(mark)
            if seq_of(base) is None or not os.path.isfile(os.path.join(folder, base)):
                drop(mark)
            elif path_age(mark, now) >= grace_secs():
                return ["retry", os.path.join(folder, base), 0]
        return quiet
    base = os.path.basename(oldest)
    if path_age(oldest, now) < grace_secs():
        return quiet
    named, count, last = triple(first_line(os.path.join(folder, ".ring-state")))
    if named and named != base:
        count = last = "0"
    count = int(count) if digits(count) else 0
    last = int(last) if digits(last) else 0
    if first_line(os.path.join(folder, ".escalated")) == base:
        return quiet
    if count >= ring_max():
        return ["escalate", oldest, count]
    if int(now) - last < grace_secs():
        return quiet
    return ["ring", oldest, 0]


def record_ring(root, task, record, now=None):
    """Advance the ladder after a delivery attempt; a failed or skipped ring consumes budget too, so nothing is retried forever."""
    folder, base = inbox_dir(root, task), os.path.basename(record)
    named, count, _ = triple(first_line(os.path.join(folder, ".ring-state")))
    count = int(count) if named == base and digits(count) else 0
    keep(folder, ".ring-state", "%s\t%d\t%d" % (base, count + 1, int(time.time() if now is None else now)))


def record_escalated(root, task, record):
    """Mark the current oldest as escalated, after its wake is durably queued."""
    keep(inbox_dir(root, task), ".escalated", os.path.basename(record))


def keep(folder, name, line):
    """A bookkeeping line; a concurrently removed inbox is a quiet no-op."""
    if not os.path.isdir(folder):
        return
    try:
        put_line(os.path.join(folder, name), line)
    except OSError as error:
        if os.path.isdir(folder):
            raise NotWritten(str(error))


# ---------------------------------------------------------------- one inbox as an object, and the command line

STEPS = {"due_action": due_action, "present": present, "record_busy": record_busy, "clear_busy": clear_busy, "clear_retry": clear_retry,
         "mark_retry": mark_retry, "record_ring": record_ring, "record_escalated": record_escalated}


class Inbox(object):
    """The ladder steps of one task's inbox on this machine: inbox.step("record_ring", record). fb_send.BoatInbox is its twin on a boat."""

    def __init__(self, root, task, now=None):
        self.root, self.task, self.now = root, task, now

    def step(self, name, *args):
        timed = {"now": self.now} if self.now is not None and name in ("due_action", "record_busy", "record_ring") else {}
        return STEPS[name](self.root, self.task, *args, **timed)


def main(argv=None):
    parser = argparse.ArgumentParser(description="The steering inbox of one task: durable records, acknowledged by a move into handled/.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("write", "call"):
        one = commands.add_parser(name)
        one.add_argument("--root", required=True)
        one.add_argument("--task", required=True)
    commands.choices["write"].add_argument("--text-file", required=True)
    commands.choices["write"].add_argument("--request", default="")
    commands.choices["write"].add_argument("--fire-and-forget", action="store_true")
    commands.choices["call"].add_argument("step", choices=sorted(STEPS))
    commands.choices["call"].add_argument("record", nargs="?")
    args = parser.parse_args(argv)
    try:
        if not TASK.fullmatch(args.task) or args.command == "write" and args.request and not REQUEST.fullmatch(args.request):
            raise NotWritten("not a plain task name or request id")
        if args.command == "write":
            with open(args.text_file, encoding="utf-8", newline="") as handle:
                text = handle.read()
            save = write_idempotent if args.request else write
            record = save(args.root, args.task, text, FIRE_AND_FORGET if args.fire_and_forget else "", args.request)
            value = {"record": record, "doorbell": doorbell_line(record)}
        else:
            value = Inbox(args.root, args.task).step(args.step, *([args.record] if args.record else []))
    except (NotWritten, OSError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1
    print(json.dumps({"ok": True, "value": value}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
