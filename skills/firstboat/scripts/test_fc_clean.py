#!/usr/bin/env python3
"""test_fc_clean.py - what fc_clean.py stops and, above all, what it never stops. Run: python test_fc_clean.py

The decision is checked on made-up process lists, each starting from a program that
does qualify and adding the one thing that must save it. The only processes ended are
dummies this test starts itself, in a temporary repo whose tasks name no other folder.
"""

import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CLEAN = os.path.join(HERE, "fc_clean.py")
FAILED = []
NOW = time.mktime((2026, 12, 15, 17, 0, 0, 0, 0, -1))


def check(label, ok, detail: object = ""):
    print("%s  %s%s" % ("ok  " if ok else "FAIL", label, ("  [%s]" % (detail,)) if detail and not ok else ""))
    if not ok:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def set_crew(repo, rows, mate="mate"):
    """rows: (slug, state, worktree) or (slug, state, worktree, crewmate, time)."""
    lines = ["# Crew", "", "First mate: %s [r1]" % mate, "", "# Tasks", "",
             "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    for row in rows:
        slug, state, worktree = row[:3]
        crewmate, when = row[3:] if len(row) > 3 else ("one", "2026-12-15 12:00")
        lines.append("| %s | ship | %s | %s | fc/%s | %s | %s |  |" % (slug, crewmate, worktree, slug, state, when))
    write(os.path.join(repo, ".firstclaude", "crew.md"), "\n".join(lines) + "\n")


def set_keep(repo, *values):
    write(os.path.join(repo, ".firstclaude", "config.md"),
          "# Config\n\n| Key | Value |\n|---|---|\n| mode | local-only |\n" + "".join("| keep | %s |\n" % v for v in values))


def linked(root, name):
    """A folder that looks like a linked worktree of root, without running git."""
    path = os.path.join(os.path.dirname(root), name)
    write(os.path.join(path, ".git"), "gitdir: %s/.git/worktrees/%s\n" % (root.replace("\\", "/"), name))
    return path


def proc(pid, ppid, name, cmd, minutes_old=300.0, mb=100):
    return {"pid": pid, "ppid": ppid, "name": name, "cmd": cmd, "start": NOW - minutes_old * 60, "bytes": mb * 2**20, "cwd": None}


class World(object):
    """A made-up machine: VS Code > a Claude session > a shell > a dev server in the worktree of a landed task."""

    def __init__(self, clean, base):
        self.clean = clean
        self.repo = os.path.join(base, "proj")
        os.makedirs(os.path.join(self.repo, ".git"), exist_ok=True)
        self.wt = linked(self.repo, "proj-fc-a")
        self.wt_b = linked(self.repo, "proj-fc-b")
        self.reset()

    def reset(self):
        self.ports = {}
        self.own = 999
        set_keep(self.repo, "none")
        set_crew(self.repo, [("a", "landed", self.wt), ("b", "working", self.wt_b)])
        write(self.clean.fc_projects.registry_path(), "# Projects\n")
        shutil.rmtree(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "sessions"), ignore_errors=True)
        shutil.rmtree(os.path.join(self.repo, ".firstclaude", "pids"), ignore_errors=True)
        self.procs = {}
        self.add(proc(1, 0, "explorer.exe", "explorer.exe", 900))
        self.add(proc(10, 1, "Code.exe", "Code.exe", 800))
        self.add(proc(11, 10, "bash.exe", "bash.exe --login", 790))
        self.add(proc(20, 11, "claude.exe", "claude", 780))
        self.add(proc(30, 20, "bash.exe", "bash -c server", 400))
        self.add(self.server())
        self.add(proc(32, 31, "node.exe", "node worker.js", 299))
        self.add(proc(998, 20, "bash.exe", "bash -c python", 1))
        self.add(proc(999, 998, "python.exe", "python fc_clean.py stop", 0.5))

    def server(self, pid=31, ppid=30, wt=None, minutes_old=300.0):
        cmd = '"C:\\Program Files\\nodejs\\node.exe" "%s/node_modules/next/dist/bin/next" start -p 3100' % (wt or self.wt)
        return proc(pid, ppid, "node.exe", cmd, minutes_old)

    def add(self, item):
        self.procs[item["pid"]] = item

    def session(self, pid, name, former=()):
        write(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "sessions", "%d.json" % pid),
              json.dumps({"pid": pid, "name": name, "formerNames": list(former)}))

    def programs(self):
        keep, problem = self.clean.keep_list(self.repo)
        if problem is not None:
            raise RuntimeError(problem)
        return self.clean.classify(self.procs, self.ports, self.clean.read_state(self.repo, self.procs), keep, self.own, NOW)

    def entry(self, pid=31):
        found = [e for e in self.programs() if e["pid"] == pid]
        return found[0] if found else {}

    def stops(self):
        return [e["pid"] for e in self.programs() if e["stop"]]


