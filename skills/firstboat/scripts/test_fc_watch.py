#!/usr/bin/env python3
"""test_fc_watch.py - checks every fc_watch.py event on a throwaway git repo.

Run: python test_fc_watch.py
Offline, no model call, no Claude session. Builds a temporary repo with one
worktree per task and a crew.md, runs the watcher with tiny intervals, prints
what it checked and exits non-zero on the first failure count.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WATCH = os.path.join(HERE, "fc_watch.py")
WAIT = os.path.join(HERE, "fc_wait.py")
FAILS = []
ROOTS = [tempfile.mkdtemp(prefix="fcwatch-home-")]
os.environ["FIRSTBOAT_HOME"] = ROOTS[0]    # never the user's own config/: its files switch the timers on


def check(label, ok, detail=""):
    print("%s  %s%s" % ("ok  " if ok else "FAIL", label, ("  [" + str(detail) + "]") if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def git(cwd, *args):
    cmd = ["git", "-C", cwd, "-c", "user.name=fc-test", "-c", "user.email=fc-test@example.invalid"]
    out = subprocess.run(cmd + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if out.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), out.stderr.decode("utf-8", "replace")))
    return out.stdout.decode("utf-8", "replace").strip()


def make_repo(tasks):
    """tasks: list of (slug, kind, state, with_worktree). Returns the repo path."""
    root = tempfile.mkdtemp(prefix="fcwatch-")
    ROOTS.append(root)
    repo = os.path.join(root, "proj")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    with open(os.path.join(repo, "a.txt"), "w") as fh:
        fh.write("one\n")
    with open(os.path.join(repo, ".gitignore"), "w") as fh:
        fh.write(".firstclaude/\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "first")
    os.makedirs(os.path.join(repo, ".firstclaude", "reports"))
    os.makedirs(os.path.join(repo, ".firstclaude", "pids"))
    for slug, kind, state, with_wt in tasks:
        if with_wt:
            git(repo, "worktree", "add", "-q", "../proj-fc-" + slug, "-b", "fc/" + slug)
    write_crew(repo, tasks)
    return repo


def write_crew(repo, tasks, crewmate="one"):
    lines = [
        "# Crew",
        "",
        "First mate: mate [r0]",
        "",
        "| Crewmate | Ref | Chosen |",
        "|---|---|---|",
        "| one | r1 | 2026-01-01 10:00 |",
        "",
        "# Tasks",
        "",
        "| Task | Kind | Crewmate | Worktree | Branch | State | Time |",
        "|---|---|---|---|---|---|---|",
    ]
    for slug, kind, state, with_wt in tasks:
        wt = "../proj-fc-" + slug if with_wt else ""
        br = "fc/" + slug if with_wt else ""
        lines.append("| %s | %s | %s | %s | %s | %s | 2026-01-01 10:00 |" % (slug, kind, crewmate, wt, br, state))
    with open(os.path.join(repo, ".firstclaude", "crew.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def wt(repo, slug):
    return os.path.normpath(os.path.join(repo, "..", "proj-fc-" + slug))


def commit_in(repo, slug, text):
    path = wt(repo, slug)
    with open(os.path.join(path, "a.txt"), "a") as fh:
        fh.write(text + "\n")
    git(path, "commit", "-q", "-am", text)
    return git(path, "rev-parse", "HEAD")


def start(repo, *extra, env=None):
    # --low-memory 0: the machine's own memory must not wake a test; case_low_memory sets both.
    cmd = [sys.executable, WATCH, "--repo", repo, "--interval", "0.2", "--low-memory", "0"] + list(extra)
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)


# A busy Windows laptop needs 1.5 to 2 s per simulated round (git starts), so a call gets
# plenty; one that tests the waiting itself, on the real clock, has its own shorter limit.
CALL_LIMIT = 180
WAIT_LIMIT = 60


def finish(proc, timeout=CALL_LIMIT):
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
        return -999, {"event": "TEST-TIMEOUT"}, out.decode("utf-8", "replace")
    text = out.decode("utf-8", "replace").strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    try:
        data = json.loads(lines[-1]) if lines else {}
    except ValueError:
        data = {"event": "NOT-JSON", "raw": text, "stderr": err.decode("utf-8", "replace")}
    data["_lines"] = len(lines)
    return proc.returncode, data, text


def run(repo, *extra, clock=None):
    """One watcher run on the fake clock (--test-clock): nothing changes while it runs,
    so its limits pass in clock time without real waiting. Default clock: now."""
    if "--once" in extra:
        return finish(start(repo, *extra))
    now = time.time() if clock is None else clock
    return finish(start(repo, "--interval", "15", "--test-clock", repr(now), *extra))


def pr_runner(repo, gh):
    """Runs on the fake clock, 10 minutes apart; "quiet" ones take three samples, each a gh call with --pr-interval 0."""
    clock = [time.time()]

    def go(*extra, gh=gh):
        clock[0] += 600
        return run(repo, "--interval", "0.6", *(extra + gh), clock=clock[0])
    return go


def wait_for(path, seconds=WAIT_LIMIT):
    end = time.time() + seconds
    while time.time() < end:
        if os.path.isfile(path):
            return True
        time.sleep(0.05)
    return False


def log_events(repo):
    path = os.path.join(repo, ".firstclaude", "events.log")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(ln) for ln in fh if ln.strip()]


def fc(repo, *parts):
    return os.path.join(repo, ".firstclaude", *parts)


def dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


# ------------------------------------------------------------------ cases


def case_once():
    print("\n[once] --once prints the sample and writes nothing")
    repo = make_repo([("alpha", "ship", "working", True), ("done", "ship", "landed", True)])
    code, data, _ = run(repo, "--once")
    check("exit 0", code == 0, code)
    check("event is sample with exactly the one open task", data.get("event") == "sample" and [t["slug"] for t in data.get("tasks", [])] == ["alpha"], data)
    task = (data.get("tasks") or [{}])[0]
    head = git(wt(repo, "alpha"), "rev-parse", "HEAD")
    check("sample carries the worktree HEAD and the branch tip", task.get("head") == head and task.get("branch_tip") == head, task)
    check("sample carries status digest, mtime, report=False, pid=None", bool(task.get("status_digest")) and task.get("newest_mtime", 0) > 0 and task.get("report") is False and task.get("pid") is None, task)
    check("no state, lock or log file written", not os.path.exists(fc(repo, "watch-state.json")) and not os.path.exists(fc(repo, "watch.lock")) and not os.path.exists(fc(repo, "events.log")))


def case_no_tasks_and_errors():
    print("\n[no-tasks] nothing in sent/working; missing crew.md")
    repo = make_repo([("done", "ship", "landed", True), ("old", "scout", "reported", False)])
    code, data, _ = run(repo)
    check("exit 14, event no-tasks", code == 14 and data.get("event") == "no-tasks", (code, data))
    check("no-tasks is in events.log with a time", [e["event"] for e in log_events(repo)] == ["no-tasks"] and "time" in log_events(repo)[0])
    check("lock removed on exit", not os.path.exists(fc(repo, "watch.lock")))
    os.remove(fc(repo, "crew.md"))
    code, data, _ = run(repo)
    check("missing crew.md: exit 4, event error", code == 4 and data.get("event") == "error", (code, data))


def queue_rows(repo):
    sys.path.insert(0, HERE)
    import fb_wake
    return fb_wake.read_rows(fc(repo, ""))


def case_report_commit_and_restart():
    print("\n[report] a commit lands on the task branch; restart does not re-fire")
    repo = make_repo([("alpha", "ship", "working", True)])
    old = git(wt(repo, "alpha"), "rev-parse", "HEAD")
    proc = start(repo)
    check("watcher wrote its lock", wait_for(fc(repo, "watch.lock")))
    wait_for(fc(repo, "watch-state.json"))
    check("watcher still asleep before the commit", proc.poll() is None)
    new = commit_in(repo, "alpha", "two")
    code, data, _ = finish(proc, WAIT_LIMIT)
    check("exit 10, event report, one JSON line", code == 10 and data.get("event") == "report" and data.get("_lines") == 1, (code, data))
    ev = data.get("evidence", {}).get("alpha", {})
    check("slug and old/new commit are the evidence", data.get("slugs") == ["alpha"] and ev.get("old_commit") == old and ev.get("new_commit") == new, data)
    check("events.log has one report line", [e["event"] for e in log_events(repo)] == ["report"])
    queued = queue_rows(repo)
    check("the wake queue holds that one report as a row, still unacknowledged", [(r["kind"], r["key"]) for r in queued] == [("report", "alpha")], queued)
    code, data, _ = run(repo, "--max-minutes", "0.02")
    check("restart: same commit not re-fired, ends in timeout (15)", code == 15 and data.get("event") == "timeout", (code, data))
    newer = commit_in(repo, "alpha", "three")
    code, data, _ = run(repo, "--max-minutes", "0.5")
    ev = data.get("evidence", {}).get("alpha", {})
    check("restart: a commit made while no watcher ran fires report, old = last reported", code == 10 and ev.get("old_commit") == new and ev.get("new_commit") == newer, (code, data))
    check("events.log order: report, timeout, report", [e["event"] for e in log_events(repo)] == ["report", "timeout", "report"])


def leave_note(repo, text, *extra):
    done = subprocess.run([sys.executable, os.path.join(HERE, "fb_inbox.py"), "note", "--repo", repo, "--source", "one"] + list(extra) + [text],
                          stdout=subprocess.PIPE, check=True)
    return json.loads(done.stdout.decode("utf-8"))["id"]


def case_note():
    print("\n[note] a note in the mailbox wakes the captain, once, through its one queue row")
    sys.path.insert(0, HERE)
    import fb_wake
    repo = make_repo([("alpha", "ship", "working", True)])
    proc = start(repo)
    wait_for(fc(repo, "watch-state.json"))
    check("asleep before the note", proc.poll() is None)
    ident = leave_note(repo, "which port may I use?")
    code, data, _ = finish(proc, WAIT_LIMIT)
    row = (data.get("evidence", {}).get("rows") or [{}])[0]
    check("exit 20, event note, the row names the note and its text", code == 20 and data.get("event") == "note" and data.get("slugs") == []
          and row.get("key") == ident and "which port" in row.get("payload", ""), (code, data))
    check("the event adds no second row", [(r["kind"], r["key"]) for r in queue_rows(repo)] == [("note", ident)], queue_rows(repo))
    code, data, _ = run(repo, "--max-minutes", "0.5")
    check("the same note does not wake again, read or not", code == 15, (code, data))
    code, data, _ = run(repo, "--max-minutes", "0.5", "--takeover")
    check("--takeover, nobody heard the last one: it wakes again", code == 20, (code, data))
    fb_wake.drain(fc(repo), "captain")
    code, data, _ = run(repo, "--max-minutes", "0.5", "--takeover")
    check("--takeover gives back a row that was shown and not acknowledged", code == 20, (code, data))
    fb_wake.drain(fc(repo), "captain")
    second = leave_note(repo, "started")
    code, data, _ = run(repo, "--max-minutes", "0.5")
    check("the next note wakes, with that note only", code == 20 and [r["key"] for r in data["evidence"]["rows"]] == [second], (code, data))

    quiet = make_repo([("alpha", "ship", "landed", False)])
    check("no open task and no note: no-tasks", run(quiet)[0] == 14)
    leave_note(quiet, "hello")
    check("no open task but a note: note", run(quiet)[0] == 20)
    check("told: no-tasks again", run(quiet)[0] == 14)
    proc = start(quiet, "--mailbox")
    wait_for(fc(quiet, "watch.lock"))
    time.sleep(0.6)
    check("--mailbox waits with no open task", proc.poll() is None)
    leave_note(quiet, "I am one, here")
    check("and ends with the note", finish(proc, WAIT_LIMIT)[0] == 20)
    commit_in(repo, "alpha", "two")
    leave_note(repo, "report is in")
    code, data, _ = run(repo, "--max-minutes", "0.5")
    check("a note and a report in one sample: both are told, the note first", code == 20 and [o["event"] for o in data.get("other", [])] == ["report"], (code, data))


def case_home():
    print("\n[home] --home waits on the queue of a home and on nothing else")
    home = tempfile.mkdtemp(prefix="fcwatch-")
    ROOTS.append(home)
    command = [sys.executable, WATCH, "--home", home, "--interval", "0.2"]

    def begin(*extra):
        return subprocess.Popen(command + list(extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    first = begin()
    check("it takes home-watch.lock, not the lock of a repo watcher", wait_for(fc(home, "home-watch.lock")) and not os.path.exists(fc(home, "watch.lock")))
    check("a second one is refused with 3", finish(begin(), WAIT_LIMIT)[0] == 3)
    sys.path.insert(0, HERE)
    import fc_home
    check("a ring arrives", fc_home.ring(home, "ios", "done: shipped"))
    code, data, _ = finish(first, WAIT_LIMIT)
    check("exit 20 with the ring's row", code == 20 and [(r["kind"], r["key"]) for r in data["evidence"]["rows"]] == [("signal", "ios")], (code, data))
    check("and the lock is gone", not os.path.exists(fc(home, "home-watch.lock")))
    check("nothing new: timeout", finish(begin("--max-minutes", "0.01"), WAIT_LIMIT)[0] == 15)


def case_report_before_first_watch():
    print("\n[report] commit already on the branch before any watcher saw the task")
    repo = make_repo([("beta", "ship", "working", True)])
    base = git(repo, "rev-parse", "HEAD")
    new = commit_in(repo, "beta", "early")
    code, data, _ = run(repo, "--max-minutes", "0.5")
    ev = data.get("evidence", {}).get("beta", {})
    check("exit 10 at the first sample, old = branch point", code == 10 and ev.get("old_commit") == base and ev.get("new_commit") == new, (code, data))


def case_late_task_base():
    print("\n[report] a task added while its worktree already existed: the baseline is the task's own branch base")
    repo = make_repo([])
    git(repo, "checkout", "-q", "-b", "upstream-sim")
    with open(os.path.join(repo, "a.txt"), "a") as fh:
        fh.write("pushed by someone else\n")
    git(repo, "commit", "-q", "-am", "on origin only")
    upstream = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", upstream)
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "-q", "-D", "upstream-sim")
    behind = git(repo, "rev-parse", "HEAD")
    git(repo, "worktree", "add", "-q", "../proj-fc-late", "-b", "fc/late", "refs/remotes/origin/main")
    write_crew(repo, [("late", "ship", "working", True)])
    code, data, _ = run(repo, "--max-minutes", "0.5")
    check("the main checkout is behind origin, the worktree untouched on origin's tip: no report, timeout (15)",
          code == 15 and data.get("event") == "timeout", (code, data, "main checkout HEAD %s, branch %s" % (behind[:7], upstream[:7])))
    check("events.log holds no report line", "report" not in [e["event"] for e in log_events(repo)], log_events(repo))
    new = commit_in(repo, "late", "work")
    code, data, _ = run(repo, "--max-minutes", "0.5")
    ev = data.get("evidence", {}).get("late", {})
    check("the crewmate's first commit fires report, old = the branch base, not the main checkout's HEAD",
          code == 10 and ev.get("old_commit") == upstream and ev.get("new_commit") == new, (code, data))

    repo = make_repo([("old", "ship", "working", True)])
    hour_ago = int(time.time() - 3600)
    commit_env = dict(os.environ, GIT_COMMITTER_DATE="@%d +0000" % hour_ago, GIT_AUTHOR_DATE="@%d +0000" % hour_ago)
    subprocess.run(["git", "-C", wt(repo, "old"), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "before the task was sent"], env=commit_env, check=True)
    set_row_time(repo, "old", time.strftime("%Y-%m-%d %H:%M"))
    code, data, _ = run(repo, "--max-minutes", "0.5")
    check("a commit older than the row's Since is old news: no report, timeout (15)", code == 15, (code, data))


def touch_in(repo, slug, name="work.txt"):
    with open(os.path.join(wt(repo, slug), name), "a") as fh:
        fh.write("x\n")


def put_session(cfg, name, session_id, entries):
    """A Claude Code session record and its transcript, as the watcher reads them for the log digest."""
    os.makedirs(os.path.join(cfg, "sessions"), exist_ok=True)
    with open(os.path.join(cfg, "sessions", "4242.json"), "w", encoding="utf-8") as fh:
        json.dump({"pid": 4242, "sessionId": session_id, "cwd": "C:/x", "name": name}, fh)
    folder = os.path.join(cfg, "projects", "C--x")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, session_id + ".jsonl"), "w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")


def case_long_running():
    print("\n[long-running] a working task busy for N minutes with no commit wakes firstboat (fake clock)")
    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("long")
    put_session(cfg, "one", "sid-1", [
        {"type": "user", "message": {"role": "user", "content": "go"}},
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "The pixel diff is still 1 of 255 off; trying another tolerance."},
            {"type": "tool_use", "name": "Bash", "input": {"command": "npm test", "description": "Run the pixel test"}}]}},
    ])
    t0 = time.time()
    code, data, _ = run_env(repo, env, t0, "--max-minutes", "5", "--interval", "150")
    check("first sample: timeout (15), nothing to say yet", code == 15, (code, data))
    touch_in(repo, "alpha")
    code, data, _ = run_env(repo, env, t0 + 8 * 60, "--max-minutes", "5", "--interval", "150")
    check("busy 8 minutes without a commit: timeout (15)", code == 15, (code, data))
    touch_in(repo, "alpha")
    code, data, _ = run_env(repo, env, t0 + 16 * 60, "--max-minutes", "10", "--interval", "60")
    ev = data.get("evidence", {}).get("alpha", {})
    check("files changing, no commit for 20 minutes: exit 18, event long-running",
          code == 18 and data.get("event") == "long-running", (code, data))
    check("evidence: minutes_without_commit >= 20, repeat 1",
          ev.get("minutes_without_commit", 0) >= 20 and ev.get("repeat") == 1, ev)
    check("evidence lists the changed files", "work.txt" in [f.get("path") for f in ev.get("files", [])], ev)
    check("evidence carries the crewmate's newest log lines",
          any("1 of 255" in line for line in ev.get("log", [])) and any("Run the pixel test" in line for line in ev.get("log", [])), ev)
    check("events.log has the long-running line", "long-running" in [e["event"] for e in log_events(repo)], log_events(repo))
    touch_in(repo, "alpha")
    code, data, _ = run_env(repo, env, t0 + 22 * 60, "--max-minutes", "5", "--interval", "150")
    check("just announced: no repeat within the next N minutes (timeout)", code == 15, (code, data))
    touch_in(repo, "alpha")
    code, data, _ = run_env(repo, env, t0 + 36 * 60, "--max-minutes", "10", "--interval", "60")
    ev = data.get("evidence", {}).get("alpha", {})
    check("still busy, still no commit N minutes later: long-running again, repeat 2",
          code == 18 and ev.get("repeat") == 2, (code, data))
    commit_in(repo, "alpha", "progress")
    code, data, _ = run_env(repo, env, t0 + 47 * 60, "--max-minutes", "5", "--interval", "60")
    check("a commit: report (10)", code == 10, (code, data))
    touch_in(repo, "alpha")
    code, data, _ = run_env(repo, env, t0 + 55 * 60, "--max-minutes", "5", "--interval", "150")
    check("busy again after the commit, under N minutes: timeout (15)", code == 15, (code, data))

    repo = make_repo([("quiet", "ship", "working", True)])
    t0 = time.time()
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "40", clock=t0)
    check("a task that changes nothing is stalled (11), never long-running", code == 11, (code, data))

    repo = make_repo([("short", "ship", "working", True)])
    write_config(repo, ("long-running", "5"))
    t0 = time.time()
    run(repo, "--interval", "60", "--max-minutes", "2", clock=t0)
    touch_in(repo, "short")
    code, data, _ = run(repo, "--interval", "60", "--max-minutes", "5", clock=t0 + 3 * 60)
    check("config.md long-running 5: fires after 5 minutes", code == 18, (code, data))

    repo = make_repo([("held", "ship", "working", True)])
    t0 = time.time()
    run(repo, "--interval", "60", "--max-minutes", "2", "--long-running", "5", clock=t0)
    write_wait(repo, "held", t0 + 2 * 60, t0 + 40 * 60)
    touch_in(repo, "held")
    code, data, _ = run(repo, "--interval", "150", "--max-minutes", "10", "--long-running", "5", clock=t0 + 3 * 60)
    check("a declared wait holds long-running off (timeout)", code == 15, (code, data))


def case_slow_task():
    print("\n[slow task] stalled, long-running and timeout say what a slow task is judged by, and the skill says what to do (2026-12-15)")
    here = os.path.dirname(HERE)
    skill, watch, talk = (open(os.path.join(here, name), encoding="utf-8").read() for name in ("laptop.md", "laptop-watch.md", "laptop-talk.md"))
    step6 = skill.split("## Step 6", 1)[-1].split("## Step 7", 1)[0]
    rule = watch.split("## A slow task", 1)[-1].split("\n## ", 1)[0] if "## A slow task" in watch else ""
    check("SKILL.md step 6: a slow task is firstboat's to make faster, unasked, and a restart is not an answer",
          "is yours to make faster, unasked; restarting the watcher is not an answer" in step6, step6[:200])
    check("SKILL.md step 6: the History line and the one line to the user",
          "`slow: <cause>; changed: <what>`" in step6 and "tell the user in one line what was slow and what changed" in step6)
    check("SKILL.md step 6 and watch.md: never a dropped check or limit for speed",
          "Never drop a check, or a limit the user or the machine sets, to gain speed." in step6
          and "Never drop a check, or a limit the user or the machine sets, to gain speed." in rule)
    for cause in ("a queue for one browser or server", "a limit you set that no longer holds: measure it", "a rebuild per look",
                  "a loop on one detail", "more rounds than the ask needs", "a wait on you or the user"):
        check("watch.md A slow task names the bottleneck: %s" % cause, cause in rule, rule[:200])
    check("watch.md A slow task: what firstboat removes itself",
          "lift the limit after measuring, settle the detail, ask for an interim result, hand an independent piece to an idle crewmate" in rule)
    check("watch.md: the stalled, long-running and timeout rows all point to A slow task",
          all('"A slow task" below' in row for row in watch.splitlines() if row.startswith(("| `stalled`", "| `long-running`", "| `timeout`")))
          and len([row for row in watch.splitlines() if row.startswith(("| `stalled`", "| `long-running`", "| `timeout`"))]) == 3)
    check("talk.md: the line about a slow task made faster is news, not a nothing-changed message",
          'is news, never a "nothing changed" message' in talk and "A slow task" in talk)
    sys.path.insert(0, HERE)
    import fc_watch  # type: ignore[import-not-found]

    check("the watcher's check hint names the section, and the section exists", 'watch.md "A slow task"' in fc_watch.SLOW_CHECK and bool(rule))

    def dispatched(repo, slug, when, expected=None):
        with open(fc(repo, "crew.md"), "a", encoding="utf-8") as fh:
            fh.write("\n# History\n\n## other\n- 2020-01-01 10:00 sent to one\n\n## %s\n- %s sent to one%s\n- %s sent -> working\n"
                     % (slug, time.strftime("%Y-%m-%d %H:%M", time.localtime(when)), "; expected %d min" % expected if expected else "",
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(when + 60))))
        if expected:
            os.makedirs(fc(repo, "briefs"), exist_ok=True)
            with open(fc(repo, "briefs", slug + ".md"), "w", encoding="utf-8") as fh:
                fh.write("# %s\n\nKind: ship\nBrief: x\nExpected minutes: %d\n\n## The ask\nExpected minutes: 999\n" % (slug, expected))

    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("slow")
    put_session(cfg, "one", "sid-2", [{"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "text", "text": "Waiting for the one browser slot; two agents are ahead of me."}]}}])
    t0 = time.time()
    dispatched(repo, "alpha", t0 - 50 * 60, expected=30)
    code, data, _ = run_env(repo, env, t0, "--max-minutes", "2", "--interval", "60", "--long-running", "5")
    ev = data.get("evidence", {})
    check("timeout: names the task past the time said at dispatch, with the check hint",
          code == 15 and ev.get("past_expected") == ["alpha"] and ev.get("check") == fc_watch.SLOW_CHECK, (code, data))
    touch_in(repo, "alpha")
    code, data, _ = run_env(repo, env, t0 + 3 * 60, "--max-minutes", "5", "--interval", "60", "--long-running", "5")
    ev = data.get("evidence", {}).get("alpha", {})
    check("long-running: carries the check hint", code == 18 and ev.get("check") == fc_watch.SLOW_CHECK, (code, data))
    check("long-running: minutes since the dispatch, from the task's first History line", 50 <= ev.get("minutes_since_dispatch", 0) <= 62, ev)
    check("long-running: the time said at dispatch, from the brief's header only, and past it",
          ev.get("expected_minutes") == 30 and ev.get("past_expected") is True, ev)

    repo = make_repo([("beta", "ship", "working", True)])
    t0 = time.time()
    dispatched(repo, "beta", t0 - 10 * 60)
    # The clock starts 20 minutes on: every sign of life is older than the stall limit, so the first sample fires.
    code, data, _ = run_env(repo, env, t0 + 20 * 60, "--interval", "300", "--long-running", "0")
    ev = data.get("evidence", {}).get("beta", {})
    check("stalled: carries the check hint and the crewmate's newest log lines",
          code == 11 and ev.get("check") == fc_watch.SLOW_CHECK and any("one browser slot" in line for line in ev.get("log", [])), (code, data))
    check("stalled: minutes since the dispatch; no expected time said, so none claimed",
          25 <= ev.get("minutes_since_dispatch", 0) <= 40 and "expected_minutes" not in ev and "past_expected" not in ev, ev)

    repo = make_repo([("gamma", "ship", "working", True)])
    t0 = time.time()
    dispatched(repo, "gamma", t0 - 10 * 60, expected=240)
    code, data, _ = run_env(repo, env, t0, "--max-minutes", "2", "--interval", "60", "--long-running", "0")
    check("timeout: a task inside its expected time is not named", code == 15 and "past_expected" not in data.get("evidence", {}) and "check" not in data.get("evidence", {}), (code, data))


def case_low_memory():
    print("\n[low-memory] one wake-up per drop of the free memory, with a threshold from config.md (made-up memory)")
    sys.path.insert(0, HERE)
    import fc_watch  # type: ignore[import-not-found]

    repo = make_repo([("alpha", "ship", "working", True)])
    t0 = time.time()
    step = [0]

    def at(free, *extra):
        """The next minute of the clock with this much memory free, by the threshold of config.md or its default."""
        step[0] += 1
        cmd = [sys.executable, WATCH, "--repo", repo, "--interval", "60", "--max-minutes", "1", "--test-clock", repr(t0 + step[0] * 60), "--test-free-gb", str(free)]
        return finish(subprocess.Popen(cmd + list(extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE))

    code, data, _ = at(4.0)
    check("4.0 GB free, default threshold 4: timeout (15)", code == 15, (code, data))
    code, data, _ = at(3.9)
    check("3.9 GB free: exit 19, event low-memory, no slugs, free and threshold in the evidence",
          code == 19 and data.get("event") == "low-memory" and data.get("slugs") == [] and data["evidence"].get("free_gb") == 3.9 and data["evidence"].get("threshold_gb") == 4.0, (code, data))
    check("its check hint names the command and the step", "fc_clean.py list" in data.get("evidence", {}).get("check", "") and "SKILL.md step 6.10" in data["evidence"]["check"], data)
    check("events.log has the line", [e["event"] for e in log_events(repo)].count("low-memory") == 1, log_events(repo))
    code, data, _ = at(2.0)
    check("still low after a restart, even lower: not again (15)", code == 15, (code, data))
    at(4.5)
    code, data, _ = at(3.9)
    check("up to 4.5 and down again: the same drop, not again (15)", code == 15, (code, data))
    at(5.0)
    code, data, _ = at(3.9)
    check("recovered to 5.0, then low: a new drop fires (19)", code == 19, (code, data))
    write_config(repo, ("low-memory", "8"))
    at(9.0)
    code, data, _ = at(7.5)
    check("config.md low-memory 8: 7.5 GB fires", code == 19 and data["evidence"].get("threshold_gb") == 8.0, (code, data))
    write_config(repo, ("low-memory", "0"))
    at(9.0)
    code, data, _ = at(0.5)
    check("config.md low-memory 0: switched off (15)", code == 15, (code, data))
    write_config(repo, ("low-memory", "lots"))
    check("a value that is no number: the default 4", fc_watch.low_memory_gb(fc(repo)) == 4.0)
    commit_in(repo, "alpha", "work")
    at(9.0)
    commit_in(repo, "alpha", "more")
    code, data, _ = at(1.0)
    check("a report in the same sample comes first, low-memory under other",
          code == 10 and [(o["event"], o["slugs"]) for o in data.get("other", [])] == [("low-memory", [])], (code, data))
    check("memory that cannot be read never fires", fc_watch.low_memory({}, None, 4.0) is None)
    check("a damaged memory entry counts as not low", fc_watch.low_memory({"_memory": "x"}, 1.0, 4.0) is not None)
    free, total = fc_watch.free_memory_gb()
    check("the real reading: free is more than 0 and less than the total (Windows and Linux)", sys.platform == "darwin" or 0 < (free or 0) < (total or 0), (free, total))
    with open(os.path.join(os.path.dirname(HERE), "laptop-watch.md"), encoding="utf-8") as fh:
        rows = [line for line in fh.read().splitlines() if line.startswith("| `low-memory` |")]
    check("watch.md's event table has the row, pointing to SKILL.md step 6.10", len(rows) == 1 and "step 6.10" in rows[0] and "Once per drop" in rows[0], rows)


def case_report_file():
    print("\n[report] a scout without a worktree writes its report file")
    repo = make_repo([("gamma", "scout", "working", False)])
    proc = start(repo, "--stall", "0.01")
    wait_for(fc(repo, "watch-state.json"))
    time.sleep(1.2)
    check("no worktree: never stalled, still asleep", proc.poll() is None)
    with open(fc(repo, "reports", "gamma.md"), "w") as fh:
        fh.write("# gamma\n")
    code, data, _ = finish(proc, WAIT_LIMIT)
    ev = data.get("evidence", {}).get("gamma", {})
    check("exit 10, evidence names the report file", code == 10 and ev.get("report_file") == ".firstclaude/reports/gamma.md", (code, data))
    code, data, _ = run(repo, "--max-minutes", "0.02", "--stall", "0.01")
    check("restart: report file not re-fired, no stall after a report", code == 15, (code, data))


def case_sheet():
    print("\n[report] the sheet the brief names is in the report the moment it is written (2026-12-10)")
    repo = make_repo([("delta", "ship", "working", True)])
    shots = os.path.join(os.path.dirname(repo), "my shots")
    os.makedirs(shots)
    owner = os.path.join(shots, "Screenshot input.png")
    sheet = os.path.join(shots, "delta-before-after.png")
    for path in (owner, sheet):
        with open(path, "wb") as fh:
            fh.write(b"png")
    os.utime(owner, (1700000000, 1700000000))
    os.makedirs(fc(repo, "briefs"))
    with open(fc(repo, "briefs", "delta.md"), "w", encoding="utf-8") as fh:
        fh.write("1. Open the owner's screenshot first: %s.\n2. Sheet into %s. Then run it.\n" % (owner.replace("\\", "/"), sheet))
    now = time.time()
    os.utime(sheet, (now - 60, now - 60))
    new = commit_in(repo, "delta", "fix")
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=now)
    ev = data.get("evidence", {}).get("delta", {})
    sheets = ev.get("sheets") or []
    check("the commit's report names the sheet written after the row, with its time", code == 10 and ev.get("new_commit") == new and [s.get("path") for s in sheets] == [sheet] and sheets[0].get("mtime") == time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 60)), (code, data))
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=now)
    check("restart: the same sheet does not fire again", code == 15, (code, data))
    os.utime(sheet, (now - 30, now - 30))
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=now)
    ev = data.get("evidence", {}).get("delta", {})
    check("a rewritten sheet alone fires report, without a commit", code == 10 and "new_commit" not in ev and [s.get("path") for s in ev.get("sheets") or []] == [sheet], (code, data))


def case_sheet_quoted():
    print("\n[report] a brief like neetcode-top's: a route before the sheet path, the owner's screenshot in a later section (2026-12-10)")
    repo = make_repo([("eps", "ship", "working", True)])
    shots = os.path.join(os.path.dirname(repo), "my shots")
    os.makedirs(shots)
    owner = os.path.join(shots, "Screenshot 2026-01-01 110847.png")
    sheet = os.path.join(shots, "eps-before-after.png")
    for path in (owner, sheet):
        with open(path, "wb") as fh:
            fh.write(b"png")
    shot_time = time.mktime(time.strptime("2026-01-01 11:08:48", "%Y-%m-%d %H:%M:%S"))
    os.utime(owner, (shot_time, shot_time))
    now = time.time()
    os.utime(sheet, (now - 60, now - 60))
    slashed = sheet.replace("\\", "/")
    quoted = owner.replace("\\", "/")
    os.makedirs(fc(repo, "briefs"))
    with open(fc(repo, "briefs", "eps.md"), "w", encoding="utf-8") as fh:
        fh.write(
            "# eps\n\n## Steps\n"
            "4. Sheet: before and after, top of /neetcode with the island area, to %s. Message me the moment it is written.\n\n"
            "## Fix sent back: live b20af66 still shows the strips (2026-01-01 11:09)\n"
            "Owner, 11:07, real iPhone: %s (/neetcode: a cream strip) and Screenshot 2026-01-01 110905.png\n" % (slashed, quoted[0].lower() + quoted[1:])
        )
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=now)
    paths = [os.path.normcase(s.get("path", "")) for s in data.get("evidence", {}).get("eps", {}).get("sheets") or []]
    check("the sheet after a route is found, the owner's screenshot from the later section is not", code == 10 and paths == [os.path.normcase(sheet)], (code, data))


def case_sheet_none():
    print("\n[report] a report that says SHEET: none lists no sheet, though it names a fresh screenshot (2026-12-14)")
    repo = make_repo([("echo", "ship", "working", True)])
    shots = os.path.join(os.path.dirname(repo), "my shots")
    os.makedirs(shots)
    shot = os.path.join(shots, "echo-unchanged-screen.png")
    with open(shot, "wb") as fh:
        fh.write(b"png")
    now = time.time()
    os.utime(shot, (now - 60, now - 60))
    os.makedirs(fc(repo, "briefs"))
    with open(fc(repo, "briefs", "echo.md"), "w", encoding="utf-8") as fh:
        fh.write("1. Add invented test data. A change the user will see names its sheet; else write `SHEET: none (no visible change)`.\n")
    with open(fc(repo, "reports", "echo.md"), "w", encoding="utf-8") as fh:
        fh.write("1 Outcome: invented test data added.\nSHEET: none (no visible change)\nA look at the old screen, for the record: %s\n" % shot)
    report_time = now - 60
    os.utime(fc(repo, "reports", "echo.md"), (report_time, report_time))
    new = commit_in(repo, "echo", "data")
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=now)
    ev = data.get("evidence", {}).get("echo", {})
    check("the report fires with its commit and lists no sheet", code == 10 and ev.get("new_commit") == new and not ev.get("sheets"), (code, data))
    with open(fc(repo, "reports", "echo.md"), "w", encoding="utf-8") as fh:
        fh.write("1 Outcome: the header restyled.\nSHEET: %s\n" % shot)
    os.utime(fc(repo, "reports", "echo.md"), (now - 40, now - 40))
    os.utime(shot, (now - 30, now - 30))
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=now)
    ev = data.get("evidence", {}).get("echo", {})
    check("the same report naming the shot as its SHEET lists it", code == 10 and [s.get("path") for s in ev.get("sheets") or []] == [shot], (code, data))


def case_stalled():
    print("")
    print("[stalled] working task, nothing changes; quiet time survives restarts (fake clock)")
    repo = make_repo([("alpha", "ship", "working", True)])
    t0 = time.time()
    code, data, _ = run(repo, "--interval", "300", clock=t0)
    ev = data.get("evidence", {}).get("alpha", {})
    check("exit 11, event stalled, repeat 1", code == 11 and data.get("event") == "stalled" and ev.get("repeat") == 1, (code, data))
    check("minutes_quiet >= the stall limit (15)", ev.get("minutes_quiet", 0) >= 15, ev)
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "5", clock=t0 + 16 * 60)
    check("restart one minute after the stall: not re-fired, timeout (15)", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", clock=t0 + 20 * 60)
    ev2 = data.get("evidence", {}).get("alpha", {})
    check("still quiet a full limit later: stalled again with repeat 2", code == 11 and ev2.get("repeat") == 2, (code, data))
    check("quiet time kept counting across the restarts (>= 30 min)", ev2.get("minutes_quiet", 0) >= 30, ev2)
    with open(os.path.join(wt(repo, "alpha"), "new.txt"), "w") as fh:
        fh.write("x\n")
    # A file changing for 40 minutes with no commit is also long-running; this case checks the stall clock alone.
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "10", "--long-running", "0", clock=t0 + 40 * 60)
    check("an edited file resets the quiet clock (timeout, not stalled)", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", "--long-running", "0", clock=t0 + 45 * 60)
    ev3 = data.get("evidence", {}).get("alpha", {})
    check("after a change the count starts again at repeat 1, dirty_files 1", code == 11 and ev3.get("repeat") == 1 and ev3.get("dirty_files") == 1, (code, data))


def write_wait(repo, slug, declared, until, reason="full test run"):
    os.makedirs(fc(repo, "waits"), exist_ok=True)
    with open(fc(repo, "waits", slug + ".json"), "w", encoding="utf-8") as fh:
        json.dump({"slug": slug, "reason": reason, "declared": declared, "until": until}, fh)


def case_held_while_away():
    print("\n[held while away] a task that waits for the user is silent until they return (fake clock)")
    import fc_decisions
    repo = make_repo([("alpha", "ship", "working", True), ("beta", "ship", "sent", True)])
    with open(fc(repo, "decisions.md"), "w", encoding="utf-8") as fh:
        fh.write("# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n")
    for slug in ("alpha", "beta"):
        fc_decisions.add(repo, "Which way for %s?" % slug, task=slug, state="held")
    fc_decisions.away(repo, "on", "afk")
    t0 = time.time()
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "40", clock=t0)
    check("away: 40 quiet minutes are a timeout (15), no stalled and no never-started", code == 15, (code, data))
    fc_decisions.away(repo, "off")
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "40", clock=t0 + 41 * 60)
    seen = sorted([data.get("event")] + [part["event"] for part in data.get("other", [])])
    check("back: both are told again", seen == ["never-started", "stalled"], (code, data))


def case_wait():
    print("")
    print("[wait] a declared wait holds off stalled and ends by itself (fake clock)")
    repo = make_repo([("alpha", "ship", "working", True)])
    t0 = time.time()
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=t0)
    check("first sample starts the quiet clock (timeout)", code == 15, (code, data))
    write_wait(repo, "alpha", t0, t0 + 40 * 60)
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "10", clock=t0 + 20 * 60)
    check("20 to 30 quiet minutes inside a 40 minute wait: no stalled (timeout)", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "5", clock=t0 + 45 * 60)
    check("5 to 10 minutes after the wait ended: the stall clock started at its end, no stalled yet", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", clock=t0 + 50 * 60)
    ev = data.get("evidence", {}).get("alpha", {})
    check("a full stall limit after the wait ended: stalled, repeat 1", code == 11 and ev.get("repeat") == 1, (code, data))
    check("the evidence carries the quiet minutes since the last change (>= 55) and when the wait ended", ev.get("minutes_quiet", 0) >= 55 and ev.get("wait_ended") == time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0 + 40 * 60)), ev)
    code, data, _ = run(repo, "--interval", "300", clock=t0 + 60 * 60)
    ev = data.get("evidence", {}).get("alpha", {})
    check("the ended wait holds nothing off any more: stalled again, repeat 2", code == 11 and ev.get("repeat") == 2, (code, data))
    write_wait(repo, "alpha", t0 + 80 * 60, t0 + 100 * 60, "second run")
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "10", clock=t0 + 85 * 60)
    check("a new wait on a task that stalled before holds off stalled again", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", clock=t0 + 110 * 60)
    ev = data.get("evidence", {}).get("alpha", {})
    check("and after it the count starts again at repeat 1", code == 11 and ev.get("repeat") == 1, (code, data))

    print("")
    print("[wait] a wait file removed before its time: the stall clock starts at the removal")
    repo = make_repo([("alpha", "ship", "working", True)])
    run(repo, "--max-minutes", "0.02", clock=t0)
    write_wait(repo, "alpha", t0, t0 + 40 * 60)
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "10", clock=t0 + 20 * 60)
    check("inside the wait: no stalled", code == 15, (code, data))
    os.remove(fc(repo, "waits", "alpha.json"))
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "5", clock=t0 + 31 * 60)
    check("just after the removal: no stalled yet, although 31 minutes were quiet", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", clock=t0 + 40 * 60)
    ev = data.get("evidence", {}).get("alpha", {})
    check("stalled a stall limit after the removal, before the old end plus the limit (quiet < 55)", code == 11 and 46 <= ev.get("minutes_quiet", 0) < 55, (code, data))

    print("")
    print("[wait] a wait changes nothing else: a commit still reports, a dead pid is still gone")
    repo = make_repo([("alpha", "ship", "working", True), ("beta", "ship", "working", True)])
    write_wait(repo, "alpha", t0, t0 + 40 * 60)
    write_wait(repo, "beta", t0, t0 + 40 * 60)
    commit_in(repo, "alpha", "two")
    with open(fc(repo, "pids", "beta.json"), "w") as fh:
        json.dump({"pid": dead_pid()}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=t0 + 60)
    other = [o.get("event") for o in data.get("other", [])]
    check("report for alpha and gone for beta fire inside their waits", code == 10 and data.get("slugs") == ["alpha"] and other == ["gone"], (code, data))


def write_config(repo, *rows):
    lines = ["# Config", "", "| Key | Value |", "|---|---|", "| mode | local-only |"]
    lines += ["| %s | %s |" % row for row in rows]
    with open(fc(repo, "config.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def case_wait_cap():
    print("")
    print("[wait] a wait longer than the cap is cut to the cap (60 minutes, or wait-cap in config.md)")
    stamp = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
    t0 = time.time()
    repo = make_repo([("alpha", "ship", "working", True)])
    run(repo, "--max-minutes", "0.02", clock=t0)
    write_wait(repo, "alpha", t0, t0 + 300 * 60)
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "20", clock=t0 + 50 * 60)
    check("no config.md: inside the first 60 minutes and up to a stall limit after them, no stalled", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", clock=t0 + 75 * 60)
    ev = data.get("evidence", {}).get("alpha", {})
    check("a 300 minute wait ended at 60: stalled at minute 75, wait_ended is minute 60", code == 11 and ev.get("wait_ended") == stamp(t0 + 60 * 60), (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    write_config(repo, ("wait-cap", "10"))
    run(repo, "--max-minutes", "0.02", clock=t0)
    write_wait(repo, "alpha", t0, t0 + 300 * 60)
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "5", clock=t0 + 16 * 60)
    check("wait-cap 10: 16 to 21 quiet minutes, 6 to 11 after the cut end: no stalled", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", clock=t0 + 25 * 60)
    ev = data.get("evidence", {}).get("alpha", {})
    check("wait-cap 10: stalled at minute 25, wait_ended is minute 10", code == 11 and ev.get("wait_ended") == stamp(t0 + 10 * 60), (code, data))

    sys.path.insert(0, HERE)
    import fc_watch

    wait, _ = fc_watch.read_wait(fc(repo), "alpha", t0)
    check("the wait reads as capped, with the cut end", wait and wait["capped"] is True and wait["until"] == t0 + 600, wait)
    write_wait(repo, "alpha", t0, t0 + 300)
    wait, _ = fc_watch.read_wait(fc(repo), "alpha", t0)
    check("a wait under the cap is left as declared", wait and wait["capped"] is False and wait["until"] == t0 + 300, wait)
    for value in ("soon", "0", "-5", "nan", ""):
        write_config(repo, ("wait-cap", value))
        check("wait-cap %r in config.md: the default 60 applies" % value, fc_watch.wait_cap_minutes(fc(repo)) == 60.0)
    write_config(repo, ("Wait-Cap", "`90`"))
    check("the key is read case ignored, backticks stripped", fc_watch.wait_cap_minutes(fc(repo)) == 90.0)


def wait_cmd(*args, cwd=None):
    """Run fc_wait.py; return (exit code, its one JSON line as a dict)."""
    out = subprocess.run([sys.executable, WAIT] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
    lines = [ln for ln in out.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    try:
        data = json.loads(lines[-1]) if len(lines) == 1 else {"event": "NOT-ONE-LINE", "raw": lines}
    except ValueError:
        data = {"event": "NOT-JSON", "raw": lines}
    return out.returncode, data


def case_wait_script():
    print("")
    print("[wait] fc_wait.py declares, lists and clears a wait; nobody writes the JSON by hand")
    stamp = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
    t0 = time.time()
    repo = make_repo([("alpha", "ship", "working", True), ("beta", "ship", "working", True)])
    run(repo, "--max-minutes", "0.02", clock=t0)
    code, data = wait_cmd("declare", "--repo", repo, "--slug", "alpha", "--minutes", "40", "--reason", "full   test run\n(about 35 min)", "--now", repr(t0))
    check("declare: exit 0, one JSON line with slug, minutes, end and the row's state", code == 0 and data.get("event") == "wait" and data.get("slug") == "alpha" and data.get("minutes") == 40 and data.get("capped") is False and data.get("until") == stamp(t0 + 2400) and data.get("state") == "working", (code, data))
    check("the reason is kept as one line", data.get("reason") == "full test run (about 35 min)", data)
    check("the wait file is .firstclaude/waits/alpha.json, and nothing else was written there", os.listdir(fc(repo, "waits")) == ["alpha.json"], os.listdir(fc(repo, "waits")))
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "10", "--stall", "15", clock=t0 + 20 * 60)
    check("the watcher holds off stalled for alpha, and beta without a wait stalls as before", code == 11 and data.get("slugs") == ["beta"], (code, data))

    code, data = wait_cmd("status", "--repo", repo, "--now", repr(t0 + 600))
    waits = data.get("waits") or [{}]
    check("status: the running wait with its reason, end and minutes left", code == 0 and data.get("event") == "waits" and len(waits) == 1 and waits[0].get("slug") == "alpha" and waits[0].get("running") is True and waits[0].get("minutes_left") == 30 and waits[0].get("until") == stamp(t0 + 2400) and data.get("cap_minutes") == 60, (code, data))
    code, data = wait_cmd("status", "--repo", repo, "--now", repr(t0 + 3000))
    waits = data.get("waits") or [{}]
    check("status after its end: still listed, not running, 0 minutes left", code == 0 and waits[0].get("running") is False and waits[0].get("minutes_left") == 0, (code, data))
    with open(fc(repo, "waits", "beta.json"), "w") as fh:
        fh.write("{not json")
    code, data = wait_cmd("status", "--repo", repo, "--now", repr(t0 + 600))
    check("status names a broken wait file under broken and does not fail", code == 0 and data.get("broken") == ["beta"] and len(data.get("waits", [])) == 1, (code, data))
    code, data = wait_cmd("status", "--repo", repo, "--slug", "beta", "--now", repr(t0 + 600))
    check("status --slug shows only that task", code == 0 and data.get("waits") == [] and data.get("broken") == ["beta"], (code, data))

    code, data = wait_cmd("declare", "--repo", repo, "--slug", "beta", "--minutes", "300", "--reason", "download", "--now", repr(t0))
    check("declare over a broken file replaces it; 300 minutes are cut to the cap of 60 and the answer says so", code == 0 and data.get("capped") is True and data.get("minutes") == 60 and data.get("asked_minutes") == 300 and data.get("until") == stamp(t0 + 3600), (code, data))
    write_config(repo, ("wait-cap", "20"))
    code, data = wait_cmd("declare", "--repo", repo, "--slug", "beta", "--minutes", "45", "--reason", "download", "--now", repr(t0))
    check("with wait-cap 20 in config.md, 45 minutes are cut to 20", code == 0 and data.get("capped") is True and data.get("minutes") == 20 and data.get("cap_minutes") == 20, (code, data))

    code, data = wait_cmd("clear", "--repo", repo, "--slug", "alpha")
    check("clear: exit 0, the file is gone", code == 0 and data.get("event") == "wait-cleared" and data.get("existed") is True and not os.path.exists(fc(repo, "waits", "alpha.json")), (code, data))
    code, data = wait_cmd("clear", "--repo", repo, "--slug", "alpha")
    check("clear without a wait: exit 0, existed false", code == 0 and data.get("existed") is False, (code, data))
    code, data = wait_cmd("status", "--repo", repo, "--slug", "alpha")
    check("a cleared wait is no longer listed", code == 0 and data.get("waits") == [] and data.get("broken") == [], (code, data))

    code, data = wait_cmd("declare", "--slug", "alpha", "--minutes", "5", "--reason", "build", cwd=wt(repo, "alpha"))
    check("without --repo, from inside the task's worktree, the main checkout is found", code == 0 and os.path.isfile(fc(repo, "waits", "alpha.json")) and os.path.normcase(os.path.realpath(data.get("repo", ""))) == os.path.normcase(os.path.realpath(repo)), (code, data))
    check("and nothing was written into the worktree", not os.path.exists(os.path.join(wt(repo, "alpha"), ".firstclaude")))

    code, data = wait_cmd("declare", "--repo", repo, "--slug", "nobody", "--minutes", "5", "--reason", "build")
    check("a slug without a row in crew.md: exit 4, error, no file", code == 4 and data.get("event") == "error" and not os.path.exists(fc(repo, "waits", "nobody.json")), (code, data))
    code, data = wait_cmd("declare", "--repo", repo, "--slug", "../alpha", "--minutes", "5", "--reason", "build")
    check("a slug that is a path: exit 2", code == 2 and data.get("event") == "error", (code, data))
    for minutes in ("0", "-3", "nan"):
        code, data = wait_cmd("declare", "--repo", repo, "--slug", "alpha", "--minutes", minutes, "--reason", "build")
        check("--minutes %s: exit 2" % minutes, code == 2 and data.get("event") == "error", (code, data))
    code, data = wait_cmd("declare", "--repo", repo, "--slug", "alpha", "--minutes", "5", "--reason", "  ")
    check("an empty reason: exit 2", code == 2 and data.get("event") == "error", (code, data))
    empty = tempfile.mkdtemp(prefix="fcwatch-nowait-")
    ROOTS.append(empty)
    code, data = wait_cmd("status", "--repo", empty)
    check("a folder without .firstclaude/crew.md: exit 4", code == 4 and data.get("event") == "error", (code, data))
    out = subprocess.run([sys.executable, WAIT, "--help"], stdout=subprocess.PIPE)
    check("--help works and names the three commands", out.returncode == 0 and all(w in out.stdout for w in (b"declare", b"clear", b"status")))


def case_wait_report():
    print("")
    print("[wait] the next report ends a wait; a report from before the declaration does not")
    repo = make_repo([("alpha", "ship", "working", True), ("beta", "ship", "working", True), ("gamma", "scout", "working", False)])
    commit_in(repo, "beta", "before the wait")
    time.sleep(1.1)
    for slug in ("alpha", "beta", "gamma"):
        wait_cmd("declare", "--repo", repo, "--slug", slug, "--minutes", "40", "--reason", "test run")
    time.sleep(1.1)
    commit_in(repo, "alpha", "after the wait")
    with open(fc(repo, "reports", "gamma.md"), "w") as fh:
        fh.write("# gamma\n")
    old = time.time() - 30
    os.utime(fc(repo, "reports", "gamma.md"), (old, old))
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=time.time())
    ev = data.get("evidence", {})
    check("all three report (10)", code == 10 and data.get("slugs") == ["alpha", "beta", "gamma"], (code, data))
    check("alpha committed after declaring: its wait file is removed, the evidence says wait_cleared", ev.get("alpha", {}).get("wait_cleared") is True and not os.path.exists(fc(repo, "waits", "alpha.json")), ev)
    check("beta's commit is older than its declaration: the wait stays", "wait_cleared" not in ev.get("beta", {}) and os.path.isfile(fc(repo, "waits", "beta.json")), ev)
    check("gamma's report file is older than its declaration: the wait stays", "wait_cleared" not in ev.get("gamma", {}) and os.path.isfile(fc(repo, "waits", "gamma.json")), ev)
    with open(fc(repo, "reports", "gamma.md"), "w") as fh:
        fh.write("# gamma, final\n")
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=time.time() + 60)
    ev = data.get("evidence", {})
    check("a report file written after the declaration removes the wait", code == 10 and ev.get("gamma", {}).get("wait_cleared") is True and not os.path.exists(fc(repo, "waits", "gamma.json")), (code, data))
    t1 = time.time() + 120
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "10", clock=t1)
    check("alpha, wait ended by its report, is quiet for 10 more minutes: no stalled yet; beta is still inside its wait", code == 15, (code, data))
    code, data, _ = run(repo, "--interval", "300", "--max-minutes", "10", clock=t1 + 16 * 60)
    check("alpha stalls a stall limit after its report although 40 minutes were declared; beta does not", code == 11 and data.get("slugs") == ["alpha"], (code, data))


def case_wait_seen():
    print("")
    print("[wait] firstboat sees a declared wait: --once, and one line in events.log")
    stamp = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
    t0 = time.time()
    repo = make_repo([("alpha", "ship", "working", True), ("beta", "ship", "working", True)])
    code, data, _ = run(repo, "--once")
    check("--once without a wait: wait is null, wait_broken false", [(t.get("wait"), t.get("wait_broken")) for t in data.get("tasks", [])] == [(None, False), (None, False)], data)
    wait_cmd("declare", "--repo", repo, "--slug", "alpha", "--minutes", "300", "--reason", "full build", "--now", repr(t0))
    with open(fc(repo, "waits", "beta.json"), "w") as fh:
        fh.write("[]")
    code, data, _ = run(repo, "--once")
    tasks = dict((t.get("slug"), t) for t in data.get("tasks", []))
    wait = tasks.get("alpha", {}).get("wait") or {}
    check("--once shows alpha's wait: reason, end, capped, running, minutes left", code == 0 and wait.get("reason") == "full build" and wait.get("until") == stamp(t0 + 3600) and wait.get("capped") is True and wait.get("running") is True and 58 <= wait.get("minutes_left", 0) <= 60, (code, wait))
    check("--once marks beta's broken wait file and shows no wait for it", tasks.get("beta", {}).get("wait") is None and tasks.get("beta", {}).get("wait_broken") is True, tasks.get("beta"))
    check("--once still writes nothing", not os.path.exists(fc(repo, "events.log")) and not os.path.exists(fc(repo, "watch-state.json")))
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=t0 + 60)
    check("the watcher does not exit for a wait (timeout)", code == 15, (code, data))
    lines = [e for e in log_events(repo) if e["event"] == "wait"]
    ev = (lines or [{}])[0].get("evidence", {})
    check("events.log has one wait line for alpha with reason and end, none for the broken file", len(lines) == 1 and lines[0].get("slugs") == ["alpha"] and ev.get("reason") == "full build" and ev.get("until") == stamp(t0 + 3600) and ev.get("capped") is True, lines)
    run(repo, "--max-minutes", "0.02", clock=t0 + 120)
    check("a restarted watcher does not log the same declaration again", len([e for e in log_events(repo) if e["event"] == "wait"]) == 1, log_events(repo))
    wait_cmd("declare", "--repo", repo, "--slug", "alpha", "--minutes", "10", "--reason", "second build", "--now", repr(t0 + 150))
    run(repo, "--max-minutes", "0.02", clock=t0 + 180)
    lines = [e for e in log_events(repo) if e["event"] == "wait"]
    check("a new declaration is logged once more", len(lines) == 2 and lines[1].get("evidence", {}).get("reason") == "second build", lines)


def case_wait_broken():
    print("")
    print("[wait] a broken wait file is ignored, never a crash")
    repo = make_repo([("alpha", "ship", "working", True)])
    t0 = time.time()
    run(repo, "--max-minutes", "0.02", clock=t0)
    os.makedirs(fc(repo, "waits"))
    with open(fc(repo, "waits", "alpha.json"), "w") as fh:
        fh.write("{not json")
    code, data, text = run(repo, "--interval", "300", clock=t0 + 20 * 60)
    check("not JSON: the task stalls as if there were no wait (11)", code == 11 and data.get("event") == "stalled", (code, text[-200:]))
    sys.path.insert(0, HERE)
    import fc_watch

    fc_dir = fc(repo)
    bad = {
        "a list": "[1, 2]",
        "no until": json.dumps({"declared": t0}),
        "until as text": json.dumps({"declared": t0, "until": "tomorrow"}),
        "until true": json.dumps({"declared": t0, "until": True}),
        "until Infinity": '{"declared": %r, "until": Infinity}' % t0,
        "until NaN": '{"declared": %r, "until": NaN}' % t0,
        "until before declared": json.dumps({"declared": t0, "until": t0 - 60}),
        "declared an hour ahead of the clock": json.dumps({"declared": t0 + 3600, "until": t0 + 7200}),
        "empty file": "",
    }
    for label, text in sorted(bad.items()):
        with open(fc(repo, "waits", "alpha.json"), "w") as fh:
            fh.write(text)
        check("ignored and marked broken: " + label, fc_watch.read_wait(fc_dir, "alpha", t0) == (None, True))
    write_wait(repo, "alpha", t0, t0 + 600)
    wait, broken = fc_watch.read_wait(fc_dir, "alpha", t0)
    check("a good file reads as reason, declared and until", broken is False and wait == {"reason": "full test run", "declared": t0, "until": t0 + 600, "capped": False}, wait)
    check("no file: no wait, not broken", fc_watch.read_wait(fc_dir, "nobody", t0) == (None, False))


def case_scout_by_kind():
    print("\n[scout] F6: a scout row is never sampled as a worktree, whatever its cells say")
    repo = make_repo([("alpha", "ship", "working", True)])
    lines = open(fc(repo, "crew.md"), encoding="utf-8").read()
    lines = lines.replace("| alpha | ship | one | ../proj-fc-alpha | fc/alpha |", "| alpha | Scout | one | %s | main |" % repo)
    with open(fc(repo, "crew.md"), "w", encoding="utf-8") as fh:
        fh.write(lines)
    with open(os.path.join(repo, "busy.txt"), "w") as fh:
        fh.write("x\n")
    code, data, _ = run(repo, "--once")
    task = (data.get("tasks") or [{}])[0]
    check("--once: the scout row has no worktree, head or branch tip", task.get("worktree") is None and task.get("head") is None and task.get("branch_tip") is None, task)
    code, data, _ = run(repo, "--stall", "0.01", "--max-minutes", "0.05")
    check("a working scout whose Worktree cell names the main checkout never fires stalled (timeout)", code == 15, (code, data))


def case_full_shape():
    print("")
    print("[crew.md] the full step 1.7 shape: Tasks is read although Backlog and History follow it")
    sys.path.insert(0, HERE)
    from fc_crew_fixture import full_crew

    repo = make_repo([("alpha", "ship", "working", True)])
    rows = [
        ("alpha", "ship", "one", "../proj-fc-alpha", "fc/alpha", "working", "2026-12-08 10:05", ""),
        ("gamma", "scout", "one", "-", "-", "sent", "2026-12-08 10:06", ""),
        ("done", "ship", "one", "-", "-", "landed", "2026-12-08 09:00", ""),
    ]
    text = full_crew(task_rows=rows)
    text += "\n# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n| ghost | ship | one | - | - | working | 2026-12-08 11:00 | |\n"
    with open(fc(repo, "crew.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    code, data, _ = run(repo, "--once")
    slugs = sorted(t.get("slug") for t in data.get("tasks") or [])
    check("--once reads the open tasks of a full-shape crew.md (exit 0, alpha and gamma)", code == 0 and slugs == ["alpha", "gamma"], (code, data.get("event"), slugs))
    check("a second Tasks table later in the file is ignored: the first one wins", "ghost" not in slugs, slugs)


def set_row_time(repo, slug, stamp_text):
    path = fc(repo, "crew.md")
    text = open(path, encoding="utf-8").read()
    lines = []
    for line in text.splitlines():
        if line.startswith("| %s |" % slug):
            line = line.replace("| 2026-01-01 10:00 |", "| %s |" % stamp_text)
        lines.append(line)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def case_old_report():
    print("")
    print("[report] a report file older than the row's last state change is old news")
    repo = make_repo([("alpha", "ship", "working", True)])
    set_row_time(repo, "alpha", time.strftime("%Y-%m-%d %H:%M"))
    path = fc(repo, "reports", "alpha.md")
    with open(path, "w") as fh:
        fh.write("# alpha, from its scout days\n")
    hour_ago = time.time() - 3600
    os.utime(path, (hour_ago, hour_ago))
    code, data, _ = run(repo, "--stall", "0.01", "--max-minutes", "0.5")
    check("an old report file does not fire report, and it does not hide a stall: stalled (11)", code == 11 and data.get("event") == "stalled", (code, data))
    check("events.log holds no report line", "report" not in [e["event"] for e in log_events(repo)], log_events(repo))

    repo = make_repo([("beta", "ship", "working", True)])
    with open(fc(repo, "reports", "beta.md"), "w") as fh:
        fh.write("# beta\n")
    code, data, _ = run(repo, "--max-minutes", "0.5")
    check("a new report file fires report (10)", code == 10, (code, data))
    code, data, _ = run(repo, "--stall", "0.01", "--max-minutes", "0.5")
    check("once announced it no longer hides a stall: stalled (11), not timeout", code == 11 and data.get("event") == "stalled", (code, data))


def case_never_started():
    print("\n[never-started] sent task, nothing changes")
    repo = make_repo([("alpha", "ship", "sent", True)])
    code, data, _ = run(repo, "--start-grace", "0.02", "--stall", "0.01")
    ev = data.get("evidence", {}).get("alpha", {})
    check("exit 13, event never-started (not stalled)", code == 13 and data.get("event") == "never-started" and ev.get("repeat") == 1, (code, data))
    write_crew(repo, [("alpha", "ship", "working", True)])
    code, data, _ = run(repo, "--start-grace", "0.02", "--stall", "5", "--max-minutes", "0.02")
    check("row set to working: clock resets, timeout", code == 15, (code, data))


def case_gone():
    print("\n[gone] recorded pid is dead and there is no report")
    repo = make_repo([("alpha", "ship", "working", True)])
    with open(fc(repo, "pids", "alpha.json"), "w") as fh:
        json.dump({"pid": os.getpid()}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.02")
    check("live pid: not gone (timeout)", code == 15, (code, data))
    pid = dead_pid()
    with open(fc(repo, "pids", "alpha.json"), "w") as fh:
        json.dump({"pid": pid}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.5")
    ev = data.get("evidence", {}).get("alpha", {})
    check("dead pid: exit 12, event gone, evidence names the pid", code == 12 and data.get("event") == "gone" and ev.get("pid") == pid, (code, data))
    code, data, _ = run(repo, "--max-minutes", "0.02", "--stall", "0.005")
    check("restart: gone not re-fired, and a dead task is not also stalled", code == 15, (code, data))
    repo2 = make_repo([("alpha", "ship", "working", True)])
    with open(fc(repo2, "pids", "alpha.json"), "w") as fh:
        json.dump({"pid": pid}, fh)
    with open(fc(repo2, "reports", "alpha.md"), "w") as fh:
        fh.write("# alpha\n")
    code, data, _ = run(repo2, "--max-minutes", "0.5")
    check("dead pid with a report file: report (10), not gone", code == 10 and "other" not in data, (code, data))
    repo3 = make_repo([("alpha", "ship", "working", True)])
    set_row_time(repo3, "alpha", time.strftime("%Y-%m-%d %H:%M"))
    with open(fc(repo3, "pids", "alpha.json"), "w") as fh:
        json.dump({"pid": pid}, fh)
    old = fc(repo3, "reports", "alpha.md")
    with open(old, "w") as fh:
        fh.write("# alpha, from its scout days\n")
    hour_ago = time.time() - 3600
    os.utime(old, (hour_ago, hour_ago))
    code, data, _ = run(repo3, "--max-minutes", "0.5")
    check("dead pid with a report older than the row (review 2, finding 3): gone (12), not silence", code == 12 and data.get("event") == "gone", (code, data))


def case_fix_sent_back():
    print("\n[fix sent back] a report from before the brief's last dated section is not the crewmate's end")
    base = time.time() - 7200

    def brief(repo, slug, at):
        os.makedirs(fc(repo, "briefs"), exist_ok=True)
        path = fc(repo, "briefs", slug + ".md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# %s\n\n## Steps\n1. x\n" % slug)
            if at is not None:
                fh.write("\n## Fix sent back (%s)\nthe proof failed\n" % time.strftime("%Y-%m-%d %H:%M", time.localtime(at)))
        os.utime(path, (at or base, at or base))

    def report(repo, slug, at):
        with open(fc(repo, "reports", slug + ".md"), "w") as fh:
            fh.write("# report\n")
        os.utime(fc(repo, "reports", slug + ".md"), (at, at))

    # the middle of a minute, so that "the same minute" below is one
    base = base - base % 60 + 30
    for label, report_at, fix_at, want in (
        ("no fix sent back: the report stands for the end, no gone", base, None, 15),
        ("a fix sent back after the report, then it dies: gone", base, base + 600, 12),
        ("the fix was sent back in the minute of the report: gone", base, base + 20, 12),
        ("a report newer than the fix sent back: no gone", base + 900, base + 600, 15),
    ):
        repo = make_repo([("alpha", "ship", "working", True)])
        report(repo, "alpha", report_at)
        brief(repo, "alpha", None)
        with open(fc(repo, "pids", "alpha.json"), "w") as fh:
            json.dump({"pid": os.getpid()}, fh)
        code, _, _ = run(repo, "--max-minutes", "0.5", clock=base + 1200)
        check("the report fires first (10)", code == 10, code)
        brief(repo, "alpha", fix_at)
        with open(fc(repo, "pids", "alpha.json"), "w") as fh:
            json.dump({"pid": dead_pid()}, fh)
        code, data, _ = run(repo, "--max-minutes", "0.5", clock=base + 1300)
        check(label, code == want, (code, data))

    for label, fix_at, want in (("a scout that reported is not stalled", None, 15), ("a scout quiet after a fix sent back is: stalled", base + 600, 11)):
        repo = make_repo([("scout", "scout", "working", False)])
        report(repo, "scout", base)
        brief(repo, "scout", fix_at)
        run(repo, "--max-minutes", "0.5", clock=base + 700)
        code, data, _ = run(repo, "--stall", "15", "--max-minutes", "20", clock=base + 1800)
        check(label, code == want, (code, data))


def case_pid_record():
    print("\n[gone] pid token and deliberate stops, as fc_launch records them")
    repo = make_repo([("alpha", "ship", "working", True)])
    with open(fc(repo, "pids", "alpha.json"), "w") as fh:
        json.dump({"pid": os.getpid(), "pid_token": "another-process"}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.5")
    ev = data.get("evidence", {}).get("alpha", {})
    check("live pid with another start-time token reads as gone (reused pid)", code == 12 and ev.get("pid") == os.getpid(), (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    pid = dead_pid()
    with open(fc(repo, "pids", "alpha.json"), "w") as fh:
        json.dump({"pid": pid, "stop_requested": "2026-01-01 10:00:00", "ended": "2026-01-01 10:00:01", "exit_code": 1}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.02", "--stall", "0.005")
    check("dead pid after fc_launch stop (stop_requested): no gone, no stall (timeout)", code == 15, (code, data))
    write_crew(repo, [("alpha", "ship", "working", True)], crewmate="two")
    code, data, _ = run(repo, "--stall", "0.05", "--max-minutes", "0.5")
    check("F6: the task handed to another crewmate is watched again: stalled fires", code == 11 and data.get("slugs") == ["alpha"], (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    with open(fc(repo, "pids", "alpha.json"), "w") as fh:
        json.dump({"pid": pid, "ended": "2026-01-01 10:00:01", "exit_code": 3}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.5")
    ev = data.get("evidence", {}).get("alpha", {})
    check("ended without stop_requested is still gone, with ended and exit_code as evidence", code == 12 and ev.get("ended") == "2026-01-01 10:00:01" and ev.get("exit_code") == 3, (code, data))


def case_handed_on():
    print("\n[handed on] the dead process of the crewmate before is not held against the new one")
    for how, extra in (("stopped", {"stop_requested": "2026-01-01 10:00:00", "ended": "2026-01-01 10:00:01"}), ("crashed, no stop", {})):
        repo = make_repo([])
        with open(fc(repo, "pids", "alpha.json"), "w") as fh:
            json.dump(dict({"name": "fc-alpha", "pid": dead_pid()}, **extra), fh)
        write_crew(repo, [("alpha", "ship", "sent", False)], crewmate="two")
        code, data, _ = run(repo, "--start-grace", "0.05", "--max-minutes", "0.5")
        check("%s: the new crewmate never starts: never-started" % how, code == 13, (code, data))
        write_crew(repo, [("alpha", "ship", "working", False)], crewmate="two")
        sessions = os.path.join(os.path.dirname(repo), "config", "firstclaude", "fill")
        os.makedirs(sessions)
        with open(os.path.join(sessions, "two.json"), "w") as fh:
            json.dump({"name": "two", "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600)), "used_percentage": 5}, fh)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(os.path.dirname(repo), "config"))
        code, data, _ = finish(start(repo, "--interval", "15", "--test-clock", repr(time.time()), "--stall", "15", "--max-minutes", "20", env=env))
        check("%s: the new crewmate goes quiet: stalled, not gone" % how, code == 11 and data.get("event") == "stalled" and "other" not in data, (code, data))

    for crewmate, recorded in (("fc-alpha", "fc-alpha"), ("fc-alpha", "builder"), ("builder", "builder")):
        repo = make_repo([])
        with open(fc(repo, "pids", "alpha.json"), "w") as fh:
            json.dump({"name": recorded, "pid": dead_pid()}, fh)
        write_crew(repo, [("alpha", "ship", "working", False)], crewmate=crewmate)
        code, data, _ = run(repo, "--max-minutes", "0.5")
        check("the launched crewmate's own record (%s, cell %s) still fires gone" % (recorded, crewmate), code == 12, (code, data))


def case_dialog():
    print("\n[dialog] a crewmate waiting at a dialog only the user can answer (fc_dialog.py's marker)")
    # Every run sits on an explicit clock from one base time, and every mtime is set by
    # hand, so no result depends on how many real seconds pass between the runs.
    repo = make_repo([("delta", "ship", "working", True)])
    base = time.time()
    dialogs = fc(repo, "dialogs")
    os.makedirs(dialogs)
    transcript = os.path.join(os.path.dirname(repo), "delta.jsonl")
    with open(transcript, "w") as fh:
        fh.write("{}\n")
    os.utime(transcript, (base + 100, base + 100))

    def mark(at, path=transcript):
        with open(os.path.join(dialogs, "delta.json"), "w", encoding="utf-8") as fh:
            json.dump({"slug": "delta", "crewmate": "one", "type": "permission_prompt", "message": "Bash: npm test",
                       "time": at, "session_id": "sid-1", "transcript_path": path}, fh)

    mark(base + 200)
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=base + 230)
    ev = data.get("evidence", {}).get("delta", {})
    check("an open dialog fires dialog (exit 17) for the task", code == 17 and data.get("event") == "dialog" and data.get("slugs") == ["delta"], (code, data))
    check("its evidence names crewmate, dialog type, message and minutes waiting",
          ev.get("crewmate") == "one" and ev.get("type") == "permission_prompt" and ev.get("message") == "Bash: npm test" and ev.get("minutes_waiting") == 0.5, ev)
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=base + 300)
    check("the same dialog fires once (timeout)", code == 15, (code, data))
    mark(base + 500)
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=base + 510)
    check("a new dialog (a later marker time) fires again", code == 17 and data.get("event") == "dialog", (code, data))

    os.utime(transcript, (base + 700, base + 700))
    mark(base + 650)
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=base + 760)
    check("a dialog the transcript moved past (answered) does not fire (timeout)", code == 15, (code, data))
    mark(base + 800, path=os.path.join(os.path.dirname(repo), "missing.jsonl"))
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=base + 810)
    check("a dialog whose transcript cannot be read still fires: it cannot be shown answered", code == 17, (code, data))

    repo = make_repo([("delta", "ship", "working", True)])
    os.makedirs(fc(repo, "dialogs"))
    with open(fc(repo, "dialogs", "delta.json"), "w", encoding="utf-8") as fh:
        json.dump({"slug": "delta", "crewmate": "one", "type": "permission_prompt", "message": "", "time": 1000.0}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=base + 100)
    check("a marker older than the row's Since is old news (timeout)", code == 15, (code, data))
    for label, text in (("damaged JSON", "{oops"), ("a time that is not a number", '{"time": "soon"}'), ("a JSON list", "[1]")):
        with open(fc(repo, "dialogs", "delta.json"), "w", encoding="utf-8") as fh:
            fh.write(text)
        code, data, _ = run(repo, "--max-minutes", "0.02", clock=base + 100)
        check("a marker with %s is ignored (timeout, no error)" % label, code == 15, (code, data))


def case_dialog_before_working():
    print("\n[dialog] raised just before firstboat books the row as working")
    repo = make_repo([])
    base = time.time() - 7200
    base = base - base % 60

    def at(seconds):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(base + seconds))

    def crew(*history):
        write_crew(repo, [("delta", "ship", "working", False)])
        set_row_time(repo, "delta", history[-1][0])
        with open(fc(repo, "crew.md"), "a", encoding="utf-8") as fh:
            fh.write("\n# History\n\n## delta\n%s\n" % "\n".join("- %s %s" % line for line in history))

    def mark(seconds):
        os.makedirs(fc(repo, "dialogs"), exist_ok=True)
        with open(fc(repo, "dialogs", "delta.json"), "w", encoding="utf-8") as fh:
            json.dump({"slug": "delta", "crewmate": "one", "type": "permission_prompt", "message": "m", "time": base + seconds}, fh)

    def board():
        out = subprocess.run([sys.executable, os.path.join(HERE, "fc_board.py"), "--health", "--json", "--repo", repo, "--test-clock", repr(base + 400)], stdout=subprocess.PIPE)
        return json.loads(out.stdout.decode("utf-8"))["rows"][0]["health"]

    crew((at(0), "sent to one"), (at(300), "sent -> working"))
    mark(290)
    check("the board shows it", board() == "waiting on the owner?", board())
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=base + 400)
    check("it fires dialog (17)", code == 17, (code, data))
    crew((at(0), "sent to two"), (at(60), "sent -> working"), (at(240), "working -> taken back"), (at(300), "taken back -> working; now one"))
    mark(200)
    check("a dialog of the crewmate before a hand-over is old news on the board", board() != "waiting on the owner?", board())
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=base + 420)
    check("and fires nothing (timeout)", code == 15, (code, data))


def case_report_refire():
    print("\n[report] a rewritten report file fires again; an unchanged one does not")
    # Every run sits on an explicit clock placed from one base time, and no sample lands
    # on a settle boundary (the watcher rounds the mtime to 3 decimals, so a sample at
    # exactly mtime + settle flips either way): the result never depends on how many
    # real seconds pass between the runs or on that rounding.
    repo = make_repo([("gamma", "scout", "working", False)])
    path = fc(repo, "reports", "gamma.md")
    with open(path, "w") as fh:
        fh.write("# first\n")
    base = time.time()
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=base + 100)
    check("first report file fires report", code == 10, (code, data))
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=base + 200)
    check("same file, same mtime: not re-fired (timeout)", code == 15, (code, data))
    with open(path, "w") as fh:
        fh.write("# second, after a fix\n")
    os.utime(path, (base + 300, base + 300))
    code, data, _ = run(repo, "--max-minutes", "0.02", clock=base + 295)
    check("a report file changed under the settle time ago is still being written: not fired yet (timeout)", code == 15, (code, data))
    code, data, _ = run(repo, "--max-minutes", "0.5", clock=base + 400)
    ev = data.get("evidence", {}).get("gamma", {})
    check("rewritten report (new mtime) fires report again", code == 10 and ev.get("report_file") == ".firstclaude/reports/gamma.md", (code, data))


FAKE_GH = """import sys
state_file, count_file = sys.argv[1], sys.argv[2]
with open(count_file, "a") as fh:
    fh.write(" ".join(sys.argv[3:]) + "\\n")
