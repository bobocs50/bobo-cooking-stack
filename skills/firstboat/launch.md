# Launch: firstboat starts, stops and relaunches a crewmate

Script: `scripts/fc_launch.py` (Python 3, standard library, one file). Run it from the repo root, so that `.firstclaude/` is the state folder, or from any folder with `--repo "<repo root>"`, which uses `<repo root>/.firstclaude/`; `--state <path to .firstclaude>` names the state folder itself. A firstboat session that works for several projects always passes `--repo` ([projects.md](projects.md) step 1.4).

Every subcommand prints one JSON line. Exit codes:

| Code | Meaning |
|---|---|
| 0 | Done. For `status`, read the `state` field: `alive`, `gone` or `unknown`. |
| 2 | Bad input or refused: worktree or brief missing, bad slug or session name, refused permission mode, refused command (see Permission mode). Nothing was launched. |
| 3 | No terminal could be opened. Nothing was launched. |
| 4 | A terminal command ran, but the session never checked in, or it ended within 2 seconds of checking in. Launch unconfirmed. |
| 5 | No pid record for this slug. |
| 6 | Stop failed, or the record holds no pid to stop. |
| 7 | The slug already has a live session or a launch in flight, is recorded with another worktree, or a newer launch took this one's place. |
| 8 | `spawn`: a crewmate of that name already holds another open task (the line names it), or its present pointer cannot be checked. Nothing was launched. |
| 9 | `spawn`, `relaunch`: the launch cap is reached (the line names the launched crewmates alive), or no cap is set (no `Launch up to` line, or `0`). Nothing was launched. `--allow-once` launches this one anyway; pass it only on the user's word for this launch. |
| 10 | `spawn`, `relaunch`: the worktree could not be registered as trusted (the line says why). Nothing was launched, and `relaunch` did not stop the live session. |

Only exit 0 with `"launched": true` is a launch. On any other result, say what the JSON line says. Never report a crewmate as started without it.

## Two kinds of crewmate

In step 1 the user chooses, per crew or per crewmate:

- **Opened by the user, the default.** A terminal the user already has open. These are the crew and come first: while one is free, a task goes to it and you open nothing. You reach it with `SendMessage` and never start or stop it, and you never ask the user to /clear it: Claude Code compacts it when it fills, and the after-compaction hook and the brief's re-read rule bring it back to its task ([compaction.md](compaction.md)). This file does not apply to it.
- **Launched by you, the exception.** A new visible terminal that you open with `spawn`, only when the user has no terminal open, when the user asks for more hands, or when every user-opened crewmate is busy and `Launch up to <N>` allows one ([laptop.md](laptop.md) step 1.5). You may stop and relaunch it. It serves one task: a fix or follow-up of that task goes back to it while it is alive, a new task never does. When the task has landed or was dropped you close it with `stop` as part of the cleanup. `spawn` writes its Crew row, Opened `launched`, at a confirmed launch (`crew_note` in its JSON says when that failed; the launch still counts).

Ask once, as an option, whether you may launch terminals when every crewmate is busy, how many at once, and which permission mode they start in ([laptop.md](laptop.md) step 1.5). That cap is the line `Launch up to <N>` under the Crew table; `0`, the default, means never, and more tasks wait in the Backlog. `spawn` and `relaunch` keep to it themselves: they count the launched crewmates alive now (in every registered project with the one global crew) and a launch still starting (a record under 60 seconds old without a pid yet), not counting the task's own slug, and refuse with exit 9. A pid record of another slug that cannot be read counts as alive and is named under `unreadable`; a repo `crew.md` that cannot be read is also exit 9, never a fall-back to the global crew and its cap. What you cannot do in a launched terminal: answer its permission prompts (the user clicks them in that tab) or change its mode once it runs; it starts in the user's default mode unless `launch-mode` in `config.md` names one. It counts launched terminals that are alive now (`status` says `alive`) or still starting, not tasks: one closed after its pull request opened (Stop, step 1) frees its place. A launched crewmate's row gets `launched` in the Opened column of the Crew table in `crew.md` when its "started" arrives (`user` for one the user opened), so a restart knows which rows you may stop. Never run `stop` on a terminal the user opened; it has no pid record, and the script refuses.

## Start a crewmate

Launching is how a task gets done sooner when every crewmate is busy and the user allowed it; firstboat never does the task itself instead ([laptop.md](laptop.md), the rule at the top).

