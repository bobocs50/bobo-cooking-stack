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

test_fc_secondmate_reconcile.py - the cooldown-limited reconcile ask. Run: python3 test_fc_secondmate_reconcile.py

The cases of tests/fm-secondmate-reconcile.test.sh, on temp homes. fb_inbox.py is a fake that writes down each note and,
like the real one, keeps one note per --request-id.

Left out:
  test_a_markerless_remote_secondmate_is_nudged_once_per_window - remote homes are not ported.
  test_a_stale_remote_route_is_refused - remote homes are not ported.
  test_route_replacement_during_send_is_refused - remote homes are not ported.
  test_bearings_request_returns_before_remote_delivery_and_supervision_sends_later - needs a remote home, firstmate's
    bearings snapshot and its watcher; none of the three is part of this work.
Narrowed: test_the_ask_never_arms_a_reply_expectation_or_a_re_ring checks the reply expectation; firstmate's re-ring
ladder has no counterpart here.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402
from fc_mate_testing import Bench, get, put  # type: ignore[import-not-found]  # noqa: E402

SCRIPT = "fc_secondmate_reconcile.py"

INBOX = """
import json, os, sys, time
argv = sys.argv[1:]
text = sys.stdin.buffer.read().decode("utf-8")
ident = argv[argv.index("--request-id") + 1]
signal, release = os.environ.get("FAKE_SEND_SIGNAL"), os.environ.get("FAKE_SEND_RELEASE")
if signal:
    open(signal, "w").close()
    while not os.path.exists(release):
        time.sleep(0.01)
time.sleep(float(os.environ.get("FAKE_SEND_SLEEP", "0")))
folder = os.path.join(os.environ["FC_HOME"], "inbox")
os.makedirs(folder, exist_ok=True)
with open(os.path.join(folder, ident), "w", encoding="utf-8") as out:
    out.write(text)
"""


def snapshot(*records):
    return {"schema": "fc-fleet-snapshot.v1", "generated": "2026-08-26T00:00:00Z", "secondmate_current": {"records": list(records)}}


def row(mate, kind="orphan_in_flight", ids=("ghost",), gen=None):
    inventory = {"kind": kind, "ids": list(ids)}
    return {"id": mate, "home": "/tmp/" + mate, "spawn_gen": "spawn-" + mate if gen is None else gen,
            "current": {"state": "captain_decision", "reason": None}, "invalidity": inventory, "reconcile_inventory": inventory}


