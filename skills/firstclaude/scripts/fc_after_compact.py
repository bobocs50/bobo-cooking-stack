#!/usr/bin/env python3
"""fc_after_compact.py - tells a compacted crewmate which task it holds and which brief to read.

Run by Claude Code's SessionStart hook with the matcher "compact". Reads the
hook's JSON on stdin. Finds this session's name, looks for the first mate's
pointer file ~/.claude/firstclaude/crew/<name>.json, checks that the brief
still exists and that the task's row in <repo>/.firstclaude/crew.md is still
sent or working, and prints a short reminder. The first mate's name comes from
the "First mate:" line of crew.md at that moment, never from the pointer, so a
restarted first mate under a new name is the one named. Claude Code adds a SessionStart
hook's plain stdout to the session's context.

The session's name comes from the hook input's "session_title" when it has a
pointer file, else from ~/.claude/sessions/*.json: the file whose "sessionId"
equals the input's "session_id", field "name". That folder is not documented
by Claude Code; only those two fields are read.

No pointer, no match, a closed task, any error: prints nothing, exits 0. It
never blocks a session. "~/.claude" above is CLAUDE_CONFIG_DIR when that is
set, as in the other scripts. The pointer names the repo, so a crewmate whose
terminal sits in one project gets the brief of the project its task is in, also
when the first mate sits outside every repo. Python 3, standard library only.
"""

import glob
import json
import os
import re
import sys

OPEN_STATES = ("sent", "working")
SAFE_NAME = re.compile(r"[A-Za-z0-9._-]{1,80}")
FIRST_MATE = re.compile(r"^First mate:\s*([A-Za-z0-9._-]{1,80})(?:\s|$)", re.IGNORECASE)


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def pointer_path(name):
    if not isinstance(name, str) or not SAFE_NAME.fullmatch(name):
        return None
    return os.path.join(config_dir(), "firstclaude", "crew", name + ".json")


def name_from_sessions(session_id):
    if not isinstance(session_id, str) or not session_id:
        return None
    folder = os.path.join(config_dir(), "sessions")
    for path in glob.glob(os.path.join(folder, "*.json")):
        data = read_json(path)
        if data and data.get("sessionId") == session_id and isinstance(data.get("name"), str):
            return data["name"]
    return None


def read_crew(repo, slug):
    """(state, first mate) from <repo>/.firstclaude/crew.md: the slug's State cell and the
    name on the "First mate:" line, read now, because a restarted first mate has a new name."""
    try:
        with open(os.path.join(repo, ".firstclaude", "crew.md"), "r", encoding="utf-8-sig") as fh:
            lines = fh.read().split("\n")
    except (OSError, UnicodeDecodeError):
        return None, None
    first_mate = None
    for line in lines:
        match = FIRST_MATE.match(line.strip())
        if match:
            first_mate = match.group(1)
            break
    return task_state(lines, slug), first_mate


def task_state(lines, slug):
    """The State cell of the slug's row in the Tasks table, or None."""
    in_tasks = False
    header = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if header is not None:
                break
            in_tasks = stripped.lstrip("#").strip().lower() == "tasks"
            continue
        if not in_tasks or not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        row = dict(zip(header, cells))
        if row.get("task") == slug:
            return row.get("state", "").lower()
    return None


def reminder(event):
    if event.get("source") not in (None, "compact"):
        return None
    pointer = None
    name = None
    for candidate in (event.get("session_title"), name_from_sessions(event.get("session_id"))):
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
    state, first_mate = read_crew(repo, slug)
    if state not in OPEN_STATES:
        return None
    where = worktree if isinstance(worktree, str) and worktree else repo
    boss = first_mate if isinstance(first_mate, str) and first_mate else "the first mate"
    return "\n".join(
        [
            "firstclaude: this session was just compacted. You are crewmate %s of %s, working on task %s (state %s)."
            % (name, boss, slug, state),
            "Read this brief again from the top: %s" % brief,
            'Check `git -C "%s" status --short` and `git -C "%s" log --oneline -5` before you '
            "continue; start any other command with `cd \"%s\" &&`." % (where, where, where),
            "Questions and the final report go to %s with SendMessage." % boss,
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
