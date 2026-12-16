---
name: firstboat-view
description: firstboat's live window on demand. Use when the user types /firstboat-view or asks a firstboat first mate to "show me the boats", "open the live view" or "where is the window". Opens one window with a pane per running boat, in WezTerm or, without it, in a normal terminal, or brings the open one to the front.
---

# /firstboat-view

One window on the user's laptop: each running boat has a pane that shows its Claude session, and the board below says what runs, what is next, what waits for the user and what was spent today. A new boat gets its pane by itself, a finished one's pane goes about 15 seconds later.

Run `python "<skill>/../firstboat/scripts/fb_view.py"` (`<skill>` is this skill's folder). It prints one JSON line. Answer in one line:

| It says | Say |
|---|---|
| `"view": "opened"` | the window is open, with the boats under `boats` |
| `"view": "front"` | the window was open already and is in front now |
| `"view": "open, but ..."` | the window is open behind the others; the user clicks it in the taskbar |
| `"view": "opened in a terminal window"` | the window is open. With a `hint`: WezTerm is not installed and optional; name its link once. Install nothing unless the user asks |
| `"view": "open already in a terminal window"` | the window is open already; the user finds it in the taskbar |
| exit 2 | no window could be opened. Give the user the line in `error` to type into a terminal of their own; you cannot run it for them |
| any other error | its `error` |

`boats` is empty: say that no boat runs and that `/firstboat <what should be done>` starts some.

The user wants the view without WezTerm: add `--plain`. In the terminal they are in: they type the command with `--here` themselves.

## Keys

| | In WezTerm | In a normal terminal |
|---|---|---|
| boat-2, boat-3 and so on | Alt+2, Alt+3 | 2, 3: that boat large |
| back to all | Alt+Enter, when one boat is large | 0 |
| one boat on the full screen in larger text | Alt+Enter | |
| the board | Alt+0 | always below |
| close | Alt+Q | q |

In a small normal terminal the boats are shown one at a time.

## What it never does

It only reads. It starts, stops and changes no boat, and closing the window stops none.

The whole desktop of one boat is something else: `fb_boat.py view --boat <boat>` opens it in the browser ([firstboat](../firstboat/SKILL.md) step 4).
