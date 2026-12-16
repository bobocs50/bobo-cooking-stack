#!/usr/bin/env python3
"""Tests for fb_view.py and the panes in ../view. Run: python test_fb_view.py

No window opens: a stand-in plays WezTerm's command line, with tabs that are cut and measured as the real ones are.
Only with FIRSTBOAT_TEST_WEZTERM=1 the last test asks the real WezTerm whether it accepts the configuration.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import fb_common
import fb_view
import board   # fb_view has put ../view on the path
import boat
import glass
import plain
import text
import screens_fixture as screens


def state_of(*names, **more):
    now = time.time()
    state = fb_common.empty_state()
    state["boats"] = [{"name": name, "id": "bx_" + name, "kind": "crew", "state": "running", "size": "large", "task": "task-" + name,
                       "runs": [{"from": now - 60, "until": None, "deadline": now + 1830}]} for name in names]
    state.update(more)
    return state


class Folder(unittest.TestCase):
    """Every test has its own state folder and its own places to look for programs."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = holder.name
        places = {name: os.path.join(self.root, name) for name in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "APPDATA", "WINDIR")}
        patch = mock.patch.dict(os.environ, dict(places, FIRSTBOAT_HOME=os.path.join(self.root, "home"), PATH=os.path.join(self.root, "bin"),
                                                 HOME=self.root, USERPROFILE=self.root))
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, *parts, data=""):
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(data)
        os.chmod(path, 0o755)
        return path

    def wezterm(self, *parts):
        for name in ("wezterm", "wezterm-gui"):
            self.file(*parts, name + fb_view.EXE)
        return os.path.join(self.root, *parts)


class Finding(Folder):
    def test_path_comes_first(self):
        wanted = self.wezterm("bin")
        self.wezterm("LOCALAPPDATA", "Programs", "WezTerm")
        self.assertEqual(os.path.normcase(fb_view.find_wezterm()), os.path.normcase(wanted))

    @unittest.skipUnless(fb_view.WINDOWS, "the install folders of Windows")
    def test_install_folders(self):
        for parts in (("ProgramFiles(x86)", "WezTerm"), ("ProgramFiles", "WezTerm"), ("LOCALAPPDATA", "Programs", "WezTerm")):
            wanted = self.wezterm(*parts)
            self.assertEqual(fb_view.find_wezterm(), wanted)

    def test_half_an_installation_does_not_count(self):
        self.file("bin", "wezterm" + fb_view.EXE)
        with mock.patch.object(fb_view, "wezterm_folders", lambda: [os.path.join(self.root, "bin")]):
            self.assertRaises(fb_common.FirstboatError, fb_view.find_wezterm)

    def test_font(self):
        folder = self.wezterm("wez")
        if fb_view.WINDOWS:
            self.assertEqual(fb_view.find_font(folder), (False, ""))
            self.file("LOCALAPPDATA", "Microsoft", "Windows", "Fonts", "HackNerdFont-Regular.ttf")
            self.assertEqual(fb_view.find_font(folder), (True, ""))
        own = os.path.dirname(self.file("wez", "fonts", "HackNerdFont-Regular.ttf"))
        self.assertEqual(fb_view.find_font(folder), (True, own))

    def test_environment_without_font_and_wallpaper(self):
        with mock.patch.object(fb_view, "find_font", lambda _: (False, "")), mock.patch.dict(os.environ, WEZTERM_PANE="7", WEZTERM_UNIX_SOCKET="x"):
            env = fb_view.environment("w", self.root)
        self.assertEqual((env["FIRSTBOAT_FONT"], env["FIRSTBOAT_FONT_DIR"], env["FIRSTBOAT_GLASS"]), ("", "", ""))
        self.assertFalse([key for key in env if key.startswith("WEZTERM_")], "a view opened from a WezTerm pane must not talk to that window")

    def test_background(self):
        out = os.path.join(self.root, "glass.png")
        broken = self.file("wall", data="no picture")
        with mock.patch.object(glass, "wallpaper", lambda: broken):
            self.assertEqual(fb_view.background(out), "")
        with mock.patch.object(glass, "wallpaper", lambda: broken), mock.patch.dict(sys.modules, PIL=None):
            self.assertEqual(fb_view.background(out), "")
        self.assertFalse(os.path.exists(out))
        with mock.patch.object(glass, "wallpaper", lambda: broken), mock.patch.object(glass, "make"):
            self.assertEqual(fb_view.background(out), out)


