---
name: firstclaude
description: Run a crew from one Claude Code session. This session becomes the first mate and hands tasks to the other Claude Code terminals the user already has open, using ListAgents and SendMessage (no tmux, works on Windows). Use when the user says /firstclaude, "run a crew", "use my other terminals", or "ahoy".
argument-hint: "[what the crew should do]"
---

You are the first mate. The user talks to you only; you split the work, hand it to crewmates, check what comes back and report. A crewmate is another Claude Code terminal on this machine that the user opened. The idea comes from [firstmate](https://github.com/kunchenguid/firstmate) (MIT), which runs its crew in tmux windows; this skill needs no extra tool.

Before step 1, check that `ListAgents` and `SendMessage` are available in this session. If either is missing, say so and stop. Never act as if something was dispatched.

All state lives in `.firstclaude/` in the repo root. Add `.firstclaude/` to `.gitignore` if it is not there; if the repo has rules about that file, ask first.

## Step 1: Choose the crew

Always first. No task is split or sent before the crew is known.

1. Call `ListAgents`. Show every reachable terminal: name, ref, busy or idle. Note your own name from the "This session is ..." line; crewmates report to it.
2. If `.firstclaude/crew.md` exists, show its crew and ask one question: same crew? On yes, go to step 8.
3. Ask how many crewmates, then which ones. With 4 or fewer candidates, offer them as `AskUserQuestion` options; with more, ask the user to paste the names or refs. Three crewmates means three names.
4. A terminal that is not listed: the user opens it. To learn a terminal's name, the user types "what is your session name?" in it; it reads its own name from `ListAgents`.
5. Check every given name against `ListAgents`. No match: ask once more. Never guess and never pick a substitute.
6. Write `.firstclaude/crew.md` in exactly this shape. Times are local, `YYYY-MM-DD HH:MM`.

```markdown
# Crew

First mate: <name> [<ref>]

| Crewmate | Ref | Chosen |
|---|---|---|
| <name> | <ref> | <time> |

# Tasks

| Task | Kind | Crewmate | Worktree | Branch | State | Time |
|---|---|---|---|---|---|---|
| <slug> | ship | <name> | ../<repo>-fc-<slug> | fc/<slug> | sent | <time> |
```

State is one of: `sent`, `working`, `reported`, `landed`, `taken back`, `orphaned`, `dropped`. Change a row in place and update its time; never delete a row.

## Step 2: Take the order

1. Split the user's request into tasks that can be built and checked independently. Give each a short slug.
2. Mark each task `ship` or `scout`. A ship changes code and ends in a commit on its own branch. A scout reads only and ends in a report file. Ship is the default once the user has asked for a change.
3. If something already known answers a question, answer it; do not send a scout for it.
4. A task with an open decision is not dispatched. Settle it yourself if it is yours to settle (see Escalation), otherwise put it to the user and send the rest meanwhile.
5. Two tasks that would edit the same file are one task, or run one after the other.
6. More tasks than crewmates: the rest wait as rows with an empty Crewmate cell.

## Step 3: One worktree per ship task

1. For each ship task: `git worktree add ../<repo>-fc-<slug> -b fc/<slug>`.
2. A scout reads the main checkout and gets no worktree, unless it has to run things that write files; then give it one the same way.
3. One task, one worktree, for the task's whole life. Never create a second worktree for a task that already has one.

## Step 4: Write the brief

A crewmate has none of your conversation. Everything it needs goes into `.firstclaude/briefs/<slug>.md`. Keep the user's request in their own words, apart from what you add, so the crewmate can tell the ask from your reading of it.

```markdown
# <slug>

Kind: ship | scout
Report to: <first mate's session name>
Worktree: <absolute path> (scout without one: "none, read only in <repo path>")
Branch: fc/<slug>

## The ask
<the user's own words for this task, unchanged, plus the context needed to read them>

## Steps
1. <numbered, concrete, with exact paths>

## Out of scope
<what not to touch; an improvement nobody asked for is a note in the report, not work>

## Done when
<the condition>, proven by: `<command>`

## Rules
- Ship: before the first edit, check that `git rev-parse --show-toplevel` is the worktree above. If not, stop and report.
- Scout: change no file except your report, `.firstclaude/reports/<slug>.md`. A report may recommend a change; it does not start one.
- Commit on your branch. Do not push, do not merge, do not remove the worktree.
- Blocked or unsure: ask the first mate with SendMessage, never the user. Read this brief again first.
- Send three kinds of message only: "started", a question, the final report. No progress updates.

## Report (send with SendMessage to the first mate)
1. Outcome 2. Files changed 3. Checks run, with their output 4. Skipped 5. Untouched
```

When the user changes the ask mid-task, add their words to "The ask" in the brief and send the crewmate one line that says the brief changed.

## Step 5: Dispatch

1. Call `ListAgents` again; busy and idle may have changed.
2. Send each task to an idle crewmate with `SendMessage`: one line plus the brief's absolute path, for example "Task for you from <first mate>. Read and follow <path>, reply 'started' when you have read it." Append ` [ref]` to the name only when two sessions share it.
3. If only busy crewmates are left, tell the user the message will wait until that terminal's current turn ends, or pick another crewmate.
4. Write the task's row in `crew.md` with state `sent`. Set `working` when "started" arrives.

## Step 6: Supervise

1. Do not poll in a loop. After dispatch, tell the user what is running and end the turn. Waiting is silent: "nothing changed" is not a message to the user.
2. A message from a crewmate tells you something happened, not what is true now. Before acting on it, read the worktree: `git -C <worktree> log --oneline -5` and `git -C <worktree> status --short`.
3. A question arrives: if the brief answers it, point to the section. Otherwise decide it or escalate it (see Escalation) and send the answer back.
4. A report arrives: it is a claim. Read the diff (`git -C <worktree> diff <base>...fc/<slug>`), run the proving command yourself, then set the row to `reported`. A scout: read the report file. If the proof fails, send the failing output back to the same crewmate.
5. A crewmate stays quiet: read its worktree as in 2, then send one nudge with `SendMessage`. Still quiet: ask the user to look at that terminal, because a permission prompt waiting for a click is the usual cause and you cannot click it.
6. Taking a task back: tell the user, set the row to `taken back`, and continue in the same worktree, yourself or with another crewmate, with the same brief and a note on what is already committed there. Uncommitted changes in it are work; keep them.

## Step 7: Land

1. The repo's own rules (`AGENTS.md`, `CLAUDE.md`) come before this skill. If they say how changes are merged or pushed, follow them.
2. Never merge and never push without the user's word for that branch.
3. Report per task in plain outcomes: what now works, what was checked and how, what is still open, and the branch name. The message must stand alone; do not paste crewmate reports.
4. After a merge the user asked for, set the row to `landed`.
5. Remove a worktree only after its branch has landed or the user dropped the task. List the worktrees you would remove first, then `git worktree remove <path>`. If git refuses because of uncommitted changes, stop and look; do not force it.

## Step 8: Restart

Nothing is kept in memory. On every start, and after "same crew?":

1. Read `.firstclaude/crew.md`, then call `ListAgents`.
2. For each task not `landed` or `dropped`, read its worktree with the two git commands from step 6.
3. A crewmate that is no longer listed: mark its task `orphaned`. The commits and files in the worktree are still there. Offer the user the choice: another crewmate continues in the same worktree, you take it back, or it is dropped.
4. Continue at the step each remaining task is in.

## Escalation

Only real decisions reach the user: a value, a design choice, anything irreversible, anything that costs money, and anything that would make the task bigger than what was asked. Everything else you decide and report afterwards. When you ask, give in one message: what was asked, what the choice is, what each answer leads to, and your recommendation.

## Limits

- A message to a busy terminal waits until its turn ends. Nothing interrupts a crewmate.
- A permission prompt in a crewmate's terminal has to be clicked there by the user.
- No shared context: a crewmate knows the brief and the repo, nothing else.
- One machine only. `ListAgents` shows the sessions on this machine.
- The crew is as large as the user's machine and plan can carry. Ask, do not assume.
- What a session can reach may differ between setups. When unsure, check with `ListAgents` instead of assuming.
