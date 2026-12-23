#!/usr/bin/env python3
"""fc_after_compact.py - tells a compacted crewmate which task it holds and which brief to read.

Run by Claude Code's SessionStart hook with the matcher "compact". Reads the
hook's JSON on stdin. Finds this session's name, looks for firstboat's
pointer file ~/.claude/firstclaude/crew/<name>.json, checks that the brief
still exists and that the task's row in <repo>/.firstclaude/crew.md is still
sent or working and still names this session in its Crewmate cell, and prints a
short reminder. Firstboat's name comes from the "First mate:" line in the
Crew part of crew.md at that moment, never from the pointer, so a restarted first
mate under a new name is the one named. Claude Code adds a SessionStart hook's
plain stdout to the session's context.

The session's name is tried in the order the status line and fc_watch_guard use:
the "name" of the ~/.claude/sessions/*.json file whose "sessionId" equals the
input's "session_id" (a folder Claude Code does not document), then the input's
"session_name", then its "session_title"; the first one with a pointer file wins.
Tables are read with fc_digest.py's reader (escaped pipes, backticks).

No pointer, no match, a closed task, any error: prints nothing, exits 0. It
never blocks a session. "~/.claude" above is CLAUDE_CONFIG_DIR when that is
set, as in the other scripts. The pointer names the repo, so a crewmate whose
terminal sits in one project gets the brief of the project its task is in, also
when firstboat sits outside every repo. Python 3, standard library only.
"""

import json
import os
import re
import sys

HERE_TEXT = os.path.dirname(os.path.abspath(__file__))
if HERE_TEXT not in sys.path:
    sys.path.insert(0, HERE_TEXT)
import fc_text  # type: ignore[import-not-found]  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fc_digest  # noqa: E402

INBOX = os.path.join(HERE_TEXT, "fb_inbox.py").replace("\\", "/")
OPEN_STATES = ("sent", "working")


def config_dir():
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    # Set but empty or blank counts as unset, as in fc_install.py's rule (3d05910).
    return value if value and value.strip() else os.path.join(os.path.expanduser("~"), ".claude")


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def pointer_path(name):
    if not fc_text.is_name(name):
        return None
    return os.path.join(config_dir(), "firstclaude", "crew", fc_text.name_stem(name) + ".json")


def read_crew(repo, slug):
    """(row, firstboat) from <repo>/.firstclaude/crew.md: the slug's row in the Tasks table
    and the name on the "First mate:" line, read now, because a restarted firstboat has a new name."""
    text = fc_digest.read_text(os.path.join(repo, ".firstclaude", "crew.md"))
    if text is None:
        return None, None
    lines = fc_digest.lines_of(text)
    return task_row(lines, slug), fc_digest.first_mate_of(lines)


def task_row(lines, slug):
    """The slug's row of the Tasks table (fc_digest.table), or None."""
    for row in fc_digest.table(lines, "tasks"):
        if row.get("task") == slug:
            return row
    return None


def code(text):
    """text as a Markdown code span whose fence is longer than any backtick run inside it."""
    longest = 0
    run = 0
    for char in text:
        run = run + 1 if char == "`" else 0
        longest = max(longest, run)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return fence + pad + text + pad + fence


def reminder(event):
    if event.get("source") not in (None, "compact"):
        return None
    pointer = None
    name = None
    for candidate in fc_digest.name_candidates(event):
        path = pointer_path(candidate)
        if path and os.path.isfile(path):
            pointer = read_json(path)
            name = candidate
            break
    if not pointer:
        return None
    repo, slug, brief = pointer.get("repo"), pointer.get("slug"), pointer.get("brief")
    worktree = pointer.get("worktree")
    if not (isinstance(repo, str) and repo and isinstance(slug, str) and slug and isinstance(brief, str) and brief):
        return None
    if not os.path.isfile(brief):
        return None
    row, first_mate = read_crew(repo, slug)
    state = (row or {}).get("state", "").lower()
    if state not in OPEN_STATES:
        return None
    if (row or {}).get("crewmate") != name:
        return None
    worktree = fc_digest.flat(worktree) if isinstance(worktree, str) else worktree
    brief = fc_digest.flat(brief)
    where = worktree if isinstance(worktree, str) and worktree else repo
    boss = first_mate if isinstance(first_mate, str) and first_mate else "firstboat"
    return "\n".join(
        [
            "firstclaude: this session was just compacted. You are crewmate %s of %s, working on task %s (state %s)."
            % (name, boss, slug, state),
            "Read this brief again from the top: %s" % brief,
            "Check %s and %s before you continue; start any other command with %s."
            % (code('git -C "%s" status --short' % where), code('git -C "%s" log --oneline -5' % where), code('cd "%s" &&' % where)),
            "Questions and the final report go to %s as a note in its mailbox, never with SendMessage: %s. The answers: %s."
            % (boss, code('python "%s" note --repo "%s" --source %s "<text>"' % (INBOX, repo, slug)), code('python "%s" receipts --repo "%s"' % (INBOX, repo))),
        ]
    )


def main():
    # Bytes in, bytes out: a hook's pipes use the console code page (cp1252 here), so a
    # character outside it made the write fail and the hook went silent (review 2, #7).
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
        event = json.loads(raw) if raw.strip() else {}
        if not isinstance(event, dict):
            return 0
        text = reminder(event)
        if text:
            sys.stdout.buffer.write((text + "\n").encode("utf-8"))
            sys.stdout.flush()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
