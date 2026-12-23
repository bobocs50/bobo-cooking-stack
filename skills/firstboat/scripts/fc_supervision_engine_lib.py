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

fc_supervision_engine_lib.py - which headless engine runs the supervision host's session, and how one engine turn runs (firstmate:
bin/fm-supervision-engine-lib.sh). One owner of both; fc_supervision_host.py owns the loop.

THE HOME GATE. Two files in the boats' folder (FIRSTBOAT_HOME), both optional:
  supervision-host-off    present: this home runs no host, whatever else is there
  supervision-host        one line "<engine> [<model>]"; "default" or an empty line is claude. The only verified engine is claude,
                          its default model is sonnet
With neither file the host runs. "python fc_supervision_engine_lib.py enabled" ends with 0 when this home runs it, else 1.

ONE ENGINE TURN (fm_supervision_engine_turn). One prompt to one conversation of `claude -p`, bounded, with the environment the caller
gives. It returns the exit code (124 at the bound, 127 when the engine could not run); the host separately wants a complete result,
a report and an acknowledgement. The engine runs from the skill's folder, so that the commands it may run are
"<python> scripts/<name>.py ...": --allowedTools names exactly the scripts of BRANCH_SCRIPTS, and --permission-mode dontAsk refuses
everything else without a question.

An engine runs each command in a process group of its own, which a signal to the engine's group does not reach. So its descendants
are read once a second, and what still lives under the same start time after the turn is ended (TERM, then KILL). A crewmate that the
turn relaunched (fc_launch.py _run) is no such leftover and stays. On Windows the tree is ended with taskkill /T /F instead.

Tests: FM_SUPERVISION_ENGINE_CLAUDE_BIN names the claude to run; a path that ends in .py runs with this Python.
"""

import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402

FM_ROOT = os.path.dirname(HERE)
FM_SUPERVISION_ENGINES_VERIFIED = ("claude",)
DEFAULT_MODEL = {"claude": "sonnet"}
FM_SUPERVISION_HOST_COOLDOWN = 300       # seconds of the latch's first pause; each failed probe doubles it
TIMED_OUT, CANNOT_RUN = 124, 127
STOP_GRACE = 5           # seconds an engine gets when its host is stopped: the user's chat waits for that
BRANCH_SCRIPTS = ("fb_wake.py", "fb_inbox.py", "fb_crew.py", "fb_boat.py", "fb_task.py", "fb_copilot.py", "fc_launch.py", "fc_task.py",
                  "fc_decisions.py", "fc_lease.py", "fc_branch_report.py", "fc_branch_outcome.py")
RELAUNCHED = re.compile(r"fc_launch\.py\W+_run\b")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


# ---------------------------------------------------------------- the home gate

def fm_supervision_host_enabled(config=None):
    return not os.path.lexists(os.path.join(config or fb_common.home(), "supervision-host-off"))


def fm_supervision_host_config(config=None):
    """None when this home runs no host, else (engine, model, "") or ("", "", one sentence that says why there is no engine)."""
    config = config or fb_common.home()
    if not fm_supervision_host_enabled(config):
        return None
    try:
        words = (fb_common.read_text(os.path.join(config, "supervision-host")).splitlines() or [""])[0].split()
    except FileNotFoundError:
        words = []
    except (OSError, UnicodeDecodeError):
        return "", "", "the file supervision-host cannot be read"
    if len(words) > 2:
        return "", "", "the file supervision-host holds more than '<engine> [<model>]'"
    engine = words[0] if words and words[0] != "default" else "claude"
    if engine not in FM_SUPERVISION_ENGINES_VERIFIED:
        return "", "", "the file supervision-host names '%s', which is not a verified supervision engine (verified: %s)" % (engine, " ".join(FM_SUPERVISION_ENGINES_VERIFIED))
    model = words[1] if len(words) > 1 else DEFAULT_MODEL[engine]
    if not re.fullmatch(r"[A-Za-z0-9._:/@-]+", model) or model.startswith("-"):
        return "", "", "the file supervision-host names a malformed engine model '%s'" % model
    return engine, model, ""


def fm_supervision_engine_bin(engine):
    """The engine's command as a list, or None."""
    found = os.environ.get("FM_SUPERVISION_ENGINE_CLAUDE_BIN") or shutil.which("claude") if engine == "claude" else None
    if not found or not os.path.isfile(found):
        return None
    if found.endswith(".py"):
        return [sys.executable, found]
    return [found] if os.access(found, os.X_OK) else None


