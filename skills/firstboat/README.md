<div align="center">

<img src="../../assets/readme/page-firstboat.svg" width="100%" alt="firstboat. A crew on rented machines.">

One Claude Code session on your laptop runs a crew of Claude Code agents on rented [Boat](https://boat.dev) machines, each in tmux, and shows them live.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstboat-flow.svg" width="100%" alt="A laptop on a pier gets one order with a maximum of three. Three boats sail in, boat-1 to boat-3. Each gets a task and runs Claude Code, the work comes back to the laptop, and after it was checked and merged the boats sail off, deleted."></p>

## Start in three steps

1. Once: type `/firstboat make the template`. A boat's desktop opens: log in to Claude there (not to GitHub), install what your projects need, and say when you are done.
2. In your repo, start `claude` and type `/firstboat max 3: <what should be done>`.
3. Say yes when it asks to copy your project, with its git history, to the boats.

## Commands

| Command | What it does |
|---|---|
| `/firstboat make the template` | Once: makes the boat that every other boat is copied from |
| `/firstboat max 5: <order>` | Starts the crew, at most 5 boats at once; without a number 3. Add a time ("for the night, 10 hours") or a spending limit in dollars if you want one |
| `/firstboat ahoy` | Shows where every task stands, then the open questions one by one |
| `/firstboat-view` | Opens the live window with one pane per running boat |

## How it works

| Part | What it does |
|---|---|
| First mate | Splits the order, checks, merges; never builds |
| Boats | One machine per task, only as many as useful |
| Watcher | Runs in the background, costs no tokens; wakes the first mate on a report, a question, a stall, a used-up limit or a stopped boat, and keeps working boats alive |
| Live window | Python, or WezTerm when switched on |
| Landing | Tests the merged result on your laptop before it merges |
| Cleaner | Deletes finished boats, never unsaved work |
| Limits | A maximum of boats, $5 in 24 hours, automatic stop after one hour without the laptop |
| Models | Opus or Fable plan and check, Sonnet builds |

## When you are away

Boats work on without your laptop for one hour, or for the hours you name in the order. A question waits for you.

## What you need

- The `boat` program signed in, a Boat plan of $20 or more, Python 3.8 or newer and git.
- A boat of the size `default` costs $0.036 an hour, a stopped one nothing ([boats.md](boats.md)).
- **Never share the saved template.** It holds your Claude login.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstboat
```

Plugin install: see the [root README](../../README.md#install). The live window's keys, looking at one boat, the guards, the tests and what was taken from firstclaude are in [details.md](details.md); the boats and the money in [boats.md](boats.md); the rules in [SKILL.md](SKILL.md).

firstboat is a fork of [firstclaude](../firstclaude/README.md), which follows [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen (MIT). Both are under the MIT License ([LICENSE](../../LICENSE)).
