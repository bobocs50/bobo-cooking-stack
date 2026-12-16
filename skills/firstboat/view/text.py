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


BOATS = ["156;207;216", "208;184;240", "246;193;119", "234;154;151", "110;190;225", "255;175;200"]   # rose-pine-moon
BACKGROUND, FOREGROUND, GREY = (20, 18, 30), (224, 222, 244), (172, 168, 200)   # 14:1 and 8:1 on the background; boats.lua has the same two
TEAL, IRIS, GOLD, ROSE, DIM = rgb(BOATS[0]), rgb("208;184;240"), rgb(BOATS[2]), rgb("255;175;200"), rgb("%d;%d;%d" % GREY)
STRIP = "\x1b[48;2;36;33;56m"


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


def body(lines):
    """Claude's screen without its input box, its footer hints and empty lines."""
    keep = []
    for line in lines:
        seen = bare(line).strip()
        if (not seen or set(seen) <= set("─━▁▔ ") or seen in ("❯", "● main") or seen.startswith(("⎿  Tip:", "──────"))
                or any(hint in seen for hint in ("shift+tab to cycle", "auto mode on", "tmux focus-events"))):
            continue
        diff = re.match(r" +\d+ [-+ ]", bare(line))   # a diff keeps its columns
        keep.append((line if diff else re.sub(r"(?<=\S) {4,}", "   ", line)).replace("general-purpose  ", ""))
    return keep


def agents(lines):
    """How many agents Claude lists on its screen, with those under "more"."""
    total = 0
    for line in lines:
        seen = bare(line).strip()
        more = re.match(r"↓ (\d+) more", seen)
        total += int(more.group(1)) if more else seen.startswith("◯ ")
    return total


def joined(lines, edge=0):
    """Claude breaks a paragraph at its own text column (`edge`: the panel's column, else the longest row); put the rows back together,
    so that the paragraph is wrapped once for this pane. Only a row that Claude broke is joined: the word that follows it would not
    have fitted. Lists keep their indent, code, tables, diffs and commands stay."""
    edge = edge or max([len(bare(line).rstrip()) for line in lines if not set(bare(line)) & set("│┌├└╭╰─")] + [0])
    out, indent = [], None
    for line in lines:
        seen = bare(line)
        word = seen.strip().split(" ")[0]
        if out and indent is not None and len(seen) - len(seen.lstrip()) == indent and word and not LISTY.match(seen.lstrip()):
            before = bare(out[-1]).rstrip()
            if len(before) + 1 + len(word) > edge and len(before) >= edge - 24:
                out[-1] = out[-1].rstrip() + " " + re.sub(r"^((?:\x1b\[[0-9;:]*m)*) +", r"\1", line)
                continue
        out.append(line)
        item = seen.lstrip()
        code = item.startswith(("$", "⎿", "◯", "↓", "✻", "✽", "✢", "✶", "·", "*", "›", "┌", "├", "└", "│", "╭", "╰")) or seen.startswith("    ") and not ITEM.match(seen).group().strip()
        indent = None if code or not item else len(ITEM.match(seen).group())
    return out


LISTY = re.compile(r"[-*•●◯✻›⎿├└│┌╭╰]|\d+[.)] |[+-]\d|\d+ ")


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


def bars(line):
    """The cell columns of every vertical bar (U+2502) in a row."""
    found, used = [], 0
    for token in TOKEN.findall(line):
        if token[0] == "\x1b" or ord(token[0]) < 32:
            continue
        if token == "│":
            found.append(used)
        used += cells(token)
    return found


def cut(line, column):
    """The row up to a cell column, with its colours, without trailing spaces."""
    out, used = "", 0
    for token in TOKEN.findall(line):
        if token[0] != "\x1b" and ord(token[0]) >= 32:
            if used + cells(token) > column:
                break
            used += cells(token)
        out += token
    return re.sub(r"(?: |\x1b\[[0-9;:]*m)*$", lambda gap: "".join(SGR.findall(gap.group())), out.rstrip()) + RESET


def apart(lines):
    """Cut off the side panel Claude draws on a wide screen: one bar in one column in nearly all the rows of a block (a gap of two rows
    is allowed, and a block may cover only part of the screen). Rows with several bars are a table or a box and stay as they are.
    Returns the rows and the column where the text ends (0: no panel)."""
    where = [bars(line) for line in lines]
    column = 0
    for candidate in sorted({found[0] for found in where if len(found) == 1 and found[0] >= 30}):
        rows = [at for at, found in enumerate(where) if found == [candidate]]
        blocks, block = [], [rows[0]]
        for at in rows[1:]:
            if at - block[-1] <= 3:
                block.append(at)
            else:
                blocks.append(block)
                block = [at]
        blocks.append(block)
        lines = list(lines)
        for block in blocks:
            if len(block) >= 4 and sum(1 for at in block if bare(lines[at])[:candidate].strip()) * 2 >= len(block):
                for at in range(block[0], block[-1] + 1):
                    if where[at] == [candidate]:
                        lines[at] = cut(lines[at], candidate)
                column = candidate - 2   # a gutter of one cell, then the bar
    return lines, column


def claude(lines, width):
    """The rows of one Claude screen for a pane of this width."""
    rows = []
    lines, edge = apart(lines)
    for line in joined(body(lines), edge):
        if "@general" in line:
            line = line.replace("general-purpose", "an agent").replace("(ctrl+o to expand)", "")
        else:
            line = re.sub(r"general-purpose((?:\x1b\[[0-9;:]*m)*) +", r"\1", line)
        line = tint(line)
        rows += wrap(line, width, 1 if re.match(r"◯|↓ \d+ more", bare(line).strip()) else 9)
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