def stays(world, label, words, pid=31):
    entry = world.entry(pid)
    check("never stopped: " + label, world.stops() == [] and words in entry.get("reason", ""), (world.stops(), entry))


def case_qualifies(world):
    print("\n[qualifies] a leftover dev server of a landed task")
    world.ports = {32: {3100}}
    entry = world.entry()
    check("the server's tree is the one program to stop", world.stops() == [31], world.programs())
    check("its entry names task, state, port, age, size and kind",
          entry["tasks"] == [{"task": "a", "state": "landed", "crewmate": "one"}] and entry["ports"] == [3100] and entry["minutes"] == 300
          and entry["mb"] == 200 and entry["processes"] == 2 and entry["kind"] == "dev server", entry)
    for state in ("dropped", "taken back", "reported"):
        world.reset()
        set_crew(world.repo, [("a", state, world.wt, "one", "2026-12-15 16:00")])
        check("a %s task's server qualifies too" % state, world.stops() == [31], world.programs())
    world.reset()
    del world.procs[30]
    check("a server whose shell is gone is still assigned by its own command line", world.stops() == [31], world.programs())
    world.reset()
    world.add(proc(40, 31, "chrome-headless-shell.exe", "chrome-headless-shell.exe --type=renderer", 200))
    check("a headless browser the program started belongs to its tree", world.stops() == [31] and world.entry()["processes"] == 3, world.programs())
    world.reset()
    del world.procs[31], world.procs[32]
    world.add(proc(30, 20, "bash.exe", 'bash -c "cd %s && node shot.js"' % world.wt.replace("\\", "/"), 400))
    world.add(proc(41, 30, "node.exe", "node shot.js", 390))
    world.add(proc(42, 41, "chrome.exe", "chrome.exe --headless=new", 380))
    check("a headless browser under an unlisted program is stopped alone, not the program above it", world.stops() == [42], world.programs())


def case_sessions(world):
    print("\n[sessions] an open task's program qualifies only when its crewmate's session is gone")
    set_crew(world.repo, [("a", "working", world.wt)])
    stays(world, "no session record to read: unknown, not gone", "session is unknown")
    world.session(20, "one")
    stays(world, "a working task whose crewmate is there", "session is alive")
    world.session(20, "renamed", ["one"])
    stays(world, "the crewmate's session was renamed meanwhile", "session is alive")
    world.session(20, "renamed", [{"name": "one", "since": 1}])
    stays(world, "the former name is kept as a record", "session is alive")
    world.session(20, "someone else")
    check("other sessions are there, the crewmate's is not: gone, so the program qualifies", world.stops() == [31], world.programs())
    world.reset()
    set_crew(world.repo, [("a", "working", world.wt)])
    record = os.path.join(world.repo, ".firstclaude", "pids", "a.json")
    write(record, json.dumps({"pid": os.getpid()}))
    stays(world, "a launched crewmate whose recorded pid runs", "session is alive")
    write(record, json.dumps({"pid": os.getpid(), "ended": "2026-12-15 12:00"}))
    check("a launched crewmate whose record says ended: the program qualifies", world.stops() == [31], world.programs())


