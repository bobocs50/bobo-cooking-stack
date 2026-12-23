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

test_fc_parent_channel.py - the parent channel and the grammar of its lines. Run: python test_fc_parent_channel.py

From tests/fm-parent-channel-scan-exclusion.test.sh, tests/fm-classify-corr-token.test.sh, the helper cases of
tests/fm-pending-reply.test.sh and the parent-record case of tests/fm-secondmate-safety.test.sh.
Left out, with the reason:
  test_predicate_resolves_only_the_remote_channel, test_resolver_predicates_on_home_shape_not_name,
  test_remote_folds_omit_channel_and_keep_genuine_task, test_incremental_fold_omits_channel_and_keeps_genuine_task,
  test_channel_lines_never_reach_the_remote_unread_surface, test_watcher_scan_skips_channel_and_keeps_task_in_remote_mate,
  test_heartbeat_backstop_skips_channel_in_remote_mate, test_record_hygiene_skips_remote_parent_channel,
  test_daemon_heartbeat_backstop_*, test_drain_*: they prove that a REMOTE mate's own state/parent-replies.status is
    skipped by the scans; a remote mate is not ported, so that file never exists as a channel. What is left of them is
    that such a file is an ordinary one in every home (the two name_shared_file cases).
  test_watcher_scan_keeps_name_shared_files_outside_remote_mates: the watcher is another file, not part of this port.
  test_captain_relevance_and_pause_are_unchanged_without_a_token, test_consumer_verdicts_read_through_the_token,
  test_daemon_and_crew_state_case_arms_read_through_the_token, test_incremental_and_whole_file_folds_agree_*,
  test_a_cursor_written_before_this_change_is_rebuilt: readers of firstmate's watcher, daemon and cursor, not ported.
