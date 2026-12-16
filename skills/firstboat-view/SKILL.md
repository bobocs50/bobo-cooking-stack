---
name: firstboat-view
description: firstboat's live window on demand. Use when the user types /firstboat-view or asks a firstboat first mate to "show me the boats", "open the live view" or "where is the window". Opens one WezTerm window with a pane per running boat, or brings the open one to the front.
---

# /firstboat-view

One window on the user's laptop: each running boat has a pane that shows its Claude session, and the board below says what runs, what is next, what waits for the user and what was spent today. A new boat gets its pane by itself, a finished one's pane goes about 15 seconds later.

Run `python "<skill>/../firstboat/scripts/fb_view.py"` (`<skill>` is this skill's folder). It prints one JSON line. Answer in one line:

| It says | Say |
|---|---|
| `"view": "opened"` | the window is open, with the boats under `boats` |
| `"view": "front"` | the window was open already and is in front now |
| `"view": "open, but ..."` | the window is open behind the others; the user clicks it in the taskbar |
| exit 2, WezTerm is not installed | its `error`, which says how to get it. Install nothing unless the user asks |
| any other error | its `error` |

`boats` is empty: say that no boat runs and that `/firstboat <what should be done>` starts some.

## What it never does

It only reads. It starts, stops and changes no boat, and closing the window stops none. Keys in the window: Alt+2 goes to boat-2, Alt+3 to boat-3 and so on, Alt+0 to the board; Alt+Enter shows the pane alone on the full screen in larger text, and again brings everything back; Alt+Q closes the window.

The whole desktop of one boat is something else: `fb_boat.py view --boat <boat>` opens it in the browser ([firstboat](../firstboat/SKILL.md) step 4).
