"""The bottom pane of the live view: what runs, what is next, what waits for the user. It also keeps the window
right: every running boat has one pane, evenly laid out, and a finished boat's pane goes.

After each change the panes are moved, as they are, into a new tab in the right order (WezTerm cannot even out
panes it has). What fails stands on the board and in board.log of the view's folder, and is tried again.
"""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import boat as boats
import fb_boat
import fb_common
import text

HERE = os.path.dirname(os.path.abspath(__file__))
BOARD_PERCENT = 14
GRACE = 15   # seconds a boat may be missing before its pane goes: a resume is no end


class WezTerm:
    """The window this runs in, through WezTerm's own command line."""

    def __init__(self):
        self.program = os.environ["FIRSTBOAT_WEZTERM"]

    def call(self, *args):
        done = subprocess.run([self.program, "cli", "--no-auto-start"] + [str(arg) for arg in args], stdin=subprocess.DEVNULL,
                              capture_output=True, encoding="utf-8", errors="replace", timeout=20)
        if done.returncode != 0:
            raise RuntimeError("wezterm cli %s: %s" % (args[0], " ".join(done.stderr.split())[-300:]))
        return done.stdout.strip()

    def panes(self):
        return json.loads(self.call("list", "--format", "json"))


KEYS = " Alt+2 boat-2 and so on   Alt+0 board   Alt+Enter large and back   Alt+M window size   Alt+Q close"


def columns(names, count=None):
    """The names by column, filled row by row: unless told, one column for one boat, two up to four boats, then three."""
    count = count or (1 if len(names) < 2 else 2 if len(names) < 5 else 3)
    return [names[start::count] for start in range(count)] if names else []


def share(parts):
    """Percent that the rest gets when the first of `parts` equal pieces is cut off."""
    return round(100 * (parts - 1) / parts)


def places(panes):
    """Where each pane lies and how large it is, in cells."""
    return {pane["pane_id"]: (pane["left_col"], pane["top_row"], pane["size"]["cols"], pane["size"]["rows"]) for pane in panes}


class Layout:
    def __init__(self, wezterm, board, program):
        self.wezterm, self.board, self.program = wezterm, board, program   # program(name): the command of that boat's pane
        self.panes = {}     # boat -> pane id
        self.shown = None   # (names, places) of the last layout that worked

    def follow(self, names):
        """Make the window show these boats. True when something changed."""
        there = {pane["pane_id"]: pane for pane in self.wezterm.panes()}
        self.panes = {name: pane for name, pane in self.panes.items() if pane in there}
        tab = [pane for pane in there.values() if pane["tab_id"] == there[self.board]["tab_id"]]
        zoomed = any(pane["is_zoomed"] for pane in tab)
        if self.shown and self.shown[0] == names and set(self.panes) == set(names) and (zoomed or self.shown[1] == places(tab)):
            return False   # WezTerm shares out a new size unevenly: after the large view the places can be a cell off
        active = next((pane["pane_id"] for pane in tab if pane["is_active"]), None)
        self.shown = None   # until the new layout stands, the next round tries again
        for name in [name for name in self.panes if name not in names]:
            self.wezterm.call("kill-pane", "--pane-id", self.panes[name])
            del self.panes[name]
        if len(tab) > 1:
            self.wezterm.call("move-pane-to-new-tab", "--pane-id", self.board)
        self.build(columns(names))
        if names:
            focus = active if active in self.panes.values() else self.panes[names[0]]
            self.wezterm.call("activate-pane", "--pane-id", focus)
        mine = [self.board] + list(self.panes.values())
        self.shown = (list(names), places([pane for pane in self.wezterm.panes() if pane["pane_id"] in mine]))
        if names and zoomed and focus == active:
            self.wezterm.call("zoom-pane", "--zoom", "--pane-id", focus)
        return True

    def build(self, parts):
        """First the top of each column, then each column downwards."""
        for at, column in enumerate(parts):
            if at == 0:
                self.place(column[0], self.board, "--top", 100 - BOARD_PERCENT)
            else:
                self.place(column[0], self.panes[parts[at - 1][0]], "--right", share(len(parts) - at + 1))
        for column in parts:
            for at in range(1, len(column)):
                self.place(column[at], self.panes[column[at - 1]], "--bottom", share(len(column) - at + 1))

    def place(self, name, beside, side, percent):
        """Put the boat's pane there: the one it has, or a new one."""
        what = ["--move-pane-id", self.panes[name]] if name in self.panes else ["--"] + self.program(name)
        self.panes[name] = int(self.wezterm.call("split-pane", "--pane-id", beside, side, "--percent", percent, *what))


class Names:
    """The boats to show: those that run, and for GRACE seconds those that just ran."""

    def __init__(self):
        self.seen = {}

    def now(self, state, clock):
        self.seen.update((boat["name"], clock) for boat in boats.crew(state))
        self.seen = {name: at for name, at in self.seen.items() if clock - at <= GRACE}
        return sorted(self.seen, key=lambda name: int(name.split("-")[1]))


def rows(state, width, keys=KEYS):
    running = boats.crew(state)
    waiting = [task["slug"] for task in state["tasks"] if task.get("state") == "waiting"]
    asks = sum(decision.get("state") == "open" for decision in state["decisions"])
    money = fb_boat.spend(state)
    out = [" %s⛵ %d boat%s running%s   %s%s   $%.2f spent today, limit $%.0f" % (
        text.BOLD, len(running), "" if len(running) == 1 else "s", text.RESET, text.DIM, time.strftime("%H:%M:%S"), money["spent"], money["limit"])]
    if running:
        chips = ["%s● %s%s %s %s%s%s" % (text.colour(boat["name"]), boat["name"], text.RESET, boat.get("task") or "", text.DIM, boats.left(boat), text.RESET)
                 for boat in running]
        out += text.wrap(" " + "  ".join(chips), width, 3)
    out += text.wrap(text.DIM + " next: " + (", ".join(waiting) or "nothing"), width, 2)
    if asks:
        out += text.wrap(text.BOLD + text.GOLD + " %d question%s for you" % (asks, "" if asks == 1 else "s"), width, 1)
    return out + [text.DIM + keys]


def tell_keys(layout):
    """boats.lua reads here which pane a key such as Alt+2 goes to. A pane keeps its number wherever it is moved."""
    lines = ["%s %d" % item for item in dict(layout.panes, board=layout.board).items()]
    fb_common.write_text(os.environ["FIRSTBOAT_PANES"], "\n".join(lines) + "\n")


def note(fault):
    with open(os.path.join(fb_common.folder("view"), "board.log"), "a", encoding="utf-8") as log:
        log.write("%s %s\n" % (fb_common.stamp(), fault))


def main():
    layout = Layout(WezTerm(), int(os.environ["WEZTERM_PANE"]), lambda name: [sys.executable, "-X", "utf8", os.path.join(HERE, "boat.py"), name])
    names, before = Names(), ""
    time.sleep(1.5)   # the window has its full size only after a moment
    while True:
        fault = ""
        try:
            state = fb_common.load()
            if layout.follow(names.now(state, time.time())):
                tell_keys(layout)
            text.show(lambda width, height: rows(state, width), boats.EVERY)
        except Exception as error:   # only the board can say what went wrong with the window: it must not end
            fault = fb_common.scrub("%s: %s" % (type(error).__name__, error))
            if fault != before:
                note(fault)
            line = text.ROSE + " trying again: " + fault
            text.show(lambda width, height: text.wrap(line, width, 4), boats.EVERY)
        before = fault


if __name__ == "__main__":
    fb_common.utf8_output()
    try:
        main()
    except KeyboardInterrupt:
        pass
