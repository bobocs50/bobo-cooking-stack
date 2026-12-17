# glendonize: details

Long reference parts moved out of the [README](README.md). The full rules are in [SKILL.md](SKILL.md).

## What it builds, layer by layer

- **Codebase.** One entry function per step file, clear boundaries between modules.
- **Static analysis.** A drill (a small free test) for every function, TDD for bugs, and new code cannot land without one. Lint, types, boundary checks that read the source, and a CI gate of free commands only.
- **Verification.** A push pipeline: a reviewer checks the change against what you asked for, a verifier confirms or refutes each finding, a fixer repairs small ones. Tests run again with the change reverted, to prove they would catch it. Playwright tests the UI on invented data. Where agents share state, a TLA+ model checks it.
- **Prose.** `AGENTS.md` rules for every agent, a numbered log where every decision is written down with its reason, open questions, vendor facts marked checked or not, and notes with one owner each.
- **Human.** You. Before any UI change reaches you, the agent opens its own screenshots, checks them against your reference or the ask, and fixes and shoots again until they match or 5 rounds pass. You get before and after screenshots of a UI change that matters, or whenever you ask, the numbers of a run, and the test that pins the fix. You rule on values, prompts and money.

## It remembers every decision

Each decision gets a number and a reason, and the code cites it. An agent that wants to change a rule finds why it exists first. A missing decision becomes an open question, and only that branch stops. After a long session, the state is rebuilt from disk, not from memory.

## Full or Yolo

glendonize asks first which one you want. A Yolo repo can be upgraded to Full later by running it again.

| | Full | Yolo |
|---|---|---|
| Rules, decision log, notes | yes | yes |
| Drills and lint before each commit | yes | yes |
| Push pipeline with verifier | yes | plain `git push` |
| Screenshot proof for UI changes | yes | yes |
| Status line with the session's name and a fixed label per terminal (`shop-1`), on your yes ([script](templates/statusline/statusline.py)); it also shows the fill toward compaction (`ctx 73% · 219k of ~300k`) and records it for firstclaude | yes | yes |
| Guards against paid scripts and private folders | yes | no |
| Good for | long projects, real data | hackathons, prototypes |

## Resuming

The first pass writes nothing. Run it again later and it picks up where it stopped.
