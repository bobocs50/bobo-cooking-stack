<div align="center">

<img src="../../assets/firstclaude.svg" width="80" alt="">

# firstclaude

**One session, a whole crew.**

You talk to one Claude Code session, the first mate. It hands tasks to other terminals, ones you have open or ones it opens itself, checks what comes back and reports. It never does a task itself, small or not, and never hands one to its own hidden agents: the work happens in the crew's terminals, where each crewmate may run its own agents in parallel.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstclaude-flow.svg" width="760" alt=""></p>

<p align="center"><sub>With several terminals open you become the dispatcher: you switch tabs, retype context and forget which one waits on you.</sub></p>

[firstmate](https://github.com/kunchenguid/firstmate) solves this by running each crewmate in a tmux window, and Windows has no tmux. firstclaude needs no extra tool: it reaches the crew with `ListAgents` and `SendMessage`. Run it with `/firstclaude <what the crew should do>`; type `/ahoy` for where things stand.

## How it works

| Step | What happens |
|---|---|
| 1. Choose the crew | Always first. Your own open terminals are the crew by default: it lists them and asks which ones, by click or by pasted names or session IDs, 3 crewmates means 3 entries. A pasted ID is matched by asking each terminal for its name and ID; no match is asked once more, never guessed. As an option it may also open fresh terminals itself, up to a number you give |
| 2. Hello round | Every terminal you have open that joins gets a hello and must answer before any work is sent. One that stays silent is reported to you. A terminal the first mate opens joins later, when it starts on its task |
| 3. Landing mode | First start only: `local-only`, `direct-PR`, either with `+yolo` (it merges itself once its own check passed) |
| 4. Take the order | Your request is split into independent tasks. A `ship` task changes code and ends in a commit on its own branch and worktree. A `scout` task reads only and ends in a report file. A task with an open decision is not sent |
| 5. Brief and dispatch | The brief is a file: your ask in your words, steps, out of scope, "done when" and the command that proves it. Your terminal gets it by message; when its context is 60% full (`fresh-at`, read from glendonize's status line), the first mate still sends the task and adds one line asking you to type /clear there when you can; only from 85% (`fresh-hard`) does that terminal not get it, and another one does. An unanswered ask never leaves the crew idle. When the fill is unknown it counts instead: the line comes after 3 tasks (`fresh-after`), or before an unrelated task once the terminal has done one. On request, a fresh terminal the first mate opens starts with the brief and is closed when the task ends; it never takes a second task |
| 6. Watcher | A background script watches every worktree at no token cost and wakes the first mate only on a report, a stall, a crewmate gone, one that never started, or a pull request merged or closed (checked about every 2 minutes, needs `gh`) |
| 7. Supervise | A report is a claim: the first mate reads the diff and runs the proving command itself. If the repo names its check commands, the first mate also runs them on the committed work in a clean copy before it calls a task done ([validate.md](validate.md)). Decisions for you are written down before they are asked. No crewmate stands idle while open work waits in the backlog: the first mate sends it without being told |
| 8. Land | By the mode: a local merge, or a pull request with its checks. Nothing is merged without your word or `+yolo`. A branch is pushed only in `direct-PR`, by the first mate, never by a crewmate. The repo's own rules come first |

Type `/ahoy` (or say "ahoy") at any time: the first time a board of what needs you, what landed, what runs and what waits; later a recap since your last message, then the open decisions one at a time. Say you are away and decisions are held until you are back.

## Commands

The same command names as firstmate, each a small skill that points into firstclaude's files.

| Command | What it does |
|---|---|
| `/firstclaude <order>` | Chooses the crew on first use, then splits the order into tasks and sends them |
| `/ahoy` | The board the first time; later a recap since your last message, then the open decisions one at a time |
| `/bearings` | A fresh board read from disk and git; `file` also writes it to a report, `include PRs` adds the crew's open pull requests |
| `/afk` | You are away: the crew keeps working, decisions are held, your next message brings the catch-up |
| `/quiet`, `/quiet off` | Routine waiting is already silent here; it says what still reaches you |
| `/stow` | Before a reset: writes what lives only in the chat into `.firstclaude/` |

## Example

```
You:    /firstclaude  fix the flaky date test, and find out where we parse time zones
Mate:   Captain, 3 terminals reachable: api (idle), web (idle), docs (busy). Which ones?
You:    api, web
Mate:   Both answered. ship "flaky-date-test" -> api, scout "timezone-parsing" -> web. Watching.
        ...
Mate:   The date test is fixed: I ran it 20 times, green. One commit on fc/flaky-date-test.
        Time zones are parsed in 3 files, listed in the report. Merge the fix?
```

## State on disk

Everything lives in `.firstclaude/` in your repo root, so a restarted first mate picks up where it stopped. Several projects: start the first mate in a folder of its own, outside every repo; it keeps a list of your checkouts in `~/.claude/firstclaude/projects.md`, asks which project a request is for when it cannot tell, names the project in every message and shows one board over all of them ([projects.md](projects.md)). The first mate hides the folder from git in `.git/info/exclude`, never in your `.gitignore`, so no tracked file changes.

| Topic | Description |
|---|---|
| `crew.md` | The crew (who opened each terminal, its session ID), the tasks with state and PR link, and each task's history |
| `config.md` | Landing mode, yolo, branch prefix, base branch, merge method |
| `decisions.md` | Every decision put to you, open until you answer it |
| `away.md` | Exists only while you are away |
| `preferences.md`, `learned.md` | Your wishes about how to work, in your words, and facts about the repo the crew found; read at every start ([memory.md](memory.md)) |
| `briefs/<slug>.md` | One brief per task; a crewmate knows nothing else |
| `reports/<slug>.md` | What a scout found; it recommends, it starts nothing |
| `pids/<slug>.json` | The process record of a terminal the first mate opened |
| `events.log`, `watch-state.json`, `watch.lock` | The watcher's event log, its memory across restarts, its lock |

## Compared with firstmate

firstclaude covers a part of firstmate, not all of it. [PARITY.md](PARITY.md) goes through firstmate row by row: of 132 rows, 50 match firstmate here (23 as before, 27 built in this round), 19 are partly there, 50 are not built yet, 7 cannot be built with these tools and 6 do not apply here. Its last section lists what to build next.

## Limits

| Topic | Description |
|---|---|
| Busy terminals | A message to a busy crewmate waits until its current turn ends |
| Permission prompts | You click them in the crewmate's terminal; the first mate cannot |
| Clearing a terminal | A message cannot clear another terminal; only you can type /clear there. The first mate sees a terminal's fill only where glendonize's status line records it, and only as of its last refresh; where it sees one, the fill alone decides when it asks you for a /clear, and elsewhere it counts tasks; the ask never holds work below 85%. A crewmate whose chat was compacted re-reads its brief and its worktree's git state |
| No shared context | A crewmate has none of the first mate's conversation, only the brief and the repo |
| Telling terminals apart | Several terminals in one folder look the same. The session's name in the status line tells them apart; [glendonize](../glendonize/README.md) installs that status line on your yes |
| One machine | The crew is the sessions on this machine |
| Crew size | As many as your machine and plan can carry |
| Missing tools | Without `ListAgents` and `SendMessage` the skill says so and stops |

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstclaude
```

The commands are separate skills in the same repo: add each the same way (`--skill ahoy`, `--skill bearings`, ...), or install the plugin, which brings them all: see the [root README](../../README.md#install).

## Credit

Inspired by [firstmate](https://github.com/kunchenguid/firstmate) by kunchenguid (MIT). The idea is theirs; no firstmate code or text is included. A community skill, not an Anthropic product.

The full rules are in [SKILL.md](SKILL.md). [All skills](../../README.md)