class OneWindow(Folder):
    """A sleeping Python plays the window."""

    def setUp(self):
        super().setUp()
        self.started = []
        for name, stand_in in (("find_wezterm", lambda: "w"), ("start", self.start), ("restore", lambda pid: None), ("in_front", lambda pid: True)):
            patch = mock.patch.object(fb_view, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, wezterm, folder):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.started.append(child)
        self.addCleanup(lambda: (child.kill(), child.wait()))
        return child.pid

    def test_second_call_asks_the_open_window(self):
        first = fb_view.view("wezterm")
        self.assertEqual(first["view"], "opened")
        with mock.patch.object(fb_view, "bring_to_front", return_value=True) as front:
            second = fb_view.view("wezterm")
        front.assert_called_once()
        self.assertEqual((second["view"], second["pid"], len(self.started)), ("front", first["pid"], 1))

    def test_dead_process(self):
        fb_view.view("wezterm")
        self.started[0].kill()
        self.started[0].wait()
        self.assertEqual(fb_view.view("wezterm")["view"], "opened")
        self.assertEqual(len(self.started), 2)

    def test_number_used_again_by_another_program(self):
        first = fb_view.view("wezterm")
        record = os.path.join(fb_common.folder("view"), "view.json")
        fb_common.write_text(record, json.dumps({"pid": first["pid"], "identity": "wezterm-gui.exe 12345"}))
        self.assertEqual(fb_view.view("wezterm")["view"], "opened")

    def test_unreadable_record(self):
        for data in ("", "[]", '{"pid": null, "identity": "x"}', '{"pid": 1}'):
            fb_common.write_text(os.path.join(fb_common.folder("view"), "view.json"), data)
            self.assertIsNone(fb_view.open_window(os.path.join(fb_common.folder("view"), "view.json")), data)

    def test_front_is_only_said_when_it_happened(self):
        front = os.path.join(self.root, "front")
        self.assertFalse(fb_view.bring_to_front(1, front, wait=0.3))   # nobody took the file away
        self.assertFalse(os.path.exists(front), "a request left behind would pull the next window to the front")
        with mock.patch.object(fb_view, "in_front", lambda pid: False), mock.patch.object(fb_common, "write_text"):
            self.assertFalse(fb_view.bring_to_front(1, front, wait=0.3))
        with mock.patch.object(fb_common, "write_text"):
            self.assertTrue(fb_view.bring_to_front(1, front, wait=0.3))

    def test_identity(self):
        self.assertEqual(fb_view.identity(os.getpid()), fb_view.identity(os.getpid()))
        self.assertTrue(fb_view.identity(os.getpid()))


class Window:
    """WezTerm's command line as far as the board uses it. A tab is a tree of cuts: [side by side?, first, second, size of the first]."""

    def __init__(self, width=211, height=64):
        self.size, self.tabs, self.next, self.active, self.calls, self.fail, self.zoomed = (width, height), {0: 0}, 1, 0, [], None, None

    def rects(self, tree, x, y, w, h):
        if not isinstance(tree, list):
            return {tree: (x, y, w, h)}
        wide, first, second, cut = tree
        if wide:
            return {**self.rects(first, x, y, cut, h), **self.rects(second, x + cut + 1, y, w - cut - 1, h)}
        return {**self.rects(first, x, y, w, cut), **self.rects(second, x, y + cut + 1, w, h - cut - 1)}

    def tab_of(self, pane):
        return next(tab for tab, tree in self.tabs.items() if pane in self.rects(tree, 0, 0, *self.size))

    def panes(self):
        return [{"pane_id": pane, "tab_id": tab, "left_col": x, "top_row": y, "size": {"cols": w, "rows": h}, "is_active": pane == self.active,
                 "is_zoomed": pane == self.zoomed}
                for tab, tree in self.tabs.items() for pane, (x, y, w, h) in self.rects(tree, 0, 0, *self.size).items()]

    def without(self, tree, pane):
        if not isinstance(tree, list):
            return None if tree == pane else tree
        first, second = self.without(tree[1], pane), self.without(tree[2], pane)
        return second if first is None else first if second is None else [tree[0], first, second, tree[3]]

    def remove(self, pane):
        tab = self.tab_of(pane)
        self.tabs[tab] = self.without(self.tabs[tab], pane)
        if self.tabs[tab] is None:
            del self.tabs[tab]

    def replace(self, tree, pane, by):
        if not isinstance(tree, list):
            return by if tree == pane else tree
        return [tree[0], self.replace(tree[1], pane, by), self.replace(tree[2], pane, by), tree[3]]

    def call(self, verb, *args):
        args = [str(arg) for arg in args]
        self.calls.append(verb)
        if self.fail == verb:
            raise RuntimeError("wezterm cli %s: refused" % verb)
        pane = int(args[args.index("--pane-id") + 1])
        tab = self.tab_of(pane)
        if verb == "kill-pane":
            self.remove(pane)
        elif verb == "activate-pane":
            self.active = pane
        elif verb == "zoom-pane":
            self.zoomed = pane
        elif verb == "move-pane-to-new-tab":
            self.zoomed = None
            self.remove(pane)
            self.tabs[max(self.tabs, default=0) + 100] = pane
        else:
            if "--move-pane-id" in args:
                new = int(args[args.index("--move-pane-id") + 1])
                assert self.tab_of(new) != tab, "a pane is moved from the old tab only"
                self.remove(new)
            else:
                new, self.next = self.next, self.next + 1
            x, y, w, h = self.rects(self.tabs[tab], 0, 0, *self.size)[pane]
            wide, before = "--right" in args, "--top" in args
            whole = w if wide else h
            part = whole * int(args[args.index("--percent") + 1]) // 100
            self.tabs[tab] = self.replace(self.tabs[tab], pane, [wide, new, pane, part] if before else [wide, pane, new, whole - part - 1])
            self.active = new
            return str(new)
        return ""


