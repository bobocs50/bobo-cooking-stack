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
import types
import unittest
from unittest import mock

import fb_common
import fb_view
import board   # fb_view has put ../view on the path
import boat
import glass
import line as inputline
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
        rows = board.grid(names, self.window.size[0])
        self.assertEqual([len(row) for row in rows], board.shape(len(names), self.window.size[0]))
        for row in rows:   # a row of panes side by side, in order, evenly
            mine = [panes[self.layout.panes[name]] for name in row]
            self.assertEqual(len({pane["top_row"] for pane in mine}), 1, names)
            self.assertEqual([pane["left_col"] for pane in mine], sorted(pane["left_col"] for pane in mine))
            widths = [pane["size"]["cols"] for pane in mine]
            self.assertLessEqual(max(widths) - min(widths), 2, names)
        heights = [panes[self.layout.panes[row[0]]]["size"]["rows"] for row in rows]
        self.assertLessEqual(max(heights) - min(heights), 2, names)
        tops = [panes[self.layout.panes[row[0]]]["top_row"] for row in rows]
        self.assertEqual(tops, sorted(tops))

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


def seen_watch(name, lines, **flags):
    """A Watch that has looked once and saw these lines."""
    watch = boat.Watch(name)
    watch.seen = dict({"session": "alive", "report": False, "question": False, "lines": list(lines)}, **flags)
    watch.at = watch.good = time.time()
    return watch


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
        state = state_of("boat-2", "boat-3", tasks=[{"slug": "later", "state": "waiting"}], decisions=[{"state": "open"}, {"state": "answered"}])
        seen = text.bare("\n".join(board.rows(state, 100)))
        for part in ("2 boats running", "limit $5", "next: later", "1 question for you", "Alt+M", "Alt+Q"):
            self.assertIn(part, seen)
        self.assertNotIn("task boat 2", seen)   # a boat with a large pane has its own strip
        small = text.bare("\n".join(board.rows(state, 100, board.KEYS, ["boat-3", "boat-4"], {"boat-3": "switched off"}, {"boat-4": "Update(calc.py)"})))
        self.assertIn("boat-3 task boat 3 · switched off", small)
        self.assertIn("boat-4  · Update(calc.py)", small, "a boat past six: what it does now")
        self.assertIn("0 boats running", text.bare(board.rows(state_of(), 100)[0]))
        state["night"] = {"status": "on"}
        self.assertIn("the night boat is on duty", text.bare(board.rows(state, 100)[0]))

    def test_rows_fit_the_pane(self):
        one = state_of("boat-2")["boats"][0]
        one["task"] = "a-very-long-name-for-a-task-that-does-not-fit"
        lines = ["\x1b[1mword\x1b[0m " * 60, "漢字" * 40, "x" * 300, "◯ general-purpose  Check   1m 4s · ↓ 3.2k tokens"] * 5
        for watch in (seen_watch("boat-2", lines), None, boat.Watch("boat-2")):
            for width, height in ((30, 8), (45, 12), (105, 54)):
                rows = boat.rows("boat-2", one, watch, width, height)
                self.assertEqual(len(rows), height)
                for row in rows:
                    self.assertEqual(sum(map(text.cells, text.bare(row))), width, repr(row))

    def answer(self, client, out, code=0):
        client.return_value.exec.side_effect = None
        client.return_value.exec.return_value = (code, out, "")

    def test_a_look_hides_logins_and_a_lost_answer_keeps_the_picture(self):
        one = state_of("boat-2")["boats"][0]
        watch = boat.Watch("boat-2")
        key = "sk-" + "ant1" * 8
        with mock.patch.object(boat.fb_boat, "Client") as client:
            self.answer(client, "look 0 140x50 report\n\x1b[31mkey " + key + "\x1b[0m\nsecond  \n")
            self.assertTrue(watch.look(one, 1000))
            self.assertEqual(watch.seen["lines"], ["\x1b[31mkey " + "*" * len(key) + "\x1b[0m", "second  "])   # same width, colours stay
            self.assertEqual((watch.seen["session"], watch.seen["report"], watch.seen["question"]), ("alive", True, False))
            before = watch.seen
            client.return_value.exec.side_effect = boat.fb_boat.Unreachable("no line")
            self.assertFalse(watch.look(one, 1005))
            self.assertIs(watch.seen, before)
            self.assertEqual(watch.failed, "Unreachable")
            self.answer(client, "garbage")
            self.assertFalse(watch.look(one, 1020))
            self.assertIs(watch.seen, before)
            self.answer(client, "look none\n")
            self.assertTrue(watch.look(one, 1030))
            self.assertEqual(watch.seen["session"], "none")
        pane = text.bare("\n".join(boat.rows("boat-2", one, seen_watch("boat-2", ["\u25cf hello"]), 80, 6)))
        self.assertIn("\u25cf hello", pane)
        self.assertNotIn("no answer", pane)
        old = seen_watch("boat-2", ["\u25cf hello"])
        old.failed, old.good = "Unreachable", time.time() - 30
        pane = text.bare("\n".join(boat.rows("boat-2", one, old, 100, 6)))
        self.assertIn("\u25cf hello", pane)   # the last picture stays, with a small mark
        self.assertRegex(pane, r"no answer for 3\d s")

    def test_the_window_gets_the_size_of_the_pane_and_the_last_viewer_wins(self):
        self.assertEqual(boat.fit(100, 30), (100, 30))
        self.assertEqual(boat.fit(20, 5), boat.LEAST)
        self.assertEqual(boat.fit(400, 90)[0], 143, "never wide enough for Claude's own diff panel")
        one = state_of("boat-2")["boats"][0]
        first, second, sent = boat.Watch("boat-2"), boat.Watch("boat-2"), []
        exec_ = lambda ident, command, timeout: sent.append(command) or (0, "look 0 1x1\n", "")
        with mock.patch.object(boat.fb_boat, "Client", lambda: mock.Mock(exec=exec_)):
            first.wanted = (100, 30)
            self.assertEqual(first.due(True, 0), 0)
            first.look(one, 1)
            second.wanted = (80, 24)
            second.look(one, 2)
            first.look(one, 3)   # its pane kept its size: it gives the window no size, the other viewer's stays
            first.wanted = (90, 30)
            first.look(one, 4)
        self.assertIn("resize-window -t =boat-2: -x 100 -y 30", sent[0])
        self.assertIn("resize-window -t =boat-2: -x 80 -y 24", sent[1])
        self.assertNotIn("resize-window", sent[2])
        self.assertIn("resize-window -t =boat-2: -x 90 -y 30", sent[3])

    def test_the_look_on_a_real_tmux(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        home = os.path.join(holder.name, "home")
        os.makedirs(os.path.join(home, "firstboat"))
        env = dict(os.environ, TMUX_TMPDIR=holder.name, HOME=home)
        env.pop("TMUX", None)
        run = lambda command: subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True, timeout=30).stdout
        self.addCleanup(run, "tmux kill-session -t =boat-2")   # its own tmux in its own folder (TMUX_TMPDIR)
        run("tmux new-session -d -s boat-2 -x 140 -y 50 \"printf '\\033[48;5;22m green \\033[0m line\\n'; sleep 60\"")
        end = time.time() + 10
        while "green" not in run("tmux capture-pane -p -t =boat-2:") and time.time() < end:   # the line stands in the pane
            time.sleep(0.02)
        seen = boat.parse(run(boat.script("boat-2", (77, 21))))
        self.assertEqual((seen["session"], seen["size"], seen["report"]), ("alive", "77x21", False))
        self.assertIn("\x1b[48;5;22m green ", seen["lines"][0])   # the background stays
        self.assertEqual(len(seen["lines"]), 21)
        self.assertEqual(run("tmux show-options -wv -t =boat-2: window-size").strip(), "manual")
        fb_common.write_text(os.path.join(home, "firstboat", "report.md"), "done\n")
        self.assertTrue(boat.parse(run(boat.script("boat-2")))["report"])
        self.assertEqual(boat.parse(run(boat.script("boat-9")))["session"], "none")

    def test_when_the_view_closes_the_window_gets_its_size_without_a_view(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        env = dict(os.environ, TMUX_TMPDIR=holder.name, HOME=holder.name)
        env.pop("TMUX", None)
        run = lambda command: subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True, timeout=30).stdout.strip()
        self.addCleanup(run, "tmux kill-session -t =boat-2")   # its own tmux in its own folder (TMUX_TMPDIR)
        run("tmux new-session -d -s boat-2 -x 80 -y 24 'sleep 60' \\; set-option -w window-size manual")
        size = lambda: run("tmux display-message -p -t =boat-2: '#{window_width}x#{window_height}'")
        run(boat.back_script("boat-2", (90, 30)))
        self.assertEqual(size(), "80x24", "another viewer gave it this size and is still open: it stays")
        run(boat.back_script("boat-2", (80, 24)))
        self.assertEqual(size(), "%dx%d" % boat.fb_crew.SIZE)
        self.assertEqual(run(boat.back_script("boat-9", (80, 24)) + "; echo fine"), "fine")

    def test_giving_back_waits_for_no_slow_boat(self):
        one = state_of("boat-2")["boats"][0]
        sent, slow = [], boat.Watch("boat-2", client=mock.Mock(exec=lambda ident, command, timeout: time.sleep(30)))
        fast = boat.Watch("boat-3", client=mock.Mock(exec=lambda ident, command, timeout: sent.append(command) or (0, "", "")))
        never = boat.Watch("boat-4", client=mock.Mock(exec=lambda *args: sent.append("never")))
        slow.asked, fast.asked = (80, 24), (100, 30)
        started = time.time()
        boat.give_back([(slow, one), (fast, one), (never, one)], wait=1)
        self.assertLess(time.time() - started, 3)
        self.assertEqual(len(sent), 1)
        self.assertIn("= 100x30 ]", sent[0])   # a viewer that never gave a size gives none back

    def test_looks_are_slower_when_nothing_changes_and_seldom_behind(self):
        watch = seen_watch("boat-2", ["a"])
        watch.at, watch.wanted, watch.asked = 100.0, None, None
        self.assertEqual(watch.due(True, 100), boat.FAST)
        watch.still = 10
        self.assertEqual(watch.due(True, 100), boat.SLOW)
        self.assertEqual(watch.due(False, 100), boat.AWAY)
        watch.wanted = (80, 24)
        self.assertEqual(watch.due(False, 100), 0, "a new size is given at once")

    def test_what_a_boat_says(self):
        one = state_of("boat-2")["boats"][0]
        alive = {"session": "alive", "report": False, "question": False}
        self.assertEqual(boat.says(one, alive, {"state": "working"}, "running"), "")
        self.assertEqual(boat.says(one, dict(alive, report=True), {"state": "working"}, "running"), "finished, the first mate checks it")
        self.assertEqual(boat.says(one, alive, {"state": "reported"}, "running"), "finished, the first mate checks it")
        self.assertEqual(boat.says(one, dict(alive, question=True), {}, "running"), "asks a question")
        self.assertEqual(boat.says(one, None, {"state": "working", "night_merged": True}, "stopped", night=True), "done, switched off by the night boat")
        self.assertEqual(boat.says(one, None, {"state": "working"}, "stopped", night=True), "switched off by the night boat")
        self.assertEqual(boat.says(one, None, {}, "stopped"), "switched off")
        self.assertEqual(boat.says(one, dict(alive, session="dead"), {}, "running"), "Claude has ended")

    def test_a_boat_sent_back_to_work_is_not_finished(self):
        one = state_of("boat-2")["boats"][0]
        footer = ["\u2500" * 60, "\u276f ", "\u2500" * 60]
        working = boat.parse("look 0 140x50 report question\n" + "\n".join(["\u25cf I go on with the fix"] + footer +
                                                                             ["  \x1b[2m\u23f5\u23f5 auto mode on (shift+tab to cycle) \u00b7 esc to interrupt\x1b[0m"]) + "\n")
        resting = boat.parse("look 0 140x50 report\n" + "\n".join(screens.real("narrow_143")) + "\n")
        self.assertEqual((working["busy"], resting["busy"]), (True, False))
        self.assertEqual(boat.says(one, working, {"state": "working"}, "running"), "", "an old report.md: it works again")
        self.assertEqual(boat.says(one, dict(working, report=False), {"state": "question"}, "running"), "")
        self.assertEqual(boat.says(one, resting, {"state": "working"}, "running"), "finished, the first mate checks it")
        said = boat.parse("look 0 1x1\n\u25cf the words esc to interrupt in the talk above\n" + "\n".join(footer) + "\n  \u23f5\u23f5 auto mode on\n")
        self.assertFalse(said["busy"], "only the footer below the input box counts")

    def test_a_narrow_pane_that_cuts_the_footer_still_works(self):
        """boat-6 at 46 columns: '· 1 shell · esc to interr…' said finished while it worked. Every measured screen, with an old report.md."""
        one = state_of("boat-2")["boats"][0]
        for name, does, width, rows in screens.measured():
            seen = boat.parse("look 0 %dx50 report\n" % width + "\n".join(rows) + "\n")
            self.assertEqual(does == fb_common.WORKS, seen["busy"], name)
            self.assertEqual("" if does == fb_common.WORKS else boat.FINISHED, boat.says(one, seen, {"state": "working"}, "running"), name)

    def test_up_to_six_panes_working_boats_first(self):
        names = ["boat-%d" % number for number in range(2, 10)]
        self.assertEqual(board.arrange(names[:6], {}), (names[:6], []))
        self.assertEqual(board.arrange(names, {}), (names[:6], names[6:]))
        said = {"boat-3": boat.FINISHED, "boat-4": "switched off", "boat-5": boat.ASKS}
        self.assertEqual(board.arrange(names[:4], said), (["boat-2", "boat-3", "boat-5"], ["boat-4"]))
        panes, rows = board.arrange(names, said)
        self.assertEqual(panes, ["boat-2", "boat-3", "boat-6", "boat-7", "boat-8", "boat-9"])
        self.assertEqual(rows, ["boat-4", "boat-5"], "places are short: working boats go before finished ones; switched off is a row")
        said["boat-7"] = "switched off"   # a place gets free: the next boat moves up by itself
        self.assertEqual(board.arrange(names, said)[0], ["boat-2", "boat-3", "boat-5", "boat-6", "boat-8", "boat-9"])
        self.assertEqual(board.arrange(names[:3], {"boat-3": boat.FINISHED}), (names[:3], []), "a finished boat keeps its pane")

    def test_the_grid(self):
        self.assertEqual([board.shape(count, 200) for count in range(7)], [[], [1], [2], [3], [2, 2], [3, 2], [3, 3]])
        self.assertEqual(board.shape(3, 120), [2, 1], "three side by side only on a wide window")
        self.assertEqual(board.shape(9, 200), [3, 3])
        self.assertEqual(board.grid(["a", "b", "c", "d", "e"], 200), [["a", "b", "c"], ["d", "e"]])

    def test_live_states_come_from_boat(self):
        state = state_of("boat-2", "boat-3")
        client = mock.Mock()
        client.list.return_value = [{"id": "bx_boat-2", "state": "stopped"}]
        live = board.Live(client)
        self.assertEqual(live.follow(state, 100), {"boat-2": "stopped", "boat-3": "deleted"})
        client.list.side_effect = boat.fb_boat.Unreachable("no line")
        self.assertEqual(live.follow(state, 100 + board.LIVE_EVERY), {"boat-2": "stopped", "boat-3": "deleted"}, "the last answer stays")
        self.assertEqual(client.list.call_count, 2)
        live.follow(state, 101 + board.LIVE_EVERY)
        self.assertEqual(client.list.call_count, 2, "not more often than every LIVE_EVERY seconds")
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        fb_common.write_text(os.path.join(holder.name, "said-boat-3.json"), json.dumps({"session": "alive", "report": True, "question": False, "busy": False,
                                                                                         "id": "bx_boat-3", "task": "task-boat-3", "at": time.time()}))
        self.assertEqual(board.said_of(dict(state, night={"status": "on"}), ["boat-2", "boat-3"], {"boat-2": "stopped", "boat-3": "running"}, holder.name),
                         {"boat-2": "switched off by the night boat", "boat-3": "finished, the first mate checks it"})

    def test_a_new_boat_under_an_old_name_is_not_finished(self):
        """boat-6 was deleted, a new boat-6 started a minute later for another task: the old said-boat-6.json (alive, report) and the
        old look say nothing about it."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        state = state_of("boat-6")
        old = dict(state["boats"][0], id="bx_old", task="task-old", state="deleted")
        state["boats"].insert(0, old)
        said = {"session": "alive", "report": True, "question": False, "busy": False, "id": "bx_old", "task": "task-old", "at": time.time()}
        fb_common.write_text(os.path.join(holder.name, "said-boat-6.json"), json.dumps(said))
        self.assertEqual({"boat-6": ""}, board.said_of(state, ["boat-6"], {"boat-6": "running"}, holder.name))
        self.assertNotIn("finished", text.bare("\n".join(board.rows(state, 120, board.KEYS, ["boat-6"], board.said_of(
            state, ["boat-6"], {"boat-6": "running"}, holder.name), {}))))
        mine = dict(said, id="bx_boat-6", task="task-boat-6")
        fb_common.write_text(os.path.join(holder.name, "said-boat-6.json"), json.dumps(mine))
        self.assertEqual({"boat-6": boat.FINISHED}, board.said_of(state, ["boat-6"], {"boat-6": "running"}, holder.name), "its own file counts")
        fb_common.write_text(os.path.join(holder.name, "said-boat-6.json"), json.dumps(dict(mine, at=time.time() - boat.SAID_FRESH - 1)))
        self.assertEqual({"boat-6": ""}, board.said_of(state, ["boat-6"], {"boat-6": "running"}, holder.name), "an old file says nothing")
        # without a pane: the board's own look, of this boat only
        rowed, look = boat.Rows(), boat.parse("look 0 140x50 report\n" + "\n".join(screens.real("narrow_143")) + "\n")
        rowed.boats = {"boat-6": old}
        rowed.watches["boat-6"] = watch = boat.Watch("boat-6")
        watch.seen, watch.of = look, ("bx_old", "task-old")
        rowed.boats = {"boat-6": state["boats"][1]}
        self.assertEqual({}, rowed.seen())
        self.assertEqual({"boat-6": ""}, board.said_of(state, ["boat-6"], {"boat-6": "running"}, None, rowed.seen()))
        watch.of = ("bx_boat-6", "task-boat-6")
        self.assertEqual({"boat-6": boat.FINISHED}, board.said_of(state, ["boat-6"], {"boat-6": "running"}, None, rowed.seen()))
        # the pane of boat-6 forgets the picture of the old boat
        watch.of = ("bx_old", "task-old")
        watch.follow_boat(state["boats"][1])
        self.assertEqual((None, None), (watch.seen, watch.of_boat(state["boats"][1])))

    def test_strip_names_the_key(self):
        one = state_of("boat-2")["boats"][0]
        self.assertIn("boat-2  Alt+2  task boat 2", text.bare(boat.rows("boat-2", one, None, 80, 5)[0]))
        self.assertNotIn("Alt+", text.bare(boat.rows("boat-12", one, None, 80, 5)[0]))   # no key has two digits
        self.assertIn("works 1 min", text.bare(boat.rows("boat-2", one, None, 80, 5)[0]))
        strip = boat.rows("boat-2", one, None, 120, 5, state=boat.FINISHED)[0]
        self.assertIn("task boat 2 · " + boat.FINISHED, text.bare(strip))
        self.assertIn(text.IRIS + " · " + boat.FINISHED, strip, "in another colour")
        for width in (20, 46, 80):
            self.assertEqual(sum(map(text.cells, text.bare(boat.rows("boat-2", one, None, width, 5, state=boat.FINISHED)[0]))), width)

    def test_agents_and_escapes(self):
        lines = ["● done", "────────", "❯", "  auto mode on (shift+tab to cycle)", "◯ general-purpose  One", "↓ 3 more", ""]
        self.assertEqual(text.agents(lines), 4)
        self.assertNotIn("\x1b]", "".join(text.wrap("a\x1b]0;title\x07b\x1b[2Jc", 10, 1)))

    def test_a_new_size_is_painted_at_once(self):
        sizes, painted = iter([(50, 10), (50, 10), (20, 5)] + [(20, 5)] * 50), []
        with mock.patch.object(text, "size", lambda: next(sizes)), \
                mock.patch.object(text.Painter, "paint", lambda self, rows, height: painted.append(height)):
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
        screens = plain.Screens()

        def follow(state):
            names = [boat_["name"] for boat_ in boat.crew(state)]
            screens.watches = {name: screens.watches.get(name) or seen_watch(name, []) for name in names}
            for boat_ in boat.crew(state):
                screens.watches[boat_["name"]].seen["lines"] = look(boat_)
        screens.follow = follow
        with mock.patch.object(plain, "time", mock.Mock(time=lambda: next(clock))):
            plain.run(terminal, screens)
        return terminal.pictures

    def test_every_picture_fits_exactly(self):
        for count in range(8):
            names = ["boat-%d" % number for number in range(2, 2 + count)]
            lines = {name: seen_watch(name, ["word " * 60, "漢字" * 50, "\x1b[48;5;22m◯ general-purpose  Check"] * 30) for name in names}
            for width, height in ((20, 6), (79, 24), (99, 30), (119, 30), (160, 45), (211, 63), (300, 20)):
                for large in (None, "boat-2"):
                    rows = plain.frame(state_of(*names), names, lines, width, height, large)
                    self.assertEqual(len(rows), height, (count, width, height))
                    self.assertEqual({sum(map(text.cells, text.bare(row))) for row in rows}, {width}, (count, width, height))
        for width, height in ((1, 1), (5, 3), (19, 40)):
            self.assertEqual(len(plain.frame(state_of("boat-2"), ["boat-2"], {}, width, height)), height)

    def test_side_by_side_or_one_at_a_time(self):
        names = ["boat-2", "boat-3", "boat-4"]
        lines = {name: seen_watch(name, ["screen of " + name]) for name in names}
        wide = text.bare("\n".join(plain.frame(state_of(*names), names, lines, 160, 45)))
        self.assertTrue(all("screen of " + name in wide for name in names))
        narrow = text.bare("\n".join(plain.frame(state_of(*names), names, lines, 50, 24)))
        self.assertEqual([name for name in names if "screen of " + name in narrow], ["boat-2"])
        self.assertIn("boat-4", narrow)   # a terminal too small for the grid: the others one row each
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
        self.assertTrue(any("finished or switched off" in picture for picture in pictures))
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
        looked = []

        class Failing(boat.Watch):
            def look(self, boat_, now=None):
                looked.append(boat_["name"])
                self.failed = "ZeroDivisionError"
                return False

        screens = plain.Screens(Failing, live=mock.Mock(follow=lambda state, clock: {}))
        screens.follow(state_of("boat-2"))
        thread = screens.threads["boat-2"]
        end = time.time() + 5
        while not looked and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(looked[:1], ["boat-2"])
        pane = text.bare("\n".join(plain.frame(state_of("boat-2"), ["boat-2"], screens.watches, 80, 20)))
        self.assertIn("no answer yet (ZeroDivisionError), trying again", pane)   # before the first picture; never an empty pane later
        screens.follow(state_of())
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(thread.daemon)

    def test_six_panes_and_a_finished_boat_keeps_its_own(self):
        names = ["boat-%d" % number for number in range(2, 10)]
        watches = {name: seen_watch(name, ["screen of " + name]) for name in names}
        watches["boat-3"].seen["report"] = True
        six = text.bare("\n".join(plain.frame(state_of(*names[:6]), names[:6], watches, 140, 50)))
        self.assertEqual([name for name in names if "screen of " + name in six], names[:6])
        self.assertIn("boat-3  " + boat.FINISHED, six, "the finished boat keeps its pane and its last screen; at 46 columns its state goes first")
        picture = text.bare("\n".join(plain.frame(state_of(*names), names, watches, 140, 50)))
        shown = [name for name in names if "screen of " + name in picture]
        self.assertEqual(shown, ["boat-2", "boat-4", "boat-5", "boat-6", "boat-7", "boat-8"], "eight boats: working boats first")
        self.assertIn("\u25cf boat-3 task boat 3 · " + boat.FINISHED, picture)
        self.assertIn("\u25cf boat-9 task boat 9 · works", picture)   # one row each, below
        self.assertTrue(boat.doing(screens.real("narrow_143")).startswith("I added # note as the last line of calc.py"))
        self.assertEqual(boat.doing(screens.real("panel_dialog_200")), "Importing calc.py from this directory and calling sub and mul")
        self.assertEqual(watches["boat-2"].wanted, (46, 20), "six panes in a window of 140x50: 46 columns each, Claude's least width")
        self.assertNotIn("waits for your check", picture)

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
            self.assertTrue(out.getvalue().endswith("\x1b[?1004l\x1b[?25h\x1b[?1049l"), fault)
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
        import struct
        import termios
        self.put()
        for leave in (b"q", b"\x03", signal.SIGTERM):
            ours, theirs = pty.openpty()
            # a size, as a real terminal has: then the view paints, and the wait below ends when it did (not after its 20 seconds)
            __import__("fcntl").ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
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


class OwnScreen(Folder):
    """A pane paints on its own page: after a change of size no old title row stands in the terminal's scrollback."""

    def test_a_full_paint_clears_the_scrollback(self):
        out = io.StringIO()
        painter = text.Painter(out)
        painter.paint(["title", "a"], 2)
        self.assertIn("\x1b[3J", out.getvalue())
        out.truncate(0)
        out.seek(0)
        painter.paint(["title", "b"], 2)
        self.assertNotIn("\x1b[3J", out.getvalue())   # a small change paints only its row
        painter.paint(["title", "b", "c"], 3)
        self.assertIn("\x1b[3J", out.getvalue())       # a new size paints all, and the old picture is not kept

    def test_the_page_is_left_however_the_pane_ends(self):
        import signal
        for end in (None, KeyboardInterrupt, "SIGTERM"):
            out = io.StringIO()
            with contextlib.suppress(KeyboardInterrupt, SystemExit):
                with text.own_screen(out):
                    if end == "SIGTERM":
                        os.kill(os.getpid(), signal.SIGTERM)
                        time.sleep(1)
                    elif end:
                        raise end()
            self.assertTrue(out.getvalue().startswith("\x1b[?1049h"), end)
            self.assertTrue(out.getvalue().endswith("\x1b[?25h\x1b[?1049l"), end)
        self.assertIs(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)

    @unittest.skipIf(plain.WINDOWS, "needs a pseudo terminal, which Windows' Python does not have")
    def test_a_wezterm_pane_in_a_real_pseudo_terminal(self):
        import pty
        import select
        import signal
        fb_common.write_text(fb_common.state_path(), json.dumps(state_of()))
        for leave in (signal.SIGHUP, signal.SIGINT):
            ours, theirs = pty.openpty()
            child = subprocess.Popen([sys.executable, os.path.join(fb_view.VIEW, "boat.py"), "boat-2"], stdin=theirs, stdout=theirs, stderr=theirs,
                                     start_new_session=True)
            seen, end = b"", time.time() + 20
            while b"finished or switched off" not in seen and time.time() < end:
                if select.select([ours], [], [], 0.2)[0]:
                    seen += os.read(ours, 65536)
            os.write(ours, b"\r")   # Enter: the input line of a boat that is gone does not open, and says why
            while b"boat-2 is switched off, so nothing was sent" not in seen and time.time() < end:
                if select.select([ours], [], [], 0.2)[0]:
                    seen += os.read(ours, 65536)
            self.assertIn(b"boat-2 is switched off, so nothing was sent", seen)
            child.send_signal(leave)
            self.assertEqual(child.wait(20), 0, leave)
            while select.select([ours], [], [], 0.2)[0]:
                seen += os.read(ours, 65536)
            self.assertTrue(seen.startswith(b"\x1b[?1049h"), seen[:40])
            self.assertTrue(seen.endswith(b"\x1b[?1049l"), (leave, seen[-40:]))
            self.assertLess(seen.index(b"\x1b[?2004h"), seen.rindex(b"\x1b[?2004l"), "pastes are marked while the pane runs, and no longer after")
            os.close(ours)
            os.close(theirs)