"""

import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_home  # noqa: E402
import fc_parent_channel as channel  # noqa: E402
from fc_mate_testing import Bench, get, put  # noqa: E402

CORR, CORR2 = "c44897ee2db4326b", "0123456789abcdef"
SCRIPT = "fc_parent_channel.py"


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bench = Bench(temp.name)
        self.state = os.path.join(self.bench.main, "state")

    def log(self, task, *lines):
        return put(os.path.join(self.state, task + ".status"), "".join(line + "\n" for line in lines))

    def more(self, task, line):
        with open(os.path.join(self.state, task + ".status"), "a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def open(self, home=None):
        code, record, text = self.bench.run(SCRIPT, "open", home=home or self.bench.main)
        self.assertEqual(code, 0, text)
        return {(row["task"], row["key"]): (row["verb"], row["note"]) for row in record["open"]}


class Folds(Case):
    def test_name_shared_file_folds_in_a_main_home(self):
        self.log("parent-replies", "needs-decision [key=name-only]: an ordinary task file")
        self.log("other-task", "needs-decision [key=other-task]: a genuine sibling")
        self.assertEqual(set(self.open()), {("parent-replies", "name-only"), ("other-task", "other-task")})

    def test_name_shared_file_folds_in_a_local_mate(self):
        mate = self.bench.mate("mate")
        put(os.path.join(mate, "state", "parent-replies.status"), "needs-decision [key=local-shape]: ordinary\n")
        self.assertEqual(set(self.open(mate)), {("parent-replies", "local-shape")})

    def test_tokened_opener_opens_and_tokened_closer_closes(self):
        self.log("a", "needs-decision corr=%s [key=texte-du-mur]: propose the wall text" % CORR)
        self.assertEqual(self.open(), {("a", "texte-du-mur"): ("needs-decision", "propose the wall text")})
        self.more("a", "resolved corr=%s [key=texte-du-mur]: the third wording" % CORR)
        self.assertEqual(self.open(), {})
        self.log("b", "blocked corr=%s [key=sortie-plan]: exceeds the ruling" % CORR2)
        self.assertIn(("b", "sortie-plan"), self.open())
        self.more("b", "captain-held corr=%s [key=sortie-plan]: tracked as a hold" % CORR2)
        self.assertEqual(self.open(), {})

    def test_token_is_read_through_in_every_position_it_is_written_in(self):
        shapes = {"t1": ("corr=%s [key=before]" % CORR, "before"), "t2": ("[key=after] corr=%s" % CORR, "after"),
                  "t3": ("corr=%s" % CORR, "default"), "t4": ("corr=%s corr=%s [key=twice]" % (CORR, CORR2), "twice"),
                  "t5": ("[corr=%s]" % CORR, "default")}
        for task, (tags, _) in shapes.items():
            self.log(task, "needs-decision %s: a question" % tags)
        self.assertEqual(set(self.open()), {(task, key) for task, (_, key) in shapes.items()})
        for task, (tags, _) in shapes.items():
            self.more(task, "resolved %s: closed" % tags)
        self.assertEqual(self.open(), {})

    def test_untokened_pair_is_unchanged(self):
        self.log("keyed", "needs-decision [key=api-shape]: pick REST or RPC", "blocked: no key at all")
        self.assertEqual(set(self.open()), {("keyed", "api-shape"), ("keyed", "default")})
        self.more("keyed", "resolved [key=api-shape]: REST")
        self.more("keyed", "resolved: cleared")
        self.assertEqual(self.open(), {})

    def test_prose_and_malformed_tokens_never_become_transitions(self):
        impostors = ["resolved the corr= issue yesterday", "resolved corr=", "resolved corr=deadbeef", "resolved corr=abcdef0123456789ab",
                     "resolved corr=ZZZZbeefdeadbeef", "resolved xcorr=" + CORR, "resolved corr=c44897ee2db4326", "resolved anything=whatever",
                     "resolved and then corr=%s happened" % CORR]
        for number, words in enumerate(impostors):
            self.log("close-%d" % number, "needs-decision [key=victim]: a real decision", "%s [key=victim]: free text" % words)
            self.log("open-%d" % number, "%s [key=victim]: free text" % words.replace("resolved", "needs-decision"))
        self.log("noted", "needs-decision [key=noted]: see corr=%s" % CORR, "working: chasing corr=%s" % CORR)
        self.assertEqual(set(self.open()), {("close-%d" % n, "victim") for n in range(len(impostors))} | {("noted", "noted")})

    def test_token_first_word_never_impersonates_a_transition(self):
        self.log("a", "corr=%s needs-decision [key=x]: prose" % CORR)
        self.log("b", "needs-decision [key=stays]: real", "corr=%s resolved [key=stays]: prose" % CORR)
        self.log("c", "blocked [key=stays]: real", "corr=%s captain-held [key=stays]: prose" % CORR)
        self.assertEqual(set(self.open()), {("b", "stays"), ("c", "stays")})

    def test_optional_event_time(self):
        line = "resolved [key=api-shape] [at=1788576000]: answered: use REST"
        self.assertEqual((channel.at_epoch(line), channel.verb(line), channel.key(line), channel.note(line)),
                         (1788576000, "resolved", "api-shape", "answered: use REST"))
        self.assertEqual(channel.stamp(line), line)
        self.assertRegex(channel.stamp("done: x"), r"^done \[at=[0-9]+\]: x$")
        self.assertEqual(channel.stamp("no colon"), "no colon")
        self.assertEqual(channel.untimed(line), "resolved [key=api-shape]: answered: use REST")
        self.assertIsNone(channel.at_epoch("done: a note [at=12]: not in the head"))

    def test_malformed_event_time_is_ordinary_bytes(self):
        for value in ("", "012", "1x", "1234567890123", "-1", " 1"):
            self.assertIsNone(channel.at_epoch("done [at=%s]: x" % value), value)
        twice = "done [at=1] [at=2]: x"
        self.assertIsNone(channel.at_epoch(twice))
        self.assertEqual(channel.untimed(twice), twice)

    def test_malformed_event_time_never_moves_the_decision_fold(self):
        self.log("a", "needs-decision [key=k] [at=09]: open it")
        self.log("b", "needs-decision [at=1] [key=k] [at=2]: open it", "resolved [key=k] [at=2026-01-01T10:00]: closed")
        self.assertEqual(self.open(), {("a", "k"): ("needs-decision", "open it")})

    def test_pending_reply_escalation_matching_is_unaffected(self):
        """The reserved prefix opens and closes only through its owner's own words."""
        self.log("m", "blocked [key=pending-reply-%s]: my own words" % CORR)
        self.assertEqual(self.open(), {})
        self.log("m", "blocked [key=pending-reply-%s]: pending-reply-missed: task=m" % CORR, "resolved [key=pending-reply-%s]: I answered" % CORR)
        self.assertEqual(len(self.open()), 1)
        self.more("m", "resolved [key=pending-reply-%s]: pending-reply-resolved: task=m" % CORR)
        self.assertEqual(self.open(), {})

    def test_done_clears_a_ship_and_not_a_secondmate(self):
        for kind, left in (("ship", 0), ("scout", 0), ("secondmate", 1)):
            put(os.path.join(self.state, "t.meta"), "kind=%s\n" % kind)
            self.log("t", "needs-decision [key=k]: q", "done: other work")
            self.assertEqual(len(self.open()), left, kind)