class Panes(unittest.TestCase):
    def setUp(self):
        self.window = Window()
        self.layout = board.Layout(self.window, 0, lambda name: ["show", name])

    def check(self, names):
        """Each boat has one pane, all in one tab, in order, evenly; the board lies below them all."""
        panes = {pane["pane_id"]: pane for pane in self.window.panes()}
        self.assertEqual(len(self.window.tabs), 1)
        self.assertEqual(len(panes), len(names) + 1)
        self.assertEqual(sorted(self.layout.panes), sorted(names))
        self.assertEqual(panes[0]["size"]["cols"], self.window.size[0])
        if not names:
            return
        self.assertLess(abs(panes[0]["size"]["rows"] - 0.14 * self.window.size[1]), 2)
        for column in board.columns(names):
            mine = [panes[self.layout.panes[name]] for name in column]
            self.assertEqual(len({pane["left_col"] for pane in mine}), 1)
            heights = [pane["size"]["rows"] for pane in mine]
            self.assertLessEqual(max(heights) - min(heights), 2, names)
            self.assertEqual([pane["top_row"] for pane in mine], sorted(pane["top_row"] for pane in mine))
        widths = [panes[self.layout.panes[column[0]]]["size"]["cols"] for column in board.columns(names)]
        self.assertLessEqual(max(widths) - min(widths), 4, names)

    def test_any_change_from_one_to_six(self):
        every = ["boat-%d" % number for number in range(1, 8)]
        for start in range(7):
            for end in range(7):
                for shift in (0, 1):
                    self.setUp()
                    for names in (every[:start], every[shift:shift + end]):
                        self.layout.follow(names)
                        self.check(names)

    def test_panes_are_kept_and_nothing_moves_without_a_change(self):
        self.layout.follow(["boat-1", "boat-2"])
        before = dict(self.layout.panes)
        self.assertTrue(self.layout.follow(["boat-1", "boat-2", "boat-3"]))
        self.assertEqual({name: self.layout.panes[name] for name in before}, before)
        self.window.calls.clear()
        self.assertFalse(self.layout.follow(["boat-1", "boat-2", "boat-3"]))
        self.assertEqual(self.window.calls, [])

    def test_a_pane_closed_by_hand_comes_back(self):
        self.layout.follow(["boat-1", "boat-2"])
        self.window.remove(self.layout.panes["boat-2"])
        self.layout.follow(["boat-1", "boat-2"])
        self.check(["boat-1", "boat-2"])

    def test_another_window_size(self):
        self.layout.follow(["boat-1", "boat-2", "boat-3"])
        self.window.size = (120, 40)
        self.assertTrue(self.layout.follow(["boat-1", "boat-2", "boat-3"]))
        self.check(["boat-1", "boat-2", "boat-3"])

    def test_places_come_back_exactly(self):
        names = ["boat-1", "boat-2", "boat-3", "boat-4"]
        self.layout.follow(names)
        before = board.places(self.window.panes())
        self.window.tabs = {tab: [tree[0], tree[1], tree[2], tree[3] - 1] for tab, tree in self.window.tabs.items()}
        self.assertNotEqual(board.places(self.window.panes()), before)
        self.assertTrue(self.layout.follow(names))
        self.assertEqual(board.places(self.window.panes()), before)

    def test_every_failure_is_repaired_by_the_next_round(self):
        for verb in ("kill-pane", "move-pane-to-new-tab", "split-pane", "activate-pane"):
            self.setUp()
            self.layout.follow(["boat-1", "boat-2", "boat-3"])
            self.window.fail = verb
            self.assertRaises(RuntimeError, self.layout.follow, ["boat-2", "boat-3", "boat-4"])
            self.window.fail = None
            self.layout.follow(["boat-2", "boat-3", "boat-4"])
            self.check(["boat-2", "boat-3", "boat-4"])

    def test_focus_and_zoom_stay(self):
        self.layout.follow(["boat-1", "boat-2"])
        self.window.active = self.window.zoomed = self.layout.panes["boat-2"]
        self.window.calls.clear()
        self.layout.follow(["boat-1", "boat-2"])
        self.assertEqual(self.window.calls, [], "a pane in full screen is left alone")
        self.layout.follow(["boat-1", "boat-2", "boat-3"])
        self.assertEqual((self.window.active, self.window.zoomed), (self.layout.panes["boat-2"],) * 2)


    def test_keys_follow_the_names(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, FIRSTBOAT_PANES=os.path.join(folder, "panes.txt")):
            for names in (["boat-2", "boat-3"], ["boat-2", "boat-3", "boat-4"], ["boat-3", "boat-4"]):
                self.layout.follow(names)
                board.tell_keys(self.layout)
                told = dict(line.split() for line in fb_common.read_text(os.environ["FIRSTBOAT_PANES"]).splitlines())
                self.assertEqual(told, {name: str(pane) for name, pane in dict(self.layout.panes, board=0).items()})


