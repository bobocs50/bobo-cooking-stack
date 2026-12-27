"""Claude screens for the view's tests. Not a test file.

Made up: a side panel, a table, a diff, and a plain one. Real (screens/*.ans, captured with `tmux capture-pane -e -p` from
Claude Code 2.1.351 on 2026-12-17, paths and times replaced by others of the same width):
  panel_dialog_200  200 columns: the diff panel from column 110 on, and a question to run a command
  panel_done_200    200 columns: the panel, and Claude's answer at the end of its turn
  panel_no_border_200  200 columns: the panel drawn without its border (diff plugin switched off in the settings)
  narrow_143        143 columns: the same work, no panel
Measured (screens/<state>_<width>.ans, 46, 50, 60, 80 and 140 columns, 50 rows, trust20_ and dialog20_ 20 rows; Claude Code 2.1.351,
auto mode, 2026-12-17, the folder's path replaced by another of the same length): what each says is in the name.
  work_long, work_minutes, work_short  a turn at 20 s, at 1 min 20 s and at 2 s (no clock yet at 46: "✽ Sock-hopping… ")
  work_1shell, work_2shells, work_agents  a turn with 1 or 2 shells or 2 agents in the background: the footer is cut with …
  idle_start, idle_1shell, idle_2shells, idle_agents  no turn; done_long, done_minutes  after a turn ("Churned for 1m 17s")
  typed  a message typed in the input box; trust, trust20  the trust question; trustfolder, trustfolder20  its newer wording "Trust this folder?" (made after the report of 2026-12-21, not captured); dialog, dialog20  a permission question
  workflow, workflow20  the confirmation of a dynamic workflow (2.1.358, 2026-12-27, a local stand-in for the API); workflow_second: the
  same with the cursor on "2. View raw script"
Also real, 46 columns and 20 rows (2.1.355, 2026-12-22): draftlong, draftmid  a typed draft of 57 words, too tall for the input box, with
  the cursor at its end ("─── ↑ 5 more ───" above, no mark) and at its start ("─── ↓ 5 more ───" below)
"""

import os
import fb_common

MEASURED = ("work", "idle", "done", "typed", "trust", "trust20", "trustfolder", "trustfolder20", "dialog", "dialog20", "workflow", "workflow20")


def measured():
    """[(name, what Claude does then: works|asks|idle, its width, its rows)] of every measured screen."""
    out = []
    for name in sorted(os.listdir(os.path.join(HERE, "screens"))):
        kind = name.split("_")[0]
        if kind in MEASURED:
            does = {"work": fb_common.WORKS, "trust": fb_common.ASKS, "trust20": fb_common.ASKS, "trustfolder": fb_common.ASKS,
                    "trustfolder20": fb_common.ASKS, "dialog": fb_common.ASKS,
                    "dialog20": fb_common.ASKS, "workflow": fb_common.ASKS, "workflow20": fb_common.ASKS}.get(kind, fb_common.IDLE)
            with open(os.path.join(HERE, "screens", name), encoding="utf-8") as handle:
                rows = handle.read().split("\n")
            out.append((name[:-4], does, int(name[:-4].rsplit("_", 1)[1]), rows))
    return out

HERE = os.path.dirname(os.path.abspath(__file__))


def real(name):
    """The rows of a captured screen, with their colours."""
    with open(os.path.join(HERE, "screens", name + ".ans"), encoding="utf-8") as handle:
        return [line.rstrip("\n") for line in handle.read().split("\n")][:50]

PROSE = ("I read the three scripts and the brief. The view reflows a boat's screen to the width of the pane, and on a wide screen "
         "Claude now draws a side panel beside the text, which the view took for part of the sentence.")
LATER = "The second paragraph is shorter, but it also runs over the end of one row on this wide screen, so Claude breaks it too."


def wrapped(words, width, first="● ", rest="  "):
    """Rows as Claude breaks them: a word that does not fit goes to the next row."""
    rows, row = [], first
    for word in words.split():
        joined = row + ("" if row in (first, rest) else " ") + word
        if len(joined) > width and row not in (first, rest):
            rows.append(row)
            joined = rest + word
        row = joined
    return rows + [row]


def with_panel(rows, column=110, panel="No changes this session", at=2):
    """Every row gets its text, the bar in one column and the panel after it."""
    return [row.ljust(column) + "│" + (" " + panel if number == at else "") for number, row in enumerate(rows)]


def panel_screen(column=110):
    rows = wrapped(PROSE, column - 2) + [""] + wrapped(LATER, column - 2)
    rows += ["", "  - first item, which is long enough that Claude has to break it at the edge of its text column, as it does", "    here",
             "", "⎿  Ran 2 shell commands"]
    return with_panel(rows, column) + ["─" * (column + 20), "❯", "─" * (column + 20), "  ⏵⏵ auto mode on (shift+tab to cycle)"]


def table_screen():
    return ["● Here is the table:", "",
            "  ┌──────┬──────┐",
            "  │ name │ size │", "  ├──────┼──────┤",
            "  │ a    │ 1    │", "  │ b    │ 2    │",
            "  └──────┴──────┘"]


def diff_screen():
    return ["● Update(view/text.py)", "  ⎿  Added 1 line, removed 1 line",
            "      41  def f(a):", "      42 -    return a | 1", "      42 +    return a | 2", "      43      pass"]
