# Landing

How a finished ship task reaches the base branch, and how a scout ends. It follows firstmate's project modes. This page replaces step 7 of SKILL.md once a mode is chosen.

Files this page adds to `.firstclaude/`: `config.md`. It also needs one more column, `PR`, at the end of the tasks table in `crew.md` (the full pull request URL, empty until one exists).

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
4. Write `.firstclaude/config.md`:

```markdown
# Config

| Key | Value |
|---|---|
| mode | local-only or direct-PR |
| yolo | off or on |
| branch-prefix | fc/ |
| base | <base branch> |
| merge-method | squash, merge or rebase |
```

5. `base`: with a remote, `gh repo view --json defaultBranchRef --jq .defaultBranchRef.name`; without one, `git branch --show-current` in the main checkout. `merge-method` is `squash` unless the user or the repo's rules say otherwise.
6. `branch-prefix` is `fc/` unless the user names another. Branches are `<branch-prefix><slug>`; read `fc/<slug>` in SKILL.md and below that way. Changing the prefix affects new tasks only.
7. A plain instruction from the user for one task ("open a pull request for this one", "do not push this") wins for that task and does not change the file. `yolo` changes only when the user says so; never switch it on yourself.

Firstmate's `no-mistakes` mode is not included. It runs a separate tool that reviews, tests and publishes a change before the pull request. In its place firstclaude has two things: the first mate runs the brief's proving command itself and reads the diff, and the repo's own CI runs on the pull request. If the user wants more than that, the answer is a stricter proving command or more CI, not a hand-made review round.

## Step 3: Before any landing

A task may land only when all of this holds:
1. Its row is `reported`: you read the diff and ran the proving command yourself, and it passed (step 6.4 of SKILL.md).
2. `git -C <worktree> status --short` prints nothing. Uncommitted changes are not landed work; send them back to the crewmate.
3. Note the commit you proved: `git -C <worktree> rev-parse HEAD`. If the branch moves afterwards, prove it again.

## Step 4: local-only

1. Report to the user: what now works, how it was checked, what is open, the branch name. Ask whether to merge. No word, no merge. Nothing is pushed in this mode.
   With `yolo: on`, do not ask: merge yourself when your own proof passed on the commit from step 3.3 and the change stays inside what the brief asked for. Step 6.4 still applies. Tell the user afterwards in one line.
2. On the user's word, or under `yolo: on` as above, in the main checkout: `git status --short` must print nothing and `git branch --show-current` must print the base branch. If not, stop and say what is in the way.
3. `git merge --ff-only fc/<slug>`.
4. If git refuses because the base moved: do not merge another way. Have the crewmate run `git rebase <base>` in its worktree, run the proving command again, then repeat from 2.

## Step 5: direct-PR

1. Check once per session: `gh auth status`. Not logged in: tell the user; logging in is theirs to do.
2. Push the branch (or the repo's own way, step 1): `git -C <worktree> push -u origin fc/<slug>`.
3. Write the body to `.firstclaude/reports/<slug>-pr.md` (step 7), then:
   `gh pr create --base <base> --head fc/<slug> --title "<title>" --body-file .firstclaude/reports/<slug>-pr.md`
4. The command prints the pull request URL. Write it into the task's `PR` cell.
5. Read the checks: `gh pr checks <url>`. Exit 0: all passed. Exit 8: still running. Anything else: a check failed or none exist; read the output.
6. While checks run, start `gh pr checks <url> --watch --fail-fast` as a background command and end the turn. It wakes you when it exits.
7. Tell the user: the full `https://` URL, the outcome in one or two sentences, the risk in one word (`low`, `medium` or `high`, your own reading of the diff), and the check state (`passed`, `running`, `failed: <name>` or `no checks`).
8. A failed check: read it, send the failing output to the same crewmate, and after its fix prove again and push the same branch. The pull request updates itself. Do not open a second one.
9. With `yolo` off, stop here. The user merges, or tells you to (step 6.3).
10. Never change the title or body of a pull request a person wrote, and never open a draft unless asked.

## Step 6: Merging a pull request

1. Without `yolo: on` in `config.md` and without the user's word for this pull request: never.
2. With `yolo: on`, merge only when all of this holds: `gh pr checks <url>` exits 0; your own proof passed on the commit from step 3.3; the change stays inside what the brief asked for. "No checks" is not green: ask the user.
3. `gh pr merge <url> --<merge-method> --match-head-commit <sha from step 3.3>`. Never `--admin`. Never merge a pull request with a failed or unreported check, in any mode, unless the user names that check and says to merge anyway.
4. A change that deletes data, cannot be undone or touches secrets or access goes to the user even with `yolo` on.
5. After your own merge, tell the user in one line with the full URL.

## Step 7: Title and body

Title: one sentence saying what changes for the reader, taken from the brief's "The ask". No slug, no prefix.

```markdown
## What was asked
<the brief's "The ask", shortened if long; the user's words where possible>

## What changed
<from the crewmate's report, in outcomes; checked against the diff>

## How it was checked
`<the proving command>`: <its result when the first mate ran it, with the decisive lines>

## Not included
<skipped or still open, or "Nothing.">
```

Put nothing in it that you did not see yourself: a result the crewmate claimed and you did not rerun is left out or marked as the crewmate's claim.

## Step 8: After landing

1. Landed means: the local merge in step 4.3 succeeded, or `gh pr view <url> --json state` shows `MERGED` (this is also how you learn of a merge the user did). Set the row to `landed`.
2. Worktrees: run `git worktree list`, tell the user which ones you will remove, then `git worktree remove <path>` for each. If git refuses because of changes or untracked files, stop and look at them. Never `--force` without the user's word to discard that work.
3. Local branch, after its worktree is gone. `local-only`: `git branch -d fc/<slug>`; a refusal means it is not merged, so stop. Merged pull request: check that `git rev-parse fc/<slug>` equals `gh pr view <url> --json headRefOid --jq .headRefOid`; then `git branch -D fc/<slug>` is allowed, because after a squash `-d` cannot see the merge. If they differ, keep the branch and tell the user.
4. Remote branch of a merged pull request: `git push origin --delete fc/<slug>`, subject to step 1. A branch that is not merged is never deleted, local or remote, unless the user dropped the task and says so.
5. Look at the tasks that waited on this one and dispatch those that are free now.

## Step 9: A scout ends

1. The report file `.firstclaude/reports/<slug>.md` must exist. No file, no completion: ask the crewmate for it.
2. Read it. Tell the user what was found, as findings: what is the case, how sure, what it means for them. Not "the scout is done".
3. Every question in it that only the user can answer becomes a row in `decisions.md` (see ahoy.md).
4. A recommended change is a proposal. It becomes a ship task only on the user's word. Then make a new ship task with its own brief, and let it start from the scout's worktree if that holds a useful reproduction.
5. Set the row to `landed`. A scout's worktree may be removed once its report exists (step 8.2 applies).

## What reaches the user

Reaches the user: work ready for review with its full URL; a merge done under `yolo`; findings of a scout; a failed check or failed proof that the crewmate could not fix; a refused command (step 1.3); a needed login; anything that would discard work.

Does not reach the user: retries and fixes that worked, check runs still in progress, crewmate reports word for word, slugs and file paths they do not need in order to act.

Not verified on this machine: no pull request was opened, merged or pushed while this page was written. The flags were read from `--help`; the exit code of `gh pr checks` when a pull request has no checks at all was not observed.
