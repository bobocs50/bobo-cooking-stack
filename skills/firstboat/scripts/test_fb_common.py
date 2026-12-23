#!/usr/bin/env python3
"""Tests for fb_common.py: the state file, its lock, the secret filter, the output."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common as common  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        before = os.environ.get("FIRSTBOAT_HOME")
        os.environ["FIRSTBOAT_HOME"] = os.path.join(self.temp.name, "home")
        self.addCleanup(lambda: os.environ.pop("FIRSTBOAT_HOME") if before is None else os.environ.update(FIRSTBOAT_HOME=before))


class Session(Base):
    def claim(self, value):
        before = os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
        try:
            if value is not None:
                os.environ["CLAUDE_CODE_SESSION_ID"] = value
            common.claim_session()
            return common.claimed_session()
        finally:
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            if before is not None:
                os.environ["CLAUDE_CODE_SESSION_ID"] = before

    def test_the_last_claude_session_is_kept_and_a_plain_terminal_changes_nothing(self):
        self.assertEqual(self.claim(None), "")
        self.assertEqual(self.claim("s-1"), "s-1")
        self.assertEqual(self.claim("s-2"), "s-2")
        for other in (None, "", "not an id\n"):
            self.assertEqual(self.claim(other), "s-2")
        common.write_text(common.session_path(), "[1]")
        self.assertEqual(common.claimed_session(), "", "a damaged file is no session")


class State(Base):
    def test_fresh_then_changed(self):
        self.assertEqual(common.load()["settings"]["max"], 3)
        with common.change() as state:
            state["settings"]["max"] = 5
        self.assertEqual(common.load()["settings"]["max"], 5)

    def test_exception_writes_nothing(self):
        with common.change() as state:
            state["settings"]["max"] = 5
        with self.assertRaises(RuntimeError):
            with common.change() as state:
                state["settings"]["max"] = 9
                raise RuntimeError
        self.assertEqual(common.load()["settings"]["max"], 5)
        self.assertFalse(os.path.exists(common.state_path() + ".lock"))

    def test_damaged_state_is_refused_never_empty(self):
        with common.change():
            pass
        for bad in (b"", b"{", b"[]", b"\xff\xfe{\x00}\x00", b'{"version": 1}', b'{"version":1,"settings":{},"projects":{},"boats":[1],"tasks":[],"decisions":[]}'):
            with open(common.state_path(), "wb") as handle:
                handle.write(bad)
            with self.assertRaises(common.StateError, msg=bad):
                common.load()
            with self.assertRaises(common.StateError):
                with common.change():
                    pass
            with open(common.state_path(), "rb") as handle:
                self.assertEqual(handle.read(), bad)

    def test_lost_state_with_backup_is_refused(self):
        for _ in range(2):
            with common.change():
                pass
        os.remove(common.state_path())
        with self.assertRaises(common.StateError):
            common.load()

    def test_many_writers_lose_nothing(self):
        code = ("import sys; sys.path.insert(0, %r); import fb_common\n"
                "for _ in range(15):\n with fb_common.change() as s: s['tasks'].append({'slug': 'x'})" % HERE)
        runs = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(6)]
        self.assertEqual([run.wait(60) for run in runs], [0] * 6)
        self.assertEqual(len(common.load()["tasks"]), 90)

    def test_a_holder_that_lost_its_lock_writes_nothing(self):
        with self.assertRaises(common.FirstboatError) as caught:
            with common.change() as state:
                state["settings"]["max"] = 9
                common.write_text(common.state_path() + ".lock", "another one")
        self.assertEqual((caught.exception.code, common.load()["settings"]["max"]), (6, 3))
        os.remove(common.state_path() + ".lock")

    def test_stale_lock_is_taken_over_and_a_live_one_is_not(self):
        path = common.state_path()
        os.makedirs(os.path.dirname(path))
        with open(path + ".lock", "w") as handle:
            handle.write("old")
        with self.assertRaises(common.FirstboatError) as caught:
            with common.locked(path, wait=0.2):
                pass
        self.assertEqual(caught.exception.code, common.LOCK_BUSY)
        old = time.time() - 100
        os.utime(path + ".lock", (old, old))
        with common.locked(path, wait=0.2):
            pass
        self.assertFalse(os.path.exists(path + ".lock"))


# Built from parts so that no file here holds anything that looks like a real login.
FAKES = ["sk-" + "ant-oat01-" + "a1" * 12, "gh" + "p_" + "A1" * 12, "github" + "_pat_" + "A1" * 14, "boat" + "_" + "k9" * 10,
         "AKIA" + "ABCD" * 4, "eyJ" + "hbGciOiJI" + "." + "eyJzdWIiOi" + "." + "c2ln"]


class Secrets(Base):
    def test_hidden(self):
        for secret in FAKES:
            for text in (secret, "x %s y" % secret, '{"a": "%s"}' % secret):
                self.assertNotIn(secret, common.scrub(text))
        for text in ("Authorization: Bearer abcdefgh12345678", "https://user:hunter22@host/x", "https://d.example/view#token=abcdefghijkl",
                     "password=hunter2222", '"viewerUrl": "https://d.example/abcdefghijk"', "MY_API_KEY='abcdefgh99'"):
            shown = common.scrub(text)
            self.assertIn("[hidden]", shown)
            for part in ("abcdefgh", "hunter2"):
                self.assertNotIn(part, shown)

    def test_more_shapes(self):
        key = "a1B2c3D4" * 4
        for text in ("Authorization: Basic " + key, "Authorization: token " + key, "X-Api-Key: " + key, "api-key=" + key, r'{"x": "{\"token\":\"%s\"}"}' % key,
                     r'\"viewerUrl\":\"https://d.example/view/%s\"' % key, "https://%s@github.com/x" % key, "xox" + "b-" + key, "AI" + "za" + key,
                     "npm" + "_" + key, "gl" + "pat-" + key, "sk" + "_live_" + key, "hf" + "_" + key, "curl -u bob:%s x" % key,
                     "tool --password %s x" % key, "MYSQL_PWD=" + key, "AWS_SECRET_ACCESS_KEY=" + key, "client_secret: '%s'" % key, "password: hunterhunter"):
            shown = common.scrub(text)
            self.assertNotIn(key[-12:], shown, text)
            self.assertNotIn("hunterhunter", shown)

    def test_a_key_over_two_lines(self):
        for cut in (8, 12, 20, 30):
            text = "key %s\n  %s end" % (FAKES[0][:cut], FAKES[0][cut:])
            self.assertNotIn(FAKES[0][cut:], common.scrub(text))

    def test_long_lines_take_no_time(self):
        for text in ("a" * 300000, "token" * 60000, "a_" * 150000, "-" * 300000, "token=" * 50000, "://" * 100000, "sk-\n" * 70000, "eyJ" * 100000,
                     "a1" * 150000, "\x1b" * 200000, "\x1b]" * 100000, "bearer " * 40000, "-eyJaaaaaaaaa" * 23000, "-----BEGIN PRIVATE KEY-----" * 10000, " -u" * 100000, "a.b-" * 80000):
            began = time.time()
            common.scrub(common.plain(text))
            self.assertLess(time.time() - began, 4, text[:12])

    def test_a_long_token_is_hidden_to_its_end(self):
        token = "eyJ" + "a1" * 1000 + "." + "b2" * 5000 + "." + "c3" * 5000
        self.assertEqual(common.scrub("x %s y" % token), "x [hidden] y")

    def test_a_text_changed_by_git_bash_is_refused(self):
        for text in ("C:/Program Files/Git/firstboat max 3: x", "C:/Users/o/AppData/Local/Programs/Git/api/users", "D:\\Git\\x", "", " \n", "\ud800"):
            with self.assertRaises(common.FirstboatError) as caught:
                common.own_words("--ask", text)
            self.assertEqual(caught.exception.code, 2)
        for text in ("see C:/Program Files/Git/x", "C:/work/digit/x", "Git: fix", "/api"):
            self.assertEqual(common.own_words("--ask", text), text)
        self.assertEqual(common.own_words("--ask", "a\r\nb"), "a\nb")

    def test_escapes_are_removed(self):
        dirty = "a\x1b[31mred\x1b[0m \x1b]52;c;ZXZpbA==\x07b\x1b]0;title\x1b\\c\x1b[2J\x1b(B\x08\x9b5md\r\n\te\x00"
        self.assertEqual(common.plain(dirty), "ared bcd\n\te")
        self.assertNotIn(FAKES[0][8:], common.scrub(common.plain(FAKES[0][:8] + "\x1b[0m" + FAKES[0][8:])))

    def test_plain_text_stays(self):
        for text in ("3 tests passed in 2.1 s", "https://docs.boat.dev/limits.md", "git commit 9329d4b59be1", "the token count is 12",
                     "the author: Ada", "risk-free", "https://docs.python.org/3/library/re.html#regular-expression-syntax",
                     "http://localhost:3000/#/dashboard", "tokenizer = Tokenizer(model)", "token: string;", "max_tokens: 1000000", "Secretary: Johnson",
                     "boat_configuration_file", "secret: yes", "basic understanding", "const token = getToken();", "see user@example.com"):
            self.assertEqual(common.scrub(text), text)

    def test_emit_and_log_are_scrubbed_ascii(self):
        code = "import sys; sys.path.insert(0, %r); import fb_common as c; r={'a': sys.argv[1], 'b': ['\\u2500 \\u00fc']}; c.emit(r); c.log_event(r)" % HERE
        done = subprocess.run([sys.executable, "-c", code, FAKES[0]], capture_output=True, env=dict(os.environ, PYTHONIOENCODING="cp1252"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.decode("ascii")), {"a": "[hidden]", "b": ["─ ü"]})
        self.assertNotIn(FAKES[0], common.read_text(os.path.join(common.home(), "events.log")))


class Small(Base):
    def test_git_shows_a_commit_as_it_is(self):
        """A replace ref puts other files under the name of a commit, and git status stays clean."""
        repo, ids = os.path.join(self.temp.name, "repo"), []
        os.makedirs(repo)
        common.git(repo, "init", "-q")
        for text in ("good", "evil"):
            common.write_text(os.path.join(repo, "a.txt"), text)
            common.git(repo, "add", "a.txt")
            common.git(repo, "-c", "user.name=o", "-c", "user.email=o@e", "-c", "commit.gpgSign=false", "commit", "-q", "-m", text)
            ids.append(common.git(repo, "rev-parse", "HEAD"))
        common.git(repo, "replace", ids[0], ids[1])
        self.assertEqual(common.git(repo, "show", ids[0] + ":a.txt"), "good")

    def test_slug(self):
        self.assertEqual(common.check_slug("fix-1"), "fix-1")
        for bad in ("", "-a", "A", "a b", "a/b", "a\n", "a" * 41, None):
            with self.assertRaises(common.FirstboatError):
                common.check_slug(bad)

    def test_only_own_boats_are_found(self):
        state = common.empty_state()
        state["boats"] = [{"name": "boat-1", "state": "deleted"}, {"name": "boat-2", "state": "stopped", "task": "a"}]
        self.assertEqual(common.find_boat(state, "boat-2")["task"], "a")
        self.assertEqual(common.task_boat(state, "a")["name"], "boat-2")
        for name in ("boat-1", "boat-9"):
            with self.assertRaises(common.FirstboatError) as caught:
                common.find_boat(state, name)
            self.assertEqual(caught.exception.code, common.REFUSED)


class ClaudeNow(unittest.TestCase):
    """What Claude does now, on the screens measured from 46 to 140 columns (screens_fixture.py)."""

    def test_every_measured_screen(self):
        import screens_fixture
        for name, does, width, rows in screens_fixture.measured():
            self.assertEqual(does, common.claude_now(rows), name)

    @staticmethod
    def without_footer(rows):
        plain = [common.plain(row) for row in rows]
        last = max(at for at, row in enumerate(plain) if common.SCREEN_RULE.match(row))
        return rows[:last + 1]

    def test_a_footer_gone_for_want_of_room(self):
        import screens_fixture
        for name, does, width, rows in screens_fixture.measured():
            if name.startswith(("work_", "done_", "idle_agents")):
                self.assertEqual(does, common.claude_now(self.without_footer(rows)), name)

    def test_in_doubt_it_works(self):
        box = ["● Ready.", "─" * 46, "❯ ", "─" * 46]
        self.assertEqual(common.WORKS, common.claude_now(box + ["  ⏵⏵ auto mode on · 3 shells · /tasks to se…"]))
        self.assertEqual(common.WORKS, common.claude_now(box))
        self.assertEqual(common.WORKS, common.claude_now(box + ["  ⏵⏵ auto mode on · 3 shells · e…"]))
        self.assertEqual(common.IDLE, common.claude_now(box + ["  ⏵⏵ auto mode on · 3 shells · ↓ to ma…"]), "cut after its place")
        self.assertEqual(common.IDLE, common.claude_now(["✻ Cooked for 42m"] + box + ["  ⏵⏵ auto mode on · 3 shells · /tasks…"]))

    def test_the_words_in_the_talk_are_not_the_footer(self):
        box = ["─" * 60, "❯ ", "─" * 60, "  ⏵⏵ auto mode on (shift+tab to cycle)"]
        self.assertEqual(common.IDLE, common.claude_now(["● I was told: press esc to interrupt", "  * a list item…"] + box))
        self.assertEqual(common.IDLE, common.claude_now(["", "Claude is gone"]), "no input box is no turn")


if __name__ == "__main__":
    unittest.main()
