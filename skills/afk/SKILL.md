---
name: afk
description: Away mode for the crew, on the laptop and on rented boats, with a cap on what may run while the user is gone. Use when the user types /afk, optionally with words for while they are gone, or tells a firstboat session with a crew they are away ("afk", "back in two hours"). The crew keeps working, decisions are held, and the next real message from the user brings the catch-up.
---

# /afk

The user leaves firstboat alone for a while. Work that needs no one goes on; anything that needs the user is written down and held, and nothing is asked until they are back.

## Needs a crew

Read `.firstclaude/crew.md`, and the one crew of several projects with `python ${CLAUDE_SKILL_DIR}/../firstboat/scripts/fc_crew.py list` (it reads `~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). If no `crew.md` exists, or neither lists a crewmate and neither has a `Launch up to` line above `0`, say in one line that no crew runs yet and that `/firstboat <what the crew should do>` starts one. Stop there, unless a boat order is open (`python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a task): then do step 2 below and supervise the boats as [SKILL.md](../firstboat/SKILL.md) Step 4 says. A question for the user is written down with `fb_task.py ask` and not asked until they are back; steps 3 to 5 are for a laptop crew.

## What to do

1. The message is the go. Ask nothing back.
2. Write the away record first, in this same turn: `python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_afk_contract.py" enter --words "<the user's words, unchanged>"`, with `--expected-return <UTC time, like 2026-12-23T18:00Z>` when they say when they are back, `--spend <n>` when they name how many boats may run at once, and `--limit <dollars>` when they name an amount for this away period. Without `--spend` the cap is the number of boats that run now, at least 4. No words: leave `--words` out. Give the user what it prints in short: what you read their words as, the cap, the expected return, and that anything that needs them waits. It is no question: the record stands already. From now on `fb_boat.py` refuses a new boat, and the waking of a stopped one, over the cap (exit 8, or 9 for the dollars); that task waits, boats that work go on. The cap counts boats only, not terminals on the laptop. New words replace the record; without new words it stays as it is.
3. With a laptop crew, enter away mode there too, as [ahoy.md](../firstboat/ahoy.md) step 6 says: `python ${CLAUDE_SKILL_DIR}/../firstboat/scripts/fc_decisions.py away on --repo "<repo root>" --note "<the user's words, unchanged>"` writes `.firstclaude/away.md` with the time (with several registered projects, run it, and later `away off`, once for each project `python ${CLAUDE_SKILL_DIR}/../firstboat/scripts/fc_projects.py list` shows with `has_state`, so no project's decisions are asked while the user is away); then tell the user in one message what keeps running and that decisions wait for them. A second `/afk` while away runs it again: the words are replaced, the first time is kept.
4. If a task is `sent` or `working`, or a `reported` row has a URL in its PR cell, and no watcher runs, start it as [watch.md](../firstboat/laptop-watch.md) "Start it" says. A watcher runs when `python ${CLAUDE_SKILL_DIR}/../firstboat/scripts/fc_watch.py --repo <repo root> --once` prints a `watcher_pid` that is not null. Without it nothing wakes you while the user is gone.
5. While away, supervise as [SKILL.md](../firstboat/laptop.md) step 6 says, with the holds of [ahoy.md](../firstboat/ahoy.md) step 6.3 to 6.5.

## Coming back

The user's next real message ends away mode, whatever it says, except another `/afk`. First `python "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_afk_contract.py" readback` (the words, for the recap), then the same script with `archive`: it moves the record aside and ends the cap. Without it the cap holds on. Then say what the period cost (`fb_boat.py cost` in the same folder) and, with a laptop crew, run [ahoy.md](../firstboat/ahoy.md) step 1.2. `fc_decisions.py away off` prints the time away began and deletes `away.md`; then comes the recap from that time and walks the held decisions. Then answer the message itself.

## What it never does

Away mode gives no extra permission. Without `yolo: on` in `.firstclaude/config.md` nothing is merged, and a permission prompt in a crewmate's terminal still waits for the user. Nothing wakes firstboat except a crewmate's message or a background command that ends.
