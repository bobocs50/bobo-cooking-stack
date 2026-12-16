<div align="center">

<img src="../../assets/readme/page-whiteboard.svg" width="100%" alt="whiteboard. Draw it instead of typing it.">

A Mermaid flowchart opens as a hand-drawn board in your browser. You move boxes, rename them and write on it; Claude reads it back.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE) [![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-orange.svg)](SKILL.md)

</div>

<br>

<p align="center"><img src="../../assets/whiteboard-flow.svg" width="100%" alt="Five steps: Claude writes a Mermaid file, the board opens hand-drawn, you move, rename and write, Send saves a PNG and the scene, Claude reads it and updates the Mermaid, which stays the record. It runs locally on 127.0.0.1, nothing installed."></p>

<p align="center"><sub>The Mermaid file stays the record. The board is where you think.</sub></p>

## Start in three steps

1. Install it (below).
2. Sketch your idea first, in words or Mermaid. Claude draws its own alternative only beside yours.
3. Claude writes `.lavish/<slug>.mmd` and starts `serve.py`, which opens the board. Draw on it, then click **Send to Claude**.

## Commands

| Command | What it does |
|---|---|
| `/whiteboard [what to draw]` | Opens a Mermaid flowchart as a hand-drawn board in your browser |
| "draw it", "sketch this" | The same, in your words. [grilling](../grilling/README.md) opens it itself at a structure decision |

## The three buttons

- **Save draft** (Ctrl+S) writes `<slug>.png` and `<slug>.excalidraw` next to the `.mmd`.
- **Send to Claude** writes the same files and stops the server, which tells Claude. Claude reads the PNG and updates the `.mmd`, which stays the record.
- **Close board** writes them and stops the server without sending, for when you are done for now.

## Limits

The server binds to `127.0.0.1`, so it is local only. The page loads its libraries from a CDN.

## Example

```mermaid
flowchart TD
    form[Order form] --> validate[Validate input]
    validate --> charge[Charge card]
    charge -->|retry on timeout| gateway[Card gateway]
    charge --> email[Send receipt email]
```

You add a "Fraud check" box, write "only above 500?" next to it, and click **Send to Claude**.
Claude adds `fraud[Fraud check]` to the Mermaid and asks about the threshold.

## Files

| Topic | Description |
|---|---|
| [SKILL.md](SKILL.md) | The instructions Claude follows |
| [serve.py](serve.py) | Local server: serves the page, writes the PNG and scene, exits on Send or Close |
| [board.html](board.html) | The page: Excalidraw, the Mermaid conversion, the three buttons |
| [example.mmd](example.mmd) | A five-box sample; try it with `python serve.py example.mmd` |

## Install

```sh
npx skills@latest add bobocs50/bobo-cooking-stack --skill whiteboard
```

By hand (macOS / Linux):

```sh
mkdir -p ~/.claude/skills/whiteboard && for f in SKILL.md serve.py board.html example.mmd; do curl -fsSL https://raw.githubusercontent.com/bobocs50/bobo-cooking-stack/main/skills/whiteboard/$f -o ~/.claude/skills/whiteboard/$f; done
```

Plugin install: see the [root README](../../README.md#install).

## Works with

[grilling](../grilling/README.md) opens it at every structure decision, so you sketch before Claude proposes.

The full rules are in [SKILL.md](SKILL.md). [All skills](../../README.md)
