"""The bottom pane of the live view: what runs, what is next, what waits for the user. It also keeps the window
right: every running boat has one pane, evenly laid out, and a finished boat's pane goes. A opens the input line for all
boats that work now (line.py), which names them and asks once before it sends.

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
import fb_crew
import line as inputline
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


KEYS = (" Enter in a boat's pane writes to it   A here: to all working boats   Alt+2 boat-2 and so on   Alt+0 board"
        "   Alt+Enter large and back   Alt+M window size   Alt+Q close")


GRID = 6   # at most so many panes; more boats are one row each on the board


def shape(count, width):
    """How many panes stand in each row of the grid: 1, 2 side by side, 3 side by side on a wide window (else 2 above 1),
    2x2, then two rows of three."""
    three = [3] if (width - 2) // 3 >= boats.LEAST[0] else [2, 1]
    return {0: [], 1: [1], 2: [2], 3: three, 4: [2, 2], 5: [3, 2]}.get(count, [3, 3])


def grid(names, width):
    """The names row by row as shape() lays them out."""
    out, at = [], 0
    for size in shape(len(names), width):
        out.append(names[at:at + size])
        at += size
    return out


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

    def follow(self, names, board=BOARD_PERCENT):
        """Make the window show these boats in its grid, the board taking `board` percent of the height. True when something changed."""
        there = {pane["pane_id"]: pane for pane in self.wezterm.panes()}
        width = there[self.board]["size"]["cols"]   # the board lies below all panes, as wide as the window
        self.panes = {name: pane for name, pane in self.panes.items() if pane in there}
        tab = [pane for pane in there.values() if pane["tab_id"] == there[self.board]["tab_id"]]
        zoomed = any(pane["is_zoomed"] for pane in tab)
        if self.shown and self.shown[0] == (names, board) and set(self.panes) == set(names) and (zoomed or self.shown[1] == places(tab)):
            return False   # WezTerm shares out a new size unevenly: after the large view the places can be a cell off
        active = next((pane["pane_id"] for pane in tab if pane["is_active"]), None)
        self.shown = None   # until the new layout stands, the next round tries again
        for name in [name for name in self.panes if name not in names]:
            self.wezterm.call("kill-pane", "--pane-id", self.panes[name])
            del self.panes[name]
        if len(tab) > 1:
            self.wezterm.call("move-pane-to-new-tab", "--pane-id", self.board)
        self.build(grid(names, width), board)
        if names:
            focus = active if active in self.panes.values() else self.panes[names[0]]
            self.wezterm.call("activate-pane", "--pane-id", focus)
        mine = [self.board] + list(self.panes.values())
        self.shown = ((list(names), board), places([pane for pane in self.wezterm.panes() if pane["pane_id"] in mine]))
        if names and zoomed and focus == active:
            self.wezterm.call("zoom-pane", "--zoom", "--pane-id", focus)
        return True

    def build(self, rows, board=BOARD_PERCENT):
        """First the left pane of each row, downwards, then each row to the right."""
        for at, row in enumerate(rows):
            if at == 0:
                self.place(row[0], self.board, "--top", 100 - board)
            else:
                self.place(row[0], self.panes[rows[at - 1][0]], "--bottom", share(len(rows) - at + 1))
        for row in rows:
            for at in range(1, len(row)):
                self.place(row[at], self.panes[row[at - 1]], "--right", share(len(row) - at + 1))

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


LIVE_EVERY = 20   # seconds between two questions to Boat about the boats' states


class Live:
    """What Boat itself says about the boats: the laptop's list is old while the night boat is on duty."""

    def __init__(self, client=None):
        self.client, self.states, self.at = client, {}, 0.0

    def follow(self, state, clock):
        """name -> running|stopped|..., asked at most every LIVE_EVERY seconds; a failed question keeps the last answer."""
        if not any(boat.get("id") and boat["state"] == "running" for boat in state["boats"]):
            return {}   # nothing to ask about
        if clock - self.at >= LIVE_EVERY:
            self.at = clock
            try:
                found = {live["id"]: live["state"] for live in (self.client or fb_boat.Client()).list()}
                self.states = {boat["name"]: found.get(boat["id"], "deleted") for boat in state["boats"] if boat.get("id")}
            except (fb_common.FirstboatError, OSError):
                pass
        return self.states


