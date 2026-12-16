---
name: ahoy
description: The catch-up command for both crews, a firstclaude crew of terminals and a firstboat order on rented boats. Use when the user types /ahoy or says "ahoy" to a first mate. The first time in a session it shows the board; after that it recaps what happened since the user's last message and walks the open decisions one at a time.
---

# /ahoy

The user is back at the first mate and wants to know what happened and what waits on them. You answer with a board or a recap, then put the open decisions to them, one per message, the weightiest first.

## Which crew

A first mate can have a firstclaude crew (terminals on this machine), a firstboat order (rented boats), or both. Look only at what is installed: the folder `${CLAUDE_SKILL_DIR}/../firstclaude` is firstclaude, `${CLAUDE_SKILL_DIR}/../firstboat` is firstboat.

- **firstclaude** is there when `.firstclaude/crew.md` lists a crewmate or has a `Launch up to` line above `0`, or the one crew of several projects does (`python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_crew.py list`; it reads `~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). Do "What to do" below.
- **firstboat** is there when `python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a boat, a task or an open question. If `status` of `fb_night.py` (same folder) says a night is on, run `take` and show the morning page as [night.md](../firstboat/night.md) says. Do the firstboat part: [firstboat's Step 6](../firstboat/SKILL.md#step-6-after-a-restart-a-compaction-or-ahoy), `python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_boat.py" sync`, then the board in plain words, what happened since the last message, and the open decisions one per message, the weightiest first. Handle a report, a stopped boat or a watcher that does not run as [watch.md](../firstboat/watch.md) and [landing.md](../firstboat/landing.md) say; talk as [talk.md](../firstboat/talk.md) says (open with "Ahoy, captain.").
- **Both:** both, each under its own heading, "firstclaude" and "firstboat", the decisions of both in one walk, the weightiest first.
- **Neither runs:** say in one line that no crew runs yet and that `/firstclaude <what the crew should do>` (only firstclaude installed), `/firstboat <what the crew should do>` (only firstboat installed) or both (both installed) starts one. Stop there.
- Say nothing about a crew type that is not installed.

## What to do

Follow [ahoy.md](../firstclaude/ahoy.md) from its step 1. That step picks the case: the user back from away (step 1.2), the board (step 2) on the first ahoy or after a compaction, or the recap (step 3) on any later one. Each case ends with the decision walk (step 4).

The decision walk and the file it reads, `.firstclaude/decisions.md`, are in [ahoy.md](../firstclaude/ahoy.md) steps 4 and 5. Talk as [the first mate talks](../firstclaude/SKILL.md#how-the-first-mate-talks).

## What it never does

An ahoy merges nothing and answers no decision for the user. It starts no new work of its own, but it is a user message, so the first mate's crew-busy check runs after the board or the recap ([crew-busy.md](../firstclaude/crew-busy.md)): a Backlog item that is ready goes to an idle crewmate, and the first mate says so in one line. The recap reads only what this session saw, then the History section of `.firstclaude/crew.md`, `.firstclaude/decisions.md` and `.firstclaude/events.log`, in that order ([ahoy.md](../firstclaude/ahoy.md) step 3.2); it does not guess what is true now.