def case_tasks(world):
    print("\n[tasks] who still needs the program")
    set_crew(world.repo, [("a", "landed", world.wt), ("a2", "working", world.wt)])
    stays(world, "a second, open task in the same worktree", "task a2 is working")
    set_crew(world.repo, [("a", "reported", world.wt, "one", "2026-12-15 11:00")])
    stays(world, "started after the task was reported (a proof or a preview)", "in use")
    set_crew(world.repo, [("a", "", world.wt)])
    stays(world, "a row without a state", "without a state")


def case_never_programs(world):
    print("\n[never] VS Code, the user's browser, Claude and this script")
    world.add(world.server(ppid=11))
    stays(world, "started in VS Code's own terminal, with no Claude session between", "VS Code")
    world.reset()
    world.add(proc(50, 31, "Code.exe", "Code.exe", 10))
    stays(world, "a tree that holds VS Code", "its tree holds pid 50")

    world.reset()
    world.add(proc(51, 31, "chrome.exe", "chrome.exe --profile-directory=Default", 10))
    stays(world, "a tree that holds the user's Chrome", "the user's own browser")
    world.reset()
    world.add(proc(52, 1, "msedge.exe", "msedge.exe %s/index.html" % world.wt, 500))
    world.add(world.server(ppid=52))
    stays(world, "a program the user's Edge started", "the user's own browser")
    del world.procs[31], world.procs[32]
    stays(world, "the user's Edge itself, though it has a file of the worktree open", "the user's own browser", pid=52)

    world.reset()
    world.add(proc(53, 31, "claude.exe", "claude", 10))
    stays(world, "an ancestor of a Claude session", "an ancestor of a Claude session")
    world.reset()
    world.add(proc(54, 20, "node.exe", "node C:/x/@anthropic-ai/claude-code/cli.js --add-dir %s" % world.wt, 300))
    check("never stopped: a Claude session run by node that names the worktree", 54 not in [e["pid"] for e in world.programs()], world.programs())
    world.reset()
    world.session(31, "x")
    check("never stopped: a pid in Claude Code's own session records, whatever its name", world.stops() == [], world.programs())
    world.reset()
    world.session(32, "x")
    stays(world, "a tree that holds a session known only by its record", "an ancestor of a Claude session")

    world.reset()
    world.add(proc(998, 31, "bash.exe", "bash", 1))
    stays(world, "an ancestor of this script", "this script or an ancestor of it")
    world.reset()
    world.own = 31
    stays(world, "this script itself", "this script or an ancestor of it")


def case_never_keep(world):
    print("\n[never] the keep list")
    for keep, ports, label in (("port 3100", {31: {3100}}, "a kept port"), ("port 3100", {32: {3100}}, "a kept port held by a process below it"),
                               ("bin/next", {}, "a kept text in its command line")):
        world.ports = ports
        set_keep(world.repo, "port 5180", keep)
        stays(world, label, "keep list")
    world.ports = {}
    for folder in (world.wt.replace("\\", "/"), world.wt.replace("/", "\\") + "\\" if os.name == "nt" else world.wt + "/"):
        set_keep(world.repo, folder)
        stays(world, "a kept folder, written as %s" % ("C:/..." if "/" in folder else "C:\\..."), "keep list")
    world.add(proc(30, 20, "bash.exe", "bash -c 'cd %s && npx next'" % world.wt, 400))
    world.add(proc(31, 30, "node.exe", "node node_modules/next/dist/bin/next start", 300))
    stays(world, "a program started with a relative path in a kept folder", "keep list")
    world.reset()
    world.ports = {30: {3100}}
    set_keep(world.repo, "port 3100")
    stays(world, "started by a program on the keep list", "keep list")
    world.ports = {31: {31000}}
    check("a kept port is the whole number: 31000 is not 3100", world.stops() == [31], world.programs())


