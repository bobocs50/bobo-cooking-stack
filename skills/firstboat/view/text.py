"""Terminal text for the view: Claude's screen copied cell by cell, wrapping for the board and the strips, and the drawing."""

import contextlib
import re
import shutil
import signal
import sys
import time
import unicodedata

SGR = re.compile(r"\x1b\[[0-9;:]*m")
TOKEN = re.compile(r"\x1b\[[0-9;:]*m|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b.|[^\x1b]", re.S)
RESET, BOLD, PLAIN = "\x1b[0m", "\x1b[1m", "\x1b[39m"


def rgb(colour):
    return "\x1b[38;2;%sm" % colour


BOATS = ["156;207;216", "196;167;231", "246;193;119", "234;154;151", "62;143;176", "235;111;146"]   # rose-pine-moon
TEAL, IRIS, GOLD, ROSE, DIM = rgb(BOATS[0]), rgb(BOATS[1]), rgb(BOATS[2]), rgb(BOATS[5]), rgb("144;140;170")
STRIP = "\x1b[48;2;41;38;64m"


def colour(name):
    """Each boat keeps its own colour."""
    return rgb(BOATS[(int(name.split("-")[1]) - 2) % len(BOATS)])


def bare(line):
    return SGR.sub("", line)


def cells(char):
    return 0 if unicodedata.combining(char) else 2 if unicodedata.east_asian_width(char) in "WF" else 1


ITEM = re.compile(r"^ *(?:(?:[-*•●◯]|\d+[.)]) +)?")


def hanging(line):
    """How far a row that carries on is indented: under the text of its list item, two cells otherwise."""
    return len(ITEM.match(bare(line)).group()) or 2


def wrap(line, width, most):
    """Rows of exactly `width` cells with their colours, broken between words; every other control code is dropped. At most `most` rows.
    No word stands alone on the last row: a paragraph that would end so is wrapped a little narrower."""
    rows = fold(line, width, most)
    for narrower in range(1, 13):
        last = bare(rows[-1]).strip()
        if len(rows) < 2 or len(rows) == most or " " in last or not last or len(last) > 12 or width - narrower < width // 2:
            break
        better = fold(line, width - narrower, most)
        if len(better) == len(rows) and " " in bare(better[-1]).strip():
            rows = [row + " " * narrower for row in better]
            break
    return rows


