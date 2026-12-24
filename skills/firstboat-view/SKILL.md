---
name: firstboat-view
description: firstboat's live window on demand. Use when the user types /firstboat-view or asks the firstboat session "I want to look", "show me the boats", "show me boat-2", "open the view" or "where is the window". Opens one window with a pane per running boat, by default in a normal terminal with Python alone, in WezTerm when the user's setting says so, or brings the open one to the front.
---

# /firstboat-view

One window on the user's laptop: each working boat has a pane that shows its Claude session exactly as Claude draws it (the boat's window takes the pane's size), and the board below says what runs, what is next, what waits for the user and what was spent today. A new boat gets its pane by itself, up to six in an even grid; a finished or asking boat keeps its pane and says so in its title row. A switched-off boat, and every boat past six, is one line on the board; a free pane goes to the next working boat by itself.

Run `python "<skill>/../firstboat/scripts/fb_view.py"` (`<skill>` is this skill's folder). It prints one JSON line. Answer in one line:

| It says | Say |
|---|---|
| `"view": "opened"` | the window is open, with the boats under `boats` |
| `"view": "front"` | the window was open already and is in front now |
| `"view": "open, but ..."` | the window is open behind the others; the user clicks it in the taskbar |
| `"view": "opened in a terminal window"` | the window is open (Python, the standard). With a `hint`: WezTerm is set but not installed; name its link once. Install nothing unless the user asks |
| `"view": "open already in a terminal window"` | the window is open already; the user finds it in the taskbar |
| `"setting"` is in the line | the stored value is broken: Python was used; tell the user and offer `--set python` or `--set wezterm` |
| exit 2 | no window could be opened. Give the user the line in `error` to type into a terminal of their own; you cannot run it for them |
| any other error | its `error` |

`boats` is empty: say that no boat runs and that `/firstboat <what should be done>` starts some.

Python alone is the standard and needs nothing extra. WezTerm is the nicer option the user switches on: `fb_view.py --set wezterm` (back with `--set python`); the setting lives in firstboat's state folder, not in the project. Set it only when the user asks for WezTerm. For one call: `--wezterm` or `--plain`. A window of the other kind that is open already is not doubled. In the terminal they are in: they type the command with `--here` themselves.

## Keys

| | In a normal terminal (standard) | In WezTerm (if set) |
|---|---|---|
| boat-2, boat-3 and so on | 2, 3: that boat large | Alt+2, Alt+3 |
| back to all | 0 | Alt+Enter, when one boat is large |
| one boat on the full screen in larger text | | Alt+Enter |
| the board | always below | Alt+0 |
| window size | the terminal's own | Alt+M: two thirds of the screen (as it opens) or maximized |
| write to the boat's Claude | Enter while it is large, or the only one; Enter sends, Esc leaves | Enter in its pane |
| write to all working boats (asks once) | A | A on the board |
| close | q | Alt+Q |

In a small normal terminal one boat is large and the others are one row each.

## What it never does

It shows boats only; the laptop's terminals are not in it. It starts and stops no boat and changes nothing on one but the size of Claude's window and the text the user types into a pane's line (that goes through `fb_crew.py tell`, and the watcher says `told`); closing the window stops none.

## One boat, and the desktop

This window is what the user gets when they want to look, also at one boat. `fb_view.py` cannot put one named boat in front: after "show me boat-2", say the key, `Alt+2` in WezTerm, `2` in the normal terminal. A boat without a pane (switched off, or past six) is one row on the board: say that instead.

The boat's desktop is something else: `fb_boat.py view --boat <boat>` opens it in the browser, only for what needs the desktop itself: a login, a dialog, the template, a browser running on the boat, the night boat's page, or when the user says the word desktop ([firstboat](../firstboat/SKILL.md) step 4).