def night_on(state):
    return (state.get("night") or {}).get("status") == "on"


def off(said):
    return "switched off" in said


def arrange(names, said):
    """(the boats in the grid, the boats with one row on the board). Every boat that still runs has a pane, up to GRID: working
    boats first, then the finished, asking or ended ones; a free place goes to the next working boat by itself. A boat that is
    switched off, and every boat past GRID, has a row. said: name -> what the boat says ('' while it works)."""
    running = [name for name in names if not off(said.get(name, ""))]
    first = sorted(running, key=lambda name: (bool(said.get(name)), int(name.split("-")[1])))[:GRID]
    panes = [name for name in names if name in first]   # in the order of their numbers
    return panes, [name for name in names if name not in panes]


def line(name, boat, said, width, doing=""):
    """One row of a boat without a pane: the boat, its task, and what it does now."""
    look = text.DIM if off(said) else boats.TONE.get(said, "")
    now = said or doing or "works"
    row = " %s● %s%s %s %s· %s%s" % (text.colour(name), name, text.RESET, ((boat or {}).get("task") or "").replace("-", " "),
                                   look, now, text.RESET + text.DIM + "   " + boats.works(boat or {}))
    return text.wrap(row, width, 1)[0]


def rows(state, width, keys=KEYS, small=(), said=None, doing=None):
    running = boats.crew(state)
    said = said or {}
    waiting = [task["slug"] for task in state["tasks"] if task.get("state") == "waiting"]
    asks = sum(decision.get("state") == "open" for decision in state["decisions"])
    money = fb_boat.spend(state)
    out = [" %s⛵ %d boat%s running%s   %s%s   $%.2f spent today, limit $%.0f%s" % (
        text.BOLD, len(running), "" if len(running) == 1 else "s", text.RESET, text.DIM, time.strftime("%H:%M:%S"), money["spent"], money["limit"],
        "   the night boat is on duty" if night_on(state) else "")]
    byname = {boat["name"]: boat for boat in running}
    byname.update({boat["name"]: boat for boat in state["boats"] if boat["name"] in small and boat["name"] not in byname})
    out += [line(name, byname.get(name), said.get(name, ""), width, (doing or {}).get(name, "")) for name in small]
    out += text.wrap(text.DIM + " next: " + (", ".join(waiting) or "nothing"), width, 2)
    if asks:
        out += text.wrap(text.BOLD + text.GOLD + " %d question%s for you" % (asks, "" if asks == 1 else "s"), width, 1)
    return out + [text.DIM + keys]


def said_of(state, names, live, folder=None, looked=None, now=None):
    """name -> what each boat says, from what Boat says and what was seen on its screen: its pane writes that into said-<name>.json,
    a boat without a pane has its own looks (looked: name -> the look of Rows). A file counts only for the boat with that id and task,
    and only while it is fresh: a deleted boat's file never speaks for a new boat with its name."""
    out, now = {}, now or time.time()
    tasks = {task["slug"]: task for task in state["tasks"]}
    byname = {boat["name"]: boat for boat in state["boats"]}
    for name in names:
        boat = byname.get(name)
        seen = (looked or {}).get(name)
        if folder and seen is None:
            try:
                seen = json.loads(fb_common.read_text(os.path.join(folder, "said-%s.json" % name)))
                if not boat or (seen.get("id"), seen.get("task")) != (boat.get("id"), boat.get("task")) or not now - seen["at"] <= boats.SAID_FRESH:
                    seen = None
            except (OSError, ValueError, AttributeError, KeyError, TypeError):
                seen = None
        out[name] = boats.says(boat, seen, tasks.get((boat or {}).get("task")), live.get(name), night_on(state))
    return out


