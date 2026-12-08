# ahoy

What the first mate does when the user says "ahoy" or `/firstclaude ahoy`. It follows firstmate's `/ahoy` and its status board: a board on the first ahoy, a recap on every later one, then the open decisions one at a time.

Files this page adds to `.firstclaude/`: `decisions.md` (open and closed decisions) and `away.md` (exists only while the user is away). It reads `crew.md`, `events.log` and `config.md` and does not change their shape.

A real user message is one the user typed. A crewmate's message, a background command that ended, a watcher wake-up and hook output are not user messages, even when they show up in the user's place in the session. An earlier "ahoy" is a real user message.

## Step 1: Which ahoy is this

1. Check that `ListAgents` and `SendMessage` are available, as in SKILL.md. If not, say so and stop.
2. If `.firstclaude/away.md` exists, the user is back. Do step 3 (recap) from the time in that file, then step 4, then delete `away.md`.
3. If `.firstclaude/crew.md` does not exist, or its crew table is empty: say in one line that there is no crew yet and continue with step 1 of SKILL.md (choose the crew). No board, no recap.
4. If this session holds no earlier real user message, do step 2 (board), then step 4.
5. Otherwise do step 3 (recap), then step 4. Do not show the board on a later ahoy unless the user asks for it ("board", "status", "where are we").

## Step 2: The board (first ahoy of a session)

The board is a full picture of now, never a list of changes since some earlier board. Building it changes nothing: no dispatch, no merge, no answer to a decision, no cleanup. The only writes allowed are the `orphaned` state from point 2 and `moot` from step 5.

1. Read `.firstclaude/crew.md`, `.firstclaude/config.md` and `.firstclaude/decisions.md`. A missing file is an empty one.
2. Call `ListAgents`. A crewmate from `crew.md` that is not listed: set its open tasks to `orphaned`, as in step 8 of SKILL.md.
3. For each task that is not `landed` or `dropped` and has a worktree: `git -C <worktree> log --oneline -5` and `git -C <worktree> status --short`.
4. For each task with a pull request: `gh pr view <url> --json state,mergedAt,url` and `gh pr checks <url>` (exit 0: all passed; exit 8: still running; anything else: failed or no checks, read the output).
5. Read the last 50 lines of `.firstclaude/events.log` if it exists. It shows what happened; it does not show what is true now. Points 2 to 4 do.
6. Show the board in exactly this shape. Every section is always there; an empty one gets its one sentence.

```markdown
Crew: <name> (idle), <name> (busy), <name> (not reachable)

**Needs you**: decisions from decisions.md with state open or held, pull requests ready to merge, a login or a click only you can give.
- <one line per item; a pull request with its full https:// URL>
(empty: "Nothing needs you right now.")

**Recently landed**: the last five tasks with state landed.
(empty: "Nothing has landed yet.")

**Running**: tasks in state sent or working, each with one line of what its worktree shows.
(empty: "Nothing is running.")

**Waiting**: tasks without a crewmate, reported tasks not yet checked, orphaned and taken-back tasks, each with what it waits for.
(empty: "Nothing is waiting.")
```

7. One line per item. Write what the task achieves, not its slug alone. Details stay in the briefs and reports.
8. An item appears in one section only. A running task that also has an open decision is listed under Running, and its decision under Needs you.

## Step 3: The recap (every later ahoy)

1. Find the user's last real message before this ahoy. The recap covers what came after it. The ahoy itself is not part of it.
2. Take the events from what is visible in this session after that message, and from the lines of `events.log` written after it. Do not call `ListAgents`, `git` or `gh` for the recap. It reports what happened, up to the last thing seen, and does not guess beyond it.
3. Say, in this order and only where something happened: what was finished, what landed, what failed, which decisions the first mate made itself, which new decisions wait for the user, what is still running.
4. Use outcome language: "the export now writes one file per month, the tests pass", not "the crewmate sent its report". Keep every pull request URL in full.
5. If the session was compacted and the last real message is no longer visible, say that the exact starting point is gone, and recap only what is visible plus `events.log` from the newest `Asked` or `Closed` time in `decisions.md`.
6. If nothing happened and no decision is open, say so in one sentence. If nothing happened but a decision is open, go to step 4 instead of saying nothing happened.