def fm_supervision_host_attended_ready(config=None):
    """"" when the host may take a wake while the user is present, else why not."""
    found = fm_supervision_host_config(config)
    if found is None:
        return "the home does not run the supervision host"
    if not found[0]:
        return "no supervision engine: " + found[2]
    if not fm_supervision_engine_bin(found[0]):
        return "the %s engine executable is missing" % found[0]
    return ""


def first_line(path):
    try:
        with open(path, "rb") as handle:
            return handle.readline().decode("utf-8", "surrogateescape").rstrip("\r\n")
    except OSError:
        return ""


def fm_supervision_host_main_key(home=None):
    """The key of the current main session: the lock's pid, its start time and its session id. None when the holder cannot be
    identified. It changes at every start of a session, so no conversation, latch or dialog of an earlier one is used again."""
    import fc_lease_lib
    import fc_watch
    home = home or fb_common.home()
    pid = first_line(os.path.join(home, ".lock")).strip()
    if not fc_lease_lib.holder_alive(pid):
        return None
    identity = fc_watch.process_token(int(pid.split(":")[-1]))
    if not identity:
        return None
    return "%s:%d:%d" % (pid, zlib.crc32(str(identity).encode()), zlib.crc32(first_line(os.path.join(home, ".lock-session")).encode("utf-8", "surrogateescape")))


# ---------------------------------------------------------------- the processes of a turn

def identity_of(pid):
    """The start time of a live process, or None."""
    import fc_watch
    return fc_watch.process_token(pid) if fc_watch.pid_alive(pid) else None


def process_table():
    """[(pid, parent, command line)]; [] on Windows, where taskkill knows the tree."""
    if os.name == "nt":
        return []
    try:
        out = subprocess.run(["ps", "-A", "-ww", "-o", "pid=", "-o", "ppid=", "-o", "args="], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=10).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [line.split(None, 2) for line in out.splitlines()]
    return [(int(row[0]), int(row[1]), row[2] if len(row) > 2 else "") for row in rows if len(row) > 1 and row[0].isdigit() and row[1].isdigit()]


def snapshot_descendants(root, ledger, table=None):
    """Add every current descendant of root to ledger {pid: start time}; not a relaunched crewmate and what runs below it."""
    children = {}
    for pid, parent, words in process_table() if table is None else table:
        children.setdefault(parent, []).append((pid, words))
    todo, seen = [root], set()
    while todo:
        for pid, words in children.get(todo.pop(), []):
            if pid in seen or RELAUNCHED.search(words):
                continue
            seen.add(pid)
            todo.append(pid)
            if pid not in ledger:
                found = identity_of(pid)
                if found:
                    ledger[pid] = found


def reap(ledger):
    """TERM, then KILL, every recorded process that still lives under its recorded start time."""
    for kill in (False, True):
        alive = [pid for pid, identity in ledger.items() if identity_of(pid) == identity]
        for pid in alive:
            end_process(pid, kill)
        if not alive or kill:
            return
        deadline = time.time() + 2
        while time.time() < deadline and any(identity_of(pid) == ledger[pid] for pid in alive):
            time.sleep(0.1)


def end_process(pid, kill=False):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return
    try:
        os.kill(pid, signal.SIGKILL if kill else signal.SIGTERM)
    except OSError:
        pass


def stop_recorded(pid, identity, seconds):
    """End a process only while it answers to its recorded start time: TERM, then KILL when the seconds have passed."""
    if not isinstance(pid, int) or not identity or identity_of(pid) != identity:
        return
    end_process(pid)
    deadline = time.time() + seconds
    while time.time() < deadline and identity_of(pid) == identity:
        time.sleep(0.1)
    if identity_of(pid) == identity:
        end_process(pid, True)


# ---------------------------------------------------------------- one turn

def python_word():
    import fc_install
    return fc_install.python_word()


