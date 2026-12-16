# whiteboard: details

## Example board

```mermaid
flowchart TD
    form[Order form] --> validate[Validate input]
    validate --> charge[Charge card]
    charge -->|retry on timeout| gateway[Card gateway]
    charge --> email[Send receipt email]
```

You add a "Fraud check" box, write "only above 500?" next to it, and click **Send to Claude**.
Claude adds `fraud[Fraud check]` to the Mermaid and asks about the threshold.

## The three buttons

- **Save draft** (Ctrl+S) writes `<slug>.png` and `<slug>.excalidraw` next to the `.mmd`; the page stays open.
- **Send to Claude** writes the same files and stops the server (exit code 0), which tells Claude. Claude reads the PNG and updates the `.mmd`, which stays the record.
- **Close board** writes them and stops the server (exit code 3) without sending, for when you are done for now.

## Files

| Topic | Description |
|---|---|
| [SKILL.md](SKILL.md) | The instructions Claude follows |
| [serve.py](serve.py) | Local server: serves the page, writes the PNG and scene, exits on Send or Close |
| [board.html](board.html) | The page: Excalidraw, the Mermaid conversion, the three buttons |
| [example.mmd](example.mmd) | A five-box sample; try it with `python serve.py example.mmd` |

Back to the [whiteboard page](README.md).
