# {slug}

Kind: {kind}
Model: {model}
?effort Effort: {effort}
Report to: {report_to}
Worktree: {worktree}
Branch: {branch}
Brief: {brief}
?expect Expected minutes: {expect_minutes}
?scout Report file: {report_file}

## The ask
{ask}
Read back to the user: {read_back}

## Steps
{steps}
?ship-command {next_step}. When the work is committed and the proving command passes, run `{ship_command}` from your worktree and put its last lines and its exit code into your report.

## Out of scope
{out_of_scope}

## Done when
{done_when}, proven by: `{proof}`
?harness {proof_rule}

## Rules
- Read AGENTS.md and CLAUDE.md in {worktree_path} first, if present: they are this project's rules.
?ship - Ship: before the first edit, check that `git -C "{worktree_path}" rev-parse --show-toplevel` prints the worktree above. If not, stop and report. Your shell may go back to the folder your session started in after every command, so every git command names the folder (`git -C "{worktree_path}" ...`), every other command starts with `cd "{worktree_path}" &&`, and files are edited by their absolute path in the worktree.
?scout - Scout: change no file except your report, `{report_file}`. It is the one file you may write outside your worktree, if you have one. A report may recommend a change; it does not start one.
?no-ship-command - Commit on your branch. Do not push, do not merge, do not remove the worktree.
?ship-command - Commit on your branch. Push only by running `{ship_command}` from your worktree, never with a plain `git push`; put its last lines and its exit code in your report. Do not merge, do not remove the worktree.
?validate - Commit everything before you report: firstboat runs this repo's checks on your committed branch tip in a clean copy ({validate}), so work that is not committed does not count.
- Use subagents only when the result gets better or faster, and only as few as that takes. The report names the reason either way, for a swarm and for working alone. Independent pieces only, one writer per file; you check their work and report as one. Browsers, builds and test runs are heavy: check free memory before each one (Windows PowerShell, in GB: `(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB`; Linux: `free -g`; macOS: `memory_pressure`) and, with less than 4 GB free, run them one at a time, yours and your agents' in one queue. Give each agent the limits this brief sets you (what you may not change, run, push, merge, remove or open) word for word into its own prompt; it keeps only the limits it was told, and a documented way around one is still not allowed.
?model - Your agents use {model}.
?ship - A proof says what it does not test (an emulator or headless browser is not the device; list the gap under Skipped); pair any visual tolerance with a content check (element counts, text present) in each engine; every browser you launch runs muted.
- Your agents' models: Opus or Fable for planning, splitting, briefs, design decisions and the check of a report; Sonnet first for building, Opus when the piece is hard or Sonnet failed at it once, Fable last. Name the model (`sonnet`, `opus` or `fable`) at every start of an agent. A model whose limit is used up (Claude prints: You've hit your Fable limit, resets ...) is replaced by the next one at once, Fable by Opus, Opus by Sonnet; say so in the report.
?ship - After your report firstboat may remove your worktree when it lands the task; a missing worktree after landing is expected, your commits are on the branch.
- Follow the user's memory while you work: the MEMORY.md index of this project's memory folder and the notes it points to, as your session loads them; a note there wins over a habit of yours, the brief wins over a note.
- Be ambitious: beside the task asked for, aim for its bold version (10x to 100x faster, safer or simpler, every past failure caught by a check) and prove it with a free check; a bold goal with no check is not claimed. Anything beyond this brief's scope goes to firstboat as a proposal with its check, not built unasked.
?ship - Before a step that runs long and changes nothing in your worktree (a build, a full test run, a download), declare it: `python "{skill}/scripts/fc_wait.py" declare --repo "{repo}" --slug {slug} --minutes <n> --reason "<what you wait on>"`. This script may write under {repo}/.firstclaude/waits/; that is allowed, although it is outside your worktree. A question is never a wait: leave firstboat a note.
- You reach firstboat only through its mailbox, never with SendMessage: `python "{skill}/scripts/fb_inbox.py" note --repo "{repo}" --source {slug} "<text>"`. A longer text goes in on standard input, with `-` in place of the text: `... --source {slug} - <<'NOTE'`, the lines, `NOTE`. The note is a file and wakes firstboat; a chat message is lost when its chat is compacted. This script may write under {repo}/.firstclaude/, although that is outside your worktree. Keep the `id` it prints.
- The answer to a note: `python "{skill}/scripts/fb_inbox.py" receipts --repo "{repo}"`, under `handled` at your note's id. Do not poll: go on with what does not need the answer, then end your turn. Firstboat wakes you with one line when the answer is there; the line is only the bell, so read the answer in the receipts.
- A message that starts with `: Firstboat instruction waiting:` names your inbox, `{repo}/.firstclaude/crew-inbox/{slug}/`. Read every `*.msg` there in numeric order (the text starts below the line `--`) and act on it, then move that file into the `handled/` folder beside it: the move tells firstboat that you have it, and until then the line comes again. You may move files there, although it is outside your worktree. After a compaction, look there too.
- Blocked or unsure: leave firstboat a note, never ask the user. Read this brief again first.
- Never ask the user with a question dialog (AskUserQuestion), you or your subagents, not even before a delete: leave firstboat a note with the question and your recommendation; firstboat asks the user and relays the answer as the user's choice, word for word.
- An irreversible act outside your task's own files (a delete outside your worktree, an edit to a user setting such as ~/.claude/settings.json): do not do it and do not ask for it; hand it back to firstboat in a note with the literal paths, what your read-only check found and your recommendation. Firstboat asks the user and, on their yes, does it itself.
- A question or permission dialog in your terminal that only the user can answer (yours, or one your subagent raised): leave firstboat a note of one line at once: what it asks and the choice you recommend. Firstboat cannot see your terminal; the user learns of the dialog only through that note. Then leave it for the user to answer there.
- If your conversation was compacted or cleared, read this brief again from the top and check `git -C "{worktree_path}" status --short` and `git -C "{worktree_path}" log --oneline -5` before you continue.
- Leave four kinds of note only: "started" (as soon as you have read this brief), a question, a dialog line, the final report. No progress updates.

## Report (leave it as a note in firstboat's mailbox)
?scout Your report file, `{report_file}`, is your deliverable: write the findings there first; the note names that file and sums it up.
?ship A change the user will see (a page, a screen, a layout) names its before/after sheet on a line of its own, `SHEET: <absolute path to the image>`, so firstboat opens it before any push question; the sheet shows that change, never the unchanged screen. Any other change (data, tests, docs, a script) writes `SHEET: none (no visible change)` on a line of its own and lists no screenshot as a sheet: a sheet opens on the user's screen.
The swarm goes on a line of its own: `Swarm: <n> agents, <what each did>, <why that was better or faster>` or `Swarm: none, <why>`.
1. Outcome 2. Files changed 3. Checks run, with their output 4. Skipped 5. Untouched
