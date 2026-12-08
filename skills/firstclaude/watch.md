# Watch: sleep on the crew, wake on an event

`scripts/fc_watch.py` watches the open tasks without a model call. It runs as a background command and exits only when a task needs you. A background command that exits re-invokes your session, so its exit is your wake-up. While it sleeps, you spend no tokens.

Exit codes: `0` `--once` or `--guard` finished. `2` bad arguments. `3` refused, another watcher holds the lock. `4` no `.firstclaude/crew.md` or no Tasks table. `5` superseded by `--takeover`. `10` report. `11` stalled. `12` gone. `13` never-started. `14` no-tasks. `15` timeout.

## Start it

1. Start it after every dispatch, and again after every wake-up while any task is `sent` or `working`. Use the Bash tool with `run_in_background: true` and this command, with absolute paths:

   ```
   python "<this skill's folder>/scripts/fc_watch.py" --repo "<repo root>"
   ```

2. Start one watcher per repo. A second start prints `{"event": "locked", "pid": ...}` and exits `3`. That means a watcher is already running; do nothing.
3. Do not wrap it in a loop, do not add `&`, do not poll its output. End your turn. The exit brings you back.
4. Defaults: a sample every 30 seconds (`--interval`), `stalled` after 15 quiet minutes (`--stall`), `never-started` after 5 (`--start-grace`), `timeout` after 120 (`--max-minutes`). Change them only when the user asks.
5. To look without waiting: `python ".../fc_watch.py" --repo "<repo root>" --once`. It prints the current sample of every open task (HEAD, branch tip, dirty files, newest file time, report file, pid, minutes quiet, the running watcher's pid) and writes nothing.

## What it samples

For every task in state `sent` or `working`: the worktree's HEAD, the tip of the task branch, a digest of `git status --porcelain`, the newest file time in the worktree (it skips `.git`, `node_modules`, virtual environments, build folders), whether `.firstclaude/reports/<slug>.md` exists, and whether the pid in `.firstclaude/pids/<slug>.json` is alive, if that file exists. A pid whose start time differs from the recorded `pid_token` belongs to another process and counts as dead. The row's State cell counts as a signal too: setting `sent` to `working` resets the quiet clock.

A task without a worktree (a read-only scout) has nothing to go quiet on. It can fire `report`, `gone` and `never-started`, never `stalled`.

## When it wakes you

The watcher prints one JSON line: `event`, `time`, `slugs`, and `evidence` per slug. If two different events hold in the same sample, the second is under `other`. Handle every slug named, then start the watcher again (step 1).

A wake-up says that something happened, not what is true now. Read the worktree before you act: `git -C <worktree> log --oneline -5` and `git -C <worktree> status --short`.

| Event | Meaning | Evidence | What you do next |
|---|---|---|---|
| `report` | A report file appeared or was rewritten (its modification time changed), or a new commit is on the task branch. | `old_commit`, `new_commit`, `report_file` | Read the diff `old_commit..new_commit` (a scout: read the report file). Run the brief's proving command yourself. If it holds and the crewmate's report has arrived, set the row to `reported`. If the commit is an intermediate one, leave the row and restart the watcher. If the proof fails, send the failing output to the same crewmate. |
| `stalled` | A `working` task changed nothing for `--stall` minutes. | `minutes_quiet`, `repeat`, `head`, `dirty_files` | Read the worktree. `repeat` 1: send one nudge with `SendMessage` ("Any blocker on <slug>? Reply with a question or your report."). `repeat` 2 or more: do not nudge again. Tell the user to look at that terminal; a permission prompt waiting for a click is the usual cause. |
| `gone` | The recorded pid is dead, there is no report file, and `fc_launch.py stop` did not end it (no `stop_requested` in the record). | `pid`, `minutes_quiet`, `ended`, `exit_code` (both null: the wrapper itself was killed, for example its terminal was closed) | Read the worktree; commits and uncommitted files are still there. Offer the user a relaunch in the same worktree with the same brief (see `launch.md`), or taking the task back, or dropping it. Never create a second worktree for the task. |
| `never-started` | A `sent` task changed nothing for `--start-grace` minutes. | `minutes_quiet`, `repeat` | `repeat` 1: check `ListAgents`, then resend the dispatch line once. `repeat` 2: do not resend. Tell the user that terminal has not picked the task up. |
| `no-tasks` | No task is `sent` or `working`. | none | Do not restart the watcher. Go on to landing or report to the user. |
| `timeout` | `--max-minutes` passed with nothing to report. | `minutes_watched` | Restart the watcher. Say nothing to the user. |

A report fires again only when a new commit lands on the task branch or the report file is rewritten, so a task sent back for a fix can report again.

`stalled` and `never-started` fire once per quiet stretch and then again only after another full limit without change, with `repeat` one higher. Any change in the task resets the count.

A message from a crewmate also wakes you while the watcher is still running. Handle the message. Do not start a second watcher; if you try, the lock refuses it.

## Waiting is silent

1. After you start the watcher, tell the user once what is running, then end the turn.
2. `timeout`, a `locked` refusal, an intermediate commit that passes no judgement, and a restart of the watcher are not messages to the user.
3. The user hears from you when a task is proven done, when a task needs their click or their decision, or when a crewmate is gone.

## What the watcher keeps

All under `.firstclaude/` in the repo:

- `events.log`: every event as one JSON line with its time, appended. Never truncated by the watcher.
- `watch-state.json`: the last sample per task, when it last changed, and what was already reported. Because of it a restarted watcher does not fire the same commit, report file or dead pid twice, and quiet minutes keep counting across restarts. Do not edit it. Deleting it is safe: the next watcher reports commits that are ahead of the branch point once more.
- `watch.lock`: the running watcher's pid. Removed on exit. A lock whose pid is dead, or that was not touched for five sample intervals (at least 2 minutes), is stale and the next watcher replaces it. The lock is created whole in one step. If two watchers start at the same moment over a stale lock, both can run for up to one interval; the one that lost the lock then exits `5` and fires nothing.

## When your own session ends

The watcher is a child of your session's background shell. Whether it dies with the session is not verified (it would take ending a real session); treat both cases as possible. Either way nothing is lost: what it saw is in `events.log`, and what it had already reported is in `watch-state.json`.

A restarted first mate does this, in this order:

1. Start the watcher with `--takeover` added to the command in step 1, in the background. If an old watcher survived, it exits with code `5` and fires nothing; nobody was listening to it. If none survived, the flag changes nothing.
2. Read `.firstclaude/events.log` from the last line you can account for (the Time cells in `crew.md` tell you when you last acted). Every later event was missed: handle it by the table above.
3. Continue with the restart step in `SKILL.md`.

Start the watcher first and read the log second. In the other order an old watcher could log an event between the two steps, and the new watcher would not repeat it.

## Turn-end guard (optional, the user installs it)

Without a watcher, nothing wakes you. This guard warns at the end of a turn when tasks are open and no watcher is alive. It is a Claude Code Stop hook. Offer it; do not install it without the user's word.

The user adds this to `.claude/settings.local.json` in the repo (or merges it into an existing `hooks` block):

```json
{
  "hooks": {
    "Stop": [
      { "hooks": [ { "type": "command", "command": "python \"<this skill's folder>/scripts/fc_watch.py\" --guard --repo \"<repo root>\"" } ] }
    ]
  }
}
```

`--guard` looks for `.firstclaude/crew.md` in `--repo` or a folder above it. With open tasks and no live watcher it prints `{"systemMessage": "..."}` naming the tasks and exits `0`. In every other case it prints nothing. It only warns: it never blocks the turn and never starts a watcher itself. When you see the warning, start the watcher (step 1).
