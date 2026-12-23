#!/usr/bin/env python3
"""fc_autoarm.py - a Stop hook that starts firstboat's watcher itself and wakes the idle session with its event.

  python fc_autoarm.py boats   (as a Stop hook, JSON on stdin) runs fb_watch.py for the boats and Copilots
  python fc_autoarm.py crew    (as a Stop hook, JSON on stdin) runs fc_watch.py for each repo of the laptop crew, and for the
                               home of a secondmate, or of a firstboat with secondmates, so that a message wakes it when idle

fc_install.py registers both in settings.json with "asyncRewake": true and "timeout": 28800. Claude Code then starts
them in the background at the end of every turn. Exit 0 is silent. Exit 2 wakes the session, also an idle one, and
Claude reads what stands on stderr: one line of ours and the watcher's own JSON line. The turn that handles the event
ends in a Stop, which starts the next watcher. Nobody has to remember it.

Who may start one (everybody else gets exit 0 without a word: a crewmate, a subagent, another project's session):
  crew   the session whose name stands on the "First mate:" line of crew.md, as fc_watch_guard.py finds it, for the
         repo it sits in, or for every registered project when it sits outside every repo
         in a secondmate's home: the session named fc-<its id>, for the home itself and for the projects in it
  home   (part of crew) that secondmate; and in the main home, once a secondmate was launched, firstboat itself
  boats  the session that ran fb_task.py or fb_crew.py last (fb_common.claim_session keeps its id in
         <home>/session.json), or the one of a crew.md whose open row names a Copilot or a Codex

When one is needed: an open task with a boat and no night boat on duty; an open row for a Copilot; a crew.md row that
fc_watch.py watches, or a note nobody has read; a home always, because an idle secondmate waits for its next message. When the watcher itself says that nothing is left (no-tasks, nothing), the hook ends in silence.

One watcher, never two. Claude Code runs this hook again at each Stop, also while the last one still waits. So each
target has a claim, <home>/autoarm.json or <repo>/.firstclaude/autoarm.json, read and written under a lock:
  - a claim of this session whose hook still lives: nothing to do
  - a live watcher that no hook started (a background command): nothing to do, its own end wakes the session
  - a claim whose hook died, or one of another session: nobody would hear that watcher, so the new one starts with
    --takeover, and the old one ends by itself without an event
Two hooks in the same moment: the second finds the first one's claim, and the watcher's own lock stands behind that.

The supervision host. When this home runs it (fc_supervision_engine_lib.py; it does unless the file supervision-host-off is there),
claude is there, and this session holds or can take the home's session lock, the hook starts fc_supervision_host.py instead of the
watcher. The host runs the watcher itself, handles routine events in a headless session of its own and ends only when this session
is needed: with the watcher's line, with lines that begin "supervision-host:", or with both. In every other case, and when a host
broke, the plain watcher runs and every event comes here.

A quiet timeout of the watcher starts it again here, without a turn. Shortly before Claude Code would end the hook
(its exit 2 would then be lost) the hook wakes the session once with one line, and the next Stop goes on. A watcher
that fails is tried twice, then told once; the same failure is not told again until an event came through.
stop_hook_active is not looked at: it is true after every wake, and the watchers never tell the same thing twice.

It needs Claude Code 2.1.287 or newer. An older one does not know asyncRewake and would hold the turn until the watcher
ends, so fc_install.py registers fc_watch_guard.py there instead. Any error of the hook itself is silence and exit 0.
Python 3, standard library only; Windows (Git Bash or PowerShell), macOS, Linux.

Ported from firstmate (https://github.com/kunchenguid/firstmate), bin/fm-claude-stop-autoarm.sh and bin/fm-watch-arm.sh.

Copyright (c) 2026 Kun Chen

MIT License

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
"""

import contextlib
import glob
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fc_home  # noqa: E402
import fb_watch_ticks  # noqa: E402
import fc_watch  # noqa: E402
import fc_watch_guard  # noqa: E402

