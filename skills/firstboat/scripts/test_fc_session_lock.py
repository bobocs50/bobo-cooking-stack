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

test_fc_session_lock.py - firstmate's own cases for the session lock, on fc_session_lock.py and on the three places that
take it (fb_boat.py order, fc_digest.py, the script itself).

Run: python test_fc_session_lock.py
Offline, no model call. From tests/fm-session-lock-ancestry.test.sh, fm-session-lock-ps-denied.test.sh, fm-watcher-lock.test.sh
(the session-lock case) and fm-fleet-sync.test.sh (the git lock's staleness proof). The unit cases put a table in the place of ps;
the others run real process trees whose "claude" is a link to bash, cut off from the session that runs this file.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_session_lock as lib  # noqa: E402

SCRIPT = os.path.join(HERE, "fc_session_lock.py")
LINUX = sys.platform.startswith("linux")
SCRUB = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "FM_PROC_ROOT_OVERRIDE")
ME = str(os.getpid())


def table(rows, default=None):
    """A ps over {pid: (comm, args, ppid)}; every other pid is `default`, or unknown to ps (exit 1)."""
    def ps(*args):
        if args == ("-V",):
            return 0, ""
        field, pid = args[1], args[3]
        row = rows.get(pid, default)
        return (1, "") if row is None else (0, {"comm=": row[0], "args=": row[1], "ppid=": str(row[2])}[field])
    return ps


