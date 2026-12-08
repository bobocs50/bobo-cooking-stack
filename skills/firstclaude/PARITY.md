# firstclaude and firstmate: what matches and what does not

This file lists what [firstmate](https://github.com/kunchenguid/firstmate) does, row by row, and says for each row whether firstclaude does it too. It exists so that "exactly like firstmate" is a claim with evidence behind it; today the claim is false, and the tables show where.

Reading the firstclaude column:

- `same`: a user gets the same behaviour; it was in `SKILL.md` before this round.
- `this round`: a user gets the same behaviour; built in this round, and the row names the file that carries it. A difference that does not change what the user gets is said in the row.
- `partly`: some of it is there. The row says what is there and what is missing or weaker.
- `not yet`: could be built with ListAgents, SendMessage, background Bash, AskUserQuestion and the `claude` CLI, but is not built.
- `not possible`: needs something those tools cannot do.
- `not applicable`: only exists because of tmux, other harnesses, or firstmate's own repository and install.

Counts over the 132 rows below: 23 `same`, 28 `this round`, 22 `partly`, 46 `not yet`, 7 `not possible`, 6 `not applicable`.

Every row marked `same`, `this round` or `partly` was checked on 2026-12-08 against firstmate's files (default branch of that day) and firstclaude's pages. In firstmate most of these behaviours are scripts that refuse; in firstclaude most are instructions the first mate follows. Where that difference matters to the user, the row says so. Nothing was run for the check: firstmate was read, not started. The three rows on several projects (one under Tasks and briefs, two under Scale) were moved to `partly` later the same day from firstclaude's pages and scripts only; firstmate's side of them was not read again.

Source paths are paths inside the firstmate repository.

## Talking to the first mate

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| The user talks to one agent only; workers never address the user | `AGENTS.md` | same | Intro and brief rules: a crewmate asks the first mate, never the user. The user still clicks a crewmate terminal's permission prompts, a launched one's included (`SKILL.md` Limits); nobody is asked for a /clear |
| Reports are outcomes, not mechanics, and the last message of a turn stands alone | `AGENTS.md` | this round | `talk.md` "The last message of a turn": every turn ends with a message that stands alone (what is done, how it was checked, what is open, what is asked, with the full URL or command); `SKILL.md` "How the first mate talks" points to it. Text only, as in firstmate |
| Only real decisions reach the user, each with evidence, options and a recommendation | `AGENTS.md` | same | Escalation section |
| Waiting is silent; "nothing changed" is never a message | `AGENTS.md` | same | Step 6.1; `watch.md` "Waiting is silent". No message is sent, but each watcher exit is still a turn of the first mate (see the watcher row) |
| Internal words (worktree, brief, watcher, task id) are rewritten into plain words before the user sees them | `AGENTS.md` | this round | `talk.md` "Words that stay inside": a replacement for each inside word (worktree, branch, brief, slug, the watcher's events, row states, state files), the house words that stay, and the exception for a path, branch, command or URL the user needs to act. Text only, as in firstmate. The fixed lines of `ahoy.md` and `landing.md` keep their content and are worded by it when shown; they are not yet rewritten themselves |
| Every pull request mention carries the full URL, copied from the record | `AGENTS.md` | this round | `landing.md` steps 5.4 and 5.7: the URL is kept in the PR cell of `crew.md` |
| The user is addressed as "captain" in every chat message, with a fixed one-line reply for a true no-op | `AGENTS.md` | this round | `talk.md` "Captain": once per message, only in chat (never in a commit, pull request text, brief, report or state file), and "Nothing new, captain." only for a user who asked when nothing changed, never for a finished task, a failed check or a question |
| A current, concrete user instruction overrides a standing rule, within its exact scope and never by analogy | `AGENTS.md` | not yet | A short precedence section in `SKILL.md` |
| `/ahoy`: recap of what happened since the user's last message, from the visible session only | `.agents/skills/ahoy/SKILL.md` | this round | `ahoy.md` step 3; differs: the recap also reads the History section of `crew.md`, `decisions.md` and `events.log`, so it survives a compaction |
| `/ahoy`: open decisions are walked through one at a time, most important first | `.agents/skills/ahoy/SKILL.md` | this round | `ahoy.md` step 4, with AskUserQuestion; the list comes from `decisions.md` |
| `/bearings`: fresh four-part digest of the whole fleet, read from disk and not from the chat | `.agents/skills/bearings/SKILL.md` | this round | `ahoy.md` step 2 and the `bearings` command skill: four sections, all always shown, each with its empty sentence, a full picture and never a list of changes. Differs: the section names are firstclaude's own (Needs you, Recently landed, Running, Waiting), and the first mate reads the files and git itself where firstmate runs one snapshot script |
| `/bearings file` and `include PRs`: dated report file and live pull request lookup | `.agents/skills/bearings/SKILL.md` | this round | The `bearings` command skill (`skills/bearings`): `file` writes `.firstclaude/reports/status-<time>.md`, `include PRs` lists open pull requests with `gh pr list` |
| `/bearings lavish`: clickable board where the user answers decisions and clicks "merge" | `bin/fm-bearings-board.sh` | not possible | Nothing in this setup carries a click from a browser page back into the session |
| Decisions are durable records: held for the user, deferred to a date, closed by the user's answer or by evidence the record names | `.agents/skills/captain-hold-lifecycle/SKILL.md`, `bin/fm-captain-hold.sh` | partly | `ahoy.md` steps 4 and 5, `.firstclaude/decisions.md`: held, and closed in the user's own words. Missing: a defer-until date that wakes the first mate ("later" only notes the date). Weaker: the first mate may close a decision as `moot` on its own reading (step 4.3), and nothing refuses a wrong close; in firstmate a script does |
| The user can drop a note from outside the chat and gets a durable reply | `bin/fm-inbox.sh` | not yet | A file inbox under `.firstclaude/` that the watcher reports |
| Light nautical words ("aye", "shipshape", "under way"), optional and dropped for bad news | `AGENTS.md` | not yet | Two lines in `SKILL.md` "How the first mate talks" |
| The "ready for review" message has a fixed content: full URL, short outcome, risk, check state | `README.md`, `.agents/skills/ship-landing/SKILL.md` | this round | `landing.md` step 5.7; the risk is the first mate's own reading of the diff, in firstmate it comes from the pipeline |
| A second, headless session handles routine wake-ups, so the user's chat gets a turn only for an outcome | `docs/supervision-host.md` | not yet | Every watcher exit is a turn in the first mate's own chat. A headless `claude -p` run per wake-up could take them; unverified |
| Typing into a worker's window is allowed and counts as an order the first mate reconciles at its next review | `AGENTS.md` | not yet | A rule in step 6: read the worktree and ask the crewmate what changed. Today nothing says what follows when the user types into a crew terminal |
| The user can approve one concrete file operation in a project and the first mate does exactly that itself, with no standing right afterwards | `AGENTS.md` | not yet | A sentence in step 6.7; today the first mate never edits project files |
| A question from a review gate always has five parts: the requirement, the proposed widening, the smallest alternative, the consequences, a recommendation | `.agents/skills/ask-user-authority/SKILL.md` | not yet | Text in the Escalation section; depends on the review-gate row under Tasks |
| A courtesy note on cost when unusually much work runs, a spend cap for an away period, a spend record per task | `AGENTS.md`, `.agents/skills/afk/SKILL.md`, `bin/fm-pipeline-spend.sh` | not yet | No cost reading exists here; the status line's fill file gives context fill, not money |

Most important `not yet` here: the note inbox. Without it the user can reach the first mate only by typing into its terminal.

## Crew and backends

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| The first mate starts its own workers; the user opens nothing | `bin/fm-spawn.sh` | partly | `launch.md`, `scripts/fc_launch.py spawn`, as an exception (`SKILL.md` step 1.5): when the user has no terminal open, asks for more hands, or allowed launching (`Launch up to <N>`, default 0) and every crewmate is busy. By the owner's choice the default is the opposite: the terminals the user has open are the crew and come first. One real launch on Windows worked on 2026-12-08; macOS and Linux are untested, and the user answers each launched tab's trust and permission prompts |
| Each worker runs somewhere the user can watch and type into | `README.md` | same | Crewmates are ordinary Claude Code terminals. What follows when the user types there is its own row above |
| Interrupt a running worker | `docs/agent-control.md` | not possible | No listed tool reaches into a running turn: a message waits until the turn ends, and `fc_launch.py stop` ends the whole session (`launch.md` Limits) |
| Every task gets a fresh worker in its own window, closed when the task is done; a worker is never reused for a new task | `bin/fm-spawn.sh`, `bin/fm-teardown.sh` | partly | For a terminal the first mate opens: one task, a fix of it goes back to it, `fc_launch.py stop` when it has landed or was dropped (`SKILL.md` steps 1.5, 5.3 and 6.8). By the owner's choice the default crew is the user's own terminals, reused task after task; nobody is asked for a /clear, Claude Code compacts a full one and the brief's re-read rule and the after-compaction hook carry it (`compaction.md`) |
| Stop a worker and start a replacement in the same worktree with the brief and a progress note | `bin/fm-control.sh` | partly | `launch.md` "Stop" and "Relaunch", for a launched crewmate only: a dead one is relaunched once without asking, also while the user is away; a second death, or a stuck but live one, needs the user's choice. The replacement is told to read `git log` and `git status`; there is no note written by the first mate. A user-opened terminal cannot be stopped or replaced |
| Text for the worker and lifecycle commands travel on separate channels | `docs/agent-control.md` | this round | `launch.md`: SendMessage for text, the script for start and stop |
| A message to a worker is a durable record plus a short doorbell, re-rung until acknowledged | `bin/fm-task-inbox-lib.sh` | not yet | Write the message to `.firstclaude/inbox/<slug>/`, send only the path, let the watcher re-send |
| Read the tail of a worker's screen | `bin/fm-peek.sh` | not possible | No tool reads another session's terminal; reading its transcript file is unverified |
| Answer a worker's trust or permission dialog | `.agents/skills/harness-adapters/SKILL.md` | not possible | A prompt in another terminal has to be clicked there (SKILL.md Limits) |
| Save a user-approved change of permission mode and relaunch the worker under it | `bin/fm-approval-failover.sh` | not yet | A launch flag recorded in `.firstclaude/config.md` |
| Semantic busy state per worker, not just "screen changed" | `bin/fm-busy-lib.sh` | partly | `ListAgents` reports busy or idle. firstmate has four states (busy, idle, unknown, dead) from each agent's own turn events, and missing data is unknown, never idle. Here a terminal waiting at a permission prompt cannot be told apart, whether a launched session is listed at all is unverified (`launch.md`), and a stall is "nothing changed in git for 15 minutes" (`watch.md`) |
| Ten terminal backends (tmux, Herdr, Zellij, cmux, Orca, Paseo, Rex, T3 Code, tern, hc) | `bin/fm-backend.sh` | not applicable | firstclaude has one transport and no multiplexer |
| Workers on other agents (Codex, Pi, Grok, OpenCode, Cursor and more) | `docs/configuration.md` | not applicable | Claude Code sessions only |
| Rules that pick model and effort per task | `bin/fm-dispatch-resolve.sh` | not yet | `--model` at launch, rules in `.firstclaude/config.md` |
| A declared cap on parallel workers per project, and a host headroom report | `bin/fm-capacity.sh` | partly | `Launch up to <N>`, asked once in `SKILL.md` step 1.5 and kept by `fc_crew.py`, caps the terminals the first mate opens; `fc_launch.py spawn` and `relaunch` refuse over it (exit 9, `launch.md`). Differs: it counts launched terminals only, across all projects for the one global crew, not per project; the user's own terminals are not capped; no headroom report |
| Worker tool exclusions and a pinned account per worker | `docs/configuration.md` | not yet | Launch flags; account pinning is unverified |
| Worker folders are registered as trusted before launch, so the trust dialog does not appear | `.agents/skills/harness-adapters/references/harness/claude.md` | not yet | The trust question for a new worktree folder is answered by the user in that tab (`launch.md` "To prove in the live test"). Whether a launcher may register a folder beforehand is unverified |

Most important `not yet` here: the durable message record. A SendMessage that arrives while a crewmate is compacting or restarting leaves no trace firstclaude can re-send from.

## Tasks and briefs

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| Two task shapes: ship (a change) and scout (a report, never a change) | `AGENTS.md` | same | Step 2.2 |
| Ship is the default; no scout when known evidence already answers | `AGENTS.md` | same | Steps 2.2 and 2.3 |
| A written brief per task, the user's words kept apart from the first mate's build notes | `bin/fm-brief.sh` | same | Step 4: `scripts/fc_brief.py new` writes it from one template (`scripts/fc_brief_template.md`), `--ask` kept apart from the steps; `check` names a missing required part |
| A change of the ask mid-task is appended to the brief in the user's words and relayed | `AGENTS.md` | same | Step 4, last paragraph: `fc_brief.py append`, which keeps everything above |
| The brief names what is out of scope; unrequested hardening is a note, not work | `AGENTS.md` | same | Brief "Out of scope" |
| Workers send sparse events only, never progress chatter | `AGENTS.md` | same | Brief rule: started, a question, the final report |
| A durable queue of work items that outlives the session | `AGENTS.md` section 10, `bin/fm-tasks-axi.sh` | this round | Tasks and Backlog tables in `.firstclaude/crew.md` (`crew-busy.md`), changed only by `scripts/fc_task.py`, one atomic write per call that refuses a state move the skill does not allow, a damaged table, and taking an item that still waits. Weaker: an item has no id and no date gate, and nothing refuses a dispatch that has no item; in firstmate the spawn script does |
| Queued work is looked at again after every landing and dispatched when its blocker clears | `AGENTS.md` | this round | `crew-busy.md` and `SKILL.md` step 6.9: at every report, landing, user message and watcher wake-up, each idle crewmate gets the top ready Backlog item without asking; `landing.md` step 8.5 |
| Independent tasks start at once with no cap; touching the same file is a risk signal, not a reason to wait | `AGENTS.md` | partly | The overlap half: step 2.5, both are dispatched and the overlap is named in both briefs. The "no cap" half is missing: a task starts only when a crew terminal is idle or the launch cap allows one more, and the rest wait in the Backlog (step 2.6). Five independent tasks and three terminals: firstmate starts five, firstclaude three |
| A scout is promoted in place to a ship once building is authorised | `bin/fm-promote.sh` | partly | `landing.md` step 9.4 (`fc_brief.py append --promote` and `fc_task.py state --to sent --kind ship`), for a scout in a terminal the user opened: the same crewmate continues, the row's Kind becomes `ship` with a worktree and branch, the build steps and a new "Done when" are appended to the same brief, the report stays. Missing: a scout the first mate launched is closed at its report, so its change goes to a new task and a fresh terminal. By instruction, where firstmate has a script; not yet run with a real crew |
| An investigation is complete only after its open questions for the user are inventoried | `.agents/skills/captain-hold-lifecycle/SKILL.md` (`scout-completion` points there) | partly | `landing.md` step 9.3: every question for the user becomes a row in `decisions.md` and is not closed by the scout ending. Missing: the gate. Steps 6.4 and 6.8 of `SKILL.md` set the scout to its end state, and close a launched one, before step 9 is done, and nothing records "no questions" or blocks when the inventory is missing; in firstmate a script step records it and cleanup refuses without it |
| A diagnosis or recommendation is evidence, never permission to change code | `AGENTS.md` | same | Scout rule in the brief |
| Requests are matched to one of many registered projects | `.agents/skills/project-management/SKILL.md` | partly | `projects.md` step 2, `scripts/fc_projects.py find`: one confident match (the name as a word of its own, or one unique prefix) goes on, two or none are asked once, never guessed; SKILL.md step 2.1 runs it first and every message names the project. Weaker: the match reads names, folder names and the one-line descriptions only, not the projects' contents, and it was never run in a live session with real terminals |
| An escalation from a review gate is decided by the first mate when it is inside the accepted ask, and goes to the user only when it widens it | `.agents/skills/ask-user-authority/SKILL.md` | not yet | A paragraph in the Escalation section; today the line is drawn more loosely |
| A standing text the user writes once, appended to every worker brief | `docs/configuration.md` (home brief include) | not yet | A file under `.firstclaude/` whose lines step 4 copies into each brief |

Most important `not yet` here: the standing text for every brief. Today the first mate copies the binding lines of `preferences.md` into each brief by its own reading.

## Worktrees

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| One isolated worktree per task, never the user's checkout | `docs/architecture.md` | same | Step 3, for ship tasks; a read-only scout reads the main checkout and writes only its report under `.firstclaude/`. In firstmate the spawn script checks the isolation; here the brief's first rule does |
| The worker checks it is in its own worktree before the first edit and stops otherwise | `bin/fm-brief.sh` | same | Brief rule for ship: `git -C "<worktree>" rev-parse --show-toplevel`, and every command names the worktree, because a user-opened terminal sits in another folder |
| The same worktree for the task's whole life, also across a relaunch | `.agents/skills/stuck-crewmate-recovery/SKILL.md` | same | Steps 3.3 and 6.7 |
| A worktree with uncommitted or unlanded work is never removed, never forced | `bin/fm-teardown.sh` | same | `landing.md` step 8.2: `scripts/fc_land.py cleanup` refuses when the task is not landed or the worktree holds changed or untracked files, never uses `--force` or `-D`, and git refuses again below it |
| A scout worktree is scratch and goes once the report exists | `AGENTS.md` | same | Step 3.2; `landing.md` step 9.5. firstmate also waits for the question inventory (see that row under Tasks) |
| A script decides "has this landed", not the agent's impression | `bin/fm-teardown.sh`, `bin/fm-pr-merge.sh` | this round | `scripts/fc_land.py check` (`landing.md` step 8.1): the branch is an ancestor of the base, or the base holds the same patch (rebase or squash merge), or the pull request is merged at the same head commit; `cleanup` refuses without it. Weaker: the squash rule needs the same patch, so a squash onto a base that changed the same lines is seen only through `gh` |
| Warns when the user's own checkout was left on a task branch | `bin/fm-tangle-lib.sh` | not yet | A check at restart |
| The first mate does not write to the project at all, except a few guarded paths | `AGENTS.md` | partly | What holds: the first mate does not edit project files; a task taken back goes to another crewmate (step 6.7). What differs: the first mate itself hides `.firstclaude/` in `.git/info/exclude` (no tracked file), makes the worktrees (step 3.1), pushes, opens and merges pull requests, fast-forwards the base and deletes branches (`landing.md` steps 4, 5, 6 and 8). In firstmate the worker pushes, and the first mate changes a project only through a few scripts |
| Configurable branch prefix and a base branch other than the default | `bin/fm-project-mode.sh` | this round | `landing.md` step 2, keys `branch-prefix` and `base` in `.firstclaude/config.md`: one base for the repo. firstmate can also name a base per task |
| Worktrees come from a reusable pool | `docs/architecture.md` | not applicable | Belongs to the separate treehouse tool; plain `git worktree add` is used |
| Tool-authorship trailers are stripped from commit messages by a hook | `bin/fm-git-strip-ai-trailers.sh` | not yet | A `commit-msg` hook installed in each worktree |

Most important `not yet` here: the warning when the user's own checkout was left on a task branch. `fc_land.py refresh` says so only when it is run.

## Supervision and recovery

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| A background watcher that costs no tokens and wakes the first mate only when something needs it | `bin/fm-watch.sh` | this round | `watch.md`, `scripts/fc_watch.py`, started with background Bash: no tokens while it sleeps. Weaker: it also wakes for a `timeout` every two hours and for a commit that is not yet a report, each a silent turn; firstmate swallows an empty check in the script. And the first mate must start it (see the two turn-end rows) |
| Wakes are queued on disk and acknowledged only after they are handled | `bin/fm-wake-drain.sh` | not yet | `events.log` is append-only and has no acknowledgement: an event counts as reported when it fires, not when it was handled. Needs a handled mark per line that the first mate writes |
| Exactly one watcher per home | `docs/watcher-continuity.md` | this round | `watch.md`, `.firstclaude/watch.lock` |
| A worker's message is an event, not the current truth; read the state before acting | `bin/fm-crew-state.sh` | same | Step 6.2, by instruction: two git commands on the worktree. firstmate has one script for it |
| A report is a claim: read the diff before it is called done | `bin/fm-review-diff.sh` | same | Step 6.4. firstclaude goes further: the first mate also runs the brief's proving command itself. firstmate leaves the proof to the delivery path and forbids an extra review round outside it (see that row under Landing) |
| Stuck worker ladder: look, answer from the brief, interrupt and redirect, relaunch, then report failure | `.agents/skills/stuck-crewmate-recovery/SKILL.md` | partly | What exists: read the worktree, one nudge, then tell the user (`watch.md` event `stalled`); a question the brief answers is pointed back to it (step 6.5); a dead launched crewmate is relaunched once on the first mate's own step, then the user decides (`launch.md` "Relaunch"). Missing or weaker: "look" is git only, there is no interrupt, a live but stuck crewmate is relaunched only on the user's choice, and nothing relaunches a user-opened terminal. There is no `failed` state |
| A worker's declared wait is told apart from a blocker and re-checked on its own slow schedule | `bin/fm-classify-lib.sh` | partly | `fc_wait.py` and `watch.md` 'A declared wait is not a stall': a crewmate declares a wait with a reason and an end time, and the watcher holds off `stalled` until it ends, the task reports or the wait is cleared. Differs: firstmate re-checks a waiting worker on its own slow schedule; here nothing is checked during the wait, so a build that died early is noticed only at the end of the wait plus the stall time |
| A timer that looks for missed events and idle work, with a full review when it finds one | `AGENTS.md`, `bin/fm-watch.sh` | not yet | A timer event in the watch script. Today `timeout` only restarts the watcher and runs the crew-busy check |
| A turn cannot end while work runs with no live watcher | `docs/turnend-guard.md` | partly | `scripts/fc_watch_guard.py`, a Stop hook the user switches on (`launch.md`): with an open task and no live watcher it blocks the stop once and gives the first mate the command. Weaker: it reminds once per turn and the first mate must still run the command; firstmate's hook holds the watch itself. It works only where the session's name can be read from Claude Code's sessions folder, and it was never run in a real session |
| The watcher is re-armed after each wake without the model having to remember | `docs/watcher-continuity.md` | not yet | Same Stop hook; this round the first mate restarts it by instruction |
| `/afk`: the user leaves; decisions are held, the user's parting words are a recorded mandate, a brief is given on return | `.agents/skills/afk/SKILL.md` | this round | `ahoy.md` step 6, `.firstclaude/away.md`; the return brief is the ahoy recap. The rest of firstmate's away contract is its own row below |
| `/quiet`: the user stays, routine wakes stay out of the chat | `.agents/skills/quiet/SKILL.md` | partly | No message is sent for a routine wake-up (step 6.1, `watch.md` "Waiting is silent"), and the `quiet` command skill says what still reaches the user. Missing: firstmate moves routine wake-ups out of the session; here each one is still a turn in the first mate's chat and costs tokens, and `/quiet off` changes nothing |
| An alarm when a held message cannot be delivered for too long | `docs/wedge-alarm.md` | not yet | A desktop notification from the watch script |
| Watching arbitrary long-running sources and "when X then do Y once" triggers | `bin/fm-procevent.sh` | not yet | Extra background commands; each exit is a wake |
| The rest of the away contract: an expected return time, a read-back of the parting words, a return brief with fixed parts, open blockers cleared before new work, and a marker on work done under the away words | `.agents/skills/afk/SKILL.md` | not yet | Text in `ahoy.md` step 6; the spend cap is in the cost row |
| Backstops so nothing sits unanswered: a reminder for an old open decision, a ceiling on a declared wait, a sweep for idle queue items | `docs/configuration.md`, `bin/fm-progress-sweep.sh` | partly | The ceiling on a declared wait is built: `wait-cap` in `config.md` (minutes, default 60, `landing.md` step 2). Not built: a reminder for an old open decision and a sweep for idle queue items |

Most important `not yet` here: the turn-end backstop. The guard now blocks the stop once and names the command (`scripts/fc_watch_guard.py`), but the first mate must still run it; firstmate's hook keeps the watch itself.

## Landing and project modes

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| Never merge without the user's word | `AGENTS.md` | same | Step 7; `landing.md` steps 4 and 6 |
| The repo's own rules outrank the skill | `AGENTS.md` | partly | Differs. `landing.md` step 1 puts the repo's `AGENTS.md` and `CLAUDE.md` first, also for how changes are pushed and merged. No such rule was found in firstmate: its workers load the project's files, but the delivery mode comes from firstmate's own project list |
| Mode `direct-PR`: the worker pushes and opens a pull request | `bin/fm-dod-lib.sh` | this round | `landing.md` step 5; differs: the first mate pushes and opens it after its own proof, a crewmate never pushes |
| Mode `local-only`: a clean branch, then a guarded fast-forward of the local base branch | `bin/fm-merge-local.sh` | this round | `landing.md` steps 3 and 4: clean checkout on the base branch, the proven commit, fast-forward only, a rebase when the base moved. The same guards, as separate commands the first mate runs in order; in firstmate they are one script with a lock |
| `+yolo`: standing permission to merge green, in-scope work | `.agents/skills/project-management/SKILL.md` | this round | `landing.md` steps 4 and 6, for local merges and pull requests; `.firstclaude/config.md` |
| Never merge red or with a required check still missing | `bin/fm-pr-merge.sh` | this round | `landing.md` steps 6.2 and 6.3. Red is covered by `gh pr checks`; a required check that never reported is covered by a `mergeStateStatus` test whose behaviour is unverified, and firstmate reads the required set itself |
| A reported pull request is registered and then watched for merge | `bin/fm-pr-check.sh` | this round | The URL is recorded (`landing.md` step 5.4); `watch.md` and `scripts/fc_watch.py` fire a `pr` event on `MERGED` or `CLOSED`, and on an open pull request that turns bad (next row). Limits: it polls about every 2 minutes (`--pr-interval`) and needs `gh` with a login; without them `landing.md` step 5.9 falls back to looking at set moments |
| Mode `no-mistakes`: a full review, test and CI pipeline before the pull request; firstmate's default | `.agents/skills/validation-supervision/SKILL.md` | partly | `scripts/fc_validate.py` (`validate.md`): the repo's own check commands run on the committed branch tip in a clean copy before a task counts as reported, and a repo's own push pipeline, where one exists, is run by the crewmate and is the landing. Missing: firstmate's tool also reviews the change against the ask, fixes what it finds in rounds, writes documentation and watches CI; here nothing is reviewed or fixed by a tool, and the pipeline rule is instruction text |
| A mixed policy: internal tooling goes direct, product work goes through the pipeline | `.agents/skills/project-management/SKILL.md` | not yet | Depends on the row above |
| A ready pull request that later turns red or conflicts wakes the first mate (opt-in in firstmate) | `bin/fm-pr-poll.sh`, `bin/fm-pr-health.sh` | this round | `scripts/fc_watch.py`, `watch.md` event `pr` with `state: OPEN`: red (a failed, cancelled, timed-out or action-required check), conflict (`mergeable` CONFLICTING or merge state DIRTY) or changes requested, once per bad kind, again after an ok; a `gh` error changes nothing. Differs: it is always on, not opt-in; it polls about every 2 minutes (`--pr-interval`) and needs `gh` with a login. Unverified: how a required check that never reported shows in `mergeStateStatus`; today it reads as ok |
| GitLab, Forgejo, Gerrit and upload-only review tools | `docs/gerrit-forge-integration.md` | not yet | `glab` or `tea` from Bash; GitHub only this round |
| A lane waiting only on human review is parked without an agent and revived on review activity | `bin/fm-park.sh` | not yet | Stop the crewmate, let the watcher relaunch it |
| After a merge, the worktree is cleaned and the local clone refreshed and pruned | `bin/fm-fleet-sync.sh` | this round | `scripts/fc_land.py refresh` and `cleanup` (`landing.md` step 8, `SKILL.md` step 3.1): fetch, fast-forward the local base when the main checkout is on it and clean, else say what is in the way; the first mate runs it at every landing and before every new worktree, where firstmate's watcher does it at every merge. No prune of other stale remote branches |
| Follow-up on the user's own open contributions: maintainer comments, unanswered reviews | `bin/fm-contributions.sh` | not yet | `gh` polling in the watch script |
| No extra review layer outside the chosen delivery path; if more rigour is wanted, the question to the user is whether to use the pipeline | `AGENTS.md` | not yet | firstclaude does the opposite on two points: the first mate proves every report itself (step 6.4), and `crew-busy.md` makes an independent check by a second crewmate when the Backlog is empty. `landing.md` step 2 does say that more rigour means a stricter proving command, not a hand-made review round |
| "Follow this pull request": any URL, also one no task owns, each state change shown as one line | `docs/configuration.md` (pr-follow) | not yet | A list of extra URLs the watch script polls; today only a task's own pull request is watched |

A ready pull request that later turns red or conflicts now wakes the first mate (the health row above). The `not yet` rows left here: the mixed policy, other forges, parking a lane, follow-up on contributions and following any pull request.

## State and restart

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| All state on disk; a restart is a non-event | `docs/architecture.md` | same | Step 8, `.firstclaude/`. Weaker in one way: the History and decision lines are written by the first mate as things happen (History through `fc_task.py`), so what it did not write down is lost; `/stow` exists for that. With the digest hook installed, a fresh first mate session starts from the digest; the full restart read still starts when the user types the command (see the digest rows) |
| On start, records are reconciled against what is really there | `.agents/skills/session-start-recovery/SKILL.md` | same | Steps 8.1 to 8.4: who is still there, each worktree's git state, the events missed. Narrower: no step for a worktree or branch that is gone, or for a crewmate still listed that lost its task |
| A dead worker's worktree and commits are kept and offered for continuation | `.agents/skills/stuck-crewmate-recovery/SKILL.md` | same | Step 8.4, state `orphaned`. firstmate relaunches such a worker itself; firstclaude offers the user a hand-over, a relaunch or a drop |
| One ordered start-up digest produced by one command | `bin/fm-session-start.sh` | partly | `scripts/fc_digest.py` prints, for the first mate only: open tasks with state and age, the Backlog count, open and held decisions, away mode, whether a watcher lives, and the crewmates at or over `fresh-at` / `fresh-hard` (`ahoy.md` step 1). Missing: each worktree's git state and the watcher events not yet handled; step 8 still reads those |
| The digest runs by itself when the session opens | `docs/sessionstart-nudge.md` | this round | The digest's SessionStart entry with no matcher, so it runs at startup, resume, clear and compact (`compaction.md` "Install"); the user switches it on in step 1.8. Not yet seen firing in a live session; its tests feed the hook input by hand |
| A lock so two first mates cannot run the same home; the loser stays read-only | `bin/fm-lock.sh` | not yet | A lock file with pid under `.firstclaude/pids/` |
| Toolchain check with consent before installing anything; a tool that is too old is reported with its upgrade command | `bin/fm-bootstrap.sh`, `.agents/skills/bootstrap-diagnostics/SKILL.md` | not yet | Check `git`, `gh`, `python`, `claude` at start; today only the two tools are checked |
| User preferences and learned facts kept in files that are read at every start | `docs/configuration.md` | this round | `memory.md`: `.firstclaude/preferences.md` (the user's wishes, in their words, dated) and `.firstclaude/learned.md` (repo facts with the task they came from), read in step 8 at every start, the lines that bind a task copied into its brief (step 4), written by `/stow` too, each kept under 40 lines by hand. Differs: they live in the repo's `.firstclaude/`, not in a private home, so they hold per repo |
| `/stow`: before a reset, save what exists only in the chat and keep the memory files within a size budget | `.agents/skills/stow/SKILL.md` | this round | The `stow` command skill (`skills/stow`), in a simple form: it writes what is only in the chat into `crew.md`, `decisions.md`, the brief, `config.md`, `preferences.md` and `learned.md`. The two memory files have a 40-line cap kept by hand (`memory.md`); it lacks memory tiers and decay |
| An append-only activity file with a documented format that other tools can follow | `docs/fleet-ledger.md` | not yet | `.firstclaude/events.log` could serve once its line format is written down as a contract |
| Every optional behaviour is one small file under `config/`, off when absent (about 60) | `.agents/skills/operational-home-layout/SKILL.md` | not yet | firstclaude has one `config.md` with seven keys; most of its behaviours cannot be switched |
| Stow guard: when the first mate's own session is nearly full or the last `/stow` is a day old, a hook asks for `/stow` before the turn ends (opt-in) | `bin/fm-stow-guard.sh` | not yet | A Stop hook that reads the status line's fill file for the first mate's own session; today the fill is read only for crewmates (`SKILL.md` step 5.2) |
| Install is a clone of firstmate and starting the agent in that folder; macOS and Linux | `README.md` | not applicable | firstclaude is a skill installed into Claude Code and runs in the user's own repo, on Windows too |
| A task's status history can be kept after cleanup (opt-in in firstmate, pruned after 30 days) | `docs/configuration.md` (task status archive) | same | `crew.md` "# History": one line per state change with its time, always kept and never pruned. It is the first mate's own record, not the worker's event stream |

Most important `not yet` here: the session lock. Two terminals that both start firstclaude in one repo will both write `crew.md`; each `fc_task.py` write is atomic, but with no lock one can still undo the other's change.

## Scale: projects, secondmates, remote hosts

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| One first mate for all of the user's projects, with a registry and clones | `.agents/skills/project-management/SKILL.md` | partly | `projects.md`, `scripts/fc_projects.py`: a registry in `~/.claude/firstclaude/projects.md`, a first mate in its own folder outside every project, `--repo` on every script call, one crew for all projects in `~/.claude/firstclaude/crew.md`, kept by `scripts/fc_crew.py`, with `fc_fill.py --free` and `--all`, the crewmate's pointer kept by `fc_pointer.py` and `fc_launch.py spawn`, which refuse a second open task, one board over all projects (`scripts/fc_board.py`, `ahoy.md`), the watcher guard and the start-up digest over every registered project. State stays per repo. Missing: clones (the user's own checkouts only), a single home, and a live test with two projects |
| Add, create and remove projects, with consent before anything public and a preflight before removal | `.agents/skills/project-management/SKILL.md` | partly | `projects.md` steps 1 and 5: `add` registers an existing checkout, `remove` runs only on the user's word and refuses while the project has open tasks. Missing: creating a project (`gh repo create`) |
| Delivery mode stored per project | `bin/fm-project-mode.sh` | this round | `landing.md`, one mode in `.firstclaude/config.md` for the one repo |
| Secondmates: persistent sub-first-mates with their own home, queue and scope | `.agents/skills/secondmate-provisioning/SKILL.md` | not yet | A peer session running firstclaude in another repo, reporting by SendMessage |
| Work is routed to a secondmate by its written scope; queued items can be handed over | `bin/fm-backlog-handoff.sh` | not yet | Depends on the row above |
| A secondmate reaches the user only through a parent channel | `docs/secondmate-parent-channel.md` | not yet | Depends on secondmates |
| A whole home on another machine over SSH | `docs/remote-secondmates.md` | not possible | ListAgents and SendMessage reach one machine; an SSH route is unverified |
| Preferences and local settings pushed from the primary to secondmates | `bin/fm-config-push.sh` | not yet | Depends on secondmates |

Most important `not yet` here: secondmates. One first mate now works for several projects (`projects.md`), but every project still answers to that one session.

## Extras: Relay, calm mode, quota arrays, self-update, hooks

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| Relay: answers public mentions on X and Discord and posts follow-ups when the work finishes | `.agents/skills/fmx-respond/SKILL.md` | not yet | Needs a relay service to poll; nothing in firstclaude talks to one |
| Spoken interface in front of the first mate | `docs/voice-relay.md` | not yet | Separate programs for audio; out of scope so far |
| Mail: read, send, and wake on new mail | `bin/fm-mail.sh` | not yet | A poll in the watch script |
| `/calm`: hides operational rows in the transcript | `docs/calm.md` | not possible | None of the listed tools changes how the transcript is drawn |
| Quota arrays: choose among several models or accounts by remaining quota and runway | `.agents/skills/quota-array-dispatch/SKILL.md` | not yet | Needs a quota reader; unverified whether one works here |
| A warning when a usage window crosses a threshold | `docs/usage-warner.md` | not yet | Same quota reader |
| `/updatefirstmate`: guarded self-update, then restart of every secondmate | `.agents/skills/updatefirstmate/SKILL.md` | not yet | The skill is installed by the user's own installer, and a running session never reloads a skill, so an update takes effect only in a new session; the restart half needs secondmates |
| `/lavish-url`: capture a web page for annotation and file the feedback | `.agents/skills/lavish-url/SKILL.md` | not possible | No listed tool captures a web page for annotation |
| Guard: the first mate may not hand work to built-in subagents instead of the crew | `docs/subagent-guard.md` | partly | The rule at the top of `SKILL.md`: the first mate never does a task itself and never hands task work to its own subagents, background agents or workflows; every task goes to a crew terminal, where the crewmate may run its own agents (the brief's Rules). Like firstmate's captain, it only splits, briefs, dispatches, checks and lands. Missing: the guard itself, a PreToolUse hook or deny rule that stops the first mate's Agent call; today only the text holds it |
| Guards on the watcher command and on `cd` in the primary session | `docs/arm-pretool-check.md` | not yet | PreToolUse hooks; unverified |
| Trace ids handed to every worker for outside observers | `docs/trace-context.md` | not yet | An environment variable at launch |
| Rules for contributing to firstmate's own repository | `.agents/skills/firstmate-self-repo/SKILL.md` | not applicable | Concerns firstmate's repo only |
| Test runner, lab sessions and CI helpers for firstmate itself | `docs/scripts.md` | not applicable | firstclaude's scripts carry their own plain test files |

Most important gap here: the subagent guard is text only (the rule at the top of `SKILL.md`); its hook is not built. It is the one extra that protects the core promise, that work goes to visible crewmates.

## Next

The ten `not yet` rows a daily user would feel most, in that order. Size: small is instruction text, medium is one script or one hook, large is new machinery. Items 2, 3, 5, 6, 9 and 10 are built (10 for a terminal the user opened), items 1 and 7 in part and item 8 in its small form; the rest is not.

1. A watcher nobody has to remember: the turn-end hook blocks or starts the watcher itself (the two turn-end rows). Step A built: `scripts/fc_watch_guard.py` blocks the stop once with the command (`launch.md` "The watcher guard"); the self-starting form is still open, medium to large, and needs a live test of the hook.
2. Built: a start-up digest that a session-start hook runs by itself (the two digest rows), `scripts/fc_digest.py`; worktree git state and unhandled events are not in it yet. Medium.
3. Built: a word list for plain words, and a last message that stands alone (the internal-words row and the outcomes row), in `talk.md`. Small.
4. Built in part: a declared wait that is not a stall (`scripts/fc_wait.py`, `watch.md`, the declared-wait row) with its ceiling `wait-cap`. Open: a re-check during the wait. Medium.
5. Built: after a merge, a scripted landed check, cleanup, and a refresh of the local base (the landed-script row and the refresh row), in `scripts/fc_land.py`. Medium.
6. Built: an open pull request that turns red, conflicts or gets changes requested wakes the first mate through the `pr` event (exit 16, `state: OPEN`, `health`, `failed_checks`), once per bad kind (the watch row and the pull-request health row), in `scripts/fc_watch.py` and `watch.md`. Medium.
7. Built in part: one first mate for all of the user's projects (`projects.md`, `scripts/fc_projects.py`, one crew in `fc_crew.py` and `fc_fill.py`, pointers in `fc_pointer.py`, one board in `fc_board.py`, `--repo` on every script). Open: clones, a single home, and a live test with two projects. Large.
8. Built in its small form: a validation step before a task counts as reported, the repo's own checks in a clean copy and its own push pipeline as the landing (`validate.md`, `scripts/fc_validate.py`). Firstmate's own tool (review, fix rounds, CI watch) stays out. Small to medium that way, large with firstmate's own tool.
9. Built: preferences and learned facts read at every start, in `memory.md`. Small.
10. Built for a user-opened terminal: a scout promoted in place to a ship, in `landing.md` step 9.4. Small. Open: a launched one, medium.

Cannot be built with these tools: seeing a crewmate's screen, answering its prompts, interrupting a turn, the clickable board, calm mode, page capture, a home on another machine. Not applicable: other terminal backends, other agents, firstmate's own repository and install.
