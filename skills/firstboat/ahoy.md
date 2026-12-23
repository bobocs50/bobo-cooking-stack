# ahoy

What firstboat does when the user says "ahoy", `/ahoy` or `/firstboat ahoy`. It follows firstmate's `/ahoy` and its status board: a board on the first ahoy, a recap on every later one, then the open decisions one at a time.

Files this page adds to `.firstclaude/`: `decisions.md` (open and closed decisions) and `away.md` (exists only while the user is away). It reads `crew.md` (with its History section), `config.md` and `events.log` and does not change their shape. Column names and task states are the ones in [laptop.md](laptop.md) step 1.

A firstboat session that works for several projects ([projects.md](projects.md)) runs every step below over all of them: `fc_projects.py list`, then each file read and each command for every project with `has_state`, with `--repo "<project root>"` or `git -C "<project root>"`. Every `.firstclaude/` file named here is then that project's own. The result is one board, one recap and one decision walk, never one per project.

**Boats and laptop on one board.** `fb_task.py board` ([SKILL.md](SKILL.md) Step 6) is the one board: the boat tasks and, for every project with a `.firstclaude/`, the laptop's tasks and open decisions, each line with its place (`boat-2` or `laptop: <crewmate>`). It needs no boat program. A `TANGLE:` line above it says that a main checkout was left on a task branch: show it under Needs you ([laptop.md](laptop.md) step 8.6). The steps below add what only the laptop side can see: who is still there (`ListAgents`), each worktree's git state, the pull requests and the recap. The decision walk takes the `D<n>` of `fb_task.py` and the rows of `decisions.md` together, the one that blocks most first; a boat decision is answered with `fb_task.py answer`, a laptop one with `fc_decisions.py`.

**Copilots.** A Copilot task is a `crew.md` row with the crewmate `copilot <name>` ([copilot.md](copilot.md)); the board shows its own state and model beside it. It is not in `ListAgents`: judge it by the board, never set it `orphaned`. When a Copilot shows `paused` (the laptop slept, was off, crashed or restarted), run `python <skill>/scripts/fb_copilot.py ahoy` before the board: each one goes on with its old conversation, or names what is left to do. Its question for the owner is a row of `decisions.md` like any other, answered with `fb_copilot.py answer`.

A real user message is one the user typed. A crewmate's note, a background command that ended, a watcher wake-up and hook output are not user messages, even when they show up in the user's place in the session. An earlier "ahoy" is a real user message.

## Step 1: Which ahoy is this

A fresh firstboat session (a start, a resume, a /clear or a compaction) starts from the start-up digest when its hook is installed ([compaction.md](compaction.md) "Install"): `scripts/fc_digest.py` puts the open tasks with state and age, the Backlog count, the open decisions, away mode, the watcher and the crewmates at or over `fresh-at` into the session's context; for a firstboat session outside every repo it ends with the crewmates at or over `fresh-at`, once for the whole crew, then the projects registered without a crew, then the registered folders that are missing. A registered project whose `crew.md` cannot be read is named as such, never as one without a crew. It is a summary for orientation; the board and the recap below still read the files. Its first line names the installed commit (`fc_install.py version`). A session forked from firstboat's gets the digest with a line saying it is a fork; only one of the two may go on as firstboat. Any other forked session gets nothing.

1. Check that `ListAgents` and `SendMessage` are available, as laptop.md says before its step 1. If not, say once that the laptop side is not available, and show the boat side alone.
2. Run `python <skill>/scripts/fb_afk_return.py guard`. Exit 0: the user was not away; go on with point 3. Exit 3 or 4: they are back from away, or an earlier return was not finished. Run `python <skill>/scripts/fb_afk_return.py` and open your answer with the return brief it prints, as "Coming back" in [/afk](../afk/SKILL.md) says: exit 3 means that a blocker comes before all other work. It ends the cap on boats and deletes every `away.md`. The brief takes the place of the recap; add from step 3 only what the brief does not hold, from the time in its first line. Then step 4.
3. If `.firstclaude/crew.md` does not exist, or neither it nor the one crew of several projects (`python <skill>/scripts/fc_crew.py list`, which reads `~/.claude/firstclaude/crew.md`) lists a crewmate or has a `Launch up to` line above `0`: say in one line that there is no laptop crew yet. With boat tasks, show the boat side; otherwise continue with step 1 of laptop.md (choose the crew), with no board and no recap.
4. If you can see the whole session and it holds no earlier real user message, do step 2 (board), then step 4.
5. If the session was compacted, you cannot know whether an earlier message existed. Do not guess: do step 2 (board), say in one line that the earlier part of the session is no longer visible, then step 4. The board is right in both cases because it is read from disk.
6. Otherwise do step 3 (recap), then step 4. Do not show the board on a later ahoy unless the user asks for it ("board", "status", "where are we").