def case_never_foreign(world):
    print("\n[never] another firstboat session's worktree")
    other = os.path.join(os.path.dirname(world.repo), "other")
    os.makedirs(os.path.join(other, ".git"), exist_ok=True)
    theirs = linked(other, "other-fc-a")
    set_crew(other, [], mate="someone else")
    set_crew(world.repo, [("a", "landed", theirs)])
    world.add(world.server(wt=theirs))
    stays(world, "a worktree of a repo with another firstboat session", "whose firstboat is someone else")
    set_crew(other, [], mate="mate")
    check("the same repo under this first mate: it qualifies", world.stops() == [31], world.programs())
    write(os.path.join(other, ".firstclaude", "crew.md"), "# Crew\n")
    stays(world, "a worktree of a repo whose firstboat cannot be read", "not readable")
    world.reset()
    set_crew(other, [("z", "working", world.wt)], mate="mate")
    world.clean.fc_projects.add(other, "other")
    stays(world, "a registered repo has an open task in the same worktree", "also the worktree of task z")


def case_never_unassigned(world):
    print("\n[never] a program that cannot be assigned, or is not on the allow list")
    world.add(proc(31, 30, "node.exe", "node node_modules/next/dist/bin/next start", 300))
    stays(world, "a program no task can be named for", "no task of this crew")
    world.add(world.server(wt=world.wt + "bc"))
    stays(world, "a folder whose name only starts like the worktree's", "no task of this crew")
    os.makedirs(world.wt + " copy")
    world.add(world.server(wt=world.wt + " copy"))
    stays(world, "a folder called '<worktree> copy'", "no task of this crew")
    shutil.rmtree(world.wt + " copy")
    world.reset()
    set_crew(world.repo, [("a", "landed", world.wt), ("b", "landed", world.wt_b)])
    world.procs[31]["cmd"] += " --also %s/x" % world.wt_b
    stays(world, "a program that names two worktrees", "several tasks")
    world.reset()
    set_crew(world.repo, [("a", "landed", world.repo)])
    world.add(world.server(wt=world.repo))
    stays(world, "a program in the main checkout", "main checkout")
    world.reset()
    world.add(proc(31, 30, "node.exe", "node %s/scripts/build-data.js" % world.wt, 300))
    stays(world, "a kind that is not on the allow list", "not on the allow list")
    world.reset()
    world.add(world.server(pid=33, ppid=32, wt=world.wt_b, minutes_old=200))
    stays(world, "a tree that holds another task's program", "another task")
    world.reset()
    world.add(proc(30, 20, "Code.exe", "Code.exe", 0))
    check("a parent younger than its child is a reused pid, not its parent", world.stops() == [31], world.programs())


def case_skill_text():
    print("\n[skill] SKILL.md step 6.10 says what to do when memory is low")
    with open(os.path.join(os.path.dirname(HERE), "laptop.md"), encoding="utf-8") as fh:
        step6 = fh.read().split("## Step 6", 1)[-1].split("## Step 7", 1)[0]
    rule = step6.split("\n10. ", 1)[-1] if "\n10. " in step6 else ""
    for label, text in (("on low-memory, list comes first and changes nothing", "fc_clean.py list --repo \"<repo root>\"` first, which changes nothing"),
                        ("stop ends only what is left over from the crew's own finished tasks", "left over from the crew's own finished tasks"),
                        ("one line to the user", "tell the user in one line what was stopped"),
                        ("no other program is ended by hand", "Never end any other program by hand"),
                        ("the keep row is asked for once and written with fc_config.py", "fc_config.py add keep")):
        check(label, text in rule, rule[:120])


