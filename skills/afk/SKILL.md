---
name: afk
description: firstclaude's away mode. Use when the user types /afk, optionally with words for while they are gone, or tells a firstclaude first mate they are away ("afk", "back in two hours"). The crew keeps working, decisions are held, and the next real message from the user brings the catch-up.
---

# /afk

The user leaves the first mate alone for a while. Work that needs no one goes on; anything that needs the user is written down and held, and nothing is asked until they are back.

## Needs a crew

Read `.firstclaude/crew.md`, and the one crew of several projects with `python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_crew.py list` (it reads `~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). If no `crew.md` exists, or neither lists a crewmate and neither has a `Launch up to` line above `0`, say in one line that no crew runs yet and that `/firstclaude <what the crew should do>` starts one. If no firstclaude crew runs but a firstboat order is open (`python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a task), say in one line that firstboat has no such mode. Stop there.

## What to do

1. The message is the go. Ask nothing back.
2. Enter away mode as [ahoy.md](../firstclaude/ahoy.md) step 6 says: `python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_decisions.py away on --repo "<repo root>" --note "<the user's words, unchanged>"` writes `.firstclaude/away.md` with the time (with several registered projects, run it, and later `away off`, once for each project `python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_projects.py list` shows with `has_state`, so no project's decisions are asked while the user is away); then tell the user in one message what keeps running and that decisions wait for them. A second `/afk` while away runs it again: the words are replaced, the first time is kept.
3. If a task is `sent` or `working`, or a `reported` row has a URL in its PR cell, and no watcher runs, start it as [watch.md](../firstclaude/watch.md) "Start it" says. A watcher runs when `python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_watch.py --repo <repo root> --once` prints a `watcher_pid` that is not null. Without it nothing wakes you while the user is gone.
4. While away, supervise as [SKILL.md](../firstclaude/SKILL.md) step 6 says, with the holds of [ahoy.md](../firstclaude/ahoy.md) step 6.3 to 6.5.

## Coming back

The user's next real message ends away mode, whatever it says: run [ahoy.md](../firstclaude/ahoy.md) step 1.2. `fc_decisions.py away off` prints the time away began and deletes `away.md`; then comes the recap from that time and walks the held decisions. Then answer the message itself.

## What it never does

Away mode gives no extra permission. Without `yolo: on` in `.firstclaude/config.md` nothing is merged, and a permission prompt in a crewmate's terminal still waits for the user. Nothing wakes the first mate except a crewmate's message or a background command that ends.
