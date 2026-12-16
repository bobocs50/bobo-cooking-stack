<div align="center">

<img src="../../assets/readme/page-whiteboard.svg" width="100%" alt="whiteboard. Draw it instead of typing it.">

Flowcharts that open as a hand-drawn board in your browser.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/whiteboard-flow.svg" width="100%" alt="Five steps: Claude writes a Mermaid file, the board opens hand-drawn, you move, rename and write, Send saves a PNG and the scene, Claude reads it and updates the Mermaid, which stays the record. It runs locally on 127.0.0.1, nothing installed."></p>

<p align="center"><sub>The Mermaid file stays the record. The board is where you think.</sub></p>

## What it is

Claude turns your idea into a flowchart (boxes and arrows) written in Mermaid (a text language for flowcharts) and opens it as a hand-drawn board in your browser. You move boxes, rename them and write on it; Claude reads it back.

## What it does for you

- You answer by drawing and writing on the boxes, not by typing paragraphs.
- Claude sees your picture and updates the diagram to match it.
- Your idea comes first; Claude draws its own version only beside yours.
- Your layout survives: reopen the board and it is as you left it.

## Commands

| Command | What it does |
|---|---|
| `/whiteboard [what to draw]` | Opens the board. With only a topic, Claude first asks for your rough sketch and waits |
| "draw it", "sketch this" | The same, in your words; [grilling](../grilling/README.md) opens it itself at a structure decision |
| Save draft (Ctrl+S) | Writes `<slug>.png` (the picture) and `<slug>.excalidraw` (the scene, the editable drawing) next to the `.mmd`; the board stays open |
| Send to Claude | Writes the same files and stops the server, which tells Claude to read them |
| Close board | Writes the files and stops the server without sending |

## Start in three steps

1. Install it (below).
2. Type `/whiteboard` with a sketch in words or Mermaid, e.g. `/whiteboard order form, validate input, charge card`.
3. Claude opens the board. Draw on it, then click **Send to Claude**.

## How it works

| Part | What it does |
|---|---|
| 1. Write | Claude writes `.lavish/<slug>.mmd` (`<slug>` is the board's short name) |
| 2. Open | `serve.py` opens the board (Excalidraw, an open drawing tool) |
| 3. Draw | You move, rename and write |
| 4. Send | The board saves a PNG and the scene |
| 5. Read | Claude reads the PNG and updates the Mermaid |

## Example

```
You:    /whiteboard order flow: form, validate, charge card, receipt email
Claude: The board is open.
You:    (adds a "Fraud check" box, writes "only above 500?", clicks Send to Claude)
Claude: Added fraud[Fraud check] to the Mermaid. Above 500 in which currency?
```

## Needs, cost, limits

- Free: runs locally, nothing installed beyond Python and a browser.
- The page loads its libraries from a CDN (a public download server), so it needs internet.
- The server binds to `127.0.0.1`: local only.
- Closing the browser tab does not stop the server; use a button.
- One concept per board; a second concept is a second board.

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill whiteboard
```

By hand (macOS / Linux):

```sh
mkdir -p ~/.claude/skills/whiteboard && for f in SKILL.md serve.py board.html example.mmd; do curl -fsSL https://raw.githubusercontent.com/bobocs50/bobo-cooking-stack/main/skills/whiteboard/$f -o ~/.claude/skills/whiteboard/$f; done
```

Plugin install: see the [root README](../../README.md#install). More in [details.md](details.md) (a sample board, the buttons, the files: [serve.py](serve.py), [board.html](board.html), [example.mmd](example.mmd)). License: MIT ([LICENSE](../../LICENSE)).

The full rules are in [SKILL.md](SKILL.md). [All skills](../../README.md)
