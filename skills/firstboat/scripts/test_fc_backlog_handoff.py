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

test_fc_backlog_handoff.py - hand-over of backlog items to a secondmate. Run: python test_fc_backlog_handoff.py

From tests/fm-backlog-handoff.test.sh; a case keeps its name. The mailbox and the wake queue are the real
fb_inbox.py and fb_wake.py; a stand-in comes before the inbox only where a delivery has to fail or hang. A crash is a process
that ends itself at the named step. Left out: test_handoff_warns_when_a_moved_item_still_owes_a_public_reply and
test_handoff_is_silent_about_public_commitments_without_the_relay (no public relay here). The doorbell of the original is
part of the inbox call here, so test_known_receiver_failure_remains_retryable_after_grace covers a refused inbox, and
test_known_failure_restores_retry_after_reconciliation_race a reconciliation while the inbox call is still running.
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_backlog_handoff as handoff  # noqa: E402
import fc_home  # noqa: E402
import fc_pending_reply as pending  # noqa: E402
from fc_mate_testing import Bench, get, put  # noqa: E402

CRASH = """
import os, sys
sys.path.insert(0, sys.argv[1])
import fc_backlog_handoff, fc_home, fc_pending_reply, fc_tasks_axi
where, marker, real_mv, real_remove = sys.argv[2], sys.argv[3], fc_tasks_axi.mv, fc_home.remove
def mv(*args):
    if where == "after-move":
        real_mv(*args)
    os._exit(9)
def confirm(*args):
    os._exit(9)
def remove(path):
    if path == marker:
        os._exit(9)
    real_remove(path)
if where.endswith("-move"):
    fc_tasks_axi.mv = mv
elif where == "before-confirm":
    fc_pending_reply.confirm = confirm
else:
    fc_home.remove = remove
sys.exit(fc_backlog_handoff.main(sys.argv[4:]))
"""


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bench = Bench(temp.name)
        self.setup_homes("design")

    def setup_homes(self, mate, line=None):
        self.main, self.mate = self.bench.main, self.bench.mate(mate, "sub")
        self.home = fc_home.Home(self.main, overrides=False)
        put(os.path.join(self.mate, "skills", "firstboat", "SKILL.md"), "page\n")
        put(self.home.registry, line or "- %s - feature work (home: %s; scope: feature work; projects: alpha; added 2026-07-09)\n" % (mate, self.mate))
        self.meta = put(self.home.meta(mate), "kind=secondmate\nharness=claude\nhome=%s\n" % self.mate)
        self.sub = os.path.join(self.mate, "data", "backlog.md")
        self.marker = os.path.join(self.main, "state", ".backlog-handoff-%s.wake-pending" % mate)

    def queue(self, text):
        return put(self.home.backlog, "## In flight\n\n## Queued\n" + text + "\n## Done\n")

    def item(self, name):
        self.queue("- [ ] %s - a routed item (repo: alpha)\n" % name)

    def run_it(self, *items, mate="design", **env):
        return self.bench.run("fc_backlog_handoff.py", mate, *items, home=self.main, **env)

    def ok(self, *items, **options):
        code, record, text = self.run_it(*items, **options)
        self.assertEqual(code, 0, text)
        return record

    def refused(self, words, *items, **options):
        code, record, text = self.run_it(*items, **options)
        self.assertEqual(code, 1, text)
        self.assertRegex(record["error"], words)
        return record["error"]

    def start(self, *items, **env):
        return subprocess.Popen([sys.executable, os.path.join(HERE, "fc_backlog_handoff.py"), "design"] + list(items),
                                env=dict(self.bench.env, FC_HOME=self.main, **env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def crash(self, where, *items):
        argv = [sys.executable, "-c", CRASH, HERE, where, self.marker, "design"] + list(items)
        self.assertEqual(subprocess.run(argv, env=dict(self.bench.env, FC_HOME=self.main), stdout=subprocess.PIPE).returncode, 9)

    def sent(self):
        return [note["text"] for note in self.bench.notes(self.mate)]

    def until(self, what):
        deadline = time.time() + 20
        while not what():
            self.assertLess(time.time(), deadline)
            time.sleep(0.02)


class Wake(Case):
    def test_handoff_wakes_live_local_receiver(self):
        self.item("wake-item")
        self.assertTrue(self.ok("wake-item")["woken"])
        self.assertIn("wake-item", get(self.sub))
        self.assertEqual(len(self.sent()), 1)
        self.assertIn("New routed work is in your backlog", self.sent()[0])
        (kind, key, _), = self.bench.rings(self.mate)
        self.assertEqual((kind, key), ("note", self.bench.notes(self.mate)[0]["id"]))
        self.assertEqual(self.bench.rings(self.main), [])
        self.assertTrue(self.sent()[0].startswith(fc_home.FROM_FIRSTBOAT))
        self.assertEqual(self.ok("wake-item"), {"ok": True, "mate": "design", "backlog": self.sub, "moved": [], "already_present": ["wake-item"], "woken": False})
        self.assertEqual(len(self.sent()), 1)

    def test_failed_wake_retries_when_the_item_is_already_present(self):
        os.remove(self.meta)
        self.item("retry-item")
        self.refused("receiver was not woken", "retry-item")
        self.assertIn("retry-item", get(self.sub))
        corr = get(self.marker).strip().split(":")[1]
        self.assertFalse(os.path.exists(pending.confirmation(self.home.state, corr)))
        put(self.meta, "kind=secondmate\nharness=claude\nhome=%s\n" % self.mate)
        self.assertTrue(self.ok("retry-item")["woken"])
        self.assertEqual(len(self.sent()), 1)
        self.assertFalse(os.path.exists(self.marker))

    def test_known_receiver_failure_remains_retryable_after_grace(self):
        self.item("known-fail")
        self.refused("receiver was not woken: .*inbox refused", "known-fail", **self.bench.broken(FAKE_INBOX_FAILS="1"))
        self.assertIn("known-fail", get(self.sub))
        corr = get(self.marker).strip().split(":")[1]
        self.assertFalse(pending.unresolved_attempt(self.home.state, corr))
        self.assertTrue(self.ok("known-fail")["woken"])
        self.assertIn("corr=" + corr, self.sent()[-1])
        self.assertTrue(pending.get(self.home.state, corr, "delivered_epoch"))

    def test_known_failure_restores_retry_after_reconciliation_race(self):
        self.item("race")
        release = self.bench.path("release")
        running = self.start("race", **self.bench.broken(FAKE_INBOX_WAITS=release, FAKE_INBOX_FAILS="1"))
        self.until(self.sent)
        corr = get(self.marker).strip().split(":")[1]
        put(pending.confirmation(self.home.state, corr), "attempted=1\n")
        self.assertTrue(pending.reconcile(self.home.state, corr))
        self.assertEqual(pending.get(self.home.state, corr, "phase"), "delivery_unknown")
        put(release, "")
        running.communicate(timeout=30)
        self.assertEqual(running.returncode, 1)
        self.assertEqual(pending.get(self.home.state, corr, "phase"), "awaiting_report")
        self.assertTrue(self.ok("race")["woken"])

    def test_move_crash_keeps_wake_pending_for_recovery(self):
        self.item("crash-item")
        self.crash("after-move", "crash-item")
        self.assertIn("crash-item", get(self.sub))
        before = get(self.marker)
        self.assertTrue(before.startswith("prepared:"))
        self.item("unrelated-move")
        self.refused("belongs to a different routed batch", "unrelated-move")
        self.assertEqual(get(self.marker), before)
        self.assertIn("unrelated-move", get(self.home.backlog))
        self.assertNotIn("unrelated-move", get(self.sub))
        self.assertTrue(self.ok("crash-item")["woken"])
        self.assertEqual((len(self.sent()), os.path.exists(self.marker)), (1, False))

    def test_pre_move_crash_does_not_wake_until_move_lands(self):
        self.item("pre-move")
        self.crash("before-move", "pre-move")
        self.assertIn("pre-move", get(self.home.backlog))
        self.assertNotIn("pre-move", get(self.sub))
        put(self.sub, "## Queued\n- [ ] unrelated-ready - from before (repo: alpha)\n\n## Done\n")
        self.refused("belongs to a different routed batch", "unrelated-ready")
        self.assertEqual(self.sent(), [])
        self.assertTrue(os.path.exists(self.marker))
        self.ok("pre-move")
        self.assertIn("pre-move", get(self.sub))
        self.assertEqual(len(self.sent()), 1)
        self.assertEqual(len(pending.records(self.home.state)), 1)

    def test_delivery_confirmation_crash_does_not_resend(self):
        self.item("confirm-crash")
        self.crash("at-marker", "confirm-crash")
        self.assertEqual(len(self.sent()), 1)
        self.assertTrue(get(self.marker).startswith("pending:"))
        self.item("after-crash")
        self.ok("after-crash")
        self.assertEqual(len(self.sent()), 2)
        self.assertIn("after-crash", get(self.sub))
        self.ok("confirm-crash")
        self.assertEqual((len(self.sent()), os.path.exists(self.marker)), (2, False))

    def test_unresolved_delivery_attempt_refuses_immediate_resend(self):
        self.item("attempt")
        self.crash("before-confirm", "attempt")
        self.assertEqual(len(self.sent()), 1)
        self.refused("delivery for design is unresolved; refusing to resend correlation", "attempt")
        self.assertEqual(len(self.sent()), 1)

    def test_concurrent_local_handoffs_serialize_move_and_wake(self):
        release = self.bench.path("release")
        self.item("concurrent-a")
        first = self.start("concurrent-a", **self.bench.broken(FAKE_INBOX_WAITS=release))
        self.until(self.sent)
        self.item("concurrent-b")
        second = self.start("concurrent-b")
        time.sleep(0.7)
        self.assertIn("concurrent-b", get(self.home.backlog))
        put(release, "")
        for running in (first, second):
            said = running.communicate(timeout=30)[0]
            self.assertEqual(running.returncode, 0, said)
        self.assertIn("concurrent-a", get(self.sub))
        self.assertIn("concurrent-b", get(self.sub))
        self.assertEqual(len(self.sent()), 2)

    def retire(self):
        self.bench.env["FC_ROOT_OVERRIDE"] = self.bench.skill() if not os.path.exists(self.bench.path("code")) else self.bench.path("code")
        return [sys.executable, os.path.join(HERE, "fc_secondmate.py"), "retire", "design", "--force", "--home", self.main]

    def test_local_teardown_waits_for_handoff_wake(self):
        argv, release = self.retire(), self.bench.path("release")
        self.item("teardown-race")
        first = self.start("teardown-race", **self.bench.broken(FAKE_INBOX_WAITS=release))
        self.until(self.sent)
        teardown = subprocess.Popen(argv, env=self.bench.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        time.sleep(1)
        self.assertIsNone(teardown.poll())
        self.assertIn("teardown-race", get(self.sub))
        put(release, "")
        self.assertIn(b'"woken": true', first.communicate(timeout=30)[0])
        said = teardown.communicate(timeout=60)[0]
        self.assertEqual(teardown.returncode, 0, said)
        self.assertFalse(os.path.exists(self.mate))

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root removes everything")
    def test_local_teardown_preserves_wake_when_home_removal_fails(self):
        argv = self.retire()
        put(self.sub, "## Queued\n- [ ] still-routed - keep its wake (repo: alpha)\n\n## Done\n")
        corr = pending.create(self.home, "design", handoff.MESSAGE)
        put(self.marker, "pending:%s\n" % corr)
        record = get(pending.path(self.home.state, corr))
        os.makedirs(self.bench.path("parent"))
        moved = self.bench.path("parent", "sub")
        os.rename(self.mate, moved)
        for path in (self.home.registry, self.meta):
            put(path, get(path).replace(self.mate, moved))
        os.chmod(self.bench.path("parent"), 0o500)
        done = subprocess.run(argv, env=self.bench.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        os.chmod(self.bench.path("parent"), 0o700)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertEqual((get(self.marker), get(pending.path(self.home.state, corr))), ("pending:%s\n" % corr, record))
        self.assertTrue(os.path.exists(self.meta))
        self.assertIn("- design ", get(self.home.registry))
        done = subprocess.run(argv, env=self.bench.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(done.returncode, 0, done.stdout)
        for path in (moved, self.marker, pending.path(self.home.state, corr)):
            self.assertFalse(os.path.exists(path))
        self.assertNotIn("- design ", get(self.home.registry))


class Move(Case):
    BODY = "- [ ] body-item - has a body (repo: alpha)\n  Spec detail one.\n\n  ## Intent\n  Move the full block.\n\n  trailing body line\n"
    BEFORE = "- [ ] keep-a - stays first (repo: alpha)\n  keep-a body line\n"
    AFTER = "- [ ] keep-b - stays after (repo: beta)\n  keep-b body stays\n"

    def test_body_moves_when_followed_by_another_item(self):
        """also test_indented_heading_is_not_section_boundary"""
        self.queue(self.BEFORE + self.BODY + self.AFTER)
        self.ok("body-item")
        self.assertEqual(get(self.sub), "## In flight\n\n## Queued\n" + self.BODY + "\n## Done\n")
        self.assertEqual(get(self.home.backlog), "## In flight\n\n## Queued\n" + self.BEFORE + self.AFTER + "\n## Done\n")

    def test_body_moves_when_followed_by_section_heading(self):
        done = "- [x] old-task - shipped - local main (merged 2026-07-01)\n"
        put(self.home.backlog, "## Queued\n" + self.BODY + "\n## Done\n" + done)
        self.ok("body-item")
        self.assertIn(self.BODY, get(self.sub))
        self.assertNotIn("Intent", get(self.home.backlog))
        self.assertIn("## Done\n" + done, get(self.home.backlog))

    def test_multi_paragraph_body_with_internal_blanks_moves_whole(self):
        """also test_body_handoff_is_idempotent"""
        self.queue(self.BEFORE + self.BODY + self.AFTER)
        self.ok("body-item")
        before = get(self.home.backlog), get(self.sub)
        self.assertEqual(self.ok("body-item")["already_present"], ["body-item"])
        self.assertEqual((get(self.home.backlog), get(self.sub)), before)
        self.assertEqual(before[1].count("Spec detail one."), 1)

    def test_body_moves_when_last_lines_of_file(self):
        put(self.home.backlog, "## Queued\n- [ ] eof-item - ends the file (repo: alpha)\n  line one\n  ## Intent\n  line two")
        self.ok("eof-item")
        self.assertEqual(get(self.sub), "## In flight\n\n## Queued\n- [ ] eof-item - ends the file (repo: alpha)\n  line one\n  ## Intent\n  line two\n\n## Done\n")
        self.assertRegex(get(self.home.backlog), r"\A## Queued\n*\Z")

    def test_eof_body_before_seeded_destination_section_keeps_boundary(self):
        put(self.sub, handoff.SCAFFOLD)
        put(self.home.backlog, "## Queued\n- [ ] eof-item - ends the file (repo: alpha)\n  one\n  two")
        self.ok("eof-item")
        self.assertEqual(get(self.sub), "## In flight\n\n## Queued\n- [ ] eof-item - ends the file (repo: alpha)\n  one\n  two\n\n## Done\n")

    def test_untouched_eof_line_preserves_terminator(self):
        keep = "- [ ] keep-item - retain this block (repo: beta)\n  keep body without a final newline"
        put(self.home.backlog, "## Queued\n- [ ] move-item - remove this block (repo: alpha)\n  move body\n" + keep)
        self.ok("move-item")
        self.assertEqual(get(self.home.backlog), "## Queued\n" + keep)

    def test_noncanonical_indented_continuations_refuse_without_changes(self):
        self.queue("- [ ] malformed-body - must not orphan (repo: alpha)\n one-space continuation\n\ttab continuation\n" + self.AFTER)
        put(self.sub, "## Queued\n- [ ] resident - stays (repo: alpha)\n  resident body\n\n## Done\n")
        before = get(self.home.backlog), get(self.sub)
        said = self.refused("malformed-body", "malformed-body")
        self.assertIn("one-space continuation", said)
        self.assertIn("tab continuation", said)
        self.assertEqual((get(self.home.backlog), get(self.sub)), before)

    def test_only_queued_items_move_and_one_wrong_key_stops_all(self):
        """The classification of the script, which the original tests elsewhere (fm-secondmate-safety)."""
        put(self.home.backlog, "## In flight\n- [ ] flying - x (repo: a) (since 2026-01-01)\n\n## Queued\n- [ ] good - x (repo: a)\n- [ ] waits - x blocked-by: good (repo: a)\n"
                               "\n## Done\n- [x] past - x (repo: a) (done 2026-01-01)\n")
        before = get(self.home.backlog)
        said = self.refused("nothing was moved", "good", "flying", "past", "ghost")
        for words in ("in-flight backlog items: flying", "Done backlog items: past", "matched these keys in .*: ghost"):
            self.assertRegex(said, words)
        self.refused("still blocking active tasks: waits; nothing was moved", "good")
        self.assertEqual((get(self.home.backlog), os.path.exists(self.sub), os.path.exists(self.marker)), (before, False, False))
        self.assertEqual((pending.records(self.home.state), self.sent()), ([], []))
        self.assertEqual(self.ok("good", "waits")["moved"], ["good", "waits"])

    def test_a_home_that_is_not_a_seeded_one_gets_nothing(self):
        self.item("x")
        put(os.path.join(self.mate, ".fc-secondmate-home"), "other\n")
        self.refused("marked for secondmate other", "x")
        os.remove(os.path.join(self.mate, ".fc-secondmate-home"))
        self.refused("not a seeded secondmate home", "x")
        self.assertIn("] x -", get(self.home.backlog))

    def test_registry_home_with_pre_home_parentheses(self):
        self.setup_homes("oss", "- oss - issue triage (id is legacy) (home: %s; scope: issue triage (child); semicolon is meaningful; projects: alpha; added 2026-07-09)\n"
                         % self.bench.path("sub"))
        self.item("paren-item")
        self.ok("paren-item", mate="oss")
        self.assertIn("paren-item", get(self.sub))

    def test_registry_home_missing_field_fails_cleanly(self):
        put(self.home.registry, "- design - charter only (scope prose mentions home: /tmp/ignored-path)\n")
        self.item("orphan-item")
        self.refused("has no home", "orphan-item")
        self.assertIn("orphan-item", get(self.home.backlog))

    def test_cwd_tasks_toml_does_not_redirect_handoff(self):
        decoy = self.bench.path("decoy")
        put(os.path.join(decoy, ".tasks.toml"), 'backend = "beads"\n')
        self.queue("- [ ] decoy-item - moves (repo: alpha)\n- [ ] decoy-keep - stays (repo: alpha)\n")
        code, _, text = self.bench.run("fc_backlog_handoff.py", "design", "decoy-item", home=self.main, cwd=decoy)
        self.assertEqual(code, 0, text)
        self.assertIn("decoy-item", get(self.sub))
        self.assertIn("decoy-keep", get(self.home.backlog))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    import run_tests
    sys.exit(run_tests.in_parts(4))
