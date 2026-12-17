<div align="center">

<img src="../../assets/readme/page-firstboat.svg" width="100%" alt="firstboat. A crew on rented machines.">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstboat-flow.svg" width="100%" alt="A laptop on a pier gets one order with a maximum of three. Three boats sail in, boat-1 to boat-3. Each gets a task and runs Claude Code, the work comes back to the laptop, the tests run on each boat, the version that passed is merged, and the boats sail off, deleted."></p>

## What it is

One Claude Code session on your laptop hands tasks to Claude Code agents on rented cloud computers ([Boat](https://boat.dev) machines). Each agent works in its own tmux (a terminal that keeps running); you watch them live. A rented machine is called a boat.

## What it does for you

- Several tasks run at once, on machines that are not your laptop.
- The tests run on the boat; only the exact version that passed is merged.
- Finished boats are deleted by themselves; a stopped boat costs nothing.
- Boats keep working if the laptop sleeps, for an hour or the hours you name.
- `/night-boat` works while the laptop is off.
- Nothing is pushed unasked.

## Commands

| Command | What it does |
|---|---|
| `/firstboat make the template` | Once, before the first order: the first mate makes the template, the boat that every other boat is copied from ([boats.md](boats.md)) |
| `/firstboat max 5: <order>` | Starts the crew, at most 5 boats at once; without a number 3. Add a time ("for the night, 10 hours") or a spending limit in dollars if you want one |
| `/ahoy` (`/firstboat ahoy` works too) | Shows where every task stands, then the open questions one by one |
| `/night-boat [hours]` | Hands the crew to the night boat (default 10 hours); `/ahoy` takes the night back in the morning |
| `/bearings` | Shows the board fresh: boats, open questions, running and waiting tasks, the money |
| `/firstboat-view` | Opens the live window with one pane per running boat |
| `/firstboat cost` | What the boats cost: the last 24 hours against the limit, what runs, this order per task, 30 days, the night; beside Boat's own count |
| `/firstboat max 3 as pull requests: <order>` | Each task lands as a pull request on GitHub that you merge there, pushed from your laptop; "pull requests on for <project>" makes it that project's way ([landing.md](landing.md)) |
| `/firstboat help` | One short page: the commands, what runs and what waits for you right now, and the next step (`/firstboat` alone shows it too) |

## Start in three steps

1. Once: type `/firstboat make the template`. A boat's desktop opens: log in to Claude there (not to GitHub), install what your projects need, and say when you are done.
2. In your repo, start `claude` and type `/firstboat max 3: <what should be done>`.
3. Say yes when it asks to copy your project, with its git history, to the boats.

## How it works

| Part | What it does |
|---|---|
| First mate | Your session: splits the order, checks, merges; never builds |
| Crew (boats) | One machine per task, only as many as useful |
| Watcher | Runs in the background, costs no tokens; wakes the first mate on a report, a question, a stall, a used-up limit or a stopped boat, and keeps working boats alive |
| Live window | One pane per working boat, showing Claude's screen exactly as Claude draws it: a plain Python window, or WezTerm (a terminal app) when switched on |
| Writing to a boat | In the live window, Enter in a boat's pane opens a line: what you type there goes to that boat's Claude (A on the board: to all working boats, after one question). The first mate sees each message and checks the work against it too |
| Landing | Runs the tests on the task's own boat, then merges exactly the version that passed, after your yes; your laptop runs no tests |
| Night boat | A plain script on one small boat, no Claude: it watches the crew, tests each result on its boat and merges it into `night/<date>`, never `main`; your laptop is locked until `/ahoy` |
| Cleaner | Deletes finished boats, never unsaved work |
| Limits | A maximum of boats, a spending limit, and an automatic stop for every boat |
| Models | Opus or Fable plan and check, Sonnet builds |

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

- The `boat` program signed in, a Boat plan of $20 or more, Python 3.8 or newer and git. Boats commit with your git name and address.
- A boat of the size `default` costs $0.036 an hour, a stopped one nothing ([boats.md](boats.md)).
- The spending limit ($5 in any 24 hours unless you name one) is a safety stop, not a bill.
- A whole night was not tried yet.
- Boats run Linux: ask for laptop tests when a project needs Windows.
- **Never share the saved template.** It holds your Claude login.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstboat
```

| Live window, six boats, one finished | Eight boats: the finished and the asking one are rows |
|---|---|
| ![Six boats, one finished](pictures/view_boats6.png) | ![Eight boats: two are rows](pictures/view_boats8.png) |

Plugin install: see the [root README](../../README.md#install). More in [details.md](details.md) (the live window's keys, looking at one boat, the guards, tests), [boats.md](boats.md) (boats and money) and [SKILL.md](SKILL.md) (the rules).

firstboat is a fork of [firstclaude](../firstclaude/README.md), which follows [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen (MIT). Both are under the MIT License ([LICENSE](../../LICENSE)).