def tell_keys(layout):
    """boats.lua reads here which pane a key such as Alt+2 goes to. A pane keeps its number wherever it is moved."""
    lines = ["%s %d" % item for item in dict(layout.panes, board=layout.board).items()]
    fb_common.write_text(os.environ["FIRSTBOAT_PANES"], "\n".join(lines) + "\n")


def note(fault):
    with open(os.path.join(fb_common.folder("view"), "board.log"), "a", encoding="utf-8") as log:
        log.write("%s %s\n" % (fb_common.stamp(), fault))


def working(state, names, said):
    """The boats that work now: running, and neither finished, asking, ended nor switched off."""
    running = {boat["name"] for boat in boats.crew(state)}
    return [name for name in names if name in running and not said.get(name)]


def talk_to_all(current, send=None):
    """The board's input line: one text for every boat that works now, asked once before it goes. current: the last round's
    {"state", "names", "said"}."""
    def targets():
        if not current.get("state") or night_on(current["state"]):
            return []
        return working(current["state"], current["names"], current["said"])

    def why_not():
        if current.get("state") and night_on(current["state"]):
            return "the night boat is on duty: nothing goes to a boat from the view until the work is taken back (/ahoy)"
        return "no boat works now: there is nobody to write to"

    def refuse(name, value):
        return fb_crew.owner_refusal(name, value, current.get("state") or fb_common.load())
    return inputline.Talk(targets, send or fb_crew.from_owner, refuse, all_boats=True, why_not=why_not)


def show(rows, seconds, painter, read, keys, talk):
    """Keep rows(width, height) on the pane for so long, the board's input line at its bottom, and take the keys meanwhile."""
    end = time.time() + seconds
    while True:
        for event in keys.feed(read(0.05)):
            if event[0] == "quit":
                raise KeyboardInterrupt
            if not talk.key(event) and event[0] == "text" and "a" in event[1].lower():
                talk.start()
        talk.tick()
        width, height = text.size()
        bottom = talk.rows(width)
        above = [text.wrap(row, width, 1)[0] for row in rows(width, height)[:max(0, height - len(bottom))]]
        painter.paint(above + [""] * (height - len(bottom) - len(above)) + bottom, height)
        if time.time() >= end:
            return


def main(read=None):
    layout = Layout(WezTerm(), int(os.environ["WEZTERM_PANE"]), lambda name: [sys.executable, "-X", "utf8", os.path.join(HERE, "boat.py"), name])
    names, live, before, rowed = Names(), Live(), "", boats.Rows()
    folder = fb_common.folder("view")
    painter, keys, current = text.Painter(), inputline.Keys(), {}
    talk = talk_to_all(current)
    time.sleep(1.5)   # the window has its full size only after a moment
    while True:
        fault = ""
        try:
            state = fb_common.load()
            shown = names.now(state, time.time())
            states = live.follow(state, time.time())
            fb_common.write_text(os.path.join(folder, "live.json"), json.dumps({"boats": states, "night": night_on(state)}) + "\n")
            said = said_of(state, shown, states, folder, rowed.seen())
            current.update(state=state, names=shown, said=said)
            panes, small = arrange(shown, said)
            if layout.follow(panes, min(50, BOARD_PERCENT + 3 * len(small))):
                tell_keys(layout)
            rowed.follow(state, [name for name in small if not off(said.get(name, ""))])   # what a boat without a pane does now
            show(lambda width, height: rows(state, width, KEYS, small, said, rowed.doing()), boats.EVERY, painter, read, keys, talk)
        except KeyboardInterrupt:
            raise
        except Exception as error:   # only the board can say what went wrong with the window: it must not end
            fault = fb_common.scrub("%s: %s" % (type(error).__name__, error))
            if fault != before:
                note(fault)
            words = text.ROSE + " trying again: " + fault
            show(lambda width, height: text.wrap(words, width, 4), boats.EVERY, painter, read, keys, talk)
        before = fault


if __name__ == "__main__":
    fb_common.utf8_output()
    try:
        with text.own_screen(), inputline.Keyboard() as keyboard:
            main(keyboard.read)
    except KeyboardInterrupt:
        pass
