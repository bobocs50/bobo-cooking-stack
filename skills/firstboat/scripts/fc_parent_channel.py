#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fc_parent_channel.py - the one owner of a secondmate home's parent channel, and of the lines on it.
From bin/fm-parent-channel-lib.sh, bin/fm-secondmate-parent-lib.sh, bin/fm-secondmate-report.sh and the status
line grammar of bin/fm-classify-lib.sh. Renamed: every fm- name is fc- here (.fc-secondmate-parent,
.fc-secondmate-home, schema fc-secondmate-parent.v1).

Why: a secondmate is a firstboat in its own home and nobody reads its chat. The captain and the main firstboat see
only what is appended to the parent channel, <parent home>/state/<mate id>.status. The scripts report facts, the
mate reports judgement: every script that records an outcome for the captain in a mate's home publishes it here
itself, so delivery never depends on the model. Where the channel is comes from the home's own marker and parent
record, never from a caller.

  fc_parent_channel.py where  [--home <mate home>]
      the file this home reports into.
  fc_parent_channel.py append [--home <mate home>] [--key <slug>] "<verb>: <note>"
      the mate's own judgement, one line. A repeat of a line is not written twice; with --key only a repeat of
      that key's latest line counts as one, so a state that returns to an earlier value is delivered again.
  fc_parent_channel.py report [--home <mate home>] [--task <child>] [--doc <path>] <verb> <corr id> "<note>"
      the answer to a request that carried corr=<id>. --task only counts with config/reply-child-state in this
      home: it adds the child's state from the crew.md of the projects here.
  fc_parent_channel.py open   [--home <home>]
      the decisions still open in this home's state/*.status, a mate's lines included. Reads only.

A line is "<verb> [key=<slug>] [at=<epoch>]: <note>"; the time is added when the line is written.

