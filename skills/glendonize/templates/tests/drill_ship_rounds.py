"""Drill for what ends the rounds of a branch in ship.py: after 3 fix rounds of one push range
nothing is fixed without the owner, who may then approve a finding; only a confirmed error stops a run, and a
confirmed warning or info is listed in the run record and the pull request text; from the second
run on the reviewer is told what earlier runs raised. Free and offline: the claude children and gh
are stubs and origin is a bare repo in a temp folder, as in drill_ship_pr.py.

    python tests/drill_ship_rounds.py
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

import drill_ship as base
import drill_ship_pr as pr
import ship
from _drill import expect

LEAF_CLAIM = "VALUE is read twice"
TRUNK_CLAIM = "a blank cell gives price 7"
CHANGE = {**pr.PINNED, base.LEAF: "VALUE = 2\n"}
TRACED = {"confirmed": True, "evidence": pr.RULE + ":2"}
BOTH = [base.finding(pr.RULE, TRUNK_CLAIM), base.finding(base.LEAF, LEAF_CLAIM)]


def start_case(root, origin, name, change):
    case = base.make_case(root, origin, name, change)
    base.git(case / "repo", "checkout", "-q", "-b", "feature")
    return case


def commit(case, text):
    repo = case / "repo"
    base.write(repo, {"tools/round.txt": text})
    base.git(repo, "add", "-A")
    base.git(repo, "commit", "-q", "-m", text)


def pull(case):
    base.git(case / "repo", "pull", "-q", "--ff-only", str(case / "origin.git"), "feature")


def asks_of(case):
    found = sorted((case / "state" / "ship_runs").glob("*.ask.md"))
    return [path.read_text(encoding="utf-8") for path in found]


def ask_of(case, run):
    """The ask file of one run: two runs started in the same second do not sort by their start."""
    path = case / "state" / "ship_runs" / (run["id"] + ".ask.md")
    return path.read_text(encoding="utf-8")


def ship_again(case, children):
    """(exit code, output, record) of a new --pr run of the case's branch."""
    seen = pr.run_ids(case)
    code, output = base.run_ship(case, children, pr.github(), "--pr")
    return code, output, pr.new_record(case, seen)


def answer(case, run, *said):
    args = ["--resume", run["id"]]
    for text in said:
        args += ["--answer", text]
    code, output = base.run_ship(case, pr.claude(), pr.github(), *args)
    path = case / "state" / "ship_runs" / (run["id"] + ".json")
    return code, output, json.loads(path.read_text(encoding="utf-8"))


def add_rounds(case, record, count):
    """Copies of a finished fix round, so the drill does not run the same round three times."""
    for number in range(count):
        copy = dict(record, id=record["id"] + "-copy" + str(number))
        path = case / "state" / "ship_runs" / (copy["id"] + ".json")
        path.write_text(json.dumps(copy), encoding="utf-8")


