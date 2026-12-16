"""Made-up Claude screens for the view's tests: a side panel, a table, a diff, and a plain one. Not a test file."""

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