def engine_arguments(model, prompt_file, session, mode, folders):
    """The arguments of one turn, after the program itself."""
    rules = ["Bash(%s scripts/%s *)" % (python_word(), name) for name in BRANCH_SCRIPTS]
    args = ["-p", "--safe-mode", "--system-prompt-file", prompt_file, "--tools", "Bash,Read", "--permission-mode", "dontAsk",
            "--allowedTools"] + rules + ["Read", "--model", model, "--output-format", "json"]
    for folder in folders:
        args += ["--add-dir", folder]
    return args + ["--session-id" if mode == "new" else "--resume", session]


def signal_group(child, sig):
    try:
        os.killpg(child.pid, sig)
    except OSError:
        pass


def stop_engine(child, ledger, grace):
    """End a turn that still runs: TERM to its group, KILL after the grace. Windows: the whole tree at once."""
    snapshot_descendants(child.pid, ledger)
    if os.name == "nt":
        end_process(child.pid)
    else:
        signal_group(child, signal.SIGTERM)
    try:
        child.wait(grace)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            signal_group(child, signal.SIGKILL)
        child.kill()
        child.wait()


def fm_supervision_engine_turn(engine, model, prompt_file, message, session, mode, timeout, env, folders, result_file, error_file,
                               grace=30, started=lambda pid, identity, ledger: None):
    """Run one bounded turn and return its exit code. started() is told the engine's pid and start time, then the ledger of its
    descendants whenever it grew, so that a restarted host can end what a killed one left."""
    command = fm_supervision_engine_bin(engine)
    if not command:
        with open(error_file, "w", encoding="utf-8") as handle:
            handle.write("the %s engine executable was not found on PATH\n" % engine)
        return CANNOT_RUN
    options = {"creationflags": NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if os.name == "nt" else {"start_new_session": True}
    ledger, known = {}, -1
    with open(result_file, "wb") as out, open(error_file, "wb") as err:
        try:
            child = subprocess.Popen(command + engine_arguments(model, prompt_file, session, mode, folders), cwd=FM_ROOT, env=env,
                                     stdin=subprocess.PIPE, stdout=out, stderr=err, **options)
        except OSError as error:
            err.write(str(error).encode("utf-8", "replace"))
            return CANNOT_RUN
        try:
            identity = identity_of(child.pid)
            started(child.pid, identity, ledger)
            try:        # the prompt goes through stdin: no process list shows the dialog, and claude.cmd on Windows keeps its line breaks
                child.stdin.write(message.encode("utf-8"))
                child.stdin.close()
            except OSError:
                pass
            deadline = time.time() + timeout
            while child.poll() is None:
                if time.time() >= deadline:
                    stop_engine(child, ledger, grace)
                    return TIMED_OUT
                snapshot_descendants(child.pid, ledger)
                if len(ledger) != known:
                    known = len(ledger)
                    started(child.pid, identity, ledger)
                try:
                    child.wait(min(1, max(0.05, deadline - time.time())))
                except subprocess.TimeoutExpired:
                    pass
            return child.returncode
        finally:        # also when a signal ends the host in the middle of the turn
            if child.poll() is None:
                stop_engine(child, ledger, min(grace, STOP_GRACE))
            reap(ledger)


def fm_supervision_engine_result(result_file, prior_cost=0.0):
    """{"error", "cost", "conversation_cost", "input", "cache_read", "cache_write", "output", "turns"} of a result, or None when it cannot be
    read. "error" is False only for a complete success. Claude's cost is the conversation's running total, so a turn's own is the difference."""
    def number(value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None

    try:
        data = json.loads(fb_common.read_text(result_file))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    usage = data["usage"] if isinstance(data.get("usage"), dict) else {}
    counts = [number(usage.get(name)) for name in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")]
    total, turns = number(data.get("total_cost_usd")), number(data.get("num_turns"))
    complete = data.get("type") == "result" and data.get("subtype") == "success" and data.get("is_error") is False and None not in counts + [total, turns]
    total = total or 0
    found = dict(zip(("input", "cache_read", "cache_write", "output"), [one or 0 for one in counts]))
    return dict(found, error=not complete, cost=round(total - prior_cost if 0 <= prior_cost <= total else total, 6), conversation_cost=round(total, 6), turns=turns or 0)


def main(argv=None):
    if (sys.argv[1:] if argv is None else argv) == ["enabled"]:
        return 0 if fm_supervision_host_enabled() else 1
    sys.stderr.write("usage: fc_supervision_engine_lib.py enabled\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
