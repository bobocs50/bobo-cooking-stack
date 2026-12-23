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

test_fc_secondmate_restart.py - restart secondmates, their open records first. Run: python test_fc_secondmate_restart.py

From tests/fm-secondmate-restart.test.sh; a case keeps its name. xterm and claude are faked, the mailbox is the real one; the
test itself writes the answer a mate would give, through fc_parent_channel.py.
Left out: test_remote_* and test_unreachable_host_* (other machines); test_local_restart_uses_the_home_pin_* and
test_native_ultra_* (runtime pins); test_already_current_* and test_t3_mate_* (fm-update.sh and other runtimes);
test_result_published_while_reaping_is_honored (a worker here answers on its own pipe, there is no result file to race).
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_home  # noqa: E402
import fc_launch  # noqa: E402
import fc_pending_reply as pending  # noqa: E402
import fc_secondmate_restart as restart  # noqa: E402
from fc_mate_testing import Bench, get, put  # noqa: E402


class Restart(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bench = Bench(temp.name)
        self.code = self.bench.skill()
        self.bench.terminal()
        self.home = fc_home.Home(self.bench.main, overrides=False)
        self.state = self.home.state
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for name in os.listdir(os.path.join(self.state, "pids")) if os.path.isdir(os.path.join(self.state, "pids")) else []:
            if name.endswith(".json"):
                try:
                    fc_launch.stop(self.state, name[:-5])
                except fc_launch.LaunchError:
                    pass

    def mate(self, mate):
        """Seeded and launched. Returns its home."""
        path = self.bench.path(mate + "-home")
        for args in (("seed", mate, path, "--no-projects", "--charter", "work", "--scope", "work"), ("launch", mate, "--allow-once")):
            code, _, text = self.bench.run("fc_secondmate.py", *args, home=self.bench.main)
            self.assertEqual(code, 0, text)
        return path

    def pid(self, mate="ios"):
        return json.loads(get(os.path.join(self.state, "pids", mate + ".json")))["pid"]

    def start(self, *mates, wait=30):
        env = dict(self.bench.env, FC_HOME=self.bench.main, FC_SECONDMATE_PERSIST_WAIT=str(wait), FC_SECONDMATE_PERSIST_POLL="1")
        return subprocess.Popen([sys.executable, os.path.join(HERE, "fc_secondmate_restart.py")] + list(mates), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def end(self, running, code):
        said = running.communicate(timeout=90)[0].decode("utf-8")
        self.assertEqual(running.returncode, code, said)
        record = json.loads(said.splitlines()[-1])
        return {row["id"]: row for row in record["secondmates"]}

    def asked(self, mate="ios", count=1):
        """The ids of the requests that reached this mate, once there are count."""
        deadline = time.time() + 30
        while True:
            found = [note["request_id"] for note in self.bench.notes(self.bench.path(mate + "-home"))]
            if len(found) >= count and pending.get(self.state, found[-1], "delivered_epoch"):
                return found
            self.assertLess(time.time(), deadline)
            time.sleep(0.05)

    def answer(self, corr, mate="ios"):
        code, _, text = self.bench.run("fc_parent_channel.py", "report", "done", corr, "written down", home=self.bench.path(mate + "-home"))
        self.assertEqual(code, 0, text)

    def test_persist_gates_and_asks_only_for_open_records(self):
        self.mate("ios")
        before = self.pid()
        row = self.end(self.start("ios", wait=2), 3)["ios"]
        self.assertEqual(row["result"], "nudged")
        self.assertIn("did not confirm within 2s", row["why"])
        self.assertEqual(self.pid(), before)
        texts = [note["text"] for note in self.bench.notes(self.bench.path("ios-home"))]
        self.assertIn("persist the open work", texts[0])
        self.assertIn("Do NOT run the memory, learnings, or captain-preference sweeps", texts[0])
        self.assertIn("read skills/firstboat/SKILL.md", texts[1])
        self.assertEqual(pending.get(self.state, self.asked()[0], "phase"), "awaiting_report")

    def test_persist_precedes_restart(self):
        """also test_already_current_mate_restarts_end_to_end: a new session, on the new page, with the recorded settings"""
        path = self.mate("ios")
        before, page = self.pid(), os.path.join("skills", "firstboat", "SKILL.md")
        put(os.path.join(self.code, page), "the new page\n")
        self.bench.git(self.code, "commit", "-qam", "two")
        running = self.start("ios")
        corr = self.asked()[0]
        time.sleep(1.5)
        self.assertEqual((self.pid(), running.poll()), (before, None))
        self.answer(corr)
        self.assertEqual(self.end(running, 0)["ios"]["result"], "restarted")
        self.assertNotEqual(self.pid(), before)
        self.assertEqual(fc_launch.probe(before)[0], False)
        self.assertEqual(get(os.path.join(path, page)), "the new page\n")

    def in_process(self, resolve, wait=0):
        """restart() here, with the restart worker replaced."""
        self.bench.mate("ios", "ios-home")
        put(self.home.meta("ios"), "kind=secondmate\nharness=claude\nhome=%s\n" % self.bench.path("ios-home"))
        worker = [sys.executable, "-c", "print('{\"ok\": true, \"pid\": 7}')"]
        with mock.patch.dict(os.environ, self.bench.env), mock.patch.object(restart.fc_secondmate, "session_state", return_value="alive"), \
                mock.patch.object(restart.pending, "try_resolve", side_effect=resolve), \
                mock.patch.object(restart, "start", lambda home, mate: subprocess.Popen(worker, stdout=subprocess.PIPE)):
            return restart.restart(self.home, ["ios"], wait, 1)["secondmates"][0]["result"]

    def test_arrived_answer_precedes_deadline_check(self):
        self.assertEqual(self.in_process([True]), "restarted")

    def test_answer_between_resolution_and_timeout_wins(self):
        self.assertEqual(self.in_process([False, True]), "restarted")

    def test_unprovable_runtime_falls_back(self):
        self.mate("ios")
        fc_launch.stop(self.state, "ios")
        row = self.end(self.start("ios"), 3)["ios"]
        self.assertEqual(row["result"], "nudged")
        self.assertIn("no live session", row["why"])
        self.assertEqual(len(self.bench.notes(self.bench.path("ios-home"))), 1)
        fc_home.put(self.home.meta("ios"), harness="other")
        self.assertIn("runtime 'other'", self.end(self.start("ios"), 3)["ios"]["why"])

    def test_unknown_mate_is_accounted_for(self):
        rows = self.end(self.start("ghost", "ghost"), 3)
        self.assertEqual((list(rows), rows["ghost"]["result"]), (["ghost"], "unreached"))

    def test_refused_restart_falls_back_without_claiming_a_reload(self):
        """also test_post_stop_failure_is_reported_unreached: what a failed restart did is unknown"""
        path = self.mate("ios")
        before, running = self.pid(), self.start("ios")
        corr = self.asked()[0]
        os.remove(os.path.join(path, "data", "charter.md"))
        self.answer(corr)
        row = self.end(running, 3)["ios"]
        self.assertEqual(row["result"], "unreached")
        self.assertRegex(row["why"], "outcome is unknown: .*no charter")
        self.assertEqual(self.pid(), before)
        self.assertEqual(fc_launch.probe(before)[0], True)

    def test_concurrent_reply_cannot_release_persist_gate(self):
        self.mate("ios")
        other = pending.create(self.home, "ios", "another request")
        pending.confirm(self.state, other)
        before, running = self.pid(), self.start("ios", wait=3)
        self.asked()
        self.answer(other)
        self.assertEqual(self.end(running, 3)["ios"]["result"], "nudged")
        self.assertEqual(self.pid(), before)

    def test_persist_waits_are_polled_together(self):
        """also test_relaunches_do_not_block_persist_polling: the second answer restarts its mate while the first still waits"""
        for mate in ("ios", "web"):
            self.mate(mate)
        before = self.pid("web")
        running = self.start("ios", "web", wait=8)
        self.asked("ios")
        self.answer(self.asked("web")[0], "web")
        deadline = time.time() + 7
        while self.pid("web") == before and time.time() < deadline:
            time.sleep(0.05)
        self.assertNotEqual(self.pid("web"), before)
        self.assertIsNone(running.poll())
        self.assertEqual({mate: row["result"] for mate, row in self.end(running, 3).items()}, {"ios": "nudged", "web": "restarted"})

    def test_unpublished_worker_result_is_accounted_for(self):
        worker = subprocess.Popen([sys.executable, "-c", "import os; os._exit(9)"], stdout=subprocess.PIPE)
        row = restart.outcome("ios", worker)
        self.assertEqual((row["result"], row["why"]), ("unreached", "the restart outcome is unknown: the restart worker exited before publishing an outcome"))

    def test_bad_settings_are_refused(self):
        for name, value in (("FC_SECONDMATE_PERSIST_WAIT", "soon"), ("FC_SECONDMATE_PERSIST_POLL", "0")):
            self.assertEqual(self.bench.run("fc_secondmate_restart.py", "ios", home=self.bench.main, **{name: value})[0], 2)
        self.assertEqual(self.bench.run("fc_secondmate_restart.py", "../x", home=self.bench.main)[0], 2)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    import run_tests
    sys.exit(run_tests.in_parts(4))