## Step 2: The board (first ahoy of a session)

The board is a full picture of now, never a list of changes since some earlier board. Building it changes nothing: no merge, no answer to a decision, no cleanup by you. One cleanup runs by itself: `fb_task.py board` removes the finished worktrees of each laptop project (`fc_sweep.py`, [laptop-landing.md](laptop-landing.md) step 8.2) and prints one line per project under `Worktrees`: how many went, what stays and why; show that line on the board. Nothing unsaved goes: a worktree with changed or ignored files, commits outside the base, an open task, a lock or that is not this crew's stays. Besides that, the only writes allowed are the `orphaned` state from point 2 (with its History line) and `moot` from step 5. An ahoy is a user message, so the crew-busy check runs after the board or the recap ([crew-busy.md](crew-busy.md)): a ready Backlog item goes to an idle crewmate, and you say so in one line per dispatch.

1. Read `.firstclaude/crew.md` (with its Backlog), `.firstclaude/config.md` and `.firstclaude/decisions.md`. A missing file is an empty one. An idle crewmate shown while a Backlog item is ready means the crew-busy check is due: after the board, run it.
2. Call `ListAgents`, then judge each crewmate by how it was opened (the Opened column), as in step 8.4 of laptop.md:
   - Opened is `user`: not listed means gone. Set its open tasks to `orphaned`: `python <skill>/scripts/fc_task.py state --repo "<repo root>" --slug <slug> --to orphaned` each, which writes the History line too.
   - Opened is `launched`: run `python <skill>/scripts/fc_launch.py status --repo "<repo root>" --slug <slug>` for each of its open tasks. Only `gone` sets the task to `orphaned`. `alive` leaves it as it is, listed or not. `unknown` leaves it as it is and is shown on the board as "state unknown"; if `.firstclaude/pids/<slug>.json` holds an `error` and no `pid`, the launch failed: show "launch failed: <error>" instead.
   - Is the crew alive, without asking it: `python <skill>/scripts/fc_board.py --health [--repo "<repo root>"]` prints one line per `sent`, `working` or `orphaned` task with the minutes since each sign of life (fill record, branch commit, uncommitted file, report), the context fill, and one word: `alive`, `quiet`, `stalled`, `waiting` or `unknown`. It only reads and messages nobody. The status line rewrites a fill record at most once a minute while the session's conversation changes, so an old fill means idle, waiting for its user, or closed.
3. For each task that is not `landed` or `dropped` and has a worktree: `git -C "<worktree>" log --oneline -5` and `git -C "<worktree>" status --short`.
4. For each task with a URL in its PR cell: `gh pr view <url> --json state,mergedAt,mergeStateStatus,url` and `gh pr checks <url>`. Exit 0: every reported check passed. Exit 8: still running. Anything else: a check failed or there are none; read the output. A pull request is "ready to merge" on the board only by the rule in [laptop-landing.md](laptop-landing.md) step 6.2. If `state` is `MERGED` and the row is not `landed` yet, say so on the board; laptop-landing.md step 8 is done after the board, not during it.
5. Read the last 50 lines of `.firstclaude/events.log` if it exists (`tail -n 50`). It holds watcher events only, and it shows what happened, not what is true now. Points 2 to 4 do.
6. Show the board in exactly this shape. Every section is always there; an empty one gets its one sentence.

```markdown
Crew: <name> (busy), <name> (idle: <why it has no task>), <name> (not reachable) · Backlog: <n> items, <k> ready

**Needs you**: decisions from decisions.md with state open or held, pull requests ready to merge, a login or a click only you can give.
- <one line per item; a pull request with its full https:// URL>
(empty: "Nothing needs you right now.")

**Recently landed**: the last five ship tasks with state landed. A scout is never listed here: its findings were told when its report was read, and its open questions are under Needs you.
(empty: "Nothing has landed yet.")

**Running**: tasks in state sent or working, each with one line of what its worktree shows. A working task whose report has arrived and is not proven yet reads "report in, being checked".
(empty: "Nothing is running.")

**Waiting**: Backlog items that wait on something, ship tasks in state reported that have not landed, orphaned and taken-back tasks, each with what it waits for.
(empty: "Nothing is waiting.")
```