class Writing(Folder):
    """The input line in the Python view, on the board and in a WezTerm pane. The sending is a stand-in here; test_fb_crew.py
    FromThePane sends through the fake boat."""

    put = Plain.put

    def setUp(self):
        super().setUp()
        import threading
        self.sent, self.gate, self.failing = [], threading.Event(), ""
        self.gate.set()

    def send(self, name, value):
        self.gate.wait(10)
        if self.failing:
            raise fb_common.FirstboatError(fb_common.UNREACHABLE, self.failing, told=False)
        self.sent.append((name, value))
        return {"told": True}

    def until_sent(self, count):
        end = time.time() + 10
        while len(self.sent) < count and not self.failing and time.time() < end:
            time.sleep(0.01)
        time.sleep(0.05)
        return ""

    def run_talking(self, terminal):
        looks = iter(range(100000))
        clock = iter(range(int(time.time()), int(time.time()) + 100000))
        screens = plain.Screens()

        def follow(state):
            names = [boat_["name"] for boat_ in boat.crew(state)]
            screens.watches = {name: screens.watches.get(name) or seen_watch(name, []) for name in names}
            for name in names:
                screens.watches[name].seen["lines"] = ["screen of %s, look %d" % (name, next(looks))]
        screens.follow = follow
        with mock.patch.object(plain, "time", mock.Mock(time=lambda: next(clock))):
            plain.run(terminal, screens, send=self.send)
        return terminal.pictures

    def test_the_python_view(self):
        self.put("boat-2", "boat-3")
        self.gate.clear()
        pictures = self.run_talking(FakeTerminal(
            "", "\r", "2", "\r", "Hallo ", "\x1b[200~Welt\nzwei\x1b[201~", "", "", "\r", "", "", self.gate.set, lambda: self.until_sent(1), "", "",
            "\r", "Fehler", "", lambda: setattr(self, "failing", "the message was not seen on the screen of boat-2 after Enter"), "\r",
            lambda: time.sleep(0.3), "", "", "\x1b", "", "q", size=(120, 30)))
        self.assertIn("show one boat first (2 shows boat-2 large), then Enter", pictures[2])
        typing = [picture for picture in pictures if "› Hallo Welt↵zwei" in picture]
        self.assertGreater(len(typing), 2)
        self.assertGreater(len({re.search(r"look \d+", picture).group() for picture in typing}), 1, "the picture goes on while somebody types")
        self.assertTrue(all(line_of(picture, "› ").startswith("› ") for picture in typing), "the line is the pane's last row")
        self.assertTrue(any("sending to boat-2" in picture for picture in pictures))
        self.assertTrue(any("arrived on boat-2 at" in picture for picture in pictures))
        self.assertEqual(self.sent, [("boat-2", "Hallo Welt\nzwei")])
        failed = [picture for picture in pictures if "not arrived on boat-2: the message was not seen" in picture]
        self.assertTrue(failed and "› Fehler" in failed[-1], "a text that did not arrive stays in the line")
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn("› Fehler", pictures[-1], "Esc leaves")

    def test_the_line_refuses_at_once(self):
        self.put("boat-2", night={"status": "on", "since": "now", "date": "today"})
        pictures = self.run_talking(FakeTerminal("", "\r", "", "a", "", "q", size=(120, 30)))
        self.assertNotIn("the night boat is on duty: nothing", pictures[0])
        self.assertTrue(any(picture.count("the night boat is on duty: nothing goes to a boat") == 2 for picture in pictures), "Enter, then A")
        self.assertFalse(any(" › " in picture for picture in pictures), "no line opened")
        self.put("boat-2")
        pictures = self.run_talking(FakeTerminal("", "\r", "/clear", "\r", "", "\x1b", "q", size=(120, 30)))
        self.assertTrue(any("a command of Claude Code, not a message" in picture for picture in pictures))
        self.assertEqual(self.sent, [])

    def board_turns(self, talk, *chunks, width=110, height=9):
        keys, painter, out, typed = inputline.Keys(), text.Painter(io.StringIO()), [], list(chunks)

        def read(wait):
            return typed.pop(0) if typed else ""
        with mock.patch.object(text, "size", lambda: (width, height)):
            while typed:
                board.show(lambda w, h: ["the board" + " and more" * 30], 0, painter, read, keys, talk)
                if talk.mode == "sending":
                    talk.thread.join(10)
                    board.show(lambda w, h: ["the board" + " and more" * 30], 0, painter, read, keys, talk)
                out.append("\n".join(text.bare(row) for row in painter.last))
                self.assertTrue(all(len(text.bare(row)) <= width for row in painter.last), "no row is wider than the pane")
        return out

    def test_the_board_writes_to_all_working_boats_after_one_question(self):
        state = state_of("boat-2", "boat-3", "boat-4", "boat-5")
        state["boats"][3]["state"] = "stopped"
        current = {"state": state, "names": ["boat-2", "boat-3", "boat-4"], "said": {"boat-4": boat.FINISHED}}
        talk = board.talk_to_all(current, self.send)
        seen = self.board_turns(talk, "A", "Alle: bitte committen", "\r", "n", "\r", "y", "")
        self.assertIn("to all working boats: boat-2, boat-3 · Enter sends", seen[0])
        self.assertIn("› Alle: bitte committen", seen[1])
        self.assertIn("send this to boat-2, boat-3? Enter or y sends", seen[2])
        self.assertIn("to all working boats", seen[3], "n goes back to the text")
        self.assertEqual(self.sent, [("boat-2", "Alle: bitte committen"), ("boat-3", "Alle: bitte committen")])
        self.assertIn("arrived on boat-2, boat-3 at", seen[-1])
        self.assertTrue(all(picture.startswith("the board") for picture in seen), "the board stays above the line")
        current["state"] = state_of("boat-2", night={"status": "on", "since": "now", "date": "today"})
        self.assertIn("the night boat is on duty", self.board_turns(talk, "a")[0])

    def test_a_wezterm_pane_that_cannot_be_written_to_says_why(self):
        follower = types.SimpleNamespace(state=state_of("boat-2"))
        follower.state["boats"][0]["state"] = "stopped"
        talk = boat.talk_to("boat-2", follower, self.send)
        talk.start()
        self.assertFalse(talk.open)
        self.assertIn("boat-2 is switched off", text.bare(talk.rows(80)[0]))
        follower.state["boats"][0]["state"] = "running"
        talk.start()
        self.assertTrue(talk.open)


