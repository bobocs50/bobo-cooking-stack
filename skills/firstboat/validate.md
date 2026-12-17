# Validate: the repo's own checks on a clean copy, before landing

The first mate reads the diff and runs the brief's proving command inside the crewmate's worktree ([laptop.md](laptop.md) step 6.4). That worktree can hold files that were never committed, so a proof there can pass on something the branch does not contain. `scripts/fc_validate.py` runs the repo's checks on the committed branch tip alone, in a throwaway copy. It follows firstmate's rule that work is validated before a pull request is opened, in the smallest form: the commands the repo already has, no reviewer and no fix loop of its own.

Two optional rows in the Config table of `.firstclaude/config.md` ([laptop-landing.md](laptop-landing.md) step 2) switch it on:

```markdown
| validate | python -m pytest -q |
| validate | python tools/lint.py |
| ship-command | python tools/ship.py |
```

`validate` may appear several times; the rows run in file order. `ship-command` appears once (step 3 below). Ask the user for them at the first start (`fc_init.py --validate <command>` per row, `--ship-command <command>`) or later (`fc_config.py add validate <command>`, `set ship-command <command>`), and take them from the repo's `AGENTS.md` or `CLAUDE.md` where those name the checks. Never invent a command the repo does not have.

## Step 1: Run it

After your own proof passed and before the row is set to `reported`:

`python <skill>/scripts/fc_validate.py --repo "<repo root>" --slug <slug>`

1. It refuses before running anything when the task's worktree has changed or untracked files or is not at the branch tip (`dirty`), or when the branch has no commit over the base (`no commits`). Untracked Python byte code (`*.pyc` files, and `__pycache__/` folders that hold nothing else), such as running the proof in the worktree leaves behind, does not make a worktree dirty; any other file in a `__pycache__/` folder does, and the repo's `status.showUntrackedFiles` setting cannot hide one; the JSON line lists it under `ignored`. Any other untracked or changed file is still `dirty`.
2. It writes the committed files of the branch tip into a new temp folder (a temp index and `git checkout-index`: every committed file, also one the branch's own `.gitattributes` marks `export-ignore`; no `.git` folder, nothing untracked, nothing ignored) and runs each `validate` row there. It stops at the first row that does not exit 0. One command may run 15 minutes (`--timeout <seconds>`); past that it is stopped with everything it started.
3. The temp folder is removed afterwards; `--keep` leaves it and prints its path, to look at a failure.
4. It prints one JSON line: `verdict`, `why`, `tip` (the commit that was checked), `dirty_check`, and per command its words, exit code, seconds and last 20 lines of output. `dirty_check` is `clean`, or `skipped: ...` when the row names no worktree or its folder is gone: then nobody looked for uncommitted work, and your report to the user says so beside the verdict.

## Step 2: Read the verdict

| Exit | Verdict | What you do |
|---|---|---|
| 0 | `passed` | Go on to `reported` with `fc_task.py state --slug <slug> --to reported --sheet <path> --shows "<the visible change>"|--no-sheet --note "validated, <commit>"` ([laptop.md](laptop.md) step 6.4). The commit must be the one you note in [laptop-landing.md](laptop-landing.md) step 3.3 |
| 1 | `failed` | Not `reported`. Send the command and its output lines to the same crewmate; the row stays `working`. After the fix, prove and validate again |
| 3 | `dirty` or `no commits` | Not `reported`. Ask the crewmate to commit or remove what `files` lists, or to say why nothing is committed |
| 5 | `nothing to run` | No `validate` row exists. Say so in your report to the user in these words; never "validated", never "checks passed". Your own proof from step 6.4 is then all there is |
| 6 | `error` | A command could not start. That is a fault in `config.md`, not in the task: fix the row or ask the user, then run it again. A batch file (`.bat`, `.cmd`, also `npm` found as `npm.cmd`) runs through cmd.exe, so it is started only with plain words: letters, digits and `. _ - / \ : @ + ~`; any other character in its words is `needs a shell` |
| 2, 4 | an `error` line | Bad slug, a scout row, or a missing file or row; read the line |

A red validation is never waved through by you. Only the user can say that a failing check does not count, and their words go into the History line.

## Step 3: The repo's own push pipeline (`ship-command`)

Some repos land through their own script: it reviews, tests, pushes and sometimes opens the pull request. Then that script is the landing, and the laptop crew neither replaces it nor adds a second one beside it.

1. Set the row when [laptop-landing.md](laptop-landing.md) step 1 finds such a script, in the words the repo's rules use for it. The mode is `direct-PR`. If the rules forbid pushing by an agent, there is no `ship-command`: laptop-landing.md step 1.4 holds.
2. `fc_brief.py new` reads the row and gives every ship brief written after it ([laptop.md](laptop.md) step 4) a last step, "when the work is committed and the proving command passes, run `<ship-command>` from your worktree and put its last lines and its exit code into your report", and in its rules "push only through that command, never with a plain `git push`" in place of "do not push". If the pipeline needs a go that only the user can give, the crewmate asks you first and you ask the user.
3. The crewmate runs it, not you. You do not push the branch (laptop-landing.md step 5.2 is skipped), you do not run the pipeline a second time, and you add no `validate` row for a check the pipeline already runs.
4. Your check is its output: the exit code and the lines in the report, and that the remote branch is at the commit the report names (`git -C "<repo root>" ls-remote origin fc/<slug>`, which only reads). A pipeline that failed or was cut short means the task is not `reported`; the output goes back to the crewmate.
5. If the pipeline opened the pull request, write its URL into the PR cell and continue at laptop-landing.md step 5.5. If it only pushed, continue at step 5.3.
6. `fc_validate.py` never runs the `ship-command`, because it pushes. It prints it under `ship_command`, and with no `validate` row its verdict is `nothing to run`, which is correct here: the pipeline was the check.

## How a command line is read

A `validate` row is split into words the way a POSIX shell splits them (quotes group words, a backslash escapes the next character) and then started directly, without a shell. Nothing in it is interpreted: no pipe, no redirect, no `&&`, no `;`, no `$VARIABLE`, no `*.py`. A row that holds `|`, `&&`, `>` or the like as its own word is refused with `error` instead of being run with another meaning, and `fc_config.py` refuses ``& | < > ^ % ; ` $`` anywhere in a row before it writes it. One exception to "without a shell": Windows runs a batch file (`.bat`, `.cmd`, also `npm` found as `npm.cmd`) through cmd.exe, so one is started only with plain words (the exit 6 row above). A program named by a relative path (`tools/check.bat`) is the branch's file in the clean copy, never one in the folder you started the script from. Put anything that needs a shell into a script in the repo and name the script. Write Windows paths with forward slashes or in single quotes. The rows are read from `config.md` in the main checkout, which only you and the user write, so a branch cannot change which commands run.

## Limits

- The copy holds committed files only. Dependencies that live in ignored folders (`node_modules`, a virtual environment) are not there: a `validate` command must work from a fresh checkout or install what it needs.
- The commands run with your session's environment and rights. It is a clean folder, not a sandbox.
- It is firstmate's validation in name only: no review of the change against the ask, no automatic fix round, no documentation step. It runs what the repo has and reports honestly.
- Tested with `scripts/test_fc_validate.py` on made-up repositories. Not yet run on a real task of a real crew, and the `ship-command` rule is instruction text that no script enforces.
