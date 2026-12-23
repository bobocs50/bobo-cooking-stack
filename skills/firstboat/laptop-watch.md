# Watch: sleep on the crew, wake on an event

`scripts/fc_watch.py` watches the open tasks without a model call. It exits only when something happened, and its exit is your wake-up, unless the supervision host's session handles the event (below). While it sleeps, you spend no tokens.

Exit codes: `0` `--once` finished. `2` bad arguments. `3` refused, another watcher holds the lock. `4` no `.firstclaude/crew.md`, one that is not UTF-8 (a UTF-16 file from PowerShell, a stray Latin-1 byte; the line says why), or no Tasks table, at start and while it runs (a `crew.md` that turns unreadable mid-watch ends it with exit 4 too), or an open row whose slug breaks the slug rule, named under `refused` (`--once` exits 4 too, after printing its sample): tell the user which file or row, and start the watcher again once it is fixed; `5` superseded by `--takeover`. `10` report. `11` stalled. `12` gone. `13` never-started. `14` no-tasks. `15` timeout. `16` pr. `17` dialog. `18` long-running. `19` low-memory. `20` note. `21` unread. `22` doorbell. `23` check.

## The hook starts it

`scripts/fc_autoarm.py`, a Stop hook ([launch.md](launch.md) "The watcher hook"), looks at the end of each of your turns. When a task is `sent` or `working`, or a `reported` row has a pull request URL in its PR cell, or a note waits in the mailbox, or a timer ([watch.md](watch.md) "The timers") has a reason to stay, and no watcher runs for that repo, it starts one, waits for its end and wakes you with the event, also when you are idle. You start nothing and restart nothing: handle the event, end your turn. The message begins with `firstboat: the watcher in <repo> ended with the event`, and the watcher's JSON line stands under it. Where a page says "start the watcher" or "restart the watcher", ending your turn does it.

- The supervision host takes the routine events first ([supervision.md](supervision.md)): `report`, `stalled`, `gone`, `never-started`, `long-running`, a `timeout` with slow tasks, and notes in the project's mailbox. `dialog`, `pr`, `low-memory`, `doorbell`, `unread`, `check`, a merge or an outcome the scripts report, and every event of a task with an open question or decision come to you. So does everything in the queue of a home ([secondmates.md](secondmates.md)): it has the plain watcher, without a host. What it did and what it leaves for you stands under `branch_outcomes` in the drain.
- One hook covers every project whose `crew.md` names you. An event in one project ends the watchers of the others for the length of your turn; what they had seen is in `watch-state.json`.
- A `timeout` with nothing in it starts the watcher again without waking you. One with `past_expected` or `prs_not_read` wakes you.
- A watcher that you started by hand and that still runs is left alone; its own end wakes you.
- `the watcher ... does not run (exit 4: ...)`: the hook tried and the watcher refused, for example a `crew.md` that is not UTF-8. It is said once. Exit codes above.

## Start it by hand

Only when the hook is not there (`fc_install.py install` prints `"watch_hook": "remind"` or `"guard": "off"`).

1. Start it after every dispatch, and again after every wake-up while any task is `sent` or `working`, or a `reported` row has a pull request URL in its PR cell. Use the Bash tool with `run_in_background: true` and this command, with absolute paths:

   ```
   python "<firstboat folder>/scripts/fc_watch.py" --repo "<repo root>"
   ```

