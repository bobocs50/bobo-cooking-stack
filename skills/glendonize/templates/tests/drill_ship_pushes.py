"""Drill for the pushes of a branch: ship.py on a branch reviews and tests only the commits
no push of it has covered yet, and pushes the branch, never main; --pr reviews only what is left. Free and offline: the claude
children and gh are stubs and origin is a bare repo in a temp folder, as in drill_ship_pr.py. A stub
without an answer for a role fails the run, so a run that ends well without one never asked it.

    python tests/drill_ship_pushes.py
"""

import shutil
import sys
import tempfile
from pathlib import Path

import drill_ship as base
import drill_ship_pr as pr
from drill_ship_notes import BOUNDARIES, STEPS
from _drill import expect

GATE = 'print("boundaries ok")\n'
SECOND = {"tools/second.py": "SECOND = 1\n"}
NO_REVIEW = {"document": [base.NO_GAPS]}
# Already formatted, so the lint step adds no fix commit the branch would first have to pull.
CLEAN = (
    "import sys\n\n"
    'sys.path.insert(0, "src")\n'
    "import rule\n\n"
    'print("ok" if rule.LIMIT == 2 else "FAIL")\n'
    "sys.exit(0 if rule.LIMIT == 2 else 1)\n"
)
CHANGE = {**pr.PINNED, "tests/drill_rule.py": CLEAN}
FRESH = {pr.FRESH: "LIMIT = 2\n", "tests/drill_fresh.py": CLEAN.replace("rule", "fresh")}


def start_case(root, origin, name, change):
    case = base.make_case(root, origin, name, change)
    base.git(case / "repo", "checkout", "-q", "-b", "feature")
    return case


def commit(case, files, subject, *more):
    base.write(case / "repo", files)
    base.git(case / "repo", "add", "-A")
    base.git(case / "repo", "commit", "-q", "-m", subject, *more)


def head_of(case):
    return base.git(case / "repo", "rev-parse", "HEAD")


def ship_it(case, children, *args, gh=None):
    """(exit code, output, the record of this run)"""
    seen = pr.run_ids(case)
    code, output = base.run_ship(case, children, gh or pr.github(), *args)
    return code, output, pr.new_record(case, seen)


def subjects(run):
    return [line.split(" ", 1)[1] for line in run["unreviewed"]]


def drill_second_push(root, origin):
    print("1. a first push starts at the merge base, a second one at the last reviewed commit")
    case = start_case(root, origin, "second", CHANGE)
    code, output, first = ship_it(case, pr.claude())
    ok = base.exits(code, 0, output)
    ok &= expect("the run ends as pushed, not landed", first["status"] == "pushed")
    ok &= expect("the branch is on GitHub", pr.branch_log(case)[0] == "the change under test")
    ok &= pr.main_still(case)
    merge_base = base.git(case / "repo", "rev-parse", "main~1")
    ok &= expect(
        "the first push is reviewed and tested from the merge base",
        first["base"] == first["tested"] == merge_base and not first.get("since"),
    )
    ok &= expect("  its src/ change is reviewed there", pr.RULE in first["review_paths"])
    test = base.step_of(first, "test")
    ok &= expect(
        "  its drill, Ruff and Pyright ran, and the undone change turned a drill red",
        {"drill_rule.py", "drill_ruff.py", "drill_pyright.py"} <= set(test["drills"])
        and test["mutation"]["status"] == "pinned",
    )
    ok &= expect("  and its inputs were tried", first.get("tried") == [])
    reviewed = head_of(case)
    commit(case, FRESH, "a second change")
    code, output, second = ship_it(case, pr.claude())
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "the second push reviews only the new commit",
        second.get("since") == reviewed
        and sorted(second["review_paths"]) == sorted(FRESH)
        and subjects(second) == ["a second change"],
    )
    test = base.step_of(second, "test")
    undone = [entry["path"] for entry in test["mutation"]["files"]]
    ok &= expect("  and undoes only the new src/ file", undone == [pr.FRESH])
    ok &= expect("  and runs only its drills", "drill_rule.py" not in test["drills"])
    code, output, _run = ship_it(case, {})
    ok &= base.exits(code, 0, output)
    ok &= expect("a third push without a new commit does nothing", "nothing to push" in output)
    return ok