1. The worktree exists (step 3) and the brief is written (step 4). `spawn` does not create either. A launched scout needs a worktree too (laptop.md step 3.2): `spawn` opens the terminal in it.
2. Run:
   ```
   python <skill>/scripts/fc_launch.py spawn --worktree <abs worktree> --slug <slug> --brief <abs brief path>
   ```
   Optional: `--name <session name>` (default `fc-<slug>`). The name follows the slug's rule: letters, digits, `.`, `_`, `-`, at most 64, not starting with `-`; any other is refused with exit 2.
3. Read the JSON line. `"launched": true` with a `pid`: a terminal is open in the worktree and `claude` was started in it and was still running 2 seconds after it checked in. A session that ends at once (a refused flag, a bad mode) gives exit 4 with a first prompt that says to read and follow the brief and to leave the note "started".
4. Add the task's row in `sent` with `fc_task.py add --crewmate fc-<slug>` ([laptop.md](laptop.md) step 5.4); `state --to working` when its note "started" arrives, as for any crewmate. `spawn` has already written the pointer `~/.claude/firstclaude/crew/<name>.json`, keyed by its `--name` (default `fc-<slug>`), once the launch was confirmed; its JSON names it under `pointer` ([compaction.md](compaction.md)). Exit 8 means that name holds another open task, or its present pointer cannot be checked: nothing was launched. Claude Code passes that name to the after-compaction hook as `session_title`.
5. No "started": the `never-started` row of the event table in [laptop-watch.md](laptop-watch.md) is the one answer. For a launched crewmate run `status` first. `alive`: a prompt most likely waits on its screen (a permission prompt, or the question about external CLAUDE.md imports; the first real launch waited about ten minutes for one), so tell the user once to look at the tab named `fc-<slug>`, and do not relaunch. Not `alive`: relaunch it once ("Relaunch" below).
6. Exit 10: tell the user what the line says and do not try to get around it ("The trust question" below).
7. Exit 3 or 4: tell the user, and offer the other way: the user opens a terminal in the worktree, and you send the brief with `SendMessage`.

## The trust question

Claude Code asks once per new folder whether to trust it, and every worktree is a new folder. So `spawn` and `relaunch` register the worktree and the repo's main checkout as trusted before the session starts (`scripts/fc_claude_trust.py`, translated from firstmate), and the question does not appear. The result names both under `trusted`.

- It writes one field, `hasTrustDialogAccepted`, for these two folders in the user's own `.claude.json` (in `CLAUDE_CONFIG_DIR` when that is set, else in the home folder). Everything else in the file stays. When a running session changes the file meanwhile, it tries once more and then refuses instead of overwriting.
- Only a linked worktree of this repo is registered. The main checkout, a folder of another repo, a subfolder, a plain folder and the home folder are refused with exit 10.
- The main checkout counts as trusted from then on, also for the user's own sessions there. Launching is the user's choice (step 1.5 of [laptop.md](laptop.md)); say this once when they allow it.
- A second question, "Allow external CLAUDE.md file imports?", is not answered for the user. If they said yes to it in the main checkout, the worktree gets the same yes. If they said no there, the launch is refused with exit 10, and the line says how to undo that. If they were never asked, it may appear in the tab, and they answer it there.
- A terminal the user opens in a worktree by hand is not registered.

## What `spawn` runs

What `spawn` runs is `claude --name <name> "<prompt>"`. These flags were read from `claude --help`, version 2.1.339.

## Permission mode

The permission mode is the user's choice. `spawn` passes no permission flag by default, so the session starts in the mode the user's settings give it.

- The user sets a standing default in Claude Code settings (`permissions.defaultMode` in `.claude/settings.json` or the user settings), or switches inside the session with Shift+Tab.
- When the user names a mode for a launch, pass `--permission-mode <mode>`. Accepted: `manual`, `plan`, `acceptEdits`, `auto`. Pass it only on the user's word for that crew.
- `auto` is accepted because it is only ever the user's explicit choice for a launch, never the default.
- `bypassPermissions` and `dontAsk` are refused with exit 2.

What the refusal is for: it stops you, firstboat, from launching through this script a crewmate that approves its own actions, by accident or through a crafted argument. It is not a sandbox against someone who can already run any command on this machine.

How it holds:

