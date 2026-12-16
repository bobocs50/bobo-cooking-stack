---
name: ahoy
description: firstclaude's catch-up command. Use when the user types /ahoy or says "ahoy" to a first mate running a firstclaude crew. The first time in a session it shows the board; after that it recaps what happened since the user's last message and walks the open decisions one at a time.
---

# /ahoy

The user is back at the first mate and wants to know what happened and what waits on them. You answer with a board or a recap, then put the open decisions to them, one per message, the weightiest first.

## Needs a crew

Read `.firstclaude/crew.md`, and the one crew of several projects with `python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_crew.py list` (it reads `~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). If no `crew.md` exists, or neither lists a crewmate and neither has a `Launch up to` line above `0`, say in one line that no crew runs yet and that `/firstclaude <what the crew should do>` starts one. If no firstclaude crew runs but a firstboat order is open (`python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a task), say in one line that `/ahoy` is firstclaude's and that the firstboat command is `/firstboat-ahoy`. Stop there.

## What to do

Follow [ahoy.md](../firstclaude/ahoy.md) from its step 1. That step picks the case: the user back from away (step 1.2), the board (step 2) on the first ahoy or after a compaction, or the recap (step 3) on any later one. Each case ends with the decision walk (step 4).

The decision walk and the file it reads, `.firstclaude/decisions.md`, are in [ahoy.md](../firstclaude/ahoy.md) steps 4 and 5. Talk as [the first mate talks](../firstclaude/SKILL.md#how-the-first-mate-talks).

## What it never does

An ahoy merges nothing and answers no decision for the user. It starts no new work of its own, but it is a user message, so the first mate's crew-busy check runs after the board or the recap ([crew-busy.md](../firstclaude/crew-busy.md)): a Backlog item that is ready goes to an idle crewmate, and the first mate says so in one line. The recap reads only what this session saw, then the History section of `.firstclaude/crew.md`, `.firstclaude/decisions.md` and `.firstclaude/events.log`, in that order ([ahoy.md](../firstclaude/ahoy.md) step 3.2); it does not guess what is true now.
