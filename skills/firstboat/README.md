<div align="center">

<img src="../../assets/readme/page-firstboat.svg" width="100%" alt="firstboat. A crew on rented machines.">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstboat-flow.svg" width="100%" alt="A laptop gets one order with a maximum of three. One task goes to a terminal on the laptop, two boats sail in for the others, boat-1 and boat-2. Each runs its task in Claude Code, the tests run there (on the boat for a boat), the work comes back to the laptop, the version that passed is merged, and the finished boats sail off, deleted."></p>

## What it is

One Claude Code session, firstboat, leads a crew. The crew works in your other Claude Code terminals on the laptop, on boats (rented cloud computers at [Boat](https://boat.dev)), or both. You watch them live.

## What it does for you

- Only a version that passed its tests is merged, after your yes.
- Finished boats are deleted by themselves.
- Boats work on while the laptop sleeps, an hour or the hours you name; `/night-boat` while it is off.
- Nothing is pushed unasked: pull requests only when you ask for them.

## Commands

| Command | What it does |
|---|---|
| `/firstboat make the template` | Once, before the first order: firstboat makes the template, the boat that every other boat is copied from ([boats.md](boats.md)) |
| `/firstboat <order>` | Starts the crew; firstboat picks the place of each task (see below). |
| `/firstboat max 5 boats: <order>` | At most 5 boats at once (without a number 3; the old `max 5:` still works). Add a time ("for the night, 10 hours") or a spending limit in dollars if you want one |
| `/ahoy` (`/firstboat ahoy` works too) | For laptop and boats: where every task stands, then the open questions one by one |
| `/night-boat [hours]` | Hands the crew to the night boat (default 10 hours); `/ahoy` takes the night back in the morning; `/night-boat help` explains it |
| `/bearings` | The board fresh: boats, open questions, running and waiting tasks, the money; add `file` to save it, `include PRs` to list pull requests |
| `/afk` | Away mode: the crew keeps working, decisions wait until you are back |
| `/quiet` | Fewer routine updates; `/quiet off` ends it |
| `/stow` | Saves what exists only in the chat, before a reset or the end of a session |
| `/firstboat-view` | Opens the live window with one pane per running boat |
| `/firstboat cost` | What the boats cost: the last 24 hours against the limit, what runs, this order per task, 30 days, the night; beside Boat's own count |
| `/firstboat max 3 as pull requests: <order>` | Each task lands as a pull request on GitHub that you merge there, pushed from your laptop; "pull requests on for <project>" makes it that project's way ([landing.md](landing.md)) |
| `/firstboat help` | One short page: the commands, what runs and what waits for you right now, and the next step (`/firstboat` alone shows it too) |

## Where a task runs

| You type | What happens |
|---|---|
| `/firstboat <order>` | Firstboat picks. Laptop: Windows or macOS, your own logins or browser, files not in git, a quick task with an idle terminal. Boat: long or heavy work, many tasks at once, work that goes on while the laptop is off. Else the laptop if a terminal is idle, else a boat. No boat program: all on the laptop. No other terminals: all on boats |
| `/firstboat <order> on the laptop` | Every task in your other terminals, no boat |
| `/firstboat <order> on boats` | Every task on a boat |
| `/firstboat login on the laptop, the rest on boats: <order>` | Your split wins |

## Start in three steps

1. For boats, once: type `/firstboat make the template`. A boat's desktop opens: log in to Claude there (not to GitHub), install what your projects need, and say you are done.
2. For the laptop, open the terminals you want as crew and start `claude` in each.
3. In your repo, start `claude` and type `/firstboat <what should be done>`. Pick your terminals, and say yes to copy your project, with its git history, to the boats.

## How it works

| Part | What it does |
|---|---|
| Firstboat | Your session: splits the order, checks, merges; never builds |
| Crew | Laptop terminals you have open, and boats; one task each, only as many as useful |
| Watcher | Runs in the background, costs no tokens; wakes firstboat on a report, a question, a stall, a used-up limit or a stopped boat, and keeps working boats alive |
| Live window | One pane per working boat, showing Claude's screen exactly as Claude draws it: a plain Python window, or WezTerm (a terminal app) when switched on |
| Boat's desktop | Each boat's desktop (its livestream at Boat) shows Claude live in a terminal that only looks, its font following the window; the night boat's shows a page of the night |
| Writing to a boat | In the live window, Enter in a boat's pane opens a line: what you type there goes to that boat's Claude (A on the board: to all working boats, after one question). Firstboat sees each message and checks the work against it too |
| Landing | Boat: tests on its own boat, then merges exactly the version that passed, after your yes; your laptop runs no tests. Laptop: a local merge or a pull request, your way, `yolo` too ([laptop-landing.md](laptop-landing.md)) |
| Night boat | A script on one small boat, with one Claude that only reads and answers: the script watches the crew, tests each result on its boat, has its Claude read what passed, and merges it into `night/<date>`, never `main`; your laptop is locked until `/ahoy` |
| Cleaner | Deletes finished boats, never unsaved work; after every landing and with the board it removes the laptop's finished worktrees by itself (`fc_sweep.py`): only landed, clean ones this crew made, and says in one line what stays and why |
| Limits | A maximum of boats, a spending limit, and an automatic stop for every boat |
| Models | Opus or Fable plan and check, Sonnet builds |
| Copilot | For content only your GitHub Copilot may read, such as internal PDFs: firstboat hands the task to Copilot CLI on your laptop, is woken when it is done or asks, answers, adds messages, and reads only a short status, never the documents. Copilot reads and writes only the folders you name; `git push`, `gh` and everything that sends out is refused. You sign in to Copilot yourself. A Copilot task is a crewmate like the others: on the board, asked and answered, checked, paused for the night and woken by /ahoy ([copilot.md](copilot.md)) |

## Example

```
You:    /firstboat max 3: add rate limiting to the API, and tests for it
Claude: May I copy this project, with its full git history, to rented VMs at Boat?
You:    yes
Claude: boat-1 builds the limiter, boat-2 writes the tests.
        (two boats, not three: the work needs two)
Claude: Both reported, and both passed their tests on their boats.
        Land them?
You:    yes
Claude: Landed, the boats are deleted. Push with the line below (you run it).
```

## Needs, cost, limits

- Laptop side: Claude Code with `ListAgents` and `SendMessage`. Each crewmate is a full Claude Code session, so usage grows.
- Boat side: the `boat` program signed in, a Boat plan of $20 or more, Python 3.8 or newer and git.
- A boat costs $0.036 an hour, a stopped one nothing ([boats.md](boats.md)).
- The spending limit ($5 in any 24 hours unless you name one) is a safety stop, not a bill.
- A whole night was not tried yet.
- Boats run Linux: a Windows project goes to the laptop.
- **Never share the saved template.** It holds your Claude login.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstboat
```

| Live window, six boats, one finished | Eight boats: the finished and the asking one are rows |
|---|---|
| ![Six boats, one finished](pictures/view_boats6.png) | ![Eight boats: two are rows](pictures/view_boats8.png) |

Plugin install: see the [root README](../../README.md#install). More in [details.md](details.md) (the live window's keys, the guards, tests), [laptop-details.md](laptop-details.md) (the laptop crew), [boats.md](boats.md) (boats and money), [PARITY.md](PARITY.md) and [SKILL.md](SKILL.md) (the rules).

Follows [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen (MIT); no firstmate code or text is included. MIT License ([LICENSE](../../LICENSE)).
