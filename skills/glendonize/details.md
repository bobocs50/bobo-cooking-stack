# glendonize: details

Long reference parts moved out of the [README](README.md). The full rules are in [SKILL.md](SKILL.md).

## What it builds, layer by layer

- **Codebase.** One entry function per step file, clear boundaries between modules.
- **Static analysis.** A drill (a small free test) for every function, TDD for bugs, and new code cannot land without one. Lint, types, boundary checks that read the source, and a CI gate of free commands only.
- **Verification.** A push pipeline: a reviewer checks the change against what you asked for, a verifier confirms or refutes each finding, a fixer repairs small ones. Tests run again with the change reverted, to prove they would catch it. Playwright tests the UI on invented data. Where agents share state, a TLA+ model checks it.
- **Prose.** `AGENTS.md` rules for every agent, a numbered log where every decision is written down with its reason, open questions, vendor facts marked checked or not, and notes with one owner each.
- **Human.** You. Before any UI change reaches you, the agent opens its own screenshots, checks them against your reference or the ask, and fixes and shoots again until they match or 5 rounds pass. You get before and after screenshots of a UI change that matters, or whenever you ask, the numbers of a run, and the test that pins the fix. You rule on values, prompts and money.

## Every feature

Each row is something glendonize installs or sets up. It proposes each one with its reason, and nothing goes in without your yes. "Full" means only the Full setup has it.

### Tests that cannot be faked

| Feature | What it does | Setup |
|---|---|---|
| A test beside every source file | A list holds the files that have no test yet. The list can only shrink, and a new file cannot land without a test. Needs a test runner and tests named after their source file | both |
| The number of checks cannot drop | Counts the checks in each test file. A commit that removes one fails unless its subject says `drop test:` and why | both |
| Product code comes with its test | A commit that changes the product code must change a test too, or say `no test:` and why. Each commit of a push is judged alone | both |
| Tests rerun with the change undone | The pipeline reverts the change and runs its tests again. A test that stays green is reported, because it would not catch the change | Full |
| A green run that ran nothing fails | The runner fails when it finds no test, and a skipped test needs a line with its reason | both |
| A place for a test that is red on purpose | A test written before its fix lives in `tests/tdd/`, outside the checks. The commit that fixes it moves it in | both |
| Lint and types on old code | For Python without a linter, Ruff with bug rules only. A type checker gets a list of today's errors per file, and that list can only shrink | both |
| Boundary checks | Read the source as text and fail when a module imports or calls what it must not | both |

### Money

| Feature | What it does | Setup |
|---|---|---|
| Free or paid label | Every script in the paid folder says `Cost: free` or `Cost: PAID` at its top. A script without a label fails the check, and the list of paid scripts is built from the labels | both |
| Paid-run guard | A hook blocks a command that starts a paid script unless you gave your go for that run | Full |
| Free estimate | Asking what a run costs needs no go: the one command that only prints the estimate passes the guard. A test proves that it calls nothing and reads no key | Full |
| Budget ledger | A doc with the estimate before each paid run and the actual after it | both |
| No keys in CI | The CI workflow holds no secrets, so a paid call cannot succeed there | both |
| Model routing | See "Which model gets which work" below | both |

### Private data

| Feature | What it does | Setup |
|---|---|---|
| Protected folders | A hook denies reading and searching the folders you name, with the file tools and from the shell. A path outside the repo is never blocked | Full |

### Several agents at once

| Feature | What it does | Setup |
|---|---|---|
| Worktree setup | A new agent worktree gets the caches linked and `.env` copied, so no agent rebuilds a cache | both |
| Cleanup at session end | Removes agent worktrees and branches only when nothing in them can be lost, and logs what it kept and why | both |
| Coordination log | One file, ignored by git, that every session reads first and writes its work into | both |
| Commits name their files | In a shared checkout a commit names its paths, so it cannot sweep in what another session staged | both |
| Rules for agent briefs | Each agent gets its own prefix for scratch files, the push runs in the background, and a commit subject may only name a test it really changed | both |
| Implementer agent | A subagent on Sonnet that builds a decided plan and stops when the brief is unclear. It is copied into the repo only when other people need it | both |
| A model of shared state | Where agents or jobs share state, a TLA+ model checks it | both |

### Long sessions

| Feature | What it does | Setup |
|---|---|---|
| Re-read after compaction | After Claude Code shortens a long session, a hook reads the coordination log, the last commits and the git status back in. Those win over the summary | both |
| Compact instructions | `CLAUDE.md` says what a summary must keep: the task, the open decisions, agents in flight, commits, paid runs | both |
| Status line | See the Full or Yolo table below | both |

### Docs and decisions

| Feature | What it does | Setup |
|---|---|---|
| Owner index | `docs/README.md` lists every doc with what it owns, what it does not own and when to update it | both |
| Vendor facts | An external fact is marked VERIFIED with a link, or ASSERTED until someone reads the source | both |
| Open questions | A missing decision gets a number and the act that would settle it | both |
| Citations that resolve | Code cites decisions by number, and a check fails on a number or path that does not exist | both |
| Plans doc | Work that runs over several sessions is written where every session reads it, with a "Done when" line. A finished plan is kept | both |
| Trust pyramid in the repo | `docs/WORKFLOW.md` maps each layer to the repo's own files | both |
| Harness table | The repo's README lists every rule file, check and hook that exists, rebuilt on every run | both |
| Issue template with proof | A new issue needs a Proof section and a "Done when" section | both |
| Issue loader | `/issue-context N` loads an issue with its context | both |
| Conflict brief | Where a planned file contradicts your own rules, both sides are quoted and you rule | both |
| No comments, checks that teach | Why goes in the commit and behaviour in a test. A failing check says what to do instead | both |
| A cap on `AGENTS.md` | 8 KiB, checked, because every agent loads it every time | both |

### Review

| Feature | What it does | Setup |
|---|---|---|
| Review by risk | A change that can break little and is easy to undo gets a light review. One that is large and cannot be undone gets yours | both |
| Greptile only when asked | A config that keeps Greptile quiet until someone calls it. Greptile is a paid service and is never proposed as needed | Full |
| A review that ends | Only a confirmed error stops a push: a wrong value, lost data, unrecorded money. Smaller findings are listed. After 3 rounds of fixes you decide, and only you can accept a finding as it is. The reviewer is told what was already raised and answered | Full |
| The writer cannot block | The AI that writes the pull request text may name a doubt. It stands on the page as not verified and stops nothing. It knows what you already answered | Full |
| Push often, open once | A branch is pushed as often as you like. Each push is reviewed for its new commits only, and opening the pull request runs no review again | Full |
| Short path for notes | A push that changes only notes starts no AI at all: one free check, then it is pushed. A file that steers agents, such as `AGENTS.md`, is not a note | Full |
| Launch phase | Parked as an open question and a plan until the product has real users | both |

## A pull request you can read

`python .claude/hooks/ship.py --pr` sends a change to its own branch and opens a pull request. The pipeline never merges it; you do. Until then the branch can be pushed as often as you like (`ship.py` without `--pr`): each push is reviewed for what is new in it, and the pull request reviews only what no push has.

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

This is about pull requests that touch the product code. It works at every push of a branch. Other files are read by Claude, and so is a direct push to main. With `off`, no AI reviews any file of a branch.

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
