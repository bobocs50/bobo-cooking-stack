"""The live view with Python alone, in any normal terminal: the boats side by side, the board below. For whoever has no
WezTerm. Keys: 2 shows boat-2 large, 3 boat-3 and so on, 0 all boats, q leaves. It only reads.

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
import text

KEYS = " 2 boat-2 and so on   0 all boats   q leave"
NARROW, LOW = 50, 8   # a pane smaller than this is not readable: then one boat at a time
WINDOWS = os.name == "nt"


# ---------------------------------------------------------------- the picture

def grid(count, width, height):
    """How many columns give each of `count` boats a readable pane; 0 when none does. The layout of the WezTerm window comes first."""
    if count < 2:
        return count
    usual = len(board.columns(list(range(count))))
    for columns in [usual] + [other for other in range(2, count + 1) if other != usual]:
        if (width - columns + 1) // columns >= NARROW and height // -(-count // columns) >= LOW:
            return columns
    return 0


def cell(name, boat, lines, width, height):
    """One boat's pane, exactly that large."""
    rows = [text.wrap(row, width, 1)[0] for row in boats.rows(name, boat, lines, width, height, key="key %s")[:height]]
    return rows + [" " * width] * (height - len(rows))


def frame(state, names, lines, width, height, large=None):
    """The whole picture, exactly `height` rows of `width` cells. lines: boat -> its screen."""
    if width < 20 or height < 6:
        return [text.wrap("too small", max(width, 3), 1)[0]] + [""] * (height - 1)
    running = {boat["name"]: boat for boat in boats.crew(state)}
    foot = [text.wrap(row, width, 1)[0] for row in board.rows(state, width, KEYS)]
    most = max(1, height // 3)
    foot = foot[:most - 1] + foot[-1:] if len(foot) > most else foot   # the keys stay, whatever has to go
    room = height - len(foot) - 1

    def pane(name, wide, high):
        return cell(name, running.get(name), lines.get(name, [text.DIM + " looking"]), wide, high)

    count = grid(len(names), width, room)
    if not names:
        body = text.wrap(text.DIM + " No boat runs. A new one shows up here by itself.", width, 2)[:room]
        body += [" " * width] * (room - len(body))
    elif large in names or count < 2:
        body = pane(large if large in names else names[0], width, room)
    else:
        parts = []
        for at, column in enumerate(board.columns(names, count)):
            wide = (width - count + 1) // count
            wide = width - (wide + 1) * (count - 1) if at == count - 1 else wide
            highs = [room // len(column)] * len(column)
            highs[-1] += room - sum(highs)
            parts.append([row for name, high in zip(column, highs) for row in pane(name, wide, high)])
        line = text.RESET + text.DIM + "│" + text.RESET
        body = [line.join(row) for row in zip(*parts)]
    return body + [text.DIM + "─" * width] + foot


class Screens:
    """The latest screen of every boat, each looked at by its own thread."""

    def __init__(self, look=boats.screen):
        self.look, self.wanted, self.lines, self.threads = look, {}, {}, {}

    def follow(self, state):
        self.wanted = {boat["name"]: boat for boat in boats.crew(state)}
        for name in self.wanted:
            if name not in self.threads or not self.threads[name].is_alive():
                self.threads[name] = threading.Thread(target=self.watch, args=(name,), daemon=True)   # daemon: leaving waits for no boat
                self.threads[name].start()

    def watch(self, name):
        while True:
            boat = self.wanted.get(name)
            if boat is None:
                self.lines.pop(name, None)
                return
            try:
                self.lines[name] = self.look(boat)
            except Exception as error:   # in a thread nobody would see it
                self.lines[name] = ["no answer just now (%s)" % type(error).__name__]
            time.sleep(boats.EVERY)


# ---------------------------------------------------------------- the terminal

class Terminal:
    """The terminal this runs in: its own page while the view is open, and everything as it was afterwards, however it ends."""

    def __init__(self):
        self.undo = []

    def __enter__(self):
        try:
            (self.windows if WINDOWS else self.posix)()
            self.undo.append(lambda: self.write(text.RESET + "\x1b[?25h\x1b[?1049l"))
            self.write("\x1b[?1049h\x1b[2J\x1b[?25l")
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
        text.draw(rows, height)

    def keys(self, wait):
        """What was typed within `wait` seconds, as a string. Arrows and other long codes are left out."""
        if WINDOWS:
            import msvcrt
            end, typed = time.time() + wait, ""
            while True:
                while msvcrt.kbhit():
                    key = msvcrt.getwch()
                    if key in "\x00\xe0":
                        msvcrt.getwch()   # the second half of an arrow or a function key
                    else:
                        typed += key
                if typed or time.time() >= end:
                    return typed
                time.sleep(0.03)
        import select
        if not select.select([sys.stdin], [], [], wait)[0]:
            return ""
        data = os.read(sys.stdin.fileno(), 64)
        return "q" if not data else "" if data[:1] == b"\x1b" else data.decode("utf-8", "replace")   # no data: the terminal is gone


# ---------------------------------------------------------------- the loop

def run(terminal, screens):
    """Until q or Ctrl-C: follow the boats and the keys, and paint only what changed."""
    names, state, shown, large, painted, again, fault = board.Names(), None, [], None, None, 0, ""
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
        rows = [""] * height if state is None else frame(state, shown, screens.lines, width, height, large)
        if fault:
            rows[0] = text.wrap(text.ROSE + " " + fault, max(width, 3), 1)[0]
        if (rows, width, height) != painted:
            painted = (rows, width, height)
            terminal.draw(rows, height)
        for key in terminal.keys(0.2):
            if key in "qQ\x03":
                return
            if key == "0":
                large = None
            elif "boat-" + key in shown:
                large = "boat-" + key


def main():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise fb_common.FirstboatError(fb_common.BAD_INPUT, "--here shows the view in the terminal it is typed into, and this is none")
    with contextlib.suppress(KeyboardInterrupt), Terminal() as terminal:
        run(terminal, Screens())
