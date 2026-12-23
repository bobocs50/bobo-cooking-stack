# Compaction: when a session fills up

A crew session fills up over a task and Claude Code compacts it, sometimes mid-task. After that the crewmate may no longer remember its brief. The laptop crew meets this in five ways.

1. **The brief's rule.** Every brief says: if your conversation was compacted or cleared, read this brief again from the top and check `git -C "<worktree>" status --short` and `git -C "<worktree>" log --oneline -5` before you continue ([laptop.md](laptop.md) step 4). A crewmate that is confused after a compaction is pointed back to its brief, not re-explained in chat (step 6.5).
2. **The after-compaction hook.** A sentence can be forgotten with the rest, so a hook repeats it. Right after a compaction, `scripts/fc_after_compact.py` tells the fresh session who it is, which task it holds, which brief to read again and where to check git. Details below.
3. **No /clear asks.** The user's open terminals are the crew and are reused task after task. They fill, Claude Code compacts them by itself, and points 1 and 2 bring the crewmate back to its task. Firstboat never asks the user to type /clear there and never holds a task for a full terminal; the fill only decides which of two free crewmates gets the next task, the emptier first (step 5.2). A terminal firstboat opened takes one task and is closed after it (step 6.8). See "The fill" below.
4. **/stow for firstboat.** Before the user clears or compacts firstboat's own session, [/stow](../stow/SKILL.md) writes what lives only in the chat into `.firstclaude/`; step 8 reads it back.
5. **A message cannot clear a terminal.** A "/clear" sent with `SendMessage` arrives as plain text, which is one more reason firstboat never asks for one.

## The pointer file

The hook runs in the crewmate's terminal, which may sit in another folder than the repo that holds `.firstclaude/`. So each crewmate with an open task has a pointer in the user's home folder, written by a script, never by hand:

`~/.claude/firstclaude/crew/<name stem>.json`

```json
{"name": "<crewmate>", "repo": "<absolute repo root>", "slug": "<slug>", "brief": "<absolute brief path>",
 "worktree": "<absolute worktree>", "first_mate": "<firstboat's name>", "time": "YYYY-MM-DD HH:MM"}
```

- Written at dispatch (step 5.4): for a user-opened crewmate by `python <skill>/scripts/fc_pointer.py set --name <crewmate> --repo "<repo root>" --slug <slug> --worktree <abs worktree>`, which reads `first_mate` from `crew.md` and defaults the brief to `<repo>/.firstclaude/briefs/<slug>.md`; for a launched one by `fc_launch.py spawn`, named after its `--name` (`fc-<slug>` unless another was given). Both refuse a second open task for the same crewmate (`set` exit 7, `spawn` exit 8). `fc_pointer.py show --name <crewmate>` prints it.
- On a hand-over, `set` the new crewmate's pointer and `clear` the old one.
- A ship at `reported` no longer holds its crewmate: its pointer may stay until the next task's `set` replaces it, and a fix sent back `set`s it again ([laptop-landing.md](laptop-landing.md) step 5.8).
- Cleared when the task ends: `landed`, `dropped` or `taken back`, a scout at `reported` (step 6.8), with `fc_pointer.py clear --name <crewmate> --slug <slug> --repo "<repo root>"` (with `--slug` it leaves a pointer that already names the next task; a pointer it cannot read is refused with exit 5, because it may name another task: look at it, then clear it with `--force`), or `fc_launch.py stop ... --clear-pointer` for a launched one. A stop before a relaunch keeps it. In `direct-PR` a launched crewmate is stopped with `--clear-pointer` once its pull request is open and checked, and the fresh spawn that takes a fix writes it again ([laptop-landing.md](laptop-landing.md) step 5.7, 5.8).
- Any name ListAgents shows works, up to 200 characters, but never `|` or a line break; a plain name is its own file stem, any other is made safe and hashed.
- The pointer names the repo of the task, so a crewmate whose terminal sits in another project gets the brief of the project its task is in. The pointer and session files are read from `CLAUDE_CONFIG_DIR` when it is set, else `~/.claude`.

## What the hook does

