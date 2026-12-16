---
name: quiet
description: firstclaude's quiet mode. Use when the user types /quiet or "/quiet off", or asks a firstclaude first mate for fewer routine updates while they stay. In firstclaude, routine waiting is already silent, so it mainly confirms what still reaches the user.
---

# /quiet

The user stays in the session and wants only what matters. Unlike `/afk`, chatting does not end it, and nothing is held for a return.

## Needs a crew

Read `.firstclaude/crew.md`, and the one crew of several projects with `python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_crew.py list` (it reads `~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). If no `crew.md` exists, or neither lists a crewmate and neither has a `Launch up to` line above `0`, say in one line that no crew runs yet and that `/firstclaude <what the crew should do>` starts one. If no firstclaude crew runs but a firstboat order is open (`python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a task), say in one line that firstboat has no such mode. Stop there.

## `/quiet`

1. If `.firstclaude/away.md` exists, the user is back first: run [ahoy.md](../firstclaude/ahoy.md) step 1.2, then continue here.
2. Write nothing and start nothing. In firstclaude, waiting is already silent ([watch.md](../firstclaude/watch.md) "Waiting is silent", [SKILL.md](../firstclaude/SKILL.md) step 6.1): a watcher timeout, a restart of the watcher, an intermediate commit and a fix that worked never reach the user.
3. Tell the user in two lines: routine updates stay out of the chat; work ready for review, a failed check or proof, a crewmate gone, a needed login or click, and every decision still reach them at once. Ordinary chat does not change this.

## `/quiet off`

Nothing to switch off. Say in one line that updates already arrive only when something needs the user, and that "ahoy" gives a recap at any time.

## What it never does

Quiet changes what is said, never who decides. Merges, decisions and anything irreversible need the same word from the user as before.
