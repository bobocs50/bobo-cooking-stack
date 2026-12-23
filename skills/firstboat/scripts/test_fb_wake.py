#!/usr/bin/env python3
"""Tests for fb_wake.py, the wake queue: append, drain, acknowledge, per actor, two writers, a restart. Run: python test_fb_wake.py

Made-up queues in a temp folder; the program itself is also run as a command. Nothing here talks to a boat.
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
from fb_common import FirstboatError

WAKE = os.path.join(HERE, "fb_wake.py")


def run(folder, *args):
    done = subprocess.run([sys.executable, WAKE, args[0], "--dir", folder] + list(args[1:]), capture_output=True, encoding="utf-8", timeout=60)
    return done.returncode, json.loads(done.stdout.strip().splitlines()[-1])


class Queue(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wake-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_append_gives_rising_numbers_and_drain_shows_every_row(self):
        for number in range(3):
            self.assertEqual(fb_wake.append(self.dir, "report", "boat-%d" % number, "{}"), {"seq": number + 1})
        seen = fb_wake.drain(self.dir, "captain")
        self.assertEqual([row["seq"] for row in seen["rows"]], [1, 2, 3])
        self.assertEqual([row["key"] for row in seen["rows"]], ["boat-0", "boat-1", "boat-2"])
        self.assertEqual(set(seen["rows"][0]), {"time", "seq", "kind", "key", "payload"})

    def test_a_row_stays_until_it_is_acknowledged(self):
        fb_wake.append(self.dir, "report", "a", "x")
        fb_wake.drain(self.dir, "captain")
        self.assertEqual(len(fb_wake.drain(self.dir, "captain")["rows"]), 1, "told is not handled: the same actor sees it again")
        self.assertEqual(fb_wake.ack(self.dir, "captain", [1])["acked"], [1])
        self.assertEqual(fb_wake.drain(self.dir, "captain")["rows"], [])

    def test_ack_removes_only_its_own_number(self):
        for key in "abc":
            fb_wake.append(self.dir, "report", key, key)
        fb_wake.drain(self.dir, "captain")
        done = fb_wake.ack(self.dir, "captain", [2])
        self.assertEqual(done, {"acked": [2], "already": [], "refused": []})
        self.assertEqual([row["key"] for row in fb_wake.drain(self.dir, "captain")["rows"]], ["a", "c"])
        self.assertEqual(fb_wake.ack(self.dir, "captain", [2])["already"], [2], "acknowledged twice is not an error")

    def test_a_row_never_shown_cannot_be_acknowledged(self):
        fb_wake.append(self.dir, "report", "a", "x")
        self.assertEqual(fb_wake.ack(self.dir, "captain", [1])["refused"], [1])
        self.assertEqual(fb_wake.status(self.dir)["queued"], 1)

    def test_actors_have_their_own_rows(self):
        fb_wake.append(self.dir, "report", "a", "x")
        self.assertEqual(len(fb_wake.drain(self.dir, "captain")["rows"]), 1)
        fb_wake.append(self.dir, "stalled", "b", "y")
        night = fb_wake.drain(self.dir, "night")
        self.assertEqual([row["key"] for row in night["rows"]], ["b"], "what the captain was shown is not shown to the other")
        self.assertEqual(fb_wake.ack(self.dir, "night", [1])["refused"], [1], "and cannot be acknowledged by it")
        self.assertEqual(fb_wake.ack(self.dir, "night", [2])["acked"], [2])
        self.assertEqual([row["key"] for row in fb_wake.drain(self.dir, "captain")["rows"]], ["a"])

    def test_release_gives_the_rows_back(self):
        fb_wake.append(self.dir, "report", "a", "x")
        fb_wake.drain(self.dir, "captain")
        self.assertEqual(fb_wake.release(self.dir, "captain"), {"released": 1})
        self.assertEqual(len(fb_wake.drain(self.dir, "night")["rows"]), 1)
        fb_wake.release(self.dir)
        self.assertEqual(fb_wake.status(self.dir)["unshown"], 1)

    def test_the_same_event_is_not_queued_twice_until_it_is_handled(self):
        first = fb_wake.append(self.dir, "report", "a", "x")
        self.assertEqual(fb_wake.append(self.dir, "report", "a", "x"), {"seq": first["seq"], "duplicate": True})
        fb_wake.drain(self.dir, "captain")
        fb_wake.ack(self.dir, "captain", [1])
        self.assertEqual(fb_wake.append(self.dir, "report", "a", "x"), {"seq": 2}, "after the ack it is a new event with a new number")

    def test_numbers_are_not_reused_after_a_restart_or_a_lost_counter(self):
        fb_wake.append(self.dir, "report", "a", "x")
        fb_wake.append(self.dir, "report", "b", "y")
        os.remove(os.path.join(self.dir, fb_wake.SEQ))
        self.assertEqual(fb_wake.append(self.dir, "report", "c", "z")["seq"], 3, "the highest queued number counts when the counter is lost")
        fb_wake.drain(self.dir, "captain")
        fb_wake.ack(self.dir, "captain", [1, 2, 3])
        self.assertEqual(fb_wake.append(self.dir, "report", "d", "w")["seq"], 4, "an empty queue does not restart at 1")

    def test_rows_and_claims_survive_a_new_process(self):
        fb_wake.append(self.dir, "report", "a", "x")
        fb_wake.drain(self.dir, "captain")
        code, answer = run(self.dir, "drain", "--actor", "captain")
        self.assertEqual((code, [row["seq"] for row in answer["rows"]]), (0, [1]))
        code, answer = run(self.dir, "ack", "--actor", "captain", "--seq", "1")
        self.assertEqual((code, answer["acked"]), (0, [1]))
        self.assertEqual(run(self.dir, "status")[1]["queued"], 0)

    def test_a_row_is_one_line_even_when_the_text_is_not(self):
        fb_wake.append(self.dir, "check", "k\tx", "line one\nline two\r\tend")
        row = fb_wake.drain(self.dir, "captain")["rows"][0]
        self.assertEqual((row["key"], row["payload"]), ("k x", "line one line two  end"))
        with open(os.path.join(self.dir, fb_wake.QUEUE), encoding="utf-8") as handle:
            self.assertEqual(len(handle.read().splitlines()), 1)

    def test_a_bad_kind_or_actor_is_refused(self):
        with self.assertRaises(FirstboatError) as caught:
            fb_wake.append(self.dir, "Bad Kind", "a", "x")
        self.assertEqual(caught.exception.code, fb_common.BAD_INPUT)
        done = subprocess.run([sys.executable, WAKE, "drain", "--dir", self.dir, "--actor", "a b"], capture_output=True, encoding="utf-8")
        self.assertEqual(done.returncode, fb_common.BAD_INPUT)

    def test_the_command_acks_several_numbers_and_refuses_a_foreign_one(self):
        for key in "abc":
            run(self.dir, "append", "--kind", "report", "--key", key, "--payload", key)
        run(self.dir, "drain", "--actor", "captain")
        code, answer = run(self.dir, "ack", "--actor", "captain", "--seq", "1", "--seq", "3")
        self.assertEqual((code, answer["acked"]), (0, [1, 3]))
        code, answer = run(self.dir, "ack", "--actor", "night", "--seq", "2")
        self.assertEqual((code, answer["ok"], answer["refused"]), (fb_common.REFUSED, False, [2]))

    def test_open_decisions_come_with_the_drain(self):
        repo = os.path.join(self.dir, "repo")
        os.makedirs(os.path.join(repo, ".firstclaude"))
        with open(os.path.join(repo, ".firstclaude", "decisions.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write("# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
                         "| D1 | 2026-12-23 10:00 | t1 | Merge it? | open | | |\n| D2 | 2026-12-23 10:00 | t2 | Old | answered | yes | 2026-12-23 11:00 |\n")
        seen = fb_wake.drain(os.path.join(repo, ".firstclaude"), "captain")
        self.assertEqual([(row["id"], row["question"]) for row in seen["open_decisions"]], [("D1", "Merge it?")])


class TwoWriters(unittest.TestCase):
    def test_two_processes_appending_at_once_lose_no_row_and_share_no_number(self):
        folder = tempfile.mkdtemp(prefix="wake-")
        self.addCleanup(shutil.rmtree, folder, True)
        code = ("import sys; sys.path.insert(0, %r); import fb_wake\n"
                "for n in range(15): fb_wake.append(%r, 'report', sys.argv[1] + str(n), 'x')\n") % (HERE, folder)
        writers = [subprocess.Popen([sys.executable, "-c", code, name], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for name in ("p", "q")]
        for writer in writers:
            out, err = writer.communicate(timeout=120)
            self.assertEqual(writer.returncode, 0, err.decode("utf-8", "replace"))
        rows = fb_wake.drain(folder, "captain")["rows"]
        self.assertEqual(sorted(row["seq"] for row in rows), list(range(1, 31)))
        self.assertEqual(len(set(row["key"] for row in rows)), 30)

    def test_a_held_lock_is_a_refusal_and_changes_nothing(self):
        folder = tempfile.mkdtemp(prefix="wake-")
        self.addCleanup(shutil.rmtree, folder, True)
        fb_wake.append(folder, "report", "a", "x")
        with fb_wake.Locked(folder):
            with self.assertRaises(FirstboatError) as caught:
                fb_wake.append(folder, "report", "b", "y")
        self.assertEqual(caught.exception.code, fb_common.LOCK_BUSY)
        self.assertEqual(fb_wake.status(folder)["queued"], 1)


if __name__ == "__main__":
    unittest.main()
