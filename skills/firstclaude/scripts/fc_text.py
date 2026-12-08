#!/usr/bin/env python3
"""fc_text.py - read and write a .firstclaude/ text file so that every line a change does not touch stays byte for byte.

The table writers (fc_config.py, fc_decisions.py, fc_crew.py, fc_init.py) read a
file as a list of lines, change some of them, and write the list back. This
module keeps the promise their docstrings make:

  - a file is split on "\\n" only: a form feed, U+2028, a lone "\\r" or any other
    separator stays inside its line;
  - each line keeps its own ending, "\\r\\n" or "\\n", so a file with mixed endings
    keeps them; a missing final newline stays missing; trailing blank lines stay;
  - a UTF-8 byte order mark at the start is read as none and written back;
  - a line the writer added gets the file's usual ending (CRLF when most lines
    end in CRLF, else LF); a line it replaced keeps the ending of the line it
    replaced.

  doc = fc_text.read(path)            # FileNotFoundError, OSError, UnicodeDecodeError pass through
  lines = list(doc.lines)             # the lines without their endings
  ... change lines ...
  fc_text.write(path, doc, lines)     # temp file beside it, then one rename

Which old line a new line is matched with comes from difflib's longest common
subsequence over the line texts: an equal line keeps its ending, a replaced block
keeps the old endings line by line.

Python 3, standard library only.
"""

import difflib
import os


BOM = "\ufeff"


class Doc(object):
    def __init__(self, lines, ends, bom=False):
        self.lines = lines
        self.ends = ends
        self.bom = bom

    def default_end(self):
        crlf = sum(1 for end in self.ends if end == "\r\n")
        lf = sum(1 for end in self.ends if end == "\n")
        return "\r\n" if crlf > lf else "\n"

    def render(self, new_lines):
        """The text of new_lines, each with the ending it should have."""
        new_lines = list(new_lines)
        default = self.default_end()
        ends = [default] * len(new_lines)
        matcher = difflib.SequenceMatcher(None, self.lines, new_lines, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            for offset in range(j2 - j1):
                if tag in ("equal", "replace") and i1 + offset < i2:
                    ends[j1 + offset] = self.ends[i1 + offset]
                else:
                    ends[j1 + offset] = default
        for index in range(len(new_lines) - 1):
            if ends[index] == "":
                ends[index] = default
        if new_lines:
            if self.ends and self.ends[-1] == "":
                ends[-1] = ""
            elif ends[-1] == "":
                ends[-1] = default
        return (BOM if self.bom else "") + "".join(line + end for line, end in zip(new_lines, ends))


def parse(text):
    """A Doc from the decoded text of a file. A leading byte order mark is kept aside, not read as text."""
    lines = []
    ends = []
    bom = text.startswith(BOM)
    if bom:
        text = text[len(BOM):]
    if text == "":
        return Doc(lines, ends, bom)
    pieces = text.split("\n")
    for index, piece in enumerate(pieces):
        last = index == len(pieces) - 1
        if last and piece == "":
            break
        if last:
            lines.append(piece)
            ends.append("")
        elif piece.endswith("\r"):
            lines.append(piece[:-1])
            ends.append("\r\n")
        else:
            lines.append(piece)
            ends.append("\n")
    return Doc(lines, ends, bom)


def read(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    return parse(raw.decode("utf-8"))


def write(path, doc, new_lines):
    """Write new_lines through a temp file beside path and one rename. OSError passes through."""
    text = doc.render(new_lines)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "wb") as handle:
            handle.write(text.encode("utf-8"))
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
