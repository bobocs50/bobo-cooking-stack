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

fc_supervision_host.py - the supervision host: it owns the watcher's cycles and hands each routine event to a headless session of
its own, so that the user's chat is woken only when it is needed (firstmate: bin/fm-supervision-host.sh).

  python fc_supervision_host.py park --boats | --repo <root> [--park-seconds <n>] [--owner <pid>] [--takeover]

The Stop hook (fc_autoarm.py) runs this in place of the watcher when the home runs the host (fc_supervision_engine_lib.py, THE HOME
GATE). To that hook it is a watcher: it ends only when the user's chat (main) is needed, and stays parked across every event it
handled itself.

OUTPUT, one write at the end: the watcher's own JSON line when main has to handle the event, then any "supervision-host:" lines.
Such a line is a wake in its own right. "supervision-host stood down: ..." means that this session or hook no longer owns the
supervision; the hook is silent then. The exit code is the watcher's when its line is printed, else 0.

THE LOOP. The posture is the away record (fb_afk_contract.py), read at every event and again when a turn starts.
  - A quiet timeout starts the watcher again here, without a model.
  - Attended: the event goes to main exactly as the watcher printed it, unless the session may take it: there is a usable engine,
    the main session can be identified, the session is not cooling down, and the offer rule (fc_branch_dispatch.py) allows it.
  - Away: every event goes to the engine.
  An event the engine takes is handled in one order: start the next watcher and see it live, publish the grant for exactly the rows
  this turn may take (fc_wake_grant.py), run one bounded turn (fc_supervision_engine_lib.py) with the prompt of fc_branch_prompt.py,
  the dialog mirror (fc_host_mirror.py) at the head of an attended wake or the away tail, and release the session's leases and the
  grant. It counts as handled only when the turn ended cleanly with a complete result, recorded an outcome (fc_branch_report.py) and
  left none of its rows in the queue. A handled event with routine outcomes never wakes main. One with a captain outcome ends the
  park with one "supervision-host: branch-outcome:" line; main finds the outcome in its drain. Everything else ends the park with
  the watcher's line and one line that says why main has this event.
  While parked, the host also looks into the queue for what no watcher tells: a note in the mailbox, a second mate's signal.
  When the user comes back during an away turn, main is told the outcomes the return brief could not hold yet.

THE LATCH. Two engine errors in a row pause the session for 300 seconds, in which every event goes to main; then one event tries it
again, and each further failure doubles the pause, up to an hour. Main is told once.

THE PARK BOUNDARY. Claude Code drops what a hook says after the hook's timeout. So the host ends its own park before that
(--park-seconds, at most 27000) with one "supervision-host: cycle boundary" line, and starts no turn that could outlive it.

OWNERSHIP. Before it starts, before every new watcher and every turn, and while parked, the host checks that this session holds the
home's session lock and that the hook that started it lives and still has the claim. Otherwise it stands down. At its start it ends
what a killed predecessor left running, by pid and start time, never by name.

STATE, all in the folder of the queue: .supervision-host (this host and what it runs), .supervision-host-engine (the conversation),
.supervision-host-turn and -receipts (the turn's scope and its reports), .supervision-host-prompt, .supervision-host-health (the
latch), .supervision-host-mail (the last note looked at), .supervision-host.log (where every event went, with cost).

