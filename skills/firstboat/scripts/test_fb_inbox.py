#!/usr/bin/env python3
"""Tests for fb_inbox.py, the captain's mailbox: note, status, reply, receipts, --request-id. Run: python test_fb_inbox.py

A made-up repo folder in a temp folder; the program itself is run as a command. Nothing here talks to a boat or to Claude.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_common
import fb_wake

INBOX = os.path.join(HERE, "fb_inbox.py")


class Mailbox(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="inbox-")
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.fc = os.path.join(self.repo, ".firstclaude")
        os.makedirs(self.fc)

    def run_it(self, *args, stdin=None):
        done = subprocess.run([sys.executable, INBOX, args[0], "--repo", self.repo] + list(args[1:]), capture_output=True, encoding="utf-8",
                              input=stdin, timeout=60)
        return done.returncode, json.loads(done.stdout.strip().splitlines()[-1])

    def queued(self):
        return fb_wake.read_rows(self.fc)

    def test_a_note_is_saved_and_queues_exactly_one_wake(self):
        code, made = self.run_it("note", "--source", "boat-1", "the", "build", "is", "red")
        self.assertEqual((code, made["outcome"], made["queued"]), (0, "created", True))
        rows = self.queued()
        self.assertEqual([(row["kind"], row["key"]) for row in rows], [("note", made["id"])])
        self.assertIn("the build is red", rows[0]["payload"])
        pending = self.run_it("receipts")[1]["pending"]
        self.assertEqual([(note["id"], note["source"], note["text"]) for note in pending], [(made["id"], "boat-1", "the build is red")])

    def test_the_boats_folder_has_a_mailbox_of_its_own(self):
        home = os.path.join(self.repo, "boats")
        env = dict(os.environ, FIRSTBOAT_HOME=home)

        def run(*args):
            done = subprocess.run([sys.executable, INBOX] + list(args), capture_output=True, encoding="utf-8", timeout=60, env=env, cwd=self.repo)
            return done.returncode, json.loads(done.stdout.strip().splitlines()[-1])

        made = run("note", "--boats", "--source", "away-supervisor", "one digest")[1]
        self.assertEqual([(row["kind"], row["key"]) for row in fb_wake.read_rows(home)], [("note", made["id"])])
        self.assertTrue(os.path.isfile(os.path.join(home, "inbox", made["id"] + ".json")))
        self.assertEqual(self.queued(), [], "the repo's own queue is not touched")
        self.assertEqual([note["text"] for note in run("receipts", "--boats")[1]["pending"]], ["one digest"])
        self.assertEqual(run("reply", "--boats", made["id"], "seen")[0], 0)

    def test_a_secondmates_home_keeps_its_mailbox_under_firstclaude_though_it_is_the_boats_folder_there(self):
        home = os.path.join(self.repo, "mate-home")
        os.makedirs(home)
        with open(os.path.join(home, ".fc-secondmate-home"), "w", encoding="utf-8") as fh:
            fh.write("ios\n")
        env = dict(os.environ, FIRSTBOAT_HOME=home)
        done = subprocess.run([sys.executable, INBOX, "note", "--repo", home, "--source", "firstboat", "new work"],
                              capture_output=True, encoding="utf-8", timeout=60, env=env, cwd=home)
        made = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual([(row["kind"], row["key"]) for row in fb_wake.read_rows(os.path.join(home, ".firstclaude"))], [("note", made["id"])])
        self.assertFalse(os.path.exists(os.path.join(home, "wake-queue.tsv")))

    def test_two_notes_are_two_notes_with_two_wakes(self):
        first = self.run_it("note", "one")[1]["id"]
        second = self.run_it("note", "one")[1]["id"]
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.queued()), 2)

    def test_the_same_request_id_is_the_same_note_and_no_second_wake(self):
        first = self.run_it("note", "--request-id", "r:1", "hello")[1]
        again = self.run_it("note", "--request-id", "r:1", "hello again, other words")[1]
        self.assertEqual((first["outcome"], again["outcome"], again["id"]), ("created", "replay", first["id"]))
        self.assertEqual(len(self.queued()), 1)
        self.assertEqual(len(self.run_it("receipts")[1]["pending"]), 1)

    def test_a_replay_brings_back_a_wake_lost_in_a_crash_but_none_for_an_answered_note(self):
        first = self.run_it("note", "--request-id", "r1", "hello")[1]
        fb_wake.drain(self.fc, "captain")
        fb_wake.ack(self.fc, "captain", [1])
        path = os.path.join(self.fc, "inbox", first["id"] + ".json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        data["announced"] = False
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        self.assertEqual(self.run_it("note", "--request-id", "r1", "hello")[1]["outcome"], "replay")
        self.assertEqual(len(self.queued()), 1, "the wake was lost, so it is queued again")
        self.run_it("reply", first["id"], "done")
        fb_wake.drain(self.fc, "captain")
        fb_wake.ack(self.fc, "captain", [2])
        self.assertEqual(self.run_it("note", "--request-id", "r1", "hello")[1]["answered"], True)
        self.assertEqual(self.queued(), [], "an answered note gets no wake")

    def test_an_empty_note_or_a_bad_request_id_is_refused_and_saves_nothing(self):
        self.assertEqual(self.run_it("note", "   ")[0], fb_common.BAD_INPUT)
        self.assertEqual(self.run_it("note", "--request-id", "a b", "x")[0], fb_common.BAD_INPUT)
        self.assertEqual(self.queued(), [])
        self.assertFalse(os.path.isdir(os.path.join(self.fc, "inbox", "requests")))

    def test_the_text_can_come_from_standard_input(self):
        code, made = self.run_it("note", "-", stdin="line one\nline two\n")
        self.assertEqual(code, 0)
        self.assertEqual(self.run_it("receipts")[1]["pending"][0]["text"], "line one\nline two\n")
        self.assertEqual(len(self.queued()), 1)

    def test_one_reply_per_note_and_the_note_is_then_handled(self):
        made = self.run_it("note", "question?")[1]["id"]
        code, first = self.run_it("reply", made, "yes", "do", "it")
        self.assertEqual((code, first["reply"]), (0, 1))
        code, second = self.run_it("reply", made, "no, wait")
        self.assertEqual((code, second["ok"]), (fb_common.REFUSED, False))
        seen = self.run_it("receipts")[1]
        self.assertEqual(seen["pending"], [])
        self.assertEqual([(item["id"], item["reply"], item["reply_seq"]) for item in seen["handled"]], [(made, "yes do it", 1)])

    def test_reply_to_an_unknown_note_or_an_empty_reply_is_refused(self):
        self.assertEqual(self.run_it("reply", "nope", "x")[0], fb_common.REFUSED)
        made = self.run_it("note", "q")[1]["id"]
        self.assertEqual(self.run_it("reply", made, " ")[0], fb_common.BAD_INPUT)
        self.assertEqual(len(self.run_it("receipts")[1]["pending"]), 1)

    def test_reply_numbers_rise_and_after_reads_only_the_newer_ones(self):
        ids = [self.run_it("note", "q%d" % number)[1]["id"] for number in range(3)]
        for ident in ids:
            self.run_it("reply", ident, "a-" + ident)
        everything = self.run_it("receipts")[1]
        self.assertEqual([item["reply_seq"] for item in everything["handled"]], [1, 2, 3])
        self.assertEqual(everything["cursor"], 3)
        newer = self.run_it("receipts", "--after", "2")[1]
        self.assertEqual([item["id"] for item in newer["handled"]], [ids[2]])

    def test_receipts_say_what_they_left_out(self):
        for number in range(22):
            self.run_it("note", "n%d" % number)
        seen = self.run_it("receipts")[1]
        self.assertEqual((len(seen["pending"]), seen["omitted"]["pending"]), (20, 2))
        self.assertEqual(len(self.run_it("receipts", "--all")[1]["pending"]), 22)

    def test_status_reads_disk_and_queues_no_wake(self):
        self.run_it("note", "hello")
        with open(os.path.join(self.fc, "events.log"), "w", encoding="utf-8") as handle:
            handle.write('{"event": "report"}\n')
        before = self.queued()
        code, seen = self.run_it("status")
        self.assertEqual((code, seen["notes_pending"], seen["wake_queue"]["queued"], seen["last_event"]), (0, 1, 1, '{"event": "report"}'))
        self.assertEqual(self.queued(), before, "a status is no wake")

    def test_a_secret_in_a_note_is_not_kept(self):
        secret = "sk-ant-" + "a1" * 20
        self.run_it("note", "my key is " + secret)
        for folder, _, names in os.walk(self.fc):
            for name in names:
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                    self.assertNotIn(secret, handle.read())


if __name__ == "__main__":
    unittest.main()