Claude Code runs it at `SessionStart` with the matcher `compact`. It reads the hook's JSON on stdin and finds the session's name in this order, the first with a pointer file winning: the name recorded in `~/.claude/sessions/*.json` (the file whose `sessionId` is the input's `session_id`, field `name`), then the input's `session_name`, then its `session_title`, the order the status line and the guard use. That folder is not documented by Claude Code and may change; of it only those two fields are read. It then checks that the brief exists and that the task's row in `<repo>/.firstclaude/crew.md` is `sent` or `working` and still names this session in its Crewmate cell, and prints four lines. Firstboat it names is read from the `First mate:` line of `crew.md` at that moment, not from the pointer, so a restarted firstboat under a new name is the one named (its `first_mate` field is kept current too, [laptop.md](laptop.md) step 8.2). Claude Code adds a SessionStart hook's plain stdout to the session's context.

No pointer, no matching session, a closed task, a row that names another crewmate, a missing brief, damaged JSON or any error: it prints nothing and exits 0. It never blocks a session. Tests: `python scripts/test_fc_after_compact.py`, offline, in a temporary home.

## The fill

glendonize's status line ([statusline.py](../glendonize/templates/statusline/statusline.py)) gets the session's `context_window.used_percentage` from Claude Code on each refresh. Claude Code's status line reference (code.claude.com/docs/en/statusline) counts that percentage toward the auto-compact window, not the model's whole context, so 100% is where the session compacts; the line shows it as `ctx 73% · 219k of ~300k`, the tokens and the compaction point derived from them (`~`). After printing the line it writes `~/.claude/firstclaude/fill/<name>.json` (`CLAUDE_CONFIG_DIR` if set): name, session_id, used_percentage, time; not again while the value and the minute are unchanged. `python scripts/fc_fill.py --name <crewmate>` prints `<name> <percent>% <age> min`, or exits 3 with a reason when there is no record or it is older than `--max-age` (default 30 minutes); with no `--name` it prints a table for the Crew table of `crew.md`; `--all` (or a run outside a repo) prints the one crew of all projects with fill, age, and the project and task each crewmate holds (`-` free, `?` pointer not checked). Firstboat uses the fill for one thing: of two free crewmates the emptier gets the next task; the start-up digest shows those at or above `fresh-at` and `fresh-hard`. Limits: it works only where that status line is installed, and the number is from the last refresh, so an idle terminal's number ages and is then not used. Measured on the owner's machine on 2026-12-08: `autoCompactWindow` 300000 was set, but the model's own saved entry (`auto`) won, and the compaction point read from a crewmate's status line input was about 400k tokens on a 1M model. The setting alone does not say where a session compacts; the `~` number in the status line does. Tests: `scripts/test_fc_fill.py` and `test_statusline.py`.

## Install

User level, in `~/.claude/settings.json`, so every terminal of the user has it. Ask once (step 1.8). Add the entry beside any existing `SessionStart` entries; never replace one. If the file cannot be merged safely, show the user these lines instead:

```json
{"hooks": {"SessionStart": [
  {"matcher": "compact",
   "hooks": [{"type": "command", "command": "python \"<firstboat folder>/scripts/fc_after_compact.py\""}]},
  {"hooks": [{"type": "command", "command": "python \"<firstboat folder>/scripts/fc_digest.py\""}]}
]}}
```

Where `python --version` fails and `python3 --version` works (plain Ubuntu or Debian, macOS), write `python3` in place of `python` in these lines, or the hooks fail without a word.

The second entry is the start-up digest for firstboat ([ahoy.md](ahoy.md) step 1). Its second line tells firstboat to read `laptop.md` again, whole, after a compaction, because Claude Code then keeps only the first part of a long skill. It has no matcher, so it runs at every session start (startup, resume, clear, compact). The two never print for the same session: the after-compaction hook speaks only to a crewmate with an open pointer, the digest only to firstboat named in `crew.md` (a session in the repo that is neither gets one line on how to take over). Ask about both together in step 1.8; the user switches them on.

The install itself adds a third hook, for the watcher: at the end of each of firstboat's turns `scripts/fc_autoarm.py` starts the watcher and wakes the session with its event (two `Stop` entries with `asyncRewake`, `boats` and `crew`), and `scripts/fc_host_mirror.py` copies the dialog for the supervision host ([supervision.md](supervision.md)). On a Claude Code older than 2.1.287 it adds the plain `scripts/fc_watch_guard.py`, which only asks for the watcher. The install prints which one under `watch_hook`; `--no-guard` adds neither. The lines to write by hand: [launch.md](launch.md) "The watcher hook". A compaction changes nothing for it: the session keeps its id, and the watcher runs on.

The hooks run the installed copy of the skill. Install or update it with `python skills/firstboat/scripts/fc_install.py install --from <checkout> [--commit <rev>]`: it copies the skills of that commit over `<config dir>/skills` and deletes nothing (files the commit no longer holds are counted as `left`), and writes `VERSION` into each skill folder. `fc_install.py version` prints which commit a copy came from, and the digest names it in its first line. A file you changed on purpose in the installed copy stays yours: pass `--keep <skill>/<path>` once. It goes into that skill's `KEEP` file, and every later install leaves it alone and lists it under `kept`. A session forked from firstboat's gets the digest with a line saying it is a fork; only one of the two may go on as firstboat. Any other forked session gets nothing.

Hooks written before 2.0.0 name the old firstclaude folder. They still work, and `fc_install.py install` rewrites them to the firstboat folder, after a backup.

Without the hook the skill still works; only the brief's sentence then protects a compacted crewmate. Not verified on this machine: a real compaction firing the hook. The tests feed the hook's input by hand.
