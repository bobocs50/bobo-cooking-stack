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

test_fc_supervision_engine.py - the home gate, the main-session key and one engine turn (fc_supervision_engine_lib.py), with a stand-in
for claude. Run: python test_fc_supervision_engine.py

From firstmate's tests/fm-supervision-host-park.test.sh. It calls no real claude; what a real one does with --allowedTools is not shown here.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_supervision_engine_lib as engine  # noqa: E402

FAILED = []
STUB = r'''
import json, os, subprocess, sys, time
note = json.loads(os.environ["STUB"])
text = sys.stdin.buffer.read().decode("utf-8")
with open(note["log"], "w", encoding="utf-8") as out:
    json.dump({"argv": sys.argv[1:], "text": text, "cwd": os.getcwd(), "actor": os.environ.get("FM_SUPERVISION_ACTOR")}, out)
if note.get("child"):
    kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"] + note["child"], start_new_session=True)
    open(note["log"] + ".kid", "w").write(str(kid.pid))
time.sleep(note.get("sleep", 0))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.5, "num_turns": 3,
                  "usage": {"input_tokens": 1, "cache_read_input_tokens": 2, "cache_creation_input_tokens": 3, "output_tokens": 4}}))
sys.exit(note.get("exit", 0))
'''


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def gate(tmp):
    home = tempfile.mkdtemp(dir=tmp)
    check("without a file the host runs claude with sonnet", engine.fm_supervision_host_config(home) == ("claude", "sonnet", ""))
    for text, want in (("claude opus\n", ("claude", "opus", "")), ("default haiku", ("claude", "haiku", "")), ("\n", ("claude", "sonnet", "")), ("default", ("claude", "sonnet", ""))):
        write(os.path.join(home, "supervision-host"), text)
        check("supervision-host %r" % text, engine.fm_supervision_host_config(home) == want)
    for text, word in (("codex", "not a verified"), ("claude a b", "more than"), ("claude $(x)", "malformed"), ("claude --x", "malformed")):
        write(os.path.join(home, "supervision-host"), text)
        found = engine.fm_supervision_host_config(home)
        check("supervision-host %r has no engine and says why" % text, found[0] == "" and word in found[2] and word in engine.fm_supervision_host_attended_ready(home), found)
    write(os.path.join(home, "supervision-host"), "claude")
    os.environ["FM_SUPERVISION_ENGINE_CLAUDE_BIN"] = os.path.join(home, "none")
    check("a missing claude is not ready", "executable is missing" in engine.fm_supervision_host_attended_ready(home))
    write(os.path.join(home, "supervision-host-off"), "")
    check("the off file wins", engine.fm_supervision_host_config(home) is None and not engine.fm_supervision_host_enabled(home))


def key(tmp):
    home = tempfile.mkdtemp(dir=tmp)
    check("no lock, no key", engine.fm_supervision_host_main_key(home) is None)
    write(os.path.join(home, ".lock"), "999999\n")
    check("a dead holder, no key", engine.fm_supervision_host_main_key(home) is None)
    write(os.path.join(home, ".lock"), "%d\n" % os.getpid())
    write(os.path.join(home, ".lock-session"), "one\n")
    first = engine.fm_supervision_host_main_key(home)
    check("the same session keeps its key", first and first == engine.fm_supervision_host_main_key(home), first)
    write(os.path.join(home, ".lock-session"), "two\n")
    check("another session with the same pid has another", engine.fm_supervision_host_main_key(home) not in (None, first))


def turn(tmp, timeout=30, grace=1, mode="new", bin_path=None, **note):
    folder = tempfile.mkdtemp(dir=tmp)
    write(os.path.join(folder, "stub.py"), STUB)
    os.environ["FM_SUPERVISION_ENGINE_CLAUDE_BIN"] = bin_path or os.path.join(folder, "stub.py")
    note["log"] = os.path.join(folder, "log")
    env = dict(os.environ, STUB=json.dumps(note), FM_SUPERVISION_ACTOR="branch")
    seen = []
    code = engine.fm_supervision_engine_turn("claude", "sonnet", "P", "two\nlines \u00e9", "S", mode, timeout, env, [folder], os.path.join(folder, "result"),
                                             os.path.join(folder, "errors"), grace, lambda pid, identity, ledger: seen.append((pid, identity, dict(ledger))))
    return code, folder, seen


def kid_of(folder):
    with open(os.path.join(folder, "log.kid"), encoding="utf-8") as handle:
        return int(handle.read())


def gone(pid):
    """A killed child of a dead parent may wait a moment for init."""
    for _ in range(50):
        if engine.identity_of(pid) is None:
            return True
        time.sleep(0.1)
    return False