Exit codes (and report()'s return values):
  0  written, or already there
  1  this is a main home: it has no parent channel, nothing to report (also bad input of report)
  2  the identity marker is there but unusable (a symlink, a NUL, a bad id)
  3  the parent record is missing or unreadable
  4  the append itself failed
Who has recorded an outcome locally must say so on any other code than 0 and 1, never treat it as delivered.

A remote route is recognised and refused: homes on another machine are not ported.

Python 3, standard library only.
"""

import argparse
import glob
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402

SCHEMA = "fc-secondmate-parent.v1"
MAIN_HOME, BAD_MARKER, NO_BINDING, NOT_WRITTEN = 1, 2, 3, 4
CORR = re.compile(r"[A-Fa-f0-9]{16}")
SPACE = " \t\n\r\x0b\x0c"

# --------------------------------------------------- the grammar of a line


def at_epoch(line):
    """The time on the line as an int, or None when it is missing, malformed or there twice."""
    head, colon, _ = line.partition(":")
    found = re.findall(r"\[at=([^\]]*)\]", head) if colon else []
    if len(found) != 1 or head.count("[at=") != 1 or not re.fullmatch(r"0|[1-9][0-9]{0,11}", found[0]):
        return None
    return int(found[0])


def stamp(line):
    """The line with its time. A line that has a time tag, or no colon, stays as it is."""
    head, colon, rest = line.partition(":")
    if not colon or "[at=" in head:
        return line
    return "%s [at=%d]:%s" % (head, time.time(), rest)


def untimed(line):
    """The line without a well-formed time tag: two of these being equal is what makes a retry a retry."""
    epoch = at_epoch(line)
    if epoch is None:
        return line
    head, _, rest = line.partition(":")
    before, _, after = head.partition("[at=%d]" % epoch)
    return "%s%s:%s" % (before[:-1] if before.endswith(" ") else before, after, rest)


def unstamped(line):
    """The line without any time-like tag in its head, however malformed: a stamp never moves the head's end."""
    kept, rest = "", line
    while re.search(r"\[at=.*\]", rest, re.S):
        before, _, after = rest.partition("[at=")
        if ":" in before:
            break
        kept += before[:-1] if before.endswith(" ") else before
        rest = after.partition("]")[2]
    return kept + rest


def verb(line):
    """The leading verb, without tags and without the bare corr=<16 hex> tokens a reply carries."""
    words = line.partition(":")[0].partition("[")[0].strip(SPACE)
    if "corr=" not in words:
        return words
    parts = words.split()
    return " ".join(parts[:1] + [word for word in parts[1:] if not re.fullmatch(r"corr=[0-9A-Fa-f]{16}", word)])


def slug_ok(value):
    return bool(re.fullmatch(r"[A-Za-z0-9._-]+", value))


def _keys(bare):
    """(slug before the colon, slug at the head of the note), each None when there is no such tag."""
    head, colon, note = bare.partition(":")
    before = re.search(r"\[key=([^\]]*)\]", head)
    after = re.match(r"\[key=([^\]]*)\]", note.lstrip(SPACE)) if colon else None
    return (before.group(1) if before else None), (after.group(1) if after else None)


def key(line, keyless="default"):
    """The decision key of the line, keyless without one, None when the stated slug is malformed."""
    before, after = _keys(unstamped(line))
    stated = before if before is not None else after
    if stated is None:
        return keyless
    return stated if slug_ok(stated) else None


def note(line):
    """The text after the first colon; a key at its head is a tag, not text."""
    bare = unstamped(line)
    if ":" not in bare:
        return bare
    text = bare.partition(":")[2].lstrip(SPACE)
    before, after = _keys(bare)
    if before is None and after is not None and slug_ok(after):
        text = text[len("[key=%s]" % after):].lstrip(SPACE)
    return text


# A reserved key is opened and closed only by a line whose note speaks its owner's words.
RESERVED = ("pending-reply-",)


def transition_allowed(slug, text):
    return all(not slug.startswith(prefix) or (text.startswith(prefix) and ":" in text) for prefix in RESERVED)


def kind_of(status_file):
    """ship, scout, secondmate or unknown, from the .meta beside the status file."""
    meta = re.sub(r"\.status$", "", status_file) + ".meta"
    if not fc_home.regular(meta):
        return "unknown"
    kind = fc_home.get(meta, "kind") or "ship"
    return kind if kind in ("ship", "scout", "secondmate") else "unknown"


def until_date(line):
    """The [until=YYYY-MM-DD] of the line's head: the date, "-" when absent, "?" when malformed. A date in the note never counts."""
    head, colon, _ = unstamped(line).partition(":")
    if not colon or "[until=" not in head:
        return "-"
    found = re.findall(r"\[until=([^\]]*)\]", head)
    return found[0] if head.count("[until=") == 1 and found and re.fullmatch(r"[0-9]{4}-[01][0-9]-[0-3][0-9]", found[0]) else "?"


def fold(status_file, kind=None):
    """The decisions still open, oldest first: [(key, verb, note, the line)].

    needs-decision and blocked open their key; resolved and captain-held close it; a ship's or scout's own done or
    failed clears all. A secondmate's done may be about other work and closes nothing."""
    return [row[:4] for row in fold_timed(status_file, kind)]


def fold_timed(status_file, kind=None):
    """fold() with two more columns: when the key was opened (None: unknown) and until_date() of its newest line.

    Without a stated key or a time the age is unknown. A republish of a still open key with the same verb and note keeps the
    first time; a changed one, or a reopen after a resolution, takes its own."""
    if not fc_home.regular(status_file):
        return []
    kind = kind or kind_of(status_file)
    held = []
    for line in fc_home.lines(status_file):
        bare = unstamped(line)
        if ":" not in bare and not re.search(r"\[key=.*\]", bare):
            continue
        word = verb(line)
        if word in ("done", "failed") and kind in ("ship", "scout") and ":" in bare:
            held = []
            continue
        if word not in ("needs-decision", "blocked", "resolved", "captain-held"):
            continue
        slug, text = key(line), note(line)
        if slug is None or not transition_allowed(slug, text):
            continue
        before = [row for row in held if row[0] == slug]
        held = [row for row in held if row[0] != slug]
        if word in ("needs-decision", "blocked"):
            opened = at_epoch(line) if key(line, "") else None
            if before and before[0][1:3] == (word, text) and before[0][4] is not None:
                opened = before[0][4]
            held.append((slug, word, text, line, opened, until_date(line)))
    return held


def recorded(path, line):
    """True when the file already holds this event, whatever its time."""
    wanted = untimed(line)
    return os.path.isfile(path) and any(untimed(old) == wanted for old in fc_home.lines(path))


# ------------------------------------------------------------- the channel


def parent_record(path):
    """{"route", "parent_home", "parent_host"} of a .fc-secondmate-parent file, or None: it fails closed.

    Exactly one schema and one route; local has one absolute parent_home and no parent_host, remote no parent_home.
    An unknown field is left for later versions; a NUL or a symlink refuses the whole record."""
    if not fc_home.regular(path) or "\0" in fc_home.read(path):
        return None
    found = {"schema": [], "route": [], "parent_home": [], "parent_host": []}
    for line in fc_home.lines(path):
        name, equals, value = line.partition("=")
        if equals and name in found:
            found[name].append(value)
    if found["schema"] != [SCHEMA] or len(found["route"]) != 1:
        return None
    route = found["route"][0]
    if route == "local":
        if len(found["parent_home"]) != 1 or found["parent_host"] or not os.path.isabs(found["parent_home"][0]):
            return None
        return {"route": route, "parent_home": found["parent_home"][0], "parent_host": ""}
    if route == "remote" and not found["parent_home"]:
        return {"route": route, "parent_home": "", "parent_host": (found["parent_host"] or [""])[-1]}
    return None


def write_parent_record(home, parent_home):
    fc_home.write(os.path.join(home, fc_home.PARENT_MARKER),
                  "schema=%s\nroute=local\nparent_home=%s\n" % (SCHEMA, fc_home.resolved(parent_home)))


def home_id(home):
    """(0, the mate's id), (1, None) for a main home, (2, None) for an unusable marker."""
    marker = os.path.join(home, fc_home.MARKER)
    if not os.path.lexists(marker):
        return MAIN_HOME, None
    if not fc_home.regular(marker):
        return BAD_MARKER, None
    try:
        name = fc_home.read(marker).rstrip("\r\n")
    except OSError:
        return BAD_MARKER, None
    return (0, name) if fc_home.valid_id(name) else (BAD_MARKER, None)


def destination(home):
    """(code, path, parent home) of the channel of this home."""
    code, name = home_id(home)
    if code:
        return code, None, None
    record = parent_record(os.path.join(home, fc_home.PARENT_MARKER))
    if not record or record["route"] != "local":
        return NO_BINDING, None, None
    return 0, os.path.join(record["parent_home"], "state", name + ".status"), record["parent_home"]


def clean_note(text):
    """Text on one bounded line, so that a copied note cannot break the channel's lines."""
    return re.sub(r"[\t\r\n]", " ", text)[:1200]


def append_once(path, line, slug=None):
    """Append the line unless it is a retry. True when it is there afterwards."""
    if os.path.lexists(path):
        if not fc_home.regular(path):
            return False
        if slug:
            latest = [untimed(old) for old in fc_home.lines(path) if "[key=%s]" % slug in old and key(old, "") == slug]
            if latest and latest[-1] == untimed(line):
                return True
        elif recorded(path, line):
            return True
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fc_home.append(path, line)
    except OSError:
        return False
    return True


def report(home, line, slug=None):
    """Publish one line from this home on its parent channel. Returns an exit code of the list above."""
    code, path, parent = destination(home)
    if code:
        return code
    before = os.path.getsize(path) if fc_home.regular(path) else 0
    if not append_once(path, stamp(line), slug):
        return NOT_WRITTEN
    if os.path.getsize(path) != before:
        fc_home.ring(parent, os.path.basename(path)[:-len(".status")], clean_note(line))
    return 0


# ------------------------------------------------- the answer to a request

CHILD_STATES = {"sent": "working", "working": "working", "reported": "parked", "landed": "done", "orphaned": "blocked",
                "taken back": "paused", "dropped": "failed"}


def child_state(home, child):
    """The child's state from the crew.md of the projects in this home, unknown when no or two rows name it."""
    import fc_task  # type: ignore[import-not-found]

    found = []
    for crew in glob.glob(os.path.join(glob.escape(home), "projects", "*", ".firstclaude", "crew.md")):
        try:
            rows = fc_task.list_all(os.path.dirname(os.path.dirname(crew)))["tasks"]
        except Exception:
            return "unknown"
        found += [row for row in rows if row.get("task") == child]
    if len(found) != 1:
        return "unknown"
    if found[0].get("kind") == "scout" and found[0].get("state") == "reported":
        return "done"
    return CHILD_STATES.get(found[0].get("state"), "unknown")


def answer(home, word, corr, text, doc=None, child=None):
    corr = corr[5:] if corr.startswith("corr=") else corr
    if not CORR.fullmatch(corr):
        raise fc_home.Refused("corr id must be 16 hex characters (got %r)" % corr)
    if not text.strip() and not doc:
        raise fc_home.Refused("the answer is empty")
    code, path, parent = destination(home.path)
    if code:
        raise fc_home.Refused("cannot resolve the parent channel from this home (not a seeded secondmate?)", code)
    marker = ""
    if child and os.path.exists(os.path.join(home.config, "reply-child-state")) and child != "-" and slug_ok(child):
        marker = " child=%s child-state=%s" % (child, child_state(home.path, child))
    text = clean_note(text)
    if doc and text:
        text = "%s (%s via-helper%s)" % (text, doc, marker)
    else:
        text = "%s (via-helper%s)" % (doc or text, marker)
    line = stamp("%s [corr=%s]: %s" % (word, corr, text))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fc_home.append(path, line)
    except OSError as error:
        raise fc_home.Refused("cannot write the parent channel %s: %s" % (path, error), NOT_WRITTEN)
    fc_home.ring(parent, os.path.basename(path)[:-len(".status")], line)
    return {"written": line, "to": path}


def where(home):
    code, path, _ = destination(home.path)
    if code == MAIN_HOME:
        raise fc_home.Refused("%s is a main home: it has no parent channel" % home.path, code)
    if code == BAD_MARKER:
        raise fc_home.Refused("the identity marker of %s is unusable" % home.path, code)
    if code:
        raise fc_home.Refused("the parent record of %s is missing or unreadable" % home.path, code)
    return {"channel": path}


def say(home, line, slug=None):
    if "\n" in line or "\r" in line or ":" not in line or not verb(line):
        raise fc_home.Refused("a line is \"<verb>: <note>\" on one line")
    if slug:
        if not slug_ok(slug):
            raise fc_home.Refused("bad key %r" % slug)
        if key(line, "") != slug:
            head, _, rest = line.partition(":")
            line = "%s [key=%s]:%s" % (head, slug, rest)
    path = where(home)["channel"]
    if report(home.path, line, slug):
        raise fc_home.Refused("the parent channel %s could not be written" % path, NOT_WRITTEN)
    return {"to": path}


def open_decisions(home):
    rows = []
    for path in sorted(glob.glob(os.path.join(glob.escape(home.state), "*.status"))):
        task = os.path.basename(path)[:-len(".status")]
        rows += [{"task": task, "key": slug, "verb": word, "note": text, "at": at_epoch(line)}
                 for slug, word, text, line in fold(path)]
    return {"open": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_parent_channel.py", description="A secondmate's lines to its parent.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("where", "append", "report", "open"):
        one = commands.add_parser(name)
        one.add_argument("--home")
        if name == "append":
            one.add_argument("--key")
            one.add_argument("line")
        if name == "report":
            one.add_argument("--task")
            one.add_argument("--doc")
            one.add_argument("verb")
            one.add_argument("corr")
            one.add_argument("note", nargs="*")
    given = parser.parse_args(argv)
    home = fc_home.Home(given.home)
    if given.command == "where":
        return fc_home.run(where, home)
    if given.command == "append":
        return fc_home.run(say, home, given.line, given.key)
    if given.command == "report":
        return fc_home.run(answer, home, given.verb, given.corr, " ".join(given.note), given.doc, given.task)
    return fc_home.run(open_decisions, home)


if __name__ == "__main__":
    sys.exit(main())