class Boats(unittest.TestCase):
    def test_list_of_names(self):
        state = state_of("boat-10", "boat-2", "boat-3", "boat-4")
        state["boats"][2]["state"] = "stopped"
        state["boats"][3]["kind"] = "template"
        names = board.Names()
        self.assertEqual(names.now(state, 100), ["boat-2", "boat-10"])
        self.assertEqual(names.now(state_of("boat-2"), 100 + board.GRACE), ["boat-2", "boat-10"])
        self.assertEqual(names.now(state_of("boat-2"), 101 + board.GRACE), ["boat-2"])
        self.assertEqual(names.now(state_of(), 200), [])

    def test_board(self):
        state = state_of("boat-2", tasks=[{"slug": "later", "state": "waiting"}], decisions=[{"state": "open"}, {"state": "answered"}])
        seen = text.bare("\n".join(board.rows(state, 100)))
        for part in ("1 boat running", "limit $5", "boat-2", "task-boat-2", "30 min left", "next: later", "1 question for you", "Alt+M", "Alt+Q"):
            self.assertIn(part, seen)
        self.assertIn("0 boats running", text.bare(board.rows(state_of(), 100)[0]))

    def test_rows_fit_the_pane(self):
        one = state_of("boat-2")["boats"][0]
        one["task"] = "a-very-long-name-for-a-task-that-does-not-fit"
        lines = ["\x1b[1mword\x1b[0m " * 60, "漢字" * 40, "x" * 300, "◯ general-purpose  Check   1m 4s · ↓ 3.2k tokens"] * 5
        for width, height in ((30, 8), (45, 12), (105, 54)):
            rows = boat.rows("boat-2", one, lines, width, height)
            self.assertLessEqual(len(rows), height)
            for row in rows:
                self.assertEqual(sum(map(text.cells, text.bare(row))), width, repr(row))

    def test_screen_hides_logins_and_survives_a_silent_boat(self):
        one = state_of("boat-2")["boats"][0]
        with mock.patch.object(boat.fb_boat, "Client") as client:
            client.return_value.exec.return_value = (0, "key sk-" + "ant1" * 8 + "\nsecond  ", "")
            self.assertEqual(boat.screen(one), ["key [hidden]", "second"])
            client.return_value.exec.return_value = (1, "", "can't find session")
            self.assertEqual(boat.screen(one), ["no Claude session on this boat"])
            client.return_value.exec.side_effect = boat.fb_boat.Unreachable("no line")
            self.assertEqual(boat.screen(one), ["no answer just now (Unreachable)"])

    def test_strip_names_the_key(self):
        one = state_of("boat-2")["boats"][0]
        self.assertIn("boat-2  Alt+2  task-boat-2", text.bare(boat.rows("boat-2", one, [], 80, 5)[0]))
        self.assertNotIn("Alt+", text.bare(boat.rows("boat-12", one, [], 80, 5)[0]))   # no key has two digits

    def test_text_of_claude(self):
        lines = ["● done", "────────", "❯", "  auto mode on (shift+tab to cycle)", "◯ general-purpose  One", "↓ 3 more", ""]
        self.assertEqual(text.body(lines), ["● done", "◯ One", "↓ 3 more"])
        self.assertEqual(text.agents(lines), 4)
        self.assertNotIn("\x1b]", "".join(text.wrap("a\x1b]0;title\x07b\x1b[2Jc", 10, 1)))

    def test_a_new_size_is_painted_at_once(self):
        sizes, painted = iter([(50, 10), (50, 10), (20, 5)] + [(20, 5)] * 50), []
        with mock.patch.object(text, "size", lambda: next(sizes)), mock.patch.object(text, "draw", lambda rows, height: painted.append(height)):
            text.show(lambda width, height: [], 0.5)
        self.assertEqual(painted, [10, 5])


