---
name: firstboat-ahoy
description: firstboat's catch-up command. Use when the user types /firstboat-ahoy or says "ahoy" to a first mate running a firstboat order on rented boats. Says what happened, then walks the open decisions one at a time. Not firstclaude's /ahoy.
---

# /firstboat-ahoy

The captain is back at the first mate of a firstboat order and wants to know what happened and what waits on them. Open with "Ahoy, captain." ([talk.md](../firstboat/talk.md)). Not for a firstclaude crew: that is `/ahoy`.

## What to do

Follow [firstboat's Step 6](../firstboat/SKILL.md#step-6-after-a-restart-a-compaction-or-ahoy): `fb_boat.py sync`, `fb_task.py board`, then tell in plain words what happened since the last message (reports, questions, stopped or lost boats, money) and the open decisions one per message, the weightiest first. Run them as `python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_boat.py" sync` and `python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board`. Handle a report, a stopped boat or a watcher that is not running as [watch.md](../firstboat/watch.md) and [landing.md](../firstboat/landing.md) say.

If no task and no boat exists, say in one line that no firstboat order is open and that `/firstboat max 3: <what should be done>` starts one. Stop there.

## What it never does

It merges nothing and answers no decision for the captain. Talk as [talk.md](../firstboat/talk.md) says.
