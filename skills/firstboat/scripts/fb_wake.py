#!/usr/bin/env python3
"""fb_wake.py - the wake queue: what the watchers saw, kept on disk until the captain has handled it and says so.

Ported from firstmate (bin/fm-wake-lib.sh, bin/fm-wake-drain.sh, docs/watcher-continuity.md "Per-actor acknowledgement").
Copyright (c) 2026 Kun Chen, MIT License; the notice is in ../THIRD_PARTY.md.

An event the watcher printed is a turn in the captain's chat, and a turn can be lost (a compaction, a restart, a
crash). Here every event is also one row in a queue file, and a row leaves the queue only when the actor that was
shown it acknowledges that row after handling it. "Told" is not "handled".

  python fb_wake.py append --kind <kind> --key <key> --payload <text> [where]
      one row: time, the next sequence number, kind, key, payload, added under a lock. A row equal in kind, key and
      payload to one that is still queued is not added twice: the answer says "duplicate" with that row's number.
  python fb_wake.py drain --actor <name> [where]
      every row not yet acknowledged that no other actor was shown, then the open decisions. The rows are now this
      actor's: another actor's drain does not show them. The same actor's next drain shows them again until acked.
      The actor "host" (the session of fc_supervision_host.py) is shown exactly the rows its host granted, and nobody
      else sees those meanwhile (fc_wake_grant.py). Every other actor also gets "branch_outcomes": what that session
      recorded, captain outcomes again at each drain until they are acknowledged (fc_branch_outcome.py).
  python fb_wake.py ack --actor <name> --seq <n> [--seq <m> ...] [where]
      removes exactly those rows, only if this actor was shown them. A row already gone is "already"; a row shown to
      another actor, or to nobody, is "refused" and stays.
  python fb_wake.py release [--actor <name>] [where]
      gives back the rows shown to that actor (all actors without --actor), so the next drain of anyone shows them
      again. The watchers do it at --takeover.
  python fb_wake.py status [where]
      counts only; changes nothing.

where, one of: --dir <folder>; --boats (the boats' folder, FIRSTBOAT_HOME); --repo <root> (default: the current
folder; the queue is in <root>/.firstclaude/; in the supervision host's session its own folder). The files are wake-queue.tsv (one tab-separated row a line),
wake-queue.seq (the last number, never reused while the file is there; the highest number in the queue wins when it
is lost) and wake-claims.json (which actor was shown which row).

Every command prints one JSON line. Exit codes: 0 done, 2 bad input, 3 refused (an ack that named a row of another
actor), 4 unreadable queue, 6 another writer holds the lock (nothing was changed; run it again).

Python 3, standard library only.
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fc_text  # noqa: E402
from fb_common import FirstboatError  # noqa: E402

QUEUE = "wake-queue.tsv"
SEQ = ".wake-queue.seq"
CLAIMS = "wake-claims.json"
KIND = re.compile(r"[a-z][a-z0-9-]{0,31}")
ACTOR = re.compile(r"[A-Za-z0-9._-]{1,40}")
CELL = 4000
HOST = "host"      # the actor of the supervision host's session: it is shown the rows its host granted, and no other


def clean(value):
    """One cell: no tab and no line break; the secret filter has seen it."""
    return re.sub(r"[\t\r\n]", " ", fb_common.scrub(str(value)))[:CELL]


def folder_of(args):
    if getattr(args, "dir", None):
        return os.path.abspath(args.dir)
    if getattr(args, "boats", False):
        return fb_common.home()
    if not getattr(args, "repo", None) and os.environ.get("FM_STATE_OVERRIDE"):
        return os.path.abspath(os.environ["FM_STATE_OVERRIDE"])      # the supervision host's session: its own queue
    return os.path.join(os.path.abspath(getattr(args, "repo", None) or "."), ".firstclaude")


def add_where(parser):
    """The options every command on a queue's folder shares."""
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--dir", help="the folder of the queue")
    where.add_argument("--boats", action="store_true", help="the boats' folder (FIRSTBOAT_HOME)")
    where.add_argument("--repo", help="the repo root; the queue is in <root>/.firstclaude/ (default: the current folder)")


def path_of(folder, name=QUEUE):
    return os.path.join(folder, name)