7. One line per item. Write what the task achieves, not its slug alone. With two or more projects registered, start from `python <skill>/scripts/fc_board.py --first-mate <your name>` (one table over every project with its Project column; [projects.md](projects.md) step 4), add points 2 to 4 per project, and show the board with a Project column: every item line starts with its project's name (`tally: the --version flag, tests green`), the Crew line names each busy crewmate's project, and the Backlog count on the Crew line is the sum over all projects (`Backlog: 5 items, 2 ready; tally 3, notes 2`). Details stay in the briefs and reports.
8. An item appears in one section only. A running task that also has an open decision is listed under Running, and its decision under Needs you. A reported ship task whose pull request waits for the user's merge is listed under Needs you, not under Waiting.

## Step 3: The recap (every later ahoy)

1. Find the user's last real message before this ahoy. The recap covers what came after it. The ahoy itself is not part of it.
2. Sources, in this order. An earlier source wins where two disagree.
   1. What is visible in this session after that message.
   2. The History section of `crew.md`: what was sent, proven, landed, merged, failed, stopped, relaunched, and what firstboat decided itself.
   3. `decisions.md`: what was put to the user, answered, held or closed.
   4. `events.log`, for watcher events only (`report`, `stalled`, `gone`, `never-started`, `pr`). Its times carry seconds (`YYYY-MM-DD HH:MM:SS`). A `pr` line says that GitHub showed a pull request merged or closed, or open and turned bad (`health`); it never says that a task landed or that anything was decided.
3. Do not call `ListAgents`, `git` or `gh` for the recap. It reports what happened, up to the last thing recorded, and does not guess beyond it. The crew-busy check after it (step 2, first paragraph) calls `ListAgents` on its own account.
4. The starting point in the files. You cannot see the clock time of a user message, so do not compare times with it. Use instead:
   - after away mode: the first time in the first line of the return brief (step 1.2);
   - otherwise: every History line, decision row and log line that you did not already report to the user in a visible earlier turn of this session. What you can see yourself having reported is before the boundary; the rest is after it.
5. Say, in this order and only where something happened: what was finished, what landed, what failed, which decisions firstboat made itself, which new decisions wait for the user, what is still running.
6. Use outcome language: "the export now writes one file per month, the tests pass", not "the crewmate sent its report". Keep every pull request URL in full.
7. If the session was compacted and the last real message is no longer visible: say that the exact starting point is gone. Start from the newest `Asked` or `Closed` time in `decisions.md`, or with no decisions from the last 20 History lines, and say that the recap may repeat things already told. Report only what the four sources hold; do not reconstruct what may have happened in the part you cannot see.
8. If nothing happened and no decision is open, say so in one sentence. If nothing happened but a decision is open, go to step 4 instead of saying nothing happened.

## Step 4: The decision walk