2. Start one watcher per repo. A second start prints `{"event": "locked", "pid": ...}` and exits `3`. That means a watcher is already running; do nothing.
3. Do not wrap it in a loop, do not add `&`, do not poll its output. End your turn. The exit brings you back.
4. Defaults: a sample every 30 seconds (`--interval`), `stalled` after 15 quiet minutes (`--stall`), `never-started` after 5 (`--start-grace`), `long-running` after 20 busy minutes with no commit (`--long-running`, or the `long-running` row of `.firstclaude/config.md`; `0` switches it off), `low-memory` below 4 GB of free memory (`--low-memory`, or the `low-memory` row of `.firstclaude/config.md`; `0` switches it off), `timeout` after 120 (`--max-minutes`), a pull request checked at most every 120 seconds (`--pr-interval`). Change them only when the user asks.
5. To look without waiting: `python ".../fc_watch.py" --repo "<repo root>" --once`. It prints the current sample of every open task (HEAD, branch tip, dirty files, newest file time, report file, pid, minutes quiet, a declared wait under `wait`, the running watcher's pid), the reported rows with a pull request URL under `prs`, and writes nothing. Under `refused` it names the open rows it does not watch because their slug breaks the slug rule (letters, digits, `.`, `_`, `-`; for example a hand-typed `fix date`). Such a row was not written by `fc_task.py`, and nothing watches it: tell the user, who decides how to correct it. It does not call `gh`.

## What it samples

For every task in state `sent` or `working`: the worktree's HEAD, the tip of the task branch, a digest of `git status --porcelain`, the newest file time in the worktree (it skips `.git`, `node_modules`, virtual environments, build folders), whether `.firstclaude/reports/<slug>.md` exists, and whether the pid in `.firstclaude/pids/<slug>.json` is alive, if that file exists. A pid whose start time differs from the recorded `pid_token` belongs to another process and counts as dead. The row's State cell counts as a signal too: setting `sent` to `working` resets the quiet clock.

For every row in state `reported` whose PR cell holds a URL: `gh pr view <url> --json state`, at most once every `--pr-interval` seconds. Without `gh`, without a login or on any error that row is skipped for the sample; the watcher never fails on it, and the next `timeout` names it under `prs_not_read`.

A scout row (Kind `scout`) is never sampled as a worktree, whatever its Worktree and Branch cells say, so a cell that names the main checkout cannot make it stall on unrelated work. A scout can fire `report`, `gone` and `never-started`, never `stalled`.

## When it wakes you

The watcher prints one JSON line: `event`, `time`, `slugs`, and `evidence` per slug. If two different events hold in the same sample, the second is under `other`. Handle every slug named, then start the watcher again (step 1).

A wake-up says that something happened, not what is true now. Read the worktree before you act: `git -C "<worktree>" log --oneline -5` and `git -C "<worktree>" status --short`.

| Event | Meaning | Evidence | What you do next |
|---|---|---|---|
| `report` | A report file appeared or was rewritten (its modification time changed), a new commit is on the task branch (counted from the branch's fork point in its worktree, so a checkout of yours that lags `origin` fires nothing), or a sheet changed: an image the task's brief or report names by absolute path, written after the row's Time and after the minute of the dated section that names it (so the user's screenshot quoted in a `Fix sent back` section is not a sheet); a report file with a line `SHEET: none` lists no sheet. | `old_commit`, `new_commit`, `report_file`, `sheets` (`path`, `mtime`, `minutes_ago`; on every report while the task has one), `wait_cleared` (this report ended a declared wait) | Read the diff `old_commit..new_commit` (a scout: read the report file). Run the brief's proving command yourself, inside the task's worktree (`cd "<worktree>" && <command>`; a scout's from where its brief says), never from the main checkout. With `sheets`, do not wait for the proof or the crewmate's note: start the proof in the background, then in this same turn `fc_task.py state --slug <slug> --to reported --sheet <path> --shows "<the visible change>"` for each sheet (it opens them), but only when the task changes what the user sees and the sheet shows that change, else `--no-sheet` ([laptop.md](laptop.md) step 6.4), tell the user what each panel shows and give the push line, naming the proof that still runs; a proof that fails later sets the row back to `working` and goes to a crewmate as [laptop-landing.md](laptop-landing.md) step 5.8 says, because `reported` already freed the one that built it. Without `sheets`, when the proof holds and the note with the crewmate's report has arrived, `fc_task.py state --slug <slug> --to reported` ([laptop.md](laptop.md) step 6.4). If the commit is an intermediate one, leave the row and restart the watcher. If the proof fails, send the failing output to the same crewmate. |
| `stalled` | A `working` task changed nothing for `--stall` minutes, outside a declared wait. A user-opened crewmate has no pid record, so `gone` never fires for it; it is judged by its signs of life after the row's Time (its fill record's age, the newest commit on its branch, its newest uncommitted file, its report, the last write to its session transcript, which a busy scout without a worktree still makes): when every sign is older than `--stall`, `stalled` fires at once with each sign's age under `signs`. A fresh sign is never a stall, a declared wait wins, and a scout that reported is not stalled. | `minutes_quiet`, `repeat`, `head`, `dirty_files`, `wait_ended` (the task stalled after a declared wait that ended then), `log`, and the slow-task fields (below the table) | First "A slow task" below. `repeat` 1: send one nudge ([laptop.md](laptop.md) "A message to a crewmate"; "Any blocker on <slug>? Reply with a question or your report."). `repeat` 2 or more: do not nudge again. Tell the user to look at that terminal; a permission prompt waiting for a click is the usual cause. |
| `long-running` | A `working` task changed files within the last `--stall` minutes but made no commit and no report for `--long-running` minutes. It fires again after each further span. A declared wait holds it off. Exit 18. | `minutes_without_commit`, `repeat`, `minutes_since_change`, `head`, `dirty_files`, `files` (up to ten, newest first), `log` (the crewmate's newest session lines), `inspect` (from `repeat` 3), and the slow-task fields (below the table) | "A slow task" below, every time it fires. At `inspect`, look at its terminal with the user or take the task back. Restart the watcher. |
| `gone` | The recorded pid is dead, there is no report file written after the row's time and after the brief's last dated section (an older one, such as a promoted scout's or the one from before a `Fix sent back`, does not count), and `fc_launch.py stop` did not end it (no `stop_requested` in the record; a failed stop clears it). | `pid`, `minutes_quiet`, `ended`, `exit_code` (both null: the wrapper itself was killed, for example its terminal was closed) | Read the worktree; commits and uncommitted files are still there. Relaunch once without asking, also while the user is away, and tell the user in one line (`launch.md` "Relaunch"). Only when that relaunch fails or the task is gone a second time: offer the user a relaunch in the same worktree with the same brief, taking the task back, or dropping it. Three relaunches without progress stop. Never create a second worktree for the task. |
| `never-started` | A `sent` task changed nothing for `--start-grace` minutes. | `minutes_quiet`, `repeat` | A launched crewmate: run `fc_launch.py status` first. `alive`: a prompt most likely waits on its screen; tell the user once which tab (`fc-<slug>`) to look at, and do not relaunch. Not `alive`: relaunch it once, as for `gone`. A user-opened crewmate: `repeat` 1: check `ListAgents`, then resend the dispatch line once. `repeat` 2: do not resend. Tell the user that terminal has not picked the task up. |
| `pr` | The pull request of a `reported` row was merged or closed, or, while open, turned red (a failed, cancelled, timed-out or action-required check), ran into a conflict, or got changes requested. | `url`, `state` (`MERGED`, `CLOSED` or `OPEN`); with `OPEN` also `health` (`red`, `conflict` or `changes-requested`) and `failed_checks` (up to ten names) | `MERGED`: follow [laptop-landing.md](laptop-landing.md) step 8, "After landing". `CLOSED`: a decision for the user as [laptop-landing.md](laptop-landing.md) step 5.9 says (redo, reopen or drop, with its `decisions.md` row); clean nothing up before the answer. `OPEN`: the pull request needs a fix, as [laptop-landing.md](laptop-landing.md) step 5.9 says. Each URL fires once per state, and an open one once per bad kind (see below). |
| `doorbell` | A message in the crewmate's inbox is still unread 90 seconds after the last ring, and its session is not writing. Exit 22. | `crewmate`, `record`, `doorbell` | Send exactly the `doorbell` line to `crewmate` with `SendMessage`. Restart the watcher. Say nothing to the user. |
| `unread` | A message stays unread after three rings, or its session kept writing at two looks in a row, or its process has ended. Once per message. Exit 21. | `crewmate`, `record`, `reason` | Do not send the text again, it is there. Process ended: as for `gone`. Still writing: it reads the message when its turn ends. Silent: tell the user to look at that terminal. Restart the watcher. |
| `no-tasks` | No task is `sent` or `working`, no `reported` row has a pull request URL, no new note waits, and no timer ([watch.md](watch.md) "The timers") has a reason to stay. | none | Do not restart the watcher. Go on to landing or report to the user. |
| `check` | A timer the user switched on has something: an open decision that is old, a hold date, a task or Backlog item that stands still with no reason, a usage warning. Exit 23. | `lines` (no slugs); each line is a row in the wake queue already, and `keys` names those rows | [watch.md](watch.md) "The timers", by the words of each line |
| `timeout` | `--max-minutes` passed with nothing to report. | `minutes_watched`; `past_expected` (the tasks past the time said at dispatch) and `check` when there is one; `prs_not_read` (tasks whose pull request `gh` could not read at the last try) | With `past_expected`: "A slow task" below for each task named. With `prs_not_read`: run `gh auth status`; tell the user once, in one line, that merges and red checks go unnoticed until it works again (a login is theirs to do), and restart the watcher. Else restart the watcher and say nothing to the user. |
| `low-memory` | The machine has less free memory than the threshold. Once per drop: it fires again only after the memory was at least 1 GB above the threshold in between, also across a restart of the watcher. Last in order when several events hold. Every project's watcher fires it; act on the first. Exit 19. Not on macOS, whose free memory is not read. | no slugs; `free_gb`, `threshold_gb`, `check` | [laptop.md](laptop.md) step 6.10: run `fc_clean.py list`, stop what it names as left over from the crew's finished tasks, tell the user in one line. Restart the watcher. |
| `note` | A row that somebody else put into the wake queue and nobody was shown yet: a crewmate's or the user's note in the mailbox (`note`), a line of a secondmate (`signal`), a merge or an outcome the scripts report (`check`). Exit 20. Each row wakes once; it stays in the queue until you acknowledge it. It fires also while no task is open. | `rows` (`seq`, `kind`, `key`, the start of the text), `check` | The line is only the bell. Drain the queue, read the record it names and do what it asks: "started" sets the row to `working`, a report goes the way of [laptop.md](laptop.md) step 6.4, a question of step 6.5. Then reply and acknowledge ("The mailbox" below). |
| `dialog` | The crewmate's terminal shows a dialog only the user can answer: `fc_dialog.py` (the dialog hook) wrote `.firstclaude/dialogs/<slug>.json` after the task last went to its crewmate (also when you booked the row as `working` only after the dialog came up), and the session's transcript has not moved past it. Exit 17; it comes first when several events hold. Fires once per dialog. | `crewmate`, `type` (`permission_prompt`, `elicitation_dialog` or `agent_needs_input`), `message`, `minutes_waiting` | Tell the user at once, in its own message: which terminal, what it asks, your recommendation. Never answer it yourself. Restart the watcher. |

A report file older than the row's last state change (its Time cell, minute precision) is old news, for example the report of a scout that was promoted to a ship task or of a task sent back: it fires no `report` and does not hold off `stalled`. A new report file holds off `stalled` only until it has fired; after that a quiet task can stall again, so a crewmate that went quiet after its report while you sent a failing proof back is still caught.

A report fires again only when a new commit lands on the task branch, or the report file or a sheet is rewritten, so a task sent back for a fix can report again. A report file counts once it has been unchanged for the settle window, and after a report file fired, a rewrite fires again at most once per settle window. The window is 2 seconds or one `--interval`, whichever is longer (30 seconds by default). A crewmate that writes its report and then edits it within the window wakes you once; an edit after the window wakes you a second time.

After a deliberate `fc_launch.py stop` or a dead pid, the task fires no `stalled` and no `never-started` for that pid and that crewmate. When the row is `sent` or `working` again with a new pid in its record (a relaunch) or another name in its Crewmate cell, it is watched again as usual. A pid record that names another crewmate than the row does (the task was handed on) is ignored, whether that process was stopped or crashed.

`stalled` and `never-started` fire once per quiet stretch and then again only after another full limit without change, with `repeat` one higher. Any change in the task resets the count.

While `.firstclaude/away.md` exists, every "offer", "tell" and "ask" in this table becomes a held row in `decisions.md` ([ahoy.md](ahoy.md) steps 6.3 and 6.4); nothing is asked. When you do ask the user, the question gets its `decisions.md` row first ([laptop.md](laptop.md) step 6.6).

While a pull request is open, the watcher reads its health with the same `gh` call. A bad health wakes you once; it wakes you again when the pull request was ok in between, or when it turns to another bad kind (red, then a conflict: the fix is a different one, a rebase is not a test fix). The same kind staying bad, even with other failed checks, does not wake you again, unless the row was `working` for a fix in between and is `reported` again ([laptop-landing.md](laptop-landing.md) step 5.8). A `gh` error never wakes you and never counts as ok. The evidence then says `state: OPEN`, the `health` and up to ten `failed_checks` names. `--once` shows the last health it remembered, without asking `gh`.

An open pull request keeps the watcher alive: with only `reported` rows waiting on a pull request, it still ends with `timeout` every `--max-minutes`, so each open pull request costs one silent wake-up and restart per `--max-minutes` (two hours by default). While only pull requests are open, you may start the watcher with a larger `--max-minutes`, for example `600`.

A message the user types also wakes you while the watcher is still running. Handle it. Do not start a second watcher; if you try, the lock refuses it.

With `--mailbox` the watcher does not end with `no-tasks`: it waits for the next note. With `--home <folder>` in place of `--repo` it watches only the wake queue in that folder's `.firstclaude/`, for a secondmate's home ([secondmates.md](secondmates.md)) or a repo that is not set up yet; the hook does this by itself for a home.

## The wake queue

Each event the watcher fires is also one row in `.firstclaude/wake-queue.tsv` (time, number, kind, key, payload). The exit wakes you; the row stays until you say it is handled. A wake-up your chat lost is still in the queue.

1. On every wake-up, and first after `--takeover`: `fb_wake.py drain --actor captain --repo "<repo root>"`. It prints every row not yet handled and the open decisions. Handle each row by the table above.
2. After a row is handled, not before: `fb_wake.py ack --actor captain --repo "<repo root>" --seq <number>` (`--seq` again for more rows). An unacknowledged row comes back at the next drain.
3. A row that needs no action (`timeout`, a repeat) is acknowledged at once.
4. Another session on the same repo uses its own `--actor`. `--takeover` gives every shown row back, so the next drain shows them again.

## The mailbox

A message to you with `SendMessage` is a turn in your chat and is lost with it. So nobody messages you: crewmates, other sessions and the user leave a note, `fb_inbox.py note --repo "<repo root>" --source <name> <text>`. Every brief says so. A note is a file in `.firstclaude/inbox/` and one `note` row in the wake queue; the watcher wakes you for it (event `note`). A boat cannot reach this folder: its notes are its own `report.md` and `question.md`, which the boat watcher fetches and queues ([watch.md](watch.md)). While the supervision host runs, it looks for new notes every 10 seconds and answers those that the records answer; one that needs you or the user wakes you.

The same holds the other way: the record first, then the bell. Your answer is the reply below, never the text of a message. A crewmate that ended its turn does not see the reply by itself, so ring it with one `SendMessage` line that says only where to look. That bell and the line that hands over a brief are what `SendMessage` is for.

1. You find a note in the drain. Read it, handle it, then answer it once: `fb_inbox.py reply --repo "<repo root>" <id> <text>`. A second reply to the same note is refused. Then acknowledge the queue row, and ring the writer: "Your note <id> is answered, read the receipts." A "started" and a report that needs no answer get the reply "seen" and no bell. A crewmate that sends you a chat message all the same: handle it, and tell it once to use the mailbox.
2. `fb_inbox.py receipts --repo "<repo root>"` shows the notes without a reply and the replies, with `--after <number>` for only the newer ones. The writer of a note reads its answer there.
3. A note sent again with the same `--request-id` is the same note: nothing new is queued.
4. `fb_inbox.py status --repo "<repo root>"` answers "what is happening" from the files alone: it wakes nobody and calls nothing. Use it for a side question while a turn is busy.

## A slow task

`stalled` and `long-running` carry `check` (this rule in one line), `minutes_since_dispatch` (from the task's first History line), and, when the brief was written with `--expect-minutes`, `expected_minutes` and `past_expected`. On these two events, on a `timeout` with `past_expected`, and whenever a task runs clearly past the time said at dispatch, you find what makes it slow and make it faster, unasked. Restarting the watcher is not an answer (2026-12-15: three designers queued an hour for one browser, under a limit set when memory was short and long since recovered; `long-running` fired twice, and the user had to ask).

1. Read the worktree (`git -C "<worktree>" status --short`, the newest file times in `files`) and the crewmate's latest lines in `log`.
2. Name the bottleneck:
   - a queue for one browser or server;
   - a limit you set that no longer holds: measure it (free memory), never assume;
   - a rebuild per look;
   - a loop on one detail;
   - more rounds than the ask needs;
   - a wait on you or the user.
3. Remove it at once when it is yours to remove: lift the limit after measuring, settle the detail, ask for an interim result, hand an independent piece to an idle crewmate. A wait on the user goes to the user now.
4. `fc_task.py history --slug <slug> --line "slow: <cause>; changed: <what>"`, and tell the user in one line what was slow and what changed. Nothing to remove, the work is only long: the History line `slow: nothing to remove, <what you read>`, and no message.
5. Never drop a check, or a limit the user or the machine sets, to gain speed.

## A declared wait is not a stall

A crewmate that starts something long and will change nothing in its worktree meanwhile (a build, a full test run, a download) declares the wait. Until the wait ends, the watcher fires no `stalled` for that task. Everything else fires as usual: `report`, `gone`, `pr`.

What a crewmate does:

1. Before it starts the long step, one command, with firstboat's repo root (the checkout that holds `.firstclaude/`, not the task's worktree):

   ```
   python "<firstboat folder>/scripts/fc_wait.py" declare --repo "<repo root>" --slug <slug> --minutes <n> --reason "<what you wait on>"
   ```

   It writes `.firstclaude/waits/<slug>.json` and prints one JSON line with the end time. Nobody writes that file by hand. A second `declare` replaces the first, so a wait that takes longer is declared again.
2. `--minutes` is the crewmate's honest estimate. More than the cap is cut to the cap, and the answer says `"capped": true`. The cap is 60 minutes, or the `wait-cap` row (minutes) in `.firstclaude/config.md`.
3. When the long step is over it goes on working. It may end the wait at once with `fc_wait.py clear --repo "<repo root>" --slug <slug>`, and need not: the wait ends by itself.
4. A wait is for a step that runs by itself. A crewmate that needs an answer leaves firstboat a note; a question is never declared as a wait.

How a wait ends, whichever comes first:

- Its time passes. The stall clock starts at that moment, so `stalled` fires `--stall` minutes after the end of the wait, not at once.
- The task reports: a commit on the task branch or the report file, made after the declaration. The watcher removes the wait file and the `report` evidence carries `wait_cleared`. A commit or report file from before the declaration does not end it, so "commit, then declare, then run the tests" works.
- `fc_wait.py clear`. The stall clock starts at the clearing.

What you, firstboat, see:

- `--once`: the task's sample has `wait` with `reason`, `declared`, `until`, `capped`, `running` and `minutes_left`, or `null`. `wait_broken: true` marks a wait file the watcher could not read.
- `python ".../fc_wait.py" status --repo "<repo root>"`: every wait on file, running or ended, the cap, and the slugs with a broken file under `broken`.
- `events.log`: one `wait` line when the watcher first sees a declaration. It is a note, not a wake-up; the watcher never exits for a wait.
- A `stalled` after a wait carries `wait_ended`. A new declaration starts the `repeat` count again at 1, because a crewmate that declares a wait is alive.

A declared wait is not a message to the user and needs no answer from you. A broken wait file (not JSON, a time that is not a number, an end before its start, a start more than five minutes ahead of the clock) is ignored: the task is watched as if it had declared nothing, and the watcher does not crash on it. A wait on a `sent` row or a scout row changes nothing, because those rows never fire `stalled`.

Known limits. A wait holds off `stalled` only; the watcher does not check that the build or test run is still alive, so a step that died early is noticed at the end of the wait plus `--stall` minutes, at the latest after the cap. Commit times have whole seconds: a commit made in the same second as the declaration, just after it, does not end the wait; the wait then ends at its time.

## Waiting is silent

1. After you start the watcher, tell the user once what is running, then end the turn.
2. `timeout`, a `locked` refusal, an intermediate commit that passes no judgement, and a restart of the watcher are not messages to the user.
3. The user hears from you when a task is proven done, when a task needs their click or their decision, when a crewmate is gone, or when you made a slow task faster ("A slow task": one line, what was slow and what changed).

## What the watcher keeps

All under `.firstclaude/` in the repo:

- `events.log`: every event as one JSON line, appended, with `time` in local time as `YYYY-MM-DD HH:MM:SS`. Never truncated by the watcher. Three kinds of line are notes and never a wake-up: `state-reset`, `wait`, and `note` (for example a damaged `watch.lock` taken as stale and replaced). You act on none of them; read them when a wake-up seems to be missing.
- `wake-queue.tsv`, `wake-queue.seq`, `wake-claims.json`: the wake queue ([above](#the-wake-queue)), written by the watcher and `fb_wake.py`. Do not edit them. `inbox/`: the mailbox ([above](#the-mailbox)).
- `waits/<slug>.json`: a crewmate's declared wait, written by `fc_wait.py`. The watcher only reads it, and removes it when the task reports after the declaration. A file left over after its time is harmless; the next `declare` replaces it.
- `watch-state.json`: the last sample per task, when it last changed, and what was already reported. Because of it a restarted watcher does not fire the same commit, report file or dead pid twice, and quiet minutes keep counting across restarts. Do not edit it. Deleting it is safe: the next watcher reports commits that are ahead of the branch point once more. A damaged entry (a task's, or a pull request's under `_pr`) is reset for that slug with a `state-reset` line in `events.log`; the watcher does not crash on it, and that task's quiet clock starts again.
- Known limits. The event is written to `events.log` before `watch-state.json` is saved, so a watcher killed between the two fires that event once more on the next start; handle it as a repeat. A pull request closed, reopened and closed again fires `CLOSED` only the first time, so a reopened pull request is checked by hand. On a file system without hard links the lock file is created empty and then written, and a second watcher may in that moment read it as damaged; between a watcher's last read of a stale lock and its removal, another watcher may have replaced it, and the fresh lock is then removed. Both need two watchers starting within the same second; the loser exits `5` at its next sample.
- `autoarm.json`: which session and which hook process hold the watcher of this repo, written by `fc_autoarm.py`. Do not edit it.
- `watch.lock`: the running watcher's pid. Removed on exit. A lock whose pid is dead, or that was not touched for five sample intervals (at least 2 minutes), is stale and the next watcher replaces it. The lock is created whole in one step. If two watchers start at the same moment over a stale lock, both can run for up to one interval; the one that lost the lock then exits `5` and fires nothing.

The watcher reads the Tasks table of `crew.md` (the table under the heading `# Tasks`) by its header, case ignored: `Task` (the slug), `Kind`, `Crewmate`, `Worktree`, `Branch`, `State` and `PR`. A column it does not know, such as `Time`, is ignored; the order of the columns does not matter.

## When your own session ends

The watcher is a child of the hook, or of your session's background shell when you started it by hand. A `/exit` ended the hook and its watcher with it (seen on 2026-12-23 on Linux, Claude Code 2.1.357). Whether a watcher started by hand, or one on Windows, dies with the session is not verified; treat both cases as possible. Either way nothing is lost: what it saw is in `events.log`, and what it had already reported is in `watch-state.json`.

A restarted firstboat does this, in this order:

1. With the hook: nothing to start. At the end of your first turn it takes over from what the old session left. Without it: start the watcher with `--takeover` added to the command in step 1, in the background. If an old watcher survived, it exits with code `5` and fires nothing; nobody was listening to it. If none survived, the flag changes nothing.
2. Drain the wake queue ([above](#the-wake-queue)): every row not acknowledged is an event that may have been missed. Handle it by the table above. Then read `.firstclaude/events.log` as [laptop.md](laptop.md) step 8.2 says: take the newest History time as `YYYY-MM-DD HH:MM:00` and read every log line at or after it, for what the queue does not hold.
3. Continue with the restart step in `laptop.md`.

By hand, start the watcher first and read the log second. In the other order an old watcher could log an event between the two steps, and the new watcher would not repeat it.

## Dialogs

A crewmate stopped at a permission dialog or a question only the user can answer is invisible to you: `ListAgents` shows it as busy, the same as a crewmate at work. Two things tell you.

1. **The crewmate's note.** Every brief says: a dialog only the user can answer, the crewmate's own or one its subagent raised, goes to firstboat at once as a note of one line with what it asks and the choice it recommends (`fc_brief.py check` refuses a brief without that rule). Relay it to the user at once, in its own message: the terminal's name, the question and the recommendation. Never answer a permission dialog yourself. A question for the user is never a dialog in the crewmate's terminal: the brief forbids AskUserQuestion there, so the crewmate leaves you a note, you ask the user, and your reply names the user's choice word for word. What remains in a crewmate's terminal is the tool permission prompt Claude Code itself raises.
2. **The dialog hook.** A crewmate held at a dialog cannot leave that note until it is answered. Claude Code's `Notification` hook fires anyway (https://code.claude.com/docs/en/hooks, read 2026-12-09: `notification_type` `permission_prompt` once the user has not typed for about six seconds, `elicitation_dialog`, `agent_needs_input`; the input carries `session_id`, `transcript_path`, `message`). `scripts/fc_dialog.py` finds the session's open task as the after-compaction hook does (its pointer, a `sent` or `working` row naming it) and writes `.firstclaude/dialogs/<slug>.json`. The watcher fires `dialog` once per marker; `fc_board.py --health` shows the task as `waiting on the owner?` with what it asks. A dialog counts as answered once the session's transcript was written more than 2 seconds after the marker: an answered dialog lets the session go on. That is observed, not documented; Claude Code documents no event for an answered dialog. Without the hook only the crewmate's note remains, after the fact.

Install it with the other hooks (laptop.md step 1.8), at user level in `~/.claude/settings.json`, beside any existing `Notification` entries; never replace one:

```json
{"hooks": {"Notification": [
  {"matcher": "permission_prompt|elicitation_dialog|agent_needs_input",
   "hooks": [{"type": "command", "command": "python \"<firstboat folder>/scripts/fc_dialog.py\""}]}
]}}
```

Where `python --version` fails and `python3 --version` works (plain Ubuntu or Debian, macOS), write `python3` in place of `python` in that line. It writes only that marker, prints nothing, exits 0 on every input and never answers a dialog. `~/.claude/sessions/*.json` was checked as a signal and rejected: Claude Code does not document it, and its `status` field showed only `busy` and `idle` on this machine.