- No shell ever runs. A `--command` override (or `FC_LAUNCH_COMMAND`) is split into an argument list the way a POSIX shell splits words (on Windows a backslash is kept as it is) and started directly.
- The program must be one of: `claude`; Python (`python`, `python3`, `py`, `pythonw`, or the interpreter running the script); `cmd /c echo ...` for smoke tests. Anything else, such as a `.bat`, `.sh` or `.ps1` file, `pwsh`, `node` or `sh`, is refused.
- No argument may hold `|`, `&`, `<`, `>`, `^`, `%`, `$` or a backtick, because only a shell would read them.
- For `claude`, only what the launcher builds itself is allowed: `--name` with a valid name, `--permission-mode` with `manual`, `plan`, `acceptEdits` or `auto`, `--continue`, and the prompt as the last argument. Every other flag is refused, so a flag a later Claude Code version adds is refused too.
- For Python and `cmd /c echo`, an argument that holds a permission-skipping word (`dangerously-skip-permissions`, `bypassPermissions`, `dontAsk`, `allowedTools`, `allowed-tools`, `permission-prompt-tool`, `permission-prompts`, case, quotes and carets ignored) is refused.
- The wrapper in the new terminal runs every check again on the record it reads, right before it starts anything. On a refusal it writes the error into the record, starts nothing and exits 2, and `spawn` reports exit 4 with that error.
- A permission prompt in a launched tab is answered there by the user, as in any crewmate terminal.

## Finding the launched session

- `status --slug <slug>` answers from the recorded pid: `alive`, `gone`, or `unknown` (no pid on record, or the check failed).
- `ListAgents`: the session is started with `--name fc-<slug>`. Whether a launched session appears in `ListAgents` under that name is **unverified**. After a launch, call `ListAgents` and look for the name. If it is listed, use it as the crewmate's name and ref. If it is not, wait for its note "started" (its source is the slug): that proves it works, and `fc-<slug>` stays its name in the row.
- The pid is the process, not the conversation. `alive` does not mean the crewmate is making progress. Read the worktree as in step 6.

## Stop

1. Stop only a crewmate you launched. Close it when its task ends: landed, dropped or taken back (a scout: reported), or before a relaunch. In `direct-PR` mode close it earlier, once its pull request is open and you have checked it ([laptop-landing.md](laptop-landing.md) step 5.7); a fix after that goes to a fresh `spawn`. Set the row's state first ([laptop.md](laptop.md) step 6.8). When the task ends, pass `--clear-pointer` to `stop`, which removes the pointer too ([laptop.md](laptop.md) step 6.8). A stop before a relaunch leaves it out, because the name, task and brief stay the same. Tell the user before you stop a session that is mid-task.
2. Run `python <skill>/scripts/fc_launch.py stop --repo "<repo root>" --slug <slug>`. It asks nothing. It ends the session's process tree.
3. `"stopped": true`: the session is gone. `"stopped": false` with `"state": "gone"`: it had already ended. A launch still starting (no pid yet): `"stop_requested": true`, exit 0, and the launch ends itself at its check-in, so no session is left on a closed task. The same holds for a terminal that opens after the 20 seconds of exit 4: once you stopped or relaunched the slug, it starts nothing.
4. Exit 5: there is no record; this is not a session you launched. Exit 6: the process is still there, or an older record holds no pid; ask the user to close that tab. A failed stop clears `stop_requested` and writes `stop_failed`, so if the session dies later the watcher still fires `gone`.
5. Stopping ends the conversation, not the work. Commits and uncommitted files stay in the worktree. Never clean, reset or remove the worktree as part of a stop.

## Relaunch

A launched crewmate that died (the `gone` row of [laptop-watch.md](laptop-watch.md), or `never-started` with `status` not `alive`) is relaunched once without asking when there is room under `Launch up to <N>`, also while `.firstclaude/away.md` exists, and the user gets one line that it was: a relaunch of a stopped or dead slug needs room like a spawn. On exit 9 tell the user that the cap is full and wait for them. A relaunch reopens the same worktree and loses nothing committed. If that relaunch fails, or the crewmate is gone a second time on the same task (count the History lines "relaunched"), offer the user a relaunch, a hand-over or a drop, and relaunch only on their choice. A crewmate that is alive but stuck or confused past one nudge is relaunched only on the user's choice too.

1. First read the worktree: `git -C "<worktree>" log --oneline -5` and `git -C "<worktree>" status --short`. If the task is in fact done, go to the report check instead.
2. Run `python <skill>/scripts/fc_launch.py relaunch --repo "<repo root>" --slug <slug>`. It stops the old session if it is alive, then starts a new one in the same worktree with the same brief. The first prompt adds: read `git log` and `git status` first, keep every commit and every uncommitted change, continue from there.
3. The default is a fresh conversation. `--continue` adds `claude --continue`, which resumes the most recent conversation in that directory. Use it only when the old session ended by accident, not when it was confused. `--continue` together with a first prompt is **unverified** on this version.
4. One task, one worktree. `relaunch` takes the worktree from the record. `spawn` with the same slug and a different worktree is refused with exit 7. Never create a second worktree to get around a stuck session.
5. Uncommitted work in the worktree is kept. It belongs to the task, and the new session is told to continue from it.
6. `python <skill>/scripts/fc_task.py state --repo "<repo root>" --slug <slug> --to working --note relaunched` (a row still `working`: `history --line relaunched`), so the watcher sees the task again (it watches only `sent` and `working`). Three relaunches of one task without progress: stop, and take the question to the user.

