# glendonize: details

Long reference parts moved out of the [README](README.md). The full rules are in [SKILL.md](SKILL.md).

## What it builds, layer by layer

- **Codebase.** One entry function per step file, clear boundaries between modules.
- **Static analysis.** A drill (a small free test) for every function, TDD for bugs, and new code cannot land without one. Lint, types, boundary checks that read the source, and a CI gate of free commands only.
- **Verification.** A push pipeline: a reviewer checks the change against what you asked for, a verifier confirms or refutes each finding, a fixer repairs small ones. Tests run again with the change reverted, to prove they would catch it. Playwright tests the UI on invented data. Where agents share state, a TLA+ model checks it.
- **Prose.** `AGENTS.md` rules for every agent, a numbered log where every decision is written down with its reason, open questions, vendor facts marked checked or not, and notes with one owner each.
- **Human.** You. Before any UI change reaches you, the agent opens its own screenshots, checks them against your reference or the ask, and fixes and shoots again until they match or 5 rounds pass. You get before and after screenshots of a UI change that matters, or whenever you ask, the numbers of a run, and the test that pins the fix. You rule on values, prompts and money.

## A pull request you can read

`python .claude/hooks/ship.py --pr` sends a change to its own branch and opens a pull request. The pipeline never merges it; you do.

The page starts with what changes and why. Then comes a table with inputs that really ran, for example (a change that turns pounds into kilograms):

| What goes in | Before | Now |
|---|---|---|
| 14 pounds | 14 | 6.35 |
| no weight | it crashed | no value, with the reason |

After that: the few pieces you should read and why each matters, the proof, the risk, and who reviewed. The numbers and results come from the script, not from a model. A check that did not run is listed under Risk.

The inputs are invented. They run in a sandbox that refuses the network, other programs, private folders, paid scripts and writing files.

## Who reviews it

glendonize asks once. The answer is in `.claude/ship.local.json`, which git ignores, so every computer has its own.

| Choice | What you need |
|---|---|
| `claude` (default) | nothing more than Claude Code |
| `codex` | OpenAI's Codex CLI, signed in, on your own plan or key |
| `copilot` | GitHub's Copilot CLI, signed in, with a Copilot licence |
| `off` | nothing; no AI reviews your pull requests, and each page says so |

This is about pull requests that touch the product code. Other files in a pull request are read by Claude, and so is a direct push to main. With `off`, no AI reviews any file of a pull request.

Whoever reviews, a fresh Claude checks every finding before anyone acts on it. If Codex or Copilot is missing, not signed in or fails, Claude reviews instead and the page says why. The Codex choice has been tested against a stand-in only, not yet with the real program. Codex's read-only mode stops it from writing, not from reading: do not choose it on a computer that holds files it must not see.

## Which model gets which work

Some work needs the strongest model and some does not. glendonize writes the routes into `docs/WORKFLOW.md`, one row per kind of work:

| Work | Who or which model | Who reads the result | When it fails | Spend |
|---|---|---|---|---|
| A change whose plan is decided | the `implementer` agent on Sonnet | the session that planned it reads the diff and runs the tests | Not recorded | on your Claude plan |
| Review of a pull request | the reviewer you chose | a fresh Claude checks each finding | Claude reviews instead, and the page says why | the reviewer's own plan |

The rows come from your repo's files: the agents, the pipeline settings, the list of paid scripts, the decision log. Where no file answers a cell, it says `Not recorded`, and glendonize asks you. You decide, or it becomes an open question.

Four rules stand under the table. Hard or risky work goes to the strongest model and a person reads the result. Routine work with tests behind it goes to a cheaper, faster one. Every row says what happens when its model is down, slow or over its limit. Every row has a spend limit you can look up.

glendonize installs no gateway. The table is a written rule, and nothing enforces it while the code runs.

## It remembers every decision

Each decision gets a number and a reason, and the code cites it. An agent that wants to change a rule finds why it exists first. A missing decision becomes an open question, and only that branch stops. After a long session, the state is rebuilt from disk, not from memory.

## Full or Yolo

glendonize asks first which one you want. A Yolo repo can be upgraded to Full later by running it again.

| | Full | Yolo |
|---|---|---|
| Rules, decision log, notes | yes | yes |
| Drills and lint before each commit | yes | yes |
| Push pipeline with verifier | yes | plain `git push` |
| Pull requests with a Before / Now page, tried inputs and a reviewer of your choice | yes | no |
| Screenshot proof for UI changes | yes | yes |
| Status line with the session's name and a fixed label per terminal (`shop-1`), on your yes ([script](templates/statusline/statusline.py)); it also shows the fill toward compaction (`ctx 73% · 219k of ~300k`) and records it for firstboat | yes | yes |
| Guards against paid scripts and private folders | yes | no |
| Good for | long projects, real data | hackathons, prototypes |

## Resuming

The first pass writes nothing. Run it again later and it picks up where it stopped.