def case_kinds(clean):
    print("\n[kinds] the short allow list")
    for name, cmd, kind in (
        ("node.exe", '"C:\\Program Files\\nodejs\\node.exe" C:\\x\\node_modules\\next\\dist\\bin\\next dev', "dev server"),
        ("node.exe", "node C:/x/node_modules/next/dist/server/lib/start-server.js", "dev server"),
        ("node.exe", '"node" "C:\\x\\node_modules\\.bin\\\\..\\next\\dist\\bin\\next" start -p 3102', "dev server"),
        ("node.exe", "node C:/x/node_modules/vite/bin/vite.js --port 5173", "dev server"),
        ("node.exe", "node C:/n/node_modules/npm/bin/npm-cli.js run dev", "dev server"),
        ("node.exe", "node C:/x/node_modules/next/dist/bin/next build", None),
        ("node.exe", "node C:/x/node_modules/vite/bin/vite.js build", None),
        ("node.exe", "node C:/n/node_modules/npm/bin/npm-cli.js install", None),
        ("node.exe", "node C:/n/node_modules/npm/bin/npm-cli.js run deploy", None),
        ("node.exe", "node C:/x/node_modules/@playwright/test/cli.js test", "test run"),
        ("node.exe", "node C:/x/node_modules/vitest/vitest.mjs run", "test run"),
        ("python.exe", "python -u test_fc_watch.py", "test run"),
        ("python.exe", "C:\\Prg64\\python.exe tests/run_drills.py", "test run"),
        ("python.exe", "python -m pytest -q", "test run"),
        ("python.exe", "python main/pipeline/run.py", None),
        ("python.exe", "python -c test_x.py", None),
        ("chrome-headless-shell.exe", "chrome-headless-shell.exe --no-sandbox", "headless browser"),
        ("chrome.exe", "chrome.exe --headless=new", "headless browser"),
        ("chrome.exe", "chrome.exe", None),
        ("postgres.exe", "postgres.exe", None),
    ):
        found = clean.allowed_kind(proc(5, 1, name, cmd))
        check("%s -> %s" % (cmd[-60:], kind), found == kind, found)
    hidden = clean.shown("node x --token=abc123 --api-key s3cret end")
    check("the shown command line hides a token and a key", "abc123" not in hidden and "s3cret" not in hidden and hidden.endswith("end"), hidden)
    case_logins(clean)


def case_logins(clean):
    """Logins in a command line: an Authorization header, a password in an address, a bare key."""
    for label, cmd, secret in (
        ("a Bearer header", 'curl -H "Authorization: Bearer abc123def" https://x.example/api', "abc123def"),
        ("a Basic header", "curl -H 'Authorization: Basic dXNlcjpwdw==' https://x.example", "dXNlcjpwdw=="),
        ("a lower-case header", 'curl -H "authorization: bearer zzz999yyy" https://x.example', "zzz999yyy"),
        ("a password in an address", "node app.js postgres://admin:hunter2pw@db.example:5432/shop", "hunter2pw"),
        ("a password in a mysql address", "node app.js mysql://root:p4ssw0rd@127.0.0.1/db", "p4ssw0rd"),
        ("an sk- key", "node app.js --model x sk-ant-api03-AbCdEfGh1234567890", "AbCdEfGh1234567890"),
        ("a ghp_ token", "git clone https://x ghp_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"),
        ("an AWS key id", "aws s3 ls AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE"),
        ("a long token-looking string", "node app.js 9f8e7d6c5b4a39281706f5e4d3c2b1a0aabbccdd", "9f8e7d6c5b4a39281706f5e4d3c2b1a0aabbccdd"),
    ):
        hidden = clean.shown(cmd)
        check("the shown command line hides " + label, secret not in hidden, hidden)
    plain_cmd = "node /work/proj-fc-a/node_modules/next/dist/bin/next start -p 3100 postgres://admin@db.example/shop"
    check("a command line without a login stays readable", clean.shown(plain_cmd) == plain_cmd, clean.shown(plain_cmd))
    check("the header and the scheme stay readable", clean.shown('curl -H "Authorization: Bearer abc123def" u').startswith('curl -H "Authorization: Bearer'))