HOOK_SECONDS = 28800     # the "timeout" of the hook in settings.json
SPARE = 300              # seconds before that end at which the hook ends by itself
ROUND = 120              # minutes of one run of a watcher
TRIES = 2                # runs of a watcher that fails before it is told
PAUSE = 5                # seconds between them
SHOWN = 8000             # characters of the watcher's line that go to Claude
QUIET = ("nothing", "no-tasks", "locked", "superseded")
MSYS_PATH = re.compile(r"/([A-Za-z])(/.*)?")


def native(path, windows=os.name == "nt"):
    """A folder as this system's Python reads it: Git Bash may say /c/work where Windows says C:\\work."""
    found = MSYS_PATH.fullmatch(path) if windows else None
    return found.group(1).upper() + ":" + (found.group(2) or "/").replace("/", "\\") if found else path


# ---------------------------------------------------------------- what is to be watched

class Target:
    """One watcher: its script, its lock, its claim file, its log."""

    def __init__(self, kind, folder, repo=None):
        self.kind, self.repo, self.folder = kind, repo, folder
        self.claim = os.path.join(folder, "autoarm-home.json" if kind == "home" else "autoarm.json")
        self.log = os.path.join(folder, "events.log")
        self.page = {"boats": "watch.md", "home": "secondmates.md"}.get(kind, "laptop-watch.md")

    def command(self, takeover, minutes):
        if self.kind == "boats":
            found = [sys.executable, os.path.join(HERE, "fb_watch.py")]
        elif self.kind == "home":
            found = [sys.executable, os.path.join(HERE, "fc_watch.py"), "--home", self.repo]
        else:
            found = [sys.executable, os.path.join(HERE, "fc_watch.py"), "--repo", self.repo]
        return found + ["--max-minutes", "%.2f" % minutes] + (["--takeover"] if takeover else [])

    def host_command(self, takeover, seconds):
        where = ["--repo", self.repo] if self.kind == "crew" else ["--boats"]
        return [sys.executable, os.path.join(HERE, "fc_supervision_host.py"), "park"] + where + [
            "--park-seconds", "%d" % max(1, seconds), "--owner", str(os.getpid())] + (["--takeover"] if takeover else [])

    def left_by_a_host(self, pid):
        """True when this watcher was started by a supervision host: nobody but that host would hear it."""
        found = fc_watch_guard.read_json(os.path.join(self.folder, ".supervision-host")) or {}
        return any(row and row[0] == pid for row in found.get("watchers") or [])

    def holder(self):
        """(pid of the live watcher or None, True when a dead one still holds the lock)."""
        if self.kind != "boats":
            row = fc_watch.lock_holder(os.path.join(self.folder, "home-watch.lock" if self.kind == "home" else "watch.lock"))
            return (row["pid"] if row else None), False      # fc_watch.py replaces a dead one's lock by itself
        import fb_watch
        row = fb_watch.Lock(30).holder()
        if row and not fc_watch.pid_alive(row.get("pid")):
            return None, True       # killed a moment ago: fb_watch.py believes its lock until the beat is old
        return (row["pid"] if row else None), False


def mine(repos, name):
    """[(repo, rows of its Tasks table)] of the repos whose firstboat is this session."""
    found = []
    for repo in repos if name else []:
        path = os.path.join(repo, ".firstclaude", "crew.md")
        try:
            if fc_watch_guard.read_crew(path)[0] == name:
                found.append((repo, fc_watch.parse_tasks(path) or []))
        except (OSError, ValueError, fc_watch.CrewUnreadable):
            continue
    return found


def crew_open(repo):
    """True when fc_watch.py has something to watch in this repo, a note to tell, or a row to complain about."""
    rows, watched = fc_watch.read_watched(repo, os.path.join(repo, ".firstclaude"))
    return bool(watched or fc_watch.pr_rows(rows) or fc_watch.refused_slugs(rows) or fc_watch.mail(os.path.join(repo, ".firstclaude")) or fb_watch_ticks.crew_keep(repo))


