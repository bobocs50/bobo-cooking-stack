# firstboat in detail

The short page is the [README](README.md). Here is what it leaves out: the live window's keys, how to look at one boat, what the guards do, how the model rule was chosen, the tests, and what was taken from firstclaude. The rules the first mate follows are in [SKILL.md](SKILL.md), the boats and the money in [boats.md](boats.md).

## The live view

`/firstboat-view` opens one window with a pane per running boat and a board below: what runs, what is next, what waits for you, what was spent. `/firstboat` opens it by itself after the first start.

- **A pane is Claude's own screen**, cell by cell with its colours, exactly as Claude shows it in a terminal: nothing is summarised, joined or wrapped; logins are masked with stars of the same width. The boat's tmux window gets the size of the pane (again when the pane changes), so Claude lays itself out for it; at least 46x20 (six panes in a window of 140 columns), where the scripts that read Claude's screen were measured to still work (the trust question needs the 20 rows), and at most 143 columns, below the 144 at which Claude opens its own diff panel. A smaller pane shows the lower rows and the left side. Without an open view a boat's window is 140x50, and when the view closes each boat's window goes back to that, unless another open view gave it a size since. Two windows looking at one boat: the one whose pane changed size last decides.
- **Looks**: about one a second while the window is in front and the screen changes, slower when nothing changes, every 10 s behind other windows. One look at a time per boat, always through `boat exec`. A look that fails keeps the last picture; the strip says `no answer for 12 s`.
- **Up to six panes**, side by side in an even grid: one fills the window, two and three stand side by side (three as two above one on a narrow window), four in 2x2, five and six in two rows of three.
- **Finished, asking or ended**: the boat keeps its pane with Claude's last screen; its title row says `finished, the first mate checks it`, `asks a question` or `Claude has ended` in another colour. A report or question counts only while Claude is not working on a turn: a crewmate sent back to work is simply working again. Only a boat that is `switched off` (or `done, switched off by the night boat`) leaves the grid for one row on the board. Whether a boat runs is asked of Boat itself every 20 s, so it is right while the night boat is on duty and the laptop's list is old.
- **More than six boats**: working boats get the places first, then finished or asking ones; every other boat is one line of text on the board (boat, task, what it does now). When a pane gets free, the next working boat moves up into it by itself.

- **Write to a boat**: Enter in a boat's pane opens an input line at the bottom of that pane; the picture above goes on. Type, edit with Backspace, Delete, the arrows, Home and End, paste (a pasted text with line breaks is one message, and the paste itself never sends it); Enter sends, Esc leaves without sending. The line says `sending`, `arrived on boat-2 at 14:02:11`, or `not arrived` with the reason, and a text that did not arrive stays in the line: Enter tries again. A on the board writes one text to every boat that works now: it names them and asks once before it sends. It goes the way of the first mate's `fb_crew.py tell`, one text at a time per boat, so it is never glued to one of the first mate's. Only text goes: no Ctrl key, no Esc, no control character. Refused, with the reason on the line: a boat that is switched off, a question or dialog of Claude open on its screen (Enter could answer it: answer it on the boat itself, below), a question the crewmate asked the first mate, the night boat on duty, and a text that starts with `/`, `!` or `#` (a command of Claude Code, of the shell, or a note for Claude's memory). Each message that arrived is kept for the first mate: the watcher wakes it (`told`), the board shows it until `fb_task.py told` has read it, and it is added to the task's brief under "The owner told the boat directly", so the check is made against it too. Pictures, taken with the fake boat in a Linux terminal: [the Python view](pictures/chat_python_view.png) (typing, sending, arrived, not arrived), [a refusal and all boats at once](pictures/chat_python_view_refused_and_all.png), [one WezTerm pane's program](pictures/chat_wezterm_pane.png) in a terminal of a pane's size.

It changes nothing on a boat but the size of Claude's window and what you type into the line; closing it stops no boat.

