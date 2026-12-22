"""Drill for the short path of .claude/hooks/ship.py: a push without --pr whose range changes only
note files (.md, except AGENTS.md, CLAUDE.md and every path under .claude/ or .github/) starts no
model child, runs drill_boundaries.py alone and pushes; any other range, and every --pr run, takes
the full pipeline as before. Free and offline: the claude
children and gh are stubs and origin is a bare repo in a temp folder, as in drill_ship.py; every
file name is invented.

    python tests/drill_ship_notes.py
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import drill_ship as base
import drill_ship_pr as pr
from _drill import expect

BOUNDARIES = "tests/drill_boundaries.py"
BOUNDARIES_TEXT = (
    "import os, sys\n"
    "mark = os.environ.get('NOTES_DRILL_MARK')\n"
    "if mark:\n"
    "    open(mark, 'a').write('boundaries ran\\n')\n"
    "if os.path.exists('docs/red-gate.md'):\n"
    "    print('FAIL  drill_boundaries.py: a cited id does not resolve'); sys.exit(1)\n"
    "print('boundaries ok')\n"
)
NOTE = "docs/widget-note.md"
FULL = {"review": [{"findings": []}], "document": [base.NO_GAPS]}
CASES = {
    "notes": ({NOTE: "a widget note\n", "docs/sprocket-note.md": "a sprocket note\n"}, {}),
    "python": ({NOTE: "a widget note\n", "tools/widget.py": "WIDGET = 1\n"}, FULL),
    "agents": ({"AGENTS.md": "widget rules\n"}, FULL),
    "claude": ({"CLAUDE.md": "widget rules\n"}, FULL),
    "copilot": ({".github/copilot-instructions.md": "widget rules\n"}, FULL),
    "brief": ({".claude/hooks/ship_briefs/widget_review.md": "read the widget\n"}, FULL),
    "agent": ({".claude/agents/widget_helper.md": "help with the widget\n"}, FULL),
    "renamed": ({"docs/moved-tool.md": base.SEED[base.LEAF]}, FULL),
    "red": ({"docs/red-gate.md": "an id that does not resolve\n"}, {}),
    "pr": ({NOTE: "a widget note\n"}, pr.claude()),
}
STEPS = ["rebase", "boundaries", "push", "ci"]


def seed_origin(root):
    seed = root / "seed"
    seed.mkdir()
    base.git(seed, "init", "-q", "-b", "main")
    base.configure(seed)
    base.write(seed, {**base.SEED, BOUNDARIES: BOUNDARIES_TEXT})
    base.git(seed, "add", "-A")
    base.git(seed, "commit", "-q", "-m", "seed")
    base.git(root, "clone", "-q", "--bare", str(seed), str(root / "origin.git"))
    return root / "origin.git"


def run_case(root, origin, name):
    change, claude = CASES[name]
    case = base.make_case(root, origin, name, change)
    repo = case / "repo"
    if name == "renamed":
        base.git(repo, "rm", "-q", base.LEAF)
        base.git(repo, "commit", "-q", "--amend", "-m", "move the tool into a note")
    args = []
    gh = {"run list": [base.GREEN]}
    if name == "pr":
        base.git(repo, "checkout", "-q", "-b", "feature")
        args = ["--pr"]
        gh = pr.github()
    mark = case / "mark.txt"
    code, output = base.run_ship(case, claude, gh, *args, more={"NOTES_DRILL_MARK": str(mark)})
    return case, code, output


def on_origin(case, relative):
    shown = subprocess.run(
        ["git", "show", "main:" + relative],
        cwd=case / "origin.git",
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return shown.stdout if shown.returncode == 0 else None


def step_names(case):
    found = []
    for step in base.record(case)["steps"]:
        found.append(step["step"])
    return found


def ran_boundaries(case):
    mark = case / "mark.txt"
    return mark.exists() and "boundaries ran" in mark.read_text(encoding="utf-8")


def last_line(output):
    for line in reversed(output.splitlines()):
        if line.startswith("ship run "):
            return line
    return ""


def drill_short(done):
    print("1. a range of only docs/*.md starts no child and pushes after drill_boundaries alone")
    case, code, output = done["notes"]
    ok = base.exits(code, 0, output)
    ok &= expect("the note landed on origin/main", on_origin(case, NOTE) == "a widget note\n")
    ok &= expect("drill_boundaries.py ran before the push", ran_boundaries(case))
    ok &= expect(
        "the run took rebase, boundaries, push and ci only, no model step",
        step_names(case) == STEPS,
    )
    ok &= expect(
        "drill_boundaries.py is the one drill run",
        base.record(case)["selected"] == ["drill_boundaries.py"],
    )
    ok &= expect(
        "the last console line says the short path was taken, why and what was skipped",
        "short path: only note files changed" in last_line(output)
        and "skipped:" in last_line(output)
        and "revert-and-rerun" in last_line(output),
    )
    logged = base.log_entries(case)[-1]
    ok &= expect(
        "the ship_log line names the short path and its skipped steps",
        "only note files changed" in logged.get("short_path", "")
        and "Ruff, Pyright, the targeted drills" in logged.get("short_path", ""),
    )
    return ok


def drill_full(done):
    print("2. a .py file, a steering file or a renamed non-note file takes the full pipeline")
    ok = True
    for name, why in (
        ("python", "one .py file beside the note"),
        ("agents", "AGENTS.md"),
        ("claude", "CLAUDE.md"),
        ("copilot", ".github/copilot-instructions.md"),
        ("brief", "a ship_briefs file"),
        ("agent", "a .claude/agents file"),
        ("renamed", "a .py file renamed into a note"),
    ):
        case, code, output = done[name]
        ok &= base.exits(code, 0, output)
        names = step_names(case)
        ok &= expect(
            why + ": the review and the test step ran, no short path",
            "review" in names
            and "test" in names
            and "boundaries" not in names
            and "short_path" not in base.record(case),
        )
        ok &= expect(why + ": the last line names no short path", "short path" not in output)
    return ok


def drill_red(done):
    print("3. a red drill_boundaries on the short path pushes nothing")
    case, code, output = done["red"]
    ok = base.exits(code, 3, output)
    ok &= expect("origin/main still ends at the seed", base.origin_log(case) == ["seed"])
    ok &= expect("drill_boundaries.py ran", ran_boundaries(case))
    ok &= expect("the run stopped at the boundaries step", step_names(case) == STEPS[:2])
    ok &= expect("the console says nothing is pushed", "nothing is pushed" in output)
    return ok


def drill_pr(done):
    print("4. --pr over a note-only range is unchanged: the full pipeline and a pull request")
    case, code, output = done["pr"]
    ok = base.exits(code, 0, output)
    names = step_names(case)
    ok &= expect(
        "the review and the pull request step ran, no short path",
        "review" in names and "pull_request" in names and "short_path" not in base.record(case),
    )
    ok &= expect("origin/main is untouched", base.origin_log(case) == ["seed"])
    return ok


def main():
    root = Path(tempfile.mkdtemp(prefix="project-drill-ship-notes-"))
    try:
        origin = seed_origin(root)

        def one_case(folder, name):
            return run_case(folder, origin, name)

        done, twice = base.run_cases(list(CASES), one_case, root)
        if twice:
            print("FAILED: over the limit twice: " + ", ".join(twice))
            return 1
        ok = drill_short(done)
        ok &= drill_full(done)
        ok &= drill_red(done)
        ok &= drill_pr(done)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
