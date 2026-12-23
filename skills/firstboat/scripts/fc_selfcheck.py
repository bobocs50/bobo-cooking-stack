#!/usr/bin/env python3
"""fc_selfcheck.py - one command for a new machine: does firstboat work here? Windows, macOS, Linux.

  python fc_selfcheck.py          the test suites (minutes) and the live checks (seconds)
  python fc_selfcheck.py --live   the live checks only

It prints the system, then one line per piece, green or red; a red one says why. Exit 0 when all are green, 1 when one is
red, 2 for a wrong option.

  tests          run_tests.py: every test_fb_*.py and test_fc_*.py, so run_fc_tests.py's too. What a machine cannot run
                 (no tmux, no bash) is skipped there, and the line says how many
  session lock   fc_session_lock.py: a fake session takes the lock, a second one is refused, `status` names the holder,
                 and the second one gets the lock when the first has ended
  Stop hook      fc_autoarm.py boats and crew with no open task: silent, exit 0, no watcher left behind
  wake queue     fb_wake.py: append, drain, ack
  mailbox        fb_inbox.py: note, status, reply

The live checks run the real scripts as commands, in a temp folder that is deleted afterwards. The home of firstboat, the
settings of Claude Code and the repos of this machine are not touched. It needs no tmux, no jq, no boat and no login.
A fake session is a shell under the name claude (a link to bash; on Windows a copy of cmd.exe), never Claude itself.
What green does not prove: a real Claude session, a real boat, a hook that Claude Code itself starts.

Python 3.8 or newer, standard library only.
"""

import argparse
import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOWS = os.name == "nt"
LIMIT = 60          # seconds for one command of a live check
SUITE_LIMIT = 3600  # seconds for the test suites


class Red(Exception):
    """A piece that does not work, and why."""


def need(true, why):
    if not true:
        raise Red(why)


def system():
    name = {"Darwin": "macOS"}.get(platform.system(), platform.system() or sys.platform)
    release = platform.mac_ver()[0] if name == "macOS" else platform.release()
    return "%s %s (%s), Python %s" % (name, release, platform.machine(), platform.python_version())


def clean_env(temp):
    """This environment without the session it may run in, and with every folder of firstboat inside temp."""
    env = {key: value for key, value in os.environ.items() if key not in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "FM_PROC_ROOT_OVERRIDE")}
    return dict(env, FIRSTBOAT_HOME=os.path.join(temp, "home"), CLAUDE_CONFIG_DIR=os.path.join(temp, "config"),
                BOAT_BIN=os.path.join(HERE, "fb_fake_boat.py"), FAKE_BOAT_DIR=os.path.join(temp, "fake"), PYTHONIOENCODING="utf-8")


def run(env, script, *args, **more):
    """(exit code, stdout, stderr) of one script of firstboat."""
    done = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args), env=env, input=more.get("text", ""), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=LIMIT)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def answer(env, script, *args):
    """The JSON line of a command that has to end with exit 0."""
    code, out, err = run(env, script, *args)
    try:
        data = json.loads(out.splitlines()[-1])
    except (IndexError, ValueError):
        data = None
    need(code == 0 and isinstance(data, dict) and data.get("ok"), "%s %s: exit %d, %s" % (script, args[0], code, err or out or "no output"))
    return data


# ---------------------------------------------------------------- the pieces

class Session:
    """A live process named claude that runs fc_session_lock.py as its own; it lives until end()."""

    def __init__(self, temp, env, ident):
        self.env = dict(env, CLAUDE_CODE_SESSION_ID=ident)
        name = os.path.join(temp, "claude.exe" if WINDOWS else "claude")
        if WINDOWS:   # a session is known there by its pid in the environment, so the lock command need not be its child
            if not os.path.exists(name):
                shutil.copyfile(os.environ.get("COMSPEC") or r"C:\Windows\System32\cmd.exe", name)
            command = [name, "/d", "/q", "/c", "set /p x="]
        else:
            shell = shutil.which("bash") or "/bin/sh"
            if not os.path.lexists(name):
                os.symlink(shell, name)
            command = [name, "-c", 'export CLAUDE_PID=$$; while read -r _; do "$@" </dev/null 2>&1; echo "exit $?"; done', "claude",
                       sys.executable, os.path.join(HERE, "fc_session_lock.py")]
        self.child = subprocess.Popen(command, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8",
                                      errors="replace")
        self.pid = str(self.child.pid)

    def take(self):
        """(exit code, text) of fc_session_lock.py in this session."""
        if WINDOWS:
            code, out, err = run(dict(self.env, CLAUDE_PID=self.pid), "fc_session_lock.py")
            return code, out or err
        self.child.stdin.write("take\n")
        self.child.stdin.flush()
        said = []
        for line in self.child.stdout:
            found = re.fullmatch(r"exit (\d+)\n", line)
            if found:
                return int(found.group(1)), "".join(said).strip()
            said.append(line)
        raise Red("the fake session ended: " + "".join(said).strip())

    def end(self):
        with contextlib.suppress(OSError):
            self.child.stdin.close()   # its read ends, and so does it
        try:
            self.child.wait(20)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait(20)
        self.child.stdout.close()


