# The supervision host

Most events need no word from you: a boat that stopped, a crewmate that stalled, a note with an easy question. A second, headless Claude session handles those, so that your chat is woken only for what needs you or the user. It is on by default. It follows firstmate's supervision host (MIT, [THIRD_PARTY.md](THIRD_PARTY.md)).

You start nothing. The Stop hook ([launch.md](launch.md) "The watcher hook") runs `scripts/fc_supervision_host.py` in the place of the watcher. The host runs the watcher itself. At each event it starts the next watcher first, then gives the event to one turn of its session (`claude -p`, at most 20 minutes, only Bash and Read, and Bash only for twelve of firstboat's scripts).

## Who gets which event

| Event | The user is here | The user is away (`/afk`) |
|---|---|---|
| `report`, `gone`, `stopped`, `stalled`, `never-started`, `long-running`, `unreachable`, `login`, `usedup`, `refused`, `blocked`, `told` | the session | the session |
| a note in a project's mailbox | the session | the session |
| a `timeout` with tasks past their time | the session | the session |
| `question`, `dialog`, any event of a task with an open question or decision | you | the session, which only reports it |
| `pr`, `limit`, `low-memory`, `check`, a merge or an outcome the scripts report, a `timeout` with a pull request that could not be read | you | the session, which only reports it |
| `doorbell`, `unread` | you | you |
| everything in the queue of a home: a second mate's line, a message to a second mate ([secondmates.md](secondmates.md)) | you | you |
| an event that names no known task, or a queue that cannot be read | you | you |

One event with a part that is yours comes to you whole. The note from `away-supervisor` goes to nobody: the return brief shows it. `doorbell` and `unread` are always yours, because a ring takes `SendMessage`, which the session does not have.

The session does what [watch.md](watch.md) and [laptop-watch.md](laptop-watch.md) say for a routine event, through the same scripts: it looks, nudges, resumes, restarts, moves a crewmate to the next model, looks whether a login works again, answers a note from the records. The scripts refuse it everything else: it never checks, merges or lands, never starts a boat, a crewmate or a task, never answers a question or a decision, never stops or deletes a boat, and never talks to the user.

## What reaches you

The session records one outcome for each event, `routine` or `captain`.

1. **Routine**: you are not woken. Your next drain lists it once, under `branch_outcomes`, `routine`. Say nothing about it unless the user asks.
2. **Captain**: a report that is ready, a question, a login, a failure that stayed. You are woken with a line that begins `supervision-host: branch-outcome:`. Drain the queue it names (`fb_wake.py drain --actor captain`, with `--boats` or `--repo`). For each row under `branch_outcomes`, `captain`: look at the task first, because the row says what was true when it was written. Then go on as the event's page says; a `report` goes on at [landing.md](landing.md) or [laptop-landing.md](laptop-landing.md). When all of them are handled, run the command under `acknowledge`. A row you do not acknowledge comes back at the next drain.
3. **An event it could not handle**: the watcher's own line comes to you, with a `supervision-host:` line under it that says why. The event is yours, as if there were no host.
4. `supervision-host: cycle boundary`: the host ends itself after 7.5 hours. No message to the user; end your turn, and it starts again.
5. `the captain returned while the away session was handling this wake`: tell the user the outcomes listed under it, beside the return brief.

After two engine errors in a row the session pauses for 5 minutes, and longer after each further one (at most an hour). Every event comes to you in that time. You are told once.

## Two sessions, one task

Before the session changes a task, it takes the lease of the task (`fc_lease.py`), and your scripts refuse to change the task until it is given back. A refusal with `lease` in it means that the session works on that task right now: wait a moment and run the command again. Its leases end with its turn. Never go around the refusal.

## What it knows of the user's words

Two more hooks (`scripts/fc_host_mirror.py`, at each message of the user and at each of your turn ends) copy what the user types and your last answer to `.host-mirror.jsonl` in firstboat's folder. Things that look like a login are blanked out. The session reads the new part at each event, so a standing order such as "ask me before you restart the parser" binds it too. When it cannot read them, it does not judge: the event comes to you. The words never leave the laptop except to Claude itself.

## Switching

- Off: an empty file `supervision-host-off` in firstboat's folder (`$FIRSTBOAT_HOME`, else `<config dir>/firstboat`). From the next turn end on, the plain watcher runs and every event comes to you. On again: delete the file.
- Another model: a file `supervision-host` there with one line, `claude <model>`. Without it: `claude sonnet`.
- An order for the session alone: a file `branch-prompt-include.md` there. Its text is added to the prompt at the next new conversation.

It does not run, and every event comes to you, when `claude` is not on PATH, when this session does not hold firstboat's session lock, and with the plain guard ("Claude Code older than 2.1.287" in [launch.md](launch.md)).

## When something looks wrong

`.supervision-host.log`, beside the queue it belongs to, has one line for each event: `handled`, `failed`, `to-main` or `pass-through`, with the reason and the cost. `fc_branch_outcome.py list --boats` (or `--repo <root>`) prints the outcomes.
