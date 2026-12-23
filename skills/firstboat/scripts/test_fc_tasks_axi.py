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

test_fc_tasks_axi.py - the backlog format of tasks-axi, on temp files. Run: python3 test_fc_tasks_axi.py

The expected bytes are read off tasks-axi's markdown backend; the npm package itself is never run.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_tasks_axi as tasks  # type: ignore[import-not-found]  # noqa: E402

TODAY = tasks.today()
SCAFFOLD = "## In flight\n\n## Queued\n\n## Done\n"


class Backlog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        self.file = os.path.join(self.home, "data", "backlog.md")

    def put(self, text, path=None):
        fc_home.write(path or self.file, text)

    def text(self, path=None):
        with open(path or self.file, "rb") as handle:
            return handle.read().decode("utf-8")

    def refused(self, message, call, *args, **kwargs):
        before = self.text() if os.path.exists(self.file) else None
        with self.assertRaises(fc_home.Refused) as caught:
            call(*args, **kwargs)
        self.assertIn(message, caught.exception.message)
        self.assertEqual(before, self.text() if os.path.exists(self.file) else None)

    def test_show_reads_every_field(self):
        self.put("## In flight\n\n## Queued\n- [ ] a1 - first (kind: ship)\n- [ ] b2 - SCOUT see https://github.com/o/r/pull/3."
                 " blocked-by: a1 (repo: notes) (since 2026-01-02) (hold: wait for him) (hold-kind: captain) (hold-until: 2999-01-01)\n"
                 "  one\n\n  ## Intent\n    deeper\n\n## Done\n")
        task = tasks.show(self.file, "b2")
        self.assertEqual(task, {
            "id": "b2", "title": "SCOUT see https://github.com/o/r/pull/3.", "state": "queued", "kind": "scout", "repo": "notes",
            "held": True, "hold_kind": "captain", "hold_reason": "wait for him", "hold_until": "2999-01-01",
            "body": "one\n\n## Intent\n  deeper", "links": [{"kind": "pr", "url": "https://github.com/o/r/pull/3"}],
            "blocked_by": ["a1"]})
        self.assertEqual([one["id"] for one in tasks.listing(self.file)], ["a1", "b2"])
        self.assertIsNone(tasks.show(self.file, "zz"))
        self.assertEqual(tasks.listing(os.path.join(self.home, "none.md")), [])

    def test_dependency_reason_and_legacy_bullet(self):
        self.put("## In flight\n- **a1** - old form blocked-by: b2 - waits (repo: x)\n## Done\n- [x] b2 - landed (done 2026-01-01)\n")
        task = tasks.show(self.file, "a1")
        self.assertEqual((task["state"], task["title"], task["blocked_by"]), ("in_flight", "old form", []))

    def test_expired_hold_is_not_held(self):
        self.put("## Queued\n- [ ] a1 - x (hold: later) (hold-until: 2000-01-01)\n")
        task = tasks.show(self.file, "a1")
        self.assertEqual((task["held"], task["hold_reason"]), (False, "later"))

    def test_add_makes_the_file(self):
        self.assertTrue(tasks.add(self.file, "a1", "first", kind="ship", repo="notes", body="one\n\ntwo"))
        self.assertEqual(self.text(), "# Backlog\n\n## In flight\n## Queued\n- [ ] a1 - first (repo: notes) (kind: ship) (since %s)\n"
                                      "  one\n\n  two\n## Done\n" % TODAY)
        self.assertEqual(tasks.show(self.file, "a1")["body"], "one\n\ntwo")

    def test_add_appends_before_the_blank_and_twice_changes_nothing(self):
        self.put(SCAFFOLD)
        tasks.add(self.file, "a1", "first")
        tasks.add(self.file, "b2", "second", blocked_by=["a1"])
        # As the tool: the blank before "## Done" belongs to a1's block, so the next item lands after it.
        expected = ("## In flight\n\n## Queued\n- [ ] a1 - first (since %s)\n\n- [ ] b2 - second blocked-by: a1 (since %s)\n## Done\n"
                    % (TODAY, TODAY))
        self.assertEqual(self.text(), expected)
        self.assertFalse(tasks.add(self.file, "a1", "other"))
        self.assertEqual(self.text(), expected)

    def test_add_refusals(self):
        self.put(SCAFFOLD)
        self.refused('blocker "zz" not found', tasks.add, self.file, "a1", "x", blocked_by=["zz"])
        self.refused("cannot block itself", tasks.add, self.file, "a1", "x", blocked_by=["a1"])
        self.refused("Invalid id", tasks.add, self.file, "a 1", "x")
        self.refused("must not end with canonical task tags", tasks.add, self.file, "a1", "x (repo: y)")
        self.refused("single line", tasks.add, self.file, "a1", "x\ny")
        self.refused("A title is required", tasks.add, self.file, "a1", "  ")
        self.refused("parentheses", tasks.add, self.file, "a1", "x", repo="a(b)")
        self.refused("--body requires a value", tasks.add, self.file, "a1", "x", body=" \n")

    def test_untouched_bytes_stay_with_no_last_newline_and_crlf(self):
        for text in ("# B\r\n\r\n## Queued\r\n- [ ] a1 - x\r\n  body\r\n\r\n- [ ] b2 - y\r\n## Done\r\n",
                     "## Queued\n- [ ] a1 - x\n  body\n- [ ] b2 - y"):
            self.put(text)
            self.assertFalse(tasks.unhold(self.file, "a1"))
            self.assertEqual(self.text(), text)
            tasks.hold(self.file, "b2", "why", "load")
            start = text.index("- [ ] b2")
            end = text.find("\n", start)
            rest = text[end:] if end >= 0 else ""
            self.assertEqual(self.text(), text[:start] + "- [ ] b2 - y (hold: why) (hold-kind: load)" + rest)
        self.assertEqual(tasks.show(self.file, "a1")["body"], "body")

    def test_crlf_body_is_decoded_without_returns(self):
        self.put("## Queued\r\n- [ ] a1 - x\r\n  one\r\n\r\n  two\r\n## Done\r\n")
        self.assertEqual(tasks.show(self.file, "a1")["body"], "one\n\ntwo")

    def test_hold_and_unhold(self):
        self.put(SCAFFOLD)
        tasks.add(self.file, "a1", "x")
        self.assertTrue(tasks.hold(self.file, "a1", " ask him ", "captain", until="2999-01-01"))
        self.assertIn("(hold: ask him) (hold-kind: captain) (hold-until: 2999-01-01)", self.text())
        self.assertFalse(tasks.hold(self.file, "a1", "ask him", "captain", until="2999-01-01"))
        self.assertTrue(tasks.unhold(self.file, "a1"))
        self.assertNotIn("hold", self.text())
        self.refused("parentheses", tasks.hold, self.file, "a1", "(x)", "captain")
        self.refused("--kind must be one of", tasks.hold, self.file, "a1", "x", "mine")
        self.refused("YYYY-MM-DD", tasks.hold, self.file, "a1", "x", "load", until="soon")
        self.refused("--reason", tasks.hold, self.file, "a1", "", "load")
        self.refused("not found", tasks.hold, self.file, "zz", "x", "load")

    def test_update_body_and_archive_the_old_one(self):
        self.put("## Queued\n- [ ] a1 - x\n  old\n\n## Done\n")
        self.assertTrue(tasks.update(self.file, "a1", body="new\n  indented", archive_body=True))
        self.assertEqual(self.text(), "## Queued\n- [ ] a1 - x\n  new\n    indented\n## Done\n")
        notes = os.path.join(self.home, "data", "note-archive.md")
        self.assertEqual(self.text(notes), "\n## Archived %s\n- [ ] a1 - x\n  old\n" % TODAY)
        self.assertFalse(tasks.update(self.file, "a1", body="new\n  indented"))
        self.assertTrue(tasks.update(self.file, "a1", pr="https://github.com/o/r/pull/9"))
        self.assertIn("- [ ] a1 - x https://github.com/o/r/pull/9\n", self.text())
        self.refused("--pr must be", tasks.update, self.file, "a1", pr="https://github.com/o/r/issues/9")
        self.refused("--archive-body requires", tasks.update, self.file, "a1", archive_body=True)
        self.refused("Nothing to update", tasks.update, self.file, "a1")

    def test_start_goes_to_the_top_of_in_flight(self):
        self.put("## In flight\n- [ ] a1 - x (since 2026-01-01)\n\n## Queued\n- [ ] b2 - y (since 2026-01-01)\n\n## Done\n")
        self.assertTrue(tasks.start(self.file, "b2"))
        self.assertEqual(self.text(), "## In flight\n- [ ] b2 - y (since 2026-01-01)\n- [ ] a1 - x (since 2026-01-01)\n\n"
                                      "## Queued\n## Done\n")
        self.assertFalse(tasks.start(self.file, "b2"))

    def test_done_stamps_links_note_and_backfills(self):
        self.put(SCAFFOLD)
        tasks.add(self.file, "a1", "x", body="start")
        tasks.done(self.file, "a1", report="data/a1/report.md", note="went well")
        self.assertIn("## Done\n- [x] a1 - x data/a1/report.md (reported %s)\n  start\n  went well\n" % TODAY, self.text())
        self.assertFalse(tasks.done(self.file, "a1", note="went well"))
        self.assertTrue(tasks.done(self.file, "a1", pr="https://github.com/o/r/pull/1"))
        self.assertIn("data/a1/report.md https://github.com/o/r/pull/1 (merged %s)" % TODAY, self.text())
        self.refused("--note requires a value", tasks.done, self.file, "a1", note=" ")
        self.refused("report link must be", tasks.done, self.file, "a1", report="notes.md")

    def test_done_keeps_ten_and_archives_the_rest(self):
        rows = "".join("- [x] d%d - old (done 2026-01-01)\n" % number for number in range(10))
        self.put("## In flight\n\n## Queued\n- [ ] a1 - x\n\n## Done\n" + rows)
        tasks.done(self.file, "a1")
        found = [one["id"] for one in tasks.listing(self.file)]
        self.assertEqual(found, ["a1"] + ["d%d" % number for number in range(9)])
        self.assertEqual(tasks.archive_path(self.file), os.path.join(self.home, "data", "done-archive.md"))
        self.assertEqual(self.text(tasks.archive_path(self.file)), "\n## Archived %s\n- [x] d9 - old (done 2026-01-01)\n" % TODAY)

    def test_rm_and_its_refusal(self):
        self.put("## Queued\n- [ ] a1 - x\n  b\n- [ ] b2 - y blocked-by: a1\n## Done\n")
        self.refused('Task "a1" is still blocking active tasks: b2', tasks.rm, self.file, "a1")
        tasks.rm(self.file, "b2")
        tasks.rm(self.file, "a1")
        self.assertEqual(self.text(), "## Queued\n## Done\n")

    def test_mv_connected_set_byte_exact(self):
        block = "- [ ] a1 - x  (repo: n)\n  one\n\n  ## Intent\n  two\n"
        other = "- [ ] b2 - y blocked-by: a1 - waits on it\n"
        self.put("## In flight\n\n## Queued\n" + block + "\n" + other + "- [ ] c3 - stays\n\n## Done\n")
        dest = os.path.join(self.home, "mate", "data", "backlog.md")
        self.put(SCAFFOLD, dest)
        self.assertTrue(tasks.mv(["a1", "b2", "a1"], self.file, dest))
        self.assertEqual(self.text(dest), "## In flight\n\n## Queued\n" + block + other + "\n## Done\n")
        self.assertEqual(self.text(), "## In flight\n\n## Queued\n- [ ] c3 - stays\n\n## Done\n")

    def test_mv_refusals_change_nothing(self):
        self.put("## Queued\n- [ ] a1 - x\n- [ ] b2 - y blocked-by: a1\n- [ ] c3 - z\n## Done\n")
        dest = os.path.join(self.home, "other.md")
        self.put("## Queued\n- [ ] c3 - there\n", dest)
        self.refused('Task "a1" is still blocking active tasks: b2', tasks.mv, ["a1"], self.file, dest)
        self.refused('Cannot move "b2": its blocker "a1" would be stranded', tasks.mv, ["b2"], self.file, dest)
        self.refused("already exists in the destination", tasks.mv, ["c3"], self.file, dest)
        self.refused('Task "zz" not found', tasks.mv, ["zz"], self.file, dest)
        self.refused("resolves to the current backlog", tasks.mv, ["c3"], self.file, self.file)
        self.assertEqual(self.text(dest), "## Queued\n- [ ] c3 - there\n")

    def test_mv_makes_a_new_destination_and_keeps_crlf(self):
        self.put("## Queued\r\n- [ ] a1 - x\r\n  body\r\n## Done\r\n")
        dest = os.path.join(self.home, "new.md")
        tasks.mv(["a1"], self.file, dest)
        self.assertEqual(self.text(dest), "# Backlog\n\n## In flight\n## Queued\n- [ ] a1 - x\r\n  body\r\n## Done\n")
        self.assertEqual(self.text(), "## Queued\r\n## Done\r\n")

    def test_command_line(self):
        env = dict(os.environ, FC_HOME=self.home, CLAUDE_CONFIG_DIR=os.path.join(self.home, "claude"))

        def run(*argv):
            found = subprocess.run([sys.executable, os.path.join(HERE, "fc_tasks_axi.py")] + list(argv), env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return found.returncode, json.loads(found.stdout.decode("utf-8"))

        self.assertEqual(run("add", "a1", "first", "--kind", "ship")[0], 0)
        self.assertEqual(run("hold", "a1", "--reason", "why", "--kind", "load")[0], 0)
        self.assertEqual(run("show", "a1")[1]["task"]["hold_kind"], "load")
        self.assertEqual(run("unhold", "a1")[0], 0)
        self.assertEqual(run("start", "a1")[0], 0)
        self.assertEqual(run("done", "a1", "--note", "n")[0], 0)
        self.assertEqual(run("list")[1]["tasks"][0]["state"], "done")
        other = os.path.join(self.home, "other.md")
        self.assertEqual(run("mv", "a1", "--to", other, "--home", self.home)[0], 0)
        self.assertEqual(run("show", "a1"), (1, {"ok": False, "error": 'Task "a1" not found in this backlog'}))
        self.assertIn("- [x] a1 - first", self.text(other))


if __name__ == "__main__":
    unittest.main()
