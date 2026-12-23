# Landing

How a finished ship task reaches the base branch, and how a scout ends. It follows firstmate's project modes. Step 7 of [laptop.md](laptop.md) points here.

Files this page adds to `.firstclaude/`: `config.md`. It fills the PR column of the Tasks table in `crew.md` and writes History lines there, every one through `scripts/fc_task.py` ([laptop.md](laptop.md) step 1.7); column names, task states and what a History line is are in laptop.md step 1. Every step below that changes a state, opens a pull request or merges also writes its History line in the same turn, because a recap after a compaction is built from those lines ([ahoy.md](ahoy.md) step 3).

`landed` is a ship task's state only. A scout ends at `reported` (step 9).

## Step 1: The repo's own rules come first

1. Read the repo's `AGENTS.md` and `CLAUDE.md` before the first landing. If they say how changes are pushed, merged or reviewed, that is the way, in every mode.
2. If they name their own push script or pipeline, use it in place of the push command below. If only the user may run it, hand the user that one command and wait.
3. If a hook or a guard refuses a command, stop. Do not rephrase the command, switch tools or set a bypass variable to get past it. Tell the user what was refused, and give them the one command to run or ask how this repo lands changes.
4. If the rules forbid pushing or merging by an agent, the mode is `local-only` with the merge left to the user, whatever `config.md` says.

## Step 2: Choose the mode (once)

1. If `.firstclaude/config.md` exists, read it and go to step 3.
2. If `git remote` prints nothing, set `local-only`, tell the user in one line, and write the file.
3. Otherwise ask once with `AskUserQuestion`, in these words or plainer:
   - `local-only`: "The work stays on this machine. Each task ends as a commit on its own branch. I merge a branch into your base branch only when you say so."
   - `local-only +yolo`: "As above, and I also merge a branch locally myself once my own check passed."
   - `direct-PR`: "After I have checked a task myself, I push its branch and open a pull request. You merge it."
   - `direct-PR +yolo`: "As above, and I also merge the pull request myself once its checks are green and my own check passed."
4. `fc_init.py` writes `.firstclaude/config.md` at the first start, from these answers ([laptop.md](laptop.md) step 1.7); after that, one key at a time with `python <skill>/scripts/fc_config.py set <key> <value> --repo "<repo root>"` (`add` / `remove validate <command>`, `unset <key>`, `get <key>`, `list`), which refuses an unknown key or a value of the wrong kind. Never by hand. The file:

```markdown
# Config

| Key | Value |
|---|---|
| mode | local-only or direct-PR |
| yolo | off or on |
| branch-prefix | fc/ |
| base | <base branch> |
| merge-method | squash, merge or rebase |
| launch-mode | default |
| fresh-at | 60 |
| fresh-hard | 85 |
| wait-cap | 60 |
```

   The `# Config` heading is needed: a `config.md` without it is refused, with that in the message; an old hand-written one gets the heading above its `| Key | Value |` table.
