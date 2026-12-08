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

  doc = fc_text.read(path)            # FileNotFoundError and OSError pass through; NotUtf8 (a ValueError)
  lines = list(doc.lines)             # the lines without their endings
  ... change lines ...
  fc_text.write(path, doc, lines)     # temp file beside it, then one rename

Two helpers for any reader:

  fc_text.decode(raw, path)           # text of UTF-8 bytes without a BOM; NotUtf8 for UTF-16 or non-UTF-8
  fc_text.whole(PATTERN, value)       # fullmatch: a name, slug, id or time with a trailing line break fails

Which old line a new line is matched with comes from difflib's longest common
subsequence over the line texts: an equal line keeps its ending, a replaced block
keeps the old endings line by line.

Python 3, standard library only.
"""

import difflib
import os
import re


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


class NotUtf8(ValueError):
    """The bytes are not UTF-8 text; the message says why and names the file."""


def decode(raw, path="the file"):
    """The text of raw UTF-8 bytes, without a leading byte order mark.

    Refused with NotUtf8, never read as empty or as garbage: a UTF-16 or UTF-32
    file (its byte order mark, or NUL bytes, which UTF-16 text without a mark is
    full of), and any byte that is not UTF-8 (a Latin-1 or cp1252 file).
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
        raise NotUtf8("cannot read %s: it is UTF-16 or UTF-32, not UTF-8; save it as UTF-8" % path)
    if b"\x00" in raw:
        raise NotUtf8("cannot read %s: it holds NUL bytes (UTF-16 without a byte order mark?), not UTF-8 text; save it as UTF-8" % path)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise NotUtf8("cannot read %s: it is not UTF-8 (byte %d; Latin-1 or a Windows code page?); save it as UTF-8" % (path, error.start))
    return text[len(BOM):] if text.startswith(BOM) else text


def whole(pattern, value):
    """The match when the whole of value fits pattern, else None.

    re.match with a closing $ also passes a value that ends in a line break, so
    every name, slug, id and time check goes through here. pattern is a string
    or a compiled pattern; a value that is not a string never fits.
    """
    if not isinstance(value, str):
        return None
    if isinstance(pattern, str):
        pattern = re.compile(pattern)
    return pattern.fullmatch(value)


def read(path):
    """A Doc of the file. FileNotFoundError and OSError pass through; NotUtf8 (a ValueError) when it is not UTF-8."""
    with open(path, "rb") as handle:
        raw = handle.read()
    doc = parse(decode(raw, path))
    doc.bom = raw.startswith(BOM.encode("utf-8"))
    return doc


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