def read_rows(folder):
    """[{time, seq, kind, key, payload}] in the order of the file; a line that is no row is left out."""
    try:
        with open(path_of(folder), "rb") as handle:
            text = fc_text.decode(handle.read(), path_of(folder))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        raise FirstboatError(fb_common.BAD_STATE, "cannot read %s: %s" % (path_of(folder), error))
    rows = []
    for line in text.split("\n"):
        parts = line.rstrip("\r").split("\t")
        if len(parts) >= 5 and parts[1].isdigit():
            rows.append({"time": parts[0], "seq": int(parts[1]), "kind": parts[2], "key": parts[3], "payload": "\t".join(parts[4:])})
    return rows


def write_rows(folder, rows):
    text = "".join("%s\t%d\t%s\t%s\t%s\n" % (row["time"], row["seq"], row["kind"], row["key"], row["payload"]) for row in rows)
    fb_common.write_text(path_of(folder), text)


def read_claims(folder):
    try:
        data = json.loads(fb_common.read_text(path_of(folder, CLAIMS)))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise FirstboatError(fb_common.BAD_STATE, "cannot read %s: %s" % (path_of(folder, CLAIMS), error))
    return {str(seq): actor for seq, actor in data.items()} if isinstance(data, dict) else {}


def write_claims(folder, claims):
    fb_common.write_text(path_of(folder, CLAIMS), json.dumps(claims, sort_keys=True) + "\n")


def last_seq(folder, rows):
    try:
        counted = int(fb_common.read_text(path_of(folder, SEQ)).strip())
    except (OSError, ValueError):
        counted = 0
    return max([counted] + [row["seq"] for row in rows])


class Locked(object):
    """<folder>/<name>.lock (the queue's by default), with a busy lock told as the script's own refusal."""

    def __init__(self, folder, name=QUEUE):
        self.folder = folder
        self.name = name

    def __enter__(self):
        os.makedirs(self.folder, exist_ok=True)
        self.lock = fc_text.locked(path_of(self.folder, self.name))
        try:
            self.lock.__enter__()
        except fc_text.LockBusy as error:
            raise FirstboatError(fb_common.LOCK_BUSY, "%s; nothing was changed, run it again" % error)
        return self

    def __exit__(self, *exc):
        return self.lock.__exit__(*exc)


def append(folder, kind, key, payload, when=None):
    """Add one row under the lock. Returns {"seq": n} or {"seq": n, "duplicate": True} for a row still queued."""
    if not KIND.fullmatch(kind or ""):
        raise FirstboatError(fb_common.BAD_INPUT, "--kind is lowercase letters, digits and -, at most 32, starting with a letter")
    key, payload = clean(key), clean(payload)
    with Locked(folder):
        rows = read_rows(folder)
        for row in rows:
            if (row["kind"], row["key"], row["payload"]) == (kind, key, payload):
                return {"seq": row["seq"], "duplicate": True}
        seq = last_seq(folder, rows) + 1
        rows.append({"time": fb_common.stamp(when), "seq": seq, "kind": kind, "key": key, "payload": payload})
        fb_common.write_text(path_of(folder, SEQ), "%d\n" % seq)
        write_rows(folder, rows)
    return {"seq": seq}


def open_decisions(folder):
    """The decisions still open, from the file the folder belongs to: a repo's decisions.md or the boats' state.json."""
    found = []
    if os.path.basename(folder) == ".firstclaude":
        import fc_decisions
        try:
            for row in fc_decisions.list_rows(os.path.dirname(folder))["decisions"]:
                found.append({"id": row.get("id"), "task": row.get("task"), "question": row.get("question"), "state": row.get("state")})
        except Exception:   # noqa: BLE001 - no decisions.md yet, or a damaged one: the queue is still shown
            pass
    elif os.path.abspath(folder) == fb_common.home():
        try:
            for row in fb_common.load()["decisions"]:
                if row.get("state") == "open":
                    found.append({"id": row.get("id"), "task": row.get("task"), "question": row.get("question"), "state": "open"})
        except FirstboatError:
            pass
    return found


def drain(folder, actor):
    """The rows this actor may see, now claimed by it, and the open decisions."""
    import fc_wake_grant
    with Locked(folder):
        rows = read_rows(folder)
        claims = read_claims(folder)
        granted = fc_wake_grant.granted(folder)
        shown = []
        changed = False
        for row in rows:
            owner = claims.get(str(row["seq"]))
            if owner not in (None, actor) or (row["seq"] in granted) != (actor == HOST):
                continue
            if owner is None:
                claims[str(row["seq"])] = actor
                changed = True
            shown.append(row)
        live = set(str(row["seq"]) for row in rows)
        for seq in [seq for seq in claims if seq not in live]:
            del claims[seq]
            changed = True
        if changed:
            write_claims(folder, claims)
    return {"actor": actor, "rows": shown, "open_decisions": open_decisions(folder)}