5. `base`: with a remote, `gh repo view --json defaultBranchRef --jq .defaultBranchRef.name`; without one, `git branch --show-current` in the main checkout. `merge-method` is `squash` unless the user or the repo's rules say otherwise.
6. `branch-prefix` is `fc/` unless the user names another. Branches are `<branch-prefix><slug>`; read `fc/<slug>` in laptop.md and below that way. Changing the prefix affects new tasks only. `launch-mode` is `default` (the user's own default permission mode) unless the user named a mode for the launched crew ([laptop.md](laptop.md) step 1.5, [launch.md](launch.md) "Permission mode"); it changes only on the user's word. `fresh-at` (`60`) and `fresh-hard` (`85`), unless the user names others, are context fills in percent that the start-up digest shows, counted toward the point where Claude Code compacts the session (the status line's percentage counts toward the auto-compact window, not the model's whole context); for a dispatch firstboat only sends to the emptier of two free crewmates. They never hold a task, never trigger a launch, and nobody is asked to /clear ([laptop.md](laptop.md) step 5.2).
   `keep` rows name what housekeeping never stops (`fc_clean.py`, [laptop.md](laptop.md) step 6.10): `fc_config.py add keep "port 5180"`, a folder, a text in the command line, or `none`.
   `wait-cap` is the longest wait in minutes a crewmate may declare with `fc_wait.py` (default 60, [laptop-watch.md](laptop-watch.md#a-declared-wait-is-not-a-stall)).
7. A plain instruction from the user for one task ("open a pull request for this one", "do not push this") wins for that task and does not change the file. `yolo` changes only when the user says so; never switch it on yourself.
8. Two optional keys are described in [validate.md](validate.md): `validate` (one row per command the repo checks a change with) and `ship-command` (the repo's own push pipeline).

Firstmate's `no-mistakes` mode is not included. It runs a separate tool that reviews, tests and publishes a change before the pull request. In its place the laptop crew has two things: firstboat runs the brief's proving command itself and reads the diff, and the repo's own CI runs on the pull request. If the user wants more than that, the answer is a stricter proving command or more CI, not a hand-made review round.

## Step 3: Before any landing

A task may land only when all of this holds:
1. Its row is `reported`: the crewmate reported, and you read the diff and ran the proving command yourself, and it passed (step 6.4 of laptop.md). A report you have not checked yet leaves the row at `working`.
2. `git -C "<worktree>" status --short` prints nothing. Uncommitted changes are not landed work; send them back to the crewmate. The one exception is untracked Python byte code (`__pycache__/`, `*.pyc`): your own proof run leaves it, it is no work, and `cleanup` deletes it (step 8.2).
3. Note the commit you proved: `git -C "<worktree>" rev-parse HEAD`. If the branch moves afterwards, prove it again.
4. Every proof on this page runs inside the task's worktree: `cd "<worktree>" && <proving command>`, never from the main checkout, which holds the base branch and not the change.
5. If `config.md` has `validate` rows or a `ship-command`, [validate.md](validate.md) comes before any landing: the repo's checks run on the committed branch tip in a clean copy, and a repo's own push pipeline is run by the crewmate and is the landing.

## Step 4: local-only

1. Report to the user: what now works, how it was checked, what is open, the branch name. Ask whether to merge, with its `decisions.md` row first ([laptop.md](laptop.md) step 6.6). No word, no merge. Nothing is pushed in this mode. While `away.md` exists the word cannot come, so the question is held ([ahoy.md](ahoy.md) step 6) and only `yolo: on` merges.
   `yolo: on` counts for laptop tasks only; it never lands a boat task. With `yolo: on`, do not ask: merge yourself when your own proof passed on the commit from step 3.3 and the change stays inside what the brief asked for. Step 6.4 still applies. Tell the user afterwards in one line.
2. On the user's word, or under `yolo: on` as above, in the main checkout: `git -C "<repo root>" status --short` must print nothing and `git -C "<repo root>" branch --show-current` must print the base branch. If not, stop and say what is in the way.
3. `git -C "<repo root>" rev-parse fc/<slug>` must print the commit from step 3.3; if it differs, prove again first. Then `git -C "<repo root>" merge --ff-only fc/<slug>`, and `python <skill>/scripts/fc_task.py history --repo "<repo root>" --slug <slug> --line "merged locally by <user's word or yolo>, <commit>"`. Then step 8.
4. If git refuses because the base moved: do not merge another way. A boat task that landed first ([landing.md](landing.md)) moves the base too. Have a crewmate run `git -C "<worktree>" rebase <base>`: who takes it, and the row at `working` meanwhile, as step 5.8 says, because the one that built it may hold its next task by now. Then run the proving command again in the worktree (step 3.4), set the row back to `reported`, and repeat from 2.

## Step 5: direct-PR

1. Check once per session: `gh auth status`. Not logged in: tell the user; logging in is theirs to do.
2. Push the branch (or the repo's own way, step 1): `git -C "<worktree>" push -u origin fc/<slug>`.
3. Write the body to `.firstclaude/reports/<slug>-pr.md` (step 7), then:
   `cd "<repo root>" && gh pr create --base <base> --head fc/<slug> --title "<title>" --body-file .firstclaude/reports/<slug>-pr.md`
4. The command prints the pull request URL. `fc_task.py set --slug <slug> --pr <url> --note "pull request opened, <url>"` writes the PR cell and the History line. The row stays `reported`.
5. Read the checks: `gh pr checks <url>`. Exit 0: every check that reported has passed. Exit 8: still running. Anything else: a check failed or none exist; read the output. What this command prints and returns for a pull request with no checks at all is unverified; whatever it is, "no checks" is never read as passed.
6. While checks run, start `gh pr checks <url> --watch --fail-fast` as a background command (Bash with `run_in_background: true`) and end the turn. It wakes you when it exits. If it exits at once, read its output: that is the unverified no-checks case of point 5, not a result.
7. Tell the user: the full `https://` URL, the outcome in one or two sentences, the risk in one word (`low`, `medium` or `high`, your own reading of the diff), and the check state (`passed`, `running`, `failed: <name>` or `no checks`).
   A launched crewmate is closed now, because its pull request is open and you have checked it: `fc_task.py history --slug <slug> --line "closed after pull request opened"`, then `python <skill>/scripts/fc_launch.py stop --repo "<repo root>" --slug <slug> --clear-pointer`, which also clears its pointer ([compaction.md](compaction.md)). The row stays `reported`, and its terminal no longer counts against `Launch up to <N>` ([launch.md](launch.md)).
8. A failed check, or a change the user or a reviewer asks for: read it and send it to a crewmate.
   1. Who takes it. A user-opened crewmate that built it: the same terminal, when `python <skill>/scripts/fc_fill.py --free <crewmate> --repo "<repo root>"` says it is free. When it holds another task by now, the fix goes to a free crewmate in the same worktree, or it waits until one is free; until then the row stays `reported`. `fc_task.py` does not check this for you. A launched one was closed at point 7: a fresh `spawn` takes it.
   2. `python <skill>/scripts/fc_brief.py append --repo "<repo root>" --slug <slug> --heading "Fix sent back" --text "<the failing output or the review text>"`.
   3. `python <skill>/scripts/fc_task.py state --repo "<repo root>" --slug <slug> --to working --note "fix sent back: <what>"`, with `--crewmate <name>` when another one takes it (a launched one: `fc-<slug>`). Only a `working` row is watched for a dialog, a stall and a dead session.
   4. A user-opened crewmate: `fc_pointer.py set` for it again (laptop.md step 5.4), then the line that the brief changed. A launched one: `spawn` with the same slug, worktree and brief ([launch.md](launch.md)), which writes its pointer again. Start the watcher.
   5. After the fix, prove again in the worktree and push the same branch. The pull request updates itself. Do not open a second one. Then `fc_task.py state --to reported` as at the first report, and the checks of points 5 and 6 again: the row's new time makes the watcher forget the old `red`, so a pull request that is still bad wakes you again. A launched crewmate is closed again as in point 7.
9. With `yolo` off, stop here. The user merges, or tells you to (step 6.3). Keep the watcher running ([laptop-watch.md](laptop-watch.md)): while a `reported` row has a URL in its PR cell it checks the pull request about every 2 minutes and wakes you with a `pr` event when it is `MERGED` or `CLOSED`. `MERGED` leads to step 8. A `pr` wake-up with `state: OPEN` means the pull request needs a fix, not a landing: read `health` and `failed_checks`, then send the fix to a crewmate as step 5.8 says: the row is `working` while the fix runs and `reported` again after it. `CLOSED` (closed without a merge) is a decision for the user: redo it as a new pull request, reopen it, or drop the task. Its row first, with `fc_decisions.py add` ([ahoy.md](ahoy.md) step 5), then ask; the row stays `reported`, and nothing is cleaned up (no worktree, no branch) before the answer. The fallback, when no watcher runs or `gh` is missing: look yourself with `gh pr view <url> --json state --jq .state` on every wake-up for any other reason while a row has a PR cell and is not `landed`, on every board ([ahoy.md](ahoy.md) step 2.4), and when the user says it is merged.
10. Never change the title or body of a pull request a person wrote, and never open a draft unless asked.

## Step 6: Merging a pull request

1. Without `yolo: on` in `config.md` and without the user's word for this pull request: never.
2. With `yolo: on`, merge only when all of this holds: `gh pr checks <url>` exits 0 and its output lists at least one check; `gh pr view <url> --json mergeStateStatus --jq .mergeStateStatus` prints `CLEAN`; your own proof passed on the commit from step 3.3; the change stays inside what the brief asked for. Two cases are not green and go to the user: no checks at all, and a required check that never reported. A required check that never started is missing from the `gh pr checks` list, so exit 0 alone does not rule it out; the `CLEAN` test is there for that. That `CLEAN` is withheld in exactly that case is read from GitHub's documentation and unverified here, so any other value (`BLOCKED`, `UNSTABLE`, `BEHIND`, `UNKNOWN`, ...) means do not merge and tell the user what it says.
3. `gh pr merge <url> --<merge-method> --match-head-commit <sha from step 3.3>`. Never `--admin`. Never merge a pull request with a failed or unreported check, in any mode, unless the user names that check and says to merge anyway.
4. A change that deletes data, cannot be undone or touches secrets or access goes to the user even with `yolo` on.
5. After your own merge, `fc_task.py history --slug <slug> --line "merged by yolo, <url>"`, do step 8, and tell the user in one line with the full URL.
6. While `away.md` exists, the user's word cannot arrive: only `yolo: on` merges, and the away words never stand in for it ([ahoy.md](ahoy.md) step 6.5).

## Step 7: Title and body

Title: one sentence saying what changes for the reader, taken from the brief's "The ask". No slug, no prefix.

```markdown
## What was asked
<the brief's "The ask", shortened if long; the user's words where possible>

## What changed
<from the crewmate's report, in outcomes; checked against the diff>

## How it was checked
`<the proving command>`: <its result when firstboat ran it, with the decisive lines>

## Not included
<skipped or still open, or "Nothing.">
```

Put nothing in it that you did not see yourself: a result the crewmate claimed and you did not rerun is left out or marked as the crewmate's claim.

## Step 8: After landing

One script decides and does this step, so that "landed" is what git shows and never an impression: `scripts/fc_land.py`. It reads `config.md` and the task's row, prints one JSON line per call, and writes neither file; the row and the History line stay yours.

1. Landed. After a local merge (step 4.3), your own merge (step 6.3), a `pr` event with `MERGED` or the user saying it is merged, first `python <skill>/scripts/fc_land.py refresh --repo "<repo root>"`: with a remote it fetches the base and fast-forwards the local base when the main checkout is on the base and clean. Exit 3 means something is in the way (`refused` says what: another branch checked out, changed files, a base that diverged); tell the user in one line and go on, the fetch is done. Then `python <skill>/scripts/fc_land.py check --repo "<repo root>" --slug <slug>`. Exit 0: landed, and `rule` says why (`ancestor`, `patch-each` for a rebase merge, `patch-squash` for a squash merge, `pr-merged` from `gh`). `fc_task.py state --slug <slug> --to landed --note "<who merged>, <rule>"`; its `pointers` list names a pointer still set (laptop.md step 6.8). Exit 1: not landed; read `why`. `"pr": "unknown"` means `gh` could not be asked, which is never a yes: leave the row and look again later. Exit 1 with `"no_commits": true`: the branch still points where it was created, so nothing of the task is on the base, whatever the base did since. Never set it to `landed`. Ask the crewmate where the work is; if it says the task needed no change, tell the user so in one line, and only on their word set the row to `dropped` with that note. `cleanup` refuses such a row ("nothing to land", exit 3): remove its worktree with `git -C "<repo root>" worktree remove <worktree>` (never `--force`) and its branch with `git -C "<repo root>" branch -d fc/<slug>`.
2. Clean up. **It runs by itself**: `fc_land.py check` (when it says landed) and `cleanup` end with a sweep of the whole repo, `scripts/fc_sweep.py`, and so do `fb_land.py land` and the board (`fb_task.py board`, [ahoy.md](ahoy.md) step 2). Its record is `sweep` in the JSON line, its `line` one sentence for the user: say it when something went or stays for a reason other than `not ours`. A sweep that failed says so in `sweep.error` and the landing stays done. What goes: a linked worktree this crew made (named in a task row of `crew.md`, an `fc/` worktree beside the repo, `fb_land.py`'s own left-over `fb-land-*` tree) that is clean, not locked, holds no ignored file except caches (`__pycache__`, `.ruff_cache`, `.pytest_cache`), belongs to no open task, is not the caller's current folder, and whose branch is landed by `check`'s rules (a detached one: its commit in the base). It goes with plain `git worktree remove`, never `--force`; its local branch with `-d` only when the branch is fully in the base (after a squash the branch stays, point 3). Remote branches are never touched by the sweep. Everything else stays and is named with its reason: unsaved files, commits not in the base, open task, locked, not ours, a program holds the folder (Windows: a program stands in it; the next sweep tries again, no program is stopped). `python <skill>/scripts/fc_sweep.py --repo "<repo root>" [--dry-run]` runs it by hand. The task just landed is still an open task while its row is `reported`, so its own worktree goes at the next sweep after `fc_task.py state --to landed`, or at once with the cleanup below.
   The cleanup of one task by hand, for the remote branch in `direct-PR` mode or right away: first free the folder: a launched crewmate still sitting in it is stopped as step 6.8 of laptop.md says (the row is already `landed`); a user-opened one needs nothing, because its session runs from its own folder and does not hold the worktree. Then `python <skill>/scripts/fc_land.py cleanup --repo "<repo root>" --slug <slug> --dry-run`, tell the user in one line what it will remove, and run it again without `--dry-run`. It checks landed again itself and does nothing if the answer is no. It removes the worktree, deletes the local branch with `-d`, and in `direct-PR` mode deletes the remote branch if it still exists and still points at the checked commit. Exit 3: it stopped and changed nothing more (in a secondmate's home: the outcome has not reached the parent channel, [secondmates.md](secondmates.md); changed or untracked files in the worktree, a worktree at a commit outside the task's branch, or git refused); say what `refused` holds and leave it. Exit 7: it changed nothing, because the row's Branch is one it never deletes: the base, the branch the main checkout is on, or a name outside the branch-prefix. The row is wrong: correct its Branch cell with the user, never delete that branch for the task. Never remove a worktree with `--force` without the user's word to discard that work.
3. Exit 6: everything is cleaned up except the local branch. After a squash merge git cannot see that the branch is merged, so `-d` refuses, and the script never uses `-D`. Tell the user the branch name and that it landed by the rule from point 1, and delete it with `git -C "<repo root>" branch -D fc/<slug>` only on their word. Until then it stays; it costs nothing.
4. A branch that is not landed is never deleted, local or remote, unless the user dropped the task and says so. The script has no switch for that; it is the user's own command. Until then the task's worktree stays. On that word: `git -C "<repo root>" worktree remove <worktree>`, then `git -C "<repo root>" branch -D <branch-prefix><slug>`, and for a branch that was pushed `git -C "<repo root>" push origin --delete <branch-prefix><slug>`.
5. Look at the Backlog items that waited on this one and dispatch those that are free now ([crew-busy.md](crew-busy.md)). A worktree made after this point starts from the refreshed base: if `refresh` was refused in point 1, say so in the brief of the next task that builds on the merged change (a `--step`), or clear what was in the way first.

## Step 9: A scout ends

1. The report file `.firstclaude/reports/<slug>.md` must exist. No file, no completion: ask the crewmate for it.
2. Read it. Tell the user what was found, as findings: what is the case, how sure, what it means for them. Not "the scout is done".
3. Every question in it that only the user can answer becomes a row with `fc_decisions.py add --task <slug>` ([ahoy.md](ahoy.md) step 5). These rows stay open until the user answers them; the scout being finished never closes them.
4. A recommended change is a proposal. It is built only on the user's word, or on yours when building it is plainly inside the order the user gave. Then promote the scout in place, so that the crewmate that found it builds it. This is for a scout in a terminal the user opened that `ListAgents` still shows and that holds no other open task:
   1. Make the worktree and the branch as laptop.md step 3.1 says. A scout that already has a worktree of its own keeps it: one task, one worktree.
   2. `python <skill>/scripts/fc_task.py state --repo "<repo root>" --slug <slug> --to sent --kind ship --worktree <abs worktree> --branch fc/<slug>`: Kind, Worktree, Branch, State and time in one write, and the History line "reported -> sent; promoted to ship". It refuses anything but a `reported` scout.
   3. `python <skill>/scripts/fc_brief.py append --repo "<repo root>" --slug <slug> --heading "Promoted to ship" --promote --worktree <abs worktree> --done-when "<condition>" --proof "<command>" --text "<the user's words for the build>" --text "1. <build step>" ...`: it changes the header lines Kind, Worktree and Branch, leaves the scout part as written, and appends the dated section with the user's words, the steps, the new Done when, and the Ship rule and commit rule of the template with the line that they replace the Scout rule above. It refuses a brief that is not a scout's. The report file stays as it is.
   4. Send the crewmate a message (laptop.md "A message to a crewmate"): the brief changed, read it again from the top, leave the note "started". Run `fc_pointer.py set` for it again and start the watcher (laptop.md steps 5.4 and 5.5). Step 5.2 applies as for any dispatch; if the user clears the terminal first, the report file still carries the finding.
   From here it is a ship task: laptop.md step 6, then steps 3 to 8 of this page, and it can become `landed`. The decision rows from point 3 stay open. Not tested with the watcher: the scout's report file is still there, so the watcher may wake once with `report` for it; a `report` with no new commit on the branch is not a report, restart the watcher.
   A launched scout is not promoted: its terminal was closed when it reached `reported` (laptop.md step 6.8). The same holds for a user-opened terminal that is gone or busy with another task. Then make a new ship task with its own slug and brief that names the report file, and dispatch it as any task (a fresh `spawn` for a launched crewmate); cut its branch from the scout's branch if that holds a useful reproduction.
5. A scout that is not promoted: the row is `reported` (step 6.4 of laptop.md) and stays so: that is a scout's end state, and it is never set to another one except `dropped`. `fc_task.py history --slug <slug> --line "report read, findings told to the user"`. A scout's worktree, if it has one, may be removed once its report exists: `git -C "<repo root>" worktree remove "<path>"`, never with `--force` (`fc_land.py` is for ship tasks and refuses a scout row).

## What reaches the user

Reaches the user: work ready for review with its full URL; a merge done under `yolo`; findings of a scout; a failed check or failed proof that the crewmate could not fix; a refused command (step 1.3); a needed login; anything that would discard work.

Does not reach the user: retries and fixes that worked, check runs still in progress, crewmate reports word for word, slugs and file paths they do not need in order to act.

Not verified on this machine: no pull request was opened, merged or pushed while this page was written. The flags were read from `--help`. Not observed: the output and exit code of `gh pr checks`, with and without `--watch`, when a pull request has no checks at all; and the value of `mergeStateStatus` when a required check never reported. Steps 5.5, 5.6 and 6.2 are written so that either answer stops the merge.
