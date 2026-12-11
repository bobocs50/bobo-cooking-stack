---
name: ui-compare
description: Screenshots of a UI change. Before reporting ANY UI change, take your own screenshots, open them, judge them against the target and keep fixing until they match ("Look before you come back"). Show the user a before/after page only after a UI change that matters (a new screen, layout or flow), or when the user types /ui-compare or asks "show me what changed" on screen. A change that is only motion gets no screenshot: report a motion test in words. Needs a .ui-compare.json in the repo.
---

# ui-compare

The user does not read code. Two things follow. You look at every UI change yourself
before you report it, and loop until it matches the target (next section). After a UI
change that matters, the user also gets the before and after side by side, to say
whether it is good (Run it).

## Look before you come back

For every UI change, small ones too: it costs the user nothing. Follow it literally.

1. Before the first screenshot, write the target down:
   - the user's reference image, when they gave one; and
   - a checklist of 3 to 10 lines from the words of the ask: what must be visible,
     where, and what must not happen. Always include: no sideways overflow, nothing
     overlapping, all text readable against what is behind it, nothing hidden behind
     a fixed element (header, dock, banner).
2. Take the screenshots of the changed screens at the widths and modes that matter: at
   least one desktop and one phone width, light and dark where the UI has both. Use
   the repo's own shots command:

       python "%USERPROFILE%\.claude\skills\ui-compare\ui_compare.py" --repo <repo> --after-only

   It shoots the working tree (or `--head <commit>`) and prints one
   `UI_SHOT <absolute path>` line per PNG, then `UI_COMPARE <folder>`. If the spec does
   not cover a screen, width or mode you need, add it to the spec first. Without a
   `.ui-compare.json`, use the repo's own screenshot spec and its output folder.
3. Open every PNG yourself with the Read tool. One you did not open was not looked at.
4. Judge each checklist item, and the reference if there is one: `met` or `not met`,
   with what the screenshot shows ("the third card wraps below the others at 390 px").
5. Any `not met`: fix it, take the screenshots again, open them again, judge every item
   again. One pass of steps 2 to 5 is a round.
6. Come back to the user only when every item is `met`, or after 5 rounds (or the cap
   the user named). At the cap, say plainly which items are still `not met` and show
   the last screenshots.
7. The report names: the screenshot files of the last round, the checklist with each
   verdict, the number of rounds, and what a still image cannot show (motion, hover,
   focus order, real devices, real data). Never call those checked.

A visual check is claimed only for PNGs you opened in this session, in the round you
report. The user, 2026-12-11: "you alwys prrove with scerenshots never with locahost" and
"we have this harness": a UI result is proven by screenshots you opened, named in the report,
never by a localhost or preview link for the user to open. If you could not look (the data rule forbids it, the shots failed, no image
tool), say so and do not claim the loop ran; "the page is open for you" is then the
honest report.

### Motion only: a motion test in words, no screenshot

The user, 2026-12-11: "if oyu show anmtion i dont need the screenshto remove this and fix".
A change that is only motion (an animation added, removed or retimed, every frame at rest
looking as before) gets no screenshot and no before/after image. Prove it with a motion test
in a headless, muted browser and report it in words:

- two screenshots N seconds apart: they differ where motion should run, and are identical
  where it should not;
- the running animations (`document.getAnimations()`), counted on the elements that should
  move and on those that should not;
- with reduced motion emulated, nothing moves that the change animates;
- a content check beside it (the text and elements present), so an empty page cannot pass.

Run the test on the commit before the change too, so it is shown to fail there. A change
that touches the look at rest as well (colour, layout, size) is not motion only: the loop
above and the before/after image apply.

## Run it

1. Pick the commits. Base = the commit before the change (e.g. `origin/main` or
   `HEAD~1`). Head = the commit with the change, or `WORKTREE` for uncommitted work.
2. Run, in the background if it may take minutes (it builds the frontend twice):

       python "%USERPROFILE%\.claude\skills\ui-compare\ui_compare.py" --repo <repo> --base <commit> --head <commit|WORKTREE> --open

   In Git Bash use `"$USERPROFILE/.claude/skills/ui-compare/ui_compare.py"`.