text = open(state_file).read().strip()
if text == "FAIL":
    sys.exit(1)
if text.startswith("{"):
    print(text)
else:
    print('{"state": "%s"}' % text)
"""


def write_pr_crew(repo, rows):
    """rows: list of (slug, state, pr cell). Writes a Tasks table with the PR column."""
    lines = [
        "# Tasks",
        "",
        "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for slug, state, pr in rows:
        lines.append("| %s | ship | one |  |  | %s | 2026-01-01 10:00 | %s |" % (slug, state, pr))
    with open(fc(repo, "crew.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def case_pr():
    print("\n[pr] a reported row's pull request merged or closed, with gh injected (no network)")
    repo = make_repo([])
    url = "https://github.com/example/repo/pull/7"
    write_pr_crew(repo, [("delta", "reported", url), ("old", "landed", "https://github.com/example/repo/pull/1")])
    state_file = fc(repo, "fake-gh-state.txt")
    count_file = fc(repo, "fake-gh-calls.txt")
    fake = fc(repo, "fake_gh.py")
    with open(fake, "w") as fh:
        fh.write(FAKE_GH)
    gh = ("--gh-command", json.dumps([sys.executable, fake, state_file, count_file]))
    go = pr_runner(repo, gh)

    def calls():
        if not os.path.isfile(count_file):
            return []
        with open(count_file) as fh:
            return [ln.strip() for ln in fh if ln.strip()]

    with open(state_file, "w") as fh:
        fh.write("OPEN")
    code, data, _ = go("--interval", "10", "--max-minutes", "1.5")
    check("open PR on a reported row: no no-tasks, ends in timeout", code == 15 and data.get("slugs") == ["delta"], (code, data))
    check("gh asked once per --pr-interval (default 120 s) over 10 samples, only for the reported row", calls() == ["pr view %s --json state,mergeable,mergeStateStatus,statusCheckRollup,reviewDecision" % url], calls())

    with open(state_file, "w") as fh:
        fh.write("MERGED")
    code, data, _ = go("--max-minutes", "0.5", "--pr-interval", "0")
    ev = data.get("evidence", {}).get("delta", {})
    check("merged: exit 16, event pr, url and state in the evidence", code == 16 and data.get("event") == "pr" and ev == {"url": url, "state": "MERGED"}, (code, data))
    check("pr is in events.log", [e["event"] for e in log_events(repo)][-1:] == ["pr"])
    code, data, _ = go("--max-minutes", "0.02", "--pr-interval", "0")
    check("restart: the same merged PR is not re-fired (timeout)", code == 15, (code, data))

    write_pr_crew(repo, [("echo", "reported", url + "0")])
    with open(state_file, "w") as fh:
        fh.write("CLOSED")
    code, data, _ = go("--max-minutes", "0.5", "--pr-interval", "0")
    check("closed: exit 16 with state CLOSED", code == 16 and data.get("evidence", {}).get("echo", {}).get("state") == "CLOSED", (code, data))

    write_pr_crew(repo, [("fox", "reported", url + "1")])
    with open(state_file, "w") as fh:
        fh.write("FAIL")
    code, data, _ = go("--max-minutes", "0.02", "--pr-interval", "0")
    check("gh fails (no login, offline): skipped silently, timeout", code == 15, (code, data))
    missing = ("--gh-command", json.dumps([os.path.join(repo, "no-such-gh-exe")]))
    code, data, _ = go("--max-minutes", "0.02", "--pr-interval", "0", gh=missing)
    check("no gh at all: skipped silently, timeout", code == 15, (code, data))

    write_pr_crew(repo, [("fox", "reported", "#12"), ("gulf", "landed", url)])
    code, data, _ = go()
    check("a PR cell without a URL and a landed row are not watched: no-tasks (14)", code == 14, (code, data))


def gh_body(state="OPEN", checks=None, mergeable="MERGEABLE", merge_state="CLEAN", review=""):
    return json.dumps(
        {
            "state": state,
            "mergeable": mergeable,
            "mergeStateStatus": merge_state,
            "statusCheckRollup": checks or [],
            "reviewDecision": review,
        }
    )


GREEN = [{"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]
RED = [
    {"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "FAILURE"},
    {"__typename": "CheckRun", "name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"},
]
PENDING = [{"__typename": "CheckRun", "name": "test", "status": "IN_PROGRESS", "conclusion": ""}]


def case_health_pure():
    print("\n[pr-health] health(fields) reads one gh answer, no process")
    import fc_watch

    check("green checks, mergeable, no review: ok", fc_watch.health(json.loads(gh_body(checks=GREEN))) == ("ok", []))
    check("pending checks only count as ok", fc_watch.health(json.loads(gh_body(checks=PENDING))) == ("ok", []))
    check("one failed check: red with its name only", fc_watch.health(json.loads(gh_body(checks=RED))) == ("red", ["test"]))
    for verdict in ("CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"):
        got = fc_watch.health({"state": "OPEN", "statusCheckRollup": [{"name": "c", "conclusion": verdict}]})
        check("conclusion %s is red" % verdict, got == ("red", ["c"]), got)
    got = fc_watch.health({"state": "OPEN", "statusCheckRollup": [{"__typename": "StatusContext", "context": "ci/legacy", "state": "ERROR"}]})
    check("a status context in ERROR is red under its context name", got == ("red", ["ci/legacy"]), got)
    many = [{"name": "c%d" % i, "conclusion": "FAILURE"} for i in range(14)]
    got = fc_watch.health({"state": "OPEN", "statusCheckRollup": many})
    check("at most 10 failed check names", got[0] == "red" and len(got[1]) == 10, got)
    check("mergeable CONFLICTING: conflict", fc_watch.health(json.loads(gh_body(mergeable="CONFLICTING"))) == ("conflict", []))
    check("mergeStateStatus DIRTY: conflict", fc_watch.health(json.loads(gh_body(mergeable="UNKNOWN", merge_state="DIRTY"))) == ("conflict", []))
    check("CHANGES_REQUESTED: changes-requested", fc_watch.health(json.loads(gh_body(review="CHANGES_REQUESTED"))) == ("changes-requested", []))
    check("red wins over conflict", fc_watch.health(json.loads(gh_body(checks=RED, mergeable="CONFLICTING")))[0] == "red")
    check("missing fields read as ok, not a crash", fc_watch.health({"state": "OPEN", "statusCheckRollup": None}) == ("ok", []))
    old = {"url": "u", "checked": 1.0, "fired": None}
    check("an old _pr entry without health is still valid", fc_watch.valid_pr_entry(old))
    check("an unknown health word is not valid", not fc_watch.valid_pr_entry(dict(old, health="purple")))


def case_pr_health():
    print("\n[pr-health] an open pull request that turns bad fires once per kind, again after ok or a new kind (gh injected)")
    repo = make_repo([])
    url = "https://github.com/example/repo/pull/21"
    write_pr_crew(repo, [("hotel", "reported", url)])
    state_file = fc(repo, "fake-gh-state.txt")
    count_file = fc(repo, "fake-gh-calls.txt")
    fake = fc(repo, "fake_gh.py")
    with open(fake, "w") as fh:
        fh.write(FAKE_GH)
    gh = ("--gh-command", json.dumps([sys.executable, fake, state_file, count_file]))
    go = pr_runner(repo, gh)

    def answer(body):
        with open(state_file, "w") as fh:
            fh.write(body)

    def quiet():
        return go("--max-minutes", "0.02", "--pr-interval", "0")

    def loud():
        return go("--max-minutes", "0.5", "--pr-interval", "0")

    def entry():
        return load_state(repo).get("_pr", {}).get("hotel", {})

    answer(gh_body(checks=GREEN))
    code, data, _ = quiet()
    check("ok: no event (timeout), health ok remembered", code == 15 and entry().get("health") == "ok", (code, data, entry()))

    answer(gh_body(checks=RED))
    code, data, _ = loud()
    ev = data.get("evidence", {}).get("hotel", {})
    check(
        "ok then red: exit 16, event pr, state OPEN, health red, failed_checks [test]",
        code == 16 and data.get("event") == "pr" and ev == {"url": url, "state": "OPEN", "health": "red", "failed_checks": ["test"]},
        (code, data),
    )
    check("the pr line is in events.log", [e["event"] for e in log_events(repo)][-1:] == ["pr"])
    code, data, _ = quiet()
    check("stays red: no second event (timeout)", code == 15, (code, data))
    answer(gh_body(checks=[{"name": "lint", "conclusion": "FAILURE"}]))
    code, data, _ = quiet()
    check("red then red with other failed checks: same kind, no event", code == 15 and entry().get("failed_checks") == ["lint"], (code, data, entry()))
    answer(gh_body(checks=GREEN, mergeable="CONFLICTING"))
    code, data, _ = loud()
    check("red then conflict, no ok between: a new kind fires once with health conflict", code == 16 and data.get("evidence", {}).get("hotel", {}).get("health") == "conflict", (code, data))
    code, data, _ = quiet()
    check("conflict stays: no second event", code == 15, (code, data))
    answer(gh_body(checks=GREEN, mergeable="CONFLICTING", review="CHANGES_REQUESTED"))
    quiet()
    answer(gh_body(checks=GREEN, review="CHANGES_REQUESTED"))
    code, data, _ = loud()
    check("conflict then changes-requested: fires for the new kind", code == 16 and data.get("evidence", {}).get("hotel", {}).get("health") == "changes-requested", (code, data))

    answer(gh_body(checks=GREEN))
    code, data, _ = quiet()
    check("back to ok: no event", code == 15 and entry().get("health") == "ok", (code, data))
    answer(gh_body(checks=RED))
    code, data, _ = loud()
    check("red again after ok: fires again", code == 16 and data.get("evidence", {}).get("hotel", {}).get("health") == "red", (code, data))

    answer(gh_body(checks=GREEN))
    quiet()
    answer(gh_body(checks=GREEN, mergeable="CONFLICTING", merge_state="DIRTY"))
    code, data, _ = loud()
    ev = data.get("evidence", {}).get("hotel", {})
    check("ok then conflict: fires with health conflict, no failed checks", code == 16 and ev.get("health") == "conflict" and ev.get("failed_checks") == [], (code, data))

    answer(gh_body(checks=GREEN))
    quiet()
    answer(gh_body(checks=GREEN, review="CHANGES_REQUESTED"))
    code, data, _ = loud()
    check("ok then changes requested: fires with health changes-requested", code == 16 and data.get("evidence", {}).get("hotel", {}).get("health") == "changes-requested", (code, data))

    answer(gh_body(checks=GREEN))
    quiet()
    answer(gh_body(checks=PENDING))
    code, data, _ = quiet()
    check("pending checks only: no event, health ok", code == 15 and entry().get("health") == "ok", (code, data, entry()))

    answer(gh_body(checks=RED))
    loud()
    answer("FAIL")
    code, data, _ = quiet()
    check("red, then a gh error: no event, health stays red", code == 15 and entry().get("health") == "red", (code, data, entry()))
    check("the timeout names the pull request that could not be read", data.get("evidence", {}).get("prs_not_read") == ["hotel"], data)
    answer(gh_body(checks=RED))
    code, data, _ = quiet()
    check("read again: the timeout no longer names it", "prs_not_read" not in data.get("evidence", {"prs_not_read": 1}), data)
    check("red after the error: still no second event (an error is no ok)", code == 15, (code, data))

    answer(gh_body(checks=GREEN))
    quiet()
    answer("FAIL")
    code, data, _ = quiet()
    check("ok, then a gh error: no event, health stays ok", code == 15 and entry().get("health") == "ok", (code, data, entry()))
    answer(gh_body(checks=RED))
    code, data, _ = loud()
    check("then red: fires, the error did not hide the earlier ok", code == 16, (code, data))

    def row_at(state, when):
        write_pr_crew(repo, [("hotel", state, url)])
        text = open(fc(repo, "crew.md"), encoding="utf-8").read()
        with open(fc(repo, "crew.md"), "w", encoding="utf-8") as fh:
            fh.write(text.replace("2026-01-01 10:00", when))

    row_at("working", "2026-01-01 11:00")
    code, data, _ = quiet()
    check("the row is working while the pull request is being fixed: gh is not asked, no pr event", code == 15, (code, data))
    row_at("reported", "2026-01-01 11:30")
    code, data, _ = loud()
    check("the fix was reported and the pull request is still red: fires again", code == 16 and data.get("evidence", {}).get("hotel", {}).get("health") == "red", (code, data))
    code, data, _ = quiet()
    check("and only once", code == 15, (code, data))

    code, data, _ = finish(start(repo, "--once", *gh))
    prs = data.get("prs", [])
    check(
        "--once lists the remembered health and failed check names, and calls no gh",
        code == 0 and prs == [{"slug": "hotel", "url": url, "health": "red", "failed_checks": ["test"]}],
        (code, data),
    )

    write_pr_crew(repo, [("india", "reported", url + "0")])
    with open(fc(repo, "watch-state.json")) as fh:
        st = json.load(fh)
    st["_pr"]["india"] = {"url": url + "0", "checked": 1.0, "fired": None}
    with open(fc(repo, "watch-state.json"), "w") as fh:
        json.dump(st, fh)
    answer(gh_body(checks=RED))
    code, data, _ = loud()
    check("an old _pr entry without health: read as unknown, red fires", code == 16 and data.get("slugs") == ["india"], (code, data))
    check("and it was not reset: no state-reset line", "state-reset" not in [e["event"] for e in log_events(repo)], log_events(repo))

    write_pr_crew(repo, [("juliet", "reported", url + "1")])
    answer(gh_body(state="MERGED", checks=RED))
    code, data, _ = loud()
    check("MERGED with a red check still fires as merged, no health", code == 16 and data.get("evidence", {}).get("juliet") == {"url": url + "1", "state": "MERGED"}, (code, data))
    write_pr_crew(repo, [("kilo", "reported", url + "2")])
    answer(gh_body(state="CLOSED", mergeable="CONFLICTING"))
    code, data, _ = loud()
    check("CLOSED with a conflict still fires as closed, no health", code == 16 and data.get("evidence", {}).get("kilo") == {"url": url + "2", "state": "CLOSED"}, (code, data))


def load_state(repo):
    try:
        with open(fc(repo, "watch-state.json")) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def case_report_window():
    print("\n[report] F9: after a report fired, an edit fires again at most once per settle window")
    sys.path.insert(0, HERE)
    import fc_watch

    def sample(mtime):
        return {"slug": "gamma", "since": None, "state": "working", "head": None, "branch_tip": None, "status_digest": None, "newest_mtime": None, "report": True, "report_mtime": mtime, "pid": None, "pid_alive": None, "pid_stopped": False, "crewmate": "one", "worktree": None}

    st = fc_watch.new_entry(1000.0)
    first = fc_watch.evaluate(None, sample(900.0), st, 1000.0, 900, 300, settle_s=8)
    check("first report fires", [e[0] for e in first] == ["report"], first)
    inside = fc_watch.evaluate(None, sample(990.0), st, 1005.0, 900, 300, settle_s=8)
    check("an edit 5 s after the fire, window 8 s: no second fire", inside == [], inside)
    after = fc_watch.evaluate(None, sample(990.0), st, 1008.5, 900, 300, settle_s=8)
    check("past the window the edit fires once", [e[0] for e in after] == ["report"], after)
    again = fc_watch.evaluate(None, sample(990.0), st, 1030.0, 900, 300, settle_s=8)
    check("and not again for the same file time", again == [], again)


def case_damaged_state():
    print("\n[state] F11: a damaged watch-state.json entry is reset with a log line, never a crash")
    repo = make_repo([("alpha", "ship", "working", True)])
    write_pr_crew(repo, [("alpha", "working", ""), ("delta", "reported", "https://github.com/example/repo/pull/9")])
    with open(fc(repo, "watch-state.json"), "w") as fh:
        json.dump({"alpha": {"last_change": "yesterday"}, "_pr": {"delta": {"url": "https://github.com/example/repo/pull/9", "checked": "soon"}}}, fh)
    missing = ("--gh-command", json.dumps([os.path.join(repo, "no-such-gh-exe")]))
    code, data, text = run(repo, "--max-minutes", "0.02", *missing)
    check("the watcher runs on to timeout instead of crashing", code == 15, (code, text[-200:]))
    resets = sorted(e["slugs"][0] for e in log_events(repo) if e["event"] == "state-reset")
    check("events.log names both damaged entries as state-reset", resets == ["alpha", "delta"], resets)


def case_gh_option_only():
    print("\n[pr] F17: FC_WATCH_GH in the environment no longer replaces gh")
    sys.path.insert(0, HERE)
    import fc_watch

    saved = os.environ.get("FC_WATCH_GH")
    os.environ["FC_WATCH_GH"] = json.dumps(["evil-program"])
    try:
        got = fc_watch.gh_command(None)
    finally:
        if saved is None:
            del os.environ["FC_WATCH_GH"]
        else:
            os.environ["FC_WATCH_GH"] = saved
    check("without --gh-command the environment variable is ignored", got != ["evil-program"], got)
    check("--gh-command takes a JSON list", fc_watch.gh_command(["a", "b"]) == ["a", "b"] and fc_watch.gh_command([]) is None)


def case_two_events():
    print("\n[two events] one sample, two tasks, two different events")
    repo = make_repo([("alpha", "ship", "working", True), ("beta", "ship", "working", True)])
    commit_in(repo, "alpha", "two")
    with open(fc(repo, "pids", "beta.json"), "w") as fh:
        json.dump({"pid": dead_pid()}, fh)
    code, data, _ = run(repo, "--max-minutes", "0.5")
    other = data.get("other", [])
    check("primary is report for alpha, gone for beta rides in 'other'", code == 10 and data.get("slugs") == ["alpha"] and len(other) == 1 and other[0]["event"] == "gone" and other[0]["slugs"] == ["beta"], (code, data))
    check("both are in events.log as two lines", [e["event"] for e in log_events(repo)] == ["report", "gone"])


def case_lock():
    print("\n[lock] a second watcher is refused; a stale lock is replaced; takeover")
    repo = make_repo([("alpha", "ship", "working", True)])
    first = start(repo)
    check("first watcher holds the lock", wait_for(fc(repo, "watch.lock")))
    code, data, _ = run(repo)
    check("second watcher: exit 3, event locked, names the first pid", code == 3 and data.get("event") == "locked" and data.get("pid") == first.pid, (code, data))
    check("first watcher untouched and its lock still there", first.poll() is None and os.path.isfile(fc(repo, "watch.lock")))
    code, data, _ = run(repo, "--once")
    check("--once works beside a running watcher and names its pid", code == 0 and data.get("watcher_pid") == first.pid, (code, data))
    first.kill()
    first.wait()
    check("killed watcher left its lock behind", os.path.isfile(fc(repo, "watch.lock")))
    code, data, _ = run(repo, "--max-minutes", "0.02")
    check("stale lock (dead pid) is replaced: watcher runs to timeout", code == 15, (code, data))
    import fb_wake
    fb_wake.drain(fc(repo, ""), "captain")
    old = start(repo)
    wait_for(fc(repo, "watch.lock"))
    new = start(repo, "--takeover", "--interval", "1", "--max-minutes", "0.05")
    code_old, data_old, _ = finish(old, WAIT_LIMIT)
    code_new, data_new, _ = finish(new)
    check("--takeover: old watcher exits 5 (superseded), fires nothing", code_old == 5 and data_old.get("event") == "superseded", (code_old, data_old))
    check("--takeover: new watcher runs on (timeout 15)", code_new == 15, (code_new, data_new))
    check("superseded is not written to events.log", "superseded" not in [e["event"] for e in log_events(repo)])
    check("--takeover gave back the row the captain was shown: it will be shown again", fb_wake.status(fc(repo, ""))["shown_to"] == {}, fb_wake.status(fc(repo, "")))
    check("every timeout is a queued row", [r["kind"] for r in queue_rows(repo)] == ["timeout", "timeout"], queue_rows(repo))


def case_create_lock():
    print("\n[lock] the lock is created whole, in one step")
    sys.path.insert(0, HERE)
    import fc_watch

    folder = tempfile.mkdtemp(prefix="fcwatch-lock-")
    ROOTS.append(folder)
    path = os.path.join(folder, "watch.lock")
    fc_watch.create_lock(path, {"pid": 11, "interval": 30})
    with open(path, encoding="utf-8") as fh:
        check("new lock holds the full record", json.load(fh) == {"pid": 11, "interval": 30})
    try:
        fc_watch.create_lock(path, {"pid": 22})
        refused = False
    except FileExistsError:
        refused = True
    with open(path, encoding="utf-8") as fh:
        kept = json.load(fh)
    check("a second create is refused and leaves the first record", refused and kept.get("pid") == 11, kept)
    check("no temp file is left behind", sorted(os.listdir(folder)) == ["watch.lock"], os.listdir(folder))


def life_env(tag):
    cfg = tempfile.mkdtemp(prefix="fcwatch-cfg-%s-" % tag)
    ROOTS.append(cfg)
    env = dict(os.environ, CLAUDE_CONFIG_DIR=cfg)
    return cfg, env


def put_fill(cfg, name, when, used=40, tokens=None, size=None):
    folder = os.path.join(cfg, "firstclaude", "fill")
    os.makedirs(folder, exist_ok=True)
    record = {"name": name, "session_id": "s", "used_percentage": used, "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(when))}
    if tokens is not None:
        record["total_input_tokens"] = tokens
        record["context_window_size"] = size
    with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as fh:
        json.dump(record, fh)


def run_env(repo, env, clock, *extra):
    return finish(start(repo, "--interval", "15", "--test-clock", repr(clock), *extra, env=env))


def case_crew_turns_bad():
    print("\n[crew.md turns bad while the watcher runs] exit 4 naming the file or the slug (fixes-review #1, #4)")
    repo = make_repo([("alpha", "ship", "working", True)])
    crew = fc(repo, "crew.md")
    with open(crew, encoding="utf-8") as fh:
        text = fh.read()
    proc = start(repo, "--interval", "1", "--max-minutes", "0.5")
    wait_for(fc(repo, "watch-state.json"))  # the first sample is done
    with open(crew, "wb") as fh:
        fh.write(text.encode("utf-16"))
    code, data, _ = finish(proc, WAIT_LIMIT)
    check("#1: crew.md rewritten as UTF-16 mid-run: exit 4 naming crew.md and UTF-8, not a 30 s timeout",
          code == 4 and "crew.md" in data.get("error", "") and "UTF-8" in data.get("error", ""), (code, data))
    check("#1: the error is in events.log too", "error" in [e.get("event") for e in log_events(repo)], log_events(repo))

    repo = make_repo([("alpha", "ship", "working", True)])
    crew = fc(repo, "crew.md")
    with open(crew, encoding="utf-8") as fh:
        text = fh.read()
    proc = start(repo, "--interval", "1", "--max-minutes", "0.5")
    wait_for(fc(repo, "watch-state.json"))  # the first sample is done
    with open(crew, "w", encoding="utf-8") as fh:
        fh.write(text.replace("| alpha |", "| fix date |"))
    code, data, _ = finish(proc, WAIT_LIMIT)
    check("#4: a row renamed to 'fix date' mid-run: exit 4 naming it, not no-tasks (14)",
          code == 4 and data.get("refused") == ["fix date"], (code, data))


def case_crew_vanishes():
    print("\n[crew.md vanishes while the watcher runs] exit 4 after a few failed reads in a row, one failed read is tolerated")
    repo = make_repo([("alpha", "ship", "working", True)])
    crew = fc(repo, "crew.md")
    proc = start(repo, "--interval", "1", "--max-minutes", "0.5")
    wait_for(fc(repo, "watch-state.json"))  # the first sample is done
    os.remove(crew)
    code, data, _ = finish(proc, WAIT_LIMIT)
    check("crew.md deleted mid-run: exit 4 naming crew.md, not a 30 s timeout",
          code == 4 and "crew.md" in data.get("error", ""), (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    crew = fc(repo, "crew.md")
    proc = start(repo, "--interval", "1", "--max-minutes", "0.5")
    wait_for(fc(repo, "watch-state.json"))
    with open(crew, "w", encoding="utf-8") as fh:
        fh.write("# Crew\n\nnothing here any more\n")
    code, data, _ = finish(proc, WAIT_LIMIT)
    check("crew.md without a Tasks table mid-run: exit 4 naming the Tasks table, not a 30 s timeout",
          code == 4 and "Tasks table" in data.get("error", ""), (code, data))
    check("the error is in events.log too", "error" in [e.get("event") for e in log_events(repo)], log_events(repo))

    repo = make_repo([("alpha", "ship", "working", True)])
    crew = fc(repo, "crew.md")
    proc = start(repo, "--interval", "1", "--max-minutes", "0.1")
    wait_for(fc(repo, "watch-state.json"))
    os.rename(crew, crew + ".away")
    time.sleep(0.3)  # at most one sample falls in the gap
    os.rename(crew + ".away", crew)
    code, data, _ = finish(proc, WAIT_LIMIT)
    check("one failed read: tolerated, the watcher runs on to its timeout (15)", code == 15, (code, data))


def case_slug_paths():
    print("\n[slug paths] a slug outside the rule never becomes a path (fixes-review, still open)")
    sys.path.insert(0, HERE)
    import fc_watch

    folder = tempfile.mkdtemp(prefix="fcwatch-slug-")
    ROOTS.append(folder)
    fc_dir = os.path.join(folder, "proj", ".firstclaude")
    for sub in ("waits", "pids", "reports"):
        os.makedirs(os.path.join(fc_dir, sub))
    now = time.time()
    with open(os.path.join(folder, "proj", "precious.json"), "w", encoding="utf-8") as fh:
        json.dump({"declared": now - 60, "until": now + 600, "reason": "planted", "pid": os.getpid()}, fh)
    with open(os.path.join(folder, "proj", "precious.md"), "w", encoding="utf-8") as fh:
        fh.write("planted\n")
    check("read_wait('../../precious') refuses before the path: (None, True), the planted file unread",
          fc_watch.read_wait(fc_dir, "../../precious", now) == (None, True), fc_watch.read_wait(fc_dir, "../../precious", now))
    check("read_pid_record('../../precious') refuses: None", fc_watch.read_pid_record(fc_dir, "../../precious") is None)
    life = fc_watch.signs_of_life(os.path.join(folder, "proj"), fc_dir, {"task": "../../precious", "kind": "scout", "crewmate": "-", "time": "2026-01-01 00:00"})
    check("signs_of_life for '../../precious' reads no report outside reports/", life["signs"]["report"] is None, life["signs"])



def case_ascii_digits():
    print("\n[digits] ASCII digits only in a Time cell, the wait-cap and the lock interval (fixes-review #9)")
    sys.path.insert(0, HERE)
    import fc_watch

    check("a Time cell in Arabic-Indic digits has no Since", fc_watch.row_since({"time": "\u0662\u0660\u0662\u0666-12-08 11:00"}) is None)
    check("a Time cell in ASCII digits still has one", fc_watch.row_since({"time": "2026-12-08 11:00"}) is not None)
    folder = tempfile.mkdtemp(prefix="fcwatch-digits-")
    ROOTS.append(folder)
    with open(os.path.join(folder, "config.md"), "w", encoding="utf-8") as fh:
        fh.write("| Setting | Value |\n|---|---|\n| wait-cap | \u0663\u0660 |\n")
    check("a wait-cap in Arabic-Indic digits is the default", fc_watch.wait_cap_minutes(folder) == fc_watch.WAIT_CAP_MIN, fc_watch.wait_cap_minutes(folder))
    check("a lock interval in Arabic-Indic digits is damaged", fc_watch.lock_interval({"interval": "\u0663\u0660"}) is None)


def case_signs_of_life():
    print("\n[signs of life] a crewmate the user opened: no pid record, signs from fill, commits, files, report")
    later = time.time() + 3 * 3600
    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("a")
    code, data, _ = run_env(repo, env, later, "--max-minutes", "1")
    ev = data.get("evidence", {}).get("alpha", {})
    check("every sign three hours old: stalled at once, not 15 watcher minutes later",
          code == 11 and ev.get("signs", {}).get("commit", 0) >= 170 and ev.get("signs", {}).get("fill") is None, (code, data))
    check("the evidence lists each sign's age in minutes (commit, files, report, fill, session)", sorted(ev.get("signs", {})) == ["commit", "files", "fill", "report", "session"], ev)

    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("b")
    run_env(repo, env, later - 40 * 60, "--max-minutes", "1", "--interval", "60")
    put_fill(cfg, "one", later - 60)
    code, data, _ = run_env(repo, env, later, "--max-minutes", "10", "--interval", "300", "--long-running", "0")
    check("watched quiet for 40 minutes, but a fill record one minute old: not stalled for the next 10 minutes (timeout)", code == 15, (code, data))
    code, data, _ = run_env(repo, env, later + 30 * 60, "--max-minutes", "30")
    check("the same fill record half an hour later: stalled", code == 11, (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("c")
    touched = os.path.join(wt(repo, "alpha"), "draft.txt")
    with open(touched, "w") as fh:
        fh.write("x\n")
    run_env(repo, env, later - 40 * 60, "--max-minutes", "1", "--interval", "60")
    os.utime(touched, (later - 120, later - 120))
    code, data, _ = run_env(repo, env, later, "--max-minutes", "12", "--interval", "240", "--long-running", "0")
    check("no fill record, an uncommitted file two minutes old: alive (timeout)", code == 15, (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("d")
    run_env(repo, env, later - 40 * 60, "--max-minutes", "1", "--interval", "60")
    commit_env = dict(env, GIT_COMMITTER_DATE="@%d +0000" % int(later - 60), GIT_AUTHOR_DATE="@%d +0000" % int(later - 60))
    subprocess.run(["git", "-C", wt(repo, "alpha"), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], env=commit_env, check=True)
    code, data, _ = run_env(repo, env, later + 60, "--max-minutes", "12", "--interval", "240")
    check("a commit on the branch two minutes old: alive, no stall (it may report the commit)", code in (10, 15), (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("e")
    write_wait(repo, "alpha", later - 60, later + 3600)
    code, data, _ = run_env(repo, env, later, "--max-minutes", "20", "--interval", "300")
    check("old signs but a declared wait: the wait wins (timeout)", code == 15, (code, data))

    repo = make_repo([("look", "scout", "working", False)])
    cfg, env = life_env("f")
    put_fill(cfg, "one", later - 3 * 3600)
    code, data, _ = run_env(repo, env, later, "--max-minutes", "1")
    ev = data.get("evidence", {}).get("look", {})
    check("a scout without a worktree, its fill three hours old: stalled", code == 11 and ev.get("signs", {}).get("fill", 0) >= 170, (code, data))
    repo = make_repo([("look", "scout", "working", False)])
    cfg, env = life_env("busy-scout")
    put_fill(cfg, "one", later - 3 * 3600)
    put_session(cfg, "one", "sid-scout", [{"type": "assistant", "message": {"content": [{"type": "text", "text": "running the test"}]}}])
    transcript = os.path.join(cfg, "projects", "C--x", "sid-scout.jsonl")
    os.utime(transcript, (later - 60, later - 60))
    code, data, _ = run_env(repo, env, later, "--max-minutes", "10", "--interval", "60")
    check("a scout without a worktree whose session wrote a minute ago is busy, not stalled (timeout)", code == 15, (code, data))
    os.utime(transcript, (later - 20 * 60, later - 20 * 60))
    code, data, _ = run_env(repo, env, later + 5 * 60, "--max-minutes", "1")
    check("the same scout once its session is 25 minutes quiet: stalled", code == 11, (code, data))
    repo = make_repo([("look", "scout", "working", False)])
    cfg, env = life_env("g")
    code, data, _ = run_env(repo, env, later, "--max-minutes", "20", "--interval", "300")
    check("a scout with no sign at all: unknown, never stalled (timeout)", code == 15, (code, data))

    repo = make_repo([("alpha", "ship", "working", True)])
    cfg, env = life_env("h")
    git(repo, "worktree", "remove", "--force", wt(repo, "alpha"))
    code, data, _ = run_env(repo, env, later, "--max-minutes", "1")
    ev = data.get("evidence", {}).get("alpha", {})
    check("the worktree is gone, the branch three hours old: stalled, worktree_missing", code == 11 and ev.get("worktree_missing") is True, (code, data))


def case_review2():
    print("\n[review 2] encodings, a BOM, a slug outside the rule, a damaged lock")
    repo = make_repo([("alpha", "ship", "working", True)])
    crew = fc(repo, "crew.md")
    with open(crew, encoding="utf-8") as fh:
        text = fh.read()
    with open(crew, "wb") as fh:
        fh.write(text.encode("utf-16"))
    proc = subprocess.run([sys.executable, WATCH, "--once", "--repo", repo], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = proc.stdout.decode("utf-8", "replace").strip()
    data = json.loads(out.splitlines()[-1]) if out else {}
    check("#18: --once on a UTF-16 crew.md: exit 4, an error naming UTF-16, no traceback",
          proc.returncode == 4 and "UTF-16" in data.get("error", "") and b"Traceback" not in proc.stderr, (proc.returncode, out, proc.stderr[-200:]))
    with open(crew, "wb") as fh:
        fh.write(text.replace("| one |", "| J\u00fcrgen |").encode("latin-1"))
    proc = subprocess.run([sys.executable, WATCH, "--once", "--repo", repo], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = proc.stdout.decode("utf-8", "replace").strip()
    data = json.loads(out.splitlines()[-1]) if out else {}
    check("#18: --once on a Latin-1 crew.md: exit 4, an error naming UTF-8", proc.returncode == 4 and "UTF-8" in data.get("error", ""), (proc.returncode, out, proc.stderr[-200:]))
    proc = start(repo, "--interval", "15", "--test-clock", repr(time.time()), "--max-minutes", "0.5")
    code, data, _ = finish(proc)
    check("#18: the watcher on a Latin-1 crew.md stops cleanly: exit 4, an error naming UTF-8", code == 4 and "UTF-8" in data.get("error", ""), (code, data))

    tasks_only = text[text.index("# Tasks"):]
    with open(crew, "wb") as fh:
        fh.write(b"\xef\xbb\xbf" + tasks_only.encode("utf-8"))
    code, data, _ = run(repo, "--once")
    check("#19: a crew.md opening with a BOM and # Tasks: the task is sampled", code == 0 and [t["slug"] for t in data.get("tasks", [])] == ["alpha"], (code, data))

    with open(crew, "w", encoding="utf-8") as fh:
        fh.write(text.replace("| alpha |", "| ../crew |"))
    code, data, _ = run(repo, "--once")
    check("#20 / fixes-review #4: --once on a slug outside the rule: exit 4, not sampled, named as refused",
          code == 4 and data.get("tasks") == [] and data.get("refused") == ["../crew"], (code, data))
    code, data, _ = run(repo, "--max-minutes", "0.02")
    check("#20 / fixes-review #4: the watcher refuses at start: exit 4 naming the slug, never a report",
          code == 4 and data.get("refused") == ["../crew"] and "../crew" in data.get("error", ""), (code, data))
    with open(crew, "w", encoding="utf-8") as fh:
        fh.write(text.replace("| alpha |", "| fix date |"))
    code, data, _ = run(repo, "--max-minutes", "0.02")
    check("fixes-review #4: a hand-typed 'fix date' row: exit 4 naming it, not no-tasks (14)",
          code == 4 and data.get("refused") == ["fix date"], (code, data))

    with open(crew, "w", encoding="utf-8") as fh:
        fh.write(text)
    with open(fc(repo, "watch.lock"), "w", encoding="utf-8") as fh:
        json.dump({"pid": os.getpid(), "interval": "abc", "started": "x"}, fh)
    code, data, raw = run(repo, "--once")
    check("#21: --once beside a lock with a damaged interval: exit 0, no traceback", code == 0, (code, raw[-200:]))
    code, data, _ = run(repo, "--max-minutes", "0.02")
    check("#21: a lock with a damaged interval is stale: the watcher takes it and runs to timeout", code == 15, (code, data))
    check("#21: and events.log notes the damaged lock", any(e.get("event") == "note" and "lock" in e.get("note", "") for e in log_events(repo)), log_events(repo))


def case_help():
    print("\n[help] --help works")
    out = subprocess.run([sys.executable, WATCH, "--help"], stdout=subprocess.PIPE)
    check("exit 0 and lists the exit codes", out.returncode == 0 and b"never-started" in out.stdout)


def cleanup():
    def on_error(func, path, exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError:
            pass

    for root in ROOTS:
        shutil.rmtree(root, onerror=on_error)


def case_timers():
    print("\n[check] fb_watch_ticks.py: a reminder, idle work, and a watcher that stays for them")
    old = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 7200))
    repo = make_repo([("done", "ship", "landed", True)])
    with open(fc(repo, "decisions.md"), "w", encoding="utf-8") as fh:
        fh.write("# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n| D1 | %s | done | q | open |  |  |\n" % old)
    with tempfile.TemporaryDirectory(prefix="fcwatch-timers-") as home:
        before = {name: os.environ.get(name) for name in ("FIRSTBOAT_HOME", "FC_HOME")}
        os.environ.update(FIRSTBOAT_HOME=home, FC_HOME=os.path.join(home, "crew"))
        try:
            check("without the file: no-tasks, as before", run(repo)[0] == 14 and not os.path.exists(fc(repo, ".open-decision-reminders")))
            os.remove(fc(repo, "wake-queue.tsv"))
            os.makedirs(os.path.join(home, "config"))
            open(os.path.join(home, "config", "open-decision-reminders"), "w").close()
            code, data, _ = run(repo)
            lines = data.get("evidence", {}).get("lines", [])
            check("exit 23, event check, the overdue decision", code == 23 and data.get("event") == "check" and data.get("slugs") == []
                  and len(lines) == 1 and lines[0].startswith("check: open decision overdue: done key=D1 age=72")
                  and data["evidence"].get("keys") == ["open-decision:done:D1"], (code, data))
            check("one row in the queue, one line in events.log", [(row["kind"], row["key"]) for row in queue_rows(repo)] == [("check", "open-decision:done:D1")]
                  and log_events(repo)[-1]["event"] == "check", queue_rows(repo))
            code, data, _ = run(repo, "--max-minutes", "10")
            check("told: the watcher stays for the open decision and ends with timeout", code == 15, (code, data))
            code, data, _ = run(repo)
            check("half an hour later it is told again", code == 23 and "key=D1" in data["evidence"]["lines"][0], (code, data))
            os.remove(os.path.join(home, "config", "open-decision-reminders"))
            open(os.path.join(home, "config", "progress-sweep"), "w").close()
            crew = "# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n"
            for state, wanted in (("landed", 14), ("orphaned", 15)):
                with open(fc(repo, "crew.md"), "w", encoding="utf-8") as fh:
                    fh.write(crew + "| lost | ship | one |  |  | %s | 2026-01-01 10:00 |  |\n" % state)
                check("a task that is %s: %s" % (state, wanted), run(repo, "--max-minutes", "5")[0] == wanted)
            code, data, _ = run(repo, clock=time.time() + 7200)
            check("a heartbeat later: the orphan", code == 23 and data["evidence"]["lines"] == ["check: progress-orphan lost worker-dead"], (code, data))
        finally:
            for name, value in before.items():
                os.environ.pop(name, None) if value is None else os.environ.update({name: value})


def main():
    started = time.time()
    print("fc_watch.py under test: %s" % WATCH)
    print("python %s on %s" % (sys.version.split()[0], sys.platform))
    try:
        case_help()
        case_once()
        case_no_tasks_and_errors()
        case_report_commit_and_restart()
        case_report_before_first_watch()
        case_late_task_base()
        case_long_running()
        case_slow_task()
        case_low_memory()
        case_report_file()
        case_sheet()
        case_sheet_quoted()
        case_sheet_none()
        case_stalled()
        case_held_while_away()
        case_wait()
        case_wait_cap()
        case_wait_script()
        case_wait_report()
        case_wait_seen()
        case_wait_broken()
        case_old_report()
        case_never_started()
        case_gone()
        case_fix_sent_back()
        case_pid_record()
        case_handed_on()
        case_report_refire()
        case_dialog()
        case_dialog_before_working()
        case_note()
        case_home()
        case_pr()
        case_health_pure()
        case_pr_health()
        case_full_shape()
        case_scout_by_kind()
        case_report_window()
        case_damaged_state()
        case_gh_option_only()
        case_two_events()
        case_lock()
        case_create_lock()
        case_review2()
        case_signs_of_life()
        case_ascii_digits()
        case_slug_paths()
        case_crew_turns_bad()
        case_crew_vanishes()
        case_timers()
    finally:
        cleanup()
    print("\n%d failed, %.0f s" % (len(FAILS), time.time() - started))
    for label in FAILS:
        print("FAILED: " + label)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
