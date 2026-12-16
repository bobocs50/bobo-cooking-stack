<div align="center">

<img src="../../assets/readme/page-firstboat.svg" width="100%" alt="firstboat. A crew on rented machines.">

One session on your laptop, a crew on rented machines. Each task gets its own cloud computer, the work comes back to you, and the computers are deleted. Runs on [Boat](https://boat.dev).

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstboat-flow.svg" width="100%" alt="A laptop on a pier gets one order with a maximum of three. Three boats sail in, boat-1 to boat-3. Each gets a task and runs Claude Code, the work comes back to the laptop, and after it was checked and merged the boats sail off, deleted."></p>

## What it does

You type `/firstboat max 5: <what should be done>`. The first mate splits the order, starts a Boat VM for each task that gains from its own (`boat-1`, `boat-2`, ..., never more than you said; small related tasks share one), runs Claude Code on each, checks what comes back, merges it when you say yes, and deletes the boats.

## Start in three steps

1. Once: type `/firstboat make the template`. A boat's desktop opens in your browser: log in to Claude there (not to GitHub), install what your projects need, and say when you are done. The session checks the login and saves the template: a snapshot on the $100 plan, else it keeps that boat, stopped ([boats.md](boats.md)).
2. Inside your repo, start `claude` and type `/firstboat max 3: <what should be done>`. No number means at most 3 boats.
3. Say yes when it asks whether it may copy your project, with its git history, to the boats. Type `/firstboat ahoy` whenever you want to know where things stand.

## Commands

| Command | What it does |
|---|---|
| `/firstboat max 5: <what should be done>` | starts the crew, at most 5 boats at once; without a number at most 3 |
| `/firstboat ahoy` or `/firstboat-ahoy` | shows where every task stands, then the open questions one by one |
| `/firstboat-bearings` | shows the board fresh: boats, open questions, running and waiting tasks, the money |
| `/firstboat-view` | shows all running boats live in one window ([below](#the-live-view)) |

## What you need

Before the first use you need the `boat` program signed in, a Boat plan of $20 or more, and a template with Claude logged in ([boats.md](boats.md)). The $20 plan gives the sizes `small` and `default`, no saved snapshot: boats are copied from the stopped template boat. The $100 plan also gives saved snapshots and the size `large`. Python 3.8 or newer and git; no other packages.

**Never share the saved template.** It holds your Claude login: whoever can start a boat from it can use your Claude account.

A running boat of the size `default` costs $0.036 an hour, of the size `large` (the $100 plan) $0.072, a stopped one nothing ([boats.md](boats.md)).

Tested on Windows 11 and on Boat's Ubuntu. macOS is not tested.

## The live view

`/firstboat-view` opens one window with a pane per running boat, each showing its Claude session, and a board below: what runs, what is next, what waits for you, what was spent. `/firstboat` opens it by itself after the first start. New boats get a pane, finished ones lose theirs. It only reads: closing it stops no boat.

**Python is the standard.** The view runs with Python alone in a normal terminal window and needs nothing extra. [WezTerm](https://wezterm.org), a free terminal program, is the nicer option; it comes only when you switch it on: `python scripts/fb_view.py --set wezterm` (back: `--set python`). The setting is kept in firstboat's state folder, not in your project. A window of the other kind that is open already stays the only one.

| | Python (standard) | WezTerm (if set) |
| --- | --- | --- |
| Show boat-2 | `2` shows it large | `Alt+2` goes to its pane |
| One boat large | `2`, then `0` for all boats | `Alt+Enter`: full screen, larger text; again: back |
| The board | always below | `Alt+0` |
| Close | `q` or Ctrl-C | `Alt+Q` |
| Window size | not a key: the terminal's own | `Alt+M`: a normal window of two thirds of the screen (as it opens), or maximized |
| A small window | one boat at a time | the panes get smaller |

<details>
<summary>More about the live view</summary>

- **Switch WezTerm on**: install it (Windows `winget install wez.wezterm`, macOS `brew install --cask wezterm`, Linux [see its page](https://wezterm.org/install/linux.html)), then `python scripts/fb_view.py --set wezterm`. Two extras make it nicer: the font Hack Nerd Font, and Python's Pillow, which computes the background from your Windows wallpaper. Set but not installed: Python opens, with a hint. A broken value counts as Python.
- **For one call**: `--wezterm` or `--plain`. **In the terminal you are in**: `python scripts/fb_view.py --here` from this skill's folder.

The WezTerm window is tested on Windows 11 only. The Python view was run in a real tmux pane on Linux (drawing, the keys 2, 0 and q, the terminal as before afterwards) and in a Windows console; opening a window for it on Windows and macOS is not tested yet.

</details>

## How to look at a boat

The live view only shows. To look at one boat and type to its Claude, for example to answer a dialog:

- **Ask the first mate** to show you `boat-2`. It opens the boat's desktop in your browser, with Claude's screen in a terminal.
- **On Boat's own web page**, open a terminal on the boat. It goes to that boat's Claude by itself. So does any other new terminal there, on its desktop or over SSH.
- What you type there goes to Claude. To leave without stopping it, press Ctrl-B, then D: you get a normal shell on the boat, and `tmux attach` takes you back. Closing the tab does no harm either.
- "Claude does not run on this boat now" means that the boat was resumed or is still starting. Ask the first mate.

This works on a boat from the moment its Claude was started (or started again) by this version. Only a new terminal that you type into is taken there: scripts, single commands, a tmux inside and Claude's own shells are left alone. It needs `bash`, the shell a boat has.

## What it guards

- Never more boats than your maximum, also when two starts happen at once, and only as many as there are tasks.
- A spending limit that counts the worst case before a start: $5 in any 24 hours unless you name another.
- Every boat stops by itself after one hour if your laptop is gone, or after the hours you name for the order. Its files are kept.
- No project leaves the laptop before you allowed it. No boat gets a GitHub login. Nothing is pushed for you.
- A boat is deleted only after its work was fetched and checked, and only if this skill started it.
- A left-over boat with nothing to save is deleted without being asked; every other one is listed with the reason.

<details>
<summary>Short writing, tests, and what was taken from firstclaude</summary>

### Short writing

Opus or Fable plan and check, Sonnet builds first (then Opus, then Fable); each crewmate starts on the model its task names, `--model` of `fb_task.py add`. Crewmates answer concisely on their screen ([boats.md](boats.md) "How a crewmate writes"). The idea came from [caveman](https://github.com/JuliusBrussee/caveman) by Julius Brussee; none of its text or code is used here. In a small test of ours (short sessions, 9 to 18 for each rule) its voice saved nothing for us, and the plain sentence "Answer concisely." saved about 7 percent of the output tokens.

### Tests

```
python scripts/run_tests.py
```

They use a fake `boat` program, start nothing real and cost nothing. The tests that type into a boat need `bash` and `tmux`; on Windows, which has no `tmux`, they are skipped and the run says so.

### What was taken from firstclaude, and what was not

firstboat is a fork of [firstclaude](../firstclaude/README.md), which follows [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen (MIT). Both, and this skill, are under the MIT License ([LICENSE](../../LICENSE)).

| firstclaude | Here | Why |
|---|---|---|
| `SKILL.md`, `talk.md`, `watch.md`, `landing.md` | rewritten, shorter | the same roles and rules; boats in place of terminals |
| `crew-busy.md` | one rule in `SKILL.md` step 4, `fb_task.py next` | a waiting task is the backlog |
| `ahoy.md`, `fc_board.py`, `fc_digest.py`, `fc_decisions.py` | `fb_task.py board`, `ask`, `answer` | one state file, one board |
| `launch.md`, `fc_launch.py` | `boats.md`, `fb_boat.py`, `fb_crew.py` | a crewmate is a VM, not a terminal |
| `fc_brief.py` and its template, `fc_task.py` | `fb_task.py`, `fb_brief_template.md` | the rules for a machine without a first mate in reach |
| `fc_watch.py` | `fb_watch.py` | looks through `boat exec`; also renews the automatic stop |
| `fc_land.py`, `fc_validate.py`, `validate.md` | `fb_land.py` | the merged result is proven before the base moves |
| `fc_text.py` | the lock and the atomic write in `fb_common.py` | the state is JSON, not tables |
| `projects.md`, `fc_projects.py` | `fb_boat.py allow`, `projects` | the list is also the permission |
| `fc_crew.py`, `fc_pointer.py`, `fc_fill.py`, `fc_init.py`, `fc_config.py`, `memory.md` | left out | one boat holds one task, and all state is one file |
| `compaction.md`, `fc_after_compact.py`, `fc_dialog.py`, `fc_watch_guard.py`, `fc_wait.py`, `fc_install.py` | left out | hooks and messages for sessions on the same machine; the brief has the re-read rule, the watcher reads the screen |
| `fc_clean.py` | `fb_boat.py clean` | it cleans boats, not folders |
| pull requests (`direct-PR`), `yolo` | left out | the owner pushes; there is no GitHub login on a boat |
| `PARITY.md`, `LESSONS.md` | left out | firstclaude's own history |

</details>
