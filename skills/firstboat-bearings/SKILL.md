---
name: firstboat-bearings
description: firstboat's status board on demand. Use when the user types /firstboat-bearings or asks a firstboat first mate for "where are we" on the boats. Shows the board of boats, open questions, running and waiting tasks, and the money, fresh from disk. Not firstclaude's /bearings.
---

# /firstboat-bearings

The board of the firstboat order right now, read from disk, never from the chat. Not for a firstclaude crew: that is `/bearings`.

## What to do

1. `python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_boat.py" sync`, then `python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board`.
2. Show the board in plain words ([talk.md](../firstboat/talk.md)): boats and when each stops, what needs the captain, what runs, what waits, what is done, the money. If a decision is open, say that `/firstboat-ahoy` walks it. Do not recap and do not start the walk.
3. No task and no boat: one line that no firstboat order is open.

## What it never does

It changes nothing: no merge, no answer to a decision, no boat started or deleted.
