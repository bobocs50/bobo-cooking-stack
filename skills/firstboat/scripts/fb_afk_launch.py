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

fb_afk_launch.py - the single owner of away-mode ENTRY and EXIT (firstmate: bin/fm-afk-launch.sh).

ENTRY. `/afk [words]` is itself the owner's go, because the owner who typed it may not look at the screen again: `enter` records the
words verbatim in the same turn (fb_afk_contract.py), then prints the entry announcement and the read-back, which never wait for a go.
It then writes the away flag of the laptop crew, .firstclaude/away.md, in every project that has a .firstclaude/ (firstmate's
state/.afk; fc_decisions.py away owns the file), so that no project's decisions are asked while the owner is away. The entry ends
there: as on firstmate's homes without a daemon, `start` and `start-native` refuse, and with them the whole terminal lifecycle of
bin/fm-afk-launch.sh (herdr, rex, tmux) has nothing to launch.

EXIT. `stop` is what fb_afk_return.py runs: it delivers the buffered escalations WHILE the record still stands, clears the away flags,
and archives the record LAST, so the posture ends only when the rest is down. A flag that cannot be cleared keeps the record.

QUIET MODE needs nothing here: firstboat is silent while it waits. A quiet `enter` refuses before it writes anything, so quiet mode
never leaves a record that would hold the work of an owner who is there.

Usage:
  fb_afk_launch.py enter [--words-file <path> | --words <text>] [--expected-return <UTC ISO 8601>] [--spend <n>] [--limit <dollars>]
      Write the away record now, then print the announcement and the read-back. Without words while away it is a refresh; new words
      replace the mandate. Refused while the catch-up of the last return is pending.
  fb_afk_launch.py stop          the exit in its order; run fb_afk_return.py instead, which calls it
  fb_afk_launch.py quiet-check   whether /quiet needs anything here: exit 0 no, 1 a quiet record stands, 2 an away record stands
Exit codes: 0 done, 1 refused or failed, 2 a usage error, 3 a quiet entry refused.
"""

import contextlib
import os
import sys

import fb_afk_contract
import fb_afk_start
import fb_common


def log(message):
    sys.stderr.write("fb-afk-launch: %s\n" % message)


def gate_path():
    return os.path.join(fb_common.home(), ".afk-return-catchup")


def projects():
    """[{"name", "path"}] of every project with a .firstclaude/, the current folder's included."""
    import fb_task
    return fb_task.laptop_projects(fb_common.load())


def catchup_pending():
    if os.path.exists(gate_path()):
        log("return catch-up is still pending; run fb_afk_return.py check before re-entering away mode")
        return True
    return False


# ---------------------------------------------------------------- the away flag of the laptop crew

def flag_write(words):
    """away.md in every project: new words replace the old ones, a refresh without words leaves a flag that stands. The names of the
    projects where it failed."""
    import fc_decisions
    failed = []
    for project in projects():
        try:
            if words.strip() or fc_decisions.read_away(fc_decisions.away_path(project["path"])) is None:
                fc_decisions.away(project["path"], "on", words if words.strip() else "afk")
        except (fc_decisions.DecisionError, OSError) as error:
            log("failed to write the away flag of %s: %s" % (project["name"], error))
            failed.append(project["name"])
    return failed


def flag_clear():
    import fc_decisions
    failed = []
    for project in projects():
        try:
            fc_decisions.away(project["path"], "off")
        except (fc_decisions.DecisionError, OSError) as error:
            log("failed to clear the away flag of %s: %s" % (project["name"], error))
            failed.append(project["name"])
    return failed


# ---------------------------------------------------------------- the commands

def enter(args):
    if catchup_pending():
        return 1
    if os.environ.get("FB_AFK_MODE") == "quiet":
        if fb_afk_contract.away_present():
            log("quiet mode refuses while the away record (%s) is live; the captain has returned, so run fb_afk_return.py and pass its "
                "catch-up gate first" % fb_afk_contract.contract_path())
            return 3
        if not os.path.isfile(fb_afk_contract.contract_path()):
            log("quiet mode writes no away-posture record here: firstboat is already silent while it waits")
            return 3
    fresh = not fb_afk_contract.away_present()
    given = fb_afk_contract.parse_inputs(args)
    text = fb_afk_contract.command("enter", args)
    if fb_afk_contract.away_present():
        if fresh:
            fb_afk_start.clear_stale_artifacts()   # before anything of this session can be buffered
        failed = flag_write(given["words"])
    else:
        failed = []
    sys.stdout.write(text)
    return 1 if failed else 0


def stop():
    done, why = fb_afk_start.escalate_flush()
    if not done:   # the return keeps the buffer as evidence, so it holds nothing up
        log("the last escalations were not delivered (%s); they stay in %s" % (why, fb_afk_start.buffer_path()))
    if flag_clear():
        log("away mode is not stopped: an away flag still stands; the posture record stays for the retry")
        return 1
    if os.path.isfile(fb_afk_contract.contract_path()):
        try:
            log("away-posture record archived at %s" % fb_afk_contract.command("archive", []).strip())
        except fb_afk_contract.ContractError as error:
            log(error)
            log("failed to archive the away-posture record; it still stands")
            return 1
    log("away mode stopped; no daemon terminal was running, the away flags are cleared, and the posture record is archived")
    return 0


def quiet_check():
    path = fb_afk_contract.contract_path()
    if fb_afk_contract.away_present():
        sys.stdout.write("Quiet mode starts nothing while the away record (%s) is live: the captain has returned, so run fb_afk_return.py, "
                         "pass its catch-up gate, then run quiet-check again.\n" % path)
        return 2
    if os.path.isfile(path):
        return 1
    sys.stdout.write("Quiet mode needs nothing here: firstboat is already silent while it waits; no daemon and no away record are used.\n")
    return 0


def usage():
    return __doc__[__doc__.index("Usage:"):]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    if argv and (argv[0] == "help" or "--help" in argv or "-h" in argv):
        sys.stdout.write(usage())
        return 0
    name, args = (argv[0], argv[1:]) if argv else ("", [])
    try:
        if name in ("propose", "confirm"):
            log("'%s' was retired with the wait-for-go gate: /afk is itself the go, so run 'enter' to write the record in the same turn" % name)
            return 2
        if name in ("start", "start-native"):
            log("no away daemon is launched here; the away-posture record is the posture (run fb_afk_launch.py enter and stop)")
            return 1
        if name == "enter" or name in ("stop", "quiet-check") and not args:
            with fb_common.locked(os.path.join(fb_common.home(), ".afk-launch")):
                return enter(args) if name == "enter" else stop() if name == "stop" else quiet_check()
    except fb_afk_contract.ContractError as error:
        log(error)
        return error.code
    except (OSError, UnicodeDecodeError, fb_common.FirstboatError) as error:
        log(error)
        return 1
    sys.stderr.write(usage())
    return 2


if __name__ == "__main__":
    sys.exit(main())