def page_text(case, run):
    path = case / "state" / "ship_runs" / (run["id"] + ".pr.md")
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def drill_limit(root, origin):
    print("1. three fix rounds as before, then the owner decides and may approve")
    case = start_case(root, origin, "limit", CHANGE)
    trunk = pr.claude(review=[{"findings": BOTH[:1]}], verify=[TRACED])
    code, output, run = ship_again(case, trunk)
    ok = base.exits(code, 2, output)
    ok &= expect(
        "round 1 offers no approve", "approve" not in asks_of(case)[0] and run["fix_rounds"] == 0
    )
    ok &= expect(
        "  and tells the session to answer it without the owner",
        "Fix round 1 of 3: the session answers fix" in asks_of(case)[0],
    )
    code, output, run = answer(case, run, "R1: approve")
    ok &= base.exits(code, 2, output)
    ok &= expect(
        "approve is refused there and the run still asks",
        "cannot be approved" in output and run["status"] == "asking" and run["answers"] == [],
    )
    code, output, first = answer(case, run, "R1: fix")
    ok &= base.exits(code, 3, output)

    add_rounds(case, first, 1)
    commit(case, "round 3")
    fixes = [{"write": {base.LEAF: "VALUE = 3\n"}, "summary": "read VALUE once"}]
    leaf = {"review": [{"findings": BOTH[1:]}], "verify": [base.CONFIRMED, base.GONE]}
    code, output, run = ship_again(case, pr.claude(**leaf, fix=fixes))
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "the third round still fixes a leaf finding by itself",
        run["fix_rounds"] == 2 and run["findings"][0]["outcome"] == "fixed",
    )
    pull(case)

    commit(case, "the next range")
    seen = pr.run_ids(case)
    code, output = base.run_ship(case, trunk, pr.github(), "--pr")
    fresh = pr.new_record(case, seen)
    ok &= base.exits(code, 2, output)
    ok &= expect(
        "that run reached GitHub, so the next range starts at round 0 again",
        fresh["fix_rounds"] == 0 and "approve" not in ask_of(case, fresh),
    )
    code, output, fresh = answer(case, fresh, "R1: fix")
    ok &= base.exits(code, 3, output)
    add_rounds(case, fresh, 2)
    commit(case, "round 4")
    both = pr.claude(review=[{"findings": BOTH}], verify=[TRACED, base.CONFIRMED])
    code, output, run = ship_again(case, dict(both, fix=fixes))
    ok &= base.exits(code, 2, output)
    ok &= expect(
        "the three stopped runs of this range count, the ones before it do not",
        run["fix_rounds"] == 3,
    )
    ok &= expect(
        "the fourth run fixes nothing: both findings go to the owner",
        [ask["kind"] for ask in run["asks"]] == ["main_defect", "limit_defect"]
        and "attempts" not in run["findings"][1],
    )
    text = ask_of(case, run)
    ok &= expect("the ask file offers approve for each", text.count("  - approve: ") == 2)
    ok &= expect(
        "  and says that only the owner gives it",
        "The owner answers every finding below" in text
        and "the pipeline or an agent never gives it on its own" in text,
    )

    print("2. an approved finding stops nothing and stays listed as open")
    code, output, run = answer(case, run, "R1: approve", "R2: approve")
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "the pull request opens, the record keeps both as approved",
        run["status"] == "pr_open"
        and [found.get("outcome") for found in run["findings"]] == ["approved", "approved"],
    )
    page = page_text(case, run)
    ok &= expect("the page counts them as open", "AI review: 2**" in page)
    ok &= expect(
        "  and names them, folded",
        "- error, approved by the owner as it is, `src/rule.py:1`: " + TRUNK_CLAIM in page
        and TRUNK_CLAIM not in pr.visible(page),
    )
    pull(case)
    commit(case, "round 5")
    code, output, later = ship_again(case, pr.claude())
    ok &= base.exits(code, 0, output)
    page = page_text(case, later)
    ok &= expect(
        "a later run's page still lists them, with the run that raised them",
        "AI review: 2**" in page
        and TRUNK_CLAIM + " (from run " + run["id"] + ", not looked at again since)" in page,
    )
    return ok


def drill_try_limit():
    print("3. a crash of the try step can be approved after the limit, and is not run again")
    case = {"id": "TRY1", "file": pr.RULE, "line": 0, "claim": "c", "verdict": TRACED}
    ask = ship.finding_ask({"fix_rounds": 3}, case, "try_defect")
    early = ship.finding_ask({"fix_rounds": 2}, case, "try_defect")
    ok = expect(
        "approve is offered in the fourth run only",
        "approve: " in ship.option_lines(ask) and "approve: " not in ship.option_lines(early),
    )
    tried = {"case": "None", "code": "x", "file": pr.RULE, "ok": False, "finding": "TRY1"}
    run = {"findings": [case], "tried": [dict(tried)], "try_cases": [tried]}
    given = {"action": "approve", "text": "approve"}
    ship.approve_finding(run, ask, given)
    run["answers"] = [{"ask": ask, "answer": given}]
    again = pr.patched({"latest_try_run": lambda _run: run}, ship.earlier_tries, {})
    ok &= expect(
        "approved, it stays open and the next run does not ask about it again",
        case["outcome"] == "approved" and run["tried"][0]["dismissed"] == "approve" and not again,
    )
    return ok


def said(item, severity, why):
    return dict(item, severity=severity, severity_why=why)


