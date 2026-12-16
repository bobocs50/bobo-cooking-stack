<div align="center">

<img src="../../assets/readme/page-firstclaude.svg" width="100%" alt="firstclaude. One session, a whole crew.">

One Claude Code session leads the other Claude Code terminals you have open.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstclaude-flow.svg" width="100%" alt="You give one request. The first mate splits it and writes briefs. Three crewmates in their own Claude Code terminals take them: two ship in their own copy of the repo, one scouts read only. They report back and the first mate runs the tests. You get the outcome, and the merge is yours. The crew is Claude Code terminals you have open or it opens, no tmux (a Linux terminal tool)."></p>

## What it is

You talk to one session, the first mate (the leader). It splits your request into tasks, hands each to another Claude Code terminal on your machine, checks what comes back and tells you the outcome.

## What it does for you

- Several tasks run at once, in terminals you already have open.
- Every result is checked before you hear of it: the changed lines are read and the brief's test command is run.
- Nothing merges without your word.
- A restarted session picks up where it stopped.
- It also runs on Windows, as it needs no tmux (a Linux terminal tool).

## Commands

| Command | What it does |
|---|---|
| `/firstclaude <order>` (or `/firstclaude ahoy`) | Makes this session the first mate: it splits the order and hands the tasks to your other terminals |
| `/ahoy` | For both crews (terminals, boats, or both): the board of what needs you, what runs and what waits; later a recap and the open decisions one by one |
| `/bearings` | For both crews (terminals, boats, or both): a fresh status board from disk and git, on demand; add `file` to also save it, `include PRs` to list the crew's open pull requests |
| `/afk` | Away mode: the crew keeps working, decisions are held until you are back |
| `/quiet` | Fewer routine updates; `/quiet off` ends it |
| `/stow` | Saves what exists only in the chat, before a reset or the end of a session |

## Start in three steps

1. Open the terminals you want as crew and start `claude` in each.
2. In one more terminal, inside your repo, type `/firstclaude <what the crew should do>`.
3. Pick your terminals from the list and answer its first-start questions (how work lands, whether to switch on its hooks).

## How it works

| Part | What it does |
|---|---|
| First mate | Your session: splits the order, writes briefs, checks, lands; never does a task itself |
| Crew | Claude Code terminals you have open, one task each; it opens its own only if you have none or allow it |
| Watcher | Runs in the background; wakes the first mate on a report, a stall, a gone terminal or a pull request change |
| Landing | A local merge or a pushed branch with a pull request, your way ([landing.md](landing.md)) |
| Cleaner | After landing, removes the task's worktree (a second checkout of the repo) and branch; stops leftover programs of finished tasks |
| Models | Opus or Fable plan and check, Sonnet builds first (then Opus, then Fable); every brief names the model |
| Away mode | `/afk` writes held decisions to a file; your next message brings the catch-up |

## Example

```
You:    /firstclaude fix the flaky date test and find where we parse time zones
Claude: Two tasks sent: the fix (own branch) to edat-72, the search (read only) to edat-73.
        (later) Both reported. The fix passes its proving command on a clean copy.
        Merge it, captain? The search found parsing in three places.
You:    merge it
```

## Needs, cost, limits

- Claude Code with `ListAgents` and `SendMessage` (its tools for reaching other sessions); without them it says so and stops.
- Cost: each crewmate is a full Claude Code session, so usage grows with the crew.
- One machine: a message to a busy crewmate waits until its turn ends; a crewmate knows only its brief and the repo.
- It does less than [firstmate](https://github.com/kunchenguid/firstmate), the tmux tool it follows: [PARITY.md](PARITY.md) compares row by row. What was seen in a real session is in [details.md](details.md).

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstclaude
```

The commands are separate skills: add each the same way, or install the plugin ([root README](../../README.md#install)). Checkout install, what needs you, how it is built: see the [details page](details.md); the rules: [SKILL.md](SKILL.md). Licence: MIT ([LICENSE](../../LICENSE)).

Inspired by [firstmate](https://github.com/kunchenguid/firstmate) by kunchenguid (MIT). The idea is theirs; no firstmate code or text is included. A community skill, not an Anthropic product. [All skills](../../README.md)
