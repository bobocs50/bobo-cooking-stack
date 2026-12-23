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

fc_captain_hold.py - the mechanics of a task held for the captain.
From bin/fm-captain-hold.sh and bin/fm-hold-reason-lib.sh; what they mean is in
.agents/skills/captain-hold-lifecycle/SKILL.md and docs/captain-hold-lifecycle.md of firstmate.

A decision is not a thing of its own: it is an ordinary backlog task held for the captain, and its identity is the
task id. This script never reads a report, a review or a chat to guess whether the captain owes an answer: the
session decides that, the script gives a guarded hold, a lasting record of what the captain really said, the
completion gate of an investigation and the one intake for keyed answers. All rows are read and written in
<home>/data/backlog.md through fc_tasks_axi.py, so a call stays in the home that owns the work.

  hold <task> --reason <text> [--title <t>] [--repo <r>] [--origin <id>] [--until YYYY-MM-DD]
      hold an existing task for the captain, or create it first (then --title is required). The task body gets a
      first line "Captain hold set: <UTC time>" before the hold is visible; repeating an active hold keeps that
      time, holding released work again starts a new one. A closed task is refused. --origin names the
      investigation the call came from, on a body line "Captain hold origin:". --until is the captain's "later".
      The reason may hold brackets and line breaks: it is stored as fc-hold-v1:<base64>.
  answer <task> --decision-file <file> [--release]
      record the captain's own words (1 to 8192 bytes) in the body and close the task; --release lifts the hold
      instead, so held work goes on. --release is refused while the captain is away. The same answer again is a
      no-op that finishes an interrupted close; another answer or another close mode is refused. On a task that
      was closed without this script the missing record is added (mode repaired), but only when the captain held it.
  answers [<legacy origin> | --any-origin] --source <where from>    stdin: <task><TAB><answer><TAB><label>[<TAB><mode>]
      the one intake for keyed answers of every channel. mode: empty or done closes, release lifts the hold,
      anything else is skipped. The answer "reconcile" is never an answer and is refused. Exit 1 when any row
      was skipped or refused.
  bind <source> [<legacy origin> | --any-origin], unbind <source>, binding <source>
      whether a source of captured answers feeds the intake; state/decision-bindings/. No binding: exit 1.
  reconcile-requests --source-id <source> --source <where from>     stdin: <task>[<TAB><the captain's note>]
      from a bound source only: the captain asked to check again. One request a task, state/reconcile-requests/.
  reconcile list | close <task> --evidence-file <file> | note <task> --note-file <file>
      close: the call is moot, recorded as evidence (mode reconciled), never as the captain's words.
      note: the call is still open, one dated note is added. Both need a pending request and retire it.
  complete <origin> (--none | <task>...)
      the reviewed list of calls of one investigation. Each task must be held for the captain or carry a recorded
      answer, and must not belong to another origin. Written to state/<origin>.meta (decisions_reviewed,
      decision_keys); decisions still open in state/<origin>.status move over to it with captain-held lines.
  verify <origin>
      reads only: the list is there, each entry still holds, and no decision opened since.
  open <task> [--identity] [--distinguish-absent]
      reads only: is this still an open captain call? 0 yes, 1 no, 2 cannot tell (never permission to close),
      3 no such task, only with --distinguish-absent. --identity adds <hold set>#<recorded answers>.
  diverged
      reads only: a task still held for the captain whose key the status log already calls resolved. It closes
      nothing: record the answer, or open the status decision again.

Every command takes --home <home> (default: fc_home.py). Output is one JSON line. Exit codes: 0 done, 1 refused,
2 bad usage; open as above. A publishing problem is one line "actionable: ..." on stderr.

With config/hold-answer-words, a bare option such as "A" needs the option's words with it, and a record ends with
one "Selected answer:" line. Without that file neither happens.

Old identities: an entry or key that names no task is tried as <origin>-decision-<key>, and records of
fc-decision-hold are read like those of this script.

Away: the captain is away when one of these is there; what cannot be read counts as away:
  <home>/.firstclaude/away.md           written by fc_decisions.py away on
  <home>/state/.afk                     unless its first line is "quiet"
  <parent home>/state/.afk              the same, when this home is a secondmate's
  the away record of the boats' folder  fb_afk_contract.py, written by /afk; a quiet one does not count

Parent channel: in a secondmate home a hold and its answer are published by this script itself, through
fc_parent_channel.py, as "needs-decision [key=captain-hold-<task>-<n>]" and "resolved [key=...]". <n> is the number
of recorded answers plus one, so a task held again opens a new decision, and a retry adds no line. A main home
publishes nothing.

FC_CAPTAIN_HOLD_NOW (UTC, YYYY-MM-DDTHH:MM:SSZ) replaces the clock.

Not ported: pr-policy and settle-pr (they need the contribution observer of firstmate), the Beads backend and the
search for rows moved to it, the close markers that fm-teardown.sh leaves, the read bound around the tasks-axi
process, and the lock on the away record (fc_decisions.py takes none).

Python 3, standard library only.
"""

import argparse
import base64
import binascii
import glob
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_afk_contract  # type: ignore[import-not-found]  # noqa: E402
import fc_decisions  # type: ignore[import-not-found]  # noqa: E402
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_parent_channel  # type: ignore[import-not-found]  # noqa: E402
import fc_tasks_axi  # type: ignore[import-not-found]  # noqa: E402

Refused = fc_home.Refused
ANY = "(any)"  # no slug can hold a bracket, so no origin or task is called this
MAX_BYTES = 8192
REASON_MARK = "fc-hold-v1:"
BINDING_SCHEMA = "fc-decision-binding.v1"
REQUEST_SCHEMA = "fc-reconcile-request.v1"
RECONCILE = "reconcile"
STAMP = "Captain hold set: "
ORIGIN = "Captain hold origin: "
AWAY_REASON = "the captain is away, and a captain hold is released only by the captain in an attended session; retry --release after the return"
SLUG = re.compile(r"[A-Za-z0-9._-]+")
UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
RECORD = re.compile(r"^Resolution recorded by fc-(?:captain|decision)-hold\.$", re.M)
OPTION = re.compile(r"[A-Za-z0-9]|\([A-Za-z0-9]\)|[A-Za-z0-9][.)]")

# ------------------------------------------------------------ small checks


def slug(label, value):
    if not SLUG.fullmatch(value or ""):
        raise Refused("%s must be a non-empty privacy-safe slug: %s" % (label, value))
    return value


def one_line(label, value):
    if not value:
        raise Refused("%s must not be empty" % label)
    if "\n" in value or "\r" in value:
        raise Refused("%s must be one line" % label)


def now():
    value = os.environ.get("FC_CAPTAIN_HOLD_NOW") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if not UTC.fullmatch(value):
        raise Refused("FC_CAPTAIN_HOLD_NOW must be a UTC YYYY-MM-DDTHH:MM:SSZ timestamp")
    return value


def clean(text, limit=512):
    """One line without control bytes, cut to limit characters."""
    return re.sub(r"[\x00-\x1f\x7f]", "", re.sub(r"[\n\r\t]", " ", text))[:limit]


def legacy_id(origin, key):
    return "%s-decision-%s" % (origin, key)


def concrete(origin):
    return bool(origin) and origin != ANY


def reason_encode(reason):
    return REASON_MARK + base64.b64encode(reason.encode("utf-8", "surrogateescape")).decode("ascii")


def reason_decode(stored):
    """The reason as it was given; a text that is not exactly an encoded reason stays as it is."""
    if not stored.startswith(REASON_MARK):
        return stored
    payload = stored[len(REASON_MARK):]
    try:
        raw = base64.b64decode(payload, validate=True)
        return raw.decode("utf-8") if base64.b64encode(raw).decode("ascii") == payload else stored
    except (binascii.Error, ValueError):
        return stored


# ------------------------------------------------------------- the backlog


def show(home, task):
    """The row, or None when the backlog has none. A backlog that cannot be read is a refusal, never "absent"."""
    if not os.path.isdir(home.data):
        raise Refused("data directory cannot be resolved: %s" % home.data)
    if not os.path.lexists(home.backlog):
        return None
    return fc_tasks_axi.show(home.backlog, task)


def show_or_fail(home, task, message=None):
    row = show(home, task)
    if row is None:
        raise Refused(message or "captain-held task %s is absent from this home's backlog (%s)" % (task, home.backlog))
    return row


def show_archived(home, task):
    """The newest archived block of a task, read as a live row is. Only the completion gate asks."""
    archive = fc_tasks_axi.archive_path(home.backlog)
    if not archive or not os.path.isfile(archive):
        return None
    block, inside = [], False
    for line in fc_home.lines(archive):
        if re.match(r"- \[.\] ", line):
            inside = (line[6:] + " ").startswith(task + " ")
            if inside:
                block = [line]
        elif inside and (not line or line[0].isspace()):
            block.append(line)
        else:
            inside = False
    if not block:
        return None
    with tempfile.TemporaryDirectory(prefix="fc-captain-hold-") as folder:
        path = os.path.join(folder, "data", "backlog.md")
        fc_home.write(path, "\n".join(["## In flight", "", "## Queued", "", "## Done"] + block) + "\n")
        return fc_tasks_axi.show(path, task)


def update_body(home, task, text, what, archive=False):
    try:
        fc_tasks_axi.update(home.backlog, task, body=text, archive_body=archive)
    except (Refused, OSError) as error:
        raise Refused("could not %s on %s: %s" % (what, task, error))


def captains(row):
    """The hold notes survive a close and a passed --until date, so they and not `held` prove whose call it is."""
    return row["hold_kind"] == "captain"


# ---------------------------------------------------------------- the body


def body_of(row):
    return row["body"].rstrip("\n")


def hold_set(body):
    """The time on the first line of the body, "" without one."""
    first = body.split("\n", 1)[0]
    value = first[len(STAMP):] if first.startswith(STAMP) else ""
    return value if UTC.fullmatch(value) or DATE.fullmatch(value) else ""


def without_stamp(body):
    value = hold_set(body)
    if not value:
        return body
    rest = body[len(STAMP + value):]
    return rest[2:] if rest.startswith("\n\n") else rest[1:]


def paragraphs(*parts):
    return "\n\n".join(part for part in parts if part)


def stored_origin(body):
    return next((line[len(ORIGIN):] for line in body.split("\n") if line.startswith(ORIGIN)), "")


def has_record(body):
    """A resolution record of this script or of the retired fc-decision-hold: the leader, then its text below."""
    for leader, label in (("captain", "Captain decision:"), ("decision", "Captain decision:"), ("captain", "Reconciliation evidence:")):
        if label in body.partition("Resolution recorded by fc-%s-hold." % leader)[2]:
            return True
    return False


def recorded(body, name):
    """The value of the newest record (records are put on top), "" without one: Decision digest, Resolution mode."""
    return body.partition(name + ": ")[2].split("\n", 1)[0]


def record_count(body):
    return len(RECORD.findall(body))


def is_option(text):
    return bool(OPTION.fullmatch(text.strip()))


def words_wanted(home):
    return os.path.isfile(os.path.join(home.config, "hold-answer-words"))


def check_text(home, text, label="decision file"):
    if not text:
        raise Refused("%s must not be empty" % label)
    if len(text.encode("utf-8", "surrogateescape")) > MAX_BYTES:
        raise Refused("%s exceeds %d bytes" % (label, MAX_BYTES))
    if label == "decision file" and words_wanted(home) and is_option(text):
        raise Refused("decision file contains only option %s; include the displayed option words" % text)
    return text


def read_text(path, option, label):
    if not path:
        raise Refused("%s is required" % option)
    if not os.path.isfile(path):
        raise Refused("%s does not exist: %s" % (label, path))
    return fc_home.read(path).rstrip("\n")


def resolution_block(home, mode, text):
    """The label keeps evidence from ever reading as the captain's own words."""
    evidence = mode == "reconciled"
    block = "Resolution recorded by fc-captain-hold.\nDecision digest: %s\nResolution mode: %s\n\n%s\n%s" % (
        fc_home.sha256(text), mode, "Reconciliation evidence:" if evidence else "Captain decision:", text)
    if evidence or not words_wanted(home):
        return block
    lines, selected = "\n" + text, ""
    for marker in ("\nAnswer as shown to the captain: ", "\nAnswer: "):
        if marker in lines:
            selected = lines.rpartition(marker)[2]
            break
    else:
        selected = "" if "\n" in text else text
    selected = selected.split("\n", 1)[0]
    return block + ("\nSelected answer: " + selected if selected.strip() else "")


def write_record(home, task, mode, body, text):
    """The record goes below a leading hold time, the body stays below the record and is archived as it was."""
    stamp = hold_set(body)
    update_body(home, task, paragraphs(STAMP + stamp if stamp else "", resolution_block(home, mode, text), without_stamp(body)),
                "record the captain decision", archive=True)


def drop_stamp(home, task):
    """After the close: the record becomes the first thing in the body again. The hold time stays until then."""
    body = body_of(show_or_fail(home, task, "task %s disappeared after closing" % task))
    if hold_set(body):
        update_body(home, task, without_stamp(body), "restore the resolution record ordering")


# ---------------------------------------------- away, the lock, the parent


def afk(state):
    """state/.afk: a quiet one is a captain who is there."""
    path = os.path.join(state, ".afk")
    if not os.path.exists(path):
        return False
    try:
        return fc_home.lines(path)[:1] != ["quiet"]
    except OSError:
        return True


def attended(home):
    if fb_afk_contract.away_present():
        return False
    try:
        if fc_decisions.read_away(fc_decisions.away_path(home.path)) is not None:
            return False
    except fc_decisions.DecisionError:
        return False
    parent = fc_parent_channel.destination(home.path)[2]
    return not afk(home.state) and not (parent and afk(os.path.join(parent, "state")))


def control(home, task):
    """The one lock every change of a task takes."""
    return fc_home.lock(os.path.join(home.state, ".control-%s.lock" % task))


def publish(home, task, occurrence, word, text, until=None):
    """True when the parent has the line, or when this home has no parent."""
    key = "captain-hold-%s-%d" % (task, occurrence)
    line = "%s [key=%s]%s: captain hold %s: %s" % (word, key, " [until=%s]" % until if until else "", task, fc_parent_channel.clean_note(text))
    try:
        code = fc_parent_channel.report(home.path, line, key)
    except OSError:
        code = fc_parent_channel.NOT_WRITTEN
    if code in (0, fc_parent_channel.MAIN_HOME):
        return True
    sys.stderr.write("actionable: task %s is held for the captain in this home but that did not reach the parent channel (rc=%s)\n" % (task, code))
    return False


def publish_resolution(home, task, occurrence, text):
    """An answer settles a pending request too, but the request goes only after the parent has the line."""
    sent = publish(home, task, occurrence, "resolved", text)
    if os.path.lexists(request_path(home, task)) and not sent:
        raise Refused("could not publish the answered captain-held task %s to its parent" % task)
    retire(home, task)


# -------------------------------------------------------------------- hold


def hold(home, task, reason, title="", repo="", origin="", until=""):
    slug("task-id", task)
    if not reason:
        raise Refused("reason must not be empty")
    if origin:
        slug("origin-id", origin)
    if until and not DATE.fullmatch(until):
        raise Refused("--until must be a YYYY-MM-DD date: %s" % until)
    stamp = now()
    with control(home, task):
        row, keep = show(home, task), False
        if row:
            if row["state"] == "done":
                raise Refused("task %s is already closed; a new captain call needs its own task" % task)
            keep = captains(row) and row["held"]
            if title and row["title"] != title:
                raise Refused("existing task %s has a different title" % task)
        else:
            if not title:
                raise Refused("--title is required to create task %s" % task)
            one_line("title", title)
            if not repo and origin:
                repo = re.split(r"[\\/]", fc_home.get(home.meta(origin), "project").rstrip("\\/"))[-1]
            repo = repo or "firstboat"
            one_line("repo", repo)
            try:
                fc_tasks_axi.add(home.backlog, task, title, kind="captain", repo=repo, body="Origin: %s" % origin if origin else "")
            except (Refused, OSError) as error:
                raise Refused("could not create task %s: %s" % (task, error))
        # The time goes in before the hold: a reader may see it alone, but never a new hold without its age.
        before = body_of(show_or_fail(home, task, "task %s disappeared before recording its hold-set stamp" % task))
        if not (keep and hold_set(before)):
            update_body(home, task, paragraphs(STAMP + stamp, without_stamp(before)), "record the hold-set stamp")
        if not hold_set(body_of(show_or_fail(home, task, "task %s disappeared while recording its hold-set stamp" % task))):
            raise Refused("task %s did not retain its hold-set stamp" % task)
        try:
            fc_tasks_axi.hold(home.backlog, task, reason_encode(reason), "captain", until=until or None)
        except (Refused, OSError) as error:
            if before:  # a task that began empty has no earlier answer a left-over time could mislabel
                try:
                    update_body(home, task, before, "restore the body after an incomplete hold")
                except Refused as second:
                    sys.stderr.write(second.message + "\n")
            raise Refused("could not hold task %s for the captain: %s" % (task, error))
        row = show_or_fail(home, task, "task %s disappeared while holding it" % task)
        body = body_of(row)
        if not captains(row):
            raise Refused("task %s did not retain its captain hold" % task)
        if not hold_set(body):
            raise Refused("task %s lost its hold-set stamp while being held" % task)
        publish(home, task, record_count(body) + 1, "needs-decision", reason, until)
        if origin:
            rest = "\n".join(line for line in body.split("\n")[1:] if not line.startswith(ORIGIN))
            rest = re.sub(r"\A(?:[ \t]*\n)+", "", rest)
            update_body(home, task, paragraphs("%s%s\n%s%s" % (STAMP, hold_set(body), ORIGIN, origin), rest), "record the hold origin")
    return {"held": task, "hold_set": hold_set(body)}


# ------------------------------------------------------------------ answer


def close_answered(home, task, release):
    try:
        if release:
            fc_tasks_axi.unhold(home.backlog, task)
        else:
            fc_tasks_axi.done(home.backlog, task)
    except (Refused, OSError) as error:
        raise Refused("could not close answered captain-held task %s: %s" % (task, error))


def answer(home, task, text, release=False):
    """text: the captain's words, a string or a call that reads them once the away check has passed."""
    slug("task-id", task)
    if release and not attended(home):
        raise Refused("task %s stays held: %s" % (task, AWAY_REASON))
    text = check_text(home, text() if callable(text) else text)
    with control(home, task):
        if release and not attended(home):  # the captain may have left while this waited for the lock
            raise Refused("task %s stays held: %s" % (task, AWAY_REASON))
        row = show_or_fail(home, task)
        body = body_of(row)
        outcome = "released" if release else "answered"
        count = record_count(body)
        same = has_record(body) and recorded(body, "Decision digest") == fc_home.sha256(text)
        mode = recorded(body, "Resolution mode")
        if row["state"] == "done":
            if has_record(body):
                if not same:
                    raise Refused("captain-held task %s records a different captain decision" % task)
                if mode not in ("answered", "repaired", "routed"):
                    raise Refused("task %s records this resolution with mode %s; it is not a captain-answer replay" % (task, mode or "unknown"))
                if release:
                    raise Refused("task %s records this answer with mode %s; --release cannot reopen a closed task" % (task, mode))
                drop_stamp(home, task)
                publish_resolution(home, task, count, "answered (repaired)" if mode == "repaired" else "answered")
                return {"task": task, "outcome": "answered", "replay": True}
            if release:
                raise Refused("task %s is already closed; --release cannot reopen it" % task)
            if not captains(row):
                raise Refused("task %s was never held for the captain; nothing to record an answer on" % task)
            write_record(home, task, "repaired", body, text)
            drop_stamp(home, task)
            row = show_or_fail(home, task, "task %s disappeared while recording the answer" % task)
            if row["state"] != "done":
                raise Refused("recording the answer reopened closed task %s" % task)
            if not has_record(row["body"]):
                raise Refused("captain-held task %s did not retain its durable resolution record" % task)
            publish_resolution(home, task, count + 1, "answered (repaired)")
            return {"task": task, "outcome": "repaired", "replay": False}
        if captains(row):
            if same:  # an interrupted close, to be finished in the mode it was begun in
                if mode == "released" and not release:
                    raise Refused("task %s records this answer as a release; retry with --release" % task)
                if mode in ("answered", "routed") and release:
                    raise Refused("task %s records this answer as a close; retry without --release" % task)
                if mode not in ("released", "answered", "routed"):
                    raise Refused("task %s records this resolution with mode %s; it is not a captain-answer replay" % (task, mode or "unknown"))
            else:
                write_record(home, task, outcome, body, text)
                count += 1
            close_answered(home, task, release)
            drop_stamp(home, task)
            if not has_record(show_or_fail(home, task, "task %s disappeared after closing" % task)["body"]):
                raise Refused("captain-held task %s did not retain its durable resolution record" % task)
            publish_resolution(home, task, count, outcome)
            return {"task": task, "outcome": outcome, "replay": same}
        if has_record(body):  # neither held nor closed: only a release that is already recorded can be replayed
            if not same:
                raise Refused("task %s records a different captain decision with mode %s" % (task, mode or "unknown"))
            if mode != "released" or not release:
                raise Refused("task %s records this answer with mode %s; replay requires matching --release" % (task, mode or "unknown"))
            drop_stamp(home, task)
            publish_resolution(home, task, count, "released")
            return {"task": task, "outcome": "released", "replay": True}
        raise Refused("task %s is not held for the captain; hold it first or name the right task" % task)


# ------------------------------------------------- bindings and the intake


def binding_path(home, source):
    slug("source-id", source)
    if len(source) > 64:
        raise Refused("source-id must be at most 64 characters: %s" % source)
    return os.path.join(home.state, "decision-bindings", source + ".origin")


def read_binding(home, source):
    """The bound origin or (any), "" when the source is unbound. A broken record is an error, never "unbound"."""
    path = binding_path(home, source)
    if not os.path.lexists(path):
        return ""
    if not fc_home.regular(path):
        raise Refused("decision binding is unsafe: %s" % path)
    if fc_home.get(path, "schema") != BINDING_SCHEMA:
        raise Refused("decision binding has an incompatible schema: %s" % path)
    origin = fc_home.get(path, "origin")
    if origin != ANY and not SLUG.fullmatch(origin):
        raise Refused("decision binding has an invalid origin id: %s" % path)
    return origin


def private_folder(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    if os.path.islink(path):
        raise Refused("%s is a link; it is not used" % path)


def bind(home, source, origin=None):
    path = binding_path(home, source)
    origin = slug("legacy-origin", origin) if origin else ANY
    private_folder(os.path.dirname(path))
    fc_home.write(path, "schema=%s\norigin=%s\n" % (BINDING_SCHEMA, origin), 0o600)
    return {"bound": source, "origin": origin}


def unbind(home, source):
    fc_home.remove(binding_path(home, source))
    return {"unbound": source}


def binding(home, source):
    origin = read_binding(home, source)
    return {"source": source, "origin": origin or None, "exit": 0 if origin else 1}


def resolve(home, origin, entry):
    """The row an entry or key names: the task of that id, else the old <origin>-decision-<key>, else None."""
    row = show(home, entry)
    if row is None and concrete(origin):
        row = show(home, legacy_id(origin, entry))
    return row


def keyed_text(source, task, given, label):
    """Only what came in, so the same answer twice is the same decision."""
    text = "Captain answered this call through %s.\nTask: %s\nAnswer: %s" % (source, task, given)
    return text + ("\nAnswer as shown to the captain: %s" % label if label else "")


def legacy_keyed_text(source, key, given, label):
    text = "Captain answered this decision through %s.\nDecision key: %s\nAnswer: %s" % (source, key, given)
    return text + ("\nAnswer as shown to the captain: %s" % label if label else "")


def keyed_answer(home, origin, source, key, given, label, mode):
    """(task, "closed" | "skipped" | "refused", why) for one row of the intake."""
    if words_wanted(home):
        label = label if label.strip() else ""
        if not label and is_option(given):
            return key, "skipped", "option %s requires its displayed meaning" % given
    if given == RECONCILE:
        return key, "refused", "reconcile requests require a bound captured source"
    if mode not in ("", "done", "release"):
        return key, "skipped", "unknown close mode %s" % clean(mode)
    release = mode == "release"
    if release and not attended(home):
        return key, "refused", AWAY_REASON
    row = resolve(home, origin, key)
    if row is None:
        return key, "skipped", "no captain-held task with that id"
    task, body = row["id"], body_of(row)
    text = keyed_text(source, task, given, label)
    known = [fc_home.sha256(text)]
    old_key = key if task != key else (task.partition("-decision-")[2] if not concrete(origin) else "")
    if old_key and "Resolution recorded by fc-decision-hold." in body:
        known.append(fc_home.sha256(legacy_keyed_text(source, old_key, given, label)))
    done, was = row["state"] == "done", recorded(body, "Resolution mode")
    if has_record(body) and recorded(body, "Decision digest") in known:
        if (done and not release and was in ("answered", "repaired", "routed")) or (release and not done and not captains(row) and was == "released"):
            publish_resolution(home, task, record_count(body), {"repaired": "answered (repaired)", "released": "released"}.get(was, "answered"))
            return task, "closed", ""
    if done:
        return task, "skipped", "already closed"
    if not captains(row):
        return task, "skipped", "not held for the captain"
    answer(home, task, text, release)
    return task, "closed", ""


def rows_in(stream):
    """The lines of stdin as tab-separated fields."""
    data = stream.buffer.read() if hasattr(stream, "buffer") else stream.read().encode("utf-8", "surrogateescape")
    return [line[:-1].split("\t") if line.endswith("\r") else line.split("\t") for line in data.decode("utf-8", "surrogateescape").split("\n") if line]


def outcome_rows(rows, **counted):
    """The record of an intake: every row, the counts, and exit 1 when one was not taken."""
    left = sum(1 for row in rows if row["result"] in ("skipped", "refused"))
    return dict({"rows": rows, "skipped": left, "exit": 1 if left else 0}, **{name: len(rows) - left for name in counted})


def answers(home, source, given_rows, origin=None):
    if concrete(origin):
        slug("legacy-origin", origin)
    if not source:
        raise Refused("--source provenance is required so the durable decision records where the answer came from")
    source, rows = clean(source), []
    for fields in given_rows:
        key, given, label = (fields + ["", ""])[:3]
        given = clean(given)
        if not SLUG.fullmatch(key) or len(key) > 128 or not given:
            continue
        try:
            task, result, why = keyed_answer(home, origin, source, key, given, clean(label), "\t".join(fields[3:]))
        except (Refused, OSError) as error:
            task, result, why = key, "skipped", str(error)
        rows.append(dict({"task": task, "result": result}, **({"why": why} if why else {})))
    return outcome_rows(rows, closed=True)


# --------------------------------------------------------------- reconcile


def request_path(home, task):
    return os.path.join(home.state, "reconcile-requests", task + ".request")


def request_record(home, task, source):
    """One request a task; a second one keeps the first and its time."""
    path = request_path(home, task)
    if os.path.lexists(path):
        return
    private_folder(os.path.dirname(path))
    fc_home.write(path, "schema=%s\ntask=%s\nrequested=%s\nsource=%s\n" % (REQUEST_SCHEMA, task, now(), clean(source, 1024)), 0o600)


def request_read(home, task):
    """(requested, source) or None."""
    path = request_path(home, task)
    if not fc_home.regular(path):
        return None
    if fc_home.get(path, "schema") != REQUEST_SCHEMA:
        raise Refused("reconcile request has an incompatible schema: %s" % path)
    if fc_home.get(path, "task") != task:
        raise Refused("reconcile request names a different task: %s" % path)
    return fc_home.get(path, "requested"), fc_home.get(path, "source")


def request_needed(home, task):
    request = request_read(home, task)
    if request is None:
        raise Refused("task %s has no pending board-created reconcile request" % task)
    return request


def retire(home, task):
    try:
        fc_home.remove(request_path(home, task))
    except OSError as error:
        raise Refused("could not retire the pending reconcile request for %s: %s" % (task, error))


def reconcile_requests(home, source_id, source, given_rows):
    binding_path(home, source_id)
    if not source:
        raise Refused("--source provenance is required")
    if not read_binding(home, source_id):
        raise Refused("source %s is not bound; no reconcile requests were created" % source_id)
    rows = []

    def refuse(task, why):
        rows.append({"task": task, "result": "refused", "why": why})

    for fields in given_rows:
        task, words = fields[0], "\t".join(fields[1:])
        if not task:
            continue
        if not SLUG.fullmatch(task):
            refuse(task, "invalid task id")
            continue
        if len(task) > 128:
            refuse(task, "task id is too long")
            continue
        with control(home, task):
            row = show(home, task)
            if row is None:
                refuse(task, "absent")
            elif row["state"] == "done":
                refuse(task, "already closed")
            elif not captains(row):
                refuse(task, "not held for the captain")
            else:
                try:
                    request_record(home, task, source + ("; captain note: " + clean(words) if words else ""))
                    rows.append({"task": task, "result": "requested"})
                except (Refused, OSError):
                    refuse(task, "cannot record the reconcile request")
    return outcome_rows(rows, created=True)


def reconcile_list(home):
    found = []
    for path in sorted(glob.glob(os.path.join(glob.escape(home.state), "reconcile-requests", "*.request"))):
        task = os.path.basename(path)[:-len(".request")]
        request = request_read(home, task)
        if request:
            found.append({"task": task, "requested": request[0], "source": request[1]})
    return {"requests": found}


def reconcile_close(home, task, evidence_file):
    slug("task-id", task)
    if not evidence_file:
        raise Refused("--evidence-file is required; a moot call closes on evidence, never on assertion")
    text = check_text(home, read_text(evidence_file, "--evidence-file", "decision file"))
    with control(home, task):
        request_needed(home, task)
        row = show_or_fail(home, task)
        body = body_of(row)
        count = record_count(body)
        same = has_record(body) and recorded(body, "Decision digest") == fc_home.sha256(text)
        mode = recorded(body, "Resolution mode")
        if row["state"] == "done":
            if not has_record(body):
                raise Refused("task %s is already closed with no resolution record; use answer to record what closed it" % task)
            if not same:
                raise Refused("task %s records a different resolution; it cannot be reconciled again" % task)
            if mode != "reconciled":
                raise Refused("task %s was not closed by reconciliation" % task)
            drop_stamp(home, task)
        else:
            if not captains(row):
                raise Refused("task %s is not held for the captain; there is no captain call to reconcile" % task)
            if not same:
                write_record(home, task, "reconciled", body, text)
                count += 1
            elif mode != "reconciled":
                raise Refused("task %s records this resolution with mode %s; it is not a reconciliation retry" % (task, mode or "unknown"))
            close_answered(home, task, False)
            drop_stamp(home, task)
            if not has_record(show_or_fail(home, task, "task %s disappeared after closing" % task)["body"]):
                raise Refused("captain-held task %s did not retain its durable resolution record" % task)
        if not publish(home, task, count, "resolved", "reconciled"):
            raise Refused("could not publish the reconciled captain-held task %s to its parent" % task)
        retire(home, task)
    return {"reconciled": task}


def reconcile_note(home, task, note_file):
    slug("task-id", task)
    if not note_file:
        raise Refused("--note-file is required; leaving a call open records what the re-check found")
    text = check_text(home, read_text(note_file, "--note-file", "note file"), "note file")
    with control(home, task):
        requested, source = request_needed(home, task)
        if probe(home, task)[0]:
            raise Refused("task %s is not an open captain call; a note cannot keep a closed call open" % task)
        body = body_of(show_or_fail(home, task))
        # Bound to this request: a retry adds nothing, a later request with the same finding gets its own note.
        marker = "Reconcile request: %s | %s | note digest: %s" % (requested, source, fc_home.sha256(text))
        if marker not in body:
            update_body(home, task, "%s\n\nCaptain hold reconciled: %s\n%s\n%s" % (body, now(), marker, text), "record the reconcile note", archive=True)
        retire(home, task)
        if probe(home, task)[0]:
            raise Refused("recording the reconcile note released captain-held task %s" % task)
    return {"still_open": task}


# ------------------------------------------------------ the completion gate


def refuse_self(home, origin, entry):
    if entry in fc_home.get(home.meta(origin), "decision_keys").split(","):
        raise Refused("origin %s cannot be its own captain-call inventory entry; historical decision_keys in %s still contains %s; "
                      "hold a separate captain task with --origin %s, replace only %s in the final decision_keys= line with that task id "
                      "while preserving all other entries, then re-run complete %s <task-id>" % (origin, home.meta(origin), entry, origin, entry, origin))
    raise Refused("origin %s cannot be its own captain-call inventory entry; hold a separate captain task for the call and list that task" % origin)


def verify_entry(home, origin, entry):
    """(task id, whether its origin was recorded). The task is held for the captain or carries a recorded answer.

    An archived row is a closed one, so only a recorded answer lets it pass. The origin is the work the calls were
    found in, never a call itself: else a refused hold would look recorded."""
    if entry == origin:
        refuse_self(home, origin, entry)
    row = resolve(home, origin, entry) or show_archived(home, entry) or show_archived(home, legacy_id(origin, entry))
    if row is None:
        raise Refused("no captain-held task %s in this home's backlog (%s); the legacy identity %s also resolves to nothing"
                      % (entry, home.backlog, legacy_id(origin, entry)))
    task, body = row["id"], body_of(row)
    if row["state"] == "done" or not captains(row):
        if not has_record(body):
            raise Refused("captain-held task %s is neither held for the captain nor closed with a recorded captain answer" % task)
        if row["state"] != "done" and hold_set(body):
            raise Refused("captain-held task %s carries a recorded answer from an earlier call, but its newer hold never completed; "
                          "re-run the hold or answer it again" % task)
    if task == origin:
        refuse_self(home, origin, entry)
    held_for = stored_origin(body)
    if held_for and held_for != origin:
        raise Refused("captain-held task %s was held for origin %s, not %s; hold a task for %s or list the right one" % (task, held_for, origin, origin))
    return task, bool(held_for)


def complete(home, origin, tasks, none=False):
    slug("origin-id", origin)
    meta = home.meta(origin)
    if not os.path.isfile(meta):
        return complete_locked(home, origin, tasks, none, None)
    with fc_home.lock(os.path.join(home.state, ".meta-%s.lock" % origin)):
        if not os.path.isfile(meta):
            raise Refused("task metadata disappeared while recording completion")
        return complete_locked(home, origin, tasks, none, meta)


def complete_locked(home, origin, tasks, none, meta):
    if not meta and not os.path.isfile(os.path.join(home.data, origin, "report.md")) and show(home, origin) is None:
        raise Refused("origin %s is not owned by the active home %s" % (origin, home.path))
    if none and tasks:
        raise Refused("--none cannot be combined with task ids")
    for task in tasks:
        slug("task-id", task)
    previous = fc_home.get(meta, "decision_keys") if meta else ""
    entries = sorted(set(previous.split(",") + tasks) - {""})
    keys = ",".join(entries)
    unrecorded = [task for task, known in (verify_entry(home, origin, entry) for entry in entries) if not known]
    held = fc_parent_channel.fold(home.status(origin))
    if held and not keys:
        raise Refused("origin %s still has open captain decisions in its status stream; hold a captain task for what remains, or answer them, "
                      "before attesting --none" % origin)
    if meta:
        if fc_home.get(meta, "decisions_reviewed") != "1" or previous != keys:
            kept = [line for line in fc_home.lines(meta) if not line.startswith(("decisions_reviewed=", "decision_keys="))]
            at = next((index for index, line in enumerate(kept) if line.startswith("pr=")), len(kept))  # pr= and below stay last
            kept[at:at] = ["decisions_reviewed=1", "decision_keys=" + keys]
            fc_home.write(meta, "\n".join(kept) + "\n", 0o600)
        # The task owns the call from here on, so the status log stops showing it too. No wake: this session wrote it.
        for key, _, _, _ in held:
            try:
                fc_home.append(home.status(origin), fc_parent_channel.stamp("captain-held [key=%s]: tracked by %s" % (key, keys)))
            except OSError as error:
                raise Refused("cannot append the captain-held transfer for %s: %s" % (origin, error))
    return {"complete": origin, "tasks": entries, "no_recorded_origin": unrecorded, "transferred": [row[0] for row in held] if meta else []}


def verify(home, origin):
    slug("origin-id", origin)
    meta = home.meta(origin)
    if not os.path.isfile(meta):
        raise Refused("origin metadata is absent: %s" % meta)
    if fc_home.get(meta, "decisions_reviewed") != "1":
        raise Refused("origin %s has no completed captain-call inventory" % origin)
    entries = [entry for entry in fc_home.get(meta, "decision_keys").split(",") if entry]
    for entry in entries:
        verify_entry(home, origin, entry)
    for key, _, _, _ in fc_parent_channel.fold(home.status(origin)):
        raise Refused("open captain decision %s/%s is not transferred to the captain-held inventory; re-run complete" % (origin, key))
    return {"verified": origin, "tasks": entries}


# ------------------------------------------------------- reads: open, diverged


def probe(home, task):
    """(0, row) an open captain call, (1, row) not one, (3, None) no such task. Refused with code 2: cannot tell."""
    if not SLUG.fullmatch(task or ""):
        raise Refused("task id must be a non-empty privacy-safe slug: %s" % task, 2)
    try:
        row = show(home, task)
    except (Refused, OSError, UnicodeError) as error:
        raise Refused(str(error), 2)
    if row is None:
        return 3, None
    return (0 if row["state"] != "done" and captains(row) else 1), row


def open_call(home, task, identity=False, distinguish_absent=False):
    code, row = probe(home, task)
    record = {"task": task, "open": code == 0, "exit": 1 if code == 3 and not distinguish_absent else code}
    if identity and code == 0:
        record["identity"] = "%s#%d" % (hold_set(body_of(row)), record_count(row["body"]))
    return record


def closing_verb(path, wanted):
    """The verb that closed this key last in a status log, or the one that holds it open now."""
    kind, opened, closed = fc_parent_channel.kind_of(path), "", ""
    for line in fc_home.lines(path):
        word = fc_parent_channel.verb(line)
        if word in ("done", "failed") and kind in ("ship", "scout") and ":" in fc_parent_channel.unstamped(line):
            opened, closed = "", word if opened else closed
        elif word in ("needs-decision", "blocked", "resolved", "captain-held") and fc_parent_channel.key(line) == wanted \
                and fc_parent_channel.transition_allowed(wanted, fc_parent_channel.note(line)):
            if word in ("needs-decision", "blocked"):
                opened = word
            elif opened:
                opened, closed = "", word
    return opened or closed


def diverged(home):
    """What cannot be read gives no line: a guard must not make up a difference. Both records are of one home."""
    found = []
    if not fc_home.same(home.state, os.path.join(home.path, "state")) or not os.path.isfile(home.backlog):
        return {"diverged": found}
    try:
        rows = [row for row in fc_tasks_axi.listing(home.backlog) if row["state"] != "done" and captains(row)]
    except (Refused, OSError, UnicodeError):
        return {"diverged": found}
    for path in sorted(glob.glob(os.path.join(glob.escape(home.state), "*.status"))) if rows else []:
        if not fc_home.regular(path) or not os.access(path, os.R_OK):
            continue
        origin = os.path.basename(path)[:-len(".status")]
        stated = set(re.findall(r"\[key=([A-Za-z0-9._-]*)\]", fc_home.read(path)))
        for row in rows:
            keys, old = [row["id"]], legacy_id(origin, "")
            if row["id"].startswith(old) and row["id"] != old:
                keys.append(row["id"][len(old):])
            key = next((key for key in keys if key in stated and closing_verb(path, key) == "resolved"), None)
            if key:
                found.append({"task": row["id"], "origin": origin, "key": key, "title": clean(row["title"])})
    return {"diverged": found}


# ------------------------------------------------------------ command line


def build_parser():
    parser = argparse.ArgumentParser(prog="fc_captain_hold.py", description=__doc__.partition("fc_captain_hold.py - ")[2],
                                     formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, *options, **more):
        one = (more.get("under") or commands).add_parser(name, allow_abbrev=False)
        one.add_argument("--home")
        for option in options:
            one.add_argument(option, **({"default": ""} if option.startswith("--") else {}))
        return one

    command("hold", "task", "--reason", "--title", "--repo", "--origin", "--until")
    command("answer", "task", "--decision-file").add_argument("--release", action="store_true")
    for name, options in (("answers", ("--source",)), ("bind", ("source_id",))):
        one = command(name, *options)
        either = one.add_mutually_exclusive_group()
        either.add_argument("origin", nargs="?")
        either.add_argument("--any-origin", action="store_true")
    command("unbind", "source_id")
    command("binding", "source_id")
    command("reconcile-requests", "--source-id", "--source")
    one = command("complete", "origin")
    one.add_argument("--none", action="store_true")
    one.add_argument("tasks", nargs="*")
    command("verify", "origin")
    one = command("open", "task")
    one.add_argument("--identity", action="store_true")
    one.add_argument("--distinguish-absent", action="store_true")
    command("diverged")
    actions = commands.add_parser("reconcile").add_subparsers(dest="action", required=True)
    command("list", under=actions)
    command("close", "task", "--evidence-file", under=actions)
    command("note", "task", "--note-file", under=actions)
    return parser


def main(argv=None):
    parser = build_parser()
    given = parser.parse_args(argv)
    if given.command == "complete" and not given.none and not given.tasks:
        parser.error("complete needs --none or at least one task id")
    home, name = fc_home.Home(given.home), given.command
    if name == "hold":
        return fc_home.run(hold, home, given.task, given.reason, given.title, given.repo, given.origin, given.until)
    if name == "answer":
        return fc_home.run(answer, home, given.task, lambda: read_text(given.decision_file, "--decision-file", "decision file"), given.release)
    if name == "answers":
        return fc_home.run(answers, home, given.source, rows_in(sys.stdin), given.origin)
    if name == "bind":
        return fc_home.run(bind, home, given.source_id, given.origin)
    if name in ("unbind", "binding"):
        return fc_home.run(unbind if name == "unbind" else binding, home, given.source_id)
    if name == "reconcile-requests":
        return fc_home.run(reconcile_requests, home, given.source_id, given.source, rows_in(sys.stdin))
    if name == "complete":
        return fc_home.run(complete, home, given.origin, given.tasks, given.none)
    if name == "verify":
        return fc_home.run(verify, home, given.origin)
    if name == "open":
        return fc_home.run(open_call, home, given.task, given.identity, given.distinguish_absent)
    if name == "diverged":
        return fc_home.run(diverged, home)
    if given.action == "list":
        return fc_home.run(reconcile_list, home)
    if given.action == "close":
        return fc_home.run(reconcile_close, home, given.task, given.evidence_file)
    return fc_home.run(reconcile_note, home, given.task, given.note_file)


if __name__ == "__main__":
    sys.exit(main())