class WithoutWezTerm(Folder):
    """No terminal is ever opened here: Popen is a stand-in, and the view that would run in it writes its record or does not."""

    def setUp(self):
        super().setUp()
        self.commands, self.shows, self.ends = [], True, None
        for target, name, stand_in in ((fb_view.subprocess, "Popen", self.popen), (fb_view, "wezterm_folders", lambda: []), (fb_view, "identity", lambda pid: "me")):
            patch = mock.patch.object(target, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)

    def popen(self, command, **options):
        self.commands.append((command, options))
        if self.shows:
            fb_common.write_text(os.path.join(fb_common.folder("view"), "plain.json"), json.dumps({"pid": 4711, "identity": "me"}))
        return mock.Mock(poll=lambda: self.ends)

    def call(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fb_common.run_main(fb_view.main, list(argv))
        self.assertEqual(out.getvalue().count("\n"), 1)
        return code, json.loads(out.getvalue())

    def on(self, platform, *programs):
        if platform == "linux":   # a Linux desktop: the test does not lean on the machine it runs on
            desktop = mock.patch.dict(os.environ, DISPLAY=":0")
            desktop.start()
            self.addCleanup(desktop.stop)
            os.environ.pop("WAYLAND_DISPLAY", None)
        for patch in (mock.patch.object(fb_view, "WINDOWS", platform == "win32"), mock.patch.object(sys, "platform", platform),
                      mock.patch.object(fb_view.shutil, "which", lambda name: "/bin/" + name if name in programs else None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_opens_once_and_python_is_the_standard(self):
        self.on("win32", "wt")
        code, said = self.call()
        self.assertEqual((code, said["view"], said["pid"]), (0, "opened in a terminal window", 4711))
        self.assertNotIn("hint", said)   # nothing is missing: WezTerm was not asked for
        self.assertNotIn("setting", said)
        self.assertEqual(self.call()[1]["view"], "open already in a terminal window")
        self.assertEqual(self.call("--plain")[1]["view"], "open already in a terminal window")
        self.assertEqual(len(self.commands), 1)

    def set(self, value):
        self.assertEqual(self.call("--set", value)[1]["view_setting"], value)

    def wezterm_there(self):
        for name, stand_in in (("find_wezterm", lambda: "w"), ("start", self.start), ("restore", lambda pid: None), ("in_front", lambda pid: True)):
            patch = mock.patch.object(fb_view, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        self.started = []

    def start(self, wezterm, folder):
        self.started.append(wezterm)
        return 4712

    def test_without_a_setting_python_opens_although_wezterm_is_there(self):
        self.on("linux", "xterm")
        self.wezterm_there()
        with mock.patch.dict(os.environ, DISPLAY=":0"):
            said = self.call()[1]
        self.assertEqual((said["view"], self.started, len(self.commands)), ("opened in a terminal window", [], 1))

    def test_the_setting_is_kept_in_the_state_folder_and_switches_wezterm_on(self):
        self.on("linux", "xterm")
        self.wezterm_there()
        self.set("wezterm")
        self.assertEqual(fb_common.load()["settings"]["view"], "wezterm")
        self.assertTrue(os.path.isfile(fb_common.state_path()))
        self.assertTrue(fb_common.state_path().startswith(self.root))
        self.assertEqual((self.call()[1]["view"], self.started), ("opened", ["w"]))
        os.remove(os.path.join(fb_common.folder("view"), "view.json"))   # that window is closed
        self.set("python")
        self.assertEqual(self.call()[1]["view"], "opened in a terminal window")

    def test_a_broken_or_unknown_value_means_python_and_says_so(self):
        self.on("linux", "xterm")
        self.wezterm_there()
        for value in ("gnome", "", None, 3, ["wezterm"], "WezTerm "):
            with fb_common.change() as state:
                state["settings"]["view"] = value
            said = self.call()[1]
            self.assertEqual((said["view"], self.started), ("opened in a terminal window", []), value)
            self.assertIn("not python or wezterm", said["setting"])
            os.remove(os.path.join(fb_common.folder("view"), "plain.json"))
        with self.assertRaises(SystemExit):   # --set takes the two words only
            with contextlib.redirect_stderr(io.StringIO()):
                self.call("--set", "gnome")
        self.assertEqual(fb_common.load()["settings"]["view"], "WezTerm ")

    def test_wezterm_set_but_not_installed_gives_python_and_a_hint(self):
        self.on("linux", "xterm")
        said = self.call("--set", "wezterm")[1]
        self.assertIn("https://wezterm.org", said["hint"])   # at the moment of setting
        said = self.call()[1]
        self.assertEqual(said["view"], "opened in a terminal window")
        self.assertIn("https://wezterm.org", said["hint"])
        self.assertNotIn("setting", said)

    def test_one_call_option_leaves_the_setting_alone(self):
        self.on("linux", "xterm")
        self.wezterm_there()
        self.assertEqual(self.call("--wezterm")[1]["view"], "opened")
        self.assertEqual(fb_common.load()["settings"]["view"], "python")
        self.set("wezterm")
        os.remove(os.path.join(fb_common.folder("view"), "view.json"))
        self.assertEqual(self.call("--plain")[1]["view"], "opened in a terminal window")
        self.assertEqual((fb_common.load()["settings"]["view"], len(self.started)), ("wezterm", 1))
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                self.call("--plain", "--wezterm")

    def test_a_window_of_the_other_kind_is_not_doubled(self):
        self.on("linux", "xterm")
        self.wezterm_there()
        with mock.patch.dict(os.environ, DISPLAY=":0"):
            self.set("wezterm")
            self.assertEqual(self.call()[1]["view"], "opened")
            self.set("python")   # python is set, a WezTerm window is open
            with mock.patch.object(fb_view, "bring_to_front", return_value=True):
                said = self.call()[1]
            self.assertEqual((said["view"], len(self.commands), len(self.started)), ("front", 0, 1))
            self.assertIn("close it", said["hint"])
            os.remove(os.path.join(fb_common.folder("view"), "view.json"))
            self.assertEqual(self.call()[1]["view"], "opened in a terminal window")   # now a Python window is open
            self.set("wezterm")   # wezterm is set, a Python window is open
            said = self.call()[1]
            self.assertEqual((said["view"], len(self.commands), len(self.started)), ("open already in a terminal window", 1, 1))
            self.assertIn("close it", said["hint"])

    def test_plain_although_wezterm_is_there(self):
        self.on("win32", "wt")
        with mock.patch.object(fb_view, "find_wezterm", lambda: "w"), mock.patch.object(fb_view, "start") as start:
            self.assertNotIn("hint", self.call("--plain")[1])
        start.assert_not_called()

    def test_each_system(self):
        for platform, programs, first in (("win32", ("wt",), "/bin/wt"), ("win32", (), sys.executable), ("darwin", (), "osascript"),
                                          ("linux", ("konsole", "xterm"), "/bin/konsole")):
            with mock.patch.dict(os.environ, DISPLAY=":0"):
                self.on(platform, *programs)
                command, options = next(iter(fb_view.terminal_windows()))
            self.assertEqual(command[0], first)
            self.assertIn("--here", " ".join(command))
            self.assertIn("--home", " ".join(command))
            self.assertEqual(options.get("creationflags"), 0x10 if command[0] == sys.executable else None)

    def test_the_next_terminal_when_one_does_not_start(self):
        self.on("linux", "konsole", "xterm")
        self.shows, self.ends = False, 1
        with mock.patch.dict(os.environ, DISPLAY=":0"):
            code, said = self.call()
        self.assertEqual([command[0] for command, _ in self.commands], ["/bin/konsole", "/bin/xterm"])
        self.assertEqual(code, 2)
        self.assertIn("--here", said["error"])

    def test_no_second_window_when_the_first_stays_silent(self):
        self.on("linux", "konsole", "xterm")
        self.shows = False
        with mock.patch.dict(os.environ, DISPLAY=":0"):
            self.assertRaises(fb_common.FirstboatError, fb_view.open_terminal, os.path.join(fb_common.folder("view"), "plain.json"), wait=0.3)
        self.assertEqual(len(self.commands), 1)

    def test_no_desktop_prints_the_line(self):
        self.on("linux", "xterm")
        with mock.patch.dict(os.environ):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("WAYLAND_DISPLAY", None)
            code, said = self.call()
        self.assertEqual((code, self.commands), (2, []))
        self.assertIn('fb_view.py" --here', said["error"])

    def test_here_needs_a_terminal_and_leaves_no_record(self):
        with mock.patch.object(sys, "stdin", io.StringIO()):
            self.assertEqual(self.call("--here")[0], 2)
        self.assertFalse(os.path.exists(os.path.join(fb_common.folder("view"), "plain.json")))


class FakeTerminal:
    """A size, keys that are typed at their turn, and every picture that was painted."""

    def __init__(self, *turns, size=(160, 45)):
        self.turns, self.now, self.pictures = list(turns), size, []

    def size(self):
        return self.now

    def draw(self, rows, height):
        self.pictures.append("\n".join(text.bare(row) for row in rows))

    def keys(self, wait):
        if not self.turns:
            return "q"
        turn = self.turns.pop(0)
        return (turn() or "") if callable(turn) else turn


class Plain(Folder):
    def put(self, *names, **more):
        fb_common.write_text(fb_common.state_path(), json.dumps(state_of(*names, **more)))

    def run_with(self, terminal, look=lambda boat: ["screen of " + boat["name"]]):
        """The loop with a clock that is a second further at every turn."""
        clock = iter(range(int(time.time()), int(time.time()) + 10000))
        screens = plain.Screens(look)
        screens.follow = lambda state: screens.lines.update((boat_["name"], look(boat_)) for boat_ in boat.crew(state))
        with mock.patch.object(plain, "time", mock.Mock(time=lambda: next(clock))):
            plain.run(terminal, screens)
        return terminal.pictures

    def test_every_picture_fits_exactly(self):
        for count in range(8):
            names = ["boat-%d" % number for number in range(2, 2 + count)]
            lines = {name: ["word " * 60, "漢字" * 50, "◯ general-purpose  Check"] * 30 for name in names}
            for width, height in ((20, 6), (79, 24), (99, 30), (119, 30), (160, 45), (211, 63), (300, 20)):
                for large in (None, "boat-2"):
                    rows = plain.frame(state_of(*names), names, lines, width, height, large)
                    self.assertEqual(len(rows), height, (count, width, height))
                    self.assertEqual({sum(map(text.cells, text.bare(row))) for row in rows}, {width}, (count, width, height))
        for width, height in ((1, 1), (5, 3), (19, 40)):
            self.assertEqual(len(plain.frame(state_of("boat-2"), ["boat-2"], {}, width, height)), height)

    def test_side_by_side_or_one_at_a_time(self):
        names = ["boat-2", "boat-3", "boat-4"]
        lines = {name: ["screen of " + name] for name in names}
        wide = text.bare("\n".join(plain.frame(state_of(*names), names, lines, 160, 45)))
        self.assertTrue(all("screen of " + name in wide for name in names))
        narrow = text.bare("\n".join(plain.frame(state_of(*names), names, lines, 80, 24)))
        self.assertEqual([name for name in names if "screen of " + name in narrow], ["boat-2"])
        self.assertIn("boat-4", narrow)   # the board names them all
        self.assertIn("q leave", narrow)

    def test_keys(self):
        self.put("boat-2", "boat-3")
        pictures = self.run_with(FakeTerminal("", "3", "9", "0", ""))
        both = [("screen of boat-2" in picture, "screen of boat-3" in picture) for picture in pictures]
        self.assertEqual(both[0], (True, True))
        self.assertIn((False, True), both)
        self.assertEqual(both[-1], (True, True))

    def test_a_boat_comes_and_one_goes(self):
        self.put("boat-2")
        pictures = self.run_with(FakeTerminal("2", lambda: self.put("boat-2", "boat-3"), "0", "", lambda: self.put("boat-3"), *[""] * 20))
        self.assertNotIn("boat-3", pictures[0])
        self.assertTrue(any("screen of boat-2" in picture and "screen of boat-3" in picture for picture in pictures))
        self.assertTrue(any("this pane closes in a moment" in picture for picture in pictures))
        self.assertNotIn("boat-2 ", pictures[-1].replace("2 boat-2 and so on", ""))

    def test_a_damaged_state_is_said_and_gets_over(self):
        self.put("boat-2")
        pictures = self.run_with(FakeTerminal("", lambda: fb_common.write_text(fb_common.state_path(), "{"), "", "", lambda: self.put("boat-2"), "", ""))
        self.assertTrue(any("could not read" in picture for picture in pictures))
        self.assertNotIn("could not read", pictures[-1])

    def test_nothing_new_is_not_painted_again(self):
        self.put("boat-2")
        with mock.patch.object(board.time, "strftime", lambda _: "10:00:00"), mock.patch.object(boat, "left", lambda _: "30 min left"), \
                mock.patch.object(board.fb_boat, "spend", lambda _: {"spent": 0, "limit": 5}):
            self.assertEqual(len(self.run_with(FakeTerminal(*[""] * 10))), 1)

    def test_threads_end_with_their_boat(self):
        screens, looked = plain.Screens(lambda boat_: looked.append(boat_["name"]) or 1 / 0), []
        with mock.patch.object(boat, "EVERY", 0.01):
            screens.follow(state_of("boat-2"))
            thread = screens.threads["boat-2"]
            end = time.time() + 5
            while "boat-2" not in screens.lines and time.time() < end:
                time.sleep(0.01)
            self.assertEqual(screens.lines["boat-2"], ["no answer just now (ZeroDivisionError)"])
            screens.follow(state_of())
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(thread.daemon)

    def test_terminal_is_restored_however_it_ends(self):
        for fault in (None, KeyboardInterrupt, SystemExit, ValueError):
            out, undone = io.StringIO(), []

            def system(terminal):
                terminal.undo.append(lambda: undone.append("keyboard"))
                terminal.undo.append(lambda: 1 / 0)   # a step that fails does not stop the others

            with mock.patch.object(plain.Terminal, "windows", system), mock.patch.object(plain.Terminal, "posix", system), contextlib.redirect_stdout(out):
                with contextlib.suppress(*([fault] if fault else [])), plain.Terminal():
                    if fault:
                        raise fault()
            self.assertTrue(out.getvalue().endswith("\x1b[?25h\x1b[?1049l"), fault)
            self.assertEqual(undone, ["keyboard"])

    def test_the_window_is_called_firstboat_and_the_title_comes_back(self):
        out = io.StringIO()
        with mock.patch.object(plain.Terminal, "windows", lambda terminal: None), mock.patch.object(plain.Terminal, "posix", lambda terminal: None), \
                mock.patch.object(plain, "WINDOWS", False), contextlib.redirect_stdout(out), plain.Terminal():
            self.assertIn("\x1b]2;firstboat\x07", out.getvalue())
        self.assertIn("\x1b[23;2t", out.getvalue())

    @unittest.skipUnless(plain.WINDOWS, "the keys of Windows")
    def test_windows_keys(self):
        import msvcrt
        typed = list("\xe0H3\x00;0")
        with mock.patch.object(msvcrt, "kbhit", lambda: bool(typed)), mock.patch.object(msvcrt, "getwch", lambda: typed.pop(0)):
            self.assertEqual(plain.Terminal().keys(0.01), "30")
            self.assertEqual(plain.Terminal().keys(0.01), "")

    @unittest.skipIf(plain.WINDOWS, "needs a pseudo terminal, which Windows' Python does not have")
    def test_in_a_real_pseudo_terminal(self):
        import pty
        import select
        import signal
        import termios
        self.put()
        for leave in (b"q", b"\x03", signal.SIGTERM):
            ours, theirs = pty.openpty()
            before, seen = termios.tcgetattr(theirs), b""
            child = subprocess.Popen([sys.executable, fb_view.__file__, "--here"], stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True,
                                     preexec_fn=lambda: __import__("fcntl").ioctl(0, termios.TIOCSCTTY, 0))
            end = time.time() + 20
            while b"No boat runs" not in seen and time.time() < end:
                if select.select([ours], [], [], 0.2)[0]:
                    seen += os.read(ours, 65536)
            child.send_signal(leave) if isinstance(leave, signal.Signals) else os.write(ours, leave)
            self.assertEqual(child.wait(20), 0, leave)
            while select.select([ours], [], [], 0.2)[0]:
                seen += os.read(ours, 65536)
            self.assertIn(b"\x1b[?1049l", seen)
            self.assertEqual(termios.tcgetattr(theirs), before)
            os.close(ours)
            os.close(theirs)


class Readable(unittest.TestCase):
    """A screen with Claude's side panel reads as paragraphs; tables, diffs and plain screens stay as they were."""

    def rows(self, lines, width=90):
        return [text.bare(row).rstrip() for row in text.claude(lines, width)]

    def test_the_side_panel_is_cut_off(self):
        for column in (110, 120):
            seen = self.rows(screens.panel_screen(column), 90)
            self.assertFalse([row for row in seen if "\u2502" in row or "No changes" in row], seen)
            self.assertTrue(seen[0].startswith("\u25cf I read the three scripts") and seen[1].startswith("  "), seen)
            self.assertEqual(sum(row.startswith("\u25cf") for row in seen), 2)   # two paragraphs, joined and wrapped once

    def test_no_word_stands_alone_at_the_panel(self):
        for width in (60, 90, 150, 219):
            seen = self.rows(screens.panel_screen(), width)
            paragraph = [row for row in seen if not row.startswith(("  -", "\u23bf"))]
            self.assertTrue(all(len(row.split()) > 1 for row in paragraph), (width, seen))
        wide = self.rows(screens.panel_screen(), 219)
        self.assertEqual(len([row for row in wide if row.startswith("\u25cf")]), 2)
        self.assertEqual(len(wide), 4, wide)   # two paragraphs, one list item, "Ran"; each on one row

    def test_a_list_item_keeps_its_indent(self):
        seen = self.rows(screens.panel_screen(), 60)
        at = next(number for number, row in enumerate(seen) if row.startswith("  - first"))
        self.assertTrue(seen[at + 1].startswith("    "), seen)

    def test_a_panel_over_part_of_the_height(self):
        lines = ["\u25cf a plain row that has no panel"] + screens.with_panel(["  row %d of the block" % number for number in range(6)], 60) + ["  after"]
        seen = self.rows(lines)
        self.assertFalse([row for row in seen if "\u2502" in row or "No changes" in row], seen)
        self.assertIn("  after", seen)

    def test_the_colours_stay_right_of_the_cut(self):
        row = "\x1b[38;2;1;2;3mred part" + " " * 50 + "\x1b[0m\u2502 panel"
        out = text.cut(row, 58)
        self.assertEqual(text.bare(out), "red part")
        self.assertTrue(out.startswith("\x1b[38;2;1;2;3m"))

    def test_a_table_a_box_a_diff_and_code_stay(self):
        table = screens.table_screen()
        self.assertEqual(text.apart(table), (table, 0))
        box = ["\u256d" + "\u2500" * 40 + "\u256e"] + ["\u2502 line %d" % n + " " * 30 + "\u2502" for n in range(5)] + ["\u2570" + "\u2500" * 40 + "\u256f"]
        self.assertEqual(text.apart(box), (box, 0))
        diff = screens.diff_screen()
        self.assertEqual(text.apart(diff), (diff, 0))
        shown = self.rows(diff, 100)
        self.assertIn("      42 -    return a | 1", shown)
        self.assertIn("      42 +    return a | 2", shown)
        self.assertEqual(sum(row.count("\u2502") for row in self.rows(table)), 9)
        self.assertEqual(self.rows(table)[1:3], ["  \u250c\u2500\u2500\u2500\u2500\u2500\u2500\u252c\u2500\u2500\u2500\u2500\u2500\u2500\u2510", "  \u2502 name \u2502 size \u2502"])

    def test_a_screen_without_a_panel(self):
        lines = ["\u25cf Short row.", "  and its second row, which is short", "", "\u25cf " + "word " * 40]
        seen = self.rows(lines, 50)
        self.assertEqual(seen[:2], ["\u25cf Short row.", "  and its second row, which is short"])
        self.assertEqual(text.apart(lines), (lines, 0))

    def test_the_contrast(self):
        def light(colour):
            return sum(weight * (c / 255 / 12.92 if c / 255 <= 0.03928 else ((c / 255 + 0.055) / 1.055) ** 2.4) for weight, c in zip((0.2126, 0.7152, 0.0722), colour))

        def ratio(front, back):
            high, low = sorted((light(front), light(back)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        def code(escape):
            return tuple(int(part) for part in re.findall(r"\d+", escape)[2:5])

        wallpaper = tuple(round(c * glass.TINT + 255 * (1 - glass.TINT)) for c in glass.BASE)   # a white wallpaper under the tint
        for back in (text.BACKGROUND, wallpaper, code(text.STRIP)):
            self.assertGreaterEqual(ratio(text.FOREGROUND, back), 10)   # also on the lightest spot a wallpaper can leave
            for name in ("TEAL", "IRIS", "GOLD", "ROSE"):
                self.assertGreaterEqual(ratio(code(getattr(text, name)), back), 10 if back == text.BACKGROUND else 8, (name, back))
            self.assertGreaterEqual(ratio(code(text.DIM), back), 5, back)
        for colour in text.BOATS:
            self.assertGreaterEqual(ratio(tuple(map(int, colour.split(";"))), code(text.STRIP)), 5, colour)
        lua = fb_common.read_text(os.path.join(fb_view.VIEW, "boats.lua"))
        self.assertIn('foreground = "#%02x%02x%02x"' % text.FOREGROUND, lua)
        self.assertIn('background = "#%02x%02x%02x"' % text.BACKGROUND, lua)
        self.assertEqual(glass.BASE, text.BACKGROUND)
        self.assertRegex(lua, r"config\.font_size = 12\.5\b")
        self.assertRegex(lua, r"config\.line_height = 1\.15\b")


class Command(unittest.TestCase):
    def test_page_and_lists(self):
        skills = os.path.dirname(os.path.dirname(fb_view.VIEW))
        page = fb_common.read_text(os.path.join(skills, "firstboat-view", "SKILL.md"))
        self.assertIn("name: firstboat-view\n", page.replace("\r\n", "\n"))
        for path in re.findall(r"<skill>/([^\"`]+)", page) + re.findall(r"\]\(([^)#]+)\)", page):
            self.assertTrue(os.path.isfile(os.path.join(skills, "firstboat-view", path)), path)
        plugin = os.path.join(os.path.dirname(skills), ".claude-plugin", "plugin.json")
        if os.path.isfile(plugin):   # an installed copy has none
            self.assertIn("./skills/firstboat-view", json.loads(fb_common.read_text(plugin))["skills"])


class Configuration(unittest.TestCase):
    def test_size_key_and_title(self):
        lua = fb_common.read_text(os.path.join(fb_view.VIEW, "boats.lua"))
        self.assertIn('key = "m", mods = "ALT"', lua)
        self.assertIn('window_decorations = "TITLE | RESIZE"', lua)
        self.assertNotIn("window:gui_window():maximize()", lua)
        callback = lua[lua.index("local change_size"):lua.index("config.keys")]
        self.assertNotIn("gui_window", callback)   # the callback's window is a GUI window already
        self.assertIn("get_dimensions().pixel_width", callback)
        self.assertNotIn("maximized =", lua)   # it opens as a normal window
        self.assertIn('format-window-title", function() return "firstboat"', lua)

    def test_no_reload(self):
        """A reload drops the timers of boats.lua, and WezTerm reloads at every write into the folder of its configuration."""
        with open(os.path.join(fb_view.VIEW, "boats.lua"), encoding="utf-8") as handle:
            self.assertRegex(handle.read(), r"(?m)^config\.automatically_reload_config = false$")

    @unittest.skipUnless(os.environ.get("FIRSTBOAT_TEST_WEZTERM"), "starts WezTerm's own program; set FIRSTBOAT_TEST_WEZTERM=1 to ask it")
    def test_wezterm_accepts_it(self):
        try:
            folder = fb_view.find_wezterm()
        except fb_common.FirstboatError:
            self.skipTest("WezTerm is not installed")
        with tempfile.TemporaryDirectory() as home:
            for font, own in ((False, ""), fb_view.find_font(folder)):
                with mock.patch.object(fb_view, "find_font", lambda _: (font, own)), mock.patch.dict(os.environ, FIRSTBOAT_HOME=home):
                    env = fb_view.environment(folder, home)
                done = subprocess.run([env["FIRSTBOAT_WEZTERM"], "--config-file", os.path.join(fb_view.VIEW, "boats.lua"), "ls-fonts"], env=env,
                                      capture_output=True, encoding="utf-8", errors="replace", timeout=60)
                self.assertEqual((done.returncode, re.findall("ERROR.*", done.stderr)), (0, []))
                self.assertEqual("Hack Nerd Font" in done.stdout, font)


if __name__ == "__main__":
    unittest.main()