def check_lock(temp, env):
    def status():
        code, out, err = run(env, "fc_session_lock.py", "status")
        need(code == 0, "status: exit %d, %s" % (code, err or out))
        return out

    need(status() == "lock: free", "status before the first session: " + status())
    sessions = []
    try:
        sessions.append(Session(temp, env, "selfcheck-1"))
        code, said = sessions[0].take()
        need(code == 0, "the first session did not get the lock: " + said)
        need(re.fullmatch(r"lock: held by live harness pid (win:)?%s" % sessions[0].pid, status()), "status with a live holder: " + status())
        sessions.append(Session(temp, env, "selfcheck-2"))
        code, said = sessions[1].take()
        need(code == 1 and "another live" in said, "the second session was not refused: exit %d, %s" % (code, said))
        sessions[0].end()
        need("stale" in status(), "status after the holder has ended: " + status())
        code, said = sessions[1].take()
        need(code == 0, "the lock of an ended session was not taken over: " + said)
    finally:
        for session in sessions:
            session.end()
    return "one session holds it, a second is refused, an ended one frees it"


def check_hook(temp, env):
    event = json.dumps({"session_id": "selfcheck-1", "cwd": temp, "hook_event_name": "Stop", "stop_hook_active": False})
    os.makedirs(env["FIRSTBOAT_HOME"], exist_ok=True)
    with open(os.path.join(env["FIRSTBOAT_HOME"], "session.json"), "w", encoding="utf-8") as handle:   # this session is firstboat
        json.dump({"session": "selfcheck-1"}, handle)
    for kind in ("boats", "crew"):
        found = run(env, "fc_autoarm.py", kind, text=event)
        need(found == (0, "", ""), "%s with no open task: exit %d, %s" % (kind, found[0], found[2] or found[1] or "no output"))
    need(not os.path.exists(os.path.join(env["FIRSTBOAT_HOME"], "autoarm.json")), "it claimed a watcher with no open task")
    return "no open task: silent, no watcher"


def check_queue(temp, env):
    where = ("--dir", os.path.join(temp, "queue"))
    seq = answer(env, "fb_wake.py", "append", "--kind", "report", "--key", "boat-1", "--payload", "done", *where)["seq"]
    rows = answer(env, "fb_wake.py", "drain", "--actor", "captain", *where)["rows"]
    need([(row["seq"], row["key"], row["payload"]) for row in rows] == [(seq, "boat-1", "done")], "drain shows %s" % rows)
    acked = answer(env, "fb_wake.py", "ack", "--actor", "captain", "--seq", str(seq), *where)["acked"]
    need(acked == [seq], "ack removed %s" % acked)
    left = answer(env, "fb_wake.py", "drain", "--actor", "captain", *where)["rows"]
    need(left == [], "still queued after the ack: %s" % left)
    return "append, drain, ack"


def check_mailbox(temp, env):
    repo = os.path.join(temp, "repo")
    os.makedirs(os.path.join(repo, ".firstclaude"))
    ident = answer(env, "fb_inbox.py", "note", "--repo", repo, "--source", "boat-1", "the build is red")["id"]
    before = answer(env, "fb_inbox.py", "status", "--repo", repo)
    need((before["notes_pending"], before["wake_queue"]["queued"]) == (1, 1), "status after the note: %s" % before)
    answer(env, "fb_inbox.py", "reply", "--repo", repo, ident, "fixed")
    need(answer(env, "fb_inbox.py", "status", "--repo", repo)["notes_pending"] == 0, "the note is still pending after the reply")
    handled = answer(env, "fb_inbox.py", "receipts", "--repo", repo)["handled"]
    need([(row["id"], row["reply"]) for row in handled] == [(ident, "fixed")], "the reply is not on file: %s" % handled)
    return "note, status, reply"


def check_tests(_temp, _env):
    """The suites in the environment as it is: each job gets folders of its own from the runner."""
    done = subprocess.run([sys.executable, os.path.join(HERE, "run_tests.py")], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", timeout=SUITE_LIMIT)
    counts = re.search(r"^\d+ files, (\d+) tests, (\d+) skipped, \d+ files failed$", done.stdout, re.M)
    jobs = re.search(r"(\d+) firstclaude jobs", done.stdout)
    red = sorted(set(re.findall(r"^FAIL (test_\S+)\s.*red again when run alone$", done.stdout, re.M)))
    need(done.returncode == 0 and counts and jobs, "run_tests.py: exit %d, %s" % (done.returncode, ", ".join(red) or done.stdout.strip()[-300:] or "no output"))
    return "%s fb tests, %s skipped here, %s fc jobs" % (counts.group(1), counts.group(2), jobs.group(1))


LIVE = (("session lock", check_lock), ("Stop hook", check_hook), ("wake queue", check_queue), ("mailbox", check_mailbox))


def piece(name, check):
    """Run one check in a temp folder of its own and print its line. True when it is green."""
    temp = os.path.realpath(tempfile.mkdtemp(prefix="fc-selfcheck-"))
    try:
        color, text = "green", check(temp, clean_env(temp))
    except Exception as error:   # noqa: BLE001 - whatever went wrong is this piece's line, and the next piece still runs
        color, text = "red", str(error) if isinstance(error, Red) else "%s: %s" % (type(error).__name__, error)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    print("%-5s  %-12s  %s" % (color, name, " ".join(text.split())[:600].encode("ascii", "replace").decode("ascii")), flush=True)
    return color == "green"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_selfcheck.py", description="Does firstboat work on this machine? One line per piece, green or red.")
    parser.add_argument("--live", action="store_true", help="only the live checks (seconds), not the test suites (minutes)")
    args = parser.parse_args(argv)
    print("system: " + system(), flush=True)
    pieces = LIVE if args.live else LIVE + (("tests", check_tests),)
    if not args.live:
        print("the live checks first, then the test suites, which take some minutes", flush=True)
    red = [name for name, check in pieces if not piece(name, check)]
    print("all green" if not red else "red: " + ", ".join(red))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