def under(pid, args="bash run.sh"):
    return ("bash", args, pid)


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fc-lock-")
        self.addCleanup(temp.cleanup)
        self.root = os.path.realpath(temp.name)
        self.state = os.path.join(self.root, "state")
        os.makedirs(self.state)
        for name in SCRUB:
            self.env(name, None)
        self.patch("_shown", {"diag": False, "denied": None})
        self.unit()

    def unit(self):
        """kill -0 is decided by the case, and no fixture pid is a thread of a real process."""
        self.patch("kill_0", lambda pid: True)
        self.patch("fm_pid_is_secondary_thread", lambda pid: False)

    def patch(self, name, value):
        one = mock.patch.object(lib, name, value)
        one.start()
        self.addCleanup(one.stop)

    def env(self, name, value):
        before = os.environ.get(name)
        self.addCleanup(lambda: os.environ.pop(name, None) if before is None else os.environ.__setitem__(name, before))
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value

    def session(self, ident=None, pid=None):
        self.env("CLAUDE_CODE_SESSION_ID", ident)
        self.env("CLAUDE_PID", pid)

    def put(self, name, text):
        with open(os.path.join(self.state, name), "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def get(self, name):
        try:
            with open(os.path.join(self.state, name), encoding="utf-8", newline="") as handle:
                return handle.read().rstrip("\n")
        except FileNotFoundError:
            return None

    def owned(self):
        return lib.fm_session_lock_owned_by_self(self.state)

    def foreign(self):
        return lib.fm_session_lock_foreign_owner_live(self.state)

    def acquire(self):
        return lib.fm_lock_acquire(self.state)


# ---------------------------------------------------------------- fm-session-lock-ancestry.test.sh, the unit layer

class Ancestry(Case):
    def test_version_named_session_is_identified_on_both_platforms(self):
        self.put(".lock", "700\n")
        for row in (("2.1.220", "/opt/claude/versions/2.1.220 --resume", 1),
                    ("/Users/u/.local/share/claude/versions/2.1.220", "/Users/u/.local/share/claude/versions/2.1.220 --resume", 1)):
            self.patch("ps", table({"700": row}, under(700)))
            self.assertEqual("700", lib.fm_harness_ancestry_pid())
            self.assertEqual("claude", lib.fm_harness_pid_alive("700"))
            self.assertTrue(self.owned())

    def test_desktop_app_ccd_cli_session_is_identified(self):
        self.put(".lock", "750\n")
        for row in (("2.1.346-eefd72e12a7e", "/home/u/.claude/remote/ccd-cli/2.1.346-eefd72e12a7e --output-format stream-json", 1),
                    ("/Users/u/.claude/remote/ccd-cli/2.1.275", "/Users/u/.claude/remote/ccd-cli/2.1.275 --output-format stream-json", 1)):
            self.patch("ps", table({"750": row}, under(750)))
            self.assertEqual("750", lib.fm_harness_ancestry_pid())
            self.assertTrue(lib.fm_harness_pid_alive("750") and self.owned())
        base = "/home/u/.claude/remote/ccd-cli/"
        for decoy in ("/tmp/ccd-cli/1.2", "/tmp/x/ccd-cli/1.2/other", "/home/u/remote/ccd-cli/2.1.275", base + "2.1.275/extra", base + "2.1.275-beta",
                      base + "2.1.275-", base + "2.1.275-ab-cd", base + "2.1.", base + ".2.1", base + "server", base + "-eefd72e",
                      "/home/u/.claude/hooks/notify.sh"):
            self.assertIsNone(lib.fm_harness_path_name(decoy), decoy)

    def test_harness_at_namespace_pid1_is_examined(self):
        self.put(".lock", "1\n")
        self.patch("ps", table({"1": ("systemd", "systemd", 0)}, under(1)))
        self.assertIsNone(lib.fm_harness_ancestry_pid())
        self.patch("ps", table({"1": ("claude", "claude", 0)}, under(1)))
        self.assertEqual("1", lib.fm_harness_ancestry_pid())
        self.assertTrue(self.owned())

    def test_capitalized_claude_launch_is_identified(self):
        self.patch("ps", table({"700": ("Claude", "Claude", 1)}, under(700)))
        self.assertEqual("700", lib.fm_harness_ancestry_pid())
        self.assertEqual("claude", lib.fm_harness_process_matches("Claude", "Claude"))

    def test_bun_run_omp_is_identified_on_both_platforms(self):
        for comm in ("bun", "/Users/u/.bun/bin/bun", "/opt/homebrew/bin/bun"):
            self.assertEqual("harness", lib.fm_harness_process_matches(comm, "bun /Users/u/.bun/bin/omp"))
            self.assertIsNone(lib.fm_harness_process_matches(comm, "bun /Users/u/.bun/bin/ompd"))

    def test_ordinary_paths_are_never_harness_processes(self):
        self.put(".lock", "810\n")
        for path in ("/home/u/.claude/hooks/notify.sh", "/opt/pipeline/bin/runner"):
            self.patch("ps", table({"810": (path, path + " --once", 1)}, under(810)))
            self.assertIsNone(lib.fm_harness_ancestry_pid())
            self.assertIsNone(lib.fm_harness_pid_alive("810"))
            self.assertFalse(self.owned())

    def test_harness_beyond_a_gap_never_owns_the_lock(self):
        self.patch("ps", table({"900": ("claude", "claude", 910), "910": under(920), "920": ("claude", "claude", 1)}, under(900)))
        self.assertEqual("900", lib.fm_harness_ancestry_pid())
        self.put(".lock", "920\n")
        self.assertFalse(self.owned())
        self.put(".lock", "900\n")
        self.assertTrue(self.owned())

    def test_competing_version_named_session_is_seen_as_live(self):
        self.patch("ps", table({"600": ("2.1.220", "/opt/claude/versions/2.1.220", 1), "650": ("claude", "claude", 1)}, under(650)))
        self.put(".lock", "600\n")
        self.assertFalse(self.owned())
        self.assertTrue(lib.fm_harness_pid_alive("600"))

    def test_firstboats_own_python_is_never_the_harness(self):
        """Not firstmate's: its scripts are bash. A python that runs ~/.claude/skills/... names claude in its arguments."""
        self.patch("HERE", "/home/u/.claude/skills/firstboat/scripts")
        own = ("python3", "python3 /home/u/.claude/skills/firstboat/scripts/fb_night.py", 640)
        self.patch("ps", table({ME: ("python3", "python3 /home/u/.claude/x.py", 630), "630": own, "640": under(650),
                                "650": ("claude", "claude", 1)}))
        self.assertEqual(["650"], lib.fm_harness_ancestry_pids())

    def test_a_process_under_no_claude_is_no_second_session(self):
        """The owner's own terminal and windows: a live owner stands in the lock, but this ancestry proves nothing."""
        self.put(".lock", "600\n")
        self.patch("ps", table({"600": ("claude", "claude", 1), "650": ("bash", "-bash", 1)}, under(650)))
        self.assertIsNone(self.foreign())

    def background(self, daemon=False):
        """The hook runs under `claude bg-spare` (710) under `claude bg-pty-host` (720). Without the daemon (730) the pty-host
        is reparented, so the live front-end 700 that holds the lock is no ancestor any more."""
        self.patch("ps", table({"700": ("claude", "claude --resume", 1), "730": ("claude", "claude daemon run --origin transient", 700),
                                "720": ("claude bg-pty-host", "claude bg-pty-host /tmp/pty.sock 120 40 -- claude --bg-spare", 730 if daemon else 1),
                                "710": ("claude bg-spare", "claude bg-spare /tmp/claim.sock", 720)}, under(710)))

    def test_same_session_id_owns_a_recycled_background_chain(self):
        self.put(".lock", "700\n")
        self.put(".lock-session", "S1\n")
        self.background()
        self.assertNotIn("700", lib.fm_harness_ancestry_pids())
        # 1. the session's own id from its model loop: owned, not foreign
        self.session("S1", "710")
        self.assertTrue(self.owned())
        self.assertIsNone(self.foreign())
        # 2. a different id: the live owner is foreign
        self.session("S2", "710")
        self.assertFalse(self.owned())
        self.assertEqual("700", self.foreign())
        # 3. the right id from a CLAUDE_PID outside the run is not trusted
        self.session("S1", "700")
        self.assertFalse(self.owned())
        self.assertEqual("700", self.foreign())
        self.put(".lock-session", "S1:x\n")
        self.session("S1:x", "710")
        self.assertTrue(self.owned())
        self.assertIsNone(self.foreign())
        self.put(".lock-session", "S1\r")
        self.session("S1", "710")
        self.assertFalse(self.owned())
        self.assertEqual("700", self.foreign())
        self.put(".lock-session", "S1\n")
        # 4. no id: ancestry alone
        self.session()
        self.assertFalse(self.owned())
        self.assertEqual("700", self.foreign())
        # 5. the healthy chain owns by ancestry whatever the environment says
        self.background(daemon=True)
        self.assertIn("700", lib.fm_harness_ancestry_pids())
        self.assertTrue(self.owned())
        self.session("S2", "710")
        self.assertTrue(self.owned())
        self.assertIsNone(self.foreign())
        # 6. no sidecar, a linked sidecar and a dead recorded pid are ancestry only
        self.background()
        self.session("S1", "710")
        os.remove(os.path.join(self.state, ".lock-session"))
        self.assertFalse(self.owned())
        if hasattr(os, "symlink") and os.name != "nt":
            with open(os.path.join(self.root, "elsewhere"), "w") as handle:
                handle.write("S1\n")
            os.symlink(os.path.join(self.root, "elsewhere"), os.path.join(self.state, ".lock-session"))
            self.assertFalse(self.owned())
            os.remove(os.path.join(self.state, ".lock-session"))
        self.put(".lock-session", "S1\n")
        self.patch("kill_0", lambda pid: False)
        self.assertFalse(self.owned())

    def test_anchor_pid_is_the_model_loop_process_only_for_a_trusted_id(self):
        for daemon, ident, pid, anchor in ((False, "S1", "710", "710"), (False, None, None, "720"), (False, "S1", "700", "720"),
                                           (True, None, None, "700"), (True, "S1", "710", "710")):
            self.background(daemon)
            self.session(ident, pid)
            self.assertEqual(anchor, lib.fm_session_lock_anchor_pid(), (daemon, ident, pid))

    def test_omp_daemon_worker_is_never_the_session(self):
        omp = "/opt/homebrew/Cellar/omp/18.8.4/bin/omp"
        rows = {"800": (omp, omp + " __omp_worker_daemon_broker", 700), "700": ("omp", "omp --resume 01a0d36d", 1)}
        self.patch("ps", table(rows, under(700)))
        self.assertEqual("700", lib.fm_harness_ancestry_pid())
        self.assertFalse(lib.fm_harness_ancestry_under_omp_worker())
        self.patch("ps", table(rows, under(800)))
        self.assertIsNone(lib.fm_harness_ancestry_pid())
        self.assertTrue(lib.fm_harness_ancestry_under_omp_worker())
        self.assertIsNone(lib.fm_harness_pid_alive("800"))
        self.assertTrue(lib.fm_harness_pid_alive("700"))
        self.put(".lock", "800\n")
        self.assertNotEqual("held", lib.fm_session_lock_inspect(self.state)[0])
        done, text = self.acquire()
        self.assertFalse(done)
        self.assertIn("omp daemon worker", text)


# ---------------------------------------------------------------- the Windows layer

WIN_TABLE = r"""  4201508       0       0       7204  ?              0 22:24:48 C:\Users\u\.local\bin\claude.exe
  4198625       0       0       4321  ?              0 22:24:48 C:\Windows\explorer.exe
  4199454       0       0       5150  ?              0 22:24:48 C:\tools\claude-notes\helper.exe"""
SECOND = "  4201600       0       0       7300  ?              0 22:30:00 " + r"C:\Users\u\.local\bin\claude.exe"
HEAD = "      PID    PPID    PGID     WINPID   TTY         UID    STIME COMMAND\n"


class Windows(Case):
    """Git for Windows: ps knows no -o, the parent link ends at 1, ps -W has the Windows processes."""

    def on_windows(self, rows=WIN_TABLE, fails=False, ppid=1):
        def ps(*args):
            if "-o" in args:
                return 1, ""
            if args == ("-W",):
                return (1, "") if fails else (0, HEAD + rows)
            pid = args[-1]
            comm, parent = ("/opt/claude/versions/2.1.220", 1) if pid == "700" else ("/usr/bin/bash", ppid)
            if "-f" in args:
                return 0, "     UID     PID    PPID  TTY        STIME COMMAND\nu %s %s ? 00:00:00 %s" % (pid, parent, comm)
            return 0, HEAD + "%s %s %s 9999 ? 0 00:00:00 %s" % (pid, parent, pid, comm)
        self.patch("uname", lambda: "MINGW64_NT-10.0-26200")
        self.patch("ps", ps)

    def test_windows_session_is_identified_from_its_published_pid(self):
        self.on_windows()
        self.put(".lock", "win:7204\n")
        self.session("S1", "7204")
        self.assertEqual("win:7204", lib.fm_harness_ancestry_pid())
        self.assertTrue(lib.fm_harness_pid_alive("win:7204") and self.owned())

    def test_windows_published_pid_is_confirmed_before_it_is_trusted(self):
        self.on_windows()
        for claimed in ("9999", "4321", "5150"):
            self.session("S1", claimed)
            self.assertIsNone(lib.fm_harness_ancestry_pid(), claimed)
            self.assertIsNone(lib.fm_harness_pid_alive("win:" + claimed), claimed)

    def test_windows_pid_is_never_resolved_as_a_cygwin_pid(self):
        self.on_windows()
        self.assertTrue(lib.fm_harness_pid_alive("700"))
        self.assertIsNone(lib.fm_harness_pid_alive("win:700"))

    def test_a_published_identity_is_accepted_by_the_gates_that_read_the_lock(self):
        self.on_windows()
        self.assertTrue(lib.fm_session_pid_valid("win:7204") and lib.fm_session_pid_valid("700"))
        for bad in ("", "win:", "win:abc", "win:7abc", "win:7 x", "win:-1", "abc", "70 0", "-1", "\u0667"):
            self.assertFalse(lib.fm_session_pid_valid(bad), bad)

    def test_windows_tagged_holder_is_a_live_foreign_owner(self):
        both = WIN_TABLE + "\n" + SECOND
        self.on_windows(both)
        self.put(".lock", "win:7204\n")
        self.session("S1", "7300")
        self.assertEqual("win:7204", self.foreign())
        self.session("S1", "7204")
        self.assertIsNone(self.foreign())
        self.assertEqual(("held", "win:7204", "true"), lib.fm_session_lock_inspect(self.state))
        self.session("S1", "7300")
        for gone, shown in (("9999", ("stale", "win:9999", "false")), ("4321", ("unknown", "win:4321", "false"))):
            self.put(".lock", "win:%s\n" % gone)
            self.assertIsNone(self.foreign())
            self.assertEqual(shown, lib.fm_session_lock_inspect(self.state))
        self.on_windows(both, fails=True)
        self.assertEqual(("unknown", "win:4321", "unknown"), lib.fm_session_lock_inspect(self.state))

    def test_windows_tagged_lock_acquisition_uses_the_shared_owner_verdict(self):
        def attempt(record, rows, pid="7300", **more):
            self.put(".lock", record + "\n")
            self.put(".lock-session", "S1\n")
            self.on_windows(rows, **more)
            self.session("S2" if pid else None, pid)
            return self.acquire()
        done, text = attempt("win:7204", WIN_TABLE + "\n" + SECOND)
        self.assertEqual((False, "error: another live firstmate session holds the lock (pid win:7204, session S1); operate read-only until "
                                 "resolved", "win:7204"), (done, text, self.get(".lock")))
        done, text = attempt("win:7204", WIN_TABLE, pid=None, fails=True, ppid=700)
        self.assertEqual((False, "win:7204"), (done, self.get(".lock")), text)
        reused = SECOND + "\n" + r"  4201508  0  0  7204  ?  0 22:24:48 C:\Windows\explorer.exe"
        for record, rows in [("win:7204", SECOND), ("win:7204", reused)] + [(one, SECOND) for one in (
                "", "   ", "not-a-pid", "0", "00", "000", "0000", "win:", "win:7abc")]:
            done, text = attempt(record, rows)
            self.assertEqual((True, "win:7300", "S2"), (done, self.get(".lock"), self.get(".lock-session")), (record, text))

    def test_windows_published_pid_needs_its_claude_session_id(self):
        self.on_windows()
        self.session(None, "7204")
        self.assertIsNone(lib.fm_harness_ancestry_pid())
        done, text = self.acquire()
        self.assertFalse(done)
        self.assertIn("cannot identify this harness session on Windows", text)
        self.session("S1", "7204")
        self.assertEqual(("S1", "win:7204"), (lib.fm_session_lock_trusted_session_id(), lib.fm_session_lock_anchor_pid()))

    def test_windows_clear_rekeys_the_lock_under_the_same_pid(self):
        self.on_windows()
        for ident in ("S1", "S2"):
            self.session(ident, "7204")
            self.assertEqual((True, "lock acquired: harness pid win:7204"), self.acquire())
            self.assertEqual(("win:7204", ident), (self.get(".lock"), self.get(".lock-session")))
        self.assertTrue(self.owned())
        self.assertIsNone(self.foreign())

    def test_tagged_lock_is_inert_off_windows(self):
        self.patch("uname", lambda: "Linux")
        self.patch("ps", lambda *args: (0, HEAD + WIN_TABLE))
        self.put(".lock", "win:7204\n")
        self.session("S1", "7204")
        self.assertFalse(lib.fm_session_pid_valid("win:7204") or lib.fm_session_pid_valid("win:7abc") or self.owned())
        self.assertIsNone(self.foreign())
        self.assertEqual("unknown", lib.fm_session_lock_inspect(self.state)[0])

    def test_cygwin_ps_without_o_still_resolves_a_local_harness(self):
        self.on_windows(ppid=700)
        self.session(None, "7204")
        self.assertEqual("700", lib.fm_harness_ancestry_pid())

    def test_native_windows_never_asks_ps_or_kill(self):
        """Not firstmate's: a Python of Windows itself has neither, and os.kill would end the process."""
        def never(*args):
            self.fail("asked for %r" % (args,))
        live = {"7204": r"C:\Users\u\.local\bin\claude.exe", "7300": r"C:\Users\u\.local\bin\claude.exe"}
        self.patch("uname", lambda: "Windows")
        self.patch("ps", never)
        self.patch("kill_0", never)
        self.patch("_win_image", lambda pid: (0, live[pid]) if pid in live else (1, ""))
        self.session("S1", "7204")
        self.assertEqual((True, "lock acquired: harness pid win:7204"), self.acquire())
        self.session("S2", "7300")
        self.assertEqual("win:7204", self.foreign())
        self.assertIn("another live firstmate session holds the lock (pid win:7204, session S1)", self.acquire()[1])
        del live["7204"]
        self.assertTrue(self.acquire()[0])
        self.put(".lock", "7204\n")
        self.assertTrue(self.acquire()[0], "an untagged pid that is gone")


# ---------------------------------------------------------------- fm-session-lock-ps-denied.test.sh

DENIED = {"700": "1\tclaude\tclaude --resume", "1": "0\tlaunchd\t/sbin/launchd"}


class PsDenied(Case):
    def denied(self, rows, default="700\tbash\tbash run.sh"):
        self.patch("_shown", {"diag": False, "denied": None})
        self.patch("ps", lambda *args: (126, ""))
        self.patch("fm_os_proc_triple", lambda pid: rows.get(pid, default))

    def test_denied_route_fields_parse_exactly(self):
        self.denied({"700": "1\tclaude\t/opt/tools/x --resume", "5": "\tbash\tbash x"})
        self.assertEqual(("claude", "/opt/tools/x --resume", "1"), lib.fm_proc_info("700")[:3])
        self.assertIsNone(lib.fm_proc_info("5"))

    def test_provider_shape_violations_rejected(self):
        for bad in ("700\tclaude\n", "700\n", "700\tclaude\tok\nmore\n", "700\tclaude\tclaude --resume\tx\n", "abc\tclaude\tclaude --resume\n",
                    "\tclaude\tclaude --resume\n"):
            self.denied({"700": bad})
            self.assertIsNone(lib.fm_proc_info("700"), bad)

    def test_provider_empty_field_is_a_present_pid(self):
        self.denied({"700": "1\t\tclaude --resume"})
        self.assertEqual(("", "claude --resume", "1"), lib.fm_proc_info("700")[:3])

    def test_ps_failure_statuses_route_correctly(self):
        asked = []
        self.patch("fm_os_proc_triple", lambda pid: asked.append(pid))
        self.patch("ps", lambda *args: (1, ""))
        self.assertIsNone(lib.fm_proc_info("700"))
        self.assertEqual([], asked)
        self.patch("ps", lambda *args: (127, ""))
        self.assertIsNone(lib.fm_proc_info("700"))
        self.assertEqual(["700"], asked)

    def test_ps_denial_must_be_confirmed_before_routing(self):
        calls = []

        def ps(*args):
            calls.append(args)
            return (126 if "-p" in args else 0), ""
        self.patch("ps", ps)
        self.patch("fm_os_proc_triple", lambda pid: self.fail("the provider was asked while ps itself runs"))
        self.assertIsNone(lib.fm_proc_info("700") or lib.fm_proc_info("701"))
        self.assertEqual(1, calls.count(("-V",)))

    def test_fallback_diagnostic_is_emitted_once(self):
        def triple(pid):
            if pid == "700" and first_reads:
                return "1\tclaude\tclaude --resume"
            lib.fm_os_proc_diag_once("identity reads fail closed for %s" % pid)
        for first_reads in (False, True):
            self.denied({})
            self.patch("fm_os_proc_triple", triple)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                for pid in ("700", "701", "702"):
                    lib.fm_proc_info(pid)
            self.assertEqual(1, err.getvalue().count("fm-session-lock:"))

    def test_ps_success_with_empty_comm_stays_present(self):
        self.patch("ps", table({"700": ("", "claude --resume", 1)}))
        self.assertEqual(("", "claude --resume", "1"), lib.fm_proc_info("700")[:3])
        self.put(".lock", "700\n")
        self.assertNotEqual("stale", lib.fm_session_lock_inspect(self.state)[0])

    def test_denied_ps_lock_decision_chain(self):
        self.denied(dict(DENIED, **{"701": "1\tclaude\tclaude --other-home"}))
        self.put(".lock", "700\n")
        self.assertTrue(self.owned())
        self.put(".lock", "701\n")
        self.assertEqual("701", self.foreign())
        self.assertFalse(self.owned())

    def proc(self, stat, cmdline):
        root = os.path.join(self.root, "proc")
        os.makedirs(os.path.join(root, "700"), exist_ok=True)
        for name, data in (("stat", stat), ("cmdline", cmdline)):
            path = os.path.join(root, "700", name)
            if data is None:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(path)
            else:
                with open(path, "wb") as handle:
                    handle.write(data)
        self.env("FM_PROC_ROOT_OVERRIDE", root)

    def test_linux_provider_fixture_tree(self):
        self.assertEqual("41\tweird (comm) name\tclaude --resume",
                         lib.fm_linux_stat_triple(b"700 (weird (comm) name) S 41 700 700 0 -1 4194304", "claude --resume"))
        self.patch("uname", lambda: "Linux")
        self.proc(b"700 (claude) S 1 700 700 0 -1 4194304\n", b"claude\0--resume\0")
        self.assertEqual("1\tclaude\tclaude --resume", lib.fm_os_proc_triple("700"))

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_linux_unicode_owner_identity(self):
        self.patch("uname", lambda: "Linux")
        alias, tree = os.path.join(self.root, "Jos\u00e9", "bin", "agent"), os.path.join(self.root, "cursor-agent", "versions", "test")
        os.makedirs(os.path.dirname(alias))
        os.makedirs(tree)
        open(os.path.join(tree, "cursor-agent"), "w").close()
        os.symlink(os.path.join(tree, "cursor-agent"), alias)
        self.patch("ps", lambda *args: (126, ""))
        self.proc("700 (Jos\u00e9\x01) S 1 700 700 0 -1 4194304\n".encode(), alias.encode() + b"\0control\x01\x7f\0")
        self.assertEqual(("Jos\u00e9?", alias + " control??", "1"), lib.fm_proc_info("700")[:3])
        self.proc(b"700 (agent) S 1 700 700 0 -1 4194304\n", alias.encode() + b"\0")
        self.assertEqual("harness", lib.fm_harness_pid_alive("700"))
        self.assertTrue(lib.fm_session_lock_pid_blocks_reclaim("700"))

    def test_denied_ps_still_finds_the_harness(self):
        self.denied(DENIED)
        self.assertEqual("700", lib.fm_harness_ancestry_pid())
        self.assertTrue(lib.fm_harness_pid_alive("700"))

    def test_denied_ps_without_provider_fails_closed(self):
        self.denied({}, None)
        self.assertIsNone(lib.fm_harness_ancestry_pid())
        self.assertEqual((False, "error: cannot locate harness process in ancestry"), self.acquire())

    def test_denied_ps_rejects_a_foreign_chain(self):
        self.denied({"700": "1\tbash\tbash outer.sh", "1": "0\tlaunchd\t/sbin/launchd"})
        self.assertIsNone(lib.fm_harness_ancestry_pid())

    def test_ps_primary_never_touches_the_provider(self):
        self.patch("ps", table({"700": ("claude", "claude --resume", 1)}, under(700)))
        self.patch("fm_os_proc_triple", lambda pid: self.fail("the provider was asked"))
        self.assertEqual("700", lib.fm_harness_ancestry_pid())

    def test_macos_without_a_provider_says_so(self):
        self.patch("uname", lambda: "Darwin")
        self.patch("ps", lambda *args: (126, ""))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(lib.fm_proc_info("700"))
        self.assertIn("identity reads fail closed", err.getvalue())

    def test_partial_identity_reads_refuse(self):
        def ps_without(failed):
            return lambda *args: (1, "") if args[1] == failed else (0, {"comm=": "node", "args=": "", "ppid=": "1"}[args[1]])
        self.patch("ps", ps_without("args="))
        self.assertTrue(lib.fm_session_lock_pid_blocks_reclaim("700"))
        self.assertEqual("unreadable", lib.fm_session_lock_pid_verdict("700")[0])
        self.patch("ps", ps_without("ppid="))
        self.assertFalse(lib.fm_session_lock_pid_blocks_reclaim("700"))
        self.assertEqual(("readable", ""), (lib.fm_session_lock_pid_verdict("700")[0], lib.fm_proc_info("700").ppid))
        self.patch("ps", ps_without(None))
        self.assertEqual("", lib.fm_proc_info("700").args)
        self.patch("uname", lambda: "Linux")
        self.patch("ps", lambda *args: (126, ""))
        self.proc(b"700 (node) S 1 700 700 0 -1 4194304\n", None)
        self.assertEqual("unreadable", lib.fm_session_lock_pid_verdict("700")[0])
        self.proc(b"700 (node) S 1 700 700 0 -1 4194304\n", b"")
        self.assertEqual("1\tnode\t", lib.fm_os_proc_triple("700"))

    def test_unreadable_owner_refuses_acquisition(self):
        self.patch("ps", table({"600": None, "650": ("claude", "claude", 1)}, under(650)))
        self.put(".lock", "600\n")
        self.assertEqual("unreadable", lib.fm_session_lock_pid_verdict("600")[0])
        done, text = self.acquire()
        self.assertEqual((False, "600"), (done, self.get(".lock")))
        self.assertIn("another live firstmate session", text)

    def test_owner_that_cannot_be_signalled_is_unknown_and_reclaimable(self):
        self.patch("ps", table({"600": ("claude", "claude", 1)}))
        self.patch("kill_0", lambda pid: False)
        self.assertEqual("unknown", lib.fm_session_lock_pid_verdict("600")[0])
        self.assertFalse(lib.fm_session_lock_pid_blocks_reclaim("600"))

    def test_nonpid_records_allow_acquisition(self):
        self.patch("ps", table({"650": ("claude", "claude", 1)}, under(650)))
        for record in ("", "   ", "not-a-pid", "0", "00"):
            self.put(".lock", record + "\n")
            self.assertEqual((True, "lock acquired: harness pid 650"), self.acquire(), record)
            self.assertEqual("650", self.get(".lock"))


# ---------------------------------------------------------------- fm-lock.sh: the steps, over a table

class Steps(Case):
    def setUp(self):
        super().setUp()
        self.patch("ps", table({"650": ("claude", "claude", 1), "600": ("claude", "claude", 1)}, under(650)))
        self.session("S2", "650")

    def left(self):
        return sorted(name for name in os.listdir(self.state) if name not in (".lock", ".lock-session", ".lock.acquire"))

    def dead(self, *pids):
        self.patch("kill_0", lambda pid: pid not in pids)
        self.patch("ps", table({"650": ("claude", "claude", 1), **dict.fromkeys(pids)}, under(650)))

    def test_free_home_is_acquired_and_status_says_so(self):
        self.assertEqual("lock: free", lib.fm_lock_status(self.state))
        self.assertEqual((True, "lock acquired: harness pid 650"), self.acquire())
        self.assertEqual(("650", "S2", []), (self.get(".lock"), self.get(".lock-session"), self.left()))
        self.assertEqual("lock: held by live harness pid 650", lib.fm_lock_status(self.state))
        self.dead("650")
        self.assertEqual("lock: stale (pid 650 dead or not a harness)", lib.fm_lock_status(self.state))

    def test_live_owner_is_refused_with_and_without_its_session(self):
        self.put(".lock", "600\n")
        self.assertEqual("error: another live firstmate session holds the lock (pid 600); operate read-only until resolved", self.acquire()[1])
        self.put(".lock-session", "S1\n")
        self.assertEqual("error: another live firstmate session holds the lock (pid 600, session S1); operate read-only until resolved",
                         self.acquire()[1])
        self.assertEqual(("600", "S1", []), (self.get(".lock"), self.get(".lock-session"), self.left()))

    def test_verified_reclaim_keeps_new_sidecar(self):
        self.dead("600")
        self.put(".lock", "600\n")
        self.put(".lock-session", "S1\n")
        self.assertTrue(self.acquire()[0])
        self.assertEqual(("650", "S2", []), (self.get(".lock"), self.get(".lock-session"), self.left()))

    def fail_line_1(self):
        real = open

        def deny(path, mode="r", *args, **kwargs):
            if path == os.path.join(self.state, ".lock") and "w" in mode:
                raise PermissionError(13, "denied", path)
            return real(path, mode, *args, **kwargs)
        self.patch_open = mock.patch("builtins.open", deny)
        self.patch_open.start()
        self.addCleanup(self.patch_open.stop)

    def test_failed_lock_write_restores_previous_sidecar(self):
        self.dead("600")
        self.put(".lock", "600\n")
        self.put(".lock-session", "S1\n")
        self.fail_line_1()
        self.assertEqual((False, "error: cannot write session lock; operate read-only until resolved"), self.acquire())
        self.assertEqual(("600", "S1", []), (self.get(".lock"), self.get(".lock-session"), self.left()))

    def test_failed_lock_write_removes_new_sidecar_when_none_existed(self):
        self.dead("600")
        self.put(".lock", "600\n")
        self.fail_line_1()
        self.assertFalse(self.acquire()[0])
        self.assertEqual(("600", None, []), (self.get(".lock"), self.get(".lock-session"), self.left()))

    def test_a_sidecar_without_a_trusted_id_goes(self):
        self.dead("600")
        self.put(".lock", "600\n")
        self.put(".lock-session", "S1\n")
        self.session()
        self.assertTrue(self.acquire()[0])
        self.assertEqual(("650", None, []), (self.get(".lock"), self.get(".lock-session"), self.left()))

    def test_a_lock_that_is_no_regular_file_is_refused(self):
        os.mkdir(os.path.join(self.state, ".lock"))
        self.assertEqual((False, "error: session lock is not a regular file; operate read-only until resolved"), self.acquire())

    def test_session_lock_real_directory_residue(self):
        folder = os.path.join(self.state, ".lock.acquire")
        os.mkdir(folder)
        self.assertTrue(self.acquire()[0], "an empty folder goes")
        for own in (False, True):
            os.remove(folder)
            os.mkdir(folder)
            open(os.path.join(folder, "unrecognized-record"), "w").close()
            self.put(".lock", "650\n" if own else "")
            self.assertEqual((False, "error: cannot reclaim lock directory %s; inspect its contents and permissions" % folder), self.acquire())
            self.assertEqual(["unrecognized-record"], os.listdir(folder))
            shutil.rmtree(folder)
            open(folder, "w").close()

    def contended(self, while_waiting):
        """acquire() in a thread while another holder has the claim lock; while_waiting() runs before the holder lets go."""
        holder = lib.ClaimLock(os.path.join(self.state, ".lock.acquire"))
        self.assertTrue(holder.fm_lock_try_acquire())
        found = []
        thread = threading.Thread(target=lambda: found.append(self.acquire()))
        thread.start()
        time.sleep(0.4)
        self.assertEqual([], found, "it waits for the claim lock")
        while_waiting()
        holder.fm_lock_release()
        thread.join(20)
        return found[0]

    def test_same_session_confirmation_refreshes_rekeyed_id_under_claim_lock(self):
        self.put(".lock", "650\n")
        self.put(".lock-session", "S1\n")
        self.assertEqual((True, "lock acquired: harness pid 650"), self.contended(lambda: None))
        self.assertEqual(("650", "S2"), (self.get(".lock"), self.get(".lock-session")))

    def test_same_session_confirmation_does_not_steal_after_wait(self):
        self.put(".lock", "650\n")
        self.put(".lock-session", "S1\n")

        def other():
            self.put(".lock", "600\n")
            self.put(".lock-session", "OTHER\n")
        done, text = self.contended(other)
        self.assertFalse(done)
        self.assertIn("another live firstmate session holds the lock (pid 600, session OTHER)", text)
        self.assertEqual(("600", "OTHER"), (self.get(".lock"), self.get(".lock-session")))

    def test_reanchor_moves_line_1_to_the_model_loop(self):
        self.put(".lock", "600\n")
        self.put(".lock-session", "S2\n")
        self.assertEqual((True, "lock acquired: harness pid 650"), self.acquire())
        self.assertEqual(("650", "S2", []), (self.get(".lock"), self.get(".lock-session"), self.left()))

    def test_state_folder_that_cannot_be_made(self):
        self.put("file", "x")
        self.state = os.path.join(self.state, "file", "home")
        self.assertIn("error: cannot create session-lock state directory %s;" % self.state, self.acquire()[1])


# ---------------------------------------------------------------- real processes

@unittest.skipUnless(LINUX, "real process trees with a link to bash named claude: Linux only")
class Real(Case):
    def unit(self):
        self.home = os.path.join(self.root, "home")
        self.state = self.home
        self.children = []
        self.addCleanup(self.stop)
        env = {key: value for key, value in os.environ.items() if key not in SCRUB}
        self.clean = dict(env, FIRSTBOAT_HOME=self.home, CLAUDE_CONFIG_DIR=os.path.join(self.root, "config"), PY=sys.executable, LOCK=SCRIPT,
                          DIGEST=os.path.join(HERE, "fc_digest.py"), BOAT=os.path.join(HERE, "fb_boat.py"), TASK=os.path.join(HERE, "fb_task.py"),
                          ROOT=self.root)
        os.makedirs(os.path.join(self.root, "bin"))
        os.makedirs(os.path.join(self.root, "claude", "versions"))
        self.claude, self.omp = os.path.join(self.root, "bin", "claude"), os.path.join(self.root, "bin", "omp")
        self.versioned = os.path.join(self.root, "claude", "versions", "2.1.220")
        for link in (self.claude, self.omp, self.versioned):
            os.symlink(shutil.which("bash"), link)

    def stop(self):
        for child in self.children:
            with contextlib.suppress(OSError):
                child.stdin.close()   # its `read` ends, and so does it
            child.wait(20)
            child.stdout.close()

    def start(self, script, program=None, ident=None):
        """A live fake session: it runs script, prints a line "ready", and lives until stop()."""
        head = "export CLAUDE_CODE_SESSION_ID=%s CLAUDE_PID=$$; " % ident if ident else ""
        child = subprocess.Popen([program or self.claude, "-c", head + script + "\necho ready; read -r _; exit 0"], env=self.clean,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.children.append(child)
        lines = []
        for line in child.stdout:
            if line == "ready\n":
                return child, "".join(lines)
            lines.append(line)
        self.fail("the session ended: " + "".join(lines))

    TAKE = '"$PY" "$LOCK"; echo "rc=$?"'

    def test_e2e_sessions_claim_the_home_and_a_second_one_is_refused(self):
        for program in (self.claude, self.versioned):
            first, out = self.start(self.TAKE, program, "S1")
            self.assertEqual("lock acquired: harness pid %d\nrc=0\n" % first.pid, out)
            _, out = self.start(self.TAKE, None, "S2")
            self.assertEqual("error: another live firstmate session holds the lock (pid %d, session S1); operate read-only until resolved\nrc=1\n"
                             % first.pid, out)
            self.assertEqual((str(first.pid), "S1"), (self.get(".lock"), self.get(".lock-session")))
            self.stop()
            self.children = []
            last, out = self.start(self.TAKE, None, "S3")
            self.assertIn("rc=0", out, "the lock of an ended session is taken over")
            self.assertEqual((str(last.pid), "S3"), (self.get(".lock"), self.get(".lock-session")))
            self.stop()
            self.children = []

    def test_e2e_daemon_parented_session_keeps_its_lock(self):
        script = self.clean["SESSION"] = os.path.join(self.root, "session.sh")
        with open(script, "w") as handle:
            handle.write('export CLAUDE_CODE_SESSION_ID=S1 CLAUDE_PID=$$\necho "session=$$"\n%s\n%s\n' % (self.TAKE, self.TAKE))
        for program in (self.claude, self.versioned):
            self.clean["SESSION_BIN"] = program
            _, out = self.start('"$SESSION_BIN" "$SESSION"; echo done')
            pid = out.split("session=")[1].split()[0]
            self.assertEqual(2, out.count("lock acquired: harness pid %s\nrc=0" % pid), out)

    def test_e2e_fm_lock_under_omp_daemon_worker(self):
        worker = os.path.join(self.root, "worker")
        os.makedirs(worker)
        with open(os.path.join(worker, "__omp_worker_daemon_broker"), "w") as handle:
            handle.write('if [ "$1" = hold ]; then read -r _ < "$ROOT/fifo"; else "$PY" "$LOCK"; echo "rc=$?"; fi\nexit 0\n')
        os.mkfifo(os.path.join(self.root, "fifo"))
        self.clean["OMP"] = self.omp
        child, out = self.start('cd "$ROOT/worker"; "$OMP" __omp_worker_daemon_broker; "$OMP" __omp_worker_daemon_broker hold & '
                                'mkdir -p "$FIRSTBOAT_HOME"; echo $! > "$FIRSTBOAT_HOME/.lock"; %s; echo > "$ROOT/fifo"; wait' % self.TAKE, self.omp)
        self.assertRegex(out, r"(?s)omp daemon worker.*rc=1\nlock acquired: harness pid %d\nrc=0" % child.pid)

    def test_e2e_real_tree_with_blocked_ps(self):
        denied = os.path.join(self.root, "denied")
        os.makedirs(denied)
        with open(os.path.join(denied, "ps"), "w") as handle:
            handle.write("#!/bin/sh\nexit 126\n")
        os.chmod(os.path.join(denied, "ps"), 0o755)
        self.clean["PATH"] = denied + os.pathsep + self.clean["PATH"]
        first, out = self.start(self.TAKE)
        self.assertEqual("lock acquired: harness pid %d\nrc=0\n" % first.pid, out)
        self.assertIn("(pid %d)" % first.pid, self.start(self.TAKE)[1])

    def test_a_second_firstboat_gets_the_diagnostic_and_stays_read_only(self):
        """The three places that take the lock, and what works without it."""
        repo = os.path.join(self.root, "repo")
        os.makedirs(os.path.join(repo, ".firstclaude"))
        with open(os.path.join(repo, ".firstclaude", "crew.md"), "w") as handle:
            handle.write("# Crew\n\nFirst mate: mate\n")
        with open(os.path.join(self.root, "event.json"), "w") as handle:
            json.dump({"session_name": "mate", "source": "startup", "cwd": repo}, handle)
        self.clean.update(BOAT_BIN=os.path.join(self.root, "none"), HERE=HERE)
        digest = '"$PY" "$DIGEST" < "$ROOT/event.json"; '
        first, out = self.start(digest + '"$PY" "$BOAT" order --max 2; echo "rc=$?"', None, "S1")
        self.assertIn("firstclaude digest: you are firstboat mate", out)
        self.assertNotIn("Session lock:", out)
        self.assertRegex(out, r'"max": 2.*\nrc=0')
        self.assertEqual((str(first.pid), "S1"), (self.get(".lock"), self.get(".lock-session")))
        with open(os.path.join(self.home, "state.json"), "rb") as handle:
            before = handle.read()
        why = "another live firstmate session holds the lock (pid %d, session S1); operate read-only until resolved" % first.pid
        _, out = self.start(digest, None, "S2")
        self.assertIn("\nSession lock: error: %s\n" % why, out)
        self.assertIn("this session is read-only", out)
        for command in ("fb_boat.py order --max 9", "fb_boat.py set max 9", "fb_boat.py sync", "fb_boat.py clean", "fb_task.py note --task x --text y",
                        "fb_crew.py fetch --task x", "fb_crew.py style --set short", "fb_land.py check --task x --proof true", "fb_night.py take"):
            _, out = self.start('"$PY" "$HERE"/%s; echo "rc=$?"' % command, None, "S2")
            self.assertTrue(why in out and "rc=3" in out, (command, out))
        for command in ("fb_boat.py settings", "fb_boat.py cost", "fb_task.py board", "fb_task.py help", "fb_task.py next"):
            _, out = self.start('"$PY" "$HERE"/%s; echo "rc=$?"' % command, None, "S2")
            self.assertTrue(out.endswith("rc=0\n"), (command, out))
        with open(os.path.join(self.home, "state.json"), "rb") as handle:
            self.assertEqual(before, handle.read())
        self.assertEqual((str(first.pid), "S1"), (self.get(".lock"), self.get(".lock-session")))

    def test_thread_id_of_a_live_process_is_not_a_lock_owner(self):
        ready, stop, tids = threading.Event(), threading.Event(), []

        def hold():
            tids.append(str(threading.get_native_id()))
            ready.set()
            stop.wait(60)
        thread = threading.Thread(target=hold)
        thread.start()
        try:
            ready.wait(10)
            self.assertNotEqual(ME, tids[0])
            self.assertTrue(lib.kill_0(tids[0]), "kill -0 accepts a thread id, else this proves nothing")
            self.assertEqual("dead", lib.fm_session_lock_pid_verdict(tids[0])[0])
            self.assertFalse(lib.fm_session_lock_pid_blocks_reclaim(tids[0]))
        finally:
            stop.set()
            thread.join()
        leader, _ = self.start(":")
        self.assertTrue(lib.fm_session_lock_pid_blocks_reclaim(str(leader.pid)))
        self.patch("ps", lambda *args: (1, ""))
        self.assertTrue(lib.fm_session_lock_pid_blocks_reclaim(str(leader.pid)), "live, but its identity cannot be read")

    def test_routes_agree_on_control_bytes_and_empty_arguments(self):
        for extra in (["tab\tnewline\nhigh\u00e9"], ["--resume", ""], ["--resume", "", ""], ["aa", "", "bb"], ["tail "]):
            child = subprocess.Popen([sys.executable, "-c", "print(flush=True); input()"] + extra, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            try:
                child.stdout.readline()
                info = lib.fm_proc_info(str(child.pid))
                ppid, comm, args = lib.fm_os_proc_triple(str(child.pid)).split("\t")
            finally:
                child.communicate(b"\n")
            fold = str.maketrans(" ", "?")   # procps builds differ on a line end: a space or "?"
            self.assertEqual((info.ppid, info.comm, info.args.translate(fold)), (ppid, comm, args.translate(fold)))
            self.assertIn("aa  bb" if "aa" in extra else extra[0][:3], args)

    def test_one_winner_under_concurrency(self):
        path = os.path.join(self.root, "contend")
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import fc_session_lock as lib; c = lib.ClaimLock(sys.argv[2]); "
                "print(c.fm_lock_try_acquire(), flush=True); input()")
        many = [subprocess.Popen([sys.executable, "-c", code, HERE, path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
                for _ in range(12)]
        said = [child.stdout.readline().strip() for child in many]
        winner = many[said.index("True")] if "True" in said else None
        self.assertEqual((1, 11), (said.count("True"), said.count("False")))
        winner.kill()
        winner.wait()
        again = lib.ClaimLock(path)
        self.assertTrue(again.fm_lock_try_acquire(), "a killed holder's hold ends with it")
        again.fm_lock_release()
        for child in many:
            with contextlib.suppress(OSError):
                child.communicate("\n" if child is not winner else None)


# ---------------------------------------------------------------- the staleness proof of a git lock file (fm-fleet-sync.test.sh)

class GitLock(Case):
    def setUp(self):
        super().setUp()
        self.git_lock = os.path.join(self.state, "packed-refs.lock")
        open(self.git_lock, "w").close()
        os.utime(self.git_lock, (1, 1))

    def stale(self, min_age=60):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            found = lib.fm_lock_is_provably_stale(self.git_lock, self.state, min_age)
        return found, err.getvalue()

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_orphaned_stale_lock_is_proven_and_a_live_one_never(self):
        self.assertEqual((True, ""), self.stale())
        with open(self.git_lock):
            self.assertFalse(self.stale()[0], "a process holds the file")
        child = subprocess.Popen([sys.executable, "-c", "print(flush=True); input()"], cwd=self.state, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        child.stdout.readline()
        self.assertFalse(self.stale()[0], "a process works in the folder")
        child.communicate(b"\n")
        os.utime(self.git_lock)
        self.assertFalse(self.stale()[0], "too young")
        os.remove(self.git_lock)
        self.assertFalse(self.stale()[0], "gone")

    def test_every_doubt_says_not_stale(self):
        with mock.patch.object(lib.shutil, "which", lambda name: None):
            self.assertEqual((False, ""), self.stale())
        broken = subprocess.CompletedProcess([], 1, b"lsof: cannot look\n")
        with mock.patch.object(lib.shutil, "which", lambda name: name), mock.patch.object(lib.subprocess, "run", lambda *a, **k: broken):
            self.assertEqual((False, "fm-lock: lsof check failed: lsof: cannot look\n"), self.stale())
        with mock.patch.object(lib, "fm_lock_has_live_holder", lambda *a: False), mock.patch.object(lib, "fm_lock_path_mtime", lambda path: None):
            self.assertIn("cannot read mtime for git lock", self.stale()[1])


if __name__ == "__main__":
    unittest.main()
