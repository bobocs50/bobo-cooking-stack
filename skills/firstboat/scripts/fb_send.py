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

fb_send.py - steer a crewmate by durable record: write the message into its steering inbox, then ring a constant doorbell.
From the inbox plane of bin/fm-send.sh (record and doorbell). fb_task_inbox.py owns the record, the line and the ladder.

  python fb_send.py --repo <root> --task <slug> [--fire-and-forget <16 hex digits>] --text "<text>"      the laptop's crew
      writes <root>/.firstclaude/crew-inbox/<slug>/NNN.msg and prints the line to ring: "doorbell", for "to", with SendMessage,
      which only firstboat can call. A text of - is read from standard input.
  Boats: fb_crew.py tell and answer use BoatInbox below; the record lies on the boat, in ~/firstboat/inbox/<task>/.

The durable record IS the delivery, so its fate alone decides: exit 0 = the message is durably sent; anything else = nothing was
confirmed, send it again. A doorbell that fails never fails the send: the watcher rings again (fb_inbox_watch.py). On a boat the
write can fail with completion unknown, so it is idempotent (request=<id> in the record) and tried once more by itself.

Not ported: the typed plane and --key (firstboat types no command into a crewmate), --resolve-key (fb_crew.py answer and
fc_decisions.py close a question), the secondmate marker and reply tracking (fc_pending_reply.py has them), and the metadata and
delivery locks (no task is parked or changes its terminal; fb_common.boat_lock keeps two texts apart).

Exit codes: 0 recorded, 2 bad input, 3 refused, 5 not recorded.
Python 3, standard library only.
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # type: ignore[import-not-found]  # noqa: E402
import fb_task_inbox  # type: ignore[import-not-found]  # noqa: E402
from fb_common import BAD_INPUT, REFUSED, UNREACHABLE, FirstboatError  # type: ignore[import-not-found]  # noqa: E402

REMOTE = "/home/user/firstboat"
SHIPPED = ("fb_task_inbox.py", "fc_text.py")    # what runs on the boat
TUNABLES = ("FM_TASK_INBOX_GRACE_SECS", "FM_TASK_INBOX_RING_MAX", "FM_TASK_INBOX_BUSY_MAX", "FM_TASK_INBOX_LOCK_WAIT_SECS")
LAPTOP_INBOX = "crew-inbox"    # in .firstclaude; .firstclaude/inbox is the mailbox of firstboat itself (fb_inbox.py)
RUNG, SKIPPED, FAILED, ENDED = 0, 1, 2, 3    # what a ring can return; none of them is proof, only the move into handled/ is
OVER = ("landed", "dropped", "done", "closed")


def ring_note(code, name, record, why=""):
    """firstmate's notice for a doorbell that was not rung."""
    why = " (%s)" % why if why else ""
    return {SKIPPED: "doorbell skipped%s; the steer is durably recorded at %s and the watcher will re-ring" % (why, record),
            FAILED: "doorbell did not reach %s%s; the steer is durably recorded at %s and the watcher will re-ring" % (name, why, record),
            ENDED: "doorbell not typed because Claude on %s has ended; the steer is durably recorded at %s for recovery, and the watcher will "
                   "not re-ring a dead session" % (name, record)}.get(code, "")


def nonempty(text):
    if not text.strip():
        raise FirstboatError(BAD_INPUT, "refusing to send an empty message", told=False)
    return text


# ---------------------------------------------------------------- a boat

