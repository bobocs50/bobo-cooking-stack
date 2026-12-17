"""fc_crew_fixture.py - one crew.md in the full shape of SKILL.md step 1.7, for the tests.

Every section is present and filled: the First mate: line, the Crew table, the
Launch line, the Tasks table, a Backlog row and two History sub-headings. A
parser that loses a table at the next heading fails on it. Test helper only.
"""

CREW_ROWS = [
    ("crew-a", "def456", "sid-a", "user", "2026-12-08 10:00", "1"),
    ("crew-b", "aa11bb", "sid-b", "user", "2026-12-08 10:00", "0"),
]

TASK_ROWS = [
    ("fix-date", "ship", "crew-a", "../demo-fc-fix-date", "fc/fix-date", "working", "2026-12-08 10:05", ""),
    ("env-reads", "scout", "crew-b", "-", "-", "sent", "2026-12-08 10:06", ""),
]


def row(cells):
    return "| " + " | ".join(cells) + " |"


def full_crew(first_mate="mate-1 [abc123]", crew_rows=None, task_rows=None, launch=0):
    """The text of a crew.md in the step 1.7 shape, with all four sections filled."""
    crew_rows = CREW_ROWS if crew_rows is None else crew_rows
    task_rows = TASK_ROWS if task_rows is None else task_rows
    lines = ["# Crew", "", "First mate: " + first_mate, ""]
    lines.append("| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |")
    lines.append("|---|---|---|---|---|---|")
    for cells in crew_rows:
        lines.append(row(cells))
    lines += ["", "Launch up to %d" % launch, "", "# Tasks", ""]
    lines.append("| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for cells in task_rows:
        lines.append(row(cells))
    lines += ["", "# Backlog", ""]
    lines.append("| Item | Kind | From | Waits on |")
    lines.append("|---|---|---|---|")
    lines.append(row(("later-cleanup", "ship", "the user", "fix-date")))
    lines += ["", "# History", ""]
    for cells in task_rows:
        lines += ["## " + cells[0], "- 2026-12-08 10:05 sent to " + cells[2], ""]
    return "\n".join(lines) + "\n"