def fold(line, width, most):
    rows, row, used, style, gap = [], "", 0, "", None
    hang = min(hanging(line), max(0, width // 3))
    for token in TOKEN.findall(line):
        if SGR.fullmatch(token):
            style = "" if token in (RESET, "\x1b[m") else style + token
            row += token
            continue
        if token[0] == "\x1b" or ord(token[0]) < 32 or 127 <= ord(token[0]) < 160:
            continue
        size = cells(token)
        if used + size > width:
            last = len(rows) + 1 == most
            if gap and gap[1] > width // 2 and not last:
                rest, left = row[gap[0]:], used - gap[1]
                rows.append(row[:gap[0]] + RESET + " " * (width - gap[1]))
                row, used = gap[2] + " " * hang + rest, left + hang
            else:
                rows.append(row + RESET + " " * (width - used))
                row, used = style + " " * hang, hang
            gap = None
            if last:
                return rows
            if token == " " and used == hang:
                continue
        row += token
        used += size
        if token == " ":
            gap = (len(row), used, style)
    return rows + [row + RESET + " " * (width - used)]


def agents(lines):
    """How many agents Claude lists on its screen, with those under "more"."""
    total = 0
    for line in lines:
        seen = bare(line).strip()
        more = re.match(r"↓ (\d+) more", seen)
        total += int(more.group(1)) if more else seen.startswith("◯ ")
    return total


# ---------------------------------------------------------------- Claude's screen, cell by cell

def grid(line):
    """[(colour codes before it, character)] for every cell of a row; the second cell of a wide character has the character ""."""
    out, codes = [], ""
    for token in TOKEN.findall(line):
        if SGR.fullmatch(token):
            codes += token
        elif token[0] != "\x1b" and ord(token[0]) >= 32 and not 127 <= ord(token[0]) < 160:
            out.append((codes, token))
            out += [("", "")] * (cells(token) - 1)
            codes = ""
    return out + ([(codes, "")] if codes else [])   # the colour codes after the last character


def masked(lines, hide):
    """The rows with every login that hide(text) finds turned into stars, cell for cell; colours and columns stay."""
    rows = [grid(line) for line in lines]
    seen = "\n".join("".join(char or "\x00" for _, char in row) for row in rows)
    hidden = hide(seen).split("\n")
    if [len(row) for row in hidden] != [len(row) for row in rows]:   # not the same width: then every cell that changed is a star
        return ["".join(codes + ("*" if char.strip() else char) for codes, char in row) for row in rows]
    return ["".join(codes + (new if char else "") for (codes, char), new in zip(row, line)) for row, line in zip(rows, hidden)]


def copy(lines, width, height):
    """Claude's screen for a pane of this size, exactly as tmux shows it: colours and background stay, nothing is wrapped.
    A pane that is too small shows the lower rows and the left columns. Always `height` rows of `width` cells."""
    lines = list(lines)[-height:] if height > 0 else []
    rows = []
    for line in lines:
        out, used = "", 0
        for codes, char in grid(line):
            if used >= width:
                break
            if char == "":
                out += codes
                continue
            size = cells(char)
            out += codes + (char if used + size <= width else " ")
            used += size if used + size <= width else 1
        rows.append(out + RESET + " " * (width - used))
    return [" " * width] * (height - len(rows)) + rows


def size():
    columns, rows = shutil.get_terminal_size((100, 30))
    return columns - 1, rows


def show(rows, seconds, painter=None):
    """Keep rows(width, height) on the pane for so long; a pane that gets another size is painted anew at once."""
    painter = painter or Painter()
    end, painted = time.time() + seconds, None
    while True:
        now = size()
        if now != painted:
            painted = now
            painter.paint(rows(*now), now[1])
        if time.time() >= end:
            return
        time.sleep(0.1)


class Painter:
    """Paints a picture over the last one: only the rows that changed are written, the cursor stays hidden."""

    def __init__(self, out=None):
        self.out, self.last = out, []

    def paint(self, rows, height):
        rows = list(rows[:height]) + [""] * (height - len(rows[:height]))
        changed = [at for at, row in enumerate(rows) if at >= len(self.last) or self.last[at] != row]
        codes = "".join("\x1b[%d;1H%s%s\x1b[K" % (at + 1, row, RESET) for at, row in enumerate(rows) if at in changed)
        if len(self.last) != height:
            codes = "\x1b[H\x1b[2J\x1b[3J" + "".join("\x1b[%d;1H%s%s\x1b[K" % (at + 1, row, RESET) for at, row in enumerate(rows))
        self.last = rows
        out = self.out or sys.stdout
        out.write("\x1b[?25l" + codes)
        out.flush()
        return len(changed)

    def forget(self):
        self.last = []


@contextlib.contextmanager
def own_screen(out=None):
    """A pane's own page (the alternate screen): nothing it paints goes into the terminal's scrollback, and the page goes when
    the pane ends, however it ends (a closed pane or a kill ends it like Ctrl-C)."""
    out = out or sys.stdout
    before = {name: signal.getsignal(getattr(signal, name)) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)}

    def leave(*_):
        raise SystemExit(0)

    for name in before:
        signal.signal(getattr(signal, name), leave)
    out.write("\x1b[?1049h\x1b[H\x1b[2J\x1b[?25l")
    out.flush()
    try:
        yield
    finally:
        out.write(RESET + "\x1b[?25h\x1b[?1049l")
        out.flush()
        for name, old in before.items():
            signal.signal(getattr(signal, name), old)


def draw(rows, height):
    """Paint a whole picture over the last one."""
    Painter().paint(rows, height)
