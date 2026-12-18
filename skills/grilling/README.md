<div align="center">

<img src="../../assets/readme/page-grilling.svg" width="100%" alt="grilling. Nothing gets built by guess.">

Outcome first, then research and a proposal, then every decision, and it ends with what good looks like.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/grilling-tree.svg" width="100%" alt="One grilling session in five phases: 1 outcome (you: done when, example), 2 your idea (you: one line, or none), 3 research (Claude: facts and proposal), 4 grilling (Claude: every decision, recommended), 5 good looks like (you: references, confirm). Then you explain the two biggest decisions in your own words."></p>

<p align="center"><sub>Facts are Claude's job, decisions are yours. Your idea comes before Claude's, so you decide instead of only approving.</sub></p>

## What it is

A Claude Code skill that questions you about a plan before anything is built. Claude finds the facts, you decide, and each question comes with Claude's recommendation.

## What it does for you

- You can explain every decision of your plan afterwards, in your own words.
- Claude looks up the facts, so your time goes to decisions.
- Each question comes with a recommendation to agree or argue with.
- A `Done when:` line says how you will know the plan worked.
- Nothing is built until you confirm.

## Commands

| Command | What it does |
|---|---|
| `/grilling` | Starts a grilling: outcome first, then Claude's research, then every decision with its recommendation |
| `grill me: <plan>` | The same, with the plan in your words; other 'grill' phrases work too |

## Start in three steps

1. Install it (below).
2. Tell Claude to grill you on a plan, for example `grill me: our nightly export job sometimes sends the same report twice.`
3. Answer the questions it asks, each with its recommendation.

## How it works

| Part | What it does |
|---|---|
| Outcome | You state the problem and what done looks like; Claude writes the `Done when:` line |
| Your rough idea | One line from you, or "none", before Claude shows anything |
| Research | Helper agents look up facts; Claude proposes an approach and lists the open decisions |
| Grilling | Rounds of up to 4 clickable questions, each recommended; structure decisions start on your [whiteboard](../whiteboard/README.md) sketch |
| The six lines | Problem, today, good enough, cheapest test, the other option, not included. Nothing is built while one is empty, unless you skip it; filled in, they are the handover ([why](research.md)) |
| What good looks like | A short note of examples, checked against `Done when:` |
| Close (after the five phases) | You explain the two biggest decisions in your own words |

## Example

```
You:    grill me: our nightly export job sometimes sends the same report twice.
Claude: [1] Done when: each report goes out once per day, even after a retry.
Claude: [2] Your rough idea? -> you: "remember what was sent"
Claude: [3] Facts: the job retries on timeout (scheduler config). Approach: a sent-marker
            per report and day, checked before sending. Same as your idea, made exact.
Claude: [4] Key: Report id + date (Recommended) / Report id only
            Order: Mark before / Mark after sending (Recommended)
Claude: [5] Good looks like: the outbox pattern (link), one row per message sent.
```

## Needs, cost, limits

- Claude Code is all it needs; learning mode (it records what you learned across sessions) is optional.
- Cost: only your Claude usage; the research runs several helper agents at once.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill grilling
```

By hand, user-level on macOS / Linux:

```sh
mkdir -p ~/.claude/skills/grilling && curl -fsSL https://raw.githubusercontent.com/bobocs50/bobo-cooking-stack/main/skills/grilling/SKILL.md -o ~/.claude/skills/grilling/SKILL.md
```

Plugin install: see the [root README](../../README.md#install).

For learning mode, from the skill folder or a checkout (the by-hand command above fetches only SKILL.md), copy [templates/](templates/) and fill in `profile.md`:

```sh
mkdir -p ~/.claude/learning && cp -n templates/*.md ~/.claude/learning/
```

Licence: MIT ([LICENSE](../../LICENSE)).

More in [details.md](details.md) (the five phases and the close in full, the files). The full rules are in [SKILL.md](SKILL.md). [All skills](../../README.md)

## Built from

- The grilling with a recommendation on every question from Matt Pocock's [skills](https://github.com/mattpocock/skills)
- Learning mode from [nykooi1/vibe-wise](https://github.com/nykooi1/vibe-wise)
