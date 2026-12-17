# The night

For `/night-boat [hours]` (its own skill; the user's words: "night boat", "the laptop will be off", "for the night") and for `/ahoy` or `/firstboat ahoy` when a night is given. `/afk` is the laptop crew's away mode with the laptop on and is not meant here; `/night-boat` is for the laptop off. `/ahoy` runs `fb_night.py status` first and, when a night is on, `fb_night.py take`.

## /night-boat [hours]: give the night

1. `fb_task.py board`. No tasks (no firstboat crew): say so in one line and stop. The user starts one with `/firstboat <what should be done>`.
2. Hours: the number the user typed; none, or "for the night", is 10.
3. Run `fb_night.py give --hours <H>`, as every script, with `python "<skill>/scripts/fb_night.py"` (`<skill>` is firstboat's folder). It prints one JSON line.

| Result | Say |
|---|---|
| exit 0 | the text of the field `say`, word for word: "you can close the laptop" comes from there and from nowhere else |
| exit 3 | a rule or the lock refused it: its `error`, plainly |
| exit 5 | the boat did not answer: its `error`, plainly |
| any other exit | its `error`, plainly |

**Copilot tasks.** `give` and `status` name them in one line of their own (`copilots`, `copilot_note`): they go on only while the laptop is on and awake. Their state is kept; their questions and reports wait for `/ahoy`, nothing of theirs is merged, and a Copilot task never goes to a boat. Say that line to the user as it is. `take` wakes each one whose process is gone with its old conversation (`copilots` in its output): say what each does, and for one that could not be woken what is left ([copilot.md](copilot.md)).

**What stops with the laptop.** `give` names it before anything else: `stops_with_laptop` (the laptop tasks in `sent` or `working`) and `waits_for_laptop` (the boat tasks that wait on one of them; they do not start tonight). Its `say` holds both in plain words, also in a refusal's `error`; `status` shows them too. Nothing on the laptop moves to a boat by itself.

After any failure the key is revoked and the laptop is unlocked: the crew runs as in an ordinary order, and the user may try again. Never say "you can close the laptop" after a failure, and never from your own judgment.

## /ahoy (or /firstboat ahoy): take the night back

1. Run `fb_night.py take`. It works at any hour, also while the night boat is still working, and ends the laptop lock. If no night is given it refuses (exit 3): do the ordinary ahoy of SKILL.md Step 6 instead.
2. Show the field `morning` (the same text is in the file named by `page`) in plain words: per task merged, held, failed or asked, with its proof (the exit code) and its result in a sentence; the open questions; hours and dollars.
3. Then the open decisions, one per message, the weightiest first, as Step 6 does.
4. Landing: read each diff and prove it again on the task's own boat (`fb_land.py check`; the laptop proves nothing). That boat is stopped by now, so the first mate resumes it first (`fb_boat.py resume --boat <boat>`; check refuses a stopped boat and names that command). A boat that took a later task at night is still the boat of the earlier one: its commits are in the same work folder. Land it only after the user's yes ([landing.md](landing.md)), in night order: a task built on another lands after it. Never land without the yes.

A refusal or a failed `take`: say its `error` plainly. Never go around it.

## The night boat

A plain script (`fb_night.py serve`), no Claude, no GitHub login, on one small boat of its own (`firstboat-night`). It keeps the crew boats working, merges what is proven and writes the morning page. It costs a few cents an hour. Its desktop shows a plain page of the night (boats, done, waiting, the end), renewed by itself; `fb_boat.py view` looks in, also while it is on duty.

## The limited key

The night boat holds a key made with `boat api-key create <NAME> --sandbox <ID> ... --actions sandbox.read,exec,file.read,file.write,sandbox.stop --ttl <hours>h --json` (look, run, read, write, stop): one `--sandbox` for each named boat, never none (a key without a boat reaches every boat). It ends with the night (whole hours, rounded up) and `take` revokes it (`boat api-key revoke <ID>`). The secret is shown once and goes to the night boat as `BOAT_API_KEY`. It cannot create, wake, extend or delete a boat. A lost key can stop boats, nothing more. So `give` renews the crew boats that run already to the end of the night before the key is made (`renewed` in its output), and `take` writes Boat's own stop times back into the ledger.

## What it merges

| Merged | Held for the morning |
|---|---|
| only into `night/<date>`, never your branch | a task that changes files that run by themselves or steer Claude (hooks, settings, skills, CI) |
| only a commit whose proof passed on the crew boat, in a clean copy of exactly that commit | a task whose proof failed three times (it goes back to the crewmate twice first) |

## The laptop lock

While the night boat is on duty, every acting firstboat command refuses (exit 3, with the lock text). Read-only ones (`board`, `list`, `status`) work. The laptop's watcher ends. Only `fb_night.py take` ends the lock.

## Every 30 seconds

| It sees | It does |
|---|---|
| a report | fetches it and checks the commits; if the night branch moved, the crewmate merges it first |
| a commit on top of the night branch | runs the proof on the crew boat; exit 0 moves the night branch there, else the failing lines go back to the crewmate |
| a merged boat and a waiting task | starts a fresh Claude on the same boat, from the night branch |
| a question | keeps it for the morning and stops that boat |
| 15 minutes of silence | sends "continue", again every 30 minutes |
| nothing left to do | stops the crew boats, then itself |

## When something breaks

| It happens | Result |
|---|---|
| `give` fails (exit 3 or 5) | the key is revoked, the laptop unlocked, the crew goes on as in an ordinary order |
| the night boat's script crashes | it starts again by itself |
| the night boat's own boat stops | the crew boats still stop at their end time; `take` wakes its disk and brings everything back |
| its disk is gone | `take` reads each crew boat itself before it unlocks; no task is sent twice |
| the network is gone | `take` cannot revoke the key, so the laptop stays locked; run it again later |

## Real tries

Try 1, the limited key on one throwaway boat, about 1 cent: **passed all ten rows on 2026-12-16** (the five rights work; create, extend, wake and delete are refused, extend as `sandbox.update`; a revoked key is refused). To repeat it:

```
boat new --name keytest --type small --ttl 900
python skills/firstboat/scripts/fb_night.py keytest --boat keytest
```

It shows a table of 10 rows, every `pass` true, exit 0. If delete is NOT refused the boat is gone: stop, the design does not hold.

Try 2, one hour, one crew boat, about $0.09: **passed on 2026-12-16** with two tiny tasks, done in 3 minutes, with the laptop on. A whole night, long tasks and the stop at the end time were not tried. To repeat it:

1. Add task A (a small file and its test) and task B (waits on A, uses that file) with `fb_task.py add` (B with `--waits-on a`).
2. `/night-boat 1` (= `fb_night.py give --hours 1`). Wait for the line "You can close the laptop".
3. Check that `fb_watch.py` is refused (the watcher ended) and `fb_boat.py stop --boat boat-1` is refused with the lock text.
4. Switch off the network for an hour. Then `/ahoy` (= `fb_night.py take`).

It passes when:

- both commits are on `night/<date>` (`git log night/<date>`), each with proof exit 0 on the morning page;
- B ran on boat-1 and began from A's commit (`git merge-base --is-ancestor fb/a fb/b`);
- your own branch did not move (`git rev-parse main` as before);
- all boats are stopped (`fb_boat.py list`) and the key is refused;
- A, then B, can be landed (`fb_land.py check`, `land`) on your branch.

Second run: stop the night boat's own boat half way (Boat's console, or `boat stop <id>` with the laptop login). The crew boat must stop at its end time, and `take` must bring everything back.
