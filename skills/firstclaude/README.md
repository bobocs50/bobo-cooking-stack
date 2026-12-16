<div align="center">

<img src="../../assets/readme/page-firstclaude.svg" width="100%" alt="firstclaude. One session, a whole crew.">

You talk to one Claude Code session, the first mate. It splits your request into tasks, hands each one to another Claude Code terminal on your machine, checks what comes back and tells you the outcome.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/firstclaude-flow.svg" width="100%" alt="You give one request. The first mate splits it and writes briefs. Three crewmates in their own Claude Code terminals take them: two ship in their own worktree, one scouts read only. They report back and the first mate runs the proof. You get the outcome, and the merge is yours. The crew is Claude Code terminals you have open or it opens, no tmux."></p>

It is [firstmate](https://github.com/kunchenguid/firstmate) without tmux: it reaches the other terminals with Claude Code's own `ListAgents` and `SendMessage`, so it also runs on Windows. Opus or Fable plan and check, Sonnet builds first (then Opus, then Fable), and every brief names the model. The first mate never does a task itself; the work happens in the crew's terminals.

## Start in three steps

1. Open the terminals you want as crew and start `claude` in each.
2. In one more terminal, inside your repo, type `/firstclaude <what the crew should do>`.
3. Pick your terminals from the list it shows and answer its first-start questions (how work lands, whether to switch on its hooks). Type `/ahoy` whenever you want to know where things stand.

## Commands

| Command | What it does |
|---|---|
| `/firstclaude <what the crew should do>` | Makes this session the first mate: it splits the order and hands the tasks to your other terminals |
| `/ahoy` | The board of what needs you, what runs and what waits; later a recap and the open decisions one by one |
| `/bearings` | A fresh status board from disk and git, on demand |
| `/afk` | Away mode: the crew keeps working, decisions are held until you are back |
| `/quiet` | Fewer routine updates; `/quiet off` ends it |
| `/stow` | Saves what exists only in the chat, before a reset or the end of a session |

## A day with it

- **You type** `/firstclaude fix the flaky date test and find where we parse time zones`. The first mate writes one brief per task, cuts a worktree and branch for the fix, sends each brief to a free terminal and starts a background watcher.
- **Then nothing.** It waits. The watcher wakes it on a report, a stall, a terminal gone, or a pull request merged, closed, or turned red or conflicting.
- **A crewmate reports.** The first mate reads the diff and runs the brief's proving command itself; with check commands in `config.md` it also runs them on a clean copy of the commit.
- **`/ahoy`** gives a board of what needs you, what runs and what waits; later a recap since your last message, then open decisions one by one.
- **"Merge it"** lands the branch your way: a local merge, or a pushed branch with a pull request. Nothing merges without your word or `yolo`.
- **`/afk`** keeps the crew working and holds every question until you are back.

Work no terminal has yet waits in a backlog and goes out as soon as a crewmate is free. A full terminal is left to Claude Code's own compaction; you are never asked to type `/clear`. Other commands: `/bearings` (a fresh board), `/quiet`, `/stow` (save what is only in the chat before a reset).

## What needs you

- **Choosing the crew.** Your open terminals are the crew. It opens terminals itself only if you have none open, ask for more hands, or allowed it with a cap (`Launch up to <N>`, default 0).
- **Permission prompts.** A crewmate's prompts, and the trust question for a new worktree folder, are clicked in that terminal's tab. The first mate cannot, and never answers one. A crewmate at a dialog sends the first mate one line with what it asks and its recommendation, and the first mate tells you at once which terminal waits on you.
- **Pushes a repo guards.** If your repo pushes only through its own pipeline, or only you may run it, the first mate hands you the command ([landing.md](landing.md), [validate.md](validate.md)).
- **The hooks.** It offers them once; you switch them on in `~/.claude/settings.json`: a start-up digest for the first mate, a reminder after a crewmate's compaction ([compaction.md](compaction.md)), a dialog hook that tells the watcher when a crewmate waits on you ([watch.md](watch.md)). The install adds one itself: a guard that holds a turn ending with an open task and no watcher ([launch.md](launch.md); `--no-guard` leaves it out).
- **Decisions.** Anything only you can decide is written to `.firstclaude/decisions.md` before it is asked.

## Limits

- **Less than firstmate.** [PARITY.md](PARITY.md) compares row by row: of 132 rows, 23 match as before, 28 were built in this round, 22 are partly there, 46 are not built yet, 7 cannot be built with these tools and 6 do not apply.
- **Seen in a real session so far:** the watcher guard staying silent for a crewmate, and one terminal opened by the first mate. **Not seen yet:** a real compaction bringing a crewmate back, the digest printing for a first mate, a pull request landed by it, and `fc_install.py` run against a real config folder.
- **One machine.** The crew is the Claude Code sessions on this machine. A message to a busy crewmate waits until its turn ends.
- **No shared context.** A crewmate knows only its brief and the repo.
- **Needs `ListAgents` and `SendMessage`.** Without them it says so and stops. Watching pull requests needs `gh`.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill firstclaude
```

The commands (`ahoy`, `afk`, `bearings`, `quiet`, `stow`) are separate skills: add each the same way, or install the plugin ([root README](../../README.md#install)).

From a checkout, install or update to one commit with `python skills/firstclaude/scripts/fc_install.py install --from <checkout> [--commit <rev>]`. It copies over `<config dir>/skills`, deletes nothing, and writes a `VERSION` file; `fc_install.py version` says which commit a copy came from. A file you changed on purpose in the installed copy stays yours: pass `--keep <skill>/<path>` once. It goes into that skill's `KEEP` file, and every later install leaves it alone and lists it under `kept`.

<details>
<summary>Under the hood, several projects, and the other pages</summary>

### Under the hood

Everything lives in `.firstclaude/` in the repo, hidden from git through `.git/info/exclude`, so a restarted first mate picks up where it stopped. Small Python scripts in `scripts/` (standard library only, each with an offline test) do the writing and the watching: `fc_brief.py` for the briefs (one template), `fc_task.py` for tasks and history, `fc_crew.py` for the crew, `fc_decisions.py` for your decisions, `fc_pointer.py` for the note a compacted crewmate reads, `fc_watch.py` for the watcher, `fc_validate.py` and `fc_land.py` for checking and landing, `fc_launch.py` for terminals it opens, `fc_init.py` and `fc_config.py` for setup. A crewmate about to run a long build declares the wait with `fc_wait.py`, so the watcher does not call it stalled.

One first mate can work for several of your projects: started in a folder of its own, it keeps a list of your checkouts, picks a project only when your words name it, asks when they name two or none, confirms a name that could be an everyday word, and shows one board over all of them ([projects.md](projects.md)).


### Read more

[SKILL.md](SKILL.md) holds the rules. The pages: [landing.md](landing.md) (landing modes), [watch.md](watch.md) (the watcher), [launch.md](launch.md) (opening terminals), [validate.md](validate.md), [ahoy.md](ahoy.md), [crew-busy.md](crew-busy.md), [compaction.md](compaction.md), [projects.md](projects.md), [memory.md](memory.md), [talk.md](talk.md).


</details>

Inspired by [firstmate](https://github.com/kunchenguid/firstmate) by kunchenguid (MIT). The idea is theirs; no firstmate code or text is included. A community skill, not an Anthropic product. [All skills](../../README.md)
