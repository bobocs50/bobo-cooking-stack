# Lessons

First-mate mistakes and the check that now stops each one. Ranked by the user's time lost. Only rows 1 and 2 were timed; the order of the rest is an estimate.

## 2026-12-09

| # | Mistake | Time lost | What stops it now | Test |
|---|---|---|---|---|
| 1 | A crewmate spent an hour on a 1-of-255 pixel tolerance, with files changing and no commit. Nothing woke the first mate, because a stall meant no change at all. | ~60 min | Watcher event `long-running`: files change, but no commit or report for 20 minutes. The wake lists the changed files and the crewmate's latest session lines. | `test_fc_watch.py` `case_long_running` |
| 2 | A before/after sheet sat unopened while the first mate asked the user to open a preview on a phone; then it offered the push before looking, and the sheet showed a desktop browser had lost content. | ~40 min | A ship reaches `reported` only with `--sheet <path>` or `--no-sheet`, and `fc_task.py` opens the sheet. SKILL.md step 6.4: tell the user what each panel shows before any push question. | `test_fc_task.py`, `test_fc_brief.py` |
| 3 | 2026-12-10: the watcher woke the first mate with commit hashes only; the sheet was written 15 minutes later and nothing woke it, so the user had to ask for the push line. | ~8 min | The watcher's `report` carries the sheet the brief names, with its time, and a rewritten sheet fires `report` alone. watch.md: open it, describe it and give the push line in that turn. | `test_fc_watch.py` `case_sheet` |
| 4 | 2026-12-10: on its first live run the sheet watcher listed the user's screenshot, quoted in a section added after the row's Time, and missed the sheet, because a route (`/neetcode`) earlier on the line swallowed its path. | not timed | Every place on the line where a path can start is tried, and an image counts only if it was written after the dated section that names it. | `test_fc_watch.py` `case_sheet_quoted` |
| 4 | A first mate session broke, and the next one found no `.firstclaude/`. It dispatched by message alone, with no brief, no task row and no watcher. | not timed | `fc_brief.py new` refuses a repo without `crew.md` and `config.md` (exit 6) and names the `fc_init.py` call. The install adds the watcher guard as a Stop hook. | `test_fc_brief.py`, `test_fc_install.py` |
| 5 | A fix passed 156 emulated phone checks and failed on the user's iPhone. | not timed | A brief rule: a proof says what it does not test (an emulator is not the device), and the report lists that under Skipped. | `test_fc_brief.py` |
| 6 | A pixel allowance of 12 per channel let missing content through. | not timed | The same rule: each visual tolerance is paired with an element count and a text check in each engine. | `test_fc_brief.py` |
| 7 | An order that could be read two ways was dispatched as the wrong task. | not timed | `fc_brief.py new` requires `--read-back`, and the first mate puts that line in its dispatch message to the user. | `test_fc_brief.py` |
| 8 | The watcher reported a commit that did not exist. Its baseline was the first mate's checkout, which lagged origin. | not timed | The baseline is the task branch's own fork point, read in its worktree, moved up past commits older than the row. | `test_fc_watch.py` `case_late_task_base` |
| 9 | The first mate removed a crewmate's worktree after landing without a word, and the crewmate reported its work as lost. | not timed | A brief rule: after the report, a missing worktree after landing is expected, and the commits are on the branch. | `test_fc_brief.py` |
| 10 | The user named the crew ("72, 77 and 3c") and the first mate asked again. | not timed | SKILL.md step 1.3: terminals the user named are the crew. Step 1.4: a short name matches the row it ends, and a one-typo name resolves to its row without a question. | none: text only |
| 11 | `/ahoy` showed no board for a crew of one repo, because the board required the project registry. | not timed | `fc_board.py` boards a repo with its own `crew.md` without the registry. | `test_fc_board.py` |
| 12 | Test browsers played the site's music on the user's machine. | not timed | A brief rule: every browser a crewmate launches runs muted. | `test_fc_brief.py` |
