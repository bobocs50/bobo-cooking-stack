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
import text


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

    def test_missing_is_one_line_and_starts_nothing(self):
        out = io.StringIO()
        with mock.patch.object(fb_view, "wezterm_folders", lambda: []), mock.patch.object(fb_view, "start") as start, contextlib.redirect_stdout(out):
            self.assertEqual(fb_common.run_main(fb_view.main, []), 2)
        start.assert_not_called()
        self.assertEqual(out.getvalue().count("\n"), 1)
        self.assertIn("https://wezterm.org", json.loads(out.getvalue())["error"])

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
        first = fb_view.view()
        self.assertEqual(first["view"], "opened")
        with mock.patch.object(fb_view, "bring_to_front", return_value=True) as front:
            second = fb_view.view()
        front.assert_called_once()
        self.assertEqual((second["view"], second["pid"], len(self.started)), ("front", first["pid"], 1))

    def test_dead_process(self):
        fb_view.view()
        self.started[0].kill()
        self.started[0].wait()
        self.assertEqual(fb_view.view()["view"], "opened")
        self.assertEqual(len(self.started), 2)

    def test_number_used_again_by_another_program(self):
        first = fb_view.view()
        record = os.path.join(fb_common.folder("view"), "view.json")
        fb_common.write_text(record, json.dumps({"pid": first["pid"], "identity": "wezterm-gui.exe 12345"}))
        self.assertEqual(fb_view.view()["view"], "opened")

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
        for part in ("1 boat running", "limit $5", "boat-2", "task-boat-2", "30 min left", "next: later", "1 question for you", "Alt+Q"):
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
