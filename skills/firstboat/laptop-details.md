# The laptop crew in detail

The short page is the [README](README.md). Here is what it leaves out: a longer day with it, what needs you, the limits in full, the install script, how it is built, and the page list. The rules firstboat follows are in [laptop.md](laptop.md).

## How it relates to firstmate

It is [firstmate](https://github.com/kunchenguid/firstmate) without tmux: it reaches the other terminals with Claude Code's own `ListAgents` and `SendMessage`, so it also runs on Windows. Firstboat never does a task itself; the work happens in the crew's terminals.

## A day with it

- **You type** `/firstboat on the laptop: fix the flaky date test and find where we parse time zones`. Firstboat writes one brief per task, cuts a worktree and branch for the fix, sends each brief to a free terminal and starts a background watcher.
- **Then nothing.** It waits. The watcher wakes it on a report, a stall, a terminal gone, or a pull request merged, closed, or turned red or conflicting.
- **A crewmate reports.** Firstboat reads the diff and runs the brief's proving command itself; with check commands in `config.md` it also runs them on a clean copy of the commit.
- **`/ahoy`** gives a board of what needs you, what runs and what waits; later a recap since your last message, then open decisions one by one.
- **"Merge it"** lands the branch your way: a local merge, or a pushed branch with a pull request. Nothing merges without your word or `yolo`.
- **`/afk`** keeps the crew working and holds every question until you are back. For rented boats it also takes a cap: how many run at once, or dollars for the time you are gone.

Work no terminal has yet waits in a backlog and goes out as soon as a crewmate is free. A full terminal is left to Claude Code's own compaction; you are never asked to type `/clear`. Other commands: `/bearings` (a fresh board), `/quiet`, `/stow` (save what is only in the chat before a reset).

## What needs you

- **Choosing the crew.** Your open terminals are the crew. It opens terminals itself only if you have none open, ask for more hands, or allowed it with a cap (`Launch up to <N>`, default 0).
- **Permission prompts.** A crewmate's prompts are clicked in that terminal's tab. The trust question for a new worktree folder does not appear in a terminal that firstboat opens, because the folder is registered as trusted first ([launch.md](launch.md)); in one you open in a worktree yourself, you answer it. Firstboat cannot, and never answers one. A crewmate at a dialog leaves firstboat a note of one line with what it asks and its recommendation, and firstboat tells you at once which terminal waits on you.
- **Pushes a repo guards.** If your repo pushes only through its own pipeline, or only you may run it, firstboat hands you the command ([laptop-landing.md](laptop-landing.md), [validate.md](validate.md)).
- **The hooks.** It offers them once; you switch them on in `~/.claude/settings.json`: a start-up digest for firstboat, a reminder after a crewmate's compaction ([compaction.md](compaction.md)), a dialog hook that tells the watcher when a crewmate waits on you ([laptop-watch.md](laptop-watch.md)). The install adds one itself: a guard that holds a turn ending with an open task and no watcher ([launch.md](launch.md); `--no-guard` leaves it out).
- **Decisions.** Anything only you can decide is written to `.firstclaude/decisions.md` before it is asked.

## Limits

- **Less than firstmate.** [PARITY.md](PARITY.md) compares row by row: of 132 rows, 23 match as before, 28 were built in this round, 22 are partly there, 46 are not built yet, 7 cannot be built with these tools and 6 do not apply.
- **Seen in a real session so far:** the watcher guard staying silent for a crewmate, and one terminal opened by firstboat. **Not seen yet:** a real compaction bringing a crewmate back, the digest printing for a firstboat session, a pull request landed by it, and `fc_install.py` run against a real config folder.
- **One machine.** The crew is the Claude Code sessions on this machine. A message to a busy crewmate waits until its turn ends.
- **No shared context.** A crewmate knows only its brief and the repo.
- **Crewmates never message firstboat.** They leave notes in its mailbox, which survive a compaction and wake it. Firstboat uses `SendMessage` only to hand over a brief and to say that an answer is there.
- **Needs `ListAgents` and `SendMessage`.** Without them it says so and stops. Watching pull requests needs `gh`.

## Install from a checkout

From a checkout, install or update to one commit with `python skills/firstboat/scripts/fc_install.py install --from <checkout> [--commit <rev>]`. It copies over `<config dir>/skills`, deletes nothing, and writes a `VERSION` file; `fc_install.py version` says which commit a copy came from. A file you changed on purpose in the installed copy stays yours: pass `--keep <skill>/<path>` once. It goes into that skill's `KEEP` file, and every later install leaves it alone and lists it under `kept`.

## Under the hood

Everything lives in `.firstclaude/` in the repo, hidden from git through `.git/info/exclude`, so a restarted firstboat picks up where it stopped. Small Python scripts in `scripts/` (standard library only, each with an offline test) do the writing and the watching: `fc_brief.py` for the briefs (one template), `fc_task.py` for tasks and history, `fc_crew.py` for the crew, `fc_decisions.py` for your decisions, `fc_pointer.py` for the note a compacted crewmate reads, `fc_watch.py` for the watcher, `fc_validate.py` and `fc_land.py` for checking and landing, `fc_launch.py` for terminals it opens, `fc_init.py` and `fc_config.py` for setup. A crewmate about to run a long build declares the wait with `fc_wait.py`, so the watcher does not call it stalled.

One firstboat session can work for several of your projects: started in a folder of its own, it keeps a list of your checkouts, picks a project only when your words name it, asks when they name two or none, confirms a name that could be an everyday word, and shows one board over all of them ([projects.md](projects.md)).

## Read more

[laptop.md](laptop.md) holds the rules. The pages: [laptop-landing.md](laptop-landing.md) (landing modes), [laptop-watch.md](laptop-watch.md) (the watcher), [launch.md](launch.md) (opening terminals), [validate.md](validate.md), [ahoy.md](ahoy.md), [crew-busy.md](crew-busy.md), [compaction.md](compaction.md), [projects.md](projects.md), [memory.md](memory.md), [laptop-talk.md](laptop-talk.md).
