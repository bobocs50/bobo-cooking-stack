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

fc_lease.py - claim, release, inspect and sweep the per-task supervision leases (firstmate: bin/fm-lease.sh; the contract is
in fc_lease_lib.py).

  python fc_lease.py claim <task> [--actor main|branch] [where]
      take the lease for the calling actor; again by the holder refreshes it. Exit 6 while the other actor holds a live
      lease. A stale or torn one is replaced. "backlog" is a name the host claims around its own notes in crew.md.
  python fc_lease.py release <task> [--actor main|branch] [where]
      drop the calling actor's lease; one it does not hold is left, silently.
  python fc_lease.py check <task> [where]
      "<actor> <pid> <epoch> <live|stale>", or nothing and exit 1 without a lease.
  python fc_lease.py release-actor --actor main|branch [where]
      drop every lease of that actor; the host does it when it starts and after each engine turn.
  python fc_lease.py sweep [where]
      remove every stale lease; a live one is never touched.

where, one of: --dir <folder>, --boats, --repo <root>, as in fb_wake.py; in the host's session its own folder.
The default actor is $FM_SUPERVISION_ACTOR, else main; --actor must name the calling actor.
Exit codes: 0 done, 1 no lease (check), 2 bad input, 6 refused.
"""

import argparse
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_lease_lib as lib  # noqa: E402


def holder_pid():
    """The long-lived process the lease lives with: the host's FM_LEASE_HOLDER_PID, else the session-lock holder, else this one.
    A pinned holder that is alive but no longer line 1 was moved off by the same session, so the live line 1 counts."""
    pinned, line = os.environ.get("FM_LEASE_HOLDER_PID", ""), lib.lock_pid()
    alive = bool(line) and lib.holder_alive(line)
    if not re.fullmatch(r"(?:win:)?[0-9]+", pinned) or (alive and lib.holder_alive(pinned)):
        pinned = line if re.fullmatch(r"(?:win:)?[0-9]+", line) else ""
    return pinned or str(os.getpid())      # a dead pin stays: another session took the lock, and the lease is stale


def same_actor(actor, what, does):
    caller = lib.fm_lease_actor()
    if actor and actor != caller:
        raise lib.LeaseRefused("%s refused - the %s supervision actor cannot %s as %s" % (what, caller, does, actor))
    return caller


def claim(state, task, actor=None):
    actor = same_actor(actor, "claim", "claim a lease")
    with lib.lease_lock(state, task):
        lease = lib.fm_lease_live(state, task)
        if lease and lease["actor"] != actor:
            raise lib.LeaseRefused("claim refused - task '%s' is leased to the %s supervision actor (.lease-%s)" % (task, lease["actor"], task))
        fb_common.write_text(lib.fm_lease_path(state, task), "%s\t%s\t%d\n" % (actor, holder_pid(), time.time()))


def release(state, task, actor=None):
    actor = same_actor(actor, "release", "release a lease")
    with lib.lease_lock(state, task):
        lease = lib.fm_lease_read(state, task)
        if lease and lease["actor"] in ("", actor):
            fb_common.retry_permission(lambda: os.remove(lib.fm_lease_path(state, task)))


def leased_tasks(state):
    names = os.listdir(state) if os.path.isdir(state) else []
    return sorted(name[len(".lease-"):] for name in names
                  if name.startswith(".lease-") and not name.startswith(".lease-lock-") and not name.endswith(".tmp"))


def release_actor(state, actor):
    same_actor(actor, "release-actor", "release leases")
    for task in leased_tasks(state):
        with lib.lease_lock(state, task):
            lease = lib.fm_lease_read(state, task)
            if lease and lease["actor"] == actor:
                fb_common.retry_permission(lambda: os.remove(lib.fm_lease_path(state, task)))


def sweep(state):
    for task in leased_tasks(state):
        with lib.lease_lock(state, task):
            lib.fm_lease_clear_stale(state, task)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_lease.py", description="The per-task leases of the two supervision actors.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("claim", "release", "check", "release-actor", "sweep"):
        one = sub.add_parser(name)
        if name in ("claim", "release", "check"):
            one.add_argument("task")
        if name in ("claim", "release", "release-actor"):
            one.add_argument("--actor", choices=lib.ACTORS, required=name == "release-actor")
        fb_wake.add_where(one)
    args = parser.parse_args(argv)
    state = fb_wake.folder_of(args)
    if getattr(args, "task", None) is not None and not lib.fm_lease_valid_id(args.task):
        raise fb_common.FirstboatError(fb_common.BAD_INPUT, "a task is letters, digits, . _ -")
    if args.command == "claim":
        claim(state, args.task, args.actor)
    elif args.command == "release":
        release(state, args.task, args.actor)
    elif args.command == "release-actor":
        release_actor(state, args.actor)
    elif args.command == "sweep":
        sweep(state)
    else:
        lease = lib.fm_lease_read(state, args.task)
        if lease is None:
            return 1
        print("%s %s %s %s" % (lease["actor"] or "unreadable", lease["pid"] or 0, lease["epoch"] or 0,
                               "live" if lib.fm_lease_live(state, args.task) else "stale"))
        return 0
    fb_common.emit({"ok": True, "command": args.command, "dir": state, "task": getattr(args, "task", None)})
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