def mate_home(start, name):
    """The secondmate's home the folder lies in, when this session is that secondmate (fc_secondmate.py names it fc-<id>), else None.
    A crewmate of the secondmate works in a worktree inside the same home, so the folder alone says nothing."""
    folder = os.path.abspath(start)
    while True:
        marker = os.path.join(folder, fc_home.MARKER)
        if os.path.lexists(marker):
            return folder if fc_home.regular(marker) and name == "fc-" + fc_home.read(marker).strip() else None
        if os.path.dirname(folder) == folder:
            return None
        folder = os.path.dirname(folder)


def repos_of(home):
    """The projects of a secondmate: its clones, and its home itself for a domain without clones."""
    return [repo for repo in sorted(glob.glob(os.path.join(glob.escape(home), "projects", "*"))) + [home]
            if os.path.isfile(os.path.join(repo, ".firstclaude", "crew.md"))]


def main_home():
    """The main firstboat's home when it has launched a secondmate, else None: only then somebody rings it."""
    home = os.path.join(os.path.abspath(fc_home.fc_projects.config_dir()), "firstclaude")
    metas = glob.glob(os.path.join(glob.escape(home), "state", "*.meta"))
    return home if any(fc_home.get(meta, "kind") == "secondmate" for meta in metas) else None


def copilot_open(rows):
    return any(row.get("state", "").lower() in fc_watch.WATCHED_STATES
               and row.get("crewmate", "").strip().lower().startswith(("copilot ", "codex ")) for row in rows)


def boats_open():
    import fb_watch
    try:
        state = fb_common.load()
    except (fb_common.FirstboatError, OSError):
        return True      # the watcher ends with exit 4 and says what is wrong; the hook tells that once
    return not fb_common.night_row(state) and bool(fb_watch.crew(state) or fb_watch_ticks.boats_keep())


def targets(kind, event):
    session = event.get("session_id")
    if event.get("hook_event_name") not in (None, "Stop") or event.get("agent_id") or not isinstance(session, str) or not session:
        return []
    start = event.get("cwd") or os.getcwd()
    name = fc_watch_guard.session_name(session)
    home = mate_home(native(start), name) if isinstance(start, str) and name else None
    repo = fc_watch_guard.find_repo_upward(native(start)) if isinstance(start, str) else None
    crews = mine(repos_of(home) if home else [repo] if repo else fc_watch_guard.registered_repos() if name else [], name)
    if kind == "crew":
        if not home and (crews or fb_common.claimed_session() == session):
            home = main_home()
        return ([Target("crew", os.path.join(one, ".firstclaude"), one) for one, _ in crews if crew_open(one)]
                + ([Target("home", fc_home.queue_dir(home), home)] if home else []))
    need = fb_common.claimed_session() == session and boats_open()
    if not need and any(copilot_open(rows) for _, rows in crews):
        need = True      # at night fb_watch.py refuses by itself, which is silence
    return [Target("boats", fb_common.home())] if need else []


# ---------------------------------------------------------------- one hook for each target

def read_claim(target):
    data = fc_watch_guard.read_json(target.claim)
    return data if data and isinstance(data.get("session"), str) else None


def write_claim(target, claim):
    fb_common.write_text(target.claim, json.dumps(claim) + "\n")


def take(target, session):
    """None when nothing is to be done, else (this hook's claim, True when the watcher has to start with --takeover)."""
    with fb_common.locked(target.claim):
        old = read_claim(target)
        waits = bool(old and old.get("open"))
        if waits and old["session"] == session and fc_watch.task_pid_alive(old.get("hook"), old.get("token")):
            return None
        pid, dead = target.holder()
        if pid and not (waits and old.get("watcher") == pid) and not target.left_by_a_host(pid):
            return None
        claim = {"session": session, "hook": os.getpid(), "token": fc_watch.process_token(os.getpid()), "watcher": None, "open": True,
                 "time": fb_common.stamp(), "told": old.get("told", "") if old and old["session"] == session else ""}
        write_claim(target, claim)
        return claim, dead or waits or bool(old and old["session"] != session)