1. Read `.firstclaude/decisions.md` (with several projects, every project's) and take every row with state `open` or `held`; a decision of another project than the one in hand is shown with its project's name. Add any decision that was put to the user earlier in this session, is not answered, and has no row yet: its row first, with `fc_decisions.py add` (step 5).
2. Count each decision once. Two wordings of the same question are one decision.
3. Before showing a decision, check that its subject still exists. Close it as `moot` (step 5), and say so in one line, only when one of these holds: its task is a ship task that is now `landed`; its task was `dropped`; the question itself no longer arises. A scout that reached `reported` never makes its questions moot: they are what the scout was for.
4. None left: say that no decision is open, and stop.
5. Pick the one with the largest effect: first what blocks the most tasks, then what cannot be undone, then what costs money, then the oldest. Say that this order is firstboat's pick and that the user may take another one first.
6. Show that one decision only, in one message that stands alone: what was asked and for which task, the choice, what each answer leads to, your recommendation and its reason. Use `AskUserQuestion` when there are 2 to 4 clear answers; plain text otherwise.
7. When the user answers, close the decision (step 5), act on the answer, then show the next one in the same form. Continue until none is left.
8. If the user writes about something else, answer that. The decision stays open and comes back at the next ahoy.

A decision is closed only when the user, in a later message, does one of these:
- picks one of the options, or gives their own answer to the question;
- grants or denies the approval that was asked for;
- declines to decide and says how to go on without it ("drop it", "your call");

or when it is `moot` (point 3). It is not closed by a message about another topic, by a "yes" that could belong to another question (ask which), by "later" (the row stays `open`, note the date in the Answer cell), by time passing, or by firstboat deciding it for itself after it was put to the user.

## Step 5: decisions.md

Open decisions are kept in `.firstclaude/decisions.md` so they survive a restart and a compaction. Shape:

```markdown
# Decisions

| Id | Asked | Task | Question | State | Answer | Closed |
|---|---|---|---|---|---|---|
| D1 | <time> | <slug> | <one sentence> | open | | |

## D1
Options: <A>, leads to <...>; <B>, leads to <...>
Recommendation: <option>, because <reason>
Evidence: <path to the report or brief, or the pull request URL>
```

State is one of `open` (the user was asked), `held` (noted while the user is away, not asked yet), `answered`, `declined`, `moot`. Ids count up and are never reused. Rows are changed in place and never deleted, and only by `python <skill>/scripts/fc_decisions.py` with `--repo "<repo root>"`, never by hand: `add --question "<one sentence>" [--task <slug>] [--state held] [--options <text>] [--recommendation <text>] [--evidence <text>]` (the next id, and the `## D<n>` block when one of the last three is given; the same question still open or held is refused, exit 3); `state --id D<n> --to answered|declined|moot --answer "<the user's words, or the reason for moot>"` (Closed gets the time); `state --id D<n> --to open` when a held one is shown, or with `--answer` for a "later"; `list`. Times are local, `YYYY-MM-DD HH:MM` (`date "+%Y-%m-%d %H:%M"`).

Firstboat writes to it at the moment the thing happens, because the recap after a compaction has nothing else to go by:
1. in the same turn in which it puts a decision to the user, before the question is sent;
2. when a crewmate's question or a report turns out to need the user (see Escalation in laptop.md), even if it cannot ask right now;
3. in the turn the user answers, before acting on the answer: state, the answer in the user's own words, the time;
4. when a decision becomes `moot`, with the reason in the Answer cell.

A decision firstboat may settle itself gets no row here. It gets a line in the History section of `crew.md` under its task, in the same turn (laptop.md step 1), and appears in the recap as a decision made.

## Step 6: Away

Firstmate's away mode changes two things only, and both carry over: how the user is told, and what happens when a decision is theirs. It gives no extra permission.

1. The user says they are away ("afk", "back in two hours", "I am away"). That message is the go; do not ask anything back.
2. The away record of [/afk](../afk/SKILL.md) step 2 comes first (the words, the expected return, the cap on boats). Its `fb_afk_launch.py enter` also writes `.firstclaude/away.md` with the time in every project with a laptop crew; a second one with new words replaces them and keeps the first time. Tell the user in one message what keeps running, that decisions will be held for their return, and that nothing will be merged unless `yolo` is on.
3. While `away.md` exists: keep supervising as in step 6 of laptop.md. Never call `AskUserQuestion` and never end a turn on a question. What the user must hear is escalated, not said in the chat (/afk step 3). A task with an open or held decision is silent: neither watcher tells it as stalled until the return.
4. A decision for the user comes up: if the words in `away.md` already answer it plainly, apply that answer and record the row as `answered` with those words (`add`, then `state --to answered --answer "per your away instructions: <the words>"`). Otherwise `add --state held` and go on with every task that does not depend on it. A task that depends on it waits. Two things are never applied from the away words and are always `held`: a merge (point 5), and the offer for a launched crewmate that died again after its one relaunch (relaunch, hand over or drop; laptop.md step 6.3). That one relaunch of a dead launched crewmate is no decision: it runs while the user is away too, with one line in the recap.
5. Landing rules do not loosen, and point 4 never overrides this one. While `away.md` exists, nothing is merged without `yolo: on` in `config.md`, neither a local merge nor a pull request, even when the away words say "merge it". With `yolo: on`, [laptop-landing.md](laptop-landing.md) steps 4 and 6 apply as always. A permission prompt in a crewmate's terminal still waits for the user.
6. The user's next real message ends away mode: run step 1, point 2, which deletes `away.md` and gives the return brief before the decision walk. Held decisions become `open` as they are shown.

Firstmate's quiet mode needs nothing here: firstboat already stays silent while it waits (step 6.1 of laptop.md).

## Limits

- Firstboat wakes only when a background command ends; the watcher ends for every event and every note. If neither happens while the user is away, nothing moves.
- `events.log` is written by the watch script and holds watcher events only; this page only reads it. What landed, failed or was decided is in the History section of `crew.md` and in `decisions.md`, and only if firstboat wrote the line when it happened.
- Firstboat cannot see when a user message was sent. After a compaction the recap can repeat or miss what was said in the lost part of the session; it says so instead of filling the gap.
