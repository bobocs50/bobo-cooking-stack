"""The live view with Python alone, in any normal terminal: the boats side by side, the board below. For whoever has no
WezTerm. Keys: 2 shows boat-2 large, 3 boat-3 and so on, 0 all boats, q leaves. Enter opens the input line of the boat shown
large (or of the only one shown), A the one for all working boats (line.py); while a line is open every key is the line's.

The panes and the board are those of boat.py and board.py; here they are put together into one picture. Each boat is
looked at in its own thread, so a slow one holds up neither the keys nor the others.
"""

import contextlib
import os
import signal
import sys
import threading
import time

import board
import boat as boats
import fb_common
import fb_crew
import line
import text

KEYS = " 2 boat-2 and so on   0 all boats   q leave   Enter writes to the boat shown large   A to all working boats"
NARROW, LOW = 30, 6   # a pane smaller than this is not readable: then fewer panes, the others one row each
WINDOWS = os.name == "nt"


# ---------------------------------------------------------------- the picture

def fits(rows, width, height):
    """Is every pane of this grid large enough to read: at least NARROW columns (the least size of Claude's window, cut a
    little) and LOW rows?"""
    return all((width - len(row) + 1) // len(row) >= NARROW for row in rows) and (not rows or (height - len(rows) + 1) // len(rows) >= LOW)


def cell(name, boat, watch, width, height, state="", talk=None):
    """One boat's pane, exactly that large; the boat's window gets its size. Its input line, when open, at its bottom."""
    if watch is not None:
        watch.wanted = boats.fit(width, height - 1)
    bottom = talk.rows(width)[-max(0, height - 2):] if talk and height > 2 else []
    rows = boats.rows(name, boat, watch, width, height - len(bottom), key="key %s", state=state)[:height - len(bottom)] + bottom
    return rows + [" " * width] * (height - len(rows))


def said(state, names, watches, live):
    """name -> what a quiet boat says, '' while it works."""
    tasks = {task["slug"]: task for task in state["tasks"]}
    byname = {boat["name"]: boat for boat in state["boats"]}
    return {name: boats.says(byname.get(name), getattr(watches.get(name), "seen", None), tasks.get((byname.get(name) or {}).get("task")),
                             live.get(name), board.night_on(state)) for name in names}


def frame(state, names, watches, width, height, large=None, live=None, talks=None, board_talk=None, note=""):
    """The whole picture, exactly `height` rows of `width` cells. watches: boat -> its Watch. large: the boat shown alone with its key.
    Up to six boats in an even grid (board.grid); a switched-off boat and every boat past six is one row on the board.
    talks: boat -> its input line; board_talk: the line for all working boats, above the keys; note: a hint above the keys."""
    talks = talks or {}
    if width < 20 or height < 6:
        return [text.wrap("too small", max(width, 3), 1)[0]] + [""] * (height - 1)
    running = {boat["name"]: boat for boat in boats.crew(state)}
    words = said(state, names, watches, live or {})
    panes, small = board.arrange(names, words)
    doing = {name: boats.doing(watches[name].seen["lines"]) for name in small if getattr(watches.get(name), "seen", None)}

    def board_rows(small):
        foot = [text.wrap(row, width, 1)[0] for row in board.rows(state, width, KEYS, small, words, doing)]
        extra = (board_talk.rows(width) if board_talk else []) + (text.wrap(text.GOLD + " " + note, width, 1) if note else [])
        foot = foot[:-1] + extra + foot[-1:]
        most = max(1 + len(extra), height // 2)
        return foot[:most - 1 - len(extra)] + foot[-1 - len(extra):] if len(foot) > most else foot   # the line and the keys stay

    foot = board_rows(small)
    while len(panes) > 1 and not fits(board.grid(panes, width), width, height - len(foot) - 1):   # a small terminal: fewer panes
        panes = panes[:-1]
        small = [name for name in names if name not in panes]
        doing = {name: boats.doing(watches[name].seen["lines"]) for name in small if getattr(watches.get(name), "seen", None)}
        foot = board_rows(small)
    room = height - len(foot) - 1

    def pane(name, wide, high):
        return cell(name, running.get(name), watches.get(name), wide, high, words.get(name, ""), talks.get(name))

    if not names:
        body = text.wrap(text.DIM + " No boat runs. A new one shows up here by itself.", width, 2)[:room]
        body += [" " * width] * (room - len(body))
    elif not panes:
        body = [" " * width] * room
    elif large in panes or len(panes) == 1:
        body = pane(large if large in panes else panes[0], width, room)
    else:
        rows = board.grid(panes, width)
        highs = [(room - len(rows) + 1) // len(rows)] * len(rows)
        highs[-1] = room - (len(rows) - 1) - sum(highs[:-1])
        body = []
        for at, (row, high) in enumerate(zip(rows, highs)):
            wides = [(width - len(row) + 1) // len(row)] * len(row)
            wides[-1] = width - (len(row) - 1) - sum(wides[:-1])
            parts = [pane(name, wide, high) for name, wide in zip(row, wides)]
            line = text.RESET + text.DIM + "│" + text.RESET
            body += [line.join(cells) for cells in zip(*parts)]
            if at < len(rows) - 1:
                body.append(text.DIM + "─" * width)
    return body + [text.DIM + "─" * width] + foot


class Screens:
    """The latest picture of every boat, each looked at by its own thread: one look at a time per boat. Another thread asks
    Boat itself about the boats' states."""

    def __init__(self, watch=boats.Watch, live=None):
        self.make, self.wanted, self.watches, self.threads, self.front = watch, {}, {}, {}, True
        self.live, self.states = live or board.Live(), {}

    def follow(self, state):
        self.wanted = {boat["name"]: boat for boat in boats.crew(state)}
        self.state = state
        for name in self.wanted:
            if name not in self.threads or not self.threads[name].is_alive():
                self.watches.setdefault(name, self.make(name))
                self.threads[name] = threading.Thread(target=self.watch, args=(name,), daemon=True)   # daemon: leaving waits for no boat
                self.threads[name].start()
        if "live" not in self.threads or not self.threads["live"].is_alive():
            self.threads["live"] = threading.Thread(target=self.ask, daemon=True)
            self.threads["live"].start()

    def ask(self):
        while True:
            with contextlib.suppress(Exception):   # in a thread nobody would see it; the last answer stays
                self.states = dict(self.live.follow(self.state, time.time()))
            time.sleep(1)

    def watch(self, name):
        while True:
            boat = self.wanted.get(name)
            if boat is None:
                self.watches.pop(name, None)
                return
            watch = self.watches[name]
            watch.follow_boat(boat)   # a new boat under this name: the old one's picture goes
            if watch.due(self.front, time.time()) <= 0:
                watch.look(boat)
            time.sleep(0.1)


# ---------------------------------------------------------------- the terminal

class Terminal:
    """The terminal this runs in: its own page while the view is open, and everything as it was afterwards, however it ends."""

    def __init__(self):
        self.undo, self.front = [], True

    def __enter__(self):
        try:
            (self.windows if WINDOWS else self.posix)()
            self.undo.append(lambda: self.write(text.RESET + "\x1b[?2004l\x1b[?1004l\x1b[?25h\x1b[?1049l"))
            # 1004: the terminal says when its window comes to the front or goes; 2004: it marks a paste (the input line)
            self.write("\x1b[?1049h\x1b[2J\x1b[?25l\x1b[?1004h\x1b[?2004h")
            self.title("firstboat")
        except BaseException:
            self.__exit__()
            raise
        return self

    def title(self, name):
        """The window says firstboat, not python.exe; the old title comes back afterwards (xterm's title stack, and the console's own call)."""
        self.write("\x1b[22;2t\x1b]2;%s\x07" % name)
        self.undo.append(lambda: self.write("\x1b[23;2t"))
        if WINDOWS:
            import ctypes
            kernel = ctypes.WinDLL("kernel32")
            old = ctypes.create_unicode_buffer(1024)
            if kernel.GetConsoleTitleW(old, 1024):
                self.undo.append(lambda: kernel.SetConsoleTitleW(old.value))
            kernel.SetConsoleTitleW(name)

    def __exit__(self, *_):
        while self.undo:
            with contextlib.suppress(Exception):   # one step that fails must not keep the others from running
                self.undo.pop()()

    @staticmethod
    def write(codes):
        sys.stdout.write(codes)
        sys.stdout.flush()

    def windows(self):
        """Let the console understand colours and positions."""
        import ctypes
        from ctypes import wintypes
        kernel, mode = ctypes.WinDLL("kernel32"), wintypes.DWORD()
        kernel.GetStdHandle.restype = wintypes.HANDLE
        out = wintypes.HANDLE(kernel.GetStdHandle(wintypes.DWORD(-11 & 0xFFFFFFFF)))
        if not kernel.GetConsoleMode(out, ctypes.byref(mode)) or not kernel.SetConsoleMode(out, mode.value | 5):
            raise fb_common.FirstboatError(fb_common.REFUSED, "this console cannot show the view; use Windows Terminal or a newer Windows")
        self.undo.append(lambda: kernel.SetConsoleMode(out, mode.value))
        old = signal.signal(signal.SIGBREAK, signal.default_int_handler)   # Ctrl+Break leaves like Ctrl-C
        self.undo.append(lambda: signal.signal(signal.SIGBREAK, old))

    def posix(self):
        """Keys arrive at once and unseen; a closed terminal or a kill ends the view like q does."""
        import termios
        import tty
        keyboard = sys.stdin.fileno()
        before = termios.tcgetattr(keyboard)
        self.undo.append(lambda: termios.tcsetattr(keyboard, termios.TCSADRAIN, before))
        tty.setcbreak(keyboard)

        def leave(*_):
            raise SystemExit(0)

        for name, act in (("SIGTERM", leave), ("SIGHUP", leave), ("SIGTSTP", signal.SIG_IGN)):
            number = getattr(signal, name)
            self.undo.append(lambda number=number, old=signal.signal(number, act): signal.signal(number, old))

    def size(self):
        try:
            columns, rows = os.get_terminal_size(sys.stdout.fileno())
        except (OSError, ValueError):
            columns, rows = 100, 30
        return columns - 1, rows   # the last column stays free: some terminals break the line there

    def draw(self, rows, height):
        self.painter = getattr(self, "painter", None) or text.Painter()
        self.painter.paint(rows, height)

    def keys(self, wait):
        """What was typed within `wait` seconds, as text with its escape codes (line.Keys reads them); "\\x03" when the
        terminal is gone."""
        self.reader = getattr(self, "reader", None) or line.Keyboard()
        return self.reader.read(wait)


# ---------------------------------------------------------------- the loop

def run(terminal, screens, send=None):
    """Until q or Ctrl-C: follow the boats and the keys, and paint only what changed."""
    names, state, shown, large, painted, again, fault = board.Names(), None, [], None, None, 0, ""
    keys, talks, current, note, noted = line.Keys(), {}, {}, "", 0.0
    all_talk = board.talk_to_all(current, send)

    def pane_talk(name):
        if name not in talks:
            def refuse(_, value):
                return fb_crew.owner_refusal(name, value, state or fb_common.load())
            talks[name] = line.Talk(lambda: [] if refuse(name, "x") else [name], send or fb_crew.from_owner, refuse,
                                    why_not=lambda: refuse(name, "x"))
        return talks[name]

    def talking():
        return list(talks.values()) + [all_talk]

    def panes_now():
        words = said(state, shown, screens.watches, screens.states) if state else {}
        return board.arrange(shown, words)[0]

    while True:
        if time.time() >= again:
            again = time.time() + 1
            try:
                state, fault = fb_common.load(), ""
                screens.follow(state)
                shown = names.now(state, time.time())
            except (fb_common.FirstboatError, OSError) as error:
                fault = "could not read (%s), trying again" % fb_common.scrub(str(error))
        large = large if large in shown else None
        width, height = terminal.size()
        if state is not None:
            current.update(state=state, names=shown, said=said(state, shown, screens.watches, screens.states))
        rows = [""] * height if state is None else frame(state, shown, screens.watches, width, height, large, screens.states, talks, all_talk, note)
        if fault:
            rows[0] = text.wrap(text.ROSE + " " + fault, max(width, 3), 1)[0]
        if (rows, width, height) != painted:
            painted = (rows, width, height)
            terminal.draw(rows, height)
        for event in keys.feed(terminal.keys(0.2 if not any(talk.open or talk.mode == "sending" for talk in talking()) else 0.05)):
            if event[0] == "quit":
                return
            if event[0] in ("front", "behind"):
                terminal.front = event[0] == "front"
                continue
            open_talk = next((talk for talk in talking() if talk.open), None)
            if open_talk:
                open_talk.key(event)
            elif event[0] == "enter":
                one = large if large in panes_now() else (panes_now()[0] if len(panes_now()) == 1 else None)
                note = "" if one else "show one boat first (2 shows boat-2 large), then Enter; A writes to all working boats"
                if one:
                    pane_talk(one).start()
                noted = time.time()
            elif event[0] == "text":
                for key in event[1]:
                    if key in "qQ":
                        return
                    if key in "aA":
                        all_talk.start()
                        break   # what follows in the same piece is not typed into the line
                    elif key == "0":
                        large = None
                    elif "boat-" + key in shown:
                        large = "boat-" + key
        screens.front = getattr(terminal, "front", True)
        for talk in talking():
            talk.tick()
        if note and time.time() - noted > line.SHOWN:
            note = ""


def main():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise fb_common.FirstboatError(fb_common.BAD_INPUT, "--here shows the view in the terminal it is typed into, and this is none")
    screens = Screens()
    try:
        with contextlib.suppress(KeyboardInterrupt), Terminal() as terminal:
            run(terminal, screens)
    finally:   # the boats' windows get the size without a view again
        boats.give_back([(watch, screens.wanted.get(name)) for name, watch in list(screens.watches.items())])
