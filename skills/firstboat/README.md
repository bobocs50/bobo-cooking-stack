# firstboat

**One session on your laptop, a crew on rented machines.**

You type `/firstboat max 5: <what should be done>`. The first mate splits the order, starts a Boat VM for each task that gains from its own (`boat-1`, `boat-2`, ..., never more than you said; small related tasks share one), runs Claude Code on each, checks what comes back, merges it when you say yes, and deletes the boats.

Before the first use you need the `boat` program signed in, Boat's $100 plan (for saved snapshots and the size `large`), and a template with Claude logged in ([boats.md](boats.md)). Python 3.8 or newer and git; no other packages.

**Never share the saved template.** It holds your Claude login: whoever can start a boat from it can use your Claude account.

Tested on Windows 11 and on Boat's Ubuntu. macOS is not tested.

## How to look at a boat

- **Ask the first mate** to show you `boat-2`. It opens the boat's desktop in your browser, with Claude's screen in a terminal.
- **On Boat's own web page**, open a terminal on the boat. It goes to that boat's Claude by itself. So does any other new terminal there, on its desktop or over SSH.
- What you type there goes to Claude. To leave without stopping it, press Ctrl-B, then D: you get a normal shell on the boat, and `tmux attach` takes you back. Closing the tab does no harm either.
- "Claude does not run on this boat now" means that the boat was resumed or is still starting. Ask the first mate.

This works on a boat from the moment its Claude was started (or started again) by this version. Only a new terminal that you type into is taken there: scripts, single commands, a tmux inside and Claude's own shells are left alone. It needs `bash`, the shell a boat has.

## What it guards

- Never more boats than your maximum, also when two starts happen at once, and only as many as there are tasks.
- A spending limit that counts the worst case before a start: $5 in any 24 hours unless you name another.
- Every boat stops by itself after one hour if your laptop is gone, or after the hours you name for the order. Its files are kept.
- No project leaves the laptop before you allowed it. No boat gets a GitHub login. Nothing is pushed for you.
- A boat is deleted only after its work was fetched and checked, and only if this skill started it.

## Tests

```
python scripts/run_tests.py
```

They use a fake `boat` program, start nothing real and cost nothing. The tests that type into a boat need `bash` and `tmux`; on Windows, which has no `tmux`, they are skipped and the run says so.

## What was taken from firstclaude, and what was not

firstboat is a fork of [firstclaude](../firstclaude/README.md), which follows [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen (MIT). Both, and this skill, are under the MIT License ([LICENSE](../../LICENSE)).

| firstclaude | Here | Why |
|---|---|---|
| `SKILL.md`, `talk.md`, `watch.md`, `landing.md` | rewritten, shorter | the same roles and rules; boats in place of terminals |
| `crew-busy.md` | one rule in `SKILL.md` step 4, `fb_task.py next` | a waiting task is the backlog |
| `ahoy.md`, `fc_board.py`, `fc_digest.py`, `fc_decisions.py` | `fb_task.py board`, `ask`, `answer` | one state file, one board |
| `launch.md`, `fc_launch.py` | `boats.md`, `fb_boat.py`, `fb_crew.py` | a crewmate is a VM, not a terminal |
| `fc_brief.py` and its template, `fc_task.py` | `fb_task.py`, `fb_brief_template.md` | the rules for a machine without a first mate in reach |
| `fc_watch.py` | `fb_watch.py` | looks through `boat exec`; also renews the automatic stop |
| `fc_land.py`, `fc_validate.py`, `validate.md` | `fb_land.py` | the merged result is proven before the base moves |
| `fc_text.py` | the lock and the atomic write in `fb_common.py` | the state is JSON, not tables |
| `projects.md`, `fc_projects.py` | `fb_boat.py allow`, `projects` | the list is also the permission |
| `fc_crew.py`, `fc_pointer.py`, `fc_fill.py`, `fc_init.py`, `fc_config.py`, `memory.md` | left out | one boat holds one task, and all state is one file |
| `compaction.md`, `fc_after_compact.py`, `fc_dialog.py`, `fc_watch_guard.py`, `fc_wait.py`, `fc_install.py` | left out | hooks and messages for sessions on the same machine; the brief has the re-read rule, the watcher reads the screen |
| `fc_clean.py` | left out | a boat is deleted, so nothing is left over |
| pull requests (`direct-PR`), `yolo` | left out | the owner pushes; there is no GitHub login on a boat |
| `PARITY.md`, `LESSONS.md` | left out | firstclaude's own history |