def update(target, claim, **changes):
    """Write into the claim while it is still this hook's. False: another hook has taken over."""
    with fb_common.locked(target.claim):
        now = read_claim(target)
        if not now or (now["session"], now.get("hook"), now.get("token")) != (claim["session"], claim["hook"], claim["token"]):
            return False
        claim.update(changes)
        write_claim(target, claim)
        return True


def host_runs():
    """True when the supervision host takes the place of the watcher in this session. Never for a home's own queue: the host
    watches the boats or one project, and what a home is told is for its own session."""
    import fc_session_lock
    import fc_supervision_engine_lib
    if fc_supervision_engine_lib.fm_supervision_host_attended_ready():
        return False
    home = fb_common.home()
    try:
        return fc_session_lock.fm_session_lock_owned_by_self(home) or bool(fc_session_lock.fm_lock_acquire(home)[0])
    except (OSError, ValueError):
        return False


def end_host(folder):
    """End what a host that broke left running: its engine and its watcher."""
    import fc_supervision_host
    with contextlib.suppress(Exception):
        fc_supervision_host.Host(Target("boats", folder)).end_predecessor()


# ---------------------------------------------------------------- the watcher as a child of this hook

def split_host(out):
    """(the watcher's part of an output, the lines of the supervision host under it)."""
    lines = out.strip().splitlines()
    return "\n".join(line for line in lines if not line.startswith("supervision-host")), [line for line in lines if line.startswith("supervision-host")]


def last_record(out):
    """The JSON object on the last line of a watcher's output, or None."""
    for line in reversed(out.strip().splitlines()):
        try:
            data = json.loads(line)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None
    return None


class Run:
    """The watcher of one target, and what its end means."""

    def __init__(self, target, claim, takeover, ends, until, host=False):
        self.host, self.broke = host, False
        self.target, self.claim, self.takeover, self.ends, self.until = target, claim, takeover, ends, until
        self.child, self.tries = None, 0

    def start(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        minutes = max(0.01, min(ROUND, (self.until - time.time()) / 60))
        command = self.target.host_command(self.takeover, self.until - time.time()) if self.host else self.target.command(self.takeover, minutes)
        self.child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, encoding="utf-8", errors="replace", creationflags=flags)
        self.takeover = False
        threading.Thread(target=self.follow, args=(self.child,), daemon=True).start()
        update(self.target, self.claim, watcher=self.child.pid)

    def follow(self, child):
        out, err = child.communicate()
        self.ends.put((self, child.returncode, out, err))

    def judge(self, code, out, err):
        """("wake", text), ("quiet", ""), ("again", "") or ("fail", text) for a watcher that ended."""
        out, lines = split_host(out)
        if any(line.startswith("supervision-host stood down") for line in lines):
            return "quiet", ""
        record = last_record(out)
        event = record.get("event") if record else None
        if lines:
            return "wake", "\n".join(([self.words(event, out)] if event else ["firstboat: the supervision host needs you. Do not start the watcher: this hook "
                                                                              "starts it again when your turn ends."]) + lines)
        if self.host and not event:
            self.host, self.broke, self.takeover = False, True, True      # the plain watcher from now on, and every event comes to the chat
            end_host(self.target.folder)
            return "again", ""
        if event == "timeout":
            evidence = record.get("evidence") or {}
            if self.target.kind == "crew" and (evidence.get("past_expected") or evidence.get("prs_not_read")):
                return "wake", self.words(event, out)
            if self.until - time.time() > 60:
                return "again", ""
            return "wake", ("firstboat: the hook that runs the watcher ends after 8 hours and nothing happened. No message to the user: "
                            "end this turn, and the hook starts the watcher again.")
        if event in QUIET or code in (3, 5):
            return "quiet", ""
        if event and event != "error":
            return "wake", self.words(event, out)
        said = (record or {}).get("error") or ((err.strip() or out.strip()).splitlines() or ["it said nothing"])[-1]
        return "fail", "exit %s: %s" % (code, said)

    def words(self, event, out):
        line = out.strip().splitlines()[-1]
        if len(line) > SHOWN:
            line = line[:SHOWN] + "... (cut; the whole event stands at the end of %s)" % self.target.log
        where = " in %s" % self.target.repo if self.target.repo else ""
        return ("firstboat: the watcher%s ended with the event %s. Handle it, and every one under other, as %s says. Do not start the "
                "watcher: this hook starts it again when your turn ends.\n%s" % (where, event, self.target.page, line))

    def failed(self, what):
        where = " for %s" % self.target.repo if self.target.repo else ""
        return ("firstboat: the watcher%s does not run (%s). Nothing wakes you until it does. Find the cause (%s, the table of exit codes), "
                "or tell the user. The hook tries again at the end of each turn and does not repeat this message."
                % (where, fb_common.scrub(what), self.target.page))


