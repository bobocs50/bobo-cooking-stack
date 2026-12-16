"""Terminal text for the panes: wrapping that keeps Claude's colours, its frame left out, accents, and the drawing."""

import re
import shutil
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


def wrap(line, width, most):
    """Rows of exactly `width` cells with their colours, broken between words; every other control code is dropped. At most `most` rows."""
    rows, row, used, style, gap = [], "", 0, "", None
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
                row, used = gap[2] + "  " + rest, left + 2
            else:
                rows.append(row + RESET + " " * (width - used))
                row, used = style + "  ", 2
            gap = None
            if last:
                return rows
            if token == " " and used == 2:
                continue
        row += token
        used += size
        if token == " ":
            gap = (len(row), used, style)
    return rows + [row + RESET + " " * (width - used)]


def body(lines):
    """Claude's screen without its input box, its footer hints and empty lines."""
    keep = []
    for line in lines:
        seen = bare(line).strip()
        if (not seen or set(seen) <= set("─━▁▔ ") or seen in ("❯", "● main") or seen.startswith(("⎿  Tip:", "──────"))
                or any(hint in seen for hint in ("shift+tab to cycle", "auto mode on", "tmux focus-events"))):
            continue
        keep.append(re.sub(r"(?<=\S) {4,}", "   ", line).replace("general-purpose  ", ""))
    return keep


def agents(lines):
    """How many agents Claude lists on its screen, with those under "more"."""
    total = 0
    for line in lines:
        seen = bare(line).strip()
        more = re.match(r"↓ (\d+) more", seen)
        total += int(more.group(1)) if more else seen.startswith("◯ ")
    return total


def joined(lines):
    """Claude breaks a sentence at the boat's own wide screen; put it together again before it is wrapped for this pane."""
    out = []
    for line in lines:
        before = bare(out[-1]).rstrip() if out else ""
        if len(before) > 120 and re.match(r"  [^\s\-\d●◯✻›⎿├└]", bare(line)) and not before.strip().startswith(("⎿", "$", "◯")):
            out[-1] = out[-1].rstrip() + " " + re.sub(r"^((?:\x1b\[[0-9;:]*m)*) +", r"\1", line)
        else:
            out.append(line)
    return out


def tint(line):
    """Accents as an editor colours code: names teal, times and amounts gold, waiting violet, faults rose."""
    seen = bare(line).strip()
    if seen[:1] and seen[0] in "✻✽✢✶*·∗":
        return IRIS + bare(line)
    if seen.startswith(("›", "⎿", "Ran ", "Read ", "Running ", "Listed ")):
        return DIM + bare(line)
    if seen.startswith("◯"):
        return re.sub(r"(\d[\dhms .]*s) · (↓ [\d.]+k? tok\w*)", GOLD + r"\1" + DIM + r" · \2", TEAL + bare(line))
    if "\x1b[38" in line.split("●")[-1]:
        return line
    line = re.sub(r'("[^"\x1b]{3,80}")', TEAL + r"\1" + PLAIN, line)
    line = re.sub(r"(?<![\w;\[.$])(\$?\d+(?:[.,]\d+)?(?:m \d+s| ?(?:min|s|m|%))?)(?![\w;\[])", GOLD + r"\1" + PLAIN, line)
    return re.sub(r"\b(fail(?:s|ed|ure|ures)?|red|wrong|lost|refuted|worst|fault|faults)\b", ROSE + r"\1" + PLAIN, line)


def claude(lines, width):
    """The rows of one Claude screen for a pane of this width."""
    rows = []
    for line in joined(body(lines)):
        if "@general" in line:
            line = line.replace("general-purpose", "an agent").replace("(ctrl+o to expand)", "")
        else:
            line = re.sub(r"general-purpose((?:\x1b\[[0-9;:]*m)*) +", r"\1", line)
        line = tint(line)
        rows += wrap(line, width, 1 if re.match(r"◯|↓ \d+ more", bare(line).strip()) else 6)
    return rows


def size():
    columns, rows = shutil.get_terminal_size((100, 30))
    return columns - 1, rows


def show(rows, seconds):
    """Keep rows(width, height) on the pane for so long; a pane that gets another size is painted anew at once."""
    end, painted = time.time() + seconds, None
    while True:
        now = size()
        if now != painted:
            painted = now
            draw(rows(*now), now[1])
        if time.time() >= end:
            return
        time.sleep(0.1)


def draw(rows, height):
    """Paint over the last picture, so that nothing flickers."""
    sys.stdout.write("\x1b[?25l\x1b[H" + "\n".join(row + RESET + "\x1b[K" for row in rows[:height]) + "\x1b[J")
    sys.stdout.flush()
