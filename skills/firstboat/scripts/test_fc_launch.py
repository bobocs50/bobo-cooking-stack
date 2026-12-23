#!/usr/bin/env python3
"""test_fc_launch.py - offline checks for fc_launch.py. Run: python test_fc_launch.py

Starts no Claude session and opens no terminal. The one real process it starts
is a sleeping Python child behind the check-in wrapper, to prove status and stop.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_launch as fc  # noqa: E402

SCRIPT = os.path.join(HERE, "fc_launch.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail else ""))
    if not condition:
        FAILED.append(label)


def refused(label, code, call):
    try:
        call()
    except fc.LaunchError as error:
        check(label, error.code == code, "exit %d: %s" % (error.code, error.message[:70]))
        return
    check(label, False, "no refusal")


def make_worktree(state, path):
    """A real linked worktree of the repo that holds the state dir: a launch of claude registers it as trusted first."""
    repo = os.path.dirname(state)
    for args in (["init", "-q", "-b", "main", repo], ["-C", repo, "commit", "-q", "--allow-empty", "-m", "init"],
                 ["-C", repo, "worktree", "add", "-q", "-b", "fc/" + os.path.basename(path), path]):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + args,
                       stdin=subprocess.DEVNULL, capture_output=True, check=True)


def which_from(table):
    return lambda name: table.get(name)


def test_commands():
    print("-- command construction per platform")
    inner = fc.build_inner_argv("PY", "S.py", "/st", "t1")
    check("inner command is the wrapper and holds no prompt text", inner == ["PY", "S.py", "_run", "--state", "/st", "--slug", "t1"])

    found = fc.find_terminals("win32", which_from({"wt": "C:/x/wt.exe"}), {})
    check("windows: wt on PATH comes first, console window is the fallback", found == [("windows-terminal", "C:/x/wt.exe"), ("console-window", None)])
    found = fc.find_terminals("win32", which_from({}), {"LOCALAPPDATA": "C:/L"}, exists=lambda p: True)
    check("windows: wt found under LOCALAPPDATA/Microsoft/WindowsApps", found[0][0] == "windows-terminal" and found[0][1].replace("\\", "/") == "C:/L/Microsoft/WindowsApps/wt.exe", found[0][1])
    found = fc.find_terminals("win32", which_from({}), {"LOCALAPPDATA": "C:/L"}, exists=lambda p: False)
    check("windows: without wt only the console window is left", found == [("console-window", None)])
    argv = fc.build_terminal_argv("windows-terminal", "wt.exe", inner, "C:/w t", "fc-t1")
    check("windows: wt opens a new tab in the worktree", argv == ["wt.exe", "-w", "0", "new-tab", "--title", "fc-t1", "-d", "C:/w t"] + inner)
    check("windows: console window has no argv of its own", fc.build_terminal_argv("console-window", None, inner, "C:/w", "n") is None)

    found = fc.find_terminals("darwin", which_from({"osascript": "/usr/bin/osascript"}), {})
    check("macos: Terminal.app through osascript", found == [("terminal-app", "/usr/bin/osascript")])
    argv = fc.build_terminal_argv("terminal-app", "/usr/bin/osascript", ["py", "s p.py", "_run"], '/w "t"', "n")
    check("macos: do script with the path quoted for sh and for AppleScript", argv[0] == "/usr/bin/osascript" and argv[2] == 'tell application "Terminal" to do script "cd \'/w \\"t\\"\' && exec py \'s p.py\' _run"', argv[2])
    check("macos: no osascript, no terminal", fc.find_terminals("darwin", which_from({}), {}) == [])

    table = {"konsole": "/usr/bin/konsole", "xterm": "/usr/bin/xterm"}
    found = fc.find_terminals("linux", which_from(table), {"DISPLAY": ":0"})
    check("linux: first terminal found in the fixed order", found[0] == ("konsole", "/usr/bin/konsole") and found[1][0] == "xterm")
    check("linux: no display, no terminal", fc.find_terminals("linux", which_from(table), {}) == [])
    check("linux: gnome-terminal argv", fc.build_terminal_argv("gnome-terminal", "g", inner, "/w", "n") == ["g", "--working-directory", "/w", "--title", "n", "--"] + inner)
    check("linux: konsole argv", fc.build_terminal_argv("konsole", "k", inner, "/w", "n") == ["k", "--workdir", "/w", "-e"] + inner)
    check("linux: xterm argv", fc.build_terminal_argv("xterm", "x", inner, "/w", "n") == ["x", "-T", "n", "-e"] + inner)
    check("linux: x-terminal-emulator argv", fc.build_terminal_argv("x-terminal-emulator", "x", inner, "/w", "n") == ["x", "-e"] + inner)

    print("-- the claude command")
    prompt = fc.build_prompt("/b/t1.md", "/w")
    check("prompt names the brief and the worktree", "/b/t1.md" in prompt and "/w" in prompt)
    check("prompt keeps the crewmate in the worktree except the brief's one report file", "Work only in this worktree: /w, except the one report file your brief names." in prompt, prompt)
    check("prompt has no shell-special characters", not any(c in prompt for c in '`"&%|<>^'))
    again = fc.build_prompt("/b/t1.md", "/w", relaunch=True)
    check("relaunch prompt adds git log and git status first", "git log" in again and "git status" in again and again.startswith(prompt))
    argv = fc.build_claude_argv("claude", "fc-t1", prompt)
    check("claude argv: name, then the prompt, nothing else", argv == ["claude", "--name", "fc-t1", prompt])
    check("no permission flag unless asked", not any("permission" in a for a in argv[:-1]))
    argv = fc.build_claude_argv("claude", "n", "p", permission_mode="acceptEdits", continue_session=True)
    check("permission mode and --continue are passed when asked", argv == ["claude", "--name", "n", "--permission-mode", "acceptEdits", "--continue", "p"])
    for mode in ("bypassPermissions", "dontAsk", "nonsense"):
        refused("permission mode %s is refused" % mode, fc.EXIT_BAD_INPUT, lambda m=mode: fc.build_claude_argv("claude", "n", "p", permission_mode=m))
    argv = fc.build_claude_argv("claude", "n", "p", "plan", False, "opus")
    check("a model is passed as --model after the permission mode", argv == ["claude", "--name", "n", "--permission-mode", "plan", "--model", "opus", "p"], argv)
    for model in ("sonnet", "opus", "fable"):
        check("model %s is accepted" % model, "--model" in fc.build_claude_argv("claude", "n", "p", model=model))
    refused("a model claude does not take is refused", fc.EXIT_BAD_INPUT, lambda: fc.build_claude_argv("claude", "n", "p", model="gpt-9"))
    tmpbrief = os.path.join(tempfile.mkdtemp(prefix="fcmodel"), "b.md")
    open(tmpbrief, "w").write("# t\n\nKind: scout\nModel: fable\nReport to: m\n")
    check("the model is read from the brief's header", fc.brief_model(tmpbrief) == "fable")
    open(tmpbrief, "w").write("# t\n\nKind: ship\n")
    check("a brief without a model line gives none", fc.brief_model(tmpbrief) is None)
    open(tmpbrief, "w").write("# t\n\nModel: opus\nEffort: high\n\n## The ask\nModel: fable\n")
    check("the effort is read from the header too", fc.brief_model(tmpbrief, fc.EFFORT_LINE) == "high")
    open(tmpbrief, "w").write("# t\n\nKind: ship\n\n## The ask\nEffort: max\n")
    check("a line of the ask is no header", fc.brief_model(tmpbrief, fc.EFFORT_LINE) is None)
    argv = fc.build_claude_argv("claude", "n", "p", None, False, "opus", "high")
    check("an effort is passed as --effort after the model", argv == ["claude", "--name", "n", "--model", "opus", "--effort", "high", "p"], argv)
    refused("an effort claude does not take is refused", fc.EXIT_BAD_INPUT, lambda: fc.build_claude_argv("claude", "n", "p", effort="ultra"))


def test_refusal_routes():
    print("-- the refusal: every route to a permission-skipping session (pure function calls)")

    def accepts(argv):
        try:
            fc.check_argv(argv)
            return True
        except fc.LaunchError:
            return False

    sleeper = '"%s" -c "import time; time.sleep(60)"' % sys.executable
    check("accepted: python stand-in, parsed without a shell", accepts(fc.parse_command(sleeper)) and fc.parse_command(sleeper) == [sys.executable, "-c", "import time; time.sleep(60)"])
    check("accepted: cmd /c echo smoke test", accepts(fc.parse_command("cmd /c echo hello")))
    check("accepted: claude with exactly the launcher's flags", accepts(["claude", "--name", "fc-t1", "--permission-mode", "plan", "--continue", "do the task"]))
    built = fc.build_claude_argv("C:/x/claude.exe", "fc-t1", fc.build_prompt("C:/b/t1.md", "C:/w"), "acceptEdits", True)
    check("accepted: the argv build_claude_argv writes", accepts(built))
    check("accepted: --model with a known alias", accepts(["claude", "--name", "n", "--model", "opus", "do it"]))
    check("accepted: --effort with a known level", accepts(["claude", "--name", "n", "--effort", "xhigh", "do it"]))
    check("refused: --effort with an unknown level", not accepts(["claude", "--name", "n", "--effort", "ultra", "do it"]))
    check("refused: --model with an unknown name", not accepts(["claude", "--name", "n", "--model", "gpt-9", "do it"]))
    shell_routes = (
        'claude --dangerously-skip-"permissions"',
        "claude --dangerously-skip-perm^issions",
        "claude $FC_FLAGS",
        "claude %FC_FLAGS%",
        "sh run-claude.sh",
        "run-claude.bat",
        "pwsh -c claude",
        "node claude.js",
        'python -c "pass" | claude',
        "cmd /c claude --dangerously-skip-permissions",
        "cmd /c echo hi & claude",
        "python -c \"import os; os.system('claude --dangerously-skip-permissions')\"",
        "python -c \"import os; os.system('claude --permission-mode bypassPermissions')\"",
    )
    for route in shell_routes:
        check("F2 refused (no shell): %s" % route, not accepts(fc.parse_command(route)))
    claude_routes = (
        "claude --settings s.json",
        "claude --permission-prompts none",
        "claude --mcp-config m.json",
        "claude --plugin-dir p",
        "claude --agents a.json",
        "claude --model x",
        "claude --permission-mode=bypassPermissions",
        "claude --permission-mode dontAsk",
        "claude --allow-dangerously-skip-permissions",
        "claude --name fc-t1 --name --dangerously-skip-permissions",
        "claude first-positional --continue",
    )
    for route in claude_routes:
        check("F3 refused (claude allow-list): %s" % route, not accepts(fc.parse_command(route)))
    for bad in ("--dangerously-skip-permissions", "x; new-tab cmd", "-x", "a b", ""):
        refused("F4 refused session name %r" % bad, fc.EXIT_BAD_INPUT, lambda b=bad: fc.validate_name(b))
    fc.validate_name("fc-t1.v2_a")
    check("F4 accepted: a slug-like name", True)


def test_run_checks(tmp):
    print("-- F1: _run repeats every check on the record before anything starts (Popen faked)")
    state = os.path.join(tmp, "run", ".firstclaude")
    work = os.path.join(tmp, "runwork")
    os.makedirs(work)
    calls = []

    class FakeChild:
        pid = 424242

        def wait(self):
            return 0

    def fake_popen(*args, **kwargs):
        calls.append((args, kwargs))
        return FakeChild()

    real_popen, real_probe, cwd = fc.subprocess.Popen, fc.probe, os.getcwd()
    fc.subprocess.Popen = fake_popen
    fc.probe = lambda pid: (True, "token")
    try:
        cases = (
            ("t8", {"argv": ["C:/no/claude.exe", "--dangerously-skip-permissions", "p"], "command": None}),
            ("t9", {"argv": None, "command": "claude --permission-mode bypassPermissions"}),
            ("t10", {"argv": ["C:/no/claude.exe", "--name", "--dangerously-skip-permissions", "p"], "command": None}),
            ("t11", {"argv": None, "command": "cmd /c echo hi & claude"}),
        )
        for slug, fields in cases:
            fc.write_record(state, slug, dict(fields, slug=slug, worktree=work))
            code = fc.run_wrapper(state, slug, pause=0)
            left = fc.read_record(state, slug)
            check("_run refuses a tampered %s record: exit 2, error recorded, nothing started" % ("argv" if fields["argv"] else "command"), code == fc.EXIT_BAD_INPUT and calls == [] and str(left.get("error", "")).startswith("refused") and left.get("ended"), "%s %s %s" % (code, calls, left.get("error")))
        fc.write_record(state, "t12", {"slug": "t12", "worktree": work, "argv": None, "command": '"%s" -c "pass"' % sys.executable})
        code = fc.run_wrapper(state, "t12", pause=0)
        args, kwargs = calls[0] if calls else ((None,), {})
        check("_run starts an allowed command as an argv list, never through a shell", code == 0 and args[0] == [sys.executable, "-c", "pass"] and kwargs.get("shell") is False, "%s %s" % (args, kwargs))
        check("_run recorded the child pid", fc.read_record(state, "t12").get("child_pid") == 424242)
    finally:
        fc.subprocess.Popen, fc.probe = real_popen, real_probe
        os.chdir(cwd)


def test_stop_failed(tmp):
    print("-- F7: a failed stop takes its mark back, so a later death still reads as gone")
    state = os.path.join(tmp, "stopfail", ".firstclaude")
    fc.write_record(state, "t13", {"slug": "t13", "worktree": tmp, "pid": os.getpid(), "pid_token": fc.probe(os.getpid())[1], "child_pid": None})
    real_kill, real_wait = fc.kill_tree, fc.wait_gone
    fc.kill_tree = lambda pid, force=False: "not killed (test)"
    fc.wait_gone = lambda record, seconds: False
    try:
        refused("stop that cannot end the process exits 6", fc.EXIT_STOP_FAILED, lambda: fc.stop(state, "t13"))
    finally:
        fc.kill_tree, fc.wait_gone = real_kill, real_wait
    left = fc.read_record(state, "t13")
    check("stop_requested is cleared and stop_failed recorded", not left.get("stop_requested") and bool(left.get("stop_failed")), str(left))


def test_records(tmp):
    print("-- pid record")
    state = os.path.join(tmp, ".firstclaude")
    data = {"slug": "t1", "pid": 123, "worktree": "/w", "argv": ["claude", "x y"]}
    fc.write_record(state, "t1", data)
    check("record round-trip", fc.read_record(state, "t1") == data)
    check("record lives at pids/<slug>.json", os.path.isfile(os.path.join(state, "pids", "t1.json")))
    check("missing record reads as None", fc.read_record(state, "nope") is None)
    check("update keeps the other fields", fc.update_record(state, "t1", {"pid": 5}) == dict(data, pid=5))

    print("-- status")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    time.sleep(0.3)
    check("a dead pid is gone", fc.state_of({"pid": dead.pid}) == "gone")
    check("no pid on record is unknown", fc.state_of({"pid": None}) == "unknown")
    alive, token = fc.probe(os.getpid())
    check("this process is alive and has a start-time token", alive is True and bool(token), str(token))
    check("live pid with the right token is alive", fc.state_of({"pid": os.getpid(), "pid_token": token}) == "alive")
    check("live pid with another token is gone (reused pid)", fc.state_of({"pid": os.getpid(), "pid_token": "other"}) == "gone")
    check("a record marked ended is gone", fc.state_of({"pid": os.getpid(), "ended": "x"}) == "gone")


def test_refusals(tmp):
    print("-- refusals")
    state = os.path.join(tmp, "refuse", ".firstclaude")
    work = os.path.join(tmp, "work")
    other = os.path.join(tmp, "other")
    make_worktree(state, work)
    os.makedirs(other)
    brief = os.path.join(tmp, "brief.md")
    open(brief, "w").write("# t\n")
    opened = []

    def never(terminal, argv, inner, worktree):
        opened.append(terminal)
        return "test: refused to open"

    refused("stop without a record", fc.EXIT_NO_RECORD, lambda: fc.stop(state, "t2"))
    refused("status without a record", fc.EXIT_NO_RECORD, lambda: fc.status(state, "t2"))
    refused("relaunch without a record", fc.EXIT_NO_RECORD, lambda: fc.relaunch(state, "t2"))
    refused("spawn with a missing worktree", fc.EXIT_BAD_INPUT, lambda: fc.spawn(state, "t2", work + "-no", brief, opener=never))
    refused("spawn with a missing brief", fc.EXIT_BAD_INPUT, lambda: fc.spawn(state, "t2", work, brief + "-no", opener=never))
    refused("spawn with a bad slug", fc.EXIT_BAD_INPUT, lambda: fc.spawn(state, "../x", work, brief, opener=never))
    refused("spawn with no terminal on the platform", fc.EXIT_NO_TERMINAL, lambda: fc.spawn(state, "t2", work, brief, platform="linux", which=which_from({}), env={}, opener=never))
    check("nothing was opened so far", opened == [])
    refused("spawn when every terminal fails to open", fc.EXIT_NO_TERMINAL, lambda: fc.spawn(state, "t2", work, brief, platform="win32", which=which_from({"wt": "wt.exe"}), env={}, opener=never))
    check("both windows terminals were tried in order", opened == ["windows-terminal", "console-window"], str(opened))
    left = fc.read_record(state, "t2")
    check("the failed launch is on record with no pid", left["pid"] is None and "refused to open" in left["error"])
    refused("stop with a record but no pid", fc.EXIT_STOP_FAILED, lambda: fc.stop(state, "t2"))
    refused("spawn that opens but never checks in is unconfirmed", fc.EXIT_UNCONFIRMED, lambda: fc.spawn(state, "t3", work, brief, platform="linux", which=which_from({"xterm": "xterm"}), env={"DISPLAY": ":0"}, opener=lambda *a: None, check_in_seconds=0.6))
    for bad in ("--dangerously-skip-permissions", "x; new-tab cmd"):
        refused("F4 spawn with session name %r is refused before any terminal" % bad, fc.EXIT_BAD_INPUT, lambda b=bad: fc.spawn(state, "t2", work, brief, name=b, opener=never))
    refused("spawn for a slug recorded with another worktree", fc.EXIT_CONFLICT, lambda: fc.spawn(state, "t2", other, brief, opener=never))
    fc.write_record(state, "t4", {"slug": "t4", "worktree": work, "pid": os.getpid(), "pid_token": fc.probe(os.getpid())[1]})
    refused("spawn for a slug with a live session", fc.EXIT_CONFLICT, lambda: fc.spawn(state, "t4", work, brief, opener=never))

    for bad in (
        "claude --dangerously-skip-permissions",
        "claude --allow-dangerously-skip-permissions",
        "claude --permission-mode bypassPermissions",
        "claude --permission-mode dontAsk",
        "claude --allowedTools Bash",
        "claude --allowed-tools Edit",
        "claude --permission-prompt-tool x",
    ):
        refused("command override refused: %s" % bad.split(" ", 1)[1], fc.EXIT_BAD_INPUT, lambda b=bad: fc.spawn(state, "t6", work, brief, command=b, opener=never))
    check("a refused override opened nothing", opened == ["windows-terminal", "console-window"], str(opened))
    check("a refused override wrote no record", fc.read_record(state, "t6") is None)
    env = dict(os.environ, FC_LAUNCH_COMMAND="claude --dangerously-skip-permissions")
    done = subprocess.run([sys.executable, SCRIPT, "spawn", "--slug", "zz", "--state", state, "--worktree", work, "--brief", brief], capture_output=True, text=True, env=env)
    check("cli: FC_LAUNCH_COMMAND with a skipping flag exits 2, launched false", done.returncode == 2 and json.loads(done.stdout)["launched"] is False, done.stdout.strip())

    done = subprocess.run([sys.executable, SCRIPT, "stop", "--slug", "zz", "--state", state], capture_output=True, text=True)
    line = json.loads(done.stdout)
    check("cli: stop without a record exits 5 with one JSON line", done.returncode == 5 and line["exit"] == 5, done.stdout.strip())
    done = subprocess.run([sys.executable, SCRIPT, "spawn", "--slug", "zz", "--state", state, "--worktree", work + "-no", "--brief", brief], capture_output=True, text=True)
    check("cli: failed spawn says launched false", done.returncode == 2 and json.loads(done.stdout)["launched"] is False, done.stdout.strip())
    done = subprocess.run([sys.executable, SCRIPT, "--help"], capture_output=True, text=True)
    check("cli: --help works and hides _run", done.returncode == 0 and "relaunch" in done.stdout and "_run" not in done.stdout)


def test_wrapper(tmp):
    print("-- wrapper, status, stop, relaunch on a real sleeping process (no terminal)")
    state = os.path.join(tmp, "live", ".firstclaude")
    work = os.path.join(tmp, "livework")
    make_worktree(state, work)
    brief = os.path.join(tmp, "brief2.md")
    open(brief, "w").write("# t\n")
    sleeper = '"%s" -c "import time; time.sleep(60)"' % sys.executable
    wrappers = []

    def headless(terminal, argv, inner, worktree):
        wrappers.append(subprocess.Popen(inner, cwd=worktree))
        return None

    env = {"DISPLAY": ":0"}
    table = which_from({"xterm": "xterm"})
    result = fc.spawn(state, "t5", work, brief, command=sleeper, platform="linux", which=table, env=env, opener=headless)
    check("spawn reports launched with the wrapper's pid", result["launched"] is True and result["pid"] == fc.read_record(state, "t5")["pid"], json.dumps(result)[:90])
    record = fc.read_record(state, "t5")
    check("record holds pid, child pid, time, platform, terminal, command", all(record.get(k) for k in ("pid", "child_pid", "started", "platform", "terminal", "command", "terminal_command")))
    check("status is alive", fc.status(state, "t5")["state"] == "alive")
    first_child = record["child_pid"]

    result = fc.relaunch(state, "t5", platform="linux", which=table, env=env, opener=headless)
    record = fc.read_record(state, "t5")
    check("relaunch stopped the old session first", result["stopped_first"] is True and fc.probe(first_child)[0] is not True)
    check("relaunch kept worktree and brief, counted the launch", record["worktree"] == os.path.abspath(work) and record["brief"] == os.path.abspath(brief) and record["launches"] == 2 and record["relaunch"] is True)
    check("first wrapper ended with exit 0 after stop", wrappers[0].wait(timeout=10) == 0)
    check("status is alive again", fc.status(state, "t5")["state"] == "alive")

    stopped = fc.stop(state, "t5")
    check("stop ends the tree", stopped["stopped"] is True and fc.probe(record["child_pid"])[0] is not True, json.dumps(stopped)[:100])
    check("status is gone after stop", fc.status(state, "t5")["state"] == "gone")
    check("second wrapper ended with exit 0", wrappers[1].wait(timeout=10) == 0)
    check("a second stop says it was already gone", fc.stop(state, "t5")["stopped"] is False)

    print("-- the claude path: no --command, the wrapper starts record['argv']")
    marker = os.path.join(tmp, "argv-ran.txt")
    stub = [sys.executable, "-c", "import sys, time; open(sys.argv[1], 'w').write('ran'); time.sleep(60)", marker]
    real_build = fc.build_claude_argv
    built, models = [], []
    open(brief, "w").write("# t\n\nKind: scout\nModel: opus\nEffort: xhigh\n")

    def stub_build(claude, name, prompt, permission_mode=None, continue_session=False, model=None, effort=None):
        built.append(real_build(claude, name, prompt, permission_mode, continue_session, model, effort))
        models.append(model)
        return stub

    fc.build_claude_argv = stub_build
    try:
        result = fc.spawn(state, "t7", work, brief, platform="linux", which=which_from({"xterm": "xterm", "claude": "/bin/claude"}), env=env, opener=headless, check_in_seconds=5)
    except fc.LaunchError as error:
        result = {"launched": False, "error": error.message}
    finally:
        fc.build_claude_argv = real_build
    record = fc.read_record(state, "t7")
    check("spawn without --command records argv and no command", record["command"] is None and record["argv"] == stub)
    check("the claude argv was built from which('claude'), the name and the prompt", bool(built) and built[0][:3] == ["/bin/claude", "--name", "fc-t7"] and os.path.abspath(brief) in built[0][-1], str(built)[:120])
    check("spawn starts the crewmate on the model of its brief", models == ["opus"] and "--model" in built[0] and built[0][built[0].index("--model") + 1] == "opus", str(built)[:160])
    check("and on its effort", "--effort" in built[0] and built[0][built[0].index("--effort") + 1] == "xhigh", str(built)[:160])
    launched = result["launched"] is True and bool(record.get("child_pid"))
    check("the wrapper started the recorded argv as its child", launched and fc.probe(record["child_pid"])[0] is True and wait_file(marker), json.dumps(result)[:120])
    if launched:
        stopped = fc.stop(state, "t7")
        check("stop ends the argv session", stopped["stopped"] is True and fc.probe(record["child_pid"])[0] is not True)
        check("its wrapper ended with exit 0", wrappers[-1].wait(timeout=10) == 0)
    else:
        wrappers[-1].wait(timeout=30)

    print("-- F15: a session that ends at once is not a launch")
    quick = '"%s" -c "pass"' % sys.executable
    refused("spawn whose session exits at once is unconfirmed (exit 4)", fc.EXIT_UNCONFIRMED, lambda: fc.spawn(state, "t14", work, brief, command=quick, platform="linux", which=table, env=env, opener=headless))
    wrappers[-1].wait(timeout=30)


def test_late_terminal(tmp):
    print("-- a terminal that opens late, and two launches of one slug: never two sessions")
    state = os.path.join(tmp, "late", ".firstclaude")
    work = os.path.join(tmp, "latework")
    os.makedirs(work)
    brief = os.path.join(tmp, "brief3.md")
    open(brief, "w").write("# t\n")
    started = os.path.join(tmp, "late-started.txt")
    sleeper = '"%s" -c "import sys, time; f = open(sys.argv[1], \'a\'); f.write(\'x\'); f.close(); time.sleep(60)" "%s"' % (sys.executable, started.replace("\\", "/"))
    options = dict(command=sleeper, platform="linux", which=which_from({"xterm": "xterm"}), env={"DISPLAY": ":0"})
    late, wrappers = [], []

    def slow(terminal, argv, inner, worktree):
        late.append((inner, worktree))
        return None

    def headless(terminal, argv, inner, worktree):
        wrappers.append(subprocess.Popen(inner, cwd=worktree))
        return None

    def sessions():
        return os.path.getsize(started) if os.path.isfile(started) else 0

    def open_late(index):
        """The terminal opens now: True when its wrapper ended by itself, having started nothing."""
        before = sessions()
        wrapper = subprocess.Popen(late[index][0], cwd=late[index][1], stdout=subprocess.DEVNULL)
        try:
            return wrapper.wait(timeout=8) == 0 and sessions() == before
        except subprocess.TimeoutExpired:
            fc.kill_tree(wrapper.pid, force=True)
            wrapper.wait()
            return False

    refused("the terminal takes longer than the check-in time: unconfirmed", fc.EXIT_UNCONFIRMED, lambda: fc.spawn(state, "l1", work, brief, opener=slow, check_in_seconds=0.5, **options))
    stopped = fc.stop(state, "l1", clear=True)
    check("stop then leaves a stop request", stopped["stopped"] is False and bool(fc.read_record(state, "l1").get("stop_requested")), json.dumps(stopped))
    check("the terminal that opens after the stop starts nothing", open_late(0) and fc.status(state, "l1")["state"] == "gone", str(fc.read_record(state, "l1")))

    refused("a second slow launch: unconfirmed", fc.EXIT_UNCONFIRMED, lambda: fc.spawn(state, "l2", work, brief, opener=slow, check_in_seconds=0.5, **options))
    result = fc.relaunch(state, "l2", opener=headless, **{k: v for k, v in options.items() if k != "command"})
    check("the relaunch runs", result["launched"] is True and fc.status(state, "l2")["state"] == "alive")
    check("the first launch's terminal opens after the relaunch: it starts nothing, the record still names the running one", open_late(1) and fc.read_record(state, "l2")["pid"] == result["pid"], str(fc.read_record(state, "l2")))
    again = fc.read_record(state, "l2")["terminal_command"][4:]
    late.append((again, work))
    check("a second terminal of the same launch starts nothing either", open_late(2) and fc.read_record(state, "l2")["pid"] == result["pid"])
    fc.stop(state, "l2")
    wrappers[-1].wait(timeout=10)

    inside = []

    def spawn_again(terminal, argv, inner, worktree):
        try:
            fc.spawn(state, "l3", work, brief, opener=headless, **options)
            inside.append("launched")
        except fc.LaunchError as error:
            inside.append(error.code)
        return headless(terminal, argv, inner, worktree)

    try:
        fc.spawn(state, "l3", work, brief, opener=spawn_again, **options)
    except fc.LaunchError as error:
        inside.append(error.message)
    check("a spawn while one for that slug is in flight: exit 7, the first one launches", inside == [fc.EXIT_CONFLICT], str(inside))
    fc.stop(state, "l3")
    for wrapper in wrappers:
        if wrapper.poll() is None:
            fc.kill_tree(wrapper.pid, force=True)
            wrapper.wait()

    tried = []

    def opened_but_failed(terminal, argv, inner, worktree):
        tried.append(terminal)
        headless(terminal, argv, inner, worktree)
        wait_file_record(state, "l4")
        return "timed out"

    result = fc.spawn(state, "l4", work, brief, opener=opened_but_failed, **dict(options, platform="win32", which=which_from({"wt": "wt.exe"})))
    check("a terminal that reports a failure but checked in: no second terminal is opened", tried == ["windows-terminal"] and result["launched"] is True, str(tried))
    fc.stop(state, "l4")
    wrappers[-1].wait(timeout=10)
    left = [name for name in os.listdir(os.path.join(state, "pids")) if not name.endswith(".json")]
    check("no lock and no temp file is left beside the records", left == [], str(left))


def wait_file_record(state, slug, seconds=15):
    end = time.time() + seconds
    while time.time() < end and not (fc.read_record(state, slug) or {}).get("pid"):
        time.sleep(0.1)


def test_slug_paths(tmp):
    print("\n[slug] status, stop and relaunch check --slug as spawn does: nothing outside pids/")
    state = os.path.join(tmp, "slugs", "st", ".firstclaude")
    os.makedirs(os.path.join(state, "pids"))
    outside = os.path.join(tmp, "slugs", "st", "evil.json")
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        text = json.dumps({"slug": "evil", "pid": sleeper.pid, "worktree": tmp, "brief": outside})
        with open(outside, "w", encoding="utf-8") as fh:
            fh.write(text)
        for bad in ("../../evil", "../evil", "t\n", "a/b", ""):
            for action, call in (("status", lambda b=bad: fc.status(state, b)), ("stop", lambda b=bad: fc.stop(state, b)), ("relaunch", lambda b=bad: fc.relaunch(state, b)),
                                 ("stop --clear-pointer", lambda b=bad: fc.stop(state, b, clear=True))):
                refused("%s with slug %r: exit 2" % (action, bad), fc.EXIT_BAD_INPUT, call)
        for action in ("status", "stop", "relaunch"):
            done = subprocess.run([sys.executable, SCRIPT, action, "--state", state, "--slug", "../../evil"], capture_output=True, text=True)
            check("cli %s --slug ../../evil: exit 2, one JSON line" % action, done.returncode == 2 and json.loads(done.stdout)["exit"] == 2, done.stdout.strip())
        check("the file outside pids/ was neither changed nor its pid killed", open(outside, encoding="utf-8").read() == text and sleeper.poll() is None)
    finally:
        sleeper.kill()
        sleeper.wait()


def wait_file(path, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if os.path.isfile(path):
            return True
        time.sleep(0.1)
    return False


def main():
    with tempfile.TemporaryDirectory() as tmp:
        # spawn writes a pointer file: keep it out of the real ~/.claude
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(tmp, "config")
        # a launch cap, so the launches below are not refused for want of one (test_fc_launch_cap.py tests the cap)
        os.makedirs(os.path.join(tmp, "config", "firstclaude"))
        with open(os.path.join(tmp, "config", "firstclaude", "crew.md"), "w", encoding="utf-8") as fh:
            fh.write("# Crew\n\nLaunch up to 20\n")
        test_commands()
        test_refusal_routes()
        test_run_checks(tmp)
        test_stop_failed(tmp)
        test_records(tmp)
        test_refusals(tmp)
        test_wrapper(tmp)
        test_late_terminal(tmp)
        test_slug_paths(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        import traceback

        traceback.print_exc(file=sys.stdout)
        print("FAIL  the test stopped on an uncaught exception (traceback above): %s: %s" % (type(error).__name__, error))
        print("\nFAILED: the test did not finish")
        sys.exit(1)