Environment: FM_SUPERVISION_HOST_TURN_TIMEOUT (1200 seconds), FM_SUPERVISION_HOST_ROTATE_TURNS (20: a new conversation after so
many turns; every new main session opens one too), FM_SUPERVISION_HOST_READY_TIMEOUT (25), FM_SUPERVISION_ENGINE_GRACE (30).
"""

import argparse
import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_autoarm  # noqa: E402
import fc_branch_dispatch as dispatch  # noqa: E402
import fc_branch_outcome as outcome_store  # noqa: E402
import fc_branch_prompt  # noqa: E402
import fc_branch_report  # noqa: E402
import fc_host_mirror  # noqa: E402
import fc_lease  # noqa: E402
import fc_lease_lib  # noqa: E402
import fc_session_lock  # noqa: E402
import fc_supervision_engine_lib as engine_lib  # noqa: E402
import fc_wake_grant  # noqa: E402
import fc_watch  # noqa: E402

PARK_SECONDS = 27000
COOLDOWN_MAX = 3600
POLL = 0.5
SLOW_LOOK = 10           # seconds between two looks at the ownership and the mailbox while parked
WAKE_SHOWN = 8000        # characters of the watcher's line in a wake; the queue holds the whole event
MAIL = ("note", "signal")
REPORT_SURFACE = "the fc_branch_report.py command"


class Stop:
    """A stop signal ends the host only where it waits. Anywhere else it could leave the queue's lock behind; there it is kept until the next wait."""
    code = None
    waiting = False

    @classmethod
    def arrived(cls, number, _frame=None):
        cls.code = 128 + (signal.SIGTERM if number == getattr(signal, "SIGBREAK", None) else number)
        if cls.waiting:
            cls.waiting = False     # a second signal does not disturb the cleanup
            raise SystemExit(cls.code)

    @classmethod
    @contextlib.contextmanager
    def wait(cls):
        cls.waiting = True
        try:
            if cls.code is not None:
                raise SystemExit(cls.code)
            yield
        finally:
            cls.waiting = False


class ToMain(Exception):
    """The park ends: these lines are the output, this is the exit code."""

    def __init__(self, lines, code=0):
        super().__init__("\n".join(lines))
        self.lines, self.code = lines, code


def numeric(name, default):
    text = os.environ.get(name, "")
    return int(text) if text.isdigit() and int(text) > 0 else default


def is_quiet_timeout(line):
    """The watcher's round is over and nothing is to be told."""
    record = fc_autoarm.last_record(line) or {}
    evidence = record.get("evidence") or {}
    return record.get("event") == "timeout" and not record.get("other") and not evidence.get("past_expected") and not evidence.get("prs_not_read")


class Watcher:
    """One cycle of the crew's watcher as a child of this host."""

    def __init__(self, target, takeover, minutes):
        self.out, self.err = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        self.child = subprocess.Popen(target.command(takeover, minutes), stdin=subprocess.DEVNULL, stdout=self.out, stderr=self.err,
                                      creationflags=engine_lib.NO_WINDOW)
        self.pid = self.child.pid
        self.identity = engine_lib.identity_of(self.pid)

    def closed(self):
        return self.child.poll() is not None

    def text(self):
        self.out.seek(0)
        return self.out.read().decode("utf-8", "replace").strip()

    def errors(self):
        self.err.seek(0)
        return self.err.read().decode("utf-8", "replace").strip()

    def stop(self):
        if not self.closed():
            with contextlib.suppress(OSError):
                self.child.terminate()
            try:
                self.child.wait(10)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        self.out.close()
        self.err.close()


