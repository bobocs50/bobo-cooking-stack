#!/usr/bin/env python3
"""Tests for fb_money.py and `fb_boat.py cost`: run `python test_fb_money.py` (exit 0 or 1). The boat program is the fake one."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_afk_contract  # noqa: E402
import fb_boat  # noqa: E402
import fb_common  # noqa: E402
import fb_money  # noqa: E402
import fc_lock_fixture  # noqa: E402
import fb_pipeline_spend  # noqa: E402
import fb_task  # noqa: E402

BOAT = os.path.join(HERE, "fb_boat.py")
FAKE = os.path.join(HERE, "fb_fake_boat.py")
NOW = 1797500000.0      # a fixed now; every time below is counted from it
H = 3600


def row(name, task, runs, state="deleted", size="default", kind="crew", ident=None, **more):
    return dict({"name": name, "number": None, "id": ident or "bx_" + name.replace("-", ""), "token": "t-" + name, "kind": kind, "state": state,
                 "size": size, "task": task, "project": "p", "runs": runs, "created": "", "note": "", "work": None, "claude": None}, **more)


def run(start, end=None, deadline=None):
    return {"from": NOW + start * H, "until": None if end is None else NOW + end * H, "deadline": NOW + (deadline if deadline is not None else (end or 1)) * H}


def task(slug, created_hours, state="landed"):
    return {"slug": slug, "kind": "ship", "project": "p", "state": state, "ask": "x", "waits_on": [], "history": [],
            "created": fb_common.stamp(NOW + created_hours * H)}


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="fb-money-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.home, self.fake = os.path.join(self.root, "home"), os.path.join(self.root, "fake")
        os.makedirs(self.fake)
        patched = mock.patch.dict(os.environ, FIRSTBOAT_HOME=self.home, FAKE_BOAT_DIR=self.fake, BOAT_BIN=FAKE,
                                  PATH=fc_lock_fixture.path_with_claude(os.path.join(self.root, "bin")))
        patched.start()
        self.addCleanup(patched.stop)

    def put(self, **fields):
        with fb_common.change() as state:
            state.update(fields)

    def page(self, now=NOW):
        return "\n".join(fb_money.page(fb_common.load(), now))

    def cli(self, *argv):
        return subprocess.run([sys.executable, BOAT] + list(argv), capture_output=True, encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)


class Ledger(Case):
    def test_two_tasks_of_one_boat_are_split_by_time(self):
        # boat-1 ran from -4 h to -1 h; it held one until -3 h, then two
        self.put(order={"started": NOW - 5 * H}, tasks=[task("one", -5), task("two", -5)],
                 boats=[row("boat-1", "one", [], state="gone", ident="bx_1"),
                        row("boat-1", "two", [run(-4, -1)], ident="bx_1", held=[{"task": "one", "until": NOW - 3 * H}])])
        rows = {task["slug"]: (round(dollars, 4), round(hours, 2), why) for task, dollars, hours, why in
                fb_money.per_task(fb_common.load(), NOW, fb_common.load()["tasks"])}
        self.assertEqual({"one": (0.036, 1.0, ""), "two": (0.072, 2.0, "")}, rows)
        self.assertEqual(0.108, fb_money.order_cost(fb_common.load(), NOW)["dollars"])

    def test_a_reuse_without_its_time_is_not_known_never_guessed(self):
        self.put(order={"started": NOW - 5 * H}, tasks=[task("one", -5), task("two", -5)],
                 boats=[row("boat-1", "one", [], state="gone", ident="bx_1"), row("boat-1", "two", [run(-4, -1)], ident="bx_1")])
        page = self.page()
        self.assertIn("This order (since %s): not known in full" % fb_common.stamp(NOW - 5 * H), page)
        self.assertIn("one   landed   not known: its boat also held another task", page)
        self.assertNotIn("$0.04", page.split("This order")[1].split("Last 30")[0])
        self.assertIn("Last 24 hours: $0.11", page, "the whole boat still counts in the sums of time")
        self.assertNotIn("dollars", fb_money.order_cost(fb_common.load(), NOW))

    def test_an_order_without_its_start_is_not_known(self):
        self.put(tasks=[task("one", -5)], boats=[row("boat-1", "one", [run(-4, -1)])])
        self.assertIn("This order: not known (it was given before firstboat noted when an order starts)", self.page())
        self.assertEqual({"text": "The cost of this order is not known: it was given before firstboat noted when an order starts."},
                         fb_money.order_cost(fb_common.load(), NOW))

    def test_only_the_newest_order_and_the_windows(self):
        # an old task of an earlier order, 10 days ago; this order since -2 h; the record starts 10 days ago
        self.put(order={"started": NOW - 2 * H}, tasks=[task("old", -240), task("new", -2, "working")],
                 boats=[row("boat-1", "old", [run(-240, -238)]), row("boat-2", "new", [run(-2, None, deadline=1)], state="running", size="large")])
        page = self.page()
        self.assertIn("Last 24 hours: $0.14 of the $5.00 limit", page)
        self.assertIn("  boat-2 (new): $0.14 so far in this run; at most $0.07 more until it stops by itself at %s" % fb_money.clock(NOW + H), page)
        self.assertIn("This order (since %s): $0.14, 2.0 boat hours" % fb_common.stamp(NOW - 2 * H), page)
        self.assertNotIn("old", page.split("This order")[1].split("Last 30")[0])
        self.assertIn("Last 30 days: $0.22 (firstboat's record starts %s)" % fb_common.stamp(NOW - 240 * H)[:10], page)
        self.assertIn("at most $5.00 of rented boat time in any 24 hours", page)

    def test_a_price_that_is_not_known_is_said(self):
        self.put(order={"started": NOW - 5 * H}, tasks=[task("one", -4)], boats=[row("boat-1", "one", [run(-4, -1)], size="giant")])
        page = self.page()
        self.assertIn("Last 24 hours: not known", page)
        self.assertIn("one   landed   not known (a boat of a size", page)

    def test_the_night_boats_share(self):
        self.put(night={"status": "done", "number": 2, "date": "x", "since": fb_common.stamp(NOW - 8 * H), "taken": fb_common.stamp(NOW - H)},
                 boats=[row("firstboat-night", None, [run(-8, -1)], kind="captain", size="small"), row("boat-1", "one", [run(-9, -2)])])
        self.assertIn("Night 2 (x, %s to %s): $0.34 in all, of which the night boat's own boat $0.13"
                      % (fb_common.stamp(NOW - 8 * H), fb_common.stamp(NOW - H)), self.page())

    def test_no_night_no_line(self):
        self.assertNotIn("Night", self.page())


class Away(Case):
    def test_the_page_the_board_and_an_order_name_the_caps(self):
        self.assertEqual("", fb_money.away_line(fb_common.load(), NOW))
        now = time.time()
        live = dict(row("boat-1", "one", [], state="running"), runs=[{"from": now + 1, "until": None, "deadline": now + H}])
        self.put(tasks=[task("one", -1, "working")], boats=[live])
        fb_afk_contract.command("enter", ["--spend", "2", "--limit", "1.50"])
        line = "Away since %s: at most 2 boats at once, 1 now; $0.04 of the $1.50 for this away period" % fb_common.stamp(fb_afk_contract.away_caps()["since"])
        self.assertIn("  " + line, self.page(now + H))
        self.assertEqual(line, fb_money.away_line(fb_common.load(), now + H))
        self.assertTrue(any(said.startswith("Away since ") for said in fb_task.board_lines(fb_common.load(), now)))
        self.assertIn("An order comes from the owner, so they are back", json.loads(self.cli("order", "--max", "2").stdout)["away"])
        fb_afk_contract.command("archive", [])
        self.assertNotIn("away", json.loads(self.cli("order", "--max", "2").stdout))


class Records(Case):
    def test_the_page_and_the_board_show_the_record_of_each_task(self):
        self.assertNotIn("Finished tasks", self.page())
        self.put(tasks=[task("one", -5), task("two", -5), task("open", -5, "waiting")],
                 boats=[row("boat-1", "one", [run(-4, -1)]), row("boat-2", "two", [run(-4, -1)], size="giant")])
        self.assertEqual(["one", "two"], fb_pipeline_spend.record_over())
        self.assertIn("  one  %s  $0.11\n  two  %s  cost not known" % ((time.strftime("%Y-%m-%d", time.gmtime()),) * 2),
                      self.page().split("Finished tasks")[1])
        self.assertIn("Finished tasks", self.cli("cost").stdout)
        done = "\n".join(fb_task.board_lines(dict(fb_common.load(), boats=[]), NOW)).split("Done")[1]
        self.assertRegex(done, r"one +landed, \$0\.11 ")
        self.assertRegex(done, r"two +landed, cost not known ")

    def test_only_the_newest_ten_are_named(self):
        self.put(tasks=[task("t%d" % n, -5) for n in range(12)])
        fb_pipeline_spend.record_over()
        part = self.page().split("Finished tasks")[1]
        self.assertNotIn("  t1 ", part)
        self.assertIn("  and 2 older in ", part)

    def test_tokens_of_a_pipeline_are_shown_as_a_lower_bound_when_some_are_unknown(self):
        found = {"boat": {"dollars": 0.5}, "total": {"input_tokens": {"total": 400, "unknown": 0}, "output_tokens": {"total": 40, "unknown": 1}}}
        self.assertEqual("$0.50, pipeline tokens: 400 in, at least 40 out", fb_money.recorded_cost(found))


class CommandLine(Case):
    def test_order_notes_its_start_and_old_states_still_load(self):
        self.put(tasks=[task("one", -5)])   # an older state: no order key
        self.assertNotIn("order", fb_common.load())
        before = time.time()
        done = self.cli("order", "--max", "2")
        self.assertEqual(0, done.returncode, done.stdout)
        self.assertGreaterEqual(fb_common.load()["order"]["started"], int(before))

    def test_cost_reads_only_also_with_no_folder_and_at_night(self):
        done = self.cli("cost")
        self.assertEqual((0, ""), (done.returncode, done.stderr))
        self.assertIn("This order: there is none yet", done.stdout)
        self.assertFalse(os.path.exists(self.home))
        self.put(night={"status": "on", "number": 1, "since": fb_common.stamp(), "date": "x"})
        with open(fb_common.state_path(), "rb") as handle:
            before = handle.read()
        done = self.cli("cost")
        self.assertEqual(0, done.returncode, done.stdout)
        self.assertIn("Night 1", done.stdout)
        with open(fb_common.state_path(), "rb") as handle:
            self.assertEqual(before, handle.read())
        self.assertNotIn("state", done.stdout.lower())

    def test_spend_stays_as_it_is(self):
        done = self.cli("spend")
        self.assertEqual({"ok", "spent", "committed", "limit", "window_hours"}, set(json.loads(done.stdout)))


class BoatsOwnNumbers(Case):
    """Boat's own count beside ours, through the one client of fb_boat.py, from the fake boat."""

    def setUp(self):
        super().setUp()
        self.put(boats=[row("boat-1", "one", [run(-4, -1)])])   # ours: 3 h of default, $0.108
        with open(os.path.join(self.fake, "boats.json"), "w", encoding="utf-8") as handle:
            json.dump({"deleted-bx_boat1": {"id": "bx_boat1", "name": "(deleted)", "state": "deleted", "size": "default", "labels": {}, "deadline": 0}}, handle)

    def counted(self, **seconds):
        with open(os.path.join(self.fake, "usage.json"), "w", encoding="utf-8") as handle:
            json.dump(seconds, handle)

    def numbers(self):
        return "\n".join(fb_money.boat_numbers(fb_common.load(), NOW, fb_boat.Client()))

    def calls(self):
        with open(os.path.join(self.fake, "calls.jsonl"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def test_the_same_count_and_only_two_fields_of_the_account(self):
        self.counted(bx_boat1=10800)
        said = self.numbers()
        self.assertIn("firstboat's boats in the last 24 hours: $0.11 by Boat's count, $0.11 by ours", said)
        self.assertNotIn("differ", said)
        self.assertIn("All boats of your account in the last 24 hours: $0.11 (this also counts boats that firstboat did not start)", said)
        self.assertIn("Left in your Boat plan: 512.5 hours", said)
        for private in ("owner@", "acct_fake", "maxSandboxes", "5 boats"):
            self.assertNotIn(private, said)
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 24 * H))
        self.assertIn(["usage", "bx_boat1", "--json", "--since", since], self.calls(), "a deleted boat is asked too, for the last 24 hours")
        self.assertIn(["billing", "status", "--json"], self.calls())

    def test_a_difference_of_more_than_10_percent_and_5_cents_is_said(self):
        self.counted(bx_boat1=50000, others=100000)
        said = self.numbers()
        self.assertIn("$0.50 by Boat's count, $0.11 by ours", said)
        self.assertIn("These two differ by more than 10 percent: Boat's count is the one that is billed.", said)
        self.assertIn("All boats of your account in the last 24 hours: $1.50", said)
        self.assertIn("That is $1.39 apart from firstboat's own sum; boats that firstboat did not start count there too.", said)

    def test_a_small_difference_is_not_said(self):
        self.counted(bx_boat1=14000)     # $0.14 against $0.108: 30 percent, but under 5 cents
        self.assertNotIn("differ", self.numbers())

    def test_no_answer_from_boat_leaves_ours(self):
        with open(os.path.join(self.fake, "faults.json"), "w", encoding="utf-8") as handle:
            json.dump([{"on": "usage", "kind": "cut", "times": 1}], handle)
        said = self.numbers()
        self.assertIn("Boat did not answer (", said)
        self.assertIn("the numbers above are firstboat's own", said)
        with mock.patch.dict(os.environ, BOAT_BIN=os.path.join(self.root, "nowhere")):
            self.assertIn("Boat did not answer", "\n".join(fb_money.boat_numbers(fb_common.load(), NOW)))

    def test_the_cost_page_carries_them(self):
        self.counted(bx_boat1=10800)
        done = self.cli("cost")
        self.assertEqual(0, done.returncode, done.stdout)
        self.assertIn("Boat's own numbers", done.stdout)
        self.assertIn("Left in your Boat plan: 512.5 hours", done.stdout)


if __name__ == "__main__":
    unittest.main()
