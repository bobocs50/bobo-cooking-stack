---
name: night-boat
description: firstboat's night command. Use when the user types /night-boat [hours] or /night-boat help, says "night boat", or says the laptop will be off ("for the night", "I am leaving for 8 hours") to a firstboat session with a firstboat crew. Gives the crew to the night boat, a script on one small boat with one Claude that only reads and answers, and says "you can close the laptop" only when it is really in place. Not the laptop's /afk.
argument-hint: "[hours] | help"
---

# /night-boat

The user leaves and the laptop goes off. The night boat (a script on one small boat, with one Claude that only reads work and answers questions from the brief; the script acts) keeps the crew working and merges only what is proven. Details: [night.md](../firstboat/night.md). `/afk` is the laptop's away mode: it holds decisions for terminals on this machine and does not keep them working with the laptop off. Tasks on the laptop stop when it goes off; the night boat takes only the boat tasks.

`help`, `/help` or `--help`: run `python "<skill>/../firstboat/scripts/fb_night.py" help`, show its text as it is, nothing more, and stop. It reads only and starts nothing, also while a night is on. Anything else is a night:

1. `python "<skill>/../firstboat/scripts/fb_task.py" board`. No tasks (no boat crew): say so in one line and stop. If `.firstclaude/crew.md` also lists running tasks on the laptop, name them to the user in one line as the ones that stop when the laptop goes off, after the `say` text of step 3. The user starts one with `/firstboat <what should be done>`.
   Copilot tasks of the laptop: `give` names them in its own line (they go on only while the laptop is on and awake, and wait for `/ahoy`); say it as it is ([copilot.md](../firstboat/copilot.md)).
2. Hours: the number the user typed; "for the night" or no number is 10.
3. Run `python "<skill>/../firstboat/scripts/fb_night.py" give --hours <H>`. It prints one JSON line.

| Result | Say |
|---|---|
| exit 0 | the text of the field `say`, word for word: "you can close the laptop" comes from there and from nowhere else |
| exit 3 | a rule or the lock refused it: its `error`, plainly |
| exit 5 | the boat did not answer: its `error`, plainly |
| any other exit | its `error`, plainly |

After any failure the key is revoked and the laptop is unlocked: the crew runs as in an ordinary order, and the user may try again. Never say "you can close the laptop" after a failure, and never from your own judgment.

In the morning: `/ahoy` (or `/firstboat ahoy`) takes the work back.