## Step 4: The decision walk

1. Read `.firstclaude/decisions.md` and take every row with state `open` or `held`. Add any decision that was put to the user earlier in this session, is not answered, and has no row yet; write its row first.
2. Count each decision once. Two wordings of the same question are one decision.
3. Before showing a decision, check that its subject still exists. If its task has landed or was dropped, or the question no longer arises, close it as `moot` (step 5) and say so in one line.
4. None left: say that no decision is open, and stop.
5. Pick the one with the largest effect: first what blocks the most tasks, then what cannot be undone, then what costs money, then the oldest. Say that this order is the first mate's pick and that the user may take another one first.
6. Show that one decision only, in one message that stands alone: what was asked and for which task, the choice, what each answer leads to, your recommendation and its reason. Use `AskUserQuestion` when there are 2 to 4 clear answers; plain text otherwise.
7. When the user answers, close the decision (step 5), act on the answer, then show the next one in the same form. Continue until none is left.
8. If the user writes about something else, answer that. The decision stays open and comes back at the next ahoy.

A decision is closed only when the user, in a later message, does one of these:
- picks one of the options, or gives their own answer to the question;
- grants or denies the approval that was asked for;
- declines to decide and says how to go on without it ("drop it", "your call");

or when it is `moot` (point 3). It is not closed by a message about another topic, by a "yes" that could belong to another question (ask which), by "later" (the row stays `open`, note the date in the Answer cell), by time passing, or by the first mate deciding it for itself after it was put to the user.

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

State is one of `open` (the user was asked), `held` (noted while the user is away, not asked yet), `answered`, `declined`, `moot`. Ids count up and are never reused. Rows are changed in place and never deleted. Times are local, `YYYY-MM-DD HH:MM`.

The first mate writes to it:
1. in the same turn in which it puts a decision to the user, before the question is sent;
2. when a crewmate's question or a report turns out to need the user (see Escalation in SKILL.md), even if it cannot ask right now;
3. in the turn the user answers, before acting on the answer: state, the answer in the user's own words, the time;
4. when a decision becomes `moot`, with the reason in the Answer cell.

A decision the first mate may settle itself gets no row. It appears in the recap as a decision made.

## Step 6: Away

Firstmate's away mode changes two things only, and both carry over: how the user is told, and what happens when a decision is theirs. It gives no extra permission.

1. The user says they are away ("afk", "back in two hours", "I am away"). That message is the go; do not ask anything back.
2. Write `.firstclaude/away.md`: the time, and the user's words unchanged. Tell the user in one message what keeps running, that decisions will be held for their return, and that nothing will be merged or pushed that would need their word.
3. While `away.md` exists: keep supervising as in step 6 of SKILL.md. Never call `AskUserQuestion` and never end a turn on a question.
4. A decision for the user comes up: if the words in `away.md` already answer it plainly, apply that answer and record the row as `answered` with those words. Otherwise write it as `held` and go on with every task that does not depend on it. A task that depends on it waits.
5. Landing rules do not loosen. Without `+yolo` in `config.md` nothing is merged; a permission prompt in a crewmate's terminal still waits for the user.
6. The user's next real message ends away mode: run step 1, point 2. Held decisions become `open` as they are shown.

Firstmate's quiet mode needs nothing here: the first mate already stays silent while it waits (step 6 of SKILL.md).

## Limits

- The first mate wakes only when a crewmate's message arrives or a background command ends. If neither happens while the user is away, nothing moves.
- `events.log` is written by the watch script; this page only reads it. Without it, the recap rests on the visible session alone.
- After a compaction the recap can miss events. `decisions.md` and `crew.md` do not.
