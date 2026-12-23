#!/usr/bin/env python3
"""fb_inbox.py - the captain's mailbox: crewmates, other sessions and the user leave a note here and do not message the captain.

Ported from firstmate (bin/fm-inbox.sh: note, status, reply, receipts, --request-id). Copyright (c) 2026 Kun Chen, MIT
License; the notice is in ../THIRD_PARTY.md. The say, ask and announce parts (speech and a model call on AWS Bedrock) are
not ported.

A message sent to the captain with SendMessage is a turn in its chat, and it is lost when the chat is compacted or the
session ends. A note is a file; the captain reads it when it drains the wake queue and answers it with one durable reply.

  python fb_inbox.py note [--request-id <id>] [--source <name>] [--repo <root>] <text>...
      saves the note under <root>/.firstclaude/inbox/ and adds ONE row of kind "note" to the wake queue (fb_wake.py).
      The answer has "outcome": "created", with the note's id. The same --request-id again returns the first note with
      "outcome": "replay" and queues nothing new (a note whose wake was lost in a crash gets it back; a note that was
      answered gets none). Without --request-id every call is a new note. With "-" as the text, the text is read from
      standard input.
  python fb_inbox.py reply [--repo <root>] <id> <text>...
      the one answer to a note, with the next reply number. The note is then handled. A second reply is refused (exit 3).
  python fb_inbox.py receipts [--repo <root>] [--after <n>] [--all]
      the pending notes and the replies: pending (oldest first), handled (each with its reply and its reply number),
      "cursor" (the highest reply number shown). --after n: only replies numbered above n. Without --all at most 20 of
      each, and "omitted" says how many were left out.
  python fb_inbox.py status [--repo <root>]
      what is happening, from records on disk only: pending notes, the wake queue, the open decisions, the tasks in
      .firstclaude/crew.md and the last line of events.log. It adds no wake and calls nothing.

--boats instead of --repo, on every command: the mailbox and the queue of the boats' folder (FIRSTBOAT_HOME). The digests of an away
session (fb_afk_start.py) lie there.

Exit codes: 0 done, 2 bad input (empty text, a bad id), 3 refused (a second reply, no such note), 4 a file cannot be read,
6 another writer holds the lock (nothing was changed; run it again).

Python 3, standard library only.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
from fb_common import FirstboatError  # noqa: E402

REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
NOTE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SOURCE = re.compile(r"[A-Za-z0-9._ -]{1,64}")
PAGE = 20


def fc_dir(repo):
    """The folder with the inbox and its wake queue: <root>/.firstclaude, and the boats' folder itself. A secondmate's home is a root, though fc_home.send sets FIRSTBOAT_HOME to it."""
    root = os.path.abspath(repo or ".")
    boats = root == fb_common.home() and not os.path.lexists(os.path.join(root, ".fc-secondmate-home"))
    return root if boats else os.path.join(root, ".firstclaude")


def inbox_dir(repo):
    return os.path.join(fc_dir(repo), "inbox")


def read_json(path):
    try:
        return json.loads(fb_common.read_text(path))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise FirstboatError(fb_common.BAD_STATE, "cannot read %s: %s" % (path, error))


def write_json(path, data):
    fb_common.write_text(path, json.dumps(data, sort_keys=True, indent=1) + "\n")


def note_path(inbox, ident):
    for where in (inbox, os.path.join(inbox, "handled")):
        path = os.path.join(where, ident + ".json")
        if os.path.isfile(path):
            return path
    return None


def request_file(inbox, request_id):
    """Hashed: a request id may hold a colon, which a Windows file name cannot."""
    return os.path.join(inbox, "requests", hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:40])


def summary(text):
    return " ".join(text.split())[:100]


def new_id(inbox):
    """A time and a counter that is not taken: ids sort in the order of the notes."""
    stem = str(int(time.time()))
    count = 0
    while True:
        ident = "%s-%03d" % (stem, count)
        if note_path(inbox, ident) is None:
            return ident
        count += 1


def lock(inbox):
    return fb_wake.Locked(inbox, "inbox")


def queue_wake(repo, note):
    """The one wake of a note; the queue drops a row that is still queued twice."""
    fb_wake.append(fc_dir(repo), "note", note["id"], json.dumps({"id": note["id"], "source": note["source"], "text": summary(note["text"])}, sort_keys=True))


def note(repo, text, source="", request_id=""):
    if not text.strip():
        raise FirstboatError(fb_common.BAD_INPUT, "refusing to save an empty note")
    if request_id and not REQUEST_ID.fullmatch(request_id):
        raise FirstboatError(fb_common.BAD_INPUT, "invalid --request-id (1-128 characters: letters, digits, . _ : -)")
    if source and not SOURCE.fullmatch(source):
        raise FirstboatError(fb_common.BAD_INPUT, "invalid --source (letters, digits, space, . _ -, at most 40)")
    inbox = inbox_dir(repo)
    os.makedirs(inbox, exist_ok=True)
    with lock(inbox):
        if request_id:
            known = read_json(request_file(inbox, request_id))
            path = note_path(inbox, known["id"]) if known else None
            if path:
                saved = read_json(path)
                answered = os.path.basename(os.path.dirname(path)) == "handled"
                if not answered and not saved.get("announced"):
                    queue_wake(repo, saved)
                    saved["announced"] = True
                    write_json(path, saved)
                return {"outcome": "replay", "id": saved["id"], "request_id": request_id, "answered": answered, "queued": not answered}
        saved = {"id": new_id(inbox), "at": fb_common.stamp(), "source": source or "unknown", "request_id": request_id, "text": fb_common.scrub(text),
                 "announced": False}
        path = os.path.join(inbox, saved["id"] + ".json")
        if request_id:
            write_json(request_file(inbox, request_id), {"id": saved["id"]})
        write_json(path, saved)
        queue_wake(repo, saved)
        saved["announced"] = True
        write_json(path, saved)
    return {"outcome": "created", "id": saved["id"], "request_id": request_id, "queued": True}


def reply(repo, ident, text):
    if not NOTE_ID.fullmatch(ident or ""):
        raise FirstboatError(fb_common.BAD_INPUT, "invalid note id")
    if not text.strip():
        raise FirstboatError(fb_common.BAD_INPUT, "refusing to record an empty reply")
    inbox = inbox_dir(repo)
    replies = os.path.join(inbox, "replies")
    os.makedirs(inbox, exist_ok=True)
    with lock(inbox):
        path = note_path(inbox, ident)
        if path is None:
            raise FirstboatError(fb_common.REFUSED, "no such note: %s" % ident)
        if os.path.isfile(os.path.join(replies, ident + ".json")):
            raise FirstboatError(fb_common.REFUSED, "a reply is already recorded for %s" % ident)
        seq = 1 + max([0] + [data.get("seq", 0) for data in all_replies(inbox).values()])
        write_json(os.path.join(replies, ident + ".json"), {"id": ident, "seq": seq, "at": fb_common.stamp(), "text": fb_common.scrub(text)})
        if os.path.basename(os.path.dirname(path)) != "handled":
            os.makedirs(os.path.join(inbox, "handled"), exist_ok=True)
            fb_common.retry_permission(lambda: os.replace(path, os.path.join(inbox, "handled", ident + ".json")))
    return {"id": ident, "reply": seq}


def all_replies(inbox):
    found = {}
    folder = os.path.join(inbox, "replies")
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json") and not name.startswith("."):
            data = read_json(os.path.join(folder, name))
            if isinstance(data, dict):
                found[name[:-5]] = data
    return found


def notes_in(folder):
    found = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json"):
            data = read_json(os.path.join(folder, name))
            if isinstance(data, dict) and data.get("id"):
                found.append(data)
    return found


def receipts(repo, after=0, every=False):
    inbox = inbox_dir(repo)
    replies = all_replies(inbox)
    pending = [{"id": row["id"], "at": row["at"], "source": row["source"], "text": row["text"], "announced": bool(row.get("announced"))}
               for row in notes_in(inbox)]
    handled = []
    for row in notes_in(os.path.join(inbox, "handled")):
        answer = replies.get(row["id"])
        if answer and answer.get("seq", 0) > after:
            handled.append({"id": row["id"], "text": row["text"], "reply": answer["text"], "reply_seq": answer["seq"], "replied_at": answer["at"]})
    handled.sort(key=lambda item: item["reply_seq"])
    omitted = {}
    if not every and len(pending) > PAGE:
        omitted["pending"] = len(pending) - PAGE
        pending = pending[:PAGE]
    if not every and len(handled) > PAGE:
        omitted["handled"] = len(handled) - PAGE
        handled = handled[:PAGE]
    result = {"pending": pending, "handled": handled, "cursor": max([after] + [item["reply_seq"] for item in handled])}
    if omitted:
        result["omitted"] = dict(omitted, reveal="--all, or --after <cursor> for the next replies")
    return result


def last_line(path):
    try:
        with open(path, "rb") as handle:
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    return fb_common.scrub(lines[-1])[:300] if lines else None


def status(repo):
    inbox = inbox_dir(repo)
    folder = fc_dir(repo)
    tasks = []
    try:
        import fc_watch
        rows = fc_watch.read_watched(os.path.abspath(repo or "."), folder)[0]
        tasks = [{"task": row.get("task"), "state": row.get("state"), "crewmate": row.get("crewmate")} for row in rows or []
                 if row.get("state", "").lower() not in ("landed", "dropped", "done", "closed")]
    except Exception:   # noqa: BLE001 - no crew.md here: the other facts are still true
        pass
    return {"repo": os.path.abspath(repo or "."), "time": fb_common.stamp(), "notes_pending": len(notes_in(inbox)),
            "wake_queue": fb_wake.status(folder), "open_decisions": fb_wake.open_decisions(folder), "tasks": tasks,
            "last_event": last_line(os.path.join(folder, "events.log")),
            "caution": "the last event is history, not the present state; check the task before acting on it"}


def build_parser():
    parser = argparse.ArgumentParser(prog="fb_inbox.py", description="The captain's mailbox: leave a note, read the receipts, answer with a reply.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("note", "leave a note for the captain"), ("reply", "the captain's one answer to a note"),
                       ("receipts", "pending notes and the replies"), ("status", "what is happening, from disk only")):
        one = sub.add_parser(name, help=text)
        where = one.add_mutually_exclusive_group()
        where.add_argument("--repo", help="the repo root that holds .firstclaude/ (default: the current folder)")
        where.add_argument("--boats", action="store_const", dest="repo", const=fb_common.home(), help="the boats' folder (FIRSTBOAT_HOME)")
        if name == "note":
            one.add_argument("--request-id", default="", help="the same id again returns the first note and queues nothing new")
            one.add_argument("--source", default="", help="who leaves the note, for example a crewmate's name")
            one.add_argument("text", nargs="+", help="the note; a single - reads it from standard input")
        if name == "reply":
            one.add_argument("id", help="the note's id")
            one.add_argument("text", nargs="+", help="the answer; a single - reads it from standard input")
        if name == "receipts":
            one.add_argument("--after", type=int, default=0, help="only replies numbered above this")
            one.add_argument("--all", action="store_true", help="every note and reply, not the first %d of each" % PAGE)
    return parser


def body_of(words):
    return sys.stdin.read() if words == ["-"] else " ".join(words)


def main(argv=None):
    args = build_parser().parse_args(argv)
    import fc_lease_lib
    fc_lease_lib.guard_command("fb_inbox.py", args.command)
    if args.command == "note":
        fb_common.emit(dict({"ok": True, "command": "note"}, **note(args.repo, body_of(args.text), args.source, args.request_id)))
    elif args.command == "reply":
        fb_common.emit(dict({"ok": True, "command": "reply"}, **reply(args.repo, args.id, body_of(args.text))))
    elif args.command == "receipts":
        fb_common.emit(dict({"ok": True, "command": "receipts"}, **receipts(args.repo, args.after, args.all)))
    else:
        fb_common.emit(dict({"ok": True, "command": "status"}, **status(args.repo)))
    return fb_common.OK


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