def case_macos_paths(world):
    print("\n[macos] a program path with a space")
    clean = world.clean
    code = "/Applications/Visual Studio Code.app/Contents"
    lines = [
        "  40     1  90000 Mon Dec 15 09:00:00 2026 %s/MacOS/Electron --crash-reporter-id=1" % code,
        "  41    40  50000 Mon Dec 15 09:01:00 2026 %s/Frameworks/Code Helper (Renderer).app/Contents/MacOS/Code Helper (Renderer) --type=renderer" % code,
        "  42    40  20000 Mon Dec 15 09:02:00 2026 /usr/local/bin/node /work/proj-fc-a/node_modules/next/dist/bin/next start -p 3100",
        "  43     1  20000 Mon Dec 15 09:02:00 2026 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --headless=new",
    ]
    real = clean.run_text
    clean.run_text = lambda argv, timeout=120: "\n".join(lines) + "\n"
    try:
        found = clean.posix_processes()
    finally:
        clean.run_text = real
    names = dict((pid, p["name"]) for pid, p in found.items())
    check("the program name is not cut at the space", names.get(40) == "Electron" and names.get(41) == "Code Helper (Renderer)"
          and names.get(43) == "Google Chrome" and names.get(42) == "node", names)
    check("the arguments stay in the command line", "--type=renderer" in found[41]["cmd"], found[41]["cmd"])
    world.procs = {1: proc(1, 0, "launchd", "/sbin/launchd"), 999: proc(999, 1, "python", "python fc_clean.py stop")}
    for pid, item in found.items():
        world.add(dict(item, cwd=None, start=NOW - 18000))
    world.own = 999
    entry = world.entry(42)
    check("a server started from VS Code on macOS is never named to stop", not entry.get("stop"), entry)
    check("the reason is VS Code", "VS Code" in entry.get("reason", ""), entry)


def case_stop_rereads(world):
    """stop on the made-up machine: end_process is replaced, so nothing real is touched."""
    print("\n[stop] everything is read again right before a stop")
    clean = world.clean
    real = (clean.processes, clean.listening_ports, clean.end_process, clean.own_pid)
    ended = []
    log = os.path.join(world.repo, ".firstclaude", "events.log")

    def fake_end(item):
        ended.append(item["pid"])
        return "ended"

    def attempt(change=None):
        world.reset()
        del ended[:]
        if os.path.isfile(log):
            os.remove(log)
        return clean.stop_programs(world.repo, before_stop=change)

    def refuses(label, words):
        del ended[:]
        try:
            clean.stop_programs(world.repo)
            said = "no error"
        except clean.CleanError as error:
            said = str(error)
        check(label, words in said and ended == [], (said, ended))

    def new_start(_):
        world.procs[31]["start"] += 60

    def new_command(_):
        world.procs[31]["cmd"] += " --other"

    def gone(_):
        del world.procs[31]

    def task_reopened(_):
        set_crew(world.repo, [("a", "working", world.wt)])

    def kept_now(_):
        set_keep(world.repo, "bin/next")

    def keep_lost(_):
        set_keep(world.repo)

    def browser_joined(_):
        world.add(proc(60, 31, "chrome.exe", "chrome.exe", 0))

    clean.processes = lambda: dict((pid, dict(p)) for pid, p in world.procs.items())
    clean.listening_ports = lambda: world.ports
    clean.end_process = fake_end
    clean.own_pid = lambda: 999
    try:
        record, code = attempt()
        check("an unchanged program: its tree is ended by pid, the root first", code == 0 and ended == [31, 32] and [s["pid"] for s in record["stopped"]] == [31], (ended, record))
        with open(log, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh]
        check("the stop is one line in events.log with the task, the pids and the command",
              len(lines) == 1 and lines[0]["event"] == "clean" and lines[0]["slugs"] == ["a"] and lines[0]["evidence"]["pids"] == [31, 32]
              and "next" in lines[0]["evidence"]["command"], lines)
        for change, words in ((new_start, "start time or command line changed"), (new_command, "start time or command line changed"),
                              (gone, "ended by itself"), (task_reopened, "task a is working"), (kept_now, "keep list"),
                              (keep_lost, "no `keep` row"), (browser_joined, "the user's own browser")):
            record, code = attempt(change)
            check("skipped, nothing ended or logged: %s" % change.__name__,
                  code == 0 and ended == [] and words in record["skipped"][0]["reason"] and not os.path.exists(log), (ended, record))
        world.reset()
        set_keep(world.repo)
        refuses("without a keep row stop refuses", "no `keep` row")
        set_keep(world.repo, "port five")
        refuses("a keep row that cannot be read: stop refuses", "cannot be read")
        world.reset()
        clean.listening_ports = lambda: None
        refuses("ports that cannot be read: stop refuses", "ports cannot be read")
        clean.listening_ports = lambda: world.ports
        os.mkdir(log)
        refuses("a stop that cannot be logged is not made", "events.log")
        os.rmdir(log)
    finally:
        clean.processes, clean.listening_ports, clean.end_process, clean.own_pid = real