def drill_stopped(root, origin):
    print(
        "2. a push that stops stays in its range: what it tested is not lost, no finding slips by"
    )
    case = start_case(root, origin, "stopped", {**CHANGE, "tools/range.txt": "red"})
    code, output, first = ship_it(case, pr.claude())
    ok = base.exits(code, 2, output)
    code, output = base.run_ship(
        case, {}, pr.github(), "--resume", first["id"], "--answer", "T1: fix"
    )
    ok &= base.exits(code, 3, output)
    commit(case, {"tools/range.txt": "green"}, "the fix")
    code, output, second = ship_it(case, pr.claude())
    ok &= base.exits(code, 0, output)
    ok &= expect("the review passed, so only the fix is read", subjects(second) == ["the fix"])
    ok &= expect(
        "  but nothing was pushed, so the whole range is tested again",
        second["tested"] == second["base"]
        and "drill_rule.py" in base.step_of(second, "test")["drills"],
    )
    case = start_case(root, origin, "open_finding", CHANGE)
    finding = [{"findings": [base.finding(pr.RULE)]}]
    code, output, first = ship_it(case, pr.claude(review=finding, verify=[base.CONFIRMED]))
    ok &= base.exits(code, 2, output)
    code, output = base.run_ship(
        case, {}, pr.github(), "--resume", first["id"], "--answer", "R1: fix"
    )
    ok &= base.exits(code, 3, output)
    commit(case, SECOND, "something else")
    code, output, second = ship_it(case, pr.claude())
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a finding answered fix leaves its commit unreviewed: both commits are read",
        subjects(second) == ["the change under test", "something else"],
    )
    ok &= expect("  and that round counts for the range", second["fix_rounds"] == 1)
    return ok


def drill_rewritten(root, origin):
    print("3. a rebased branch whose last reviewed commit is gone starts at the merge base again")
    case = start_case(root, origin, "rewritten", CHANGE)
    code, output, _run = ship_it(case, pr.claude())
    ok = base.exits(code, 0, output)
    gone = head_of(case)
    commit(case, SECOND, "the change, reworded", "--amend")
    code, output, run = ship_it(case, {})
    ok &= base.exits(code, 1, output)
    ok &= expect("the pushed branch is not overwritten", "nothing is overwritten" in output)
    base.git(case / "origin.git", "branch", "-D", "feature")
    code, output, run = ship_it(case, pr.claude())
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "it reads the whole branch",
        not run.get("since") and run["tested"] == run["base"] and pr.RULE in run["review_paths"],
    )
    ok &= expect(
        "  and says so",
        gone[:12] + " is no longer in this branch" in output
        and "reviews from the merge base " + run["base"][:12] in output,
    )
    return ok


def drill_merged_main(root, origin):
    print("4. main merged into the branch: main's changes are not reviewed as the branch's")
    case = start_case(root, origin, "merged", CHANGE)
    code, output, _run = ship_it(case, pr.claude())
    ok = base.exits(code, 0, output)
    repo = case / "repo"
    base.git(repo, "checkout", "-q", "main")
    base.git(repo, "reset", "-q", "--hard", "HEAD~1")
    commit(case, {"tools/theirs.py": "THEIRS = 1\n"}, "upstream")
    base.git(repo, "push", "-q", str(case / "origin.git"), "main:main")
    base.git(repo, "checkout", "-q", "feature")
    base.git(repo, "merge", "-q", "--no-edit", "main")
    commit(case, SECOND, "after the merge")
    code, output, run = ship_it(case, pr.claude())
    ok &= base.exits(code, 0, output)
    ok &= expect("only the branch's own commit counts", subjects(run) == ["after the merge"])
    ok &= expect("  and only its file is read", run["review_paths"] == list(SECOND))
    return ok


def tried(words, code):
    return {"case": words, "file": pr.RULE, "code": code}


def drill_covered(root, origin):
    print("5. --pr on a branch whose pushes covered every commit starts no reviewer")
    case = start_case(root, origin, "covered", CHANGE)
    limit = tried("the limit", "import rule\nassert rule.LIMIT == 2")
    children = pr.claude(review=[{"findings": [base.finding(pr.RULE, pr.SECRET)]}])
    children.update({"verify": [base.GONE], "try": [{"cases": [limit]}]})
    code, output, first = ship_it(case, children)
    ok = base.exits(code, 0, output)
    commit(case, SECOND, "a second change")
    code, output, _run = ship_it(case, pr.claude())
    ok &= base.exits(code, 0, output)
    texts = {"pull_request": [pr.TEXT], "pull_request_check": [pr.FINE]}
    code, output, run = ship_it(case, texts, "--pr")
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "the pull request opens, with no stub for a reviewer, verifier or any other child",
        run["status"] == "pr_open" and run["pr_url"] == pr.URL and run["unreviewed"] == [],
    )
    skipped = [step["step"] for step in run["steps"] if step["status"] == "skip"]
    ok &= expect(
        "  the steps the pushes did are skipped",
        skipped == ["review", "verify", "test", "try", "document", "lint"],
    )
    ok &= pr.main_still(case)
    page = pr.page_of(case)
    ok &= expect("  its CI is watched", "green on GitHub, " + base.RUN_URL in page)
    ok &= expect("a finding the first push left open is counted", "AI review: 1**" in page)
    ok &= expect("  and not told", pr.SECRET not in page)
    ok &= expect(
        "a case tried at a push stands, src/ being the same since",
        "**Unusual inputs:** 1 checked, all correct\n" in page and "| Tried | the limit |" in page,
    )
    ok &= expect("the page names the review of the push", "| Reviewer of src/ |" in page)
    ok &= expect("  and no review by the --pr run, the third round", "round 3" not in page)
    print("5b. a case tried before src/ changed again is said to be old")
    old = pr.ship.branch_tries(dict(run, pushes=[first["id"]]), str(case / "repo"))
    ok &= expect("src/ is the same: not marked", "carried" not in old["tried"][0])
    commit(case, {pr.RULE: "# a third note\nLIMIT = 2\n"}, "src/ again")
    old = pr.ship.branch_tries(dict(run, pushes=[first["id"]]), str(case / "repo"))
    ok &= expect("src/ changed: marked", old["tried"][0]["carried"] is True)
    rows = pr.ship.pr_text.tried_rows(old["tried"])
    ok &= expect("  its row says so", "before src/ changed again" in rows[0][0])
    item = dict(old["tried"][0], now="2")
    ok &= expect("  and it is no example of today", pr.ship.table_rows({"tried": [item]})[0] == [])
    return ok