3. The last stdout line is `UI_COMPARE <path>` (the compare.html) or
   `UI_COMPARE FAILED <reason>`. Exit 0 ok, 1 failure, 2 usage error. Before it, one
   `UI_PAIR <path>` line per view shot on both sides: one PNG, before left, after right.
   The user, 2026-12-11: "always befoer after screenshots instrad of giving serferal". The
   report names one pair per view, each opened by you, not the loose before and after shots.
4. Tell the user the full path of compare.html. `--open` has already opened it in the
   default browser; if the run was started without it, run `start "" "<path>"`.
5. Report what the page shows only if you opened the PNGs in this session (see data
   rule). Never claim a visual check you did not take; "the page is open for you" is
   the honest default.

On `FAILED`, quote the reason verbatim and stop; do not retry blindly.

## What it does

- Checks out base and head as temporary detached git worktrees (WORKTREE = a copy of the
  tracked and untracked-not-ignored files), runs the repo's `setup` and `shots`
  commands in each, removes the worktrees afterwards, also on failure.
- Output: `C:\Users\<user>\ui-compare\<repo>\<YYYY-MM-DD-HHMM>-<shortsha>\` with
  `before\`, `after\`, `pairs\<view>-before-after.png` (joined, stdlib only; a PNG it cannot
  read stays as two images with a "not joined" line), `compare.html` (one joined image per
  view, inline CSS, relative images, no CDN) and the marker `.ui-compare-run`. A name on one
  side only shows as "new" or "gone".
- Before any setup it reads the shots spec as text (the `copy_into_base` files, files the
  `shots` command names, `playwright.config.*`) and stops when it launches a browser without
  `--mute-audio` or turns headless off: the user heard music from test browsers on 2026-12-11.
- Retention at every run: the newest 10 run folders per repo stay. A folder without the
  marker, or holding a file named `keep`, is never deleted. The first prune on a machine
  runs dry and writes `.pruned-once`. `--prune-dry-run` only prints what would go.

## Data rule

Screenshots show test or invented data only (R4, D-226). Read the PNGs yourself only when
the config's `"data"` says the data is invented. Real or unknown data: do not open the
images, give the user the path and let them look.

The self-review loop runs on the invented fixture only. Where the repo's rules forbid you
to look at real content, loop on the fixture and say in the report that real content was
not looked at.

## Add it to a new repo

No `.ui-compare.json` makes the script stop with a message. To add one:

1. Ask the user (clickable question) which test data the screenshots may show: an
   invented fixture, a seeded demo account, a mock server. Never real or customer data. If
   no such data exists, say so and stop; do not point the app at real data.
2. Find how the repo starts its UI and runs browser tests (usually Playwright).
3. Write a spec that opens each screen and saves PNGs to the folder in env
   `UI_COMPARE_OUT`, serving on env `UI_PORT` (a free port the script picks). Every
   browser it launches runs headless with `--mute-audio` in its launch args; the script
   refuses a spec without it.
4. Commit `.ui-compare.json` at the repo root:

       {"cwd": "frontend",
        "setup": [["npm","ci"],["npm","run","build"]],
        "shots": ["npx","playwright","test","e2e/ui_compare.spec.ts","--workers=1"],
        "copy_into_base": ["e2e/ui_compare.spec.ts","e2e/fixture.ts"],
        "path_extra": ["C:\\Program Files\\nodejs"],
        "data": "invented fixture e2e/fixture.ts"}

   - `cwd`: folder (relative to the repo root) where the commands run.
   - `setup`: commands run in order in both checkouts, each a list of arguments.
   - `shots`: the command that writes PNGs into `UI_COMPARE_OUT`.
   - `copy_into_base`: files (relative to `cwd`) copied from head into the base checkout,
     so an old base commit that predates the spec still gets shots.
   - `path_extra`: folders put in front of PATH (Node is not on PATH on this machine).
   - `data`: one line naming the test data; start it with "invented" only if it is.
5. Test with `--base HEAD --head WORKTREE` and open the page.

## Self-test

`python "%USERPROFILE%\.claude\skills\ui-compare\test_ui_compare.py"`: free, offline,
temp folders only (it sets `UI_COMPARE_ROOT`, so it never touches the real output folder).
