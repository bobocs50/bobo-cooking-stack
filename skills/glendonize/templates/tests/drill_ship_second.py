"""Drill for the chosen reviewer inside ship.py --pr: copilot, codex, claude or off, as
.claude/ship.local.json names it, with tests/fake_copilot.py and tests/fake_codex.py put first on
PATH. The chosen one alone reviews a change to src/, a fresh Claude checks its findings, Claude
reviews when the chosen program failed, and without the file. An unknown value stops the run before
it starts. The pull request and the run record say who reviewed, what was found and why the chosen
one did not. Free and offline: the claude children, gh and both programs are stubs, as in
drill_ship_pr.py.

    python tests/drill_ship_second.py
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import drill_pr_text as pr_page
import drill_ship as base
import drill_ship_pr as pr
from _drill import expect
from drill_second_review import SETUP, make_shim
from drill_ship_pushes import CHANGE as FORMATTED

CHANGE = {**pr.PINNED, base.LEAF: "VALUE = 2\n"}
CODEX = {"reviewer": "codex"}
FOUND = [base.finding(base.LEAF, "a wrong value")]
ASKED = [dict(base.finding(base.LEAF), kind="question")]
FIXED = {"verify": [base.CONFIRMED, base.GONE]}
FIXED["fix"] = [{"summary": "the right value", "write": {base.LEAF: "VALUE = 3\n"}}]
CHECKED = "\n- Checked its findings: Claude (opus), a fresh session\n"
CLEAN = pr.claude()
OUTSIDE = "- Reviewed the files outside src/: round 1: GitHub Copilot; round 2: Claude (opus)\n"
SETTINGS = {
    "codex": CODEX,
    "codex_fails": CODEX,
    "claude": {"reviewer": "claude"},
    "no_file": None,
    "off": {"reviewer": "off"},
    "off_then_on": {"reviewer": "off"},
    "off_pushed": {"reviewer": "off"},
    "unknown": {"reviewer": "gemini"},
}
BY_CLAUDE = pr.claude(review=[{"findings": ASKED}])
CASES = {
    "alone": ("ok", pr.claude(review=[], **FIXED)),
    "alone_fails": ("credits", BY_CLAUDE),
    "codex": ("ok", pr.claude(review=[], **FIXED)),
    "codex_fails": ("auth", BY_CLAUDE),
    "claude": ("ok", BY_CLAUDE),
    "no_file": ("ok", BY_CLAUDE),
    "off": ("ok", pr.claude(review=[])),
    "off_then_on": ("ok", pr.claude(review=[])),
    "off_pushed": ("ok", pr.claude(review=[])),
    "unknown": ("ok", {}),
    "other_files": ("ok", CLEAN),
    "main_only": ("ok", pr.claude(review=[])),
    "old_way": ("ok", CLEAN),
}


def run_case(root, origin, shim, name):
    mode, children = CASES[name]
    change = pr.LEAF if name == "other_files" else CHANGE
    if name == "main_only":
        change = {pr.RULE: pr.PINNED[pr.RULE]}
    if name == "off_pushed":
        change = FORMATTED
    case = base.make_case(root, origin, name, change)
    repo = case / "repo"
    if name != "old_way":
        base.git(repo, "checkout", "-q", "-b", "feature")
    chosen = SETTINGS.get(name, SETUP)
    if chosen is not None:
        base.write(repo, {".claude/ship.local.json": json.dumps(chosen)})
    more = {"PATH": str(shim) + os.pathsep + os.environ["PATH"], "CODEX_API_KEY": ""}
    for program in ("copilot", "codex"):
        start = "FAKE_" + program.upper() + "_"
        more[start + "MODE"] = mode
        more[start + "LOG"] = str(case / (program + ".json"))
        more[start + "FINDINGS"] = json.dumps([] if name == "main_only" else FOUND)
    way = [] if name in ("old_way", "off_pushed") else ["--pr"]
    code, output = base.run_ship(case, children, pr.github(), *way, more=more)
    again = None
    if name == "off_then_on" and code == 0:
        base.git(repo, "pull", "-q", "--ff-only", str(case / "origin.git"), "feature")
        base.write(repo, {".claude/ship.local.json": "{}", "tools/more.py": "MORE = 1\n"})
        base.git(repo, "add", "tools/more.py")
        base.git(repo, "commit", "-q", "-m", "a second round")
        gh = pr.github(pr_list=pr.open_pr(pr.OURS), pr_edit=[""])
        first = base.record(case)
        again = (first, pr.page_of(case), base.run_ship(case, BY_CLAUDE, gh, "--pr", more=more))
    if name == "off_pushed" and code == 0:
        base.git(repo, "pull", "-q", "--ff-only", str(case / "origin.git"), "feature")
        texts = {"pull_request": [pr.TEXT], "pull_request_check": [pr.FINE]}
        first = base.record(case)
        again = (first, "", base.run_ship(case, texts, pr.github(), "--pr", more=more))
    if name == "alone" and code == 0:
        base.git(repo, "pull", "-q", "--ff-only", str(case / "origin.git"), "feature")
        base.write(repo, {"tools/more.py": "MORE = 1\n"})
        base.git(repo, "add", "tools/more.py")
        base.git(repo, "commit", "-q", "-m", "a second round")
        (case / "copilot.json").unlink()
        first = base.record(case)
        gh = pr.github(pr_list=pr.open_pr(pr.OURS), pr_edit=[""])
        again = (first, pr.page_of(case), base.run_ship(case, CLEAN, gh, "--pr", more=more))
    return case, code, output, again


def kinds(run):
    """The programs' stubs find a defect, Claude's asks a question: the kind says who reviewed."""
    return [(finding["id"], finding["kind"]) for finding in run["findings"]]


def drill_reviewed(done):
    print("1. Copilot alone reviews a src/ change, from the first pull request on")
    case, code, output, again = done["alone"]
    ok = base.exits(code, 0, output)
    if again is None:
        return False
    run, page, (code, output) = again
    ok &= expect("only Copilot's finding, no Claude review", kinds(run) == [("R1", "defect")])
    ok &= expect("Claude's verdict stands on it", run["findings"][0]["verdict"]["confirmed"])
    kept = run["second"]
    ok &= expect(
        "the record keeps model, count and tokens",
        (kept["model"], kept["count"], kept["tokens"]) == ("gpt-6.2-sol", 1, 1234),
    )
    row = "| Reviewer of src/ | the src/ changes | reviewed by GitHub Copilot: 1 finding, "
    row += "1 confirmed by a fresh Claude, 1 fixed |"
    ok &= expect("the proof says it", row in page)
    ok &= expect("the agent context too", "GitHub Copilot (gpt-6.2-sol), 1234 tokens used" in page)
    ok &= expect("it read the whole range", "\n- Reviewed it: GitHub Copilot\n" in page)
    ok &= expect("Claude checked its findings", CHECKED in page)
    ok &= expect(
        "  no Claude review of the files outside src/ that never ran", "outside src/" not in page
    )
    ok &= expect("  no line names a reviewer of src/ alone", "- Reviewed src/:" not in page)
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a later round without src/ calls no Copilot", not (case / "copilot.json").exists()
    )
    later = base.other_record(case, run["id"])["id"]
    page = (case / "state" / "ship_runs" / (later + ".pr.md")).read_text(encoding="utf-8")
    ok &= expect("  and the page still says what Copilot found", row in page)
    ok &= expect(
        "  and names Copilot for src/, Claude for its findings, each round's reader of the rest",
        "\n- Reviewed src/: GitHub Copilot" + CHECKED + OUTSIDE in page,
    )
    return ok


def drill_codex(done):
    print("1b. Codex alone reviews it, its findings checked by Claude in the same way")
    case, code, output, _ = done["codex"]
    ok = base.exits(code, 0, output)
    page = pr.page_of(case)
    ok &= expect("only Codex's finding", kinds(base.record(case)) == [("R1", "defect")])
    row = "reviewed by Codex: 1 finding, 1 confirmed by a fresh Claude, 1 fixed |"
    ok &= expect("the proof says it", row in page)
    ok &= expect("it read the whole range", "\n- Reviewed it: Codex\n" in page)
    ok &= expect("Claude checked its findings", CHECKED in page)
    ok &= expect("Copilot never ran", not (case / "copilot.json").exists())
    return ok


def drill_backup(done):
    print("2. the chosen program cannot review: Claude does, the run goes on, the page says why")
    ok = True
    for name, why in (
        ("alone_fails", "the Copilot credits are used up"),
        ("codex_fails", "Codex is not signed in"),
    ):
        case, code, output, _ = done[name]
        ok &= base.exits(code, 0, output)
        page = pr.page_of(case)
        want = "| Reviewer of src/ | the src/ changes | reviewed by Claude, because " + why
        ok &= expect(name + ": " + why, want in page)
        proof = page.split("## Proof", 1)[-1].split("## Risk", 1)[0]
        ok &= expect("  in Proof, since Claude's review ran", want in proof)
        ok &= expect(
            "  not among the checks that did not run",
            "Reviewer of src/" not in page.split("## Risk", 1)[-1].split("How you would", 1)[0],
        )
        ok &= expect("  Claude really did it", kinds(base.record(case)) == [("R1", "question")])
        ok &= expect(
            "  Claude reviewed src/, and why", "- Reviewed src/: Claude, because " + why in page
        )
        ok &= expect("  nothing of the program to check", "Checked its findings" not in page)
    return ok


def drill_claude_and_off(done):
    print(
        "2b. claude, also without the file: no program starts. off: nobody reviews, and it says so"
    )
    ok = True
    for name in ("claude", "no_file"):
        case, code, output, _ = done[name]
        ok &= base.exits(code, 0, output)
        page = pr.page_of(case)
        ok &= expect(name + ": Claude reviewed", kinds(base.record(case)) == [("R1", "question")])
        ok &= expect("  the page says it", "reviewed by Claude: 1 finding, 0 confirmed" in page)
        ok &= expect("  all of it", "\n- Reviewed it: Claude (opus)" + CHECKED in page)
        started = (case / "copilot.json").exists() or (case / "codex.json").exists()
        ok &= expect("  neither program ran", not started)
    case, code, output, _ = done["off"]
    ok &= base.exits(code, 0, output)
    page = pr.page_of(case)
    why = "the review is switched off in .claude/ship.local.json"
    ok &= expect("off: no finding, no reviewer child", kinds(base.record(case)) == [])
    risk = page.split("## Risk", 1)[-1].split("How you would", 1)[0]
    ok &= expect("  named among the checks that did not run", "- The AI review: " + why in risk)
    proof = page.split("## Proof", 1)[-1].split("## Risk", 1)[0]
    ok &= expect("  no row of Proof", "Reviewer of src/" not in proof)
    ok &= expect("  nobody reviewed it", "\n- Reviewed it: nobody, because " + why in page)
    ok &= expect("  and nobody checked a finding", "Checked its findings" not in page)
    _case, code, output, again = done["off_then_on"]
    ok &= base.exits(code, 0, output)
    if again is None:
        return False
    first, _page, (code, output) = again
    ok &= base.exits(code, 0, output)
    run = base.other_record(_case, first["id"])
    ok &= expect(
        "switched on later, the whole range is read: an unread round proves nothing",
        run.get("since") is None and "src/rule.py" in run["review_paths"],
    )
    _case, code, output, again = done["off_pushed"]
    ok &= base.exits(code, 0, output)
    if again is None:
        return False
    first, _page, (code, output) = again
    ok &= base.exits(code, 0, output)
    run = base.other_record(_case, first["id"])
    ok &= expect(
        "still off at --pr: the push covered the branch, so no child but the writer runs again",
        first["status"] == "pushed" and run["covered"] is True,
    )
    page = (_case / "state" / "ship_runs" / (run["id"] + ".pr.md")).read_text(encoding="utf-8")
    ok &= expect(
        "  and its page still says that nobody reviewed it", "- The AI review: " + why in page
    )
    return ok


def drill_unknown(done):
    print("2c. an unknown value is refused with a plain sentence before anything starts")
    case, code, output, _ = done["unknown"]
    ok = expect("exit 1", code == 1)
    said = 'names the reviewer "gemini"; it can be claude, codex, copilot, off'
    ok &= expect("the sentence names the four", said in output)
    ok &= expect("no run record", not list((case / "state").glob("ship_runs/*.json")))
    return ok


def drill_not_asked(done):
    print("3. no src/ change, or a push to main: Copilot is not started")
    ok = True
    for name in ("other_files", "old_way"):
        case, code, output, _ = done[name]
        ok &= base.exits(code, 0, output)
        ok &= expect(
            name + ": reviewed by Claude as before", base.record(case).get("second") is None
        )
        ok &= expect("  Copilot never ran", not (case / "copilot.json").exists())
    page = pr.page_of(done["other_files"][0])
    ok &= expect("and the page is silent", "Reviewer of src/" not in page)
    ok &= expect("  Claude reviewed it", "\n- Reviewed it: Claude (opus), read-only\n" in page)
    print("3b. a change in src/ alone: no line about files outside it")
    case, code, output, _ = done["main_only"]
    ok &= base.exits(code, 0, output)
    page = pr.page_of(case)
    ok &= expect("Copilot reviewed it", "\n- Reviewed it: GitHub Copilot\n" in page)
    ok &= expect("  Claude checked its findings", CHECKED in page)
    ok &= expect("  no line about other files", "outside src/" not in page)
    return ok


def drill_broken():
    print("4. a fault inside the call itself is a reason too, and the credit line stands last")
    kept = (base.ship.branch_paths, base.ship.second_review.review, base.ship.context)

    def breaks(*_args):
        raise OSError("the disk is full")

    kept_settings = base.ship.second_review.settings
    base.ship.second_review.settings = lambda _root: dict(SETUP)
    base.ship.branch_paths = lambda _run, _work: ["src/a.py"]
    base.ship.context = lambda *_args, **_more: ""
    base.ship.second_review.review = breaks
    run = {"pr_branch": "b", "base": "x", "caller": str(base.REPO_ROOT)}
    try:
        answer = base.ship.chosen_review(run, "x", None) or {}
    finally:
        base.ship.branch_paths, base.ship.second_review.review, base.ship.context = kept
        base.ship.second_review.settings = kept_settings
    ok = expect("the disk is full", not answer["reviewed"] and "disk is full" in answer["reason"])
    line = "Co-Authored-By: Codex <codex@example.invalid>"
    diff = pr_page.diff_of("src/a.py", pr_page.hunk(["x = 1"], ["x = 2"]))
    page = pr_page.page(diff, facts={"coauthors": [line]})
    above = page.split(base.ship.pr_text.MARK)[0].rstrip().splitlines()
    ok &= expect("the credit line is the last line of the text", above[-1] == line)
    return ok


def drill_try_apart():
    print("5. a finding of the try step is not counted as one of the reviewer's")
    second = {"by": "copilot", "reviewed": True, "model": "gpt-6.2-sol", "count": 0, "tokens": 1}
    found = {"id": "TRY1", "by": "try", "verdict": {"confirmed": True}, "outcome": "fixed"}
    said = base.ship.second_lines({"second": second, "findings": [found]}, "x")
    row = said[0]["proof"][1] if said else ""
    return expect(
        "Copilot found 0, Claude confirmed 0 of them",
        row == "reviewed by GitHub Copilot: 0 findings, 0 confirmed by a fresh Claude, 0 fixed",
    )


def drill_round_paths():
    print("6. a round names its reader of the files outside src/ only when it had such files")
    copilot = {"by": "copilot", "reviewed": True, "model": "gpt-6.2-sol", "count": 0, "tokens": 1}
    claude = {"by": "copilot", "reviewed": False, "reason": "the Copilot credits are used up"}
    first = {"second": copilot, "review_paths": ["src/a.py", "tests/drill_a.py"]}
    second = {"second": claude, "review_paths": ["src/a.py"]}
    kept = (base.ship.review_rounds, base.ship.branch_paths, base.ship.out)
    base.ship.branch_paths = lambda _run, _work: ["src/a.py", "tests/drill_a.py"]
    base.ship.out = lambda *_args: ""
    try:
        base.ship.review_rounds = lambda _run: [first, second]
        lines = base.ship.reviewed_by({"reviewed": "x"}, "x")
        base.ship.review_rounds = lambda _run: [first, dict(second, review_paths=["tools/b.py"])]
        named = base.ship.reviewed_by({"reviewed": "x"}, "x")
    finally:
        base.ship.review_rounds, base.ship.branch_paths, base.ship.out = kept
    ok = expect(
        "round 2 held src/ only: no line names Claude for files outside src/",
        not any(job == "Reviewed the files outside src/" for job, _who in lines),
    )
    ok &= expect(
        "  Copilot read round 1 whole, Claude round 2",
        lines[0]
        == ("Reviewed it", "round 1: GitHub Copilot; round 2: Claude, because " + claude["reason"]),
    )
    ok &= expect(
        "a round 2 with a file outside src/ names Claude for it",
        ("Reviewed the files outside src/", "round 1: GitHub Copilot; round 2: Claude (opus)")
        in named,
    )
    return ok


def main():
    root = Path(tempfile.mkdtemp(prefix="project-drill-ship-second-"))
    try:
        origin = base.seed_origin(root)
        shim = make_shim(root)
        names = list(CASES)
        done, twice = base.run_cases(names, lambda at, name: run_case(at, origin, shim, name), root)
        if twice:
            print("FAILED: over the limit twice: " + ", ".join(twice))
            return 1
        ok = drill_reviewed(done)
        ok &= drill_codex(done)
        ok &= drill_backup(done)
        ok &= drill_claude_and_off(done)
        ok &= drill_unknown(done)
        ok &= drill_not_asked(done)
        ok &= drill_broken()
        ok &= drill_try_apart()
        ok &= drill_round_paths()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
