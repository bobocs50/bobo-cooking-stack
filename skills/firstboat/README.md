<div align="center">

<img src="../../assets/readme/page-firstboat.svg" width="100%" alt="firstboat. A crew on rented machines.">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstboat-flow.svg" width="100%" alt="A laptop gets one order with a maximum of three. One task goes to a terminal on the laptop, two boats sail in for the others, boat-1 and boat-2. Each runs its task in Claude Code, the tests run there (on the boat for a boat), the work comes back to the laptop, the version that passed is merged, and the finished boats sail off, deleted."></p>

## What it is

One Claude Code session, firstboat, leads a crew in your other Claude Code terminals on the laptop, on boats (rented cloud computers at [Boat](https://boat.dev)), or both. You watch them live.

## What it does for you

| Feature | What happens |
|---|---|
| One session runs a crew | You talk to firstboat only. It splits the order, gives each task to a terminal on the laptop or to a boat, and merges only the version whose tests passed on that task's own boat, after your yes. `/ahoy` gives the report: where each task stands, then the open questions one by one |
| The night boat | `/night-boat 2`, close the laptop, the boat tasks work on: [one night](#one-night) below. Tasks in laptop terminals stop with the laptop, and boats cost money while they run |
| Housekeeping | Finished boats are deleted. After every landing, and with the board, the laptop's finished worktrees go by themselves ([below](#housekeeping)); unsaved work always stays |
| Nothing pushed unasked | Pull requests only when you ask for them |

```
You:    /firstboat max 3: add rate limiting to the API, and tests for it
Claude: May I copy this project, with its full git history, to rented VMs at Boat?
You:    yes
Claude: Up to 3 boats, size default, 1 hour each without the laptop.
        boat-1 builds the limiter, boat-2 writes the tests (two boats: the work needs two).
You:    /ahoy
Claude: Both reported, and both passed their tests on their boats. Land them?
You:    yes
Claude: Landed, the boats are deleted. Push with the line below (you run it).
```

### One night

| Step | What happens |
|---|---|
| 1. `/night-boat 2` | The boat tasks go to the night boat, one small boat of its own, for 2 hours (10 without a number). The crew boats are renewed to the end of the night |
| 2. Login check | One cheap real call shows whether the night boat's Claude is logged in. If not, you hear it before you close the laptop (below); the night runs without it |
| 3. Proof | Each result's tests run on its own crew boat, in a clean copy of exactly that commit; a failure goes back to the crewmate |
| 4. Reading | The night boat's Claude reads what passed: fine, or sent back with the mistake. A task still wrong after two fixes is held |
| 5. Merge | Into `night/<date>`, never your branch. A change to hooks, settings, skills or CI is held for the morning |
| 6. `/ahoy` | Takes the night back at any hour: the morning page, then each landing on your branch after your yes |

```
You:    /night-boat 2
Claude: The night boat's Claude is not logged in; the night runs without it.
        You can close the laptop. /ahoy takes the work back at any hour.
```

### Housekeeping

| Goes by itself | Stays, with its reason in one line |
|---|---|
| finished boats; the laptop's worktrees this crew made that are landed and clean | unsaved files, an open task, a branch not landed, a worktree this crew did not make; removed with plain `git worktree remove`, never `--force` |

A real run, shortened:

```
$ python skills/firstboat/scripts/fc_sweep.py --repo . --base main
{"line": "Worktrees: 2 removed; 1 stay: 1 unsaved files.",
 "removed": [{"branch": "fc/menu", ...}, {"branch": "fc/prices", ...}],
 "stays": [{"branch": "fc/search", "why": "unsaved files: notes.txt", ...}], ...}
```

## Commands

| Command | What it does |
|---|---|
| `/firstboat make the template` | Once, before the first order: firstboat makes the template, the boat that every other boat is copied from, or takes over the one on your account ([boats.md](boats.md)) |
| `/firstboat <order>` | Starts the crew; firstboat picks the place of each task (see below). |
| `/firstboat max 5 boats: <order>` | At most 5 boats at once (without a number 3; the old `max 5:` still works). Add a time ("for the night, 10 hours") or a spending limit in dollars if you want one |
| `/ahoy` (`/firstboat ahoy` works too) | For laptop and boats: where every task stands, then the open questions one by one |
| `/night-boat [hours]` | Hands the crew to the night boat (default 10 hours); `/ahoy` takes the night back in the morning; `/night-boat help` explains it |
| `/bearings` | The board fresh: boats, open questions, running and waiting tasks, the money; add `file` to save it, `include PRs` to list pull requests |
| `/afk` | Away mode: the crew keeps working, decisions wait, and you get a return brief |
| `/quiet` | Fewer routine updates; `/quiet off` ends it |
| `/stow` | Saves what exists only in the chat, before a reset or the end of a session |
| `/firstboat-view` | Opens the live window with one pane per running boat; "I want to look" or "show me boat-2" does the same (for boat-2, then press `Alt+2` in WezTerm, `2` in a normal terminal) |
| `/firstboat cost` | What the boats cost: the last 24 hours against the limit, what runs, this order per task, 30 days, the night; beside Boat's own count |
| `/firstboat max 3 as pull requests: <order>` | Each task lands as a pull request on GitHub that you merge there, pushed from your laptop; "pull requests on for <project>" makes it that project's way ([landing.md](landing.md)) |
| `/firstboat help` | One short page: the commands, what runs and what waits for you right now, and the next step (`/firstboat` alone shows it too) |

## Where a task runs

| You type | What happens |
|---|---|
| `/firstboat <order>` | Firstboat picks. Laptop: Windows or macOS, your own logins or browser, files not in git, a quick task with an idle terminal. Boat: long or heavy work, many tasks at once, work that goes on while the laptop is off. Else the laptop if a terminal is idle, else a boat. Boats not set up: if you asked for boats, firstboat leads you through the setup first, else all on the laptop. No other terminals: all on boats |
| `/firstboat <order> on the laptop` | Every task in your other terminals, no boat |
| `/firstboat <order> on boats` | Every task on a boat |
| `/firstboat login on the laptop, the rest on boats: <order>` | Your split wins |

## Start in three steps

1. For boats, once: `/firstboat make the template`. On the desktop that opens, log in to Claude (not GitHub), install what your projects need, say you are done.
2. For the laptop: start `claude` in each terminal you want as crew.
3. In your repo, start `claude` and type `/firstboat <what should be done>`. Pick your terminals, and allow copying your project, with its git history, to the boats.

## How it works

| Part | What it does |
|---|---|
| Firstboat | Your session: splits the order, checks, merges; never builds |
| Crew | Laptop terminals you have open, and boats; one task each, only as many as useful |
| Watcher | Runs in the background, costs no tokens; wakes firstboat on a report, a question, a stall, a used-up limit or a stopped boat, and keeps working boats alive |
| Live window | One pane per working boat, showing Claude's screen exactly as Claude draws it: a plain Python window, or WezTerm (a terminal app) when switched on. This is what you get when you want to look |
| Boat's desktop | Each boat's desktop (its livestream at Boat) shows Claude live in a terminal that only looks, its font following the window; the night boat's shows a page of the night. Opened only for a login, a dialog, the template, a browser running on the boat, the night boat's page, or when you say the word desktop |
| Writing to a boat | In the live window, Enter in a boat's pane opens a line: what you type there goes to that boat's Claude (A on the board: to all working boats, after one question). Firstboat sees each message and checks the work against it too |
| Landing | Boat: tests on its own boat, then merges exactly the version that passed, after your yes; your laptop runs no tests. Laptop: a local merge or a pull request, your way, `yolo` too ([laptop-landing.md](laptop-landing.md)) |
| Night boat | A script on one small boat, with one Claude that only reads and answers ([one night](#one-night)); your laptop is locked until `/ahoy` ([night.md](night.md)) |
| Cleaner | Deletes finished boats and finished worktrees, never unsaved work ([housekeeping](#housekeeping), `fc_sweep.py`) |
| Limits | A maximum of boats, a spending limit, and an automatic stop for every boat |
| Models | Opus or Fable plan and check, Sonnet builds |
| Copilot | For content only your GitHub Copilot may read, such as internal PDFs: firstboat hands the task to Copilot CLI on your laptop, is woken when it is done or asks, answers, adds messages, and reads only a short status, never the documents. Copilot reads and writes only the folders you name; `git push`, `gh` and everything that sends out is refused. You sign in to Copilot yourself. A Copilot task is a crewmate like the others: on the board, asked and answered, checked, paused for the night and woken by /ahoy ([copilot.md](copilot.md)) |

## Needs, cost, limits

- Laptop side: Claude Code with `ListAgents` and `SendMessage`. Each crewmate is a full session, so usage grows.
- Boat side: the `boat` program signed in, a Boat plan of $20 or more, Python 3.8 or newer and git.
- A boat costs $0.036 an hour, a stopped one nothing ([boats.md](boats.md)).
- The spending limit (default $5 in any 24 hours) is a safety stop, not a bill.
- Not tried yet: a whole night.
- Boats run Linux; Windows projects go to the laptop.
- **Never share the saved template**: it holds your Claude login.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstboat
```

Boats need one setup: [boats.md](boats.md#onboarding).

![The live window in WezTerm with six boats](pictures/view_live_six_boats.png)

Each pane is one rented cloud VM, the live window shows what each is doing, and the line below the panes counts the boats and the money spent today.

Firstboat runs up to 3 boats at once unless you name a number, at most 30 per order. Boat's own limit is 100 on the $20 plan and 330 on the $100 plan ([boats.md](boats.md)). Really run: six and eight, as pictured.

| Live window, six boats, one finished | Eight boats: the finished and the asking one are rows |
|---|---|
| ![Six boats, one finished](pictures/view_boats6.png) | ![Eight boats: two are rows](pictures/view_boats8.png) |

Plugin install: [root README](../../README.md#install). More: [details.md](details.md) (keys, guards, tests), [laptop-details.md](laptop-details.md), [boats.md](boats.md) (boats and money), [PARITY.md](PARITY.md), [SKILL.md](SKILL.md) (the rules).

Follows [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen (MIT); ported files: [THIRD_PARTY.md](THIRD_PARTY.md). [MIT License](../../LICENSE).
