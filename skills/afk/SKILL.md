---
name: afk
description: Away mode for the crew, on the laptop and on rented boats, with a cap on what may run while the user is gone. Use when the user types /afk, optionally with words for while they are gone, or tells a firstboat session with a crew they are away ("afk", "back in two hours"). The crew keeps working, decisions are held, and the next real message from the user opens with the return brief.
---

# /afk

The user leaves firstboat alone for a while. Work that needs no one goes on; anything that needs the user is written down and held, and nothing is asked until they are back.

## Needs a crew

Read `.firstclaude/crew.md`, and the one crew of several projects with `python ${CLAUDE_SKILL_DIR}/../firstboat/scripts/fc_crew.py list` (it reads `~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). If no `crew.md` exists, or neither lists a crewmate and neither has a `Launch up to` line above `0`, say in one line that no crew runs yet and that `/firstboat <what the crew should do>` starts one. Stop there, unless a boat order is open (`python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a task): then do steps 2 and 3 below and supervise the boats as [SKILL.md](../firstboat/SKILL.md) Step 4 says. Steps 4 and 5 are for a laptop crew.

## What to do

1. The message is the go. Ask nothing back.
2. Write the away record first, in this same turn: `python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_afk_launch.py" enter --words "<the user's words, unchanged>"`, with `--expected-return <UTC time, like 2026-12-23T18:00:00Z>` when they say when they are back, `--spend <n>` when they name how many boats may run at once, and `--limit <dollars>` when they name an amount for this away period. Without `--spend` the cap is the number of boats that run now, at least 4. No words: leave `--words` out. Give the user what it prints in short: what you read their words as, the cap, the expected return, and that anything that needs them waits. It is no question: the record stands already. From now on `fb_boat.py` refuses a new boat, and the waking of a stopped one, over the cap (exit 8, or 9 for the dollars); that task waits, boats that work go on. The cap counts boats only, not terminals on the laptop. New words replace the record; without new words it stays as it is. The same call writes `.firstclaude/away.md` in every project with a laptop crew, so no project's decisions are asked while the user is away. "return catch-up is still pending": finish "Coming back" below first.
3. While away, write nothing for the user into the chat; it goes where the return finds it:
   - A question for them: `fb_task.py ask` for a boat task, `fc_decisions.py add --state held` for a laptop one. Both also escalate it by themselves. The task then stays silent until the return.
   - Anything else they must hear (a login that was refused, a task that cannot be repaired): `python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_afk_start.py" escalate "<task>: <one line>"`. The lines are collected and become one note in the mailbox and one row in the wake queue. Leave a row from `away-supervisor` as it is: the return shows it.
   - What you do because their words said so is recorded with a text that begins `per your away instructions:`: `fb_task.py note --task <slug> --text "per your away instructions: <what>"`, a History line in `crew.md` with `fc_task.py history`, or the answer of the decision it settled.
   - A question from a boat that is yours to answer, a boat that stands still, a crewmate that is gone: repair it now. What is left of it holds the return up.
4. If a task is `sent` or `working`, or a `reported` row has a URL in its PR cell, and no watcher runs, start it as [watch.md](../firstboat/laptop-watch.md) "Start it" says. A watcher runs when `python ${CLAUDE_SKILL_DIR}/../firstboat/scripts/fc_watch.py --repo <repo root> --once` prints a `watcher_pid` that is not null. Without it nothing wakes you while the user is gone.
5. While away, supervise as [SKILL.md](../firstboat/laptop.md) step 6 says, with the holds of [ahoy.md](../firstboat/ahoy.md) step 6.3 to 6.5.

## Coming back

The user's next real message ends away mode, whatever it says, except another `/afk`. Before anything else:

1. Run `python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_afk_return.py"`. It ends away mode and its cap and prints the return brief: supervisor health, their words and what was done under them, what waits on them, what failed, landed work to clean up, what was handled, the cost. Your answer opens with that brief, in this order, in plain words; a gap in the health comes first, and their words stay as they are.
2. Exit 3: the catch-up is not finished. Repair each `firstboat-actionable blocker` now, or put it to the user as a decision for that task (`fb_task.py ask --task`, `fc_decisions.py add --task`). Then run the script again with `check`, until it says `catch-up clear`. No other work before that. `catch-up retained` names a file that cannot be read: repair it, never delete it to get past.
3. Handle each `catch-up wake:` line, then run the `fb_wake.py ack` command it printed.
4. Walk the held decisions ([ahoy.md](../firstboat/ahoy.md) step 4), then answer the message itself.

## What it never does

Away mode gives no extra permission. Without `yolo: on` in `.firstclaude/config.md` nothing is merged, and a permission prompt in a crewmate's terminal still waits for the user. Nothing wakes firstboat except a crewmate's message or a background command that ends.
