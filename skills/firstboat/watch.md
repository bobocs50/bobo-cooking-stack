# Watch

`fb_watch.py` looks at every running boat twice a minute without a model call, moves the automatic stop of boats that work to one hour from now ([boats.md](boats.md) "Money"), and exits when you are needed. One watcher for all boats, in the background; a second one is refused (exit 3).

**The hook starts it, not you.** `scripts/fc_autoarm.py`, a Stop hook ([launch.md](launch.md) "The watcher hook"), looks at the end of each of your turns. When a task with a boat is open, or a timer has a reason to stay ("The timers" below), and no watcher runs, it starts one, waits for its end and wakes you with the event, also when you are idle. So you end your turn, and that is all. The message begins with `firstboat: the watcher ended with the event` and holds the JSON line below. Handle it and end your turn; the next watcher starts by itself. A quiet timeout never reaches you.

**The supervision host takes the routine events first** ([supervision.md](supervision.md)): `report`, `gone`, `stopped`, `stalled`, `unreachable`, `login`, `usedup`, `refused`, `blocked`, `told`. You see the event itself only when it is not routine (`question`, `limit`, `unread`, `check`, a task with an open decision) or the host could not handle it. Otherwise you get its outcome: nothing for a routine one, a `supervision-host: branch-outcome:` line for one that needs you. The table below is for both of you.

The hook knows you as the session that ran `fb_task.py` or `fb_crew.py` last. After a restart of your session, run `fb_task.py board`: the hook then takes over at the end of that turn and tells again what was not handled.