class Channel(Case):
    def setUp(self):
        Case.setUp(self)
        self.mate = self.bench.mate("ios")
        self.path = os.path.join(self.state, "ios.status")

    def test_a_line_lands_in_the_parent_home_once(self):
        for _ in range(2):
            self.assertEqual(self.bench.run(SCRIPT, "append", "done: shipped the login", home=self.mate)[0], 0)
        self.assertRegex(get(self.path), r"^done \[at=[0-9]+\]: shipped the login\n$")
        self.assertEqual(os.listdir(os.path.join(self.mate, "state")), [])
        (kind, key, payload), = self.bench.rings(self.bench.main)
        self.assertEqual((kind, key), ("signal", "ios"))
        self.assertIn("shipped the login", payload)
        self.assertEqual(self.bench.rings(self.mate), [])

    def test_a_line_that_begins_like_an_option_still_rings(self):
        self.assertTrue(fc_home.ring(self.bench.main, "ios", "--- done: x"))
        self.assertEqual(self.bench.rings(self.bench.main), [("signal", "ios", "--- done: x")])

    def test_a_keyed_state_that_comes_back_is_delivered_again(self):
        for line in ("blocked: red", "blocked: red", "resolved: green", "blocked: red"):
            self.assertEqual(self.bench.run(SCRIPT, "append", "--key", "ci", line, home=self.mate)[0], 0)
        self.assertEqual([re.sub(r" \[at=\d+\]", "", line) for line in get(self.path).splitlines()],
                         ["blocked [key=ci]: red", "resolved [key=ci]: green", "blocked [key=ci]: red"])

    def test_the_home_is_found_from_a_folder_inside_it(self):
        code, record, text = self.bench.run(SCRIPT, "where", cwd=os.path.join(self.mate, "projects"))
        self.assertEqual((code, record and record.get("channel")), (0, self.path), text)

    def test_parent_binding_fails_closed(self):
        record = os.path.join(self.mate, ".fc-secondmate-parent")
        good = get(record)
        for bad in ("", good + "route=local\n", good + "schema=fc-secondmate-parent.v1\n", good.replace("v1", "v2"), good + "parent_home=/x\n",
                    "schema=fc-secondmate-parent.v1\nroute=local\nparent_home=relative\n", good + "parent_host=far\n", good + "\0",
                    "schema=fc-secondmate-parent.v1\nroute=remote\nparent_host=far\n", "schema=fc-secondmate-parent.v1\nroute=sideways\n"):
            put(record, bad)
            self.assertEqual(self.bench.run(SCRIPT, "append", "done: x", home=self.mate)[0], 3, repr(bad))
        os.remove(record)
        self.assertEqual(self.bench.run(SCRIPT, "append", "done: x", home=self.mate)[0], 3)
        os.symlink(put(self.bench.path("elsewhere"), good), record)
        self.assertEqual(self.bench.run(SCRIPT, "append", "done: x", home=self.mate)[0], 3)
        os.remove(record)
        put(record, good + "later=field\n")
        self.assertEqual(self.bench.run(SCRIPT, "append", "done: x", home=self.mate)[0], 0)

    def test_an_unusable_marker_is_not_a_main_home(self):
        marker = os.path.join(self.mate, ".fc-secondmate-home")
        for bad in ("", "../up\n", ".hidden\n", "two words\n", "a\nb\n"):
            put(marker, bad)
            self.assertEqual(self.bench.run(SCRIPT, "where", home=self.mate)[0], 2, repr(bad))
        self.assertEqual(self.bench.run(SCRIPT, "where", home=self.bench.main)[0], 1)

    def test_a_channel_that_cannot_be_written_says_so(self):
        os.makedirs(self.path)
        self.assertEqual(self.bench.run(SCRIPT, "append", "done: x", home=self.mate)[0], 4)

    def test_mechanical_helper_writes_parent_channel(self):
        code, _, text = self.bench.run(SCRIPT, "report", "done", CORR, "audit clean", home=self.mate)
        self.assertEqual(code, 0, text)
        self.assertRegex(get(self.path), r"^done \[corr=%s\] \[at=\d+\]: audit clean \(via-helper\)\n$" % CORR)
        self.assertFalse(os.path.exists(os.path.join(self.mate, "state", "ios.status")))
        for args, home in ((("done", CORR, ""), self.mate), (("done", "short", "x"), self.mate), (("done", CORR, "x"), self.bench.main)):
            self.assertNotEqual(self.bench.run(SCRIPT, "report", *args, home=home)[0], 0, args)
        self.assertEqual(len(get(self.path).splitlines()), 1)

    def test_document_pointer(self):
        self.assertEqual(self.bench.run(SCRIPT, "report", "--doc", "data/x/report.md", "done", "corr=" + CORR, "audit clean", home=self.mate)[0], 0)
        self.assertIn(": audit clean (data/x/report.md via-helper)\n", get(self.path))

    def child(self, state, kind="ship"):
        import fc_init  # type: ignore[import-not-found]

        repo = os.path.join(self.mate, "projects", "app")
        fc_init.write_new(put(os.path.join(repo, ".firstclaude", "x"), "") and os.path.join(repo, ".firstclaude", "crew.md"),
                          ["# Crew", "", "First mate: mate", ""] + fc_init.CREW_TABLE + ["", "Launch up to 0", ""] + fc_init.TASKS)
        self.assertEqual(self.bench.run("fc_task.py", "add", "--repo", repo, "--slug", "repack", "--kind", kind, "--crewmate", "api")[0], 0)
        for step in ("working", state) if state != "sent" else ():
            done = self.bench.run("fc_task.py", "state", "--repo", repo, "--slug", "repack", "--to", step, *(["--no-sheet"] if step == "reported" else []))
            self.assertEqual(done[0], 0, done[2])

    def answered(self, *flags):
        self.assertEqual(self.bench.run(SCRIPT, "report", *(flags + ("done", CORR, "fix done")), home=self.mate)[0], 0)
        return get(self.path).splitlines()[-1].split(": ", 1)[1]

    def test_unfinished_child_is_not_reported_finished(self):
        put(os.path.join(self.mate, "config", "reply-child-state"), "")
        self.child("sent")
        self.assertEqual(self.answered("--task", "repack"), "fix done (via-helper child=repack child-state=working)")

    def test_finished_child_reads_finished(self):
        put(os.path.join(self.mate, "config", "reply-child-state"), "")
        self.child("reported", "scout")
        self.assertEqual(self.answered("--task", "repack"), "fix done (via-helper child=repack child-state=done)")

    def test_missing_child_result_reads_unknown(self):
        put(os.path.join(self.mate, "config", "reply-child-state"), "")
        self.assertEqual(self.answered(), "fix done (via-helper)")
        self.assertEqual(self.answered("--task", "no-such"), "fix done (via-helper child=no-such child-state=unknown)")
        self.assertEqual(self.answered("--task", "./repack"), "fix done (via-helper)")

    def test_child_results_are_off_by_default(self):
        self.child("sent")
        self.assertEqual(self.answered("--task", "repack"), "fix done (via-helper)")


if __name__ == "__main__":
    unittest.main()