def drill_leftover(root, origin):
    print("6. --pr with commits no push covered names them and reviews only those")
    case = start_case(root, origin, "leftover", CHANGE)
    code, output, _run = ship_it(case, pr.claude())
    ok = base.exits(code, 0, output)
    commit(case, SECOND, "never pushed")
    late = {"pull_request": [{"bugs": [pr.BUG]}]}
    code, output, run = ship_it(case, late, "--pr")
    ok &= base.exits(code, 1, output)
    ok &= expect(
        "the text comes before the review, so a missing one stops the run first",
        "the pull request text has no title" in output,
    )
    ok &= expect(
        "  no review, no push",
        [step["step"] for step in run["steps"]] == ["intent", "rebase"] and not run["pr_head"],
    )
    commit(case, {"tools/second.py": "SECOND = 2\n"}, "a second one")
    late = {"pull_request": [pr.TEXT], "pull_request_check": [{"missing": "none"}]}
    code, output, run = ship_it(case, late, "--pr")
    ok &= base.exits(code, 1, output)
    ok &= expect("the check of the text stops it there too", "lacks missing or differs" in output)
    told = {"pull_request": [dict(pr.TEXT, bugs=[pr.BUG]), pr.TEXT]}
    told["review"] = [{"findings": [base.finding("tools/second.py")]}]
    told["verify"] = [base.CONFIRMED, base.GONE]
    told["fix"] = [{"write": {"tools/second.py": "SECOND = 3\n"}, "summary": "set it to 3"}]
    code, output, run = ship_it(case, pr.claude(**told), "--pr")
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a fix after the text: it is written again, and what the first one raised stays",
        [one["claim"] for one in run["writer_raised"]] == [pr.BUG]
        and pr.ship.pr_text.plain(pr.BUG) in pr.page_of(case),
    )
    ok &= expect("the two commits are named", subjects(run) == ["never pushed", "a second one"])
    ok &= expect("  in the output too", " never pushed\n" in output)
    ok &= expect("  and only their file is reviewed", run["review_paths"] == list(SECOND))
    ok &= expect("the pull request opens", run["status"] == "pr_open")
    return ok


def drill_notes(root, origin):
    print(
        "7. a push whose new commits change only note files is not reviewed, on a branch as on main"
    )
    case = start_case(root, origin, "notes", {**CHANGE, BOUNDARIES: GATE})
    code, output, _run = ship_it(case, pr.claude())
    ok = base.exits(code, 0, output)
    commit(case, {"docs/widget-note.md": "a widget note\n"}, "a widget note")
    code, output, run = ship_it(case, {})
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "code pushed before does not count: no child, drill_boundaries.py alone",
        [step["step"] for step in run["steps"]] == STEPS
        and run["selected"] == ["drill_boundaries.py"],
    )
    ok &= expect("  the branch is pushed, not main", pr.branch_log(case)[0] == "a widget note")
    ok &= pr.main_still(case)
    texts = {"pull_request": [pr.TEXT], "pull_request_check": [pr.FINE]}
    code, output, run = ship_it(case, texts, "--pr")
    ok &= base.exits(code, 0, output)
    ok &= expect("--pr does not review the note either", run["unreviewed"] == [])
    said = [line for line in pr.page_of(case).splitlines() if "pushed as note files only" in line]
    ok &= expect("  and its page says so", len(said) == 1 and "a widget note" in said[0])
    case = start_case(root, origin, "notes_after", {**CHANGE, BOUNDARIES: GATE})
    finding = [{"findings": [base.finding(pr.RULE)]}]
    code, output, first = ship_it(case, pr.claude(review=finding, verify=[base.CONFIRMED]))
    ok &= base.exits(code, 2, output)
    commit(case, {"docs/widget-note.md": "a widget note\n"}, "a widget note")
    code, output, run = ship_it(case, pr.claude())
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a note on top of code no review closed takes the full pipeline",
        "short_path" not in run and pr.RULE in run["review_paths"],
    )
    return ok


DRILLS = (
    drill_second_push,
    drill_stopped,
    drill_rewritten,
    drill_merged_main,
    drill_covered,
    drill_leftover,
    drill_notes,
)


def main():
    root = Path(tempfile.mkdtemp(prefix="project-drill-ship-pushes-"))
    try:
        origin = base.seed_origin(root)
        ok = True
        for drill in DRILLS:
            ok &= drill(root, origin)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
