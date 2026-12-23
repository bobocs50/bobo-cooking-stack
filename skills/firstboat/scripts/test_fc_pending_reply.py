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

test_fc_pending_reply.py - requests to a secondmate and their answers. Run: python test_fc_pending_reply.py

From tests/fm-pending-reply.test.sh (the record cases) and tests/fm-send-secondmate-marker.test.sh. A case keeps its name.
Left out: test_explicit_window_is_not_marked and test_key_path_is_not_marked (panes); every case about the automatic repeat, the
escalation, the busy observation, the watcher's tick, the wrong-home scan and remote replies (not ported, see fc_pending_reply.py);
test_restart_preserves_expectation_* (a record is a file, each command here is a new process); test_new_id_falls_back_without_openssl.
"""

import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_home  # noqa: E402
import fc_pending_reply as pending  # noqa: E402
from fc_mate_testing import Bench, put  # noqa: E402


class Requests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bench = Bench(temp.name)
        self.main, self.state = self.bench.main, os.path.join(self.bench.main, "state")
        self.home = fc_home.Home(self.main, overrides=False)
        self.mate = self.bench.mate("ios")
        put(os.path.join(self.state, "ios.meta"), "kind=secondmate\nhome=%s\n" % self.mate)

    def send(self, text="how far is the login?", mate="ios", code=0, **env):
        got, record, said = self.bench.run("fc_pending_reply.py", "send", mate, text, home=self.main, **env)
        self.assertEqual(got, code, said)
        return record

    def open(self):
        return [row["corr"] for row in self.bench.run("fc_pending_reply.py", "list", home=self.main)[1]["requests"]]

    def answer(self, *args, home=None):
        return self.bench.run("fc_parent_channel.py", "report", *args, home=home or self.mate)[0]

    def test_exact_secondmate_task_id_is_marked(self):
        """also test_secondmate_target_is_marked and test_fm_send_marked_secondmate_creates_pending_and_embeds_corr"""
        corr = self.send()["corr"]
        note, = self.bench.notes(self.mate)
        self.assertEqual((note["request_id"], note["source"]), (corr, "firstboat"))
        self.assertEqual([row[:2] for row in self.bench.rings(self.mate)], [("note", note["id"])])
        self.assertEqual(note["text"], "[fc-from-firstboat]\u2063corr=%s how far is the login?" % corr)

    def test_crewmate_target_is_not_marked(self):
        put(os.path.join(self.state, "fix.meta"), "kind=ship\n")
        self.send(mate="fix", code=1)
        self.send(mate="nobody", code=1)
        self.assertEqual(self.bench.notes(self.mate), [])

    def test_marker_transformation_is_idempotent(self):
        """also test_marker_is_label_plus_invisible_separator and test_marked_send_preserves_trailing_newlines"""
        once = pending.embed("text\n\n", "a" * 16)
        self.assertEqual(once, fc_home.FROM_FIRSTBOAT + "corr=" + "a" * 16 + " text\n\n")
        self.assertEqual(pending.embed(once, "a" * 16), once)
        self.assertEqual(pending.embed(once, "b" * 16), once.replace("a" * 16, "b" * 16))
        self.assertFalse(fc_home.FROM_FIRSTBOAT.isascii())

    def test_normal_correlated_reply_resolves_once(self):
        """also test_helper_report_resolves and test_transport_success_is_not_reply_success"""
        corr = self.send()["corr"]
        self.assertEqual(self.open(), [corr])
        self.assertEqual(self.answer("done", corr, "half way"), 0)
        self.assertEqual(self.open(), [])
        self.assertEqual(pending.get(self.state, corr, "resolved_via"), "helper")
        rows = self.bench.run("fc_pending_reply.py", "list", "--all", home=self.main)[1]["requests"]
        self.assertIn("half way", rows[0]["answer"])

    def test_document_pointer_resolves(self):
        corr = self.send()["corr"]
        self.answer("--doc", "data/x/report.md", "done", corr, "see it")
        self.assertTrue(pending.try_resolve(self.state, corr))
        self.assertEqual(pending.get(self.state, corr, "resolved_via"), "document")

    def test_unrelated_and_stale_corr_cannot_resolve(self):
        corr = self.send()["corr"]
        put(os.path.join(self.state, "ios.status"), "done: other\ndone [corr=%s]: old\ndone xcorr=%s: x\ndone corr=%sff: x\n" % ("0" * 16, corr, corr))
        self.assertEqual(self.open(), [corr])

    def test_another_mates_echo_cannot_resolve(self):
        corr = self.send()["corr"]
        self.answer("done", corr, "not mine", home=self.bench.mate("web"))
        self.assertEqual(self.open(), [corr])

    def test_failed_send_discards_undelivered_expectation(self):
        self.send(code=1, **self.bench.broken(FAKE_INBOX_FAILS="1"))
        self.assertEqual(pending.records(self.state), [])

    def test_a_missing_inbox_is_a_failed_send(self):
        self.send(code=1, FC_INBOX_SCRIPT=self.bench.path("none.py"))
        self.assertEqual(pending.records(self.state), [])

    def test_delivery_confirmation_fallback_reconciles(self):
        """also test_undelivered_records_are_scan_immutable"""
        corr = pending.create(self.home, "ios", "x")
        self.assertFalse(pending.try_resolve(self.state, corr))
        pending.prepare(self.state, corr)
        self.assertTrue(pending.unresolved_attempt(self.state, corr))
        self.assertFalse(pending.reconcile(self.state, corr))
        put(pending.confirmation(self.state, corr), "attempted=%d\n" % (time.time() - 121))
        self.assertTrue(pending.reconcile(self.state, corr))
        self.assertEqual(pending.get(self.state, corr, "phase"), "delivery_unknown")
        put(pending.confirmation(self.state, corr), "confirmed=77\n")
        self.assertTrue(pending.reconcile(self.state, corr))
        self.assertEqual([pending.get(self.state, corr, name) for name in ("phase", "delivered_epoch")], ["awaiting_report", "77"])

    def test_correlations_reuse_only_for_matching_open_task(self):
        """also test_escalated_undelivered_correlation_stays_retryable"""
        corr = pending.create(self.home, "ios", "x")
        self.assertTrue(pending.reusable(self.state, corr, "ios"))
        self.assertFalse(pending.reusable(self.state, corr, "web"))
        self.assertFalse(pending.reusable(self.state, "nope", "ios"))
        pending.put(self.state, corr, phase="escalated")
        self.assertTrue(pending.reusable(self.state, corr, "ios"))
        pending.prepare(self.state, corr)
        self.assertTrue(pending.reset_undelivered(self.state, corr))
        pending.confirm(self.state, corr)
        self.assertFalse(pending.reset_undelivered(self.state, corr))
        self.assertFalse(pending.discard(self.state, corr))
        pending.put(self.state, corr, phase="resolved")
        self.assertFalse(pending.reusable(self.state, corr, "ios"))

    def test_summary_keeps_accents_and_caps_by_character(self):
        self.assertEqual(pending.summarize("n\u00e3o fa\u00e7a a corre\u00e7\u00e3o"), "n\u00e3o fa\u00e7a a corre\u00e7\u00e3o")
        self.assertEqual(pending.summarize("a\x01b\x1bc\x7fd\tn\u00e3o\r\nfa\u00e7a"), "abcd n\u00e3o  fa\u00e7a")
        self.assertEqual(pending.summarize("\u00e7" * 130), "\u00e7" * 117 + "...")
        self.assertEqual(len(pending.summarize("x" * 120)), 120)

    def test_hand_written_reply_and_forged_note_read_unknown(self):
        self.assertEqual(pending.child_result("done [corr=x]: finished (child=x child-state=done)"), ("-", "unknown", "unknown"))
        self.assertEqual(pending.child_result("done: x (via-helper child=- child-state=done)"), ("-", "unknown", "unknown"))
        self.assertEqual(pending.child_result("done: x (via-helper child=a child-state=working)"), ("a", "working", "unfinished"))
        self.assertEqual(pending.child_result("done: x (via-helper child=a child-state=done)"), ("a", "done", "finished"))


if __name__ == "__main__":
    unittest.main()
