# firstclaude and firstmate: what matches and what does not

This file lists what [firstmate](https://github.com/kunchenguid/firstmate) does, row by row, and says for each row whether firstclaude does it too. It exists so that "exactly like firstmate" is a claim with evidence behind it; today the claim is false, and the tables show where.

Reading the firstclaude column:

- `same`: already in the current `SKILL.md`.
- `this round`: built in this round; the row names the file that carries it.
- `not yet`: could be built with ListAgents, SendMessage, background Bash, AskUserQuestion and the `claude` CLI, but is not built.
- `not possible`: needs something those tools cannot do.
- `not applicable`: only exists because of tmux, other harnesses, or firstmate's own repository.

Counts over the 116 rows below: 31 `same`, 24 `this round`, 49 `not yet`, 7 `not possible`, 5 `not applicable`.

Source paths are paths inside the firstmate repository.

## Talking to the first mate

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| The user talks to one agent only; workers never address the user | `AGENTS.md` | same | Intro and brief rules: a crewmate asks the first mate, never the user |
| Reports are outcomes, not mechanics, and the last message of a turn stands alone | `AGENTS.md` | same | "How the first mate talks"; `landing.md` "What reaches the user". A stand-alone message is asked for decisions only (`ahoy.md` step 4.6), not for every last message of a turn |
| Only real decisions reach the user, each with evidence, options and a recommendation | `AGENTS.md` | same | Escalation section |
| Waiting is silent; "nothing changed" is never a message | `AGENTS.md` | same | Step 6.1 |
| Internal words (worktree, brief, watcher, task id) are rewritten into plain words before the user sees them | `AGENTS.md` | not yet | A word list in `SKILL.md`; today only "plain outcomes" is asked for |
| Every pull request mention carries the full URL, copied from the record | `AGENTS.md` | this round | `landing.md` steps 5.4 and 5.7: the URL is kept in the PR cell of `crew.md` |
| The user is addressed as "captain" in every chat message, with a fixed one-line reply for a true no-op | `AGENTS.md` | same | `SKILL.md` "How the first mate talks" |
| A current, concrete user instruction overrides a standing rule, within its exact scope and never by analogy | `AGENTS.md` | not yet | A short precedence section in `SKILL.md` |
| `/ahoy`: recap of what happened since the user's last message, from the visible session only | `.agents/skills/ahoy/SKILL.md` | this round | `ahoy.md` step 3; differs: the recap also reads the History section of `crew.md`, `decisions.md` and `events.log`, so it survives a compaction |
| `/ahoy`: open decisions are walked through one at a time, most important first | `.agents/skills/ahoy/SKILL.md` | this round | `ahoy.md` step 4, with AskUserQuestion; the list comes from `decisions.md` |
| `/bearings`: fresh four-part digest of the whole fleet, read from disk and not from the chat | `.agents/skills/bearings/SKILL.md` | this round | `ahoy.md` step 2, read from `.firstclaude/`, git and `gh`; shown on the first ahoy of a session or when asked |
| `/bearings file` and `include PRs`: dated report file and live pull request lookup | `.agents/skills/bearings/SKILL.md` | this round | The `bearings` command skill (`skills/bearings`): `file` writes `.firstclaude/reports/status-<time>.md`, `include PRs` lists open pull requests with `gh pr list` |
| `/bearings lavish`: clickable board where the user answers decisions and clicks "merge" | `bin/fm-bearings-board.sh` | not possible | Nothing in this setup carries a click from a browser page back into the session |
| Decisions are durable records: held for the user, deferred to a date, closed only with the user's own words | `.agents/skills/captain-hold-lifecycle/SKILL.md` | this round | `ahoy.md`, `.firstclaude/decisions.md`; "later" notes the date, there is no defer-until date that wakes the first mate |
| The user can drop a note from outside the chat and gets a durable reply | `bin/fm-inbox.sh` | not yet | A file inbox under `.firstclaude/` that the watcher reports |

Most important `not yet` here: the note inbox. Without it the user can reach the first mate only by typing into its terminal.

## Crew and backends

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| The first mate starts its own workers; the user opens nothing | `bin/fm-spawn.sh` | this round | `launch.md`, `scripts/fc_launch.py`; narrower: the user chooses it per crew and caps it (`Launch up to <N>`, `SKILL.md` step 1.5), and the worktree and brief are made first (`SKILL.md` steps 3 and 4). A launch with a real `claude` session is untested; the scripts are tested with a stand-in process |
| Each worker runs somewhere the user can watch and type into | `README.md` | same | Crewmates are ordinary Claude Code terminals |
| Interrupt a running worker | `docs/agent-control.md` | not possible | No listed tool reaches into a running turn: a message waits until the turn ends, and `fc_launch.py stop` ends the whole session (`launch.md` Limits) |
| Every task gets a fresh worker in its own window, closed when the task is done; a worker is never reused for a new task | `bin/fm-spawn.sh`, `bin/fm-teardown.sh` | this round | Only as an option: `SKILL.md` steps 1.5, 5.3 and 6.8, a terminal the first mate opens takes one task and is closed with `fc_launch.py stop`. The default is the user's own terminals, which are reused and cleared only by the user (`SKILL.md` step 5.2 asks for /clear after `fresh-after` tasks); a launch with a real `claude` session is untested |
| Stop a worker and start a replacement in the same worktree with the brief and a progress note | `bin/fm-control.sh` | this round | `launch.md` "Stop" and "Relaunch"; the replacement is told to read `git log` and `git status`, there is no note written by the first mate |
| Text for the worker and lifecycle commands travel on separate channels | `docs/agent-control.md` | this round | `launch.md`: SendMessage for text, the script for start and stop |
| A message to a worker is a durable record plus a short doorbell, re-rung until acknowledged | `bin/fm-task-inbox-lib.sh` | not yet | Write the message to `.firstclaude/inbox/<slug>/`, send only the path, let the watcher re-send |
| Read the tail of a worker's screen | `bin/fm-peek.sh` | not possible | No tool reads another session's terminal; reading its transcript file is unverified |
| Answer a worker's trust or permission dialog | `.agents/skills/harness-adapters/SKILL.md` | not possible | A prompt in another terminal has to be clicked there (SKILL.md Limits) |
| Save a user-approved change of permission mode and relaunch the worker under it | `bin/fm-approval-failover.sh` | not yet | A launch flag recorded in `.firstclaude/config.md` |
| Semantic busy state per worker, not just "screen changed" | `bin/fm-busy-lib.sh` | same | ListAgents reports busy or idle |
| Ten terminal backends (tmux, Herdr, Zellij, cmux, Orca, Paseo, Rex, T3 Code, tern, hc) | `bin/fm-backend.sh` | not applicable | firstclaude has one transport and no multiplexer |
| Workers on other agents (Codex, Pi, Grok, OpenCode, Cursor and more) | `docs/configuration.md` | not applicable | Claude Code sessions only |
| Rules that pick model and effort per task | `bin/fm-dispatch-resolve.sh` | not yet | `--model` at launch, rules in `.firstclaude/config.md` |
| A declared cap on parallel workers per project, and a host headroom report | `bin/fm-capacity.sh` | not yet | A number in `config.md`; today the first mate asks the user |
| Worker tool exclusions and a pinned account per worker | `docs/configuration.md` | not yet | Launch flags; account pinning is unverified |

Most important `not yet` here: the durable message record. A SendMessage that arrives while a crewmate is compacting or restarting leaves no trace firstclaude can re-send from.

## Tasks and briefs

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| Two task shapes: ship (a change) and scout (a report, never a change) | `AGENTS.md` | same | Step 2.2 |
| Ship is the default; no scout when known evidence already answers | `AGENTS.md` | same | Steps 2.2 and 2.3 |
| A written brief per task, the user's words kept apart from the first mate's build notes | `bin/fm-brief.sh` | same | Step 4 |
| A change of the ask mid-task is appended to the brief in the user's words and relayed | `AGENTS.md` | same | Step 4, last paragraph |
| The brief names what is out of scope; unrequested hardening is a note, not work | `AGENTS.md` | same | Brief "Out of scope" |
| Workers send sparse events only, never progress chatter | `AGENTS.md` | same | Brief rule: started, a question, the final report |
| A durable queue of work items that outlives the session | `bin/fm-tasks-axi.sh` | same | Tasks and Backlog tables in `.firstclaude/crew.md` |
| Queued work is looked at again after every landing and dispatched when its blocker clears | `AGENTS.md` | this round | `crew-busy.md` and `SKILL.md` step 6.9: at every report, landing, user message and watcher wake-up, each idle crewmate gets the top ready Backlog item without asking; `landing.md` step 8.5 |
| Independent tasks start at once with no cap; touching the same file is a risk signal, not a reason to wait | `AGENTS.md` | same | Step 2.5: both are dispatched, the overlap is named as a risk in both briefs |
| A scout is promoted in place to a ship once building is authorised | `bin/fm-promote.sh` | not yet | Change the row's kind, give it a worktree, send a new brief |
| An investigation is complete only after its open questions for the user are inventoried | `.agents/skills/scout-completion/SKILL.md` | this round | `landing.md` step 9: no report file, no completion; every question for the user becomes a row in `decisions.md` and is not closed by the scout ending |
| A diagnosis or recommendation is evidence, never permission to change code | `AGENTS.md` | same | Scout rule in the brief |
| Requests are matched to one of many registered projects | `.agents/skills/project-management/SKILL.md` | not yet | firstclaude runs inside one repo |
| An escalation from a review gate is decided by the first mate when it is inside the accepted ask, and goes to the user only when it widens it | `.agents/skills/ask-user-authority/SKILL.md` | not yet | A paragraph in the Escalation section; today the line is drawn more loosely |

Most important `not yet` here: promoting a scout in place. Today a scout's finding becomes a new ship task with a new brief.

## Worktrees

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| One isolated worktree per task, never the user's checkout | `docs/architecture.md` | same | Step 3, for ship tasks; a read-only scout reads the main checkout and writes only its report under `.firstclaude/` |
| The worker checks it is in its own worktree before the first edit and stops otherwise | `bin/fm-brief.sh` | same | Brief rule for ship |
| The same worktree for the task's whole life, also across a relaunch | `.agents/skills/stuck-crewmate-recovery/SKILL.md` | same | Steps 3.3 and 6.7 |
| A worktree with uncommitted or unlanded work is never removed, never forced | `bin/fm-teardown.sh` | same | `landing.md` step 8.2 |
| A scout worktree is scratch and goes once the report exists | `AGENTS.md` | same | Step 3.2; `landing.md` step 9.5 |
| A script decides "has this landed", not the agent's impression | `bin/fm-landed-lib.sh` | not yet | A small check script (`git branch --merged`, PR state) |
| Warns when the user's own checkout was left on a task branch | `bin/fm-tangle-lib.sh` | not yet | A check at restart |
| The first mate does not write to the project at all, except a few guarded paths | `AGENTS.md` | same | Step 6.7: a task taken back goes to another crewmate or is relaunched; the first mate writes only under `.firstclaude/` |
| Configurable branch prefix and a base branch other than the default | `bin/fm-project-mode.sh` | this round | `landing.md` step 2, keys `branch-prefix` and `base` in `.firstclaude/config.md` |
| Worktrees come from a reusable pool | `docs/architecture.md` | not applicable | Belongs to the separate treehouse tool; plain `git worktree add` is used |
| Tool-authorship trailers are stripped from commit messages by a hook | `bin/fm-git-strip-ai-trailers.sh` | not yet | A `commit-msg` hook installed in each worktree |

Most important `not yet` here: the scripted landed check. Today removal safety rests on the first mate reading git output correctly.

## Supervision and recovery

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| A background watcher that costs no tokens and wakes the first mate only when something needs it | `bin/fm-watch.sh` | this round | `watch.md`, `scripts/fc_watch.py`, started with background Bash |
| Wakes are queued on disk and acknowledged only after they are handled | `bin/fm-wake-drain.sh` | not yet | `events.log` is append-only and has no acknowledgement: an event counts as reported when it fires, not when it was handled. Needs a handled mark per line that the first mate writes |
| Exactly one watcher per home | `docs/watcher-continuity.md` | this round | `watch.md`, `.firstclaude/watch.lock` |
| A worker's message is an event, not the current truth; read the state before acting | `bin/fm-crew-state.sh` | same | Step 6.2 |
| A report is a claim: read the diff and run the proof | `bin/fm-review-diff.sh` | same | Step 6.4 |
| Stuck worker ladder: look, answer from the brief, interrupt and redirect, relaunch, then report failure | `.agents/skills/stuck-crewmate-recovery/SKILL.md` | this round | `watch.md` detects and nudges, `launch.md` relaunches, then the user is told. Two rungs differ: "look" is git-only, and there is no interrupt-and-redirect (see the interrupt row above) |
| A worker's declared wait is told apart from a blocker and re-checked on its own slow schedule | `bin/fm-classify-lib.sh` | not yet | A "waiting on" message kind and a re-check time in `crew.md` |
| Periodic full review of every task even when nothing fired | `AGENTS.md` | not yet | A timer event in the watch script |
| A turn cannot end while work runs with no live watcher | `docs/turnend-guard.md` | not yet | `watch.md` offers an optional Stop hook (`--guard`) the user installs; it warns and does not block, so the turn still ends |
| The watcher is re-armed after each wake without the model having to remember | `docs/watcher-continuity.md` | not yet | Same Stop hook; this round the first mate restarts it by instruction |
| `/afk`: the user leaves; decisions are held, the user's parting words are a recorded mandate, a brief is given on return | `.agents/skills/afk/SKILL.md` | this round | `ahoy.md` step 6, `.firstclaude/away.md`; the return brief is the ahoy recap |
| `/quiet`: the user stays, routine wakes stay out of the chat | `.agents/skills/quiet/SKILL.md` | same | Step 6.1: firstclaude waits silently by design, so the `quiet` command skill only confirms what still reaches the user; there is no batching of routine events |
| An alarm when a held message cannot be delivered for too long | `docs/wedge-alarm.md` | not yet | A desktop notification from the watch script |
| Watching arbitrary long-running sources and "when X then do Y once" triggers | `bin/fm-procevent.sh` | not yet | Extra background commands; each exit is a wake |

Most important `not yet` here: the turn-end backstop. The watcher works only while the first mate remembers to restart it; the optional guard warns and does not block.

## Landing and project modes

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| Never merge without the user's word | `AGENTS.md` | same | Step 7; `landing.md` steps 4 and 6 |
| The repo's own rules outrank the skill | `AGENTS.md` | same | Step 7; `landing.md` step 1 |
| Mode `direct-PR`: the worker pushes and opens a pull request | `bin/fm-dod-lib.sh` | this round | `landing.md` step 5; differs: the first mate pushes and opens it after its own proof, a crewmate never pushes |
| Mode `local-only`: a clean branch, then a guarded fast-forward of the local main | `bin/fm-merge-local.sh` | this round | `landing.md` step 4: clean checkout on the base branch, the proven commit, fast-forward only |
| `+yolo`: standing permission to merge green, in-scope work | `.agents/skills/project-management/SKILL.md` | this round | `landing.md` steps 4 and 6, for local merges and pull requests; `.firstclaude/config.md` |
| Never merge red or with a required check still missing | `bin/fm-pr-merge.sh` | this round | `landing.md` steps 6.2 and 6.3. Red is covered by `gh pr checks`; a required check that never reported is covered by a `mergeStateStatus` test whose behaviour is unverified, and firstmate reads the required set itself |
| A reported pull request is registered and then watched for merge | `bin/fm-pr-check.sh` | this round | The URL is recorded (`landing.md` step 5.4); `watch.md` and `scripts/fc_watch.py` fire a `pr` event on `MERGED` or `CLOSED`. Limits: it polls about every 2 minutes (`--pr-interval`) and needs `gh` with a login; without them `landing.md` step 5.9 falls back to looking at set moments |
| Mode `no-mistakes`: a full review, test and CI pipeline before the pull request; firstmate's default | `.agents/skills/validation-supervision/SKILL.md` | not yet | Needs the separate no-mistakes tool; unverified on Windows |
| A mixed policy: internal tooling goes direct, product work goes through the pipeline | `.agents/skills/project-management/SKILL.md` | not yet | Depends on the row above |
| A ready pull request that later turns red or conflicts wakes the first mate | `bin/fm-pr-poll.sh` | not yet | One more check in the watch script |
| GitLab, Forgejo, Gerrit and upload-only review tools | `docs/gerrit-forge-integration.md` | not yet | `glab` or `tea` from Bash; GitHub only this round |
| A lane waiting only on human review is parked without an agent and revived on review activity | `bin/fm-park.sh` | not yet | Stop the crewmate, let the watcher relaunch it |
| After a merge, the worktree is cleaned and the local clone refreshed and pruned | `bin/fm-fleet-sync.sh` | not yet | `git fetch --prune` plus the landed check |
| Follow-up on the user's own open contributions: maintainer comments, unanswered reviews | `bin/fm-contributions.sh` | not yet | `gh` polling in the watch script |

Most important `not yet` here: the validation pipeline mode. It is firstmate's default delivery path and firstclaude has no equivalent gate between "committed" and "pull request".

## State and restart

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| All state on disk; a restart is a non-event | `docs/architecture.md` | same | Step 8, `.firstclaude/` |
| On start, records are reconciled against what is really there | `.agents/skills/session-start-recovery/SKILL.md` | same | Steps 8.1 to 8.4 |
| A dead worker's worktree and commits are kept and offered for continuation | `.agents/skills/stuck-crewmate-recovery/SKILL.md` | same | Step 8.4, state `orphaned` |
| One ordered start-up digest produced by one command | `bin/fm-session-start.sh` | not yet | A `fc_start.py` that prints crew, tasks, git state and open events |
| The digest runs by itself when the session opens | `docs/sessionstart-nudge.md` | not yet | A SessionStart hook; unverified |
| A lock so two first mates cannot run the same home; the loser stays read-only | `bin/fm-lock.sh` | not yet | A lock file with pid under `.firstclaude/pids/` |
| Toolchain check with consent before installing anything | `bin/fm-bootstrap.sh` | not yet | Check `git`, `gh`, `python`, `claude` at start; today only the two tools are checked |
| User preferences and learned facts kept in files that are read at every start | `docs/configuration.md` | not yet | `.firstclaude/preferences.md`, read in step 8 |
| `/stow`: before a reset, save what exists only in the chat and keep the memory files within a size budget | `.agents/skills/stow/SKILL.md` | this round | The `stow` command skill (`skills/stow`), in a simple form: it writes what is only in the chat into `crew.md`, `decisions.md`, the brief and `config.md`. It lacks memory tiers, a size budget and decay |
| An append-only activity file with a documented format that other tools can follow | `docs/fleet-ledger.md` | not yet | `.firstclaude/events.log` could serve once its line format is written down as a contract |
| Every task's status history is kept and archived | `docs/configuration.md` | same | `crew.md` "# History": one line per state change with its time; the State cell stays the current state |

Most important `not yet` here: the session lock. Two terminals that both start firstclaude in one repo will both write `crew.md`.

## Scale: projects, secondmates, remote hosts

| firstmate capability | source | firstclaude | how |
|---|---|---|---|
| One first mate for all of the user's projects, with a registry and clones | `.agents/skills/project-management/SKILL.md` | not yet | A projects table and one state folder outside any single repo |
| Add, create and remove projects, with consent before anything public and a preflight before removal | `.agents/skills/project-management/SKILL.md` | not yet | Instructions plus `gh repo create` after an explicit yes |
| Delivery mode stored per project | `bin/fm-project-mode.sh` | this round | `landing.md`, one mode in `.firstclaude/config.md` for the one repo |
| Secondmates: persistent sub-first-mates with their own home, queue and scope | `.agents/skills/secondmate-provisioning/SKILL.md` | not yet | A peer session running firstclaude in another repo, reporting by SendMessage |
| Work is routed to a secondmate by its written scope; queued items can be handed over | `bin/fm-backlog-handoff.sh` | not yet | Depends on the row above |
| A secondmate reaches the user only through a parent channel | `docs/secondmate-parent-channel.md` | not yet | Depends on secondmates |
| A whole home on another machine over SSH | `docs/remote-secondmates.md` | not possible | ListAgents and SendMessage reach one machine; an SSH route is unverified |
| Preferences and local settings pushed from the primary to secondmates | `bin/fm-config-push.sh` | not yet | Depends on secondmates |

Most important `not yet` here: more than one project. firstclaude's state lives inside one repo, so a second repo is a second, unrelated first mate.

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
| Guard: the first mate may not hand work to built-in subagents instead of the crew | `docs/subagent-guard.md` | not yet | A PreToolUse hook or a deny rule; today nothing stops it |
| Guards on the watcher command and on `cd` in the primary session | `docs/arm-pretool-check.md` | not yet | PreToolUse hooks; unverified |
| Trace ids handed to every worker for outside observers | `docs/trace-context.md` | not yet | An environment variable at launch |
| Rules for contributing to firstmate's own repository | `.agents/skills/firstmate-self-repo/SKILL.md` | not applicable | Concerns firstmate's repo only |
| Test runner, lab sessions and CI helpers for firstmate itself | `docs/scripts.md` | not applicable | firstclaude's scripts carry their own plain test files |

Most important `not yet` here: the subagent guard. It is the one extra that protects the core promise, that work goes to visible crewmates.

## What "exactly like firstmate" would still need

Ordered by how much a daily user would notice. Items of this round are left out.

1. A validation pipeline before the pull request. Sketch: `landing.md` gains a mode in which the crewmate runs a fixed review, test and CI sequence and reports only when it is green; using firstmate's own pipeline tool needs it installed and is unverified on Windows.
2. Many projects under one first mate. Sketch: move state to a folder outside the repos and add a projects table with one mode per project.
3. No turn ends blind and the watcher re-arms itself. Sketch: the `--guard` Stop hook of `watch.md` blocks instead of warning, or starts the watcher; needs a verification pass on hooks before it can be promised.
4. Seeing a crewmate's screen and answering its prompts. Cannot be built: no listed tool reads or types into another terminal. Launching crewmates with a permission mode that prompts less reduces the need and does not remove it.
5. Start-up digest, session lock and toolchain check. Sketch: one `fc_start.py` that takes the lock, checks tools, and prints crew, tasks, git state and unhandled events.
6. Scout promotion. Sketch: one short rule in `SKILL.md` step 2; no script.
7. Memory: preferences and learnings, and `/stow` with tiers and decay. Sketch: two files under `.firstclaude/` read at start; today `/stow` only moves chat-only facts into the existing files.
8. Secondmates. Sketch: a peer session that runs firstclaude in its own repo and reports to the parent by SendMessage; remote hosts cannot be reached with ListAgents and SendMessage.
9. Other forges, parked review lanes, a wake when a pull request turns red, acknowledged wakes, contribution follow-up. Sketch: more checks in the watch script, each a `gh`, `glab` or `tea` call.
10. Relay, mail, voice, quota arrays, self-update. Sketch: each is a separate poller or instruction file; none is started.
11. Calm mode, the clickable board and page capture. Cannot be built with the listed tools.
12. Other terminal backends and other agent harnesses. Not applicable: they are the part of firstmate that firstclaude replaces.