class BoatInbox(object):
    """The inbox of one task on its boat: the same steps as fb_task_inbox.Inbox, run there by fb_task_inbox.py itself. The boat holds
    the records, the acknowledgements and the ladder, so firstboat on the laptop and the night boat see one truth."""

    def __init__(self, client, boat, task):
        self.client, self.boat, self.task = client, boat, task

    def run(self, words):
        """The value that the script on the boat gives back. It is put there, or replaced, when it is not the one of this firstboat."""
        for _ in range(2):
            code, out, err = self.client.exec(self.boat["id"], self.script(words), timeout=60)
            lines = out.strip().splitlines()
            if lines and lines[-1] == "fb:missing":
                self.ship()
                continue
            try:
                answer = json.loads(lines[-1])
                done = answer["ok"]
            except (IndexError, ValueError, KeyError, TypeError):
                raise FirstboatError(UNREACHABLE, "the inbox on %s gave no answer (exit %s): %s" % (
                    self.boat["name"], code, fb_common.scrub(fb_common.plain(err or out)).strip()[-300:]))
            if not done:
                raise fb_task_inbox.NotWritten(fb_common.scrub(str(answer.get("error"))))
            return answer.get("value")
        raise FirstboatError(UNREACHABLE, "the inbox script could not be put on %s" % self.boat["name"])

    def script(self, words):
        files = " ".join(shlex.quote("%s/bin/%s" % (REMOTE, name)) for name in SHIPPED)
        tuned = "".join("%s=%s " % (name, shlex.quote(os.environ[name])) for name in TUNABLES if os.environ.get(name))
        return 'if [ "$(cat %s 2>/dev/null | sha256sum | cut -d" " -f1)" = %s ]; then %spython3 %s/bin/%s %s; else echo fb:missing; fi' % (
            files, shipped_digest(), tuned, REMOTE, SHIPPED[0], " ".join(shlex.quote(word) for word in words))

    def ship(self):
        code, out, err = self.client.exec(self.boat["id"], "mkdir -p %s/bin" % REMOTE, timeout=60)
        if code != 0:
            raise FirstboatError(UNREACHABLE, "no folder for the inbox script on %s: %s" % (self.boat["name"], (err or out).strip()[-200:]))
        for name in SHIPPED:
            self.client.put(self.boat["id"], os.path.join(HERE, name), "%s/bin/%s" % (REMOTE, name))

    def doorbell(self):
        """The one line for this boat, short enough for the input box of a narrow window."""
        return fb_task_inbox.doorbell_text("~/firstboat/inbox/" + self.task)

    def where(self, command):
        return [command, "--root", REMOTE + "/inbox", "--task", self.task]

    def step(self, name, *args):
        return self.run(self.where("call") + [name] + list(args))

    def write(self, text):
        """The path of the message's record, durably on the boat. The same leg runs once more when its answer was lost: the
        request id lands it on the same record."""
        request, unknown, error = secrets.token_hex(8), False, None
        there = "%s/message-%s.part" % (REMOTE, request)
        local = os.path.join(fb_common.folder("bundles"), "message-%s.part" % request)
        try:
            fb_common.write_text(local, text)
            for _ in range(2):
                sent = False
                try:
                    self.client.put(self.boat["id"], local, there)
                    sent = True
                    return self.run(self.where("write") + ["--text-file", there, "--request", request])["record"]
                except fb_task_inbox.NotWritten as refused:
                    raise FirstboatError(UNREACHABLE, "steer not sent to %s: its inbox record could not be written: %s" % (self.boat["name"], refused),
                                         told=False)
                except FirstboatError as failure:
                    error, unknown = failure, unknown or sent
            if not unknown:
                raise FirstboatError(error.code, "steer not sent to %s: %s" % (self.boat["name"], error), told=False)
            raise FirstboatError(error.code, "it is not known whether the message arrived on %s; look with read before you tell it again: %s"
                                 % (self.boat["name"], error))
        finally:
            fb_task_inbox.drop(local)
            try:
                self.client.exec(self.boat["id"], "rm -f %s" % there, timeout=30)
            except FirstboatError:
                pass


def shipped_digest():
    whole = hashlib.sha256()
    for name in SHIPPED:
        with open(os.path.join(HERE, name), "rb") as handle:
            whole.update(handle.read())
    return whole.hexdigest()


# ---------------------------------------------------------------- the laptop's crew

def laptop_root(repo):
    return os.path.join(os.path.abspath(repo), ".firstclaude", LAPTOP_INBOX)


def laptop_row(repo, task):
    """The open task's row in crew.md. An unresolved name is refused: a message in the wrong inbox is worse than a loud failure."""
    import fc_watch  # type: ignore[import-not-found]
    if not fb_task_inbox.TASK.fullmatch(task):
        raise FirstboatError(BAD_INPUT, "not a task name: %r" % task, told=False)
    rows = fc_watch.read_watched(os.path.abspath(repo), os.path.join(os.path.abspath(repo), ".firstclaude"))[0]
    row = next((row for row in rows or [] if row.get("task") == task and row.get("state", "").lower() not in OVER), None)
    if row is None:
        raise FirstboatError(REFUSED, "steer not sent: no open task %s in %s" % (task, os.path.join(repo, ".firstclaude", "crew.md")), told=False)
    crewmate = row.get("crewmate", "").strip()
    if crewmate in ("", "-") or crewmate.lower().startswith(("copilot ", "codex ")):
        raise FirstboatError(REFUSED, "steer not sent: %s has no crew terminal (crewmate: %s)" % (task, crewmate or "none"), told=False)
    return row


def send(repo, task, text, delivery_id=""):
    """Record one message for a laptop crewmate; the caller rings with the line in the result."""
    nonempty(text)
    if delivery_id and not re.fullmatch(r"[0-9a-f]{16}", delivery_id):
        raise FirstboatError(BAD_INPUT, "--fire-and-forget is 16 hex digits, the same ones for a retry", told=False)
    row = laptop_row(repo, task)
    mode = fb_task_inbox.FIRE_AND_FORGET if delivery_id else ""
    try:
        if delivery_id:
            record = fb_task_inbox.write_idempotent(laptop_root(repo), task, text, mode, delivery_id)
        else:
            record = fb_task_inbox.write(laptop_root(repo), task, text)
    except fb_task_inbox.NotWritten as error:
        raise FirstboatError(UNREACHABLE, "steer not sent to %s: its inbox record could not be written: %s" % (task, error), told=False)
    return {"task": task, "to": row["crewmate"].strip(), "record": record, "doorbell": fb_task_inbox.doorbell_line(record, short=False)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Record a message in a laptop crewmate's inbox and print the doorbell line for it.")
    parser.add_argument("--repo", default=".", help="the repo root that holds .firstclaude/")
    parser.add_argument("--task", required=True, help="the task's slug in crew.md")
    parser.add_argument("--text", required=True, help="the message; - reads it from standard input")
    parser.add_argument("--fire-and-forget", default="", metavar="ID", help="no re-ring: 16 hex digits that name this delivery")
    args = parser.parse_args(argv)
    text = sys.stdin.read() if args.text == "-" else fb_common.own_words("--text", args.text)
    fb_common.emit(dict({"ok": True}, **send(args.repo, args.task, text, args.fire_and_forget)))
    return fb_common.OK


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