def ack(folder, actor, seqs):
    """Remove exactly the rows named, if this actor was shown them."""
    acked, already, refused = [], [], []
    with Locked(folder):
        rows = read_rows(folder)
        claims = read_claims(folder)
        queued = set(row["seq"] for row in rows)
        for seq in seqs:
            if seq not in queued:
                already.append(seq)
            elif claims.get(str(seq)) == actor:
                acked.append(seq)
            else:
                refused.append(seq)
        if acked:
            write_rows(folder, [row for row in rows if row["seq"] not in acked])
            for seq in acked:
                claims.pop(str(seq), None)
            write_claims(folder, claims)
    told = [row["key"].partition(":")[2] for row in rows if row["seq"] in acked and row["kind"] == "check" and row["key"].startswith("inactive-outcome:")]
    if told:
        import fc_inactive_reconcile   # the captain was told: the outcome's record is presented
        for fingerprint in told:
            fc_inactive_reconcile.acknowledge(folder, fingerprint)
    return {"acked": acked, "already": already, "refused": refused}


def release(folder, actor=None):
    with Locked(folder):
        claims = read_claims(folder)
        kept = {} if actor is None else {seq: owner for seq, owner in claims.items() if owner != actor}
        if kept != claims:
            write_claims(folder, kept)
    return {"released": len(claims) - len(kept)}


def status(folder):
    rows = read_rows(folder)
    claims = read_claims(folder)
    per = {}
    for row in rows:
        owner = claims.get(str(row["seq"]))
        per[owner or ""] = per.get(owner or "", 0) + 1
    return {"queued": len(rows), "unshown": per.pop("", 0), "shown_to": per, "newest": rows[-1]["seq"] if rows else None}


def build_parser():
    parser = argparse.ArgumentParser(prog="fb_wake.py", description="The wake queue: rows stay until the actor that was shown them acknowledges them.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("append", "add one row"), ("drain", "show the rows not yet handled, and the open decisions"),
                       ("ack", "remove rows after they were handled"), ("release", "give back the rows shown to an actor"),
                       ("status", "counts only")):
        one = sub.add_parser(name, help=text)
        add_where(one)
        if name == "append":
            one.add_argument("--kind", required=True, help="the event name, for example report")
            one.add_argument("--key", required=True, help="what it is about, for example a boat or a task slug")
            one.add_argument("--payload", required=True, help="the event, one line")
        if name in ("drain", "ack"):
            one.add_argument("--actor", required=True, help="who handles the rows: captain, or the name of a supervision session")
        if name == "release":
            one.add_argument("--actor", help="only the rows shown to this actor (default: all)")
        if name == "ack":
            one.add_argument("--seq", type=int, action="append", required=True, help="a row number; repeat for several")
    return parser


def main(argv=None):
    import fc_lease_lib
    args = build_parser().parse_args(argv)
    fc_lease_lib.guard_command("fb_wake.py", args.command)
    if getattr(args, "actor", None) not in (None, HOST):
        fc_lease_lib.fm_lease_forbid_branch("fb_wake.py %s --actor %s" % (args.command, args.actor))
    if getattr(args, "actor", None) is not None and not ACTOR.fullmatch(args.actor):
        raise FirstboatError(fb_common.BAD_INPUT, "--actor is letters, digits, . _ -, at most 40")
    folder = folder_of(args)
    if args.command == "append":
        fb_common.emit(dict({"ok": True, "command": "append", "dir": folder}, **append(folder, args.kind, args.key, args.payload)))
    elif args.command == "drain":
        record = dict({"ok": True, "command": "drain", "dir": folder}, **drain(folder, args.actor))
        newest = None
        if args.actor != HOST:
            import fc_branch_outcome
            record["branch_outcomes"], newest = fc_branch_outcome.for_drain(folder)
            if record["branch_outcomes"] is None:
                del record["branch_outcomes"]
        fb_common.emit(record)
        if newest:      # shown first, then marked: a drain that could not print shows them again
            fc_branch_outcome.mark_read(folder, newest)
    elif args.command == "ack":
        done = ack(folder, args.actor, args.seq)
        fb_common.emit(dict({"ok": not done["refused"], "command": "ack", "actor": args.actor}, **done))
        return fb_common.REFUSED if done["refused"] else fb_common.OK
    elif args.command == "release":
        fb_common.emit(dict({"ok": True, "command": "release"}, **release(folder, args.actor)))
    else:
        fb_common.emit(dict({"ok": True, "command": "status", "dir": folder}, **status(folder)))
    return fb_common.OK


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