def line_of(picture, start):
    """The row of the picture that holds `start`, from there on."""
    found = [row for row in picture.split("\n") if start in row]
    return found[-1][found[-1].index(start):] if found else ""


class Captured(unittest.TestCase):
    """The real screens of the fault: Claude's diff panel on a 200-column boat, and the same work at 143 columns."""

    def test_the_screens_show_the_fault_and_nothing_private(self):
        for name in ("panel_dialog_200", "panel_done_200", "panel_no_border_200", "narrow_143"):
            rows = screens.real(name)
            self.assertEqual(len(rows), 50, name)
            whole = "\n".join(rows)
            for private in ("/tmp/", "scratchpad", "claude-1000", "file://", "/home/"):
                self.assertNotIn(private, whole, name)
            border = sum([char for _, char in text.grid(row)][110:111] == ["\u2502"] for row in rows)
            self.assertEqual(border >= 40, name.endswith("_200") and "no_border" not in name, (name, border))
        self.assertIn("1 file changed", text.bare(screens.real("panel_no_border_200")[1])[110:])
        self.assertFalse([row for row in screens.real("narrow_143") if len(text.bare(row)) > 143])


def cells_of(row):
    return "".join(char for _, char in text.grid(row))


class Copied(unittest.TestCase):
    """A pane is Claude's screen as tmux shows it: cell by cell, with colours and background, nothing joined or wrapped."""

    def test_the_picture_of_the_fault_is_copied_cell_by_cell(self):
        for name in ("panel_done_200", "panel_dialog_200", "panel_no_border_200", "narrow_143"):
            source = screens.real(name)
            for width, height in ((200, 50), (143, 50), (90, 30), (60, 20)):
                shown = text.copy(source, width, height)
                self.assertEqual(len(shown), height)
                for row, before in zip(shown, source[-height:]):
                    self.assertEqual(sum(map(text.cells, text.bare(row))), width, (name, width))
                    # each row is the start of one row of Claude's: the right column never stands between the sentences of the left
                    self.assertEqual(cells_of(row).rstrip(), cells_of(before)[:width].rstrip(), (name, width))
        done = text.copy(screens.real("panel_done_200"), 200, 50)
        self.assertTrue(any("\x1b[48;5;22m" in row for row in done), "the green of the diff stays where Claude drew it")
        self.assertEqual(sum(cells_of(row).startswith("\u25cf I added sub(a, b)") for row in done), 1)
        self.assertTrue(all(re.search(r"\x1b\[0m *$", row) for row in done), "no colour runs past a row")

    def test_a_small_pane_shows_the_lower_rows_and_the_left_side(self):
        source = ["row %d " % number + "x" * 100 for number in range(30)]
        shown = text.copy(source, 40, 10)
        self.assertEqual([cells_of(row) for row in shown], [source[number][:40] for number in range(20, 30)])
        self.assertEqual(text.bare(text.copy(["漢字漢字"], 5, 1)[0]), "漢字 ")   # half a wide character is a space
        self.assertEqual(text.copy([], 4, 2), ["    ", "    "])

    def test_a_table_and_a_diff_stay_as_they_are(self):
        for source in (screens.table_screen(), screens.diff_screen()):
            self.assertEqual([text.bare(row).rstrip() for row in text.copy(source, 80, len(source))], [row.rstrip() for row in source])

    def test_logins_are_masked_with_the_same_width(self):
        key = "sk-" + "ant1" * 8
        rows = text.masked(["\x1b[32mexport KEY=" + key + "\x1b[0m done", "漢字 password: hunter2hunter2"], boat.fb_common.mask)
        self.assertEqual(rows[0], "\x1b[32mexport KEY=" + "*" * len(key) + "\x1b[0m done")
        self.assertNotIn("hunter2", rows[1])
        self.assertEqual([sum(map(text.cells, text.bare(row))) for row in rows], [len("export KEY=") + len(key) + 5, 4 + 1 + len("password: hunter2hunter2")])

    def test_only_changed_rows_are_painted_and_the_cursor_stays_hidden(self):
        out = io.StringIO()
        painter = text.Painter(out)
        self.assertEqual(painter.paint(["a", "b", "c"], 3), 3)
        self.assertIn("\x1b[?25l", out.getvalue())
        out.truncate(0)
        out.seek(0)
        self.assertEqual(painter.paint(["a", "B", "c"], 3), 1)
        self.assertIn("\x1b[2;1HB", out.getvalue())
        self.assertNotIn("\x1b[1;1H", out.getvalue())
        self.assertEqual(painter.paint(["a", "B", "c"], 3), 0)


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
