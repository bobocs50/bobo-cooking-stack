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

The format and the moves are a port of tasks-axi 0.2.6 (https://www.npmjs.com/package/tasks-axi), same author, same license

fc_tasks_axi.py - firstmate keeps data/backlog.md through the npm tool tasks-axi; this is the part of its markdown
backend that firstmate's scripts use (backends/markdown-grammar.js, backends/markdown.js, commands/crud.js and
state.js, id.js, pr-url.js), on the same bytes.

  fc_tasks_axi.py list|show <id>                        [--home <home>]
  fc_tasks_axi.py add <id> "<title>" [--kind k] [--repo r] [--body t | --body-file f] [--blocked-by id]...
  fc_tasks_axi.py update <id> [--body t | --body-file f] [--archive-body] [--pr url]
  fc_tasks_axi.py hold <id> --reason t [--kind captain|external|load|parked|future] [--until YYYY-MM-DD]
  fc_tasks_axi.py unhold|start|rm <id>
  fc_tasks_axi.py done <id> [--pr url] [--report path] [--note t]
  fc_tasks_axi.py mv <id>... --to <file or folder>
All work on <home>/data/backlog.md and print one JSON line. Exit 0 done, 1 refused (nothing changed), 2 usage.

As in the tool: an item that a change rewrites is rendered anew with line feeds, without the blank lines that
followed it; every other line keeps its bytes. Done keeps 10 items, the rest goes to done-archive.md beside the
backlog, and a replaced body (--archive-body) to note-archive.md.
Different from the tool: mv carries each item's block byte for byte (the tool renders it anew).
Not ported: the Beads backend, public-followup obligations (their items are only refused), .tasks.toml, the
commands and flags firstmate does not use (ready, block, unblock, reopen, prune, render, mint, priority).
"""

import argparse
import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_home  # type: ignore[import-not-found]  # noqa: E402

Refused = fc_home.Refused

DONE_KEEP = 10
LOCK_WAIT = 2.5
ORDER = ("in_flight", "queued", "done")
HEADERS = {"in_flight": "## In flight", "queued": "## Queued", "done": "## Done"}
HOLD_KINDS = ("captain", "external", "load", "parked", "future")
PUBLIC_FOLLOWUP = "public-followup"

ID_CHARS = r"[A-Za-z0-9][A-Za-z0-9._-]*"
ID_RE = re.compile(ID_CHARS)
IN_FLIGHT_RE = re.compile(r"- \*\*(%s)\*\* - (.*)" % ID_CHARS)
QUEUED_RE = re.compile(r"- \[ \] (%s) - (.*)" % ID_CHARS)
DONE_RE = re.compile(r"- \[x\] (%s) - (.*)" % ID_CHARS)
SECTION_RE = re.compile(r"##\s+(.*?)\s*")

DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
DEP_MARKER = r"(?:blocked-by|parent|discovered-from)"
TAILS = [(name, re.compile(pattern + r"\s*\Z")) for name, pattern in (
    ("dep", r"\s*(%s):\s*(%s)(?:\s+-\s+((?:(?!\s+%s:\s).)+?))?" % (DEP_MARKER, ID_CHARS, DEP_MARKER)),
    ("repo", r"\s*\((?:[^()]*\+\s*)?repo:\s*([^)]+)\)"),
    ("kind", r"\s*\(kind:\s*([^)]+)\)"),
    ("priority", r"\s*\(priority:\s*([0-4])\)"),
    ("created", r"\s*\(since\s+(%s)\)" % DATE),
    ("closed", r"\s*\((?:merged|reported|done|closed)\s+(%s)\)" % DATE),
    ("until", r"\s*\(hold-until:\s*(%s)\)" % DATE),
    ("hold_kind", r"\s*\(hold-kind:\s*(%s)\)" % "|".join(HOLD_KINDS)),
    ("hold", r"\s*\(hold:\s*([^()]+)\)"),
)]
REPORT_LINK = re.compile(r"\bdata/\S+?/report\.md\b", re.ASCII)
GENERIC_URL = re.compile(r"https?://\S+")
LEADING_KIND = [(re.compile(pattern, re.ASCII), kind) for pattern, kind in (
    (r"PERSISTENT SECONDMATE\b", "secondmate"), (r"SHIP\b", "ship"), (r"SCOUT\b", "scout"), (r"DOCS-ONLY\b", "docs"))]

HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
SEGMENT = r"[A-Za-z0-9._-]+"
PR_URL_RE = re.compile(r"https://(%s(?:\.%s)*)/(%s)/(%s)/(pull|pulls)/([1-9][0-9]*)" % (HOST_LABEL, HOST_LABEL, SEGMENT, SEGMENT))
PR_URL_EXPECTED = ("a canonical pull request URL: https://github.com/<owner>/<repo>/pull/<n> (GitHub) or "
                   "https://<host>/<owner>/<repo>/pulls/<n> (Forgejo)")


def today():
    return datetime.date.today().isoformat()


# ----------------------------------------------------------------- grammar


def is_pr_url(url):
    found = PR_URL_RE.fullmatch(url)
    if not found:
        return False
    host, owner, repo, route = found.group(1, 2, 3, 4)
    if owner in (".", "..") or repo in (".", ".."):
        return False
    return host == "github.com" if route == "pull" else host != "github.com"


def derive_links(text):
    links, seen = [], set()

    def add(kind, raw):
        url = re.sub(r"[).,;]+\Z", "", raw)
        if url not in seen:
            seen.add(url)
            links.append({"kind": kind, "url": url})

    urls = [(raw, is_pr_url(re.sub(r"[).,;]+\Z", "", raw))) for raw in GENERIC_URL.findall(text)]
    for raw, pr in urls:
        if pr:
            add("pr", raw)
    for raw in REPORT_LINK.findall(text):
        add("report", raw)
    for raw, pr in urls:
        if not pr:
            add("doc", raw)
    return links


def leading_kind(title):
    for pattern, kind in LEADING_KIND:
        if pattern.match(title):
            return kind
    return ""


def extract_tags(rest):
    """The tags off the end of a header line: (clean title, fields, dependencies)."""
    title, fields, deps = rest, {}, []
    stripping = True
    while stripping:
        stripping = False
        for name, pattern in TAILS:
            found = pattern.search(title)
            if not found:
                continue
            if name == "dep":
                deps.insert(0, {"type": found.group(1), "id": found.group(2), "reason": found.group(3)})
            else:
                fields.setdefault(name, found.group(1).strip())
            title = title[:found.start()]
            stripping = True
            break
    return title.strip(), fields, deps


class Task(object):
    """One item: its fields, the lines it was read from, and whether it has to be rendered anew."""

    def __init__(self, ident, title, state, raw=None):
        self.id, self.title, self.state = ident, title, state
        self.raw = raw or []
        self.dirty = raw is None
        self.kind = self.repo = self.body = self.created = self.closed = self.priority = ""
        self.deps = []
        self.hold = None

    @property
    def links(self):
        return derive_links(self.title)

    def render(self):
        parts = [self.title.strip()]
        parts += ["%s: %s" % (dep["type"], dep["id"]) for dep in self.deps if not dep["reason"]]
        if self.repo:
            parts.append("(repo: %s)" % self.repo)
        if self.kind and leading_kind(self.title) != self.kind:
            parts.append("(kind: %s)" % self.kind)
        if self.priority != "":
            parts.append("(priority: %s)" % self.priority)
        if self.state != "done" and self.created:
            parts.append("(since %s)" % self.created)
        if self.state == "done" and self.closed:
            kinds = [link["kind"] for link in self.links]
            verb = "merged" if "pr" in kinds else "reported" if "report" in kinds else "done"
            parts.append("(%s %s)" % (verb, self.closed))
        if self.hold:
            parts.append("(hold: %s)" % self.hold["reason"])
            if self.hold["kind"]:
                parts.append("(hold-kind: %s)" % self.hold["kind"])
            if self.hold["until"]:
                parts.append("(hold-until: %s)" % self.hold["until"])
        parts += ["%s: %s - %s" % (dep["type"], dep["id"], dep["reason"]) for dep in self.deps if dep["reason"]]
        box = "x" if self.state == "done" else " "
        rows = ["- [%s] %s - %s" % (box, self.id, " ".join(part for part in parts if part))]
        if self.body:
            rows += ["  " + line if line else "" for line in self.body.split("\n")]
        return rows

    def lines(self):
        return self.render() if self.dirty else self.raw


def plain(line):
    return line[:-1] if line.endswith("\r") else line


def bullet(line, state):
    if state == "done":
        return DONE_RE.fullmatch(line)
    if state == "queued":
        return QUEUED_RE.fullmatch(line)
    return IN_FLIGHT_RE.fullmatch(line) or QUEUED_RE.fullmatch(line)


def build_task(ident, rest, state, raw, body):
    title, fields, deps = extract_tags(rest)
    task = Task(ident, title, state, raw)
    task.deps = deps
    task.kind = fields.get("kind") or leading_kind(title)
    task.repo = fields.get("repo", "")
    task.created = fields.get("created", "")
    task.closed = fields.get("closed", "")
    task.priority = fields.get("priority", "")
    if "hold" in fields:
        task.hold = {"reason": fields["hold"], "kind": fields.get("hold_kind", ""), "until": fields.get("until", "")}
    while body and body[-1] == "":
        body.pop()
    task.body = "\n".join(body)
    return task


def parse_entries(rows, state):
    """A list of Task and of lists of other lines. An item is its header plus every indented or blank line after it."""
    entries, loose, i = [], [], 0
    while i < len(rows):
        found = bullet(plain(rows[i]), state) if state else None
        if not found:
            loose.append(rows[i])
            i += 1
            continue
        if loose:
            entries.append(loose)
            loose = []
        start, body = i, []
        i += 1
        while i < len(rows):
            line = plain(rows[i])
            if not line.strip():
                body.append("")
            elif line.startswith("  "):
                body.append(line[2:])
            else:
                break
            i += 1
        entries.append(build_task(found.group(1), found.group(2), state, rows[start:i], body))
    if loose:
        entries.append(loose)
    return entries


class Section(object):
    def __init__(self, header, state, entries):
        self.header, self.state, self.entries = header, state, entries


def section_state(header):
    found = SECTION_RE.fullmatch(plain(header))
    text = found.group(1).lower() if found else ""
    if text in ("in flight", "queued"):
        return text.replace(" ", "_")
    return "done" if text.startswith("done") else None


class Backlog(object):
    """One backlog file, read once; save() writes it back."""

    def __init__(self, path):
        self.path = path
        self.source = self.load()
        text = self.source or ""
        self.final_newline = text.endswith("\n")
        rows = (text[:-1] if self.final_newline else text).split("\n") if text else []
        self.preamble, self.sections = [], []
        header, buffer = None, []
        for line in rows + [None]:
            if line is None or re.match(r"##\s+", plain(line)):
                if header is not None:
                    state = section_state(header)
                    self.sections.append(Section(header, state, parse_entries(buffer, state)))
                header, buffer = line, []
            elif header is None:
                self.preamble.append(line)
            else:
                buffer.append(line)

    def load(self):
        try:
            return fc_home.read(self.path)
        except FileNotFoundError:
            return None

    def render(self):
        if not self.preamble and not self.sections:
            return ""
        rows = list(self.preamble)
        for section in self.sections:
            rows.append(section.header)
            for entry in section.entries:
                rows += entry.lines() if isinstance(entry, Task) else entry
        return "\n".join(rows) + ("\n" if self.final_newline else "")

    def unchanged(self):
        if self.load() != self.source:
            raise Refused("Backlog changed on disk; retry the command")

    def save(self):
        self.unchanged()
        fc_home.write(self.path, self.render())

    def tasks(self):
        return [entry for section in self.sections for entry in section.entries if isinstance(entry, Task)]

    def find(self, ident):
        """(section, task) of the first item with this id, or None."""
        for section in self.sections:
            for entry in section.entries:
                if isinstance(entry, Task) and entry.id == ident:
                    return section, entry
        return None

    def need(self, ident):
        found = self.find(ident)
        if not found:
            raise Refused('Task "%s" not found in this backlog' % ident)
        return found

    def ensure_sections(self):
        if not self.preamble and not self.sections:
            self.preamble = ["# Backlog", ""]
            self.final_newline = True
        for state in ORDER:
            if not any(section.state == state for section in self.sections):
                self.sections.append(Section(HEADERS[state], state, []))

    def section(self, state):
        return next(section for section in self.sections if section.state == state)

    def insert(self, task, at_top):
        entries = self.section(task.state).entries
        index = 0 if at_top else len(entries)
        while index and not isinstance(entries[index - 1], Task) and all(not line.strip() for line in entries[index - 1]):
            index -= 1
        entries.insert(index, task)

    def blocking(self, ident):
        """The ids of the items not Done that are blocked-by this one."""
        return [task.id for task in self.tasks()
                if task.state != "done" and any(dep["type"] == "blocked-by" and dep["id"] == ident for dep in task.deps)]


# ------------------------------------------------------------------ values


def valid_id(ident):
    if not ident or not ident.strip():
        raise Refused("Missing id")
    if not ID_RE.fullmatch(ident):
        raise Refused('Invalid id "%s" - ids must be slug-shaped (letters, digits, "._-") with no spaces' % ident)
    return ident


def given(flag, value, single=False):
    """An optional value: None stays None, a blank one is refused."""
    if value is None:
        return None
    if not value.strip():
        raise Refused("%s requires a value" % flag)
    if single and re.search(r"[\r\n]", value):
        raise Refused("%s must be a single line" % flag)
    return value


def tag_value(flag, value):
    value = given(flag, value or None, single=True)
    if value is None:
        return ""
    if re.search(r"[()]", value):
        raise Refused("%s must not contain parentheses" % flag)
    return value.strip()


def normal_title(title, empty="Task title must not be empty"):
    if re.search(r"[\r\n]", title):
        raise Refused("Task title must be a single line")
    title = title.strip()
    if not title:
        raise Refused(empty)
    if extract_tags(title)[0] != title:
        raise Refused("Task title must not end with canonical task tags")
    return title


def typed_url(flag, kind, value):
    """The value of --pr or --report, checked."""
    value = given(flag, value)
    if value is None:
        return None
    if re.search(r"[\r\n]", value):
        raise Refused("%s must be a single line" % flag)
    url = value if kind == "pr" else value.strip()
    if {"kind": kind, "url": url} not in derive_links(url):
        raise Refused("%s must be %s" % (flag, PR_URL_EXPECTED if kind == "pr" else "a data/<id>/report.md path"))
    return url


def with_link(title, kind, value):
    """The title with the link at its end, unless it holds the link already."""
    if re.search(r"[\r\n]", value):
        raise Refused("Task link must be a single line")
    if not value.strip():
        raise Refused("Task link must not be empty")
    url = value if kind == "pr" else value.strip()
    if {"kind": kind, "url": url} not in derive_links(url):
        expected = PR_URL_EXPECTED if kind == "pr" else "a data/<id>/report.md path"
        raise Refused("Task %s link must be %s" % (kind, expected))
    if any(link["url"] == url for link in derive_links(title)):
        return title
    return normal_title("%s %s" % (title, url))


def not_public(task, message):
    if task.kind == PUBLIC_FOLLOWUP:
        raise Refused(message)


# -------------------------------------------------------------------- read


def record(task, everything):
    states = {other.id: other.state for other in everything}
    hold = task.hold or {}
    held = bool(task.hold) and task.state != "done" and (not hold["until"] or hold["until"] > today())
    return {"id": task.id, "title": task.title, "state": task.state, "kind": task.kind, "repo": task.repo, "held": held,
            "hold_kind": hold.get("kind", ""), "hold_reason": hold.get("reason", ""), "hold_until": hold.get("until", ""),
            "body": task.body, "links": task.links,
            "blocked_by": [dep["id"] for dep in task.deps
                           if dep["type"] == "blocked-by" and states.get(dep["id"], "done") != "done"]}


def show(file, id):
    book = Backlog(file)
    found = book.find(id)
    return record(found[1], book.tasks()) if found else None


def listing(file):
    everything = Backlog(file).tasks()
    return [record(task, everything) for task in everything]


def archive_path(file):
    return os.path.join(os.path.dirname(os.path.abspath(file)), "done-archive.md")


# ------------------------------------------------------------------ change


def locked(file):
    return fc_home.lock(os.path.abspath(file) + ".lock", LOCK_WAIT)


def archive_block(path, rows):
    """Append one dated block. Returns how to take it back: the size before, or None for a new file."""
    size = os.path.getsize(path) if os.path.exists(path) else None
    fc_home.append(path, "\n## Archived %s\n%s" % (today(), "\n".join(rows)))
    return size


def save_with_archive(book, path, rows):
    book.unchanged()
    size = archive_block(path, rows)
    try:
        book.save()
    except (OSError, Refused):
        if size is None:
            fc_home.remove(path)
        else:
            os.truncate(path, size)
        raise


def add(file, id, title, kind="", repo="", body="", blocked_by=()):
    """False when the id is there already: nothing changes."""
    kind, repo = tag_value("--kind", kind), tag_value("--repo", repo)
    body = given("--body", body or None) or ""
    deps = [{"type": "blocked-by", "id": valid_id(dep), "reason": None} for dep in blocked_by]
    valid_id(id)
    title = normal_title(title, "A title is required")
    if any(dep["id"] == id for dep in deps):
        raise Refused("A task cannot block itself")
    with locked(file):
        book = Backlog(file)
        for dep in deps:
            if not book.find(dep["id"]):
                raise Refused('blocker "%s" not found' % dep["id"])
        if book.find(id):
            return False
        if kind == PUBLIC_FOLLOWUP:
            raise Refused("kind=public-followup requires typed public_followup data")
        book.ensure_sections()
        task = Task(id, title, "queued")
        task.kind, task.repo, task.body, task.deps, task.created = kind, repo, body, deps, today()
        book.insert(task, False)
        book.save()
    return True


def change(book, task, body=None, pr=None, report=None, line=None, archive_body=False):
    """update of the tool: apply, and write only when something differs. True when it wrote."""
    old = task.body
    archived = None
    if archive_body and body is not None and old and old != body:
        archived = task.render()
    changed = False
    if body is not None and task.body != body:
        task.body, changed = body, True
    if line and line not in task.body.split("\n"):
        task.body, changed = (task.body + "\n" + line if task.body else line), True
    for kind, url in (("pr", pr), ("report", report)):
        if url is not None:
            title = with_link(task.title, kind, url)
            if task.title != title:
                task.title, changed = title, True
    if not changed:
        return False
    task.dirty = True
    if archived:
        save_with_archive(book, os.path.join(os.path.dirname(os.path.abspath(book.path)), "note-archive.md"), archived)
    else:
        book.save()
    return True


def update(file, id, body=None, pr=None, archive_body=False):
    if body is not None:
        given("--body", body)
    elif archive_body:
        raise Refused("--archive-body requires --body or --body-file")
    pr = typed_url("--pr", "pr", pr)
    if body is None and pr is None:
        raise Refused("Nothing to update")
    valid_id(id)
    with locked(file):
        book = Backlog(file)
        task = book.need(id)[1]
        not_public(task, "Public-followup content and holds cannot change through generic update")
        return change(book, task, body=body, pr=pr, archive_body=archive_body)


def set_hold(file, ident, hold_value):
    with locked(file):
        book = Backlog(file)
        task = book.need(ident)[1]
        if task.hold == hold_value:
            return False
        not_public(task, "Public-followup content and holds cannot change through generic update")
        task.hold, task.dirty = hold_value, True
        book.save()
    return True


def hold(file, id, reason, kind, until=None):
    if given("--reason", reason, single=True) is None:
        raise Refused("--reason <text> is required")
    if re.search(r"[()]", reason):
        raise Refused("--reason must not contain parentheses")
    until = given("--until", until, single=True)
    if until is not None and not re.fullmatch(DATE, until):
        raise Refused("--until must be YYYY-MM-DD")
    kind = given("--kind", kind or None, single=True) or ""
    if kind and kind not in HOLD_KINDS:
        raise Refused("--kind must be one of %s" % ", ".join(HOLD_KINDS))
    return set_hold(file, valid_id(id), {"reason": reason.strip(), "kind": kind, "until": until or ""})


def unhold(file, id):
    return set_hold(file, valid_id(id), None)


def move_state(book, section, task, state):
    """transition of the tool: stamp the dates and put the item at the top of its new section."""
    task.state, task.dirty = state, True
    if state == "done":
        task.closed = today()
    else:
        task.created = task.created or today()
        task.closed = ""
    section.entries.remove(task)
    book.insert(task, True)


def start(file, id):
    valid_id(id)
    with locked(file):
        book = Backlog(file)
        section, task = book.need(id)
        if task.state == "in_flight":
            return False
        not_public(task, "Public-followup state cannot change through generic transitions")
        book.ensure_sections()
        move_state(book, section, task, "in_flight")
        book.save()
    return True


def prune(file):
    """Done keeps DONE_KEEP items; the rest moves to the archive, its lines as they stand."""
    book = Backlog(file)
    section = next((section for section in book.sections if section.state == "done"), None)
    if section is None:
        return
    surplus = [entry for entry in section.entries if isinstance(entry, Task) and entry.kind != PUBLIC_FOLLOWUP][DONE_KEEP:]
    if not surplus:
        return
    section.entries = [entry for entry in section.entries if entry not in surplus]
    save_with_archive(book, archive_path(file), [line for task in surplus for line in task.lines()])


def done(file, id, pr=None, report=None, note=None):
    """On an item that is Done already, only the links and the note are filled in; False when nothing changed."""
    pr, report, note = given("--pr", pr), given("--report", report), given("--note", note)
    valid_id(id)
    with locked(file):
        book = Backlog(file)
        section, task = book.need(id)
        if task.state == "done":
            changed = False
            if pr is not None or report is not None or note is not None:
                not_public(task, "Public-followup content and holds cannot change through generic update")
                changed = change(book, task, pr=pr, report=report, line=note)
        else:
            not_public(task, "Public-followup state cannot change through generic transitions")
            book.ensure_sections()
            for kind, url in (("pr", pr), ("report", report)):
                if url is not None:
                    task.title = with_link(task.title, kind, url)
            if note:
                task.body = task.body + "\n" + note if task.body else note
            move_state(book, section, task, "done")
            book.save()
            changed = True
        prune(file)
    return changed


def rm(file, id):
    valid_id(id)
    with locked(file):
        book = Backlog(file)
        section, task = book.need(id)
        not_public(task, "Active public-followup obligations cannot be removed")
        dependents = book.blocking(id)
        if dependents:
            raise Refused('Task "%s" is still blocking active tasks: %s' % (id, ", ".join(dependents)))
        section.entries.remove(task)
        book.save()
    return True


def mv(ids, source, dest):
    """Move a whole set from one backlog to another, both or neither. Each item keeps its lines and its section."""
    if not ids:
        raise Refused("Expected at least one task id")
    ids = list(dict.fromkeys(valid_id(ident) for ident in ids))
    if os.path.isdir(dest):
        found = [os.path.join(dest, name) for name in (os.path.join("data", "backlog.md"), "backlog.md")]
        dest = next((path for path in found if os.path.exists(path)), found[0])
    source, dest = os.path.abspath(source), os.path.abspath(dest)
    if fc_home.same(source, dest):
        raise Refused("--to resolves to the current backlog")
    first, second = sorted((source, dest), key=fc_home.key)
    with locked(first), locked(second):
        book, target = Backlog(source), Backlog(dest)
        moved = [book.need(ident)[1] for ident in ids]
        target.ensure_sections()
        for ident in ids:
            if target.find(ident):
                raise Refused('Task "%s" already exists in the destination backlog' % ident)
        for ident in ids:
            stranded = [other for other in book.blocking(ident) if other not in ids]
            if stranded:
                raise Refused('Task "%s" is still blocking active tasks: %s' % (ident, ", ".join(stranded)))
        for task in moved:
            for dep in task.deps:
                if dep["id"] not in ids and not target.find(dep["id"]):
                    label = "blocker" if dep["type"] == "blocked-by" else "dependency"
                    raise Refused('Cannot move "%s": its %s "%s" would be stranded (not in the moved set and absent from the destination)'
                                  % (task.id, label, dep["id"]))
        for task in moved:
            normal_title(task.title)
            if any(dep["id"] == task.id for dep in task.deps):
                raise Refused("A task cannot block itself")
        for task in moved:
            for section in book.sections:
                if task in section.entries:
                    section.entries.remove(task)
            rows = list(task.raw)
            while rows and not rows[-1].strip():
                rows.pop()
            task.raw = rows
            target.insert(task, task.state == "in_flight")
        book.unchanged()
        target.save()
        try:
            book.save()
        except (OSError, Refused):
            if target.source is None:
                fc_home.remove(dest)
            else:
                fc_home.write(dest, target.source)
            raise
    return True


# ------------------------------------------------------------ command line


def command(args):
    file = fc_home.Home(args.home).backlog
    verb = args.verb
    if verb == "list":
        return {"tasks": listing(file)}
    if verb == "mv":
        mv(args.ids, file, args.to)
        return {"moved": list(dict.fromkeys(args.ids)), "to": args.to}
    if verb == "show":
        task = show(file, valid_id(args.id))
        if task is None:
            raise Refused('Task "%s" not found in this backlog' % args.id)
        return {"task": task}
    body = getattr(args, "body", None)
    if getattr(args, "body_file", None) is not None:
        if body is not None:
            raise Refused("Use only one of --body or --body-file")
        try:
            with open(args.body_file, encoding="utf-8", errors="surrogateescape", newline="") as handle:
                body = handle.read()
        except OSError:
            raise Refused("Could not read --body-file path: %s" % args.body_file)
    if verb == "add":
        for flag, value in (("--kind", args.kind), ("--repo", args.repo), ("--body", body)):
            given(flag, value)
        changed = add(file, args.id, args.title, args.kind or "",
                      args.repo or "", body or "", args.blocked_by)
    elif verb == "update":
        changed = update(file, args.id, body, args.pr, args.archive_body)
    elif verb == "hold":
        changed = hold(file, args.id, args.reason, args.kind, args.until)
    elif verb == "done":
        changed = done(file, args.id, args.pr, args.report, args.note)
    else:
        changed = {"unhold": unhold, "start": start, "rm": rm}[verb](file, args.id)
    return {"action": verb, "id": args.id, "changed": changed}


def parser():
    top = argparse.ArgumentParser(prog="fc_tasks_axi.py", allow_abbrev=False)
    verbs = top.add_subparsers(dest="verb", required=True)
    for verb in ("list", "show", "add", "update", "hold", "unhold", "start", "done", "rm", "mv"):
        one = verbs.add_parser(verb, allow_abbrev=False)
        one.add_argument("--home")
        if verb == "mv":
            one.add_argument("ids", nargs="+")
            one.add_argument("--to", required=True)
            continue
        if verb != "list":
            one.add_argument("id")
        if verb == "add":
            one.add_argument("title")
            one.add_argument("--kind")
            one.add_argument("--repo")
            one.add_argument("--blocked-by", action="append", default=[])
        if verb in ("add", "update"):
            one.add_argument("--body")
            one.add_argument("--body-file")
        if verb == "update":
            one.add_argument("--archive-body", action="store_true")
            one.add_argument("--pr")
        if verb == "hold":
            one.add_argument("--reason", required=True)
            one.add_argument("--kind")
            one.add_argument("--until")
        if verb == "done":
            one.add_argument("--pr")
            one.add_argument("--report")
            one.add_argument("--note")
    return top


def main(argv=None):
    return fc_home.run(command, parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