DUMMY = """import os, socket, subprocess, sys, time
word = "-"
if len(sys.argv) > 2:
    s = socket.socket(); s.bind(("127.0.0.1", int(sys.argv[2]))); s.listen()
    word = str(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"]).pid)
with open(sys.argv[1] + ".part", "w") as fh:
    fh.write(word)
os.replace(sys.argv[1] + ".part", sys.argv[1])
time.sleep(600)
"""


def case_real(clean, base):
    """The whole script on processes this test starts: a finished task's tree ends, an open task's and a kept one stay."""
    print("\n[real] stop on this test's own dummy processes")
    repo = os.path.join(base, "real")
    os.makedirs(os.path.join(repo, ".git"))
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        port = one.getsockname()[1]
    folders = dict((name, linked(repo, "real-fc-" + name)) for name in ("done", "open", "kept"))
    set_crew(repo, [("done", "landed", folders["done"]), ("open", "working", folders["open"]), ("kept", "landed", folders["kept"])])
    set_keep(repo, "real-fc-kept")
    dummies = {}
    try:
        for name, folder in folders.items():
            write(os.path.join(folder, "test_dummy.py"), DUMMY)
            args = [sys.executable, os.path.join(folder, "test_dummy.py"), os.path.join(folder, "ready")]
            dummies[name] = subprocess.Popen(args + ([str(port)] if name == "done" else []))
        limit = time.time() + 60
        while time.time() < limit and not all(os.path.exists(os.path.join(f, "ready")) for f in folders.values()):
            time.sleep(0.1)
        with open(os.path.join(folders["done"], "ready")) as fh:
            child = int(fh.read())
        item = clean.processes()[dummies["open"].pid]
        check("a pid whose start time differs is left running",
              clean.end_process(dict(item, start=item["start"] - 60)) == "changed" and dummies["open"].poll() is None)

        out = subprocess.run([sys.executable, CLEAN, "list", "--repo", repo], capture_output=True, text=True)
        data = json.loads(out.stdout)
        shown = dict((e["pid"], e) for e in data["programs"])
        done = shown.get(dummies["done"].pid, {})
        check("list: the finished task's dummy qualifies, with its task, port, two or more processes and a size",
              done.get("stop") is True and done["tasks"][0]["task"] == "done" and done["ports"] == [port] and done["processes"] >= 2 and done["mb"] > 0, done)
        check("list: free memory, processor load and the biggest users are there",
              bool(data["free_gb"]) and data["processor_percent"] is not None and len(data["biggest"]) > 3, data["biggest"])
        check("list changed nothing", all(d.poll() is None for d in dummies.values()) and not os.path.exists(os.path.join(repo, ".firstclaude", "events.log")))
        would = [e["pid"] for e in data["programs"] if e["stop"]]
        check("list: of the whole machine only this test's dummy would be stopped", would == [dummies["done"].pid], would)
        if would != [dummies["done"].pid]:
            return  # never run the real stop on anything else

        out = subprocess.run([sys.executable, CLEAN, "stop", "--repo", repo], capture_output=True, text=True)
        data = json.loads(out.stdout)
        check("stop: exit 0, exactly the finished task's dummy", out.returncode == 0 and [s["pid"] for s in data["stopped"]] == [dummies["done"].pid], data)
        try:
            dummies["done"].wait(10)
        except subprocess.TimeoutExpired:
            pass
        check("its process and its child are gone", dummies["done"].poll() is not None and not clean.fc_watch.pid_alive(child))
        check("the open task's and the kept dummy still run", dummies["open"].poll() is None and dummies["kept"].poll() is None)
    finally:
        for one in dummies.values():
            if one.poll() is None:
                one.kill()
            one.wait()


