<div align="center">

<img src="../../assets/firstclaude.svg" width="80" alt="">

# firstclaude

**One session, a whole crew.**

You talk to one Claude Code session, the first mate. It hands tasks to the other terminals you already have open, checks what comes back and reports.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstclaude-flow.svg" width="760" alt=""></p>

<p align="center"><sub>With several terminals open you become the dispatcher: you switch tabs, retype context and forget which one waits on you.</sub></p>

[firstmate](https://github.com/kunchenguid/firstmate) solves this by running each crewmate in a tmux window, and Windows has no tmux. firstclaude needs no extra tool: it reaches the crew with `ListAgents` and `SendMessage`. Run it with `/firstclaude` or "run a crew".

## How it works

| Step | What happens |
|---|---|
| 1. Choose the crew | Always first. It lists every reachable terminal with name, ref and busy or idle. You click the ones to use or paste their names: 3 crewmates means 3 names. A name with no match is asked for once more, never guessed |
| 2. Take the order | Your request is split into independent tasks. A `ship` task changes code and ends in a commit on its own branch. A `scout` task reads only and ends in a report file. A task with an open decision is not sent |
| 3. Worktree and brief | Each ship task gets its own git worktree and branch `fc/<slug>`. The brief is a file: your ask in your words, steps, out of scope, "done when" and the command that proves it |
| 4. Dispatch | One line plus the brief's path goes to an idle crewmate |
| 5. Supervise | A report is a claim: the first mate reads the diff and runs the proving command itself. A quiet crewmate gets one nudge, then you are asked to look at that terminal |
| 6. Land | Nothing is merged or pushed without your word, and the repo's own rules come first |

## Example

```
You:    /firstclaude  fix the flaky date test, and find out where we parse time zones
Mate:   3 terminals reachable: api (idle), web (idle), docs (busy). How many crewmates?
You:    2 -> api, web
Mate:   ship "flaky-date-test" -> api, worktree ../shop-fc-flaky-date-test, branch fc/flaky-date-test
        scout "timezone-parsing" -> web, report in .firstclaude/reports/timezone-parsing.md
        ...
Mate:   api reported. I ran the test command 20 times: green. One commit on its branch.
        web reported: time zones are parsed in 3 files, listed in the report. Merge the fix?
```

## State on disk

Everything lives in `.firstclaude/` in your repo root, so a restarted first mate picks up where it stopped. The first mate adds the folder to `.gitignore`.

| Topic | Description |
|---|---|
| `.firstclaude/crew.md` | The crew, and per task: kind, crewmate, worktree, branch, state, time |
| `.firstclaude/briefs/<slug>.md` | One brief per task; a crewmate knows nothing else |
| `.firstclaude/reports/<slug>.md` | What a scout found; it recommends, it starts nothing |

## Limits

| Topic | Description |
|---|---|
| Busy terminals | A message to a busy crewmate waits until its current turn ends |
| Permission prompts | You click them in the crewmate's terminal; the first mate cannot |
| No shared context | A crewmate has none of the first mate's conversation, only the brief and the repo |
| One machine | The crew is the sessions on this machine |
| Crew size | As many as your machine and plan can carry |
| Missing tools | Without `ListAgents` and `SendMessage` the skill says so and stops |

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstclaude
```

Plugin install: see the [root README](../../README.md#install).

## Credit

Inspired by [firstmate](https://github.com/kunchenguid/firstmate) by kunchenguid (MIT). The idea is theirs; no firstmate code or text is included. A community skill, not an Anthropic product.

The full rules are in [SKILL.md](SKILL.md). [All skills](../../README.md)
