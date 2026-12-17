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

and for a session or crewmate name (any name ListAgents shows, no | and no line break):

  fc_text.check_name(value)           # the name stripped, or BadName (a ValueError) saying why
  fc_text.is_name(value)              # the same as a yes or no, for readers
  fc_text.name_stem(name)             # its file stem: a plain name is its own stem, any other is made safe and hashed
  fc_text.first_mate_name(line)       # the name on a "First mate: <name> [<ref>]" line, or None

and one for a file that several firstboat sessions share (the global crew.md and
projects.md; a repo's own files take none):

  with fc_text.locked(path) as note:  # LockBusy (an OSError) when held; note says when a stale one was taken over
      doc = fc_text.read(path) ... fc_text.write(path, doc, lines)

Which old line a new line is matched with comes from difflib's longest common
subsequence over the line texts: an equal line keeps its ending, a replaced block
keeps the old endings line by line.

Python 3, standard library only.
"""

import argparse
import contextlib
import difflib
import functools
import os
import re
import time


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


NAME_MAX = 200
SAFE_STEM = re.compile(r"[A-Za-z0-9._-]{1,80}")
NAME_BREAKS = "\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"
GIT_HOMES = ("C:/Program Files/Git", "C:/Program Files (x86)/Git")


class BadName(ValueError):
    """Not a session name; the message says why."""


_HOMES = []


def git_homes():
    """Folders Git for Windows may sit in: the usual two, EXEPATH, and the one git on PATH belongs to."""
    import shutil

    if _HOMES:
        return _HOMES[0]
    found: list = list(GIT_HOMES)
    if os.environ.get("EXEPATH"):
        found.append(os.environ["EXEPATH"])
    git = shutil.which("git")
    if git:
        folder = os.path.dirname(os.path.abspath(git))
        for _ in range(2):
            if os.path.basename(folder).lower() in ("cmd", "bin", "mingw64", "usr"):
                folder = os.path.dirname(folder)
        found.append(folder)
    homes = [home.replace("\\", "/").rstrip("/").lower() for home in found if home]
    # /usr/bin/git gives the root folder, and every name with a leading / would lie in it
    _HOMES.append([home for home in homes if home])
    return _HOMES[0]


def git_mangled(value):
    """True when value starts with a Git for Windows folder: Git Bash turned a leading / into that path."""
    flat = value.replace("\\", "/").lower()
    return any(flat.startswith(home + "/") for home in git_homes())


def name_problem(value):
    """Why value is not a session or crewmate name, or None.

    A name is any name ListAgents shows: 1 to NAME_MAX characters once leading and
    trailing spaces are stripped, never only spaces, no line break or other control
    character, no | (a Markdown table cell would split there)."""
    if not isinstance(value, str):
        return "a name is text"
    for char in value:
        if char in NAME_BREAKS or ord(char) < 32 or ord(char) == 127:
            return "the name holds a line break or a control character"
    name = value.strip()
    if not name:
        return "the name is empty"
    if len(name) > NAME_MAX:
        return "the name is longer than %d characters" % NAME_MAX
    if "|" in name:
        return "the name holds a | , which would split a table cell"
    if git_mangled(name):
        return ("%r looks like Git Bash turned a leading / into a path; run the command again with "
                "MSYS_NO_PATHCONV=1 in front of it" % name)
    return None


def check_name(value):
    """value stripped when it is a name, else BadName."""
    problem = name_problem(value)
    if problem:
        raise BadName("not a session name: %r: %s" % (value, problem))
    return value.strip()


def is_name(value):
    return name_problem(value) is None


def name_arg(name):
    """name as one shell word in a command line we print: as it is when plain, else in double quotes."""
    return name if SAFE_STEM.fullmatch(name) else '"%s"' % name.replace('"', '\\"')


def name_stem(name):
    """The file stem for a name: a name of letters, digits, . _ - (at most 80) is its own stem,
    so a file written under the old rule is still found; any other name gets its characters
    outside that set as -, cut to 60, and 10 hex of its SHA-1, so two names never share a file."""
    import hashlib

    name = name.strip()
    if SAFE_STEM.fullmatch(name):
        return name
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:60].strip("-.") or "name"
    return "%s-%s" % (base, hashlib.sha1(name.encode("utf-8")).hexdigest()[:10])


FIRST_MATE_LINE = re.compile(r"^First mate:\s*(.*?)(?:\s+\[[A-Za-z0-9._-]{1,40}\])?\s*$", re.IGNORECASE)


def first_mate_name(line):
    """The name on a "First mate: <name> [<ref>]" line, or None when it is not one or holds no name."""
    found = FIRST_MATE_LINE.match(line.strip()) if isinstance(line, str) else None
    if not found or not is_name(found.group(1)):
        return None
    return found.group(1).strip()


NUMBER_RE = re.compile(r"-?[0-9]+")


def number(value):
    """The int of a whole number written in ASCII digits (an optional minus), else None.

    int() and str.isdigit() also take a superscript or an Arabic-Indic digit, so
    every number a user or a file gives goes through here."""
    found = whole(NUMBER_RE, value)
    return int(found.group(0)) if found else None


def arg_number(value):
    """An argparse type: number(), or a usage error (exit 2)."""
    found = number(value)
    if found is None:
        raise argparse.ArgumentTypeError("not a whole number in the digits 0-9: %r" % value)
    return found


LOCK_WAIT = 2.0
LOCK_STALE = 30.0


class LockBusy(OSError):
    """Another writer holds <path>.lock and it is not stale; nothing was read or written."""


@contextlib.contextmanager
def locked(path, wait=LOCK_WAIT, stale=LOCK_STALE):
    """Hold <path>.lock from the read to the rename of a file several firstboat sessions share.

    Taken by an exclusive create; while another writer holds it, tried again for
    `wait` seconds, then LockBusy. A lock older than `stale` seconds belongs to a
    process that died: it is moved aside by one rename (so two waiters cannot both
    take it over) and taken; the yielded note says so, else the note is None. The
    lock is removed when the block ends, by a return or an exception alike.
    """
    lock = path + ".lock"
    folder = os.path.dirname(lock)
    if folder:
        os.makedirs(folder, exist_ok=True)
    deadline = time.time() + wait
    note = None
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except PermissionError:
            # Windows answers so while the lock of the writer before is being deleted
            if os.name != "nt" or time.time() >= deadline:
                raise
            time.sleep(0.05)
            continue
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(lock)
            except OSError:
                continue
            if age > stale:
                aside = "%s.stale.%d" % (lock, os.getpid())
                try:
                    os.rename(lock, aside)
                except OSError:
                    continue
                try:
                    fresh = time.time() - os.path.getmtime(aside) <= stale
                except OSError:
                    fresh = False
                if fresh:
                    try:
                        os.link(aside, lock)
                    except OSError:
                        pass
                else:
                    note = "took over a stale lock %s, %d s old" % (lock, age)
                try:
                    os.remove(aside)
                except OSError:
                    pass
                continue
            if time.time() >= deadline:
                raise LockBusy("%s is held by another writer (its lock is %d s old); nothing was written, try again" % (path, age))
            time.sleep(0.05)
            continue
        try:
            os.write(handle, ("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S"))).encode("utf-8"))
        finally:
            os.close(handle)
        break
    try:
        yield note
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def one_writer(path_of, refuse):
    """Decorator for a call that reads, changes and writes the file path_of(<its first argument>).

    The file's lock is held from the read to the rename, so two calls at once both
    count. refuse(busy, text) makes the script's own exception: busy is True when
    another writer holds the lock, False when no lock can be made. A file that is
    not there is left to the call, which says so; no folder is made for its lock.
    """
    def wrap(call):
        @functools.wraps(call)
        def run(first, *args, **kwargs):
            path = path_of(first)
            if not os.path.isfile(path):
                return call(first, *args, **kwargs)
            try:
                with locked(path) as note:
                    record = call(first, *args, **kwargs)
            except LockBusy as error:
                raise refuse(True, str(error))
            except OSError as error:
                raise refuse(False, "cannot lock or write %s: %s" % (path, error))
            if note and isinstance(record, dict):
                record["lock_note"] = note
            return record
        return run
    return wrap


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