def drill_warnings(root, origin):
    print("5. a confirmed warning or info stops nothing, is fixed by nobody and is listed")
    case = start_case(root, origin, "warnings", CHANGE)
    found = [said(BOTH[0], "warning", "it only crashes"), said(BOTH[1], "info", "a remark")]
    verdicts = [said(TRACED, "warning", "w"), said(base.CONFIRMED, "info", "i")]
    crash = {"case": "a list", "file": pr.RULE, "code": "raise TypeError('no list')"}
    children = pr.claude(review=[{"findings": found}], **{"try": [{"cases": [crash]}]})
    children["verify"] = [*verdicts, said(TRACED, "warning", "malformed input")]
    code, output, run = ship_again(case, children)
    ok = base.exits(code, 0, output)
    kept = [(one["id"], one.get("outcome"), one["severity"]) for one in run["findings"]]
    want = [("R1", "open", "warning"), ("R2", "open", "info"), ("TRY1", "open", "warning")]
    ok &= expect("the run record lists each as open, with its severity", kept == want)
    ok &= expect(
        "no ask file and no word of them in the output",
        not asks_of(case) and TRUNK_CLAIM not in output and LEAF_CLAIM not in output,
    )
    page = page_text(case, run)
    ok &= expect(
        "the page lists them with their severity and counts them",
        "- warning, `src/rule.py:1`: " + TRUNK_CLAIM in page
        and "- info, `tools/tool.py:1`: " + LEAF_CLAIM in page
        and "- warning, `src/rule.py:0`: The try step ran" in page
        and "AI review: 3**" in page,
    )
    pull(case)
    commit(case, "round 2")
    children = pr.claude(verify=[said(TRACED, "warning", "malformed input")])
    code, output, later = ship_again(case, children)
    ok &= base.exits(code, 0, output)
    page = page_text(case, later)
    ok &= expect("the next run read only the new commit", bool(later.get("since")))
    ok &= expect(
        "  and its page lists the three once each, the crash from its own second run",
        "AI review: 3**" in page
        and [page.count(TRUNK_CLAIM), page.count(LEAF_CLAIM)] == [1, 1]
        and page.count("The try step ran") == 1
        and page.count("(from run " + run["id"]) == 2,
    )
    return ok


def drill_errors(root, origin):
    print("6. a severity nobody stated counts as error, and the higher of two counts")
    ok = True
    for name, mine, theirs in (
        ("unstated", {}, {"severity": "warning"}),
        ("raised", {"severity": "warning"}, {"severity": "error"}),
    ):
        case = start_case(root, origin, name, CHANGE)
        children = pr.claude(review=[{"findings": [dict(BOTH[0], **mine)]}])
        children["verify"] = [dict(TRACED, **theirs)]
        code, output, run = ship_again(case, children)
        ok &= base.exits(code, 2, output)
        ok &= expect(name + ": it stops as error", run["findings"][0]["severity"] == "error")
        ok &= expect("  and the ask file says so", "- severity: error (" in asks_of(case)[0])
    for mine, theirs, want in (
        ("error", "info", "error"),
        ("info", "warning", "warning"),
        ("warning", None, "error"),
        ("warning", "critical", "error"),
        (None, "info", "info"),
    ):
        verdict = dict(ship.second_review.stated_severity({"severity": theirs}), confirmed=True)
        finding: dict = {"verdict": verdict}
        if mine:
            finding["severity"] = mine
        stops = ship.weigh(finding)
        label = str(mine) + " and " + str(theirs) + " give " + want
        ok &= expect(label, finding["severity"] == want and stops == (want == "error"))
    asked = ship.brief("review.md") + ship.brief("verify.md")
    ok &= expect("both prompts ask for it", asked.count('"severity": "error" | "warning"') == 2)
    return ok


def chain(root, runs, **more):
    """The ids earlier_runs keeps; a commit sorts below the ones built on it: 1 before 2."""
    folder = Path(tempfile.mkdtemp(dir=root)) / "ship_runs"
    folder.mkdir()
    for number, entry in enumerate(runs):
        entry = dict({"id": "r" + str(number), "started": str(number)}, **entry)
        (folder / (entry["id"] + ".json")).write_text(json.dumps(entry), encoding="utf-8")
    run = {"id": "now", "state": str(folder.parent), "head": "5", "base": "0"}
    older = {"is_ancestor": lambda _work, one, two: one.isdigit() and one <= two}
    found = pr.patched(older, ship.earlier_runs, dict(run, **more), ".")
    return [entry["id"] for entry in found]


def drill_chain(root):
    print("4. which earlier runs belong to a branch")
    mine = {"pr_branch": "feature", "head": "3"}
    runs = [mine, dict(mine, pr_branch="other"), {"branch": "feature", "head": "x"}]
    ok = expect(
        "the branch's own by name, an amended commit included, no other branch's",
        chain(root, runs, branch="feature") == ["r0", "r2"],
    )
    ok &= expect(
        "a run whose commit origin/main holds is over",
        chain(root, [mine, dict(mine, head="4")], branch="feature", base="3") == ["r1"],
    )
    runs = [{"head": "1"}, {"head": "2", "landed": "a"}, {"head": "3"}, {"head": "x"}, mine]
    ok &= expect(
        "on main: only commits this one builds on, after the last one that landed",
        chain(root, runs) == ["r2"],
    )
    return ok


