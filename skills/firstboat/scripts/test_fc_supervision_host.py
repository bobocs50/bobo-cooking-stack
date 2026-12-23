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

test_fc_supervision_host.py - the supervision host, fc_supervision_host.py. Run: python test_fc_supervision_host.py [part ...]

From firstmate's tests/fm-supervision-host.test.sh and fm-supervision-host-park.test.sh. The host runs as its own process with the
real queue, grant, leases, mirror, prompt and report. Two things are stand-ins: the watcher (it ends when a test drops a file) and
claude (STUB, which does a turn through the real scripts). What a real model does with the prompt is not shown here.
"""

import concurrent.futures
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_supervision_engine_lib as engine_lib  # noqa: E402

FAILED = []
OUT = threading.Lock()

WATCHER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
state = sys.argv[2]
import fb_wake
open(os.path.join(state, "watcher.pid"), "w").write(str(os.getpid()))
open(os.path.join(state, "watchers.log"), "a").write("%d\n" % os.getpid())
closes = os.path.join(state, "closes")
while True:
    for name in sorted(os.listdir(closes)):
        if name.endswith(".json"):
            line = json.load(open(os.path.join(closes, name)))
            os.remove(os.path.join(closes, name))
            for part in [line] + line.get("other", []):
                if not line.get("norow"):
                    alone = {key: value for key, value in part.items() if key != "other"}
                    fb_wake.append(state, part["event"], ",".join(part.get("boats", [])), json.dumps(alone, sort_keys=True))
            print(json.dumps(line))
            sys.exit(line.get("code", 10))
    time.sleep(0.05)
'''

STUB = r'''
import json, os, subprocess, sys, time
HERE, home = os.environ["STUB_SCRIPTS"], os.environ["FIRSTBOAT_HOME"]
state, text = os.environ["FM_STATE_OVERRIDE"], sys.stdin.buffer.read().decode("utf-8")
mode = open(os.path.join(home, "stub-mode")).read().split()
def run(name, *args):
    done = subprocess.run([sys.executable, os.path.join(HERE, name)] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    return done.returncode, done.stdout
def log(**words):
    with open(os.path.join(home, "stub.log"), "a", encoding="utf-8") as out:
        out.write(json.dumps(words) + "\n")
rows = json.loads(run("fb_wake.py", "drain", "--actor", "host")[1])["rows"]
turn = json.load(open(os.path.join(state, ".supervision-host-turn")))
log(text=text, argv=sys.argv[1:], rows=[row["seq"] for row in rows], posture=turn["posture"], pid=os.getpid(), captain=json.loads(run("fb_wake.py", "drain", "--actor", "host")[1])["rows"] == rows)
if "slow" in mode:
    time.sleep(60)
if "return" in mode:
    os.remove(os.path.join(home, ".afk-contract"))
for task in turn["tasks"]:
    log(lease=run("fc_lease.py", "claim", task)[0], land=run("fb_land.py", "check", "--task", task)[0])
    if "noreport" not in mode:
        log(report=run("fc_branch_report.py", "--task", task, "--verdict", "captain" if "captain" in mode else "routine", "--summary", "did " + task,
                       *(["--silent", "true"] if "silent" in mode else [])))
    if "keep" not in mode:
        run("fc_lease.py", "release", task)
if "noack" not in mode:
    for row in rows:
        run("fb_wake.py", "ack", "--actor", "host", "--seq", str(row["seq"]))
if "leave" in mode:
    os.makedirs(os.path.join(home, "afk"), exist_ok=True)
    open(os.path.join(home, ".afk-contract"), "w").write("entered: 2026-12-23T10:00:00Z\n")
result = {"type": "result", "subtype": "success", "is_error": "error" in mode, "total_cost_usd": 0.01, "num_turns": 2,
          "usage": {"input_tokens": 1, "cache_read_input_tokens": 1, "cache_creation_input_tokens": 1, "output_tokens": 1}}
if "cut" in mode:
    del result["usage"]
print(json.dumps(result))
sys.exit(7 if "fail" in mode else 0)
'''

HOST = r'''
import os, sys
here, home, watcher = sys.argv[1:4]
sys.path.insert(0, here)
import fc_autoarm, fc_session_lock, fc_supervision_host, fc_watch, fb_common
fc_session_lock.fm_session_lock_owned_by_self = lambda state: not os.path.exists(os.path.join(home, "foreign"))
fc_autoarm.Target.command = lambda self, takeover, minutes: [sys.executable, watcher, here, self.folder] + (["--takeover"] if takeover else [])
def holder(self):
    try:
        pid = int(open(os.path.join(self.folder, "watcher.pid")).read())
    except (OSError, ValueError):
        return None, False
    return (pid if fc_watch.pid_alive(pid) else None), False
fc_autoarm.Target.holder = holder
fc_supervision_host.SLOW_LOOK = 0.3
fc_supervision_host.POLL = 0.05
if os.environ.get("TEST_CLOCK"):
    fc_supervision_host.Host.elapsed = lambda self: float(open(os.environ["TEST_CLOCK"]).read())
sys.exit(fb_common.run_main(lambda argv=None: fc_supervision_host.main(sys.argv[4:])))
'''


def check(label, condition, detail=""):
    with OUT:
        print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % ascii(detail)[:900]) if detail and not condition else ""))
        if not condition:
            FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(path + ".part", path)


def until(call, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        found = call()
        if found:
            return found
        time.sleep(0.05)
    return None


class Bench:
    """One home with two boats, a mirror, a host, and what the stand-ins wrote."""

    def __init__(self, tmp, mode="routine", mirror=True, **env):
        self.home = tempfile.mkdtemp(dir=tmp)
        self.files = os.path.join(self.home, "bench")
        for name, text in (("watcher.py", WATCHER), ("stub.py", STUB), ("host.py", HOST)):
            write(os.path.join(self.files, name), text)
        os.makedirs(os.path.join(self.home, "closes"))
        write(self.at(".lock"), "%d\n" % os.getpid())
        write(self.at("state.json"), json.dumps({"version": 1, "settings": {}, "projects": {}, "decisions": [],
              "boats": [{"name": "boat-1", "id": "b1", "state": "running", "task": "parser"}, {"name": "boat-2", "id": "b2", "state": "running", "task": "login"}],
              "tasks": [{"slug": one, "kind": "ship", "state": "working"} for one in ("parser", "login")]}))
        self.mode(mode)
        if mirror:
            self.say(1, "captain", "ask me before you restart the parser")
        self.env = dict({key: value for key, value in os.environ.items() if not key.startswith(("FM_", "CLAUDE"))}, FIRSTBOAT_HOME=self.home, STUB_SCRIPTS=HERE,
                        FM_SUPERVISION_ENGINE_CLAUDE_BIN=os.path.join(self.files, "stub.py"), CLAUDE_CONFIG_DIR=os.path.join(self.home, "claude"),
                        FM_SUPERVISION_ENGINE_GRACE="2", **env)
        self.proc = None

    def at(self, name):
        return os.path.join(self.home, name)

    def mode(self, text):
        write(self.at("stub-mode"), text)

    def key(self):
        return engine_lib.fm_supervision_host_main_key(self.home)

    def say(self, seq, tag, text):
        rows = self.lines(".host-mirror.jsonl") + [{"seq": seq, "epoch": 1, "key": self.key(), "id": str(seq), "tag": tag, "text": text}]
        write(self.at(".host-mirror.jsonl"), "".join(json.dumps(row) + "\n" for row in rows))

    def away(self, words="entered: 2026-12-23T10:00:00Z\n"):
        write(self.at(".afk-contract"), words)

    def start(self, *args):
        self.proc = subprocess.Popen([sys.executable, os.path.join(self.files, "host.py"), HERE, self.home, os.path.join(self.files, "watcher.py"), "park", "--boats"] + list(args),
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", env=self.env,
                                     creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        until(lambda: self.watchers(), 20)
        return self

    def close(self, event, *boats, **more):
        """The watcher sees this event next."""
        self.count = getattr(self, "count", 0) + 1
        write(os.path.join(self.home, "closes", "%03d.json" % self.count), json.dumps(dict({"event": event, "boats": list(boats), "evidence": {}}, **more)))

    def end(self, seconds=40):
        """(exit code, the watcher's line or None, the host's lines)."""
        out, err = self.proc.communicate(timeout=seconds)
        lines = out.splitlines()
        self.err = err
        return self.proc.returncode, next((json.loads(line) for line in lines if line.startswith("{")), None), [line for line in lines if not line.startswith("{")]

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
        return self.proc.communicate(timeout=40), self.proc.returncode

    def lines(self, name):
        try:
            return [json.loads(line) for line in fb_common.read_text(self.at(name)).splitlines()]
        except FileNotFoundError:
            return []

    def turns(self):
        return [row for row in self.lines("stub.log") if "text" in row]

    def outcomes(self):
        return [(row["task"], row["verdict"]) for row in self.lines("branch-outcomes.jsonl")]

    def watchers(self):
        try:
            return [int(pid) for pid in fb_common.read_text(self.at("watchers.log")).split()]
        except FileNotFoundError:
            return []

    def log(self):
        try:
            return fb_common.read_text(self.at(".supervision-host.log"))
        except FileNotFoundError:
            return ""

    def logged(self, word, count=1):
        return until(lambda: self.log().count("\t" + word) >= count)

    def rows(self):
        return [(row["kind"], row["key"]) for row in fb_wake.read_rows(self.home)]

    def clean(self):
        """Nothing of the host is left: no process, no lease, no grant, no turn."""
        gone = until(lambda: not any(engine_lib.identity_of(pid) for pid in self.watchers() + [row["pid"] for row in self.turns()]), 15)
        left = [name for name in os.listdir(self.home) if name.startswith((".lease-", ".branch-eligible")) or name in (".supervision-host", ".supervision-host-turn")]
        return bool(gone) and not left


def routine(tmp):
    bench = Bench(tmp).start()
    bench.close("stalled", "boat-1")
    check("a routine event is handled and main is not woken", bench.logged("handled") and bench.proc.poll() is None, bench.log())
    check("its outcome is stored and its row is gone", bench.outcomes() == [("parser", "routine")] and bench.rows() == [])
    turn = bench.turns()[0]
    check("the wake carries the event, the crew and the user's standing words", "[captain] ask me before you restart the parser" in turn["text"] and '"event": "stalled"' in turn["text"]
          and "Crew: the boats" in turn["text"] and turn["posture"] == "attended", turn["text"])
    acts = [row for row in bench.lines("stub.log") if "lease" in row][0]
    check("the session holds the lease and cannot check or land", acts["lease"] == 0 and acts["land"] == 6, acts)
    check("the next watcher lived before the turn began", len(bench.watchers()) == 2)
    bench.say(2, "captain", "now you may")
    bench.close("told", "boat-2")
    bench.logged("handled", 2)
    second = bench.turns()[1]
    check("the second turn goes on in the same conversation with the new words only", "--resume" in second["argv"] and "now you may" in second["text"] and "ask me before" not in second["text"], second)
    bench.mode("captain")
    bench.close("report", "boat-1")
    code, line, said = bench.end()
    check("a captain outcome ends the park without the event", code == 0 and line is None and len(said) == 1 and said[0].startswith("supervision-host: branch-outcome:") and "store rows 3" in said[0], said)
    drained = subprocess.run([sys.executable, os.path.join(HERE, "fb_wake.py"), "drain", "--boats", "--actor", "captain"], stdout=subprocess.PIPE, encoding="utf-8", env=bench.env).stdout
    found = json.loads(drained)["branch_outcomes"]
    check("the captain's drain shows it, and the routine ones apart", [row["seq"] for row in found["captain"]] == [3] and [row["seq"] for row in found["routine"]] == [1, 2] and json.loads(drained)["rows"] == [], drained)
    check("nothing is left behind", bench.clean(), os.listdir(bench.home))


def main_only(tmp):
    for event, more in (("question", {}), ("pr", {}), ("limit", {}), ("stalled", {"other": [{"event": "question", "boats": ["boat-2"]}]}), ("surprise", {})):
        bench = Bench(tmp).start()
        bench.close(event, "boat-1", **more)
        code, line, said = bench.end()
        check("%s%s goes to main as the watcher printed it" % (event, " with a question" if more else ""), code == 10 and line["event"] == event and said == [] and bench.turns() == [], (code, line, said))
        check("  and its rows are free for main", len(fb_wake.drain(bench.home, "captain")["rows"]) == 1 + len(more) and bench.clean())
    for label, prepare in (("the off file", lambda b: write(b.at("supervision-host-off"), "")), ("an engine nobody verified", lambda b: write(b.at("supervision-host"), "codex\n")),
                           ("a claude that is not there", lambda b: b.env.update(FM_SUPERVISION_ENGINE_CLAUDE_BIN=b.at("none")))):
        bench = Bench(tmp)
        prepare(bench)
        bench.start()
        bench.close("stalled", "boat-1")
        code, line, said = bench.end()
        check("%s leaves the event to main" % label, code == 10 and line["event"] == "stalled" and said == [], (code, line, said))
    bench = Bench(tmp, mirror=False).start()
    bench.close("stalled", "boat-1")
    code, line, said = bench.end()
    check("without the user's words the session does not judge", line["event"] == "stalled" and "dialog mirror could not be read" in said[0] and bench.turns() == [], said)
    bench = Bench(tmp).start()
    bench.close("nothing", norow=True, code=18)
    check("nothing to watch is passed on", bench.end()[:2] == (18, {"event": "nothing", "boats": [], "evidence": {}, "norow": True, "code": 18}))


def quiet_and_mail(tmp):
    bench = Bench(tmp).start()
    bench.close("timeout", code=17)
    until(lambda: len(bench.watchers()) == 2)
    check("a quiet timeout starts the watcher again, without a turn", len(bench.watchers()) == 2 and bench.turns() == [] and bench.proc.poll() is None)
    check("and its row is gone", until(lambda: bench.rows() == []) is not None)
    fb_wake.append(bench.home, "note", "n-1", json.dumps({"id": "n-1", "text": "is the parser done?"}))
    check("a note in the mailbox is taken without an event of the watcher", bench.logged("handled") and bench.outcomes() == [("n-1", "routine")] and "is the parser done?" in bench.turns()[0]["text"], bench.log())
    check("the watcher ran on meanwhile", len(bench.watchers()) == 2)
    bench.mode("noreport")
    fb_wake.append(bench.home, "note", "n-2", "{}")
    code, line, said = bench.end()
    check("a note the session cannot take wakes main", line["event"] == "note" and line["slugs"] == ["n-2"] and "recorded no outcome" in said[0], (line, said))
    bench.start()
    time.sleep(1.5)
    check("the next host does not wake main for the same note again", bench.proc.poll() is None)
    bench.stop()


def failures(tmp):
    for mode, words in (("noreport", "recorded no outcome"), ("noack", "unacknowledged"), ("cut", "incomplete result"), ("error", "error or an incomplete result"), ("fail", "failed (exit 7)")):
        bench = Bench(tmp, mode + " keep").start()
        bench.close("stalled", "boat-1")
        code, line, said = bench.end()
        check("%s: main gets the event and the reason" % mode, code == 10 and line["event"] == "stalled" and len(said) == 1 and words in said[0] and "this wake is yours" in said[0], (code, line, said))
        check("  the lease it kept is released, the next conversation is new", bench.clean() and not os.path.exists(bench.at(".supervision-host-engine")), os.listdir(bench.home))
    bench = Bench(tmp, "slow", FM_SUPERVISION_HOST_TURN_TIMEOUT="3").start()
    bench.close("stalled", "boat-1")
    code, line, said = bench.end()
    check("a turn is bounded", line["event"] == "stalled" and "hit its 3s bound" in said[0] and bench.clean(), said)
    fb_wake.drain(bench.home, "captain")
    bench.mode("routine")
    bench.start()
    bench.close("stalled", "boat-1")
    code, line, said = bench.end()
    check("a row main was already shown is not granted", "main already claimed" in " ".join(said) or line["event"] == "stalled", (line, said))


def latch(tmp):
    bench = Bench(tmp, "fail")
    for number in (1, 2, 3):
        bench.start()
        bench.close("stalled", "boat-%d" % (1 + number % 2), evidence={"n": number})
        code, line, said = bench.end()
        if number == 1:
            check("one engine error is no pause", len(said) == 1, said)
        elif number == 2:
            check("the second one pauses the session, and main is told", len(said) == 2 and "paused after repeated engine errors" in said[1], said)
        else:
            check("while it pauses, events go to main without a turn", said == [] and line["evidence"] == {"n": 3} and len(bench.turns()) == 2, said)
    health = json.loads(fb_common.read_text(bench.at(".supervision-host-health")))
    write(bench.at(".supervision-host-health"), json.dumps(dict(health, retry_after=time.time() - 1)))
    bench.start()
    bench.close("stalled", "boat-1", evidence={"n": 4})
    bench.end()
    health = json.loads(fb_common.read_text(bench.at(".supervision-host-health")))
    check("a failed probe doubles the pause", health["cooldown"] == 600, health)
    write(bench.at(".supervision-host-health"), json.dumps(dict(health, retry_after=time.time() - 1)))
    bench.mode("routine")
    bench.start()
    bench.close("stalled", "boat-1", evidence={"n": 5})
    check("a probe that works ends it", bench.logged("handled") and json.loads(fb_common.read_text(bench.at(".supervision-host-health")))["cooldown"] == 0)
    bench.stop()


def away(tmp):
    bench = Bench(tmp, "captain", mirror=False)
    subprocess.run([sys.executable, os.path.join(HERE, "fb_afk_contract.py"), "enter", "--words", "nudge the parser if it stalls"], env=bench.env, stdout=subprocess.DEVNULL)
    bench.start()
    bench.close("question", "boat-1")
    check("away, a question goes to the session and main is not woken", bench.logged("handled") and bench.proc.poll() is None and bench.outcomes() == [("parser", "captain")], bench.log())
    check("with the away tail and no mirror", "POSTURE: AWAY" in bench.turns()[0]["text"] and "nudge the parser if it stalls" in bench.turns()[0]["text"] and "MIRROR" not in bench.turns()[0]["text"])
    bench.mode("return captain")
    bench.close("stalled", "boat-2")
    code, line, said = bench.end()
    check("the user comes back during a turn: main relays what the brief could not hold", line is None and "captain returned" in said[0] and "outcome 2 for login [captain]: did login" in said[1], said)
    check("and it is queued as well", bench.rows() == [("check", "supervision-host-return:2")], bench.rows())
    for mode, count in (("return silent", 0), ("return noack", 2)):
        bench = Bench(tmp, mode, mirror=False)
        bench.away()
        bench.start()
        bench.close("stalled", "boat-1")
        if count:
            code, line, said = bench.end()
            check("a turn that failed after the return hands over the event and the outcome", line["event"] == "stalled" and "relay the visible outcomes" in said[0] and len(said) == 2, said)
        else:
            check("an away record nobody can read says so in the wake", "could not be rendered" in until(bench.turns)[0]["text"])
            check("a silent outcome is not relayed", bench.logged("handled") and bench.proc.poll() is None)
            bench.stop()
    bench = Bench(tmp, "noreport", mirror=False)
    bench.away()
    bench.start()
    bench.close("stalled", "boat-1")
    said = bench.end()[2]
    check("away, a turn without a report still wakes main", "the away session could not take this wake" in said[0], said)
    bench = Bench(tmp, "captain")
    bench.away("mode: quiet\n")
    bench.start()
    bench.close("question", "boat-1")
    check("quiet mode is a present user", bench.end()[1]["event"] == "question" and bench.turns() == [])
    bench = Bench(tmp, "captain leave").start()
    bench.close("stalled", "boat-1")
    check("the user leaves during a turn: its captain outcome waits for the return", bench.logged("handled") and bench.proc.poll() is None)
    bench.stop()


def ownership(tmp):
    bench = Bench(tmp)
    write(bench.at("foreign"), "")
    write(bench.at(".supervision-host"), "{}")
    bench.proc = subprocess.Popen([sys.executable, os.path.join(bench.files, "host.py"), HERE, bench.home, os.path.join(bench.files, "watcher.py"), "park", "--boats"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", env=bench.env)
    code, line, said = bench.end()
    check("a session without the lock stands down and touches nothing", code == 0 and said == ["supervision-host stood down: this session does not own supervision"] and bench.watchers() == []
          and fb_common.read_text(bench.at(".supervision-host")) == "{}", said)
    bench = Bench(tmp).start()
    write(bench.at("foreign"), "")
    code, line, said = bench.end()
    check("one that loses it while parked too", said == ["supervision-host stood down: this session no longer owns supervision"] and bench.clean(), said)
    bench = Bench(tmp)
    write(bench.at("autoarm.json"), json.dumps({"session": "s", "hook": os.getpid(), "token": engine_lib.identity_of(os.getpid()), "open": True}))
    bench.start("--owner", str(os.getpid()))
    time.sleep(1)
    alive = bench.proc.poll() is None
    write(bench.at("autoarm.json"), json.dumps({"session": "s", "hook": 1, "token": "x", "open": True}))
    check("one whose hook lost its claim too", alive and "stood down" in bench.end()[2][0])

    for number in range(6):
        bench = Bench(tmp).start()
        bench.close("stalled", "boat-1")
        bench.logged("handled")
        time.sleep(0.01 * number)
        _, code = bench.stop()
        check("stopped right after a handled wake it frees the queue (%d)" % number, code == 143 and bench.clean() and fb_wake.drain(bench.home, "captain")["rows"] == [], (code, os.listdir(bench.home)))

    bench = Bench(tmp, "slow").start()
    bench.close("stalled", "boat-1")
    until(lambda: bench.turns())
    (out, _), code = bench.stop()
    check("a host that is stopped in the middle of a turn takes all with it", code == 143 and bench.clean(), code)
    check("and says which event it had in hand", json.loads(out.splitlines()[0])["event"] == "stalled" and "stopped before it had handled" in out, out)
    check("and the event is main's again", [row["kind"] for row in fb_wake.drain(bench.home, "captain")["rows"]] == ["stalled"])

    bench = Bench(tmp, "slow").start()
    bench.close("stalled", "boat-1")
    until(lambda: bench.turns())
    time.sleep(1.5)
    old = bench.turns()[0]["pid"]
    bench.proc.kill()
    bench.proc.communicate()
    check("a host killed outright leaves its engine", engine_lib.identity_of(old) is not None)
    left = bench.watchers()
    bench.mode("routine")
    bench.start()
    until(lambda: len(bench.watchers()) > len(left))
    check("the next one ends the engine and the watcher it left", until(lambda: not any(engine_lib.identity_of(pid) for pid in left + [old])) is not None)
    bench.close("told", "boat-2")
    check("and works", bench.logged("handled"), bench.log())
    bench.stop()
    check("nothing is left behind after that", bench.clean(), os.listdir(bench.home))


def broken(tmp):
    bench = Bench(tmp)
    host = fb_common.read_text(os.path.join(bench.files, "host.py")).replace("if os.environ.get", "def crash(self, line):\n    raise KeyError('boom')\nfc_supervision_host.Host.handle = crash\nif os.environ.get", 1)
    write(os.path.join(bench.files, "host.py"), host)
    bench.start()
    bench.close("stalled", "boat-1")
    code, line, said = bench.end()
    check("a host that breaks still hands the event to main", line and line["event"] == "stalled" and "the host broke" in said[0] and bench.clean(), (line, said))


def bounds(tmp):
    clock = os.path.join(tmp, "clock")
    write(clock, "0")
    bench = Bench(tmp, TEST_CLOCK=clock).start()
    write(clock, "27000")
    code, line, said = bench.end()
    check("the park ends at its bound with one line", (code, line) == (0, None) and len(said) == 1 and said[0].startswith("supervision-host: cycle boundary") and bench.clean(), said)
    write(clock, "25900")
    bench = Bench(tmp, TEST_CLOCK=clock).start()
    bench.close("stalled", "boat-1")
    code, line, said = bench.end()
    check("no turn starts that could outlive it: main gets the event", line["event"] == "stalled" and "cycle boundary" in said[0] and bench.turns() == [], said)
    write(clock, "0")
    bench = Bench(tmp, FM_SUPERVISION_HOST_ROTATE_TURNS="1").start()
    for number in (1, 2):
        bench.close("stalled", "boat-1", evidence={"n": number})
        bench.logged("handled", number)
    check("a conversation is given up after its turns", [("--session-id" in turn["argv"]) for turn in bench.turns()] == [True, True])
    bench.stop()


PARTS = {part.__name__: part for part in (routine, main_only, quiet_and_mail, failures, latch, away, ownership, broken, bounds)}


def main():
    os.environ.pop("FM_SUPERVISION_ACTOR", None)
    names = sys.argv[1:] or list(PARTS)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FIRSTBOAT_HOME"] = tmp

        def one(name):
            try:
                PARTS[name](tempfile.mkdtemp(dir=tmp))
            except Exception as error:   # noqa: BLE001 - one part that breaks is a failure, not the end of the others
                check("%s ran to its end" % name, False, repr(error))
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            list(pool.map(one, names))
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
