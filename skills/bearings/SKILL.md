---
name: bearings
description: The status board on demand for both crews, a firstclaude crew of terminals and a firstboat order on rented boats. Use when the user types /bearings (optionally "file" and/or "include PRs") or asks a first mate for a status report, "where are we" or "what is in the works". Builds a fresh board from disk and git, not from the chat.
---

# /bearings

A full picture of the crew right now, read from `.firstclaude/`, the worktrees and, when asked, GitHub. Unlike a later ahoy it never recaps the chat; it reads the current state every time.

## Which crew

A first mate can have a firstclaude crew, a firstboat order, or both. Look only at what is installed: `${CLAUDE_SKILL_DIR}/../firstclaude` is firstclaude, `${CLAUDE_SKILL_DIR}/../firstboat` is firstboat.

- **firstclaude** is there when `.firstclaude/crew.md` lists a crewmate or has a `Launch up to` line above `0`, or the one crew of several projects does (`python ${CLAUDE_SKILL_DIR}/../firstclaude/scripts/fc_crew.py list`; it reads `~/.claude/firstclaude/crew.md`; a project set up with `--crew global` has no Crew table of its own). Build its board as below.
- **firstboat** is there when `python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_task.py" board` shows a boat, a task or an open question. Run `python3 "${CLAUDE_SKILL_DIR}/../firstboat/scripts/fb_boat.py" sync`, then `fb_task.py board`, and show it in plain words ([talk.md](../firstboat/talk.md)): boats and when each stops, what needs the captain, what runs, what waits, what is done, the money. It changes nothing: no merge, no answer, no boat started or deleted. `file` and `include PRs` are firstclaude's.
- **Both:** both boards, each under its own heading, "firstclaude" and "firstboat".
- **Neither runs:** say in one line that no crew runs yet and that `/firstclaude <what the crew should do>` (only firstclaude installed), `/firstboat <what the crew should do>` (only firstboat installed) or both (both installed) starts one. Stop there.
- Say nothing about a crew type that is not installed.

## Plain `/bearings`

Build and show the board exactly as [ahoy.md](../firstclaude/ahoy.md) step 2 says: the four sections Needs you, Recently landed, Running, Waiting, every one present. Pull request state is read only for tasks whose PR cell is filled (step 2.4). A first mate that works for several projects shows one board over all of them, with the Project column of step 2.7 ([projects.md](../firstclaude/projects.md) step 4). Do not recap and do not start the decision walk; if a decision is open, say that `/ahoy` walks it.

## `/bearings include PRs`

Also list open pull requests of this repo that belong to the crew: `gh pr list --state open --json number,title,url,headRefName,isDraft`, keeping only those whose `headRefName` starts with the branch prefix from `.firstclaude/config.md` (`fc/` by default). For each one, `gh pr checks <url>` as in step 2.4. A pull request with no row in `crew.md` goes under Waiting, marked "not in crew.md". With several projects, run it in each project's folder (`cd "<project root>" && gh pr list ...`), against that project's prefix. Without `gh` or without a login, say so in one line and show the board without it.

## `/bearings file`

Show the same board in chat, and also write it to `.firstclaude/reports/status-<YYYY-MM-DD-HHMM>.md`, with one more part per open task: its brief path, its last five commits and the evidence behind each line on the board. Give the path in the chat. A first mate working for several projects writes it to `~/.claude/firstclaude/reports/status-<YYYY-MM-DD-HHMM>.md`, since its own folder holds no `.firstclaude/`. Combines with `include PRs`.

## What it never does

Building the board changes nothing beyond what [ahoy.md](../firstclaude/ahoy.md) step 2 allows, and in file mode the report file. No merge, no answer to a decision, no cleanup. After the board the crew-busy check runs as after any user message ([crew-busy.md](../firstclaude/crew-busy.md)); a dispatch it makes is said in one line.

Not offered: firstmate's interactive board, where the user clicks answers in a browser page. Nothing in this setup can carry a click from a page back into the session.