## The watcher hook (added by `fc_install.py install`)

Without a watcher nothing wakes you. `scripts/fc_autoarm.py` starts it, so nobody has to remember it: as a Stop hook of your session it runs in the background at the end of each of your turns, starts the watcher when something is open and none runs, and wakes you with the watcher's event ([watch.md](watch.md), [laptop-watch.md](laptop-watch.md)). The next turn end starts the next one.

`fc_install.py install` adds it to the config folder's `settings.json`, beside the hooks already there, after a backup; `--no-guard` leaves it out. It writes `python`, or `python3` on a machine that has only that. A hand copy of the skill, and a copy that came as a plugin (the plugin ships no hook), needs these entries by hand; where `python --version` fails and `python3 --version` works (plain Ubuntu or Debian, macOS), write `python3` in place of `python` in them:

```json
{"hooks": {"Stop": [
  {"hooks": [
    {"type": "command", "command": "python \"<firstboat folder>/scripts/fc_autoarm.py\" boats", "asyncRewake": true, "timeout": 28800},
    {"type": "command", "command": "python \"<firstboat folder>/scripts/fc_autoarm.py\" crew", "asyncRewake": true, "timeout": 28800},
    {"type": "command", "command": "python \"<firstboat folder>/scripts/fc_host_mirror.py\" hook", "timeout": 15}
  ]}
], "UserPromptSubmit": [
  {"hooks": [{"type": "command", "command": "python \"<firstboat folder>/scripts/fc_host_mirror.py\" hook", "timeout": 15}]}
]}}
```

The hook starts the supervision host in the place of the watcher, and the host runs the watcher ([supervision.md](supervision.md)); `fc_host_mirror.py` gives the host the user's words. When the host is off, cannot run or breaks, the hook runs the watcher itself.

What it does and does not do:

1. One watcher, never two. Claude Code starts the hook at every turn end, also while the last one still waits. A claim file (`autoarm.json`) and the watcher's own lock let only one through. A watcher left over by a dead hook or an old session is replaced with `--takeover`, because nobody would hear it.
2. It acts only for you. For the laptop crew that is the session whose name is the one on the `First mate:` line of `crew.md`; for the boats the session that ran `fb_task.py` or `fb_crew.py` last. A crewmate, a subagent and any other session get silence. At user level it is therefore safe for every terminal of the user.
3. It ends by itself after almost 8 hours without an event and wakes you with one line; end the turn, and it goes on.
4. A watcher that fails is tried twice and told once. Any error of the hook itself is silence.
5. Claude Code stops waking after 8 wakes in a row in which you call no tool (`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`). Handling an event calls tools, so this does not come up in normal work.
6. A turn that ends in an API error is no Stop, so the hook does not run then. A watcher that runs already goes on; if none does, the next turn that ends well starts one.

### The plain guard

A Claude Code older than 2.1.287 does not know `asyncRewake` and would hold your turn until the watcher ends. There, and when the version of the `claude` on PATH cannot be read, the install registers `scripts/fc_watch_guard.py` instead (`"watch_hook": "remind"`, with the reason beside it). It covers the laptop crew only: a turn that would end with an open task and no watcher is held once, with the command to start it. Start it in the background as it says, then end the turn. If the watcher must not run now, say why in one line. `--watch-hook start` or `--watch-hook remind` names the hook yourself; one replaces the other, never both. By hand it is one entry, without `asyncRewake`:

```json
{"hooks": {"Stop": [
  {"hooks": [{"type": "command", "command": "python \"<firstboat folder>/scripts/fc_watch_guard.py\"", "timeout": 10}]}
]}}
```

Checked on 2026-12-23 in a real session (Claude Code 2.1.357, Linux) with a laptop crew: an idle session was woken by the event, and the next watcher started at the end of that turn without a word from anyone, twice in a row. `/exit` ended the hook and the watcher. Not checked: Windows, a real boat, and a hook that runs into its 8 hours. The plain guard was never installed in a real session.

## State added to `.firstclaude/`

`pids/<slug>.json`, one per launched crewmate, rewritten on every launch: `slug`, `worktree`, `brief`, `name`, `permission_mode`, `argv` (the claude command), `command` (an override, else null), `platform`, `terminal`, `terminal_command`, `requested`, `started`, `ended`, `pid`, `pid_token`, `child_pid`, `launches`, `relaunch`, `exit_code`, `stop_requested`, `stop_failed`, `stopped_by`, `claude_config_dir` (the session is started with it, so that it reads the file the trust was written to), `error`.