def git(cwd, *args):
    out = subprocess.run(["git", "-C", cwd, "-c", "user.name=fc-test", "-c", "user.email=fc-test@example.invalid"] + list(args), capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(args), out.stderr))
    return out.stdout.strip()


def case_worktrees(clean, base):
    print("\n[worktrees] only suggestions, never a delete")
    root = os.path.join(base, "trees")
    origin, repo = os.path.join(root, "origin.git"), os.path.join(root, "w")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    write(os.path.join(repo, ".gitignore"), ".firstclaude/\n.env.local\n.vercel\nnode_modules\n")
    write(os.path.join(repo, "a.txt"), "one\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "first")
    git(root, "clone", "-q", "--bare", repo, origin)
    git(repo, "remote", "add", "origin", origin)
    git(repo, "fetch", "-q", "origin")
    names = ("done", "dirty", "ahead", "open", "env")
    paths = dict((n, os.path.join(root, "w-fc-" + n)) for n in names)
    for name, path in paths.items():
        git(repo, "worktree", "add", "-q", path, "-b", "fc/" + name)
    write(os.path.join(paths["dirty"], "new.txt"), "x")
    write(os.path.join(paths["ahead"], "a.txt"), "two\n")
    git(paths["ahead"], "commit", "-q", "-am", "not pushed")
    write(os.path.join(repo, ".env.local"), "A=1")
    write(os.path.join(paths["done"], ".env.local"), "A=1")
    write(os.path.join(paths["env"], ".env.local"), "A=2")
    write(os.path.join(paths["env"], ".vercel", "project.json"), "{}")
    write(os.path.join(paths["env"], "node_modules", "x.js"), "x")
    set_crew(repo, [(n, "working" if n == "open" else "landed", paths[n]) for n in names])
    set_keep(repo, "none")
    record, code = clean.old_worktrees(repo)
    good = dict((os.path.basename(e["worktree"]), e) for e in record["suggested"])
    left = dict((os.path.basename(e["worktree"]), e["reason"]) for e in record["left"])
    check("suggested: only the two that are clean and on origin", code == 0 and sorted(good) == ["w-fc-done", "w-fc-env"], record)
    look = dict((name, e["ignored_files_to_look_at"]) for name, e in good.items())
    check("an ignored file equal to the main checkout's is no loss", look.get("w-fc-done") == [], look)
    check("a differing .env.local and a .vercel the main checkout lacks are named, node_modules is not",
          sorted((f["path"], f["main"]) for f in look.get("w-fc-env", [])) == [(".env.local", "different"), (".vercel/project.json", "missing")], look)
    check("their contents are not printed", "A=2" not in json.dumps(record))
    check("left, with the reason: uncommitted files, commits not on origin, an open task",
          "uncommitted" in left.get("w-fc-dirty", "") and "not on" in left.get("w-fc-ahead", "") and left.get("w-fc-open") == "task open is working", left)
    check("every worktree is still there", all(os.path.isdir(p) for p in paths.values()))


def main():
    base = tempfile.mkdtemp(prefix="fcclean-")
    os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(base, "config")
    started = time.time()
    try:
        import fc_clean  # type: ignore[import-not-found]

        for case in (case_qualifies, case_sessions, case_tasks, case_never_programs, case_never_keep, case_never_foreign, case_never_unassigned, case_stop_rereads, case_macos_paths):
            case(World(fc_clean, os.path.join(base, case.__name__)))
        case_skill_text()
        case_kinds(fc_clean)
        case_worktrees(fc_clean, base)
        if "--no-real" not in sys.argv:
            case_real(fc_clean, base)
    finally:
        def writable(func, path, _):
            try:
                os.chmod(path, stat.S_IWRITE)
                func(path)
            except OSError:
                pass

        shutil.rmtree(base, onerror=writable)
    print("\n%d failed, %.0f s" % (len(FAILED), time.time() - started))
    for label in FAILED:
        print("FAILED: " + label)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