**Python is the standard.** The view runs with Python alone in a normal terminal window and needs nothing extra. [WezTerm](https://wezterm.org), a free terminal program, is the nicer option; it comes only when you switch it on: `python scripts/fb_view.py --set wezterm` (back: `--set python`). The setting is kept in firstboat's state folder, not in your project. A window of the other kind that is open already stays the only one.

| | Python (standard) | WezTerm (if set) |
| --- | --- | --- |
| Show boat-2 | `2` shows it large | `Alt+2` goes to its pane |
| One boat large | `2`, then `0` for all boats | `Alt+Enter`: full screen, larger text; again: back |
| The board | always below | `Alt+0` |
| Write to a boat | `Enter` while it is shown large (or is the only one) | `Enter` in its pane |
| Write to all working boats | `A` | `A` on the board (`Alt+0`) |
| Close | `q` or Ctrl-C | `Alt+Q` |
| Window size | not a key: the terminal's own | `Alt+M`: a normal window of two thirds of the screen (as it opens), or maximized |
| A small window | fewer panes, the others one row each | the panes get smaller |

- **Switch WezTerm on**: install it (Windows `winget install wez.wezterm`, macOS `brew install --cask wezterm`, Linux [see its page](https://wezterm.org/install/linux.html)), then `python scripts/fb_view.py --set wezterm`. Two extras make it nicer: the font Hack Nerd Font, and Python's Pillow, which computes the background from your Windows wallpaper. Set but not installed: Python opens, with a hint. A broken value counts as Python.
- **For one call**: `--wezterm` or `--plain`. **In the terminal you are in**: `python scripts/fb_view.py --here` from this skill's folder.

The WezTerm window is tested on Windows 11 only; its input line (Enter in a pane, A on the board) was tried in a Linux terminal only, not yet in WezTerm itself. The Python view was run in a real tmux pane on Linux (drawing, the keys 2, 0 and q, the terminal as before afterwards) and in a Windows console; opening a window for it on Windows and macOS is not tested yet.

## How to look at a boat

The live view's input line sends text only, never single keys. To type keys to a boat's Claude, for example to answer a dialog:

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
- A left-over boat with nothing to save is deleted without being asked; every other one is listed with the reason.

## Plans, sizes and the template

The `boat` program must be signed in, with a Boat plan of $20 or more and a template with Claude logged in ([boats.md](boats.md)). The $20 plan gives the sizes `small` and `default` and no saved snapshot: boats are copied from the stopped template boat. The $100 plan also gives saved snapshots and the size `large`, $0.072 an hour. `/firstboat make the template` opens a boat's desktop; the session checks the Claude login and saves the template, as a snapshot on the $100 plan, else it keeps that boat, stopped. A task gets its own boat when it gains from one; small related tasks share one. Python 3.8 or newer and git, no other packages.

## Where it was tried

Tested on Windows 11 and on Boat's Ubuntu. macOS is not tested.

## Short writing

Opus or Fable plan and check, Sonnet builds first (then Opus, then Fable); each crewmate starts on the model its task names, `--model` of `fb_task.py add`. Crewmates answer concisely on their screen ([boats.md](boats.md) "How a crewmate writes"). The idea came from [caveman](https://github.com/JuliusBrussee/caveman) by Julius Brussee; none of its text or code is used here. In a small test of ours (short sessions, 9 to 18 for each rule) its voice saved nothing for us, and the plain sentence "Answer concisely." saved about 7 percent of the output tokens.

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
| `fc_land.py`, `fc_validate.py`, `validate.md` | `fb_land.py` | the fetched commit is proven on its own boat, and the base moves only to that commit |
| `fc_text.py` | the lock and the atomic write in `fb_common.py` | the state is JSON, not tables |
| `projects.md`, `fc_projects.py` | `fb_boat.py allow`, `projects` | the list is also the permission |
| `fc_crew.py`, `fc_pointer.py`, `fc_fill.py`, `fc_init.py`, `fc_config.py`, `memory.md` | left out | one boat holds one task, and all state is one file |
| `compaction.md`, `fc_after_compact.py`, `fc_dialog.py`, `fc_watch_guard.py`, `fc_wait.py`, `fc_install.py` | left out | hooks and messages for sessions on the same machine; the brief has the re-read rule, the watcher reads the screen |
| `fc_clean.py` | `fb_boat.py clean` | it cleans boats, not folders |
| pull requests (`direct-PR`), `yolo` | left out | the owner pushes; there is no GitHub login on a boat |
| `PARITY.md`, `LESSONS.md` | left out | firstclaude's own history |