class Host:
    def __init__(self, target, park_seconds=PARK_SECONDS, owner=None, takeover=False):
        self.target, self.state, self.takeover, self.owner = target, target.folder, takeover, owner
        self.park_seconds = park_seconds if 0 < park_seconds <= PARK_SECONDS else PARK_SECONDS
        self.turn_timeout = numeric("FM_SUPERVISION_HOST_TURN_TIMEOUT", 1200)
        self.rotate_turns = numeric("FM_SUPERVISION_HOST_ROTATE_TURNS", 20)
        self.ready_timeout = numeric("FM_SUPERVISION_HOST_READY_TIMEOUT", 25)
        self.grace = numeric("FM_SUPERVISION_ENGINE_GRACE", 30)
        self.started = time.monotonic()
        self.generation = "host-%d-%d" % (os.getpid(), time.time())
        self.turn_number, self.active, self.granted = 0, False, False
        self.watcher = self.successor = None
        self.record = {}
        self.last_turn, self.posture, self.why, self.note = None, "attended", "", ""
        self.pending = ("", 0)      # the event read and not yet handled: a host that breaks hands it to main

    # ------------------------------------------------------------ files

    def path(self, name):
        return os.path.join(self.state, ".supervision-host" + name)

    def log(self, *words):
        path = self.path(".log")
        with contextlib.suppress(OSError):
            with open(path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write("\t".join([fb_common.stamp()] + [str(word).replace("\t", " ").replace("\n", " ") for word in words]) + "\n")
            lines = fb_common.read_text(path).splitlines(True)
            if len(lines) > 600:
                fb_common.write_text(path, "".join(lines[-400:]))

    def read_json(self, name):
        try:
            data = json.loads(fb_common.read_text(self.path(name)))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def write_json(self, name, data):
        fb_common.write_text(self.path(name), json.dumps(data) + "\n")

    def remove(self, name):
        with contextlib.suppress(OSError):
            os.remove(self.path(name))

    # ------------------------------------------------------------ ownership

    def still_owner(self):
        if self.owner:
            claim = fc_autoarm.read_claim(self.target) or {}
            if not claim.get("open") or claim.get("hook") != self.owner or not fc_watch.task_pid_alive(self.owner, claim.get("token")):
                return False
        return fc_session_lock.fm_session_lock_owned_by_self(fb_common.home())

    def own_or_stand_down(self, why="this session no longer owns supervision"):
        if not self.still_owner():
            self.log("stand-down", why)
            raise ToMain(["supervision-host stood down: " + why])

    def save_record(self):
        rows = [one for one in (self.watcher, self.successor) if one and not one.closed()]
        self.record["watchers"] = [[one.pid, one.identity] for one in rows]
        self.write_json("", self.record)

    def end_predecessor(self):
        """End what a predecessor left running, the predecessor first. The hook calls this too, when its host broke."""
        old = self.read_json("")
        pid, identity = (old.get("host") or [None, None])[:2]
        if pid != os.getpid():
            engine_lib.stop_recorded(pid, identity, engine_lib.STOP_GRACE + 20)
        old = self.read_json("") or old
        pid, identity = (old.get("engine") or [None, None])[:2]
        engine_lib.stop_recorded(pid, identity, engine_lib.STOP_GRACE)
        for pid, identity in old.get("watchers") or []:
            engine_lib.stop_recorded(pid, identity, 10)
            self.takeover = True        # its lock may still look alive
        engine_lib.reap({int(pid): identity for pid, identity in (old.get("descendants") or {}).items()})
        self.remove("-turn")
        self.release_leases()

    def activate(self):
        """Take the record after the predecessor."""
        self.end_predecessor()
        self.record = {"host": [os.getpid(), engine_lib.identity_of(os.getpid())]}
        self.save_record()
        self.active = True

    def release_leases(self):
        """Everything the session claimed and did not give back."""
        before = os.environ.get("FM_SUPERVISION_ACTOR")
        os.environ["FM_SUPERVISION_ACTOR"] = "branch"
        try:
            fc_lease.release_actor(self.state, "branch")
        except (OSError, fb_common.FirstboatError) as error:
            self.log("leases-kept", error)
        finally:
            if before is None:
                del os.environ["FM_SUPERVISION_ACTOR"]
            else:
                os.environ["FM_SUPERVISION_ACTOR"] = before

    def release_grant(self):
        with contextlib.suppress(OSError, fb_common.FirstboatError):
            fc_wake_grant.release(self.state, self.generation)

    def cleanup(self):
        for one in (self.successor, self.watcher):
            if one:
                one.stop()
        self.watcher = self.successor = None
        if not self.active:
            return
        if self.granted:
            self.release_grant()
            with contextlib.suppress(OSError, fb_common.FirstboatError):
                fc_wake_grant.deactivate(self.state, os.getpid(), self.generation)
        self.release_leases()
        self.remove("-turn")
        if (self.read_json("").get("host") or [None])[0] == os.getpid():
            self.remove("")

    # ------------------------------------------------------------ the watcher's cycles

    def elapsed(self):
        return time.monotonic() - self.started

    def boundary_reached(self):
        return self.elapsed() >= self.park_seconds

    def turn_crosses_boundary(self):
        return self.elapsed() + self.turn_timeout + self.grace >= self.park_seconds

    def boundary(self, line="", code=0):
        self.log("boundary", "after %ds" % self.elapsed())
        raise ToMain([line, "supervision-host: cycle boundary - the host ended its park at its bound; drain, acknowledge, and end the turn, "
                            "and the next park starts on its own"], code)

    def start_watcher(self):
        minutes = max(0.01, min(fc_autoarm.ROUND, (self.park_seconds - self.elapsed()) / 60 + 1))
        found = Watcher(self.target, self.takeover, minutes)
        self.takeover = False
        return found

    def start_successor(self):
        """The next cycle, seen alive (it holds the watcher's lock) or already closed with an event of its own."""
        self.successor = self.start_watcher()
        self.save_record()
        deadline = time.monotonic() + self.ready_timeout
        while time.monotonic() < deadline:
            if self.successor.closed():
                record = fc_autoarm.last_record(self.successor.text()) or {}
                return self.successor.child.returncode not in (2, 3, 4, 5) and bool(record.get("event"))
            if self.target.holder()[0] == self.successor.pid:
                return True
            with Stop.wait():
                time.sleep(0.1)
        return False

    def new_mail(self):
        """Rows no watcher tells, not looked at yet and shown to nobody."""
        seen = self.read_json("-mail").get("seq", 0)
        try:
            claims = fb_wake.read_claims(self.state)
            return [row for row in fb_wake.read_rows(self.state) if row["kind"] in MAIL and row["seq"] > seen and str(row["seq"]) not in claims]
        except fb_common.FirstboatError:
            return []

    def await_close(self):
        """("close", the watcher's line, its exit code) or ("mail", a line for the rows, 0)."""
        look = 0.0
        while True:
            if self.boundary_reached():
                self.boundary()
            if self.watcher.closed():
                return "close", self.watcher.text(), self.watcher.child.returncode
            if time.monotonic() >= look:
                look = time.monotonic() + SLOW_LOOK
                self.own_or_stand_down()
                rows = self.new_mail()
                if rows:
                    self.write_json("-mail", {"seq": max(row["seq"] for row in rows)})
                    parts = [{"event": row["kind"], "slugs": [row["key"]], "evidence": {"text": row["payload"]}} for row in rows]
                    line = dict(parts[0], **({"other": parts[1:]} if parts[1:] else {}))
                    return "mail", json.dumps(line), 0
            with Stop.wait():
                time.sleep(POLL)

    def settle_quiet(self):
        """Take the rows of a quiet timeout out of the queue: they tell nobody anything."""
        with contextlib.suppress(fb_common.FirstboatError):
            with fb_wake.Locked(self.state):
                rows, claims = fb_wake.read_rows(self.state), fb_wake.read_claims(self.state)
                kept = [row for row in rows if str(row["seq"]) in claims or not (row["kind"] in dispatch.IDLE or is_quiet_timeout(row["payload"]))]
                if len(kept) != len(rows):
                    fb_wake.write_rows(self.state, kept)

    # ------------------------------------------------------------ the latch

    def health_key(self, engine, model):
        key = engine_lib.fm_supervision_host_main_key()
        return "%s|%s|%s" % (key, engine, model) if key else None

    def health(self, engine, model):
        found = self.read_json("-health")
        key = self.health_key(engine, model)
        return found if key and found.get("key") == key else {"key": key, "errors": 0, "cooldown": 0, "retry_after": 0}

    def cooling(self, engine, model):
        found = self.health(engine, model)
        return found["cooldown"] > 0 and time.time() < found["retry_after"]

    def record_health(self, engine, model, error, reports):
        found = self.health(engine, model)
        if error:
            found["errors"] += 1
            if found["errors"] >= 2 or found["cooldown"]:
                if not found["cooldown"]:
                    found["cooldown"] = engine_lib.FM_SUPERVISION_HOST_COOLDOWN
                    self.note = ("supervision-host: the supervision session is paused after repeated engine errors; every wake reaches you for the "
                                 "next %d minutes, then one wake probes it again" % (found["cooldown"] // 60))
                else:
                    found["cooldown"] = min(COOLDOWN_MAX, found["cooldown"] * 2)
                found["retry_after"] = time.time() + found["cooldown"]
                self.log("latch", "errors=%d" % found["errors"], "cooldown=%ds" % found["cooldown"])
        elif reports:
            if found["cooldown"]:
                self.log("recovered", "after a successful probe")
            found.update(errors=0, cooldown=0, retry_after=0)
        elif found["cooldown"] and found["retry_after"] <= time.time():
            found["retry_after"] = time.time() + found["cooldown"]
        if found["key"]:
            self.write_json("-health", found)

    # ------------------------------------------------------------ one event

    def attended_refusal(self, line):
        """Why an attended event stays with main, or "" with the offer in self.offer."""
        why = engine_lib.fm_supervision_host_attended_ready()
        if why:
            return why
        if not engine_lib.fm_supervision_host_main_key():
            return "the main session could not be identified"
        engine, model, _ = engine_lib.fm_supervision_host_config()
        if self.cooling(engine, model):
            return "the supervision session is cooling down after engine errors"
        self.offer = dispatch.branch_offer_for_wake(self.state, line)
        return "" if self.offer["eligible"] else "main-only"

    def handled_before(self, line):
        """True when no row of this event is queued any more: an earlier turn took it together with its own."""
        try:
            queued = {(row["kind"], name) for row in fb_wake.read_rows(self.state) for name in dispatch.names_of(row["key"]) or [""]}
        except fb_common.FirstboatError:
            return False
        parts = dispatch.parts_of(line)
        return bool(parts) and not any((part["kind"], name) in queued for part in parts for name in part["names"] or [""])

    def conversation(self, engine, model):
        """(session, new|resume, turns so far, cost so far): the recorded one while it is this main session's and has turns left."""
        key = engine_lib.fm_supervision_host_main_key()
        old = self.read_json("-engine")
        if key and old.get("session") and (old.get("key"), old.get("engine"), old.get("model")) == (key, engine, model) \
                and old.get("turns", 0) < self.rotate_turns and os.path.isfile(self.path("-prompt")):
            return old["session"], "resume", old["turns"], old.get("conversation_cost", 0)
        fb_common.write_text(self.path("-prompt"), fc_branch_prompt.build())
        return str(uuid.uuid4()), "new", 0, 0

    def crew_words(self):
        return "Crew: one laptop project, root folder %s" % self.target.repo if self.target.repo else "Crew: the boats, and the Copilots of the laptop"

    def wake_text(self, line, session, mode):
        shown = line if len(line) <= WAKE_SHOWN else line[:WAKE_SHOWN] + "... (cut; the drain shows the rows)"
        message = "%s\n%s" % (shown, self.crew_words())
        if self.posture == "attended":
            return dispatch.branch_wake_prompt(message, REPORT_SURFACE, mirror=fc_host_mirror.feed(self.state, session, mode))
        import fb_afk_contract
        try:
            readback = fb_afk_contract.render_readback(fb_afk_contract.contract_path())
        except Exception:   # noqa: BLE001 - a damaged record: its presence is what counts, and the tail says that the words are missing
            readback = ""
        return dispatch.branch_wake_prompt(message, REPORT_SURFACE, dispatch.away_posture_tail(readback))

    def engine_environment(self, turn):
        env = dict(os.environ)
        for name in ("FM_SUPERVISION_ACTOR", "FM_BRANCH_REPORT_TURN", fc_lease_lib.HELD_IN):
            env.pop(name, None)
        env.update(FM_SUPERVISION_ACTOR="branch", FM_LEASE_HOLDER_PID=fc_lease_lib.lock_pid(), FM_BRANCH_REPORT_TURN=turn, FM_STATE_OVERRIDE=self.state,
                   FIRSTBOAT_HOME=fb_common.home())
        return env

    def engine_started(self, pid, identity, ledger):
        self.record.update(engine=[pid, identity], descendants={str(one): token for one, token in ledger.items()})
        self.save_record()

    def handle(self, line):
        """"handled", "main-only" (the turn starts attended and may not take it) or "failed" with self.why."""
        self.last_turn, self.note = None, ""
        self.posture = "away" if dispatch.afk_posture_record_present() else "attended"
        if self.posture == "attended":
            self.why = self.attended_refusal(line)
            if self.why:
                return "main-only"
            scope = self.offer
        else:
            scope = dispatch.scope_for_unread_wake(self.state, dispatch.is_heartbeat(line), True)
        if scope["corrupted"]:
            self.why = "a queued wake could not be read or resolved to a task record, so its scope is unknown"
            return "failed"
        if not scope["rows"]:
            self.log("no-op", "nothing for the branch to claim", line[:200])
            return "handled"
        engine, model, _ = engine_lib.fm_supervision_host_config()
        try:
            if not self.granted:
                fc_wake_grant.activate(self.state, os.getpid(), self.generation)
                self.granted = True
            fc_wake_grant.publish(self.state, self.generation, scope["rows"])
        except fb_common.FirstboatError as error:
            self.why = "main already claimed these wake rows" if error.code == fc_wake_grant.MAIN_OWNED else "the branch grant could not be published: %s" % error
            return "failed"
        try:
            return self.turn(line, scope, engine, model)
        finally:
            self.release_leases()
            self.release_grant()
            self.remove("-turn")

    def turn(self, line, scope, engine, model):
        self.own_or_stand_down()
        try:
            session, mode, turns, cost = self.conversation(engine, model)
        except (OSError, fb_common.FirstboatError) as error:
            self.why = "the branch prompt or engine conversation could not be prepared: %s" % error
            return "failed"
        self.turn_number += 1
        turn = self.last_turn = "%s.%d" % (self.generation, self.turn_number)
        first = "%s %s" % ((dispatch.parts_of(line) or [{"kind": "?"}])[0]["kind"], ",".join(scope["tasks"]))
        fb_common.write_text(self.path("-receipts"), "")
        self.write_json("-turn", {"turn": turn, "rows": scope["rows"], "tasks": scope["tasks"], "unscoped": scope["unscoped"], "wake": first, "posture": self.posture})
        try:
            message = self.wake_text(line, session, mode)
        except fb_common.FirstboatError as error:
            self.last_turn = None
            self.why = "the dialog mirror could not be read: %s" % error
            return "failed"
        if self.turn_crosses_boundary():
            self.last_turn = None
            self.boundary(line)
        folders = [self.state] if self.target.kind == "boats" else [self.target.repo, fb_common.home()]
        box = tempfile.TemporaryDirectory(prefix="firstboat-host-")
        results = [os.path.join(box.name, name) for name in ("result", "errors")]
        try:
            environment = self.engine_environment(turn)
            with Stop.wait():
                code = engine_lib.fm_supervision_engine_turn(engine, model, self.path("-prompt"), message, session, mode, self.turn_timeout, environment,
                                                             folders, results[0], results[1], self.grace, self.engine_started)
            usage = engine_lib.fm_supervision_engine_result(results[0], cost)
            with open(results[1], "rb") as handle:
                said = fb_common.scrub(handle.read(300).decode("utf-8", "replace"))
        finally:
            self.record.pop("engine", None), self.record.pop("descendants", None)
            with contextlib.suppress(OSError):
                box.cleanup()
        self.save_record()
        try:
            queued = set(row["seq"] for row in fb_wake.read_rows(self.state))
        except fb_common.FirstboatError:
            queued = set(scope["rows"])
        unacked = sorted(queued.intersection(scope["rows"]))
        receipts = fc_branch_report.receipts(self.state, turn)
        error = code != 0 or usage is None or usage["error"]
        self.record_health(engine, model, error, len(receipts))
        told = json.dumps(usage) if usage else "no result"
        if not error and receipts and not unacked:
            self.write_json("-engine", {"engine": engine, "model": model, "session": session, "key": engine_lib.fm_supervision_host_main_key(), "turns": turns + 1,
                                        "conversation_cost": usage["conversation_cost"]})
            if self.posture == "attended":
                fc_host_mirror.commit(self.state)
            self.log("handled", turn, self.posture, "reports=%d" % len(receipts), told, first)
            return "handled"
        self.remove("-engine")      # the next turn opens a new conversation: what went wrong in this one is not carried on
        self.log("failed", turn, self.posture, "exit=%s" % code, "reports=%d" % len(receipts), "unacked=%s" % (unacked or "none"), told, said, first)
        if code == engine_lib.TIMED_OUT:
            self.why = "the engine turn hit its %ds bound" % self.turn_timeout
        elif code == engine_lib.CANNOT_RUN:
            self.why = "the %s engine could not run" % engine
        elif code:
            self.why = "the engine turn failed (exit %s)" % code
        elif error:
            self.why = "the engine turn ended with an error or an incomplete result"
        elif not receipts:
            self.why = "the engine turn recorded no outcome for its wake"
        else:
            self.why = "the engine turn left its granted wake rows %s unacknowledged" % " ".join(map(str, unacked))
        return "failed"

    # ------------------------------------------------------------ the way to main

    def to_main(self, line, code, why, *more):
        self.log("to-main", why)
        raise ToMain([line, "supervision-host: " + why] + list(more) + [self.note], code)

    def returned_during_turn(self):
        """The visible outcomes an away turn recorded when the user came back in the middle of it: (rows, "") or ([], a warning)."""
        if not self.last_turn or self.posture != "away" or dispatch.afk_posture_record_present():
            return [], ""
        seqs = [seq for seq, _, _ in fc_branch_report.receipts(self.state, self.last_turn)]
        if not seqs:
            return [], ""
        try:
            return [row for row in outcome_store.lookup(self.state, seqs) if not row["silent"]], ""
        except (OSError, fb_common.FirstboatError):
            return [], ("supervision-host: outcome lookup failed for turn receipt rows %s; visible outcomes may require manual review" % ", ".join(map(str, seqs)))

    def after_turn(self, line, code, result):
        """End the park when main has something to do after this turn."""
        rows, warning = self.returned_during_turn()
        seqs = ", ".join(str(row["seq"]) for row in rows)
        lines = ["supervision-host: outcome %d for %s [%s]: %s" % (row["seq"], row["task"], row["verdict"], row["summary"]) for row in rows]
        if result == "failed":
            why = "the %s session could not take this wake: %s; this wake is yours" % ("away" if self.posture == "away" else "supervision", self.why)
            if rows:
                why += ", and the captain returned during its turn, so relay the visible outcomes it recorded (store rows %s, listed next) to the captain" % seqs
            elif warning:
                why += ", and the captain returned during its turn, but the recorded outcomes could not be verified"
            self.to_main(line, code, why, *(lines + [warning]))
        if rows:
            self.to_main("", 0, "the captain returned while the away session was handling this wake, which it finished after the return brief was rendered; "
                                "relay its visible outcomes (store rows %s, listed next) to the captain" % seqs, *lines)
        if warning:
            self.to_main("", 0, "the captain returned while the away session was handling this wake, but the recorded outcomes could not be verified; main must review them", warning)
        if self.last_turn and not dispatch.afk_posture_record_present():
            captain = [str(seq) for seq, verdict, _ in fc_branch_report.receipts(self.state, self.last_turn) if verdict == "captain"]
            if captain:
                where = "--repo \"%s\"" % self.target.repo if self.target.repo else "--boats"
                self.to_main("", 0, "branch-outcome: the supervision session handled this wake and recorded captain outcomes for you (store rows %s); run "
                                    "fb_wake.py drain %s --actor captain, act on its branch_outcomes, and acknowledge them with the command it prints" % (", ".join(captain), where))

    def pass_through(self, line, code, why, errors=""):
        self.log("pass-through", why, line[:200])
        if errors:
            sys.stderr.write(errors + "\n")
        raise ToMain([line], code)

    def run_once(self):
        """One event of the watcher, or one look into the mailbox."""
        self.pending = ("", 0)
        what, line, code = self.await_close()
        self.pending = (line, code)
        if what == "close":
            errors = self.watcher.errors()
            self.watcher.stop()
            self.watcher = None
            if is_quiet_timeout(line):
                self.settle_quiet()
                self.own_or_stand_down()
                self.watcher = self.start_watcher()
                self.save_record()
                return
            record = fc_autoarm.last_record(line) or {}
            if not record.get("event") or record["event"] in fc_autoarm.QUIET + ("error",) or code in (2, 3, 4, 5):
                self.pass_through(line, code, "a close without a wake", errors)
        if not dispatch.afk_posture_record_present():
            if what == "close" and self.handled_before(line):
                self.log("no-op", "its rows were handled with an earlier wake", line[:200])
                self.own_or_stand_down()
                self.watcher = self.start_watcher()
                self.save_record()
                return
            why = self.attended_refusal(line)
            if why:
                self.pass_through(line, code, "attended: " + why)
        else:
            found = engine_lib.fm_supervision_host_config()
            if found is None:
                self.to_main(line, code, "the home no longer runs the supervision host")
            if not found[0]:
                self.to_main(line, code, "no supervision engine runs here: %s; this wake is yours" % found[2])
            if self.cooling(found[0], found[1]):
                self.to_main(line, code, "the away session is paused after repeated engine errors until %s; this wake is yours"
                             % time.strftime("%H:%M", time.localtime(self.health(found[0], found[1])["retry_after"])))
        self.own_or_stand_down()
        if self.turn_crosses_boundary():
            self.boundary(line, code)
        if what == "close" and not self.start_successor():
            self.to_main(line, code, "the successor watcher cycle could not be verified before handling; this wake is yours")
        result = self.handle(line)
        if result == "main-only":
            self.pass_through(line, code, "attended: " + self.why)
        self.after_turn(line, code, result)
        if self.successor:
            self.watcher, self.successor = self.successor, None

    def park(self):
        """The whole park; (lines, exit code)."""
        try:
            self.own_or_stand_down("this session does not own supervision")
            self.activate()
            self.log("start", self.generation, self.target.kind)
            self.watcher = self.start_watcher()
            self.save_record()
            while True:
                self.run_once()
        except ToMain as end:
            return [line for line in end.lines if line], end.code
        except SystemExit as stop:
            line = self.pending[0]
            if not line:
                raise
            return [line, "supervision-host: the host was stopped before it had handled this wake; this wake is yours"], stop.code
        except Exception as error:   # noqa: BLE001 - an event must not go down with its host
            self.log("broken", repr(error))
            line, code = self.pending
            return [one for one in (line, "supervision-host: the host broke (%s); this wake is yours" % fb_common.scrub(repr(error))[:300]) if one], code
        finally:
            self.cleanup()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_supervision_host.py", description="Own the watcher's cycles and hand routine events to a headless session.")
    parser.add_argument("command", choices=("park",))
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--boats", action="store_true")
    where.add_argument("--repo")
    parser.add_argument("--park-seconds", type=float, default=PARK_SECONDS)
    parser.add_argument("--owner", type=int, help="the pid of the hook that started this host")
    parser.add_argument("--takeover", action="store_true", help="the first watcher replaces a running one")
    args = parser.parse_args(argv)
    fc_lease_lib.fm_lease_forbid_branch("fc_supervision_host.py park")
    repo = os.path.abspath(args.repo) if args.repo else None
    target = fc_autoarm.Target("crew", os.path.join(repo, ".firstclaude"), repo) if repo else fc_autoarm.Target("boats", fb_common.home())
    for name in ("SIGTERM", "SIGHUP", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), Stop.arrived)
    lines, code = Host(target, args.park_seconds, args.owner, args.takeover).park()
    if lines:
        sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("utf-8"))
        sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