class Reconcile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bench = Bench(folder.name)
        self.bench.env["FC_INBOX_SCRIPT"] = put(self.bench.path("fakes", "inbox.py"), INBOX)
        self.state = os.path.join(self.bench.main, "state")
        self.mate = self.add_mate("mate")
        self.snap = self.bench.path("snapshot.json")
        self.write(row("mate"))

    def add_mate(self, mate, gen=None):
        home = self.bench.mate(mate)
        self.meta(mate, home, gen or "spawn-" + mate)
        return home

    def meta(self, mate, home, gen):
        put(os.path.join(self.state, mate + ".meta"), "kind=secondmate\nspawn_gen=%s\nhome=%s\nprojects=sample\n" % (gen, home))

    def write(self, *records, path=None):
        return put(path or self.snap, json.dumps(snapshot(*records)))

    def call(self, *args, **env):
        return self.bench.run(SCRIPT, *args, home=self.bench.main, **env)

    def notify(self, snap=None, **env):
        code, record, out = self.call("notify", "--snapshot", snap or self.snap, **env)
        self.assertIsNotNone(record, out)
        return code, record.get("lines", [])

    def inbox(self, mate="mate"):
        folder = self.bench.path(mate, "inbox")
        return [get(os.path.join(folder, name)) for name in sorted(os.listdir(folder))] if os.path.isdir(folder) else []

    def nudge_file(self, mate="mate"):
        return os.path.join(self.state, mate + ".reconcile-nudged")

    def age(self, mate, seconds):
        put(self.nudge_file(mate), "%d\n" % (int(time.time()) - seconds))

    def requests(self):
        folder = os.path.join(self.state, "reconcile-notify")
        names = os.listdir(folder) if os.path.isdir(folder) else []
        return sorted(os.path.join(folder, name) for name in names if name.startswith("request-"))

    def test_reconcile_request_rejects_an_unbounded_input_without_filling_storage(self):
        env = dict(self.bench.env, FC_HOME=self.bench.main, FC_RECONCILE_REQUEST_MAX_BYTES="64")
        child = subprocess.Popen([sys.executable, os.path.join(HERE, SCRIPT), "request", "--snapshot", "-"], env=env,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        def feed():
            try:
                while child.poll() is None:
                    child.stdin.write(b"x\n" * 4096)
            except (OSError, ValueError):
                pass

        writer = threading.Thread(target=feed, daemon=True)
        writer.start()
        self.assertNotEqual(child.wait(timeout=10), 0)
        writer.join(10)
        child.stdout.close()
        child.stderr.close()
        try:
            child.stdin.close()
        except OSError:
            pass
        self.assertEqual(os.listdir(os.path.join(self.state, "reconcile-notify")), [])

    def test_reconcile_request_requires_one_snapshot_document(self):
        stream = put(self.bench.path("stream.json"), get(self.snap) + "\n" + get(self.snap))
        self.assertEqual(self.call("request", "--snapshot", stream)[0], 2)
        self.assertEqual(self.requests(), [])
        self.write(row("mate", kind=None))
        self.assertEqual(self.call("request", "--snapshot", self.snap)[1]["result"], "not-needed")

    def test_reconcile_requests_coalesce_per_target_until_delivery(self):
        self.add_mate("b")
        self.write(row("mate", ids=["a-1"]), row("b", ids=["b-1"]))
        for _ in range(3):
            self.assertEqual(self.call("request", "--snapshot", self.snap)[0], 0)
        self.assertEqual(len(self.requests()), 2)
        bearings = put(self.bench.path("bearings.json"), json.dumps({"schema": "fc-bearings.v1", "secondmate_reconcile": [
            {"id": mate, "spawn_gen": "spawn-" + mate, "host": None, "kind": "orphan_in_flight", "ids": []} for mate in ("mate", "b")]}))
        self.assertEqual(self.call("request", "--snapshot", bearings)[0], 0)
        self.assertEqual(len(self.requests()), 2)
        self.write(row("mate", gen="spawn-v2"), row("b"))
        self.meta("mate", self.mate, "spawn-v2")
        self.assertEqual(self.call("request", "--snapshot", self.snap)[0], 0)
        self.assertEqual(len(self.requests()), 2)
        records = [one for path in self.requests() for one in json.loads(get(path))["secondmate_current"]["records"]]
        self.assertEqual([one["spawn_gen"] for one in records if one["id"] == "mate"], ["spawn-v2"])

        locks = [os.path.join(self.state, ".%s.reconcile.lock" % mate) for mate in ("mate", "b")]
        for path in locks:
            self.assertTrue(fc_home.try_lock(path))
        code, record, out = self.call("process-requests")
        self.assertEqual((code, record["deferred"], len(self.requests())), (1, 2, 2), out)
        fc_home.unlock(locks[0])
        code, record, out = self.call("process-requests")
        self.assertEqual((code, record["processed"], record["deferred"]), (1, 1, 1), out)
        self.assertTrue(get(self.nudge_file("mate")))
        self.assertEqual(json.loads(get(self.requests()[0]))["secondmate_current"]["records"][0]["id"], "b")
        fc_home.unlock(locks[1])
        self.assertEqual(self.call("process-requests")[0], 0)
        self.assertEqual(os.listdir(os.path.join(self.state, "reconcile-notify")), [])
        self.assertEqual((len(self.inbox("mate")), len(self.inbox("b"))), (1, 1))

    def test_an_inventory_mismatch_asks_the_mate_once_per_window(self):
        self.write(row("mate", ids=["stale-scout", "watch-row"]))
        self.assertEqual(self.notify(), (0, ["sent: mate orphan_in_flight"]))
        self.assertEqual(len(self.inbox()), 1)
        self.assertIn("check your current books", self.inbox()[0])
        self.assertNotIn("stale-scout", self.inbox()[0])
        self.assertTrue(self.inbox()[0].startswith(fc_home.FROM_FIRSTBOAT + "delivery="))
        for _ in range(3):
            code, lines = self.notify()
            self.assertEqual((code, lines[0].split()[:2]), (0, ["cooldown:", "mate"]))
        self.assertEqual(len(self.inbox()), 1)
        self.assertEqual(self.call("nudged", "mate")[1]["nudged"], get(self.nudge_file()).strip())

    def test_a_mismatch_still_there_after_the_window_earns_one_more_nudge(self):
        self.notify()
        self.age("mate", 14000)
        self.assertTrue(self.notify()[1][0].startswith("cooldown: mate"))
        self.assertEqual(len(self.inbox()), 1)
        self.age("mate", 14500)
        self.assertEqual(self.notify()[1], ["sent: mate orphan_in_flight"])
        self.assertEqual(len(self.inbox()), 2)
        self.notify()
        self.assertEqual(len(self.inbox()), 2)

    def test_the_cooldown_starts_when_delivery_finishes(self):
        started = int(time.time())
        self.assertEqual(self.notify(FAKE_SEND_SLEEP="2")[0], 0)
        self.assertGreaterEqual(int(get(self.nudge_file())), started + 2)

    def test_the_window_is_four_hours(self):
        now = 2000000000
        code = ("import sys, time; sys.path.insert(0, %r); time.time = lambda: %d; import fc_secondmate_reconcile as r; "
                "sys.exit(r.main(['notify', '--snapshot', %r]))" % (HERE, now, self.snap))
        env = dict(self.bench.env, FC_HOME=self.bench.main)
        for seconds, expected in ((14399, "cooldown: mate"), (14401, "sent: mate")):
            put(self.nudge_file(), "%d\n" % (now - seconds))
            found = subprocess.run([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            self.assertIn(expected, json.loads(found.stdout.decode())["lines"][0])

    def test_each_home_carries_its_own_cooldown(self):
        self.add_mate("other")
        self.write(row("mate"), row("other", kind="unowned_current"))
        self.assertEqual(self.notify()[1], ["sent: mate orphan_in_flight", "sent: other unowned_current"])
        self.assertEqual((len(self.inbox("mate")), len(self.inbox("other"))), (1, 1))
        self.age("mate", 14500)
        lines = self.notify()[1]
        self.assertEqual(lines[0], "sent: mate orphan_in_flight")
        self.assertTrue(lines[1].startswith("cooldown: other"))

    def test_the_ask_never_arms_a_reply_expectation_or_a_re_ring(self):
        self.notify()
        self.assertEqual(len(self.inbox()), 1)
        self.assertFalse(os.path.exists(os.path.join(self.state, "pending-replies")))
        self.assertNotIn("corr", self.inbox()[0])

    def test_a_readable_home_without_a_mismatch_is_never_asked(self):
        for kind in ("child_current_unavailable", None):
            self.write(row("mate", kind=kind))
            self.assertEqual(self.notify(), (0, []))
        self.assertEqual(self.inbox(), [])

    def test_the_parent_never_changes_the_mates_own_files(self):
        def tree():
            return {os.path.join(folder, name): get(os.path.join(folder, name))
                    for folder, _, names in os.walk(self.mate) for name in names if os.path.basename(folder) != "inbox"}

        before = tree()
        self.assertTrue(before)
        self.assertEqual(self.notify()[0], 0)
        self.assertEqual(tree(), before)

    def test_a_failed_send_is_retried_on_the_next_run(self):
        self.write(row("absent-mate"))
        self.assertEqual(self.notify(), (1, ["failed: absent-mate orphan_in_flight"]))
        self.assertFalse(os.path.exists(self.nudge_file("absent-mate")))
        self.write(row("mate"))
        self.bench.env["FC_INBOX_SCRIPT"] = put(self.bench.path("fakes", "no.py"), "import sys\nsys.exit(1)\n")
        self.assertEqual(self.notify(), (1, ["failed: mate orphan_in_flight"]))
        self.assertFalse(os.path.exists(self.nudge_file()))

    def test_busy_lifecycle_locks_never_hold_up_the_digest(self):
        for name in (".mate.reconcile.lock", ".control-mate.lock", ".meta-mate.lock"):
            lock = os.path.join(self.state, name)
            self.assertTrue(fc_home.try_lock(lock))
            self.assertEqual(self.notify(), (0, ["skipped: mate lock"]))
            fc_home.unlock(lock)
            self.assertFalse(os.path.exists(self.nudge_file()))

    def test_concurrent_recaps_send_one_instruction(self):
        env = dict(self.bench.env, FC_HOME=self.bench.main)
        argv = [sys.executable, os.path.join(HERE, SCRIPT), "notify", "--snapshot", self.snap]
        children = [subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(2)]
        for child in children:
            child.wait(timeout=60)
        self.assertEqual(len(self.inbox()), 1)

    def test_a_delayed_snapshot_never_prescribes_a_stale_repair(self):
        old = self.write(row("mate", ids=["already-repaired"]), path=self.bench.path("old.json"))
        new = self.write(row("mate", kind="unowned_current", ids=["current-row"]), path=self.bench.path("new.json"))
        self.assertEqual(self.notify(old)[1], ["sent: mate orphan_in_flight"])
        self.assertTrue(self.notify(new)[1][0].startswith("cooldown: mate"))
        self.assertEqual(len(self.inbox()), 1)
        self.assertIn("check your current books", self.inbox()[0])
        self.assertNotIn("already-repaired", self.inbox()[0])
        self.assertNotIn("current-row", self.inbox()[0])

    def test_a_stale_snapshot_never_targets_a_replacement_mate(self):
        self.meta("mate", self.mate, "spawn-replacement")
        self.assertEqual(self.notify(), (0, ["stale: mate orphan_in_flight"]))
        self.assertEqual(self.inbox(), [])
        self.assertFalse(os.path.exists(self.nudge_file()))

    def test_teardown_cannot_leave_its_replacement_in_cooldown(self):
        signal, release = self.bench.path("sending"), self.bench.path("release")
        env = dict(self.bench.env, FC_HOME=self.bench.main, FAKE_SEND_SIGNAL=signal, FAKE_SEND_RELEASE=release)
        child = subprocess.Popen([sys.executable, os.path.join(HERE, SCRIPT), "notify", "--snapshot", self.snap], env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        while not os.path.exists(signal):
            self.assertIsNone(child.poll())
            time.sleep(0.01)

        def teardown():
            with fc_home.lock(os.path.join(self.state, ".control-mate.lock"), 30):
                with fc_home.lock(os.path.join(self.state, ".meta-mate.lock"), 30):
                    fc_home.remove(self.nudge_file())
                    self.meta("mate", self.mate, "spawn-replacement")

        lifecycle = threading.Thread(target=teardown)
        lifecycle.start()
        time.sleep(0.2)
        put(release, "")
        child.communicate(timeout=60)
        lifecycle.join(60)
        self.assertFalse(lifecycle.is_alive())
        self.assertFalse(os.path.exists(self.nudge_file()))

    def test_a_row_with_no_identity_at_all_fails_loudly(self):
        self.write(row("mate", gen=""))
        self.assertEqual(self.notify(), (1, ["failed: mate orphan_in_flight"]))
        self.assertEqual(self.inbox(), [])
        self.assertFalse(os.path.exists(self.nudge_file()))

    def test_a_remote_row_is_skipped_as_not_ported(self):
        self.write(dict(row("mate"), spawn_gen=None, host="far"))
        self.assertEqual(self.call("request", "--snapshot", self.snap)[0], 0)
        self.assertEqual(self.call("process-requests")[1]["processed"], 1)
        self.assertEqual(self.notify(), (0, ["skipped-remote: mate orphan_in_flight"]))
        self.assertEqual(self.inbox(), [])


if __name__ == "__main__":
    unittest.main()
