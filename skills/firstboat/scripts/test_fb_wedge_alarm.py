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

test_fb_wedge_alarm.py - the alarm for a held message. Run: python test_fb_wedge_alarm.py. No test posts a real notification.

From tests/fm-daemon.test.sh, the test_wedge_alarm_* and test_inject_wedge_alarm_* cases; a case keeps its name.
Left out: the herdr and rex channels, the tmux flash and the cases of the daemon's own injection (not ported).
"""

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_wedge_alarm as alarm  # noqa: E402

SUMMARY = 'messages to the crew WEDGED 900s "quoted"'


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp(prefix="fb-wedge-"))
        self.addCleanup(shutil.rmtree, self.temp, True)
        self.said, self.ran = [], []
        clean = {name: value for name, value in os.environ.items() if not name.startswith("FM_")}
        for patched in (mock.patch.dict(os.environ, dict(clean, FM_CONFIG_OVERRIDE=self.temp), clear=True), mock.patch.object(alarm, "LAST_EPOCH", [0.0])):
            patched.start()
            self.addCleanup(patched.stop)

    def config(self, text):
        with open(os.path.join(self.temp, "wedge-alarm"), "w", encoding="utf-8") as handle:
            handle.write(text)

    def notify(self, platform="linux", code=0, **env):
        """notify() with a recorder instead of the programs."""
        def run(channel, argv, log, text=""):
            self.ran.append((channel, argv, text))
            return code
        with mock.patch.dict(os.environ, env), mock.patch.object(alarm, "run_bounded", run), mock.patch.object(sys, "platform", platform), \
                mock.patch.object(alarm.shutil, "which", lambda name: "/bin/" + name):
            alarm.notify(SUMMARY, "/s/.marker", self.said.append)
        return [channel for channel, _, _ in self.ran]


class Channels(Case):
    def test_wedge_alarm_discard_seam_fires_nothing(self):
        self.config("osascript\ncommand: anything\n")
        self.assertEqual(self.notify(FM_WEDGE_ALARM_EXEC="discard"), [])

    def test_wedge_alarm_osascript_channel_selected(self):
        self.assertEqual(self.notify(FM_WEDGE_ALARM_CHANNEL="osascript"), ["osascript"])
        argv = self.ran[0][1]
        self.assertEqual(argv[-2:], [SUMMARY, "Basso"])
        self.assertNotIn("quoted", " ".join(argv[:-2]), "the summary is an argument, never part of the script")

    def test_wedge_alarm_banner_sound_preference(self):
        self.config("  sound:off  \n")
        self.assertEqual(self.notify("darwin"), ["osascript"], "the banner stays")
        argv = self.ran[0][1]
        self.assertNotIn("sound name", " ".join(argv))
        self.assertEqual(argv[-1], SUMMARY)

    def test_wedge_alarm_env_sound_off_keeps_banner(self):
        self.assertEqual(self.notify("darwin", FM_WEDGE_ALARM_CHANNEL="sound:off"), ["osascript"])

    def test_wedge_alarm_command_channel_receives_summary(self):
        self.assertEqual(self.notify(FM_WEDGE_ALARM_CHANNEL='command:push "$1"'), ["command"])
        _, argv, text = self.ran[0]
        self.assertEqual((argv[1:3], argv[-1], text), (["-c", 'push "$1"'], SUMMARY, SUMMARY + "\n"))

    def test_wedge_alarm_command_failure_hides_configured_command(self):
        self.notify(code=7, FM_WEDGE_ALARM_CHANNEL="command:push --key hunter2")
        self.assertIn("exited 7", self.said[0])
        self.assertNotIn("hunter2", " ".join(self.said))

    def test_wedge_alarm_unknown_channel_hides_configured_directive(self):
        self.assertEqual(self.notify(FM_WEDGE_ALARM_CHANNEL="comand:push --key hunter2"), [])
        self.assertIn("unrecognized", self.said[0])
        self.assertNotIn("hunter2", self.said[0])

    def test_wedge_alarm_off_disables_active_alert_regardless_of_position(self):
        for text in ("off\nosascript\n", "osascript\noff\n"):
            self.config(text)
            self.assertEqual(self.notify("darwin"), [])

    def test_wedge_alarm_auto_darwin_selects_osascript(self):
        self.assertEqual(self.notify("darwin"), ["osascript"], "no file: auto")

    def test_wedge_alarm_auto_non_darwin_has_no_os_channel(self):
        for platform in ("linux", "win32"):
            self.said = []
            self.assertEqual(self.notify(platform), [])
            self.assertIn("durable marker /s/.marker is the only signal", self.said[0])

    def test_wedge_alarm_config_file_multi_channel(self):
        self.config("# mine\n\nosascript\n  command: one\ncommand: two")
        self.assertEqual(self.notify(), ["osascript", "command", "command"])

    def test_wedge_alarm_failing_channel_degrades_gracefully(self):
        self.config("osascript\ncommand: one\n")
        self.assertEqual(self.notify(code=1), ["osascript", "command"])


@unittest.skipUnless(os.name == "posix", "process groups")
class Bounded(Case):
    def alive(self, pid):
        try:
            with open("/proc/%d/stat" % pid) as handle:
                return handle.read().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            pass
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return not os.path.isdir("/proc")

    def test_wedge_alarm_hung_channel_times_out_and_falls_through(self):
        output = os.path.join(self.temp, "output")
        self.config("command:sleep 30\ncommand: printf '%%s' \"$1\" > '%s'\n" % output)
        start = time.monotonic()
        with mock.patch.dict(os.environ, FM_WEDGE_ALARM_TIMEOUT_SECS="1"):
            alarm.notify(SUMMARY, "/s/.marker", self.said.append)
        self.assertLess(time.monotonic() - start, 6)
        self.assertIn("command notifier timed out", self.said[0])
        with open(output) as handle:
            self.assertEqual(handle.read(), SUMMARY)

    def test_wedge_alarm_backgrounded_command_times_out_and_reaps_descendant(self):
        child = os.path.join(self.temp, "child")
        with mock.patch.dict(os.environ, FM_WEDGE_ALARM_TIMEOUT_SECS="1"):
            alarm.via_command("sleep 30 & printf '%%s' \"$!\" > '%s'" % child, SUMMARY, self.said.append)
        self.assertIn("command notifier timed out", self.said[0])
        with open(child) as handle:
            pid = int(handle.read())
        end = time.monotonic() + 5
        while self.alive(pid) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertFalse(self.alive(pid))

    def test_wedge_alarm_hung_override_times_out_and_falls_through(self):
        blocker = os.path.join(self.temp, "blocker")
        with open(blocker, "w") as handle:
            handle.write("#!/bin/sh\nsleep 30\n")
        os.chmod(blocker, 0o755)
        self.config("osascript\ncommand: two\n")
        with mock.patch.dict(os.environ, FM_WEDGE_ALARM_TIMEOUT_SECS="1", FM_WEDGE_ALARM_EXEC=blocker):
            alarm.notify(SUMMARY, "/s/.marker", self.said.append)
        said = "\n".join(self.said)
        self.assertIn("osascript notifier timed out", said)
        self.assertIn("command notifier timed out", said)


class Raise(Case):
    def inject(self, now, age=900):
        fired = []
        with mock.patch.object(alarm, "notify", lambda *args: fired.append(args[0])):
            alarm.inject_wedge_alarm(self.temp, age, "the worker is busy", ["fix: 001.msg"], self.said.append, now)
        return fired

    def test_inject_wedge_alarm_fires_active_alert_and_writes_the_marker(self):
        fired = self.inject(1000.0 + 10 ** 9, 30600)
        self.assertIn("WEDGED 30600s", fired[0])
        with open(os.path.join(self.temp, alarm.MARKER), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("Last delivery failure: the worker is busy", text)
        self.assertIn("fix: 001.msg", text)
        self.assertIn("ERROR: message to the crew undelivered 30600s", self.said[0])

    def test_at_most_once_per_window_also_in_a_new_process(self):
        now = 10.0 ** 9
        self.assertEqual(len(self.inject(now)), 1)
        alarm.LAST_EPOCH[0] = 0.0    # a new watcher
        self.assertEqual(self.inject(now + 299), [])
        self.assertEqual(len(self.inject(now + 300)), 1)
        alarm.clear(self.temp)
        self.assertFalse(os.path.exists(os.path.join(self.temp, alarm.MARKER)))

    def test_inject_wedge_alarm_throttles_when_marker_cannot_be_written(self):
        os.makedirs(os.path.join(self.temp, alarm.MARKER))    # a folder there: no file can be written, for root too
        os.utime(os.path.join(self.temp, alarm.MARKER), (1, 1))
        now = 10.0 ** 9
        self.assertEqual((len(self.inject(now)), len(self.inject(now + 15))), (1, 0))
        self.assertEqual(len(self.said), 1)


if __name__ == "__main__":
    unittest.main()