The terminal runs the script's own wrapper, not `claude` directly. The wrapper starts `claude` as its child and writes both pids into the record. `pid` is the wrapper, `child_pid` is the session. `pid_token` is the process start time; with it a reused pid number reads as `gone` and is never stopped.

## Limits per platform

- **Windows.** Windows Terminal (`wt.exe`, from PATH or `%LOCALAPPDATA%\Microsoft\WindowsApps`) as a new tab in the most recently used window, or a new window if none is open. Without it, a new console window. Verified on Windows 11 with a harmless command: tab opened, pid captured, `stop` ended the tree and the tab closed. With a real `claude` session, once: on 2026-12-08 at 13:27 `fc_launch.py spawn --worktree <wt> --slug declared-wait --brief <brief>` returned `"launched": true`, `"terminal": "windows-terminal"`, `"pid": 55304`, `"name": "fc-declared-wait"`; the session sat about ten minutes on a prompt the user had to answer in that tab, then sent "started", did the task with two fixes sent back to it, and `fc_launch.py stop --slug declared-wait --clear-pointer` returned `"stopped": true`, `"state": "gone"`, `"steps": ["session: taskkill /T /F -> 0"]`, `"pointer_cleared": true`. One launch, one stop, Windows Terminal, one machine.
- **macOS.** Terminal.app through `osascript`. The first use asks the user to allow automation. After a stop the window may stay open, depending on the Terminal profile. Command construction is tested; a real launch is **unverified**.
- **Linux.** The first found of `x-terminal-emulator`, `gnome-terminal`, `konsole`, `xterm`, and only with `DISPLAY` or `WAYLAND_DISPLAY` set. Over SSH or in a container there is no terminal: exit 3. Command construction is tested; a real launch is **unverified**.
- **All.** The trust question does not appear, because the worktree is registered first ("The trust question" above). Seen with Claude Code 2.1.357 on Linux on 2026-12-23: a new worktree that was not registered showed it, a registered one went straight to the prompt. On Windows and macOS this is **unverified**. You cannot type or click in a launched terminal, and nothing interrupts a running turn; `stop` is the only control besides `SendMessage`.
- `--command "<command>"` (or the environment variable `FC_LAUNCH_COMMAND`) runs that command in place of the built `claude` command, without a shell. It exists for tests and smoke tests; what it may hold is in Permission mode. It is not a test mode: it still opens a real terminal window, only the command inside it differs, and a check that must open none uses `--dry-run` on `spawn` or `relaunch`: it runs every check with a launch's exit codes, except the trust registration (exit 10), which it leaves out, and writes the pointer and the Crew row as a launch does, then prints the session command and the terminal command it would have run (`"dry_run": true`), and opens no terminal, starts no session and writes no pid record; `relaunch --dry-run` never stops the live session and says `would_stop`. A smoke test that opens a real tab: `--command "cmd /c echo hello"` on Windows, or a Python one-liner such as `--command "python -c \"import time; time.sleep(30)\""`.
- **Compaction point.** Measured on the owner's machine on 2026-12-08: `autoCompactWindow` 300000 was set, but the model's own saved entry (`auto`) won, and the compaction point read from a crewmate's status line input was about 400k tokens on a 1M model. The setting alone does not say where a session compacts; the `~` number in the status line does.
- Tests: `python <skill>/scripts/test_fc_launch.py`. Offline; opens no terminal and starts no Claude session.

## To prove in the live test

Two things no test here can show. Check each in the first run with real terminals and write the answer into this section.

1. **The trust question on Windows and macOS.** `spawn` registers the worktree first, and on Linux the question then stays away. Watch the first launched tab on Windows and on macOS. If the question still appears, the folder was registered under another spelling than Claude Code uses there: tell the user to answer it in tab fc-<slug>, and compare the folder's key under `projects` in `.claude.json` with the one `spawn` names under `trusted`.
2. **The hook finds the crewmate's name.** The after-compaction hook ([compaction.md](compaction.md)) finds a session's name from `~/.claude/sessions/*.json` first, then from the input's `session_name`, then from `session_title`. Whether any of them equals the name `ListAgents` shows, for a user-opened and for a launched terminal, is unverified. If neither does, the hook prints nothing after a compaction, and only the brief's re-read rule protects that crewmate. Compact one crewmate of each kind on purpose (`/compact` typed by the user there) and check that its next turn starts with the hook's four lines.
