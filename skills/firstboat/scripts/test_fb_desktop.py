#!/usr/bin/env python3
"""Tests of the boat's desktop (fb_crew.show_on_desktop): a terminal that shows Claude, read only, through the fake boat with
its fake desktop (fb_fake_boat.install_desktop). python test_fb_desktop.py"""

import os
import re
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_boat  # noqa: E402
import fb_crew  # noqa: E402
import fb_fake_boat  # noqa: E402
import run_tests  # noqa: E402
from test_fb_crew import Case  # noqa: E402

LOOK = "-e tmux attach-session -r -f ignore-size -t $"


class Desktop(Case):
    def setUp(self):
        super().setUp()
        if not fb_fake_boat.shutil.which("flock") or not fb_fake_boat.shutil.which("setsid"):
            self.skipTest("flock and setsid are not here")
        fb_fake_boat.install_desktop(os.path.join(self.root, "template"))
        self.addCleanup(self.end_desktop)

    def end_desktop(self):
        for ident in self.boats():
            box = {"id": ident}
            if os.path.isdir(fb_fake_boat.box_home(box)):
                fb_fake_boat.kill_programs(box)

    def on_boat(self, script):
        return fb_boat.Client().exec(self.boat()["id"], script)[1]

    def desk(self, *args):
        """tmux of the fake desktop: the terminal's window is its session term."""
        return self.on_boat("tmux -L desk " + " ".join(args) + " 2>/dev/null")

    def opened(self):
        """How often a terminal was started on the desktop."""
        try:
            with open(self.home("desktop.log"), encoding="utf-8") as handle:
                return [line for line in handle if line.startswith("ghostty ")]
        except FileNotFoundError:
            return []

    def desktop_log(self):
        with open(self.home("desktop.log"), encoding="utf-8") as handle:
            return handle.read()

    def window_up(self):
        return self.desk("has-session -t =term && echo yes").strip() == "yes"

    def wait_open(self, count):
        self.until(lambda: len(self.opened()) == count and self.window_up(), "the terminal is open, %d times started" % count)

    def loops(self):
        return int(subprocess.run(["pgrep", "-c", "-f", self.home("firstboat", "desktop.sh")], stdout=subprocess.PIPE, encoding="utf-8").stdout or 0)

    def test_a_fresh_boat_shows_claude_on_the_desktop_without_a_click(self):
        result = self.start()
        self.assertEqual("ghostty on :0", result["desktop"])
        self.wait_open(1)
        line = self.opened()[0]
        self.assertIn(LOOK, line)
        self.assertIn("--keybind=clear", line)
        self.assertIn("--title=firstboat boat-1", line)
        self.until(lambda: "-b add,maximized_vert,maximized_horz" in self.desktop_log(), "maximised")
        self.until(lambda: "wmctrl -F -a firstboat boat-1" in self.desktop_log(), "in front")
        self.until(lambda: "Claude" in self.desk("capture-pane -p -t =term:"), "the window shows Claude's screen")

    def test_a_key_typed_on_the_desktop_changes_nothing(self):
        self.start()
        self.wait_open(1)
        self.until(lambda: self.on_boat("tmux list-clients -t desktop-boat-1 -F '#{client_flags}'").strip(), "the terminal is attached")
        flags = self.on_boat("tmux list-clients -t desktop-boat-1 -F '#{client_flags}'")
        self.assertIn("read-only", flags)
        self.assertIn("ignore-size", flags)
        size = lambda: self.on_boat("tmux display-message -p -t =boat-1: '#{window_width}x#{window_height}'").strip()
        self.assertEqual("%dx%d" % fb_crew.SIZE, size())       # the session's size, not the desktop window's 120 x 40
        self.desk("send-keys -t =term: -l 'say typed on the desktop'")
        self.desk("send-keys -t =term: Enter C-c C-d")
        time.sleep(1.5)
        self.assertEqual([], [row for row in self.log("line") if "desktop" in row["text"]])
        self.assertEqual("alive", fb_boat.probe(fb_boat.Client(), self.boat())["session"])
        self.assertEqual("%dx%d" % fb_crew.SIZE, size())
        self.assertEqual(1, len(self.opened()))

    def test_no_dots_and_no_status_row_beside_a_small_window_and_no_fight_about_its_size(self):
        self.start()
        self.wait_open(1)
        self.until(lambda: "Claude" in self.desk("capture-pane -p -t =term:"), "the window shows Claude's screen")
        # the live view gives the window the size of its pane (view/boat.py), here the least one, 46 x 20
        self.on_boat("tmux set-option -w -t =boat-1: window-size manual \\; resize-window -t =boat-1: -x 46 -y 20")
        time.sleep(1.5)
        seen = self.desk("capture-pane -p -t =term:").split("\n")
        self.assertIn("auto mode", "\n".join(seen[:20]))
        edge = "\u2502\u2500\u2518 "     # tmux's thin line at the window's edge stays; dots and the status row do not
        self.assertEqual([], [line for line in seen[20:] if line.strip(edge)], "nothing below the window: no dots, no status row")
        self.assertEqual([], [line for line in seen if line[46:].strip(edge)], "nothing beside the window")
        self.assertEqual("46x20", self.on_boat("tmux display-message -p -t =boat-1: '#{window_width}x#{window_height}'").strip())
        self.assertEqual("on", self.on_boat("tmux show-options -v -t =boat-1 status").strip() or "on")   # the session keeps its own
        self.desk("kill-session -t =term")                 # opened again: it still leaves the size alone
        self.wait_open(2)
        time.sleep(1)
        self.assertEqual("46x20", self.on_boat("tmux display-message -p -t =boat-1: '#{window_width}x#{window_height}'").strip())

    def test_the_desktops_session_never_keeps_a_killed_claude_alive(self):
        self.start()
        self.wait_open(1)
        self.until(lambda: self.on_boat("tmux list-clients -t desktop-boat-1").strip(), "the terminal is attached")
        pid = self.log("start")[-1]["pid"]
        self.on_boat("tmux kill-session -t =boat-1")    # as fb_crew.reuse does before the next task
        self.until(lambda: self.on_boat("tmux ls 2>/dev/null").strip() == "", "no session is left")
        self.until(lambda: not os.path.exists("/proc/%d" % pid) or open("/proc/%d/stat" % pid).read().split()[2] == "Z", "the old Claude ended")
        self.until(lambda: self.loops() == 0, "the loop ended with the session")

    def until(self, check, what, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            try:
                if check():
                    return
            except (OSError, ValueError, IndexError):
                pass
            time.sleep(0.1)
        self.fail("did not happen: " + what)

    def env(self, **values):
        for name, value in values.items():
            os.environ[name] = value
            self.addCleanup(os.environ.pop, name, None)

    def resize(self, width, height):
        """As the live view does (view/boat.py)."""
        self.on_boat("tmux set-option -w -t =boat-1: window-size manual \\; resize-window -t =boat-1: -x %d -y %d" % (width, height))

    def fonts(self):
        return [int(re.search(r"--font-size=(\d+)", line).group(1)) for line in self.opened()]

    def test_the_font_follows_the_sessions_size_and_fills_the_screen(self):
        self.env(FIRSTBOAT_DESKTOP_STILL="1", FIRSTBOAT_DESKTOP_EVERY="2")
        self.start()
        self.wait_open(1)
        self.assertEqual([10], self.fonts())                       # 140 x 50: 10 stays right
        self.until(lambda: os.path.exists(self.home("firstboat", "desktop.cap")), "the terminal measured the screen")
        for (width, height), font in (((46, 20), 26), ((60, 30), 17), ((140, 50), 10)):
            count = len(self.opened())
            self.resize(width, height)
            self.until(lambda: len(self.opened()) == count + 1 and self.window_up(), "opened again for %dx%d" % (width, height), 20)
            self.assertEqual(font, self.fonts()[-1])
            grid = self.desk("display-message -p -t =term: '#{window_width} #{window_height}'").split()
            self.assertTrue(int(grid[0]) >= width and int(grid[1]) >= height, grid)       # the whole session is shown
            self.assertLess(int(grid[1]), height + height // 10 + 2, "and it fills the screen")
        time.sleep(3)
        self.assertEqual([10, 26, 17, 10], self.fonts(), "no opening without a change")

    def test_dragging_a_window_makes_no_flicker(self):
        self.env(FIRSTBOAT_DESKTOP_STILL="2", FIRSTBOAT_DESKTOP_EVERY="6")
        self.start()
        self.wait_open(1)
        began = time.time()
        for width in range(50, 130, 8):                       # a size that changes every half second
            self.resize(width, 30)
            time.sleep(0.5)
        self.assertEqual(1, len(self.opened()), "not while it changes")
        self.until(lambda: len(self.opened()) == 2, "once when it stood still", 20)
        self.resize(46, 20)                                    # the next change: not before EVERY after the last opening
        opened = time.time()
        self.until(lambda: len(self.opened()) == 3, "and then the next", 30)
        self.assertGreaterEqual(time.time() - opened, 4)
        self.assertGreaterEqual(opened - began, 5)

    def test_a_session_that_is_cut_off_gets_a_smaller_font_at_once(self):
        self.env(FAKE_DESK_CAP="2380 480", FIRSTBOAT_DESKTOP_EVERY="60")   # a screen with fewer rows than the first guess
        self.start()
        self.until(lambda: self.fonts()[-2:] == [10, 9] and self.window_up(), "a smaller font, without waiting EVERY")
        rows = int(self.desk("display-message -p -t =term: '#{window_height}'").strip())
        self.assertGreaterEqual(rows, 50)
        time.sleep(4)
        self.assertEqual([10, 9], self.fonts(), "and it stays")

    def test_a_terminal_without_a_font_keeps_its_own(self):
        self.env(FIRSTBOAT_TERMINALS="gnome-terminal", FIRSTBOAT_DESKTOP_STILL="1", FIRSTBOAT_DESKTOP_EVERY="2")
        self.assertEqual("gnome-terminal on :0", self.start()["desktop"])
        self.until(lambda: "gnome-terminal --wait --maximize" in self.desktop_log() and self.window_up(), "open")
        self.resize(46, 20)
        time.sleep(5)
        self.assertNotIn("--font-size", self.desktop_log())
        self.assertEqual(1, self.desktop_log().count("gnome-terminal --wait"))

    def test_a_closed_terminal_opens_again_and_there_are_never_two(self):
        self.start()
        self.wait_open(1)
        time.sleep(3)
        self.desk("kill-session -t =term")                 # somebody closed the window
        self.wait_open(2)
        self.assertEqual("ghostty on :0", fb_crew.work("fix")["desktop"])    # asked again while it is open
        self.assertEqual("ghostty on :0", fb_crew.restart("boat-1")["desktop"])
        time.sleep(1.5)
        self.assertEqual((2, 1), (len(self.opened()), self.loops()))

    def test_a_restarted_claude_and_a_resumed_boat_are_shown_again(self):
        self.start()
        self.wait_open(1)
        fb_crew.tell("boat-1", "die 4")
        self.until(lambda: fb_boat.probe(fb_boat.Client(), self.boat())["session"] == "dead", "claude is dead")
        self.assertEqual("ghostty on :0", fb_crew.restart("boat-1")["desktop"])
        self.until(lambda: self.desk("capture-pane -p -t =term:").count("Claude") > 0, "the window shows the new Claude")
        self.assertEqual(1, len(self.opened()))           # the window stayed: the session is the same
        fb_boat.stop_boat("boat-1")                        # a stop ends every program, the desktop's too
        self.until(lambda: self.loops() == 0, "the loop ended with the boat")
        fb_boat.resume_boat("boat-1")
        result = fb_crew.restart("boat-1")
        self.assertEqual((True, "ghostty on :0"), (result["restarted"], result["desktop"]))
        self.wait_open(2)
        self.assertIn(LOOK, self.opened()[-1])

    def test_without_a_desktop_or_a_terminal_program_claude_starts_as_before(self):
        os.remove(os.path.join(self.root, "template", ".fake-x11", "X0"))
        result = self.start()
        self.assertEqual(("no desktop", ["trust"]), (result["desktop"], result["confirmed"]))
        self.assertEqual("alive", fb_boat.probe(fb_boat.Client(), self.boat())["session"])
        self.assertEqual([], self.opened())
        with open(self.home(".fake-x11", "X0"), "w"):
            pass
        os.environ["FIRSTBOAT_TERMINALS"] = "no-such-terminal"
        self.addCleanup(os.environ.pop, "FIRSTBOAT_TERMINALS", None)
        self.assertEqual("no terminal program", fb_crew.work("fix")["desktop"])
        self.assertEqual([], self.opened())

    def test_an_error_is_named_and_never_stops_a_start(self):
        class Broken:
            def __init__(self, answer):
                self.answer = answer

            def exec(self, ident, script, timeout=60):
                if isinstance(self.answer, Exception):
                    raise self.answer
                return self.answer
        boat = {"id": "bx_1", "name": "boat-1"}
        self.assertEqual("error: no answer", fb_crew.show_on_desktop(Broken(fb_crew.FirstboatError(5, "no answer")), boat))
        self.assertEqual("error: odd", fb_crew.show_on_desktop(Broken(RuntimeError("odd")), boat))
        self.assertEqual("error: boom", fb_crew.show_on_desktop(Broken((1, "", "boom")), boat))
        self.assertEqual("error: exit 0", fb_crew.show_on_desktop(Broken((0, "", "")), boat))
        self.fault("exec", "error", times=99)
        self.assertTrue(fb_crew.show_on_desktop(fb_boat.Client(), {"id": "bx_none", "name": "boat-9"}).startswith("error: "))

    def test_the_terminal_of_the_dock_keeps_full_control(self):
        self.assertIn("tmux attach-session -t @NAME@\n", fb_crew.LOOK_IN)
        self.assertNotIn(" -r", fb_crew.LOOK_IN)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(4))