Start it by hand only when the hook is not there (`fc_install.py install` prints `"watch_hook": "remind"` or `"guard": "off"`): `fb_watch.py` in the background after each dispatch and after each wake-up while a task is open, and `--takeover` after a restart of your session (it also tells again what was not handled and gives the queue's rows back, see "The wake queue"). "Start it again" in the table below is meant for that case; with the hook, end your turn.

It also watches the laptop's Copilots in the same sample ([copilot.md](copilot.md) "A Copilot as a crewmate"): their names stand under `copilots`, never under `boats`. It prints one JSON line: `event`, `boats`, `evidence`, and under `other` what else holds at the same moment. Handle all of them. What it says happened may have changed since: look (`fb_crew.py look --boat <boat>`; a stopped boat cannot be looked at) before you act.

| Exit | Event | What you do |
|---|---|---|
| 10 | `report`: the crewmate says it is done. The watcher has fetched it already, as `fb_crew.py fetch` does, and stopped the boat | Read `evidence` of each boat, also under `other`. `"fetched": true`: `commit`, `branch` and `report` (the path) are there, go on at [landing.md](landing.md) step 2; `"stopped": false` has its reason in `why_running`. `"fetched": false`: `refused` is the refusal word for word (`hint` when it has one), the boat runs on: [landing.md](landing.md) step 1. A Copilot (`copilots`): [copilot.md](copilot.md) |
| 11 | `question` | [SKILL.md](SKILL.md) step 4.2 |
| 12 | `gone`: the boat vanished, or Claude ended on it | Boat still there: `fb_crew.py restart --boat <boat>`, once. Boat vanished: its commits since the last fetch are lost; `fb_task.py state --task <name> --to waiting --note "boat lost"` (also from `question`), tell the user. If work of this task was fetched before, the branch `fb/<name>` exists in the project and would make the next fetch refuse the new boat's work as someone else's: first `git -C "<project>" branch -m fb/<name> fb/<name>-lost-1`. Then send it again. What was fetched before stays in the project under `refs/firstboat/<name>.<commit>` once the new work is fetched |
| 13 | `stopped`: the boat stopped by itself (the stop after a fetch is no event) | Its files are safe. Task still `sent`, `working` or `question`: `fb_boat.py resume --boat <boat>`, then `fb_crew.py restart --boat <boat>`. Waiting for the user: leave it |
| 14 | `stalled`: a dialog is on the screen (told about half a minute after it opened, `dialog` in `evidence`), or nothing changed for 15 minutes | Read `evidence`. A dialog on the screen: tell the user at once what it asks, with your recommendation, and how to answer it ("A dialog for the user" below). Claude idle with no report: one line: `fb_crew.py tell --boat <boat> --text "Are you blocked? If so write question.md."` The second time: tell the user |
| 15 | `unreachable`: no answer for five looks | `"network": true`: the laptop is offline, start the watcher again. Otherwise the boat itself hangs: `fb_boat.py sync`; if it still runs and `fb_crew.py look` gets no answer, tell the user: it is not renewed, stops by itself and keeps its files |
| 16 | `limit`: a renewal was refused for money | Tell the user which boats stop and when, and ask for a new limit. Their files stay |
| 19 | `login`: Claude's account was refused on this boat | Tell the user what `say` says, then "A refused login" below |
| 20 | `usedup`: the boat's own Claude printed that a model's limit is used up (`line` in `evidence`) | Restart it on the next model at once, Fable by Opus, Opus by Sonnet, and say so in the report: `fb_task.py` keeps the model with the task, so `fb_task.py model --task <name> --to <next>`, then restart as for exit 12. Tell the user in one line |
| 22, 23 | `refused`, `blocked`: a Copilot's request was refused, or its turn kept ending on refusals | [copilot.md](copilot.md) "When a request is refused" |
| 21 | `told`: the owner typed a message to a boat in the live view, and it arrived there (`messages` in `evidence`) | Nothing to send: the boat has it. `fb_task.py told` marks it read (the board shows it until then); it stands in the task's brief under "The owner told the boat directly", so check the report against it too. Tell the user in one line that you saw it |
| 24 | `unread`: a message to the crewmate still lies unhandled in its inbox. `reason` says why: rung three times without an answer, its Claude busy, or its Claude ended | Do not send the text again, it is there. Claude ended: `fb_crew.py restart --boat <boat>`, once. Busy or silent: `fb_crew.py read --boat <boat>`; a long turn reads it at its end, a dialog or a refused login goes to the user. It is told once per message |
| 25 | `check`: a timer of yours found something (`lines` in `evidence`; each line is its own row in the wake queue, with key and payload) | "The timers" below, by the words of each line |
| 17 | `timeout` | Start it again. No message |
| 18 | `nothing` to watch | Go on with landing, or report |
| 3 | another watcher runs | Nothing if you know it runs. If you stopped it or lost it: `--takeover` |
| 4 | the state file cannot be read. The hook says it once: `the watcher does not run (exit 4: ...)` | [boats.md](boats.md) exit 4 |
| 5 | another watcher took over | If you did not start it, another session took over: tell the user. Otherwise nothing |

## The dialog that is accepted by itself

One dialog of Claude Code is answered without you: the confirmation of a dynamic workflow ("Dynamic workflows can use a lot of tokens", `1. Yes, run it`). The owner's words for it are "always auto accept". Normally it does not come at all, because each start and restart of a boat's Claude gives it the setting that this Yes would save. When it comes all the same, the watcher presses Enter once, only while the cursor stands on option 1, and looks that the dialog is gone. Then it writes `accepted` with the boat and the dialog's name to `events.log`, and one routine line that your next drain shows under `branch_outcomes`. That is no exit and no wake-up. Say nothing about it unless the user asks.

It never presses twice for one dialog. When the dialog stays after the key, or the cursor stands on another option, it goes to the owner like every other dialog.

Every other dialog goes to the owner: a permission question for a command, a login, the trust question for an unknown folder, a question of the crewmate, and every dialog that firstboat does not know. What is accepted is the table `ACCEPTED` in `scripts/fb_crew.py`, one row for each dialog. Add a row only on the owner's words. While the night boat is on duty no watcher runs, and there only the setting keeps the dialog away.

## A dialog for the user

The live window cannot answer a dialog: its input line sends only text, and it refuses that while a dialog is open. The terminal that shows Claude on the boat's desktop cannot either. It is attached read only, so tmux throws each key away. This is the way:

1. `fb_boat.py view --boat <boat>` opens the boat's desktop in the user's browser.
2. The user opens a new terminal on that desktop, or on Boat's own web page. It goes to that boat's Claude by itself and takes keys.
3. The user presses the key that answers the dialog. Ctrl-B, then D leaves Claude without stopping it.

Never answer it yourself. The event comes once for each dialog, and again after every 15 minutes in which it still stands there.

## The wake queue

Every event the watcher prints is also one row in a queue on disk (`wake-queue.tsv` in the boats' folder), with a number. Your chat can lose a wake-up (a compaction, a restart); the queue cannot. A row leaves it only when you say you handled it.

1. On every wake-up, and first after a restart: `fb_wake.py drain --boats --actor captain`. It prints every row not yet handled, and the open decisions. Handle the rows, oldest first, by the table above. `branch_outcomes` is what the supervision host leaves for you ([supervision.md](supervision.md)).
2. After you handled a row, not before: `fb_wake.py ack --boats --actor captain --seq <number>`. Repeat `--seq` for several rows. A row you did not acknowledge comes back at the next drain. A `note` row from `away-supervisor` holds what the user hears when they return: leave it, `fb_afk_return.py` shows it.
3. A row whose event needs no action (a `timeout`, a repeat) is acknowledged at once.
4. Notes from crewmates and other sessions arrive in the repo's own queue, not in this one: [laptop-watch.md](laptop-watch.md) "The mailbox". The only note here is the one from `away-supervisor` (point 2).
5. A second session that supervises the same crew (the night boat, the supervision host as `host`) uses its own name as `--actor`; rows shown to you are not shown to it. `fb_wake.py release --boats` gives every shown row back, and `--takeover` does it for you.

## The timers

Three things the watcher does by the clock, for the boats and for every laptop project. They come from [firstmate](https://github.com/kunchenguid/firstmate) and each one is off until its file is in `~/.claude/firstboat/config/`. Write or remove a file only on the user's words; nothing has to be restarted.

| File | What it switches on |
|---|---|
| `progress-sweep` (empty) | Every 10 minutes, up to 2 hours apart while all is well, a look for tasks that stand still with no reason (`fb_progress_sweep.py`) |
| `open-decision-reminders` (empty) | A decision open for 30 minutes is told again, then after 30 minutes, 1, 2 and every 4 hours. A hold in `data/backlog.md` with a date is told on that date (`fb_watch_ticks.py`) |
| `usage-warner` (one `<window>:<percent>` per line, such as `five_hour:80`, `seven_day:90` or `model:fable:90`) | One warning when that much of the window is used, and again only after it was below. Needs `quota-axi` (npm) on this machine; without it only a limit that a boat's Claude reported counts, and the board says that nothing is read (`fb_usage_warner.py`) |

With one of the first two files the watcher also stays while no boat runs, as long as a task is unfinished or a decision is open.

| Line | What you do |
|---|---|
| `progress-orphan <task> <reason>` | Give the task what it lacks in this turn, then look at the whole board for more: one line can stand for several (`+2 more`; the queue has them all). `queued-ready`: dispatch it. `worker-dead`, `no-task-record`: exit 12 above. `worker-dead-after-done`, `ready-to-land`, `finished-needs-landing-call`: [landing.md](landing.md), or ask the user for the yes. `terminal-needs-decision`: answer the question or put it to the user. `stopped-parked`: a dialog waits for the user. `blocked-by-dropped`: ask the user what becomes of it. A refused cleanup or landing is never forced to make the line go away |
| `open decision overdue: <task> key=<key> age=<seconds>s` | Put the decision to the user again, shortly, with your recommendation. `key=question`: the crewmate's question is still yours to answer |
| `captain hold <task> recheck due <date>` | The date the user named is here: ask them |
| `usage-warner: <window> at <n>%` | Tell the user in one line. Nothing is stopped or slowed for it |
| `usage-warner: quota-axi ...`, `... failed: ...` | A timer cannot do its work: tell the user once what is missing |

An orphan that stays one is told again at each look. A warning about usage also stands on top of `fb_task.py board` until the window is below again.

## A refused login

`fb_boat.py` only sees that a login file is there, not that it expired. So the first sign is this event, and every boat from the same template can have the same fault. No boat is deleted for it.

1. Dispatch nothing new until the user has signed in.
2. A running boat: `fb_boat.py view --boat <boat>`, and the user types `/login` in a new terminal there (the one that shows Claude only looks). When they say it is done: `fb_crew.py tell --boat <boat> --text "You are signed in again. Read ~/firstboat/brief.md and go on."`
3. A stopped boat: `fb_boat.py resume --boat <boat>`, then `fb_crew.py restart --boat <boat>` (`view` needs its session), then as in 2.
4. A boat with an open question: sign in first, then `fb_crew.py answer`.
5. The template: make it again ([boats.md](boats.md) "The template"). Boats that exist keep their own login, so each one needs 2 or 3.

The event comes again after each new refusal. It reads the last line Claude wrote, so a crewmate that ends its turn with those very words gives a false alarm: look first.

## Good to know

- A message to a boat, from `tell` or `base`, does not depend on how narrow its pane in the live window is ([SKILL.md](SKILL.md) step 4.4). `could not be cleared` means that nothing was sent: `fb_crew.py read --boat <boat>`, then the same command again.
- Only a boat where Claude is seen at work is renewed: a running turn, or helpers in the background that still change something. One that is idle, asked or is done stops by itself when its time is up, and keeps its files: within the hour, or within the hours of the order (`--hours 10`: up to 10). That is meant. A boat whose finished work is fetched is stopped by the fetch, and the watcher makes that fetch itself when it sees a new report, before it exits: no session has to be awake for it. It waits up to 2 minutes for the end of the crewmate's turn first; a boat where Claude still works after that is fetched and runs on (`why_running`). A refused fetch is not tried again by itself: only a report with a new text, or `--takeover`, brings the next try.
- The watcher also does the housekeeping ([boats.md](boats.md) "Housekeeping"): a boat whose task is over and that holds nothing unfetched is deleted at its next look, with one line in `events.log` and no event. A boat that has to stay is looked at again every 10 minutes.
- Waiting is silent: a timeout or a restart of the watcher is no message to the user.
- The watcher runs inside your session, as a child of the hook or of your background shell. If the laptop sleeps or closes, the crew works on until the automatic stop, and nothing is lost.