def turns(tmp):
    code, folder, seen = turn(tmp)
    with open(os.path.join(folder, "log"), encoding="utf-8") as handle:
        log = json.load(handle)
    args = log["argv"]
    check("the wake reaches the engine whole, through stdin", code == 0 and log["text"] == "two\nlines \u00e9" and not any("two" in arg for arg in args), log)
    check("it runs from the skill's folder as the branch actor", os.path.realpath(log["cwd"]) == os.path.realpath(engine.FM_ROOT) and log["actor"] == "branch")
    check("isolated, two tools, no question", args[:9] == ["-p", "--safe-mode", "--system-prompt-file", "P", "--tools", "Bash,Read", "--permission-mode", "dontAsk", "--allowedTools"], args)
    rules = args[9:args.index("--model")]
    check("Bash only for firstboat's scripts", rules[-1] == "Read" and all(rule.startswith("Bash(python") and " scripts/f" in rule and rule.endswith(".py *)") for rule in rules[:-1]), rules)
    check("no script that lands or starts work is among them", not any(name in " ".join(rules) for name in ("fb_land", "fc_land", "fb_night", "fc_install")))
    check("a new conversation gets its id, a later turn resumes it", args[-2:] == ["--session-id", "S"] and args[-4:-2] == ["--add-dir", folder]
          and engine.engine_arguments("m", "P", "S", "resume", [])[-2:] == ["--resume", "S"])
    check("the host is told the pid at the start", seen and seen[0][1])
    found = engine.fm_supervision_engine_result(os.path.join(folder, "result"), 0.2)
    check("the result: this turn's cost and the running total", found and not found["error"] and found["cost"] == 0.3 and found["conversation_cost"] == 0.5 and found["output"] == 4, found)
    check("the engine's exit code is passed on", turn(tmp, exit=7)[0] == 7)
    check("no executable is 127", turn(tmp, bin_path=os.path.join(tmp, "none"))[0] == 127)


def bounds(tmp):
    started = time.time()
    code, folder, _ = turn(tmp, timeout=3, sleep=60, child=["left"])
    check("a turn is ended at its bound", code == 124 and time.time() - started < 20, code)
    check("a command in a group of its own goes with it", gone(kid_of(folder)))
    code, folder, _ = turn(tmp, sleep=2.5, child=["left"])
    check("so does one that outlives a turn that ended well", code == 0 and gone(kid_of(folder)), code)
    code, folder, _ = turn(tmp, sleep=2.5, child=["fc_launch.py", "_run"])
    kid = kid_of(folder)
    check("a relaunched crewmate stays", engine.identity_of(kid) is not None)
    engine.end_process(kid, True)
    ledger = {}
    engine.snapshot_descendants(1, ledger, [(os.getpid(), 1, "a"), (os.getppid(), os.getpid(), "python fc_launch.py _run --state x"), (2, os.getppid(), "claude")])
    check("and with it all that runs below it", list(ledger) == [os.getpid()], ledger)

    code = ("import os, signal, sys; sys.path.insert(0, %r); signal.signal(signal.SIGTERM, lambda *_: sys.exit(143)); import test_fc_supervision_engine as t; "
            "print('up', flush=True); t.turn(%r, sleep=60, child=['left'])" % (HERE, tmp))
    before = set(os.listdir(tmp))
    host = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    host.stdout.readline()
    time.sleep(3)
    host.send_signal(signal.SIGTERM)
    ended = host.wait(30)
    folder = os.path.join(tmp, (set(os.listdir(tmp)) - before).pop())
    check("a host that is stopped in the middle takes its engine along", ended == 143 and gone(kid_of(folder)), ended)

    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    engine.stop_recorded(sleeper.pid, "another start", 1)
    check("a pid with another start time is left alone", sleeper.poll() is None)
    engine.stop_recorded(sleeper.pid, engine.identity_of(sleeper.pid), 1)
    check("the recorded one is ended", sleeper.wait(5) is not None)


def results(tmp):
    path = os.path.join(tmp, "result")
    good = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 1, "num_turns": 1,
            "usage": {"input_tokens": 1, "cache_read_input_tokens": 1, "cache_creation_input_tokens": 1, "output_tokens": 1}}
    for label, change in (("is_error", {"is_error": True}), ("another subtype", {"subtype": "error_max_turns"}), ("no cost", {"total_cost_usd": None}), ("no usage", {"usage": {}}), ("true as a number", {"num_turns": True})):
        write(path, json.dumps(dict(good, **change)))
        check("a result with %s is an error" % label, engine.fm_supervision_engine_result(path)["error"])
    write(path, "cut {")
    check("one that is no JSON is none", engine.fm_supervision_engine_result(path) is None)


def main():
    kept = os.environ.get("FM_SUPERVISION_ENGINE_CLAUDE_BIN")
    with tempfile.TemporaryDirectory() as tmp:
        for part in (gate, key, turns, results) + ((bounds,) if os.name != "nt" else ()):
            part(tmp)
    os.environ["FM_SUPERVISION_ENGINE_CLAUDE_BIN"] = kept or ""
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
