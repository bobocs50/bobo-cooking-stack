#!/usr/bin/env python3
"""fc_dialog.py - marks a crewmate's task as waiting on the user at a dialog.

Run by Claude Code's Notification hook in a crewmate's terminal. Claude Code
documents the hook's input (https://code.claude.com/docs/en/hooks): the common
fields session_id, transcript_path, cwd, hook_event_name, plus message, an
optional title and notification_type. permission_prompt fires once the user has
not typed for about six seconds at a permission dialog. This script reads that
JSON on stdin and, for a notification_type in WAITING_TYPES, writes
<repo>/.firstclaude/dialogs/<slug>.json for the session's open task:

  {"slug", "crewmate", "type", "message" (at most 300 characters), "time" (epoch
   seconds), "session_id", "transcript_path"}

A later dialog rewrites the file with a later time. fc_watch.py reads it and
fires `dialog` once per time; fc_board.py --health shows it as "waiting on the
owner?". The task is found as fc_after_compact.py finds it: the session's name
(the recorded name in <config dir>/sessions/*.json, a folder Claude Code does
not document, then session_name, then session_title), its pointer file
<config dir>/firstclaude/crew/<name>.json, and a row of the pointer's repo's
crew.md in state sent or working that names this session.

No dialog type, no pointer, a closed task, a row naming another crewmate, a slug
outside the rule, damaged JSON or any error: writes nothing, prints nothing,
exits 0. It never blocks a session and never answers a dialog. Python 3,
standard library only.
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_after_compact  # type: ignore[import-not-found]  # noqa: E402
import fc_digest  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402
import fc_watch  # type: ignore[import-not-found]  # noqa: E402

WAITING_TYPES = ("permission_prompt", "elicitation_dialog", "agent_needs_input")
MESSAGE_MAX = 300


def task_of(event):
    """(repo, slug, crewmate) of this session's open task, or None."""
    for name in fc_digest.name_candidates(event):
        path = fc_after_compact.pointer_path(name)
        if not path or not os.path.isfile(path):
            continue
        pointer = fc_after_compact.read_json(path)
        if not pointer:
            return None
        repo, slug = pointer.get("repo"), pointer.get("slug")
        if not (
            isinstance(repo, str)
            and repo
            and isinstance(slug, str)
            and fc_text.whole(fc_watch.SAFE_SLUG, slug)
        ):
            return None
        row, _ = fc_after_compact.read_crew(repo, slug)
        if not row or row.get("state", "").lower() not in fc_after_compact.OPEN_STATES:
            return None
        if row.get("crewmate") != name:
            return None
        return repo, slug, name
    return None


def marker(event, slug, crewmate):
    message = event.get("message")
    transcript = event.get("transcript_path")
    session = event.get("session_id")
    return {
        "slug": slug,
        "crewmate": crewmate,
        "type": event.get("notification_type"),
        "message": fc_digest.flat(message)[:MESSAGE_MAX]
        if isinstance(message, str)
        else "",
        "time": round(time.time(), 3),
        "session_id": session if isinstance(session, str) else None,
        "transcript_path": transcript if isinstance(transcript, str) else None,
    }


def write_marker(repo, slug, data):
    folder = os.path.join(repo, ".firstclaude", "dialogs")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, slug + ".json")
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(temp, path)


def handle(event):
    if (
        event.get("hook_event_name") != "Notification"
        or event.get("notification_type") not in WAITING_TYPES
    ):
        return
    found = task_of(event)
    if not found:
        return
    repo, slug, crewmate = found
    write_marker(repo, slug, marker(event, slug, crewmate))


def main():
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
        event = json.loads(raw) if raw.strip() else {}
        if isinstance(event, dict):
            handle(event)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
