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

fc_wake_grant.py - which rows of the wake queue the supervision host's session may take right now (firstmate:
bin/fm-wake-grant.sh).

The host publishes the exact row numbers of one engine turn. While that grant stands and its host lives, "fb_wake.py drain
--actor host" shows these rows and no other, and nobody else's drain shows them. A row the captain was already shown cannot be
granted. After the turn the grant is released, and what the session did not acknowledge is free again for the captain.

  python fc_wake_grant.py activate <pid> <generation> [where]           this host process may publish
  python fc_wake_grant.py publish <generation> <seq>... [where]          exit 3: the captain already has one of them
  python fc_wake_grant.py release <generation> [where]                   take the grant back, and the rows it had shown
  python fc_wake_grant.py deactivate <pid> <generation> [where]

where, one of: --dir <folder>, --boats, --repo <root>, as in fb_wake.py.
Files beside the queue: .branch-eligible-owner (version, pid, process start, generation) and .branch-eligible-rows.
Exit codes: 0 done, 1 failed or not this host's, 2 bad input, 3 the captain owns a row.
"""

import argparse
import contextlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402

BRANCH_ROWS = ".branch-eligible-rows"
BRANCH_OWNER = ".branch-eligible-owner"
OWNER_VERSION = "fm-branch-eligible-owner-v1"
GENERATION = re.compile(r"[A-Za-z0-9._-]+")
MAIN_OWNED = 3


class GrantError(fb_common.FirstboatError):
    def __init__(self, message, code=1):
        super().__init__(code, message)


def remove(path):
    with contextlib.suppress(FileNotFoundError):
        fb_common.retry_permission(lambda: os.remove(path))


def owner(state):
    """(pid, process start, generation) or None: no record, or one that is not whole."""
    try:
        lines = fb_common.read_text(os.path.join(state, BRANCH_OWNER)).split("\n")
    except (OSError, UnicodeDecodeError):
        return None
    if len(lines) != 5 or lines[0] != OWNER_VERSION or not lines[1].isdigit() or not GENERATION.fullmatch(lines[3]):
        return None
    return int(lines[1]), lines[2], lines[3]


def rows_of(state):
    """The granted numbers as the file says them, or None: no file, or one that is no list of numbers."""
    try:
        lines = fb_common.read_text(os.path.join(state, BRANCH_ROWS)).splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    return set(map(int, lines)) if lines and all(re.fullmatch(r"[1-9][0-9]*", line) for line in lines) else None


def granted(state):
    """The rows that belong to the host's session now; none when its host is dead."""
    rows = rows_of(state)
    if not rows:
        return set()
    import fc_watch
    holder = owner(state)
    return rows if holder and fc_watch.task_pid_alive(holder[0], holder[1] or None) else set()


def check_owner(state, generation, pid=None):
    holder = owner(state)
    if not holder or holder[2] != generation or (pid is not None and holder[0] != pid):
        raise GrantError("this grant belongs to another host")


def check_generation(generation):
    if not GENERATION.fullmatch(generation or ""):
        raise GrantError("a generation is letters, digits, . _ -", 2)


def activate(state, pid, generation):
    check_generation(generation)
    import fc_watch
    token = fc_watch.process_token(pid)
    if pid <= 1 or not fc_watch.pid_alive(pid):
        raise GrantError("no such process: %d" % pid)
    with fb_wake.Locked(state):
        remove(os.path.join(state, BRANCH_ROWS))
        fb_common.write_text(os.path.join(state, BRANCH_OWNER), "\n".join([OWNER_VERSION, str(pid), token or "", generation]) + "\n")


def publish(state, generation, seqs):
    check_generation(generation)
    wanted = set(seqs)
    if not wanted or len(wanted) != len(seqs) or min(wanted) < 1:
        raise GrantError("a grant needs different row numbers", 2)
    with fb_wake.Locked(state):
        check_owner(state, generation)
        if os.path.exists(os.path.join(state, BRANCH_ROWS)) and rows_of(state) != wanted:
            raise GrantError("another grant stands")
        claims = fb_wake.read_claims(state)
        if any(claims.get(str(seq)) not in (None, fb_wake.HOST) for seq in wanted):
            raise GrantError("another actor was already shown one of these rows", MAIN_OWNED)
        if not wanted <= set(row["seq"] for row in fb_wake.read_rows(state)):
            raise GrantError("one of these rows is not in the queue")
        fb_common.write_text(os.path.join(state, BRANCH_ROWS), "".join("%d\n" % seq for seq in sorted(wanted)))


def give_back(state):
    """The rows the host's session was shown and did not acknowledge. The caller holds the queue's lock."""
    claims = fb_wake.read_claims(state)
    kept = {seq: actor for seq, actor in claims.items() if actor != fb_wake.HOST}
    if kept != claims:
        fb_wake.write_claims(state, kept)


def release(state, generation):
    with fb_wake.Locked(state):
        check_owner(state, generation)
        remove(os.path.join(state, BRANCH_ROWS))
        give_back(state)


def deactivate(state, pid, generation):
    with fb_wake.Locked(state):
        check_owner(state, generation, pid)
        remove(os.path.join(state, BRANCH_ROWS))
        remove(os.path.join(state, BRANCH_OWNER))
        give_back(state)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_wake_grant.py", description="The rows of the wake queue the supervision host's session may take.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("activate", "publish", "release", "deactivate"):
        one = sub.add_parser(name)
        if name in ("activate", "deactivate"):
            one.add_argument("pid", type=int)
        one.add_argument("generation")
        if name == "publish":
            one.add_argument("seqs", type=int, nargs="+")
        fb_wake.add_where(one)
    args = parser.parse_args(argv)
    import fc_lease_lib
    fc_lease_lib.guard_command("fc_wake_grant.py", args.command)
    state = fb_wake.folder_of(args)
    if args.command == "activate":
        activate(state, args.pid, args.generation)
    elif args.command == "publish":
        publish(state, args.generation, args.seqs)
    elif args.command == "release":
        release(state, args.generation)
    else:
        deactivate(state, args.pid, args.generation)
    fb_common.emit({"ok": True, "command": args.command, "dir": state})
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