def prompts(case, run):
    """The review prompt of a finished run, as Claude and as a chosen program get it."""
    work = str(case / "repo")
    seen = []

    def child(_role, prompt, _work):
        seen.append(prompt)
        return {"findings": [dict(BOTH[0], in_fix=True)]}

    def program(prompt, _changed, _work, _found):
        seen.append(prompt)
        return ship.second_review.outcome("copilot", "m", "not today")

    kept = (ship.second_review.review, ship.second_review.settings)
    ship.second_review.review = program
    ship.second_review.settings = lambda _root: {"reviewer": "copilot", "model": "m"}
    try:
        again = dict(run, since=None)
        pr.patched({"call_child": child}, ship.step_review, again, work)
    finally:
        ship.second_review.review, ship.second_review.settings = kept
    return seen, list(again["findings"] or [])


def drill_memory(root, origin):
    print("7. from the second run on the reviewer reads what earlier runs raised and the answers")
    case = start_case(root, origin, "memory", CHANGE)
    asked = [*BOTH, dict(BOTH[1], claim="is " + "x" * 400 + " needed?", kind="question")]
    children = pr.claude(review=[{"findings": asked}])
    children["verify"] = [TRACED, base.CONFIRMED, base.GONE]
    children["fix"] = [{"write": {base.LEAF: "VALUE = 3\n"}, "summary": "read VALUE once"}]
    code, output, run = ship_again(case, children)
    ok = base.exits(code, 2, output)
    first, _found = prompts(case, run)
    ok &= expect(
        "the first run's prompt holds no list",
        len(first) == 2 and not any("earlier runs of this branch" in text for text in first),
    )
    code, output, run = answer(case, run, "R1: fix")
    ok &= base.exits(code, 3, output)
    picked = run["kept_commits"][0].split(" ")[0]
    repo = case / "repo"
    base.git(repo, "merge", "-q", "--ff-only", picked)
    base.write(repo, {pr.RULE: "# another note\nLIMIT = 2\n"})
    base.git(repo, "commit", "-q", "-am", "the blank cell gives null")
    fix = base.git(repo, "rev-parse", "--short", "HEAD")
    code, output, later = ship_again(case, pr.claude())
    ok &= base.exits(code, 0, output)
    texts, found = prompts(case, later)
    ok &= expect(
        "the chosen program and Claude get one and the same prompt",
        len(texts) == 2 and len(set(texts)) == 1,
    )
    text = texts[0]
    ok &= expect(
        "a src/ finding answered fix names the commit that touched its file since",
        "- run 1 R1, src/rule.py: " + TRUNK_CLAIM + " -> answered fix; commits since then that "
        "touch the file: " + fix + "\n" in text,
    )
    ok &= expect(
        "a finding the fixer fixed names its commit",
        "- run 1 R2, tools/tool.py: " + LEAF_CLAIM + " -> fixed in " + picked[:9] + "\n" in text,
    )
    ok &= expect(
        "a long claim is one short line",
        "x" * 150 in text and "x" * 200 not in text and "... -> a question, left open\n" in text,
    )
    ok &= expect(
        "the instruction stands above the list",
        "Do not raise a variation of a\nfinding already answered, unless it is an" in text
        and "whether it sits in\ncode an earlier fix added" in text,
    )
    ok &= expect("the record keeps where a new finding sits", found[0]["in_fix"] is True)
    entry: dict = {"head": "0" * 40, "answers": []}
    left = {"outcome": "open", "severity": "warning"}
    for number, (action, more, want) in enumerate(
        (
            ("answered", {}, "not a defect because Y"),
            ("drop", {}, "dropped"),
            ("approve", {"outcome": "approved"}, "approved by the owner as it is"),
            ("", {"outcome": "refuted"}, "not a defect: refuted by the verifier"),
            ("", {"outcome": "not_a_defect", "not_a_defect": "Z"}, "not a defect: Z"),
            ("", dict(left, verdict={"confirmed": True}), "left open, warning"),
            ("", dict(left, verdict={"confirmed": False}), "left open, not confirmed"),
            ("", {}, "not answered"),
        )
    ):
        name = "R" + str(number)
        if action:
            given = {"action": action, "text": "not a defect because Y"}
            entry["answers"].append({"ask": {"id": name}, "answer": given})
        words = ship.answer_words(entry, dict(BOTH[0], id=name, **more), str(repo))
        ok &= expect("  " + want, words == want)
    return ok


PIPELINE = (drill_limit, drill_warnings, drill_errors, drill_memory)


def main():
    root = Path(tempfile.mkdtemp(prefix="project-drill-ship-rounds-"))
    try:
        origin = base.seed_origin(root)
        ok = True
        for drill in PIPELINE:
            ok &= drill(root, origin)
        ok &= drill_try_limit()
        ok &= drill_chain(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
