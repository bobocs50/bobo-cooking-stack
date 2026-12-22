<div align="center">

<img src="../../assets/readme/page-glendonize.svg" width="100%" alt="glendonize. The only harness you need.">

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/trust-pyramid.svg" width="100%" alt="Trust pyramid with five layers: codebase, static analysis, verification, prose, human. Cheapest and most automatic at the top, human time at the bottom."></p>

<p align="center"><sub>The trust pyramid by poteto (Lauren Tan). Every rule goes in the highest layer that can hold it. People only decide what no layer above can.</sub></p>

## What it is

glendonize prepares a git repo so several AI agents can work in it safely. It adds written rules, a numbered log of every decision, and checks that cost nothing.

## What it does for you

- Each agent change comes with proof you can check: a test, a verdict, a screenshot, a number.
- In Full, a change can arrive as a pull request written for you: what goes in, what came out before, what comes out now.
- Every decision is written down with its reason, so no agent undoes a rule by accident.
- Mistakes are caught before each commit, not after.
- In Full, for a repo with a UI, you get before and after screenshots of a UI change.
- Stopped halfway? Run it again and it continues.

## Commands

| Command | What it does |
|---|---|
| `/glendonize` | Gives the repo its structure: rules, decision log, checks. Asks first: Full is everything, Yolo has no push pipeline and no guards. In Full it also asks who reviews your pull requests |
| "glendonize this", "make this repo agent-ready" | The same, in your words |

## Start in three steps

1. Install it (below).
2. In a git repo, run `/glendonize`.
3. Choose Full or Yolo when it asks. Work goes in gated phases (you approve each one).

## How it works

| Part | What it does |
|---|---|
| Notes | `AGENTS.md` rules, the decision log, open questions, facts marked checked or not |
| Drills | A test beside every source file; where the repo has a test runner, a new file cannot land without one |
| Boundary checks | Read the source as text and fail when a module crosses a line |
| Push pipeline | Full only: a background review of each commit; a reviewer checks the change, a verifier confirms, tests rerun with the change reverted |
| A review that ends | Full only: only a confirmed error stops a push, smaller findings are listed. After 3 rounds of fixes you decide |
| Short path for notes | Full only: a push that changes only notes starts no AI, just one free check |
| Push often, open once | Full only: a branch is pushed as often as you like, each push is reviewed for its new commits only, and the pull request runs no review again |
| Pull requests | Full only: `ship.py --pr` opens one instead of pushing to main. The page says what to read and why, and shows Before and Now for inputs that really ran |
| The writer cannot block | Full only: a doubt of the AI that writes the page stands there as not verified, and stops nothing |
| Trying it out | Full only, for a pull request that changes Python product code: up to 12 invented inputs run in a sandbox against the old and the new code |
| Reviewer of your choice | Full only, for pull requests: Claude, Codex, Copilot or none. Claude checks every finding, and takes over when the chosen one cannot run |
| Guards | Full only: block paid scripts and private folders |
| Free estimate | Full only: the command that only prints what a run costs passes the guard, once a test proves it is free |
| Model routing | A table in `docs/WORKFLOW.md`: which model gets which work, who reads the result, what happens when it fails, and the spend limit |

## Example

```
You:    /glendonize
Claude: Full or Yolo? (Yolo: no push pipeline, no guards)
You:    Full
Claude: Who reviews your pull requests? (Claude, Codex, Copilot, off)
You:    Claude
Claude: Survey done. Only AGENT_READY.md was written.
        Phase 1 is next. Go?
You:    go
```

## Needs, cost, limits

- A git repo and Claude Code.
- The checks it installs are free.
- Review by Claude uses your Claude plan. Codex and Copilot need their own program, login and plan, and run only if you choose them.
- The Codex reviewer has been tested against a stand-in only, not yet with the real program. Codex's read-only mode stops it from writing, not from reading: do not choose it on a computer that holds files it must not see.
- Yolo has no guards against paid scripts; watch your API costs.
- A Yolo repo can be upgraded to Full by running it again.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill glendonize
```

More in [details.md](details.md) (the layers, every feature in one list, pull requests and who reviews them, which model gets which work, the decision log, Full or Yolo, the status line).

MIT License ([LICENSE](../../LICENSE)).

## Built from

- The structure from [glendonC](https://github.com/glendonC/1321)
- The push pipeline from Kun Chen's [no-mistakes](https://github.com/kunchenguid/no-mistakes)
- The trust pyramid from poteto (Lauren Tan), and the idea of one stack of skills that makes agents work like careful engineers from her [pstack](https://github.com/cursor/plugins/tree/main/pstack)

The full rules are in [SKILL.md](SKILL.md). [All skills](../../README.md)
