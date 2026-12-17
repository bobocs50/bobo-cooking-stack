---
name: stow
description: The laptop's save-before-reset command. Use when the user types /stow, says "stow what you know", or before a /clear, a compaction or the end of a firstboat session in a repo with a laptop crew. Writes what exists only in the chat into the .firstclaude/ files a restart reads.
---

# /stow

A restarted firstboat knows only what is on disk ([SKILL.md](../firstboat/laptop.md) step 8). This command moves everything that still lives only in the conversation into those files, so a reset loses nothing.

## Needs a crew

Read `.firstclaude/crew.md` (outside a repo: the `crew.md` of every project `fc_projects.py list` shows with `has_state`). Also read the one crew of several projects with `python ${CLAUDE_SKILL_DIR}/../firstboat/scripts/fc_crew.py list` (`~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). If no `crew.md` exists, or none lists a crewmate and none has a `Launch up to` line above `0`, say in one line that no crew runs yet and that `/firstboat <what the crew should do>` starts one. If the laptop has no crew but a boat order is open (`python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a task), say in one line that boats have no such mode. Stop there.

## What to do

Go through the visible session once and compare it with the files. Write only what is missing or wrong; change no project file. A firstboat session that works for several projects ([projects.md](../firstboat/projects.md)) goes through every registered project with a `crew.md` and writes each line into the files of the project it belongs to; a remark that fits no project is said in the report, not filed.

| In the chat | Goes to |
|---|---|
| A state change, report, proof, merge, stop or own decision per task with no history line | `crew.md`, through `fc_task.py history` or `state` ([SKILL.md](../firstboat/laptop.md) step 1.7); a State cell that is wrong gets the allowed move with a `--note` that says so |
| A question put to the user with no row, or an answer not recorded | `decisions.md`, through `fc_decisions.py add` or `state` ([ahoy.md](../firstboat/ahoy.md) step 5) |
| A change of the ask the user made for a running task | that task's brief, through `fc_brief.py append --heading "The ask changed"`, in the user's words ([SKILL.md](../firstboat/laptop.md) step 4) |
| A landing choice the user made (mode, yolo, base, merge method) | `config.md`, through `fc_config.py set <key> <value>` ([landing.md](../firstboat/laptop-landing.md) step 2) |
| Work agreed with the user, or that appeared since (a remark, a finding, a follow-up), but not dispatched | a Backlog row, through `fc_task.py backlog-add` ([crew-busy.md](../firstboat/crew-busy.md)) |
| A wish of the user about how to work, in their words | `preferences.md`, dated ([memory.md](../firstboat/memory.md)) |
| A fact about the repo the crew found (a command that works, a trap) | `learned.md`, dated, with the task it came from ([memory.md](../firstboat/memory.md)) |

Then report in a few lines: what was written where, and anything you found in the chat that has no place in these files. Do not invent a file for it; say it, so the user can decide.

## What it never does

Stow deletes no row, no history line and no decision. It dispatches, merges and decides nothing.