def stop(run):
    """End the child of this hook; what it had to say still arrives through its thread."""
    if run.child and run.child.poll() is None:
        try:
            if run.host and os.name == "nt":        # Windows ends one process only; the host's engine and watcher have to go too
                import fc_launch
                fc_launch.kill_tree(run.child.pid)
                return
            run.child.terminate()
        except OSError:
            pass


def hold(runs, ends):
    """Wait for the watchers. Returns the texts that wake the session; [] is silence."""
    wake, left = [], list(runs)
    for run in runs:
        run.start()
    while left:
        run, code, out, err = ends.get()
        what, text = run.judge(code, out, err)
        if what == "again" and not wake:
            run.tries = 0
            run.start()
            continue
        if what == "fail" and not wake:
            run.tries += 1
            if run.tries < TRIES and code not in (2, 4):     # 2 and 4 say what is wrong; a second look changes nothing
                time.sleep(PAUSE)
                run.start()
                continue
        left.remove(run)
        if wake and what != "wake":
            if not run.broke:       # else the claim stays open: the next watcher takes over and tells again what the host had in hand
                update(run.target, run.claim, open=False)    # ended by stop() below: the next Stop starts it again
            continue
        told = run.claim["told"]
        if what == "fail":
            what, text, told = "quiet" if text == told else "wake", run.failed(text), text
        elif what == "wake":
            told = ""
        if update(run.target, run.claim, open=False, told=told) and what == "wake":
            wake.append(text)
            for other in left:
                stop(other)
    return wake


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["-h"], ["--help"]):
        sys.stdout.write(__doc__ or "")
        return 0
    if args not in (["boats"], ["crew"]):
        sys.stderr.write("usage: fc_autoarm.py boats|crew (a Stop hook of Claude Code, see --help)\n")
        return 1     # not 2: as a hook that would wake the session
    if os.environ.get("FM_SUPERVISION_ACTOR"):
        return 0     # the supervision host's own session has no watcher
    runs = []
    try:
        until = time.time() + HOOK_SECONDS - SPARE
        raw = sys.stdin.buffer.read() if not sys.stdin.isatty() else b""
        event = json.loads(raw.decode("utf-8-sig")) if raw.strip() else {}
        if not isinstance(event, dict):
            return 0
        ends = queue.Queue()
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        for target in targets(args[0], event):
            taken = take(target, event["session_id"])
            if taken:
                runs.append(Run(target, taken[0], taken[1], ends, until, target.kind != "home" and host_runs()))
        wake = hold(runs, ends)
        if wake:
            sys.stderr.buffer.write(("\n".join(wake) + "\n").encode("utf-8"))
            sys.stderr.flush()
            return 2
    except BaseException:   # noqa: BLE001 - a hook that fails would disturb the session; the open claim makes the next one take over
        for run in runs:
            stop(run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
