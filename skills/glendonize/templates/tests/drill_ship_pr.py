"""Drill for ship.py --pr: the branch is pushed, origin/main never moves, a pull request
opens only after green checks, and its text carries the facts of the run. Free and offline: the
claude children and gh are stubs and origin is a bare repo in a temp folder, as in drill_ship.py.

    python tests/drill_ship_pr.py
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import drill_ship as base
import ship
from _drill import expect
import drill_pr_text as pr_page
from drill_pr_text import ANSWER

URL = "https://example.invalid/pull/7"
RULE = "src/rule.py"
FLOW = {".github/workflows/verify.yml": "run: ship.py --revert-check\n"}
RULE_DRILL = (
    "import pathlib, sys\n"
    "sys.path.insert(0, 'src')\n"
    "import rule\n"
    "print('ok' if rule.LIMIT == 2 else 'FAIL'); sys.exit(0 if rule.LIMIT == 2 else 1)\n"
)
PINNED = {RULE: "# a note\nLIMIT = 2\n", "tests/drill_rule.py": RULE_DRILL, **FLOW}
UNPINNED = {RULE: "# a note\nLIMIT = 2\n", **FLOW}
LEAF = {base.LEAF: "VALUE = 2\n"}
FINE = {"missing": [], "differs": []}
TEXT = dict(ANSWER, shown_by="tests/drill_tool.py")
SECRET = "the limit is read from the wrong row"
NOT_STARTED = {"run list": [[]]}
FRESH = "src/fresh.py"
FRESH_DRILL = RULE_DRILL.replace("rule", "fresh")
BUG = "the limit is compared with < where <= was meant"

ODD = {
    "changes": ["one", "two", "three", "four"],
    "after": "flowchart  LR",
    "risk": "",
    "questions": [{"case": "x", "output": "y", "question": "Is the float right?"}],
    "also_read": [{"file": base.LEAF}],
    "you_decide": "one line, no list",
}


def claude(**more):
    answers: dict[str, list] = {"review": [{"findings": []}], "document": [base.NO_GAPS]}
    answers["try"] = [{"cases": []}]
    # Written before the review, and once more when the pipeline added a fix commit after it.
    answers.update({"pull_request": [TEXT, TEXT], "pull_request_check": [FINE, FINE]})
    answers.update(more)
    return answers


def github(**more):
    answers = {"run list": [base.GREEN], "pr list": [[]], "pr create": [URL + "\n"]}
    for key, value in more.items():
        answers[key.replace("_", " ")] = value
    return answers


def open_pr(body):
    return [[{"url": URL, "body": body}]]


OPEN_FINDINGS = {
    "review": [
        {"findings": [base.finding(RULE, SECRET), dict(base.finding(RULE), kind="question")]}
    ],
    "verify": [base.GONE],
}
OURS = "old text\n" + ship.pr_text.MARK + "\nmy verdict: this is fine\n"
RED_VIEW = [{"jobs": [{"steps": [{"name": "x"}]}]}, "FAIL  drill_tool.py"]
DIFFERS = {"missing": [], "differs": ["box b does not exist"]}
ADDS = {"missing": [{"file": base.LEAF, "line": 1, "why": "it costs money"}], "differs": []}

NOTE = "docs/DECISIONS.md"
OLD_NOTE = "## D-" + "001 — the old words\n"
NEW_NOTE = "## D-" + "001 — the new words\n\n\n\n\n\n## D-" + "002 — theirs\n"

CASES = {
    "opens": (PINNED, claude(**OPEN_FINDINGS), github()),
    "reused": (LEAF, claude(), github(pr_list=open_pr(OURS), pr_edit=[""])),
    "by_hand": (LEAF, claude(), github(pr_list=open_pr("written by a person"))),
    "edit_fails": (
        LEAF,
        claude(),
        github(pr_list=open_pr(OURS), pr_edit=[{"gh_error": "no connection"}]),
    ),
    "red": (base.TRUNK_CHANGE, claude(), {"run list": [base.RED], "run view": RED_VIEW}),
    "other_commits": (LEAF, {}, {}),
    "conflict": (base.TRUNK_CHANGE, {}, {}),
    "main_moved": (LEAF, claude(), github()),
    "local_pinned": (PINNED, claude(), github(run_list=[[]])),
    "local_unpinned": (UNPINNED, claude(), NOT_STARTED),
    "main_reworded": (LEAF, claude(), github()),
    "moved": ({"tools/moved.py": base.SEED[RULE], **FLOW}, claude(), github()),
    "mixed": (PINNED, claude(), github(run_list=[[]])),
    "mixed_import": (
        {**PINNED, RULE: "# a note\nfrom plain import WORD\n\nLIMIT = WORD + 1\n"},
        claude(),
        github(run_list=[[]]),
    ),
    "data": ({**PINNED, "src/größe.json": "{}\n"}, claude(), github()),
    "no_notes_look": (LEAF, claude(document=[]), github()),
    "bare_yes": (
        LEAF,
        claude(review=[base.defect(base.LEAF)], verify=[base.BARE]),
        github(),
    ),
    "meaning": (
        LEAF,
        claude(
            pull_request=[dict(TEXT, new_meanings=[{"meaning": "empty is open"}]), TEXT],
            pull_request_check=[DIFFERS, FINE],
        ),
        github(),
    ),
    "frontend": ({"frontend/größe.txt": "x\n"}, claude(), github()),
    "id_taken": ({NOTE: OLD_NOTE + "## D-" + "002 — ours\n"}, {}, {}),
    "differs": (
        LEAF,
        claude(pull_request=[TEXT, TEXT], pull_request_check=[DIFFERS, DIFFERS]),
        github(),
    ),
    "adds": (LEAF, claude(pull_request_check=[ADDS]), github()),
    "old_flow": ({RULE: PINNED[RULE]}, claude(), github()),
    "new_file": (
        {FRESH: "LIMIT = 2\n", "tests/drill_fresh.py": FRESH_DRILL, **FLOW},
        claude(),
        github(),
    ),
    "bug": (LEAF, claude(pull_request=[dict(TEXT, bugs=[BUG])]), github()),
    "bug_once": (
        LEAF,
        claude(pull_request=[dict(TEXT, bugs=[BUG]), TEXT], pull_request_check=[DIFFERS, FINE]),
        github(),
    ),
    "odd": (LEAF, claude(pull_request=[dict(TEXT, **ODD)]), github()),
    "no_text": (LEAF, claude(pull_request=[{"bugs": [BUG]}]), github()),
}


def run_case(root, origin, name):
    change, children, gh = CASES[name]
    case = base.make_case(root, origin, name, change)
    repo = case / "repo"
    base.git(repo, "checkout", "-q", "-b", "feature")
    bare = case / "origin.git"
    if name in ("mixed", "mixed_import"):
        base.git(repo, "reset", "-q", "--soft", "HEAD~1")
        base.write(repo, {"src/plain.py": "WORD = 1\n"})
        base.git(repo, "add", "src/plain.py")
        base.git(repo, "commit", "-q", "-m", "no drill: one word", "--", "src/plain.py")
        base.git(repo, "commit", "-q", "-m", "the change under test")
    if name == "moved":
        base.git(repo, "rm", "-q", RULE)
        base.git(repo, "commit", "-q", "--amend", "--no-edit")
    if name == "other_commits":
        other = base.git(repo, "commit-tree", "HEAD~1^{tree}", "-p", "HEAD~1", "-m", "theirs")
        base.git(repo, "push", "-q", str(bare), other + ":refs/heads/feature")
    if name == "main_moved":
        other = base.git(repo, "commit-tree", "HEAD~1^{tree}", "-p", "HEAD~1", "-m", "upstream")
        base.git(repo, "push", "-q", str(bare), other + ":refs/heads/main")
    if name in ("main_reworded", "id_taken"):
        base.git(repo, "checkout", "-q", "main")
        base.git(repo, "reset", "-q", "--hard", "HEAD~1")
        base.write(repo, {NOTE: OLD_NOTE})
        base.git(repo, "add", "-A")
        base.git(repo, "commit", "-q", "-m", "a decision")
        base.git(repo, "checkout", "-q", "-B", "feature")
        base.write(repo, change)
        base.git(repo, "commit", "-q", "-am", "the change under test")
        base.git(repo, "checkout", "-q", "main")
        theirs = NEW_NOTE if name == "main_reworded" else "## D-" + "002 — theirs\n" + OLD_NOTE
        base.write(repo, {NOTE: theirs})
        base.git(repo, "commit", "-q", "-am", "upstream")
        base.git(repo, "push", "-q", str(bare), "main:main")
        base.git(repo, "checkout", "-q", "feature")
    code, output = base.run_ship(case, children, gh, "--pr")
    again = None
    if name == "red" and code == 2:
        run_id = base.record(case)["id"]
        again = base.run_ship(case, {}, gh, "--resume", run_id, "--answer", "C1: drop")
    if name == "bug":
        record = dict(base.record(case), status="failed", current="pull_request")
        record["writer_bugs"] = {"commit": record.get("pr_head"), "bugs": [BUG]}
        path = case / "state" / "ship_runs" / (record["id"] + ".json")
        path.write_text(json.dumps(record), encoding="utf-8")
        page = page_of(case)
        again = (record, page, base.run_ship(case, claude(), github(), "--pr"))
    if name == "edit_fails" and code == 1:
        gh = github(pr_list=open_pr(OURS), pr_edit=[""])
        again = base.run_ship(case, claude(), gh, "--resume", base.record(case)["id"])
    return case, code, output, again


def run_ids(case):
    found = []
    for path in (case / "state" / "ship_runs").glob("*.json"):
        found.append(path.stem)
    return found


def new_record(case, seen):
    """The record of the one run started after seen was taken: two runs started in the same second
    do not sort by when they started."""
    for path in (case / "state" / "ship_runs").glob("*.json"):
        if path.stem not in seen:
            return json.loads(path.read_text(encoding="utf-8"))
    return {}


def page_of(case):
    found = sorted((case / "state" / "ship_runs").glob("*.pr.md"))
    return found[-1].read_text(encoding="utf-8") if found else ""


def main_still(case, tip="seed"):
    return expect("origin/main did not move", base.origin_log(case)[0] == tip)


def branch_log(case):
    return base.git(case / "origin.git", "log", "--format=%s", "feature").splitlines()


def drill_opens(done):
    print("1. green checks: the branch is pushed and the pull request opens")
    case, code, output, _ = done["opens"]
    ok = base.exits(code, 0, output)
    run = base.record(case)
    page = page_of(case)
    ok &= main_still(case)
    ok &= expect("the branch holds the change", "the change under test" in branch_log(case))
    ok &= expect("a fix commit on top is announced", "git pull --ff-only" in output)
    ok &= expect("pr_open, never landed", run["status"] == "pr_open" and run["landed"] is None)
    ok &= expect("the address is kept and printed", run["pr_url"] == URL and URL in output)
    ok &= expect("the log line names it", base.log_entries(case)[-1].get("pr") == URL)
    ok &= expect("no drill ran here", base.step_of(run, "test")["status"] == "skip")
    print("2. open findings: the number stands in the text, what they say does not")
    ok &= expect("a refuted src/ finding and a question count", "AI review: 2**" in page)
    ok &= expect("their content is not in the text", SECRET not in page and page != "")
    print("3. the proof comes from the run")
    head = run["pr_head"][:12]
    ok &= expect(
        "the suite with its commit", "| All tests | commit " + head + " | green on GitHub |" in page
    )
    ok &= expect(
        "the named drill exists",
        "| The test that shows it works | `tests/drill_tool.py` | green in that run |" in page,
    )
    ok &= expect(
        "the undone change",
        "| The change undone, a test must fail | `src/rule.py` | undone, and a test failed |"
        in page,
    )
    proof = page.split("## Proof", 1)[-1].split("**Open findings", 1)[0]
    ok &= expect("Proof holds only checks that ran", "NOT" not in proof and "not run" not in proof)
    ok &= expect("the proven piece is skipped", "`src/rule.py" not in page.split("## Proof")[0])
    ok &= expect("the changed workflow is read", "`.github/workflows/verify.yml:1`" in page)
    ok &= expect("the unreviewed fix commit is named", "NOT reviewed, made by the pipeline" in page)
    undone = "- The change undone, a test must fail: not undone: "
    for name, want in (
        ("moved", undone + "`src/rule.py`\n"),
        ("mixed", undone + "`src/plain.py` (its commit says no drill:)\n"),
        ("mixed", "| `src/rule.py` | undone, and a test failed |"),
        ("mixed_import", "| `src/rule.py` | undone, and a test failed |"),
        ("mixed_import", undone + "`src/plain.py`"),
        ("mixed", ". `src/plain.py:1`: new code"),
        ("data", undone + "`src/größe.json`\n"),
        ("data", "| `src/rule.py` | undone, and a test failed |"),
        ("no_notes_look", "- The notes still match the code: not checked: "),
        ("bare_yes", "AI review: 1**"),
        ("meaning", "0 lines in 0 places and 1 new meaning**"),
        ("new_file", "| `src/fresh.py` | a new file: it was removed and a test failed. That does"),
        ("new_file", "does not show the test checks what the file does |"),
    ):
        _case, code, output, _ = done[name]
        ok &= base.exits(code, 0, output)
        ok &= expect(name + " is told as it is", want in page_of(_case))
        skipped = page_of(_case).split("## Risk", 1)[-1]
        if want.startswith("- "):
            ok &= expect("  and outside Proof, under Risk", want in skipped)
    ok &= expect("no word about a frontend", "The checks of frontend/" not in page)
    _case, code, output, _ = done["frontend"]
    ok &= expect(
        "a frontend change says its checks did not run, under Risk",
        "- The checks of frontend/: not run: --pr does not run them"
        in page_of(_case).split("## Risk", 1)[-1],
    )
    _case, code, output, _ = done["old_flow"]
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a branch whose workflow has no undo step claims none, so the piece is read",
        "- The change undone, a test must fail: not run: the branch's verify.yml has no such step"
        in page_of(_case)
        and "1. `src/rule.py" in page_of(_case),
    )
    return ok


def raised_of(page):
    """The part of the page under the heading of what the writer raised."""
    return page.split(ship.pr_text.RAISED, 1)[-1].split("\n## ", 1)[0] if page else ""


def drill_writer(done):
    print("3b. a bug the writer of the text names never stops the run: the pull request opens")
    _case, code, output, again = done["bug"]
    ok = base.exits(code, 0, output)
    record, page, fresh = again
    ok &= expect("the pull request is open", record.get("pr_url") == URL and URL in output)
    ok &= expect(
        "the text holds the bug under its own heading",
        ship.pr_text.RAISED in page and ship.pr_text.plain(BUG) in raised_of(page),
    )
    ok &= expect(
        "the run file holds it as a warning",
        record.get("writer_raised") == [{"severity": "warning", "claim": BUG}],
    )
    ok &= expect("it is no open finding of the review", "AI review: 0**" in page)
    ok &= expect("nothing raised, no heading", ship.pr_text.RAISED not in page_of(done["opens"][0]))
    code, output = fresh
    ok &= base.exits(code, 0, output)
    ok &= expect("a run the old rule stopped does not block a new one on its commit", URL in output)
    _case, code, output, _ = done["bug_once"]
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a bug only the first attempt named stands too",
        ship.pr_text.plain(BUG) in raised_of(page_of(_case)),
    )
    _case, code, output, _ = done["odd"]
    ok &= base.exits(code, 0, output)
    said = raised_of(page_of(_case))
    for part in ("a further change: four", "after graph", "no risk", "technical word", "no line"):
        ok &= expect("an odd part is told, not a stop: " + part, part in said)
    _case, code, output, _ = done["no_text"]
    ok &= base.exits(code, 1, output)
    ok &= expect(
        "no text still fails the run, in plain words",
        "the pull request text has no title" in output and not page_of(_case),
    )
    return ok


def drill_settled():
    print("3c. the writer is given what was answered to the findings, and told not to raise it")
    folder = Path(tempfile.mkdtemp(prefix="project-drill-settled-"))

    def given(claim, action, text):
        ask = {"id": "R1", "file": RULE, "claim": claim}
        return {"ask": ask, "answer": {"action": action, "text": text}}

    earlier = {"id": "r0", "answers": [given("the first claim", "approve", "approve")]}
    (folder / "r0.json").write_text(json.dumps(earlier), encoding="utf-8")
    words = "not a defect because the scale is printed"
    run = {"id": "r1", "earlier": ["r0"]}
    run["answers"] = [given(BUG, "answered", words), given("the fixed claim", "fix", "fix")]
    prompts = []

    def child(role, prompt, _work):
        if role == "pull_request":
            prompts.append(prompt)
        return dict(TEXT if role == "pull_request" else FINE)

    try:
        fixed = dict(page_fakes(child), runs_dir=lambda _run: folder)
        patched(fixed, ship.pull_request_page, run, ".")
        patched(fixed, ship.pull_request_page, {"id": "r2"}, ".")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    line = "- " + RULE + ": "
    ok = expect("an approval of an earlier run", line + "the first claim -> approve" in prompts[0])
    ok &= expect("a 'not a defect' with its words", line + BUG + " -> " + words in prompts[0])
    ok &= expect("told not to raise them again", "do not raise them again:" in prompts[0])
    ok &= expect("one answered fix is not settled", "the fixed claim" not in prompts[0])
    ok &= expect("nothing answered, nothing told", "do not raise them again:" not in prompts[1])
    return ok


def drill_reuse(done):
    print("4. the open pull request of the branch is reused")
    case, code, output, _ = done["reused"]
    page = page_of(case)
    ok = base.exits(code, 0, output)
    ok &= expect(
        "Proof links the green CI run ship.py watched",
        "- **All tests:** green on GitHub, " + base.RUN_URL + "\n" in page,
    )
    ok &= expect("its address is recorded", base.record(case)["pr_url"] == URL)
    ok &= expect("the words below the mark stay", page.rstrip().endswith("this is fine"))
    ok &= expect("the old text is gone", "old text" not in page and "## Proof" in page)
    case, code, output, _ = done["by_hand"]
    ok &= base.exits(code, 0, output)
    ok &= expect("a text a person wrote is left alone", "left as it is" in output)
    print("5. gh fails at the pull request: the run resumes there, nothing is pushed twice")
    case, code, output, again = done["edit_fails"]
    ok &= base.exits(code, 1, output)
    ok &= base.exits(again[0] if again else None, 0, again[1] if again else "")
    run = base.record(case)
    pushes = [step for step in run["steps"] if step["step"] == "push"]
    ok &= expect("pr_open with one push", run["status"] == "pr_open" and len(pushes) == 1)
    return ok


def drill_red(done):
    print("6. red checks: no pull request, whatever the answer is")
    case, code, output, again = done["red"]
    ok = base.exits(code, 2, output)
    asks = list((case / "state" / "ship_runs").glob("*.ask.md"))
    text = asks[0].read_text(encoding="utf-8") if asks else ""
    ok &= expect(
        "the ask says the commit is on the branch, not on origin/main",
        "on the branch feature" in text and "on origin/main" not in text,
    )
    ok &= base.exits(again[0] if again else None, 3, again[1] if again else "")
    run = base.record(case)
    ok &= expect(
        "pr_ci_red without a pull request", run["status"] == "pr_ci_red" and not run["pr_url"]
    )
    ok &= main_still(case)
    misses = [entry for entry in base.log_entries(case) if entry["kind"] == "selection_miss"]
    ok &= expect("no drill was selected here, so none is logged as missed", misses == [])
    print("7. GitHub starts no run: the same checks are made here")
    case, code, output, _ = done["local_pinned"]
    ok &= base.exits(code, 0, output)
    ok &= expect("the text says where they ran", "| green on the laptop; " in page_of(case))
    case, code, output, _ = done["local_unpinned"]
    ok &= base.exits(code, 2, output)
    ok &= expect("a src/ change no test holds opens none", not base.record(case)["pr_url"])
    return ok


def drill_branch(done):
    print("8. the branch is never overwritten and never rewritten")
    case, code, output, _ = done["other_commits"]
    ok = base.exits(code, 1, output)
    ok &= expect("the other commit is still the tip", branch_log(case)[0] == "theirs")
    ok &= expect("refused by name, before the review", "feature on GitHub holds commits" in output)
    case, code, output, _ = done["conflict"]
    ok &= base.exits(code, 1, output)
    ok &= expect("a conflict with main too", "conflicts with origin/main" in output)
    case, code, output, _ = done["main_reworded"]
    ok &= base.exits(code, 0, output)
    ok &= expect("a decision main reworded is no clash", base.record(case)["status"] == "pr_open")
    case, code, output, _ = done["id_taken"]
    ok &= base.exits(code, 2, output)
    asks = base.record(case)["asks"]
    ok &= expect("an id both sides added is", [ask["kind"] for ask in asks] == ["id_collision"])
    case, code, output, _ = done["main_moved"]
    ok &= base.exits(code, 0, output)
    head = base.git(case / "repo", "rev-parse", "feature")
    ok &= expect("main moved: the pushed commit is the same", base.record(case)["pr_head"] == head)
    ok &= main_still(case, "upstream")
    repo = case / "repo"
    base.write(repo, {base.LEAF: "VALUE = 3\n"})
    base.git(repo, "commit", "-q", "-am", "a second round")
    gh = github(pr_list=open_pr(OURS), pr_edit=[""])
    code, output = base.run_ship(case, claude(), gh, "--pr")
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a second round goes on top",
        branch_log(case)[:2] == ["a second round", "the change under test"],
    )
    return ok


def drill_overtaken():
    print("6b. a run whose branch got a newer commit does not leave its own text as the last word")
    kept = {}
    names = ("tip_on_github", "pull_request_page", "open_pull_request", "gh", "runs_dir")
    for name in names:
        kept[name] = getattr(ship, name)
    ok = True
    page = "green for aaaa\n\n" + ship.pr_text.MARK + "\n"
    for label, tips, before, want in (
        ("pushed before the text is created", ["bbbb"], None, []),
        ("pushed before the text is edited", ["bbbb"], page, []),
        ("pushed while it is created", ["aaaa", "bbbb"], None, ["create", "edit"]),
        ("pushed while it is edited", ["aaaa", "bbbb"], page, ["edit", "edit"]),
    ):
        folder = tempfile.mkdtemp(prefix="project-drill-overtaken-")
        state = {"body": before, "calls": [], "tips": list(tips)}

        def fake_gh(args, _work, state=state):
            state["calls"].append(args[1])
            state["body"] = Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8")
            return URL

        def fake_open(_run, _work, state=state):
            return {"url": URL, "body": state["body"]} if state["body"] else None

        def fake_tip(_run, _work, state=state):
            return state["tips"].pop(0)

        def fake_page(_run, _work):
            return "title", page

        def fake_dir(_run, folder=folder):
            return Path(folder)

        run = {"id": "r", "pr_branch": "b", "pr_head": "aaaa", "head": "aaaa"}
        said = ""
        fakes = (fake_tip, fake_page, fake_open, fake_gh, fake_dir)
        try:
            for name, fake in zip(names, fakes, strict=True):
                setattr(ship, name, fake)
            ship.step_pull_request(run, folder)
        except ship.ShipError as error:
            said = str(error)
        finally:
            for name in names:
                setattr(ship, name, kept[name])
            shutil.rmtree(folder, ignore_errors=True)
        ok &= expect(label + ": the run stops and names both", "bbbb" in said and "aaaa" in said)
        ok &= expect("  it wrote " + str(want), state["calls"] == want)
        if want:
            warned = state["body"].startswith(ship.pr_text.OUTDATED) and "bbbb" in state["body"]
            ok &= expect("  and the text on the page is marked out of date", warned)
    return ok


def drill_open_count(done):
    print("12. a second round still counts what the first one left open")
    case = done["opens"][0]
    repo = case / "repo"
    base.git(repo, "pull", "-q", "--ff-only", str(case / "origin.git"), "feature")
    base.write(repo, LEAF)
    base.git(repo, "commit", "-q", "-am", "a second round")
    gh = github(pr_list=open_pr(OURS), pr_edit=[""])
    code, output = base.run_ship(case, claude(), gh, "--pr")
    ok = base.exits(code, 0, output)
    ok &= expect("only the new commit was reviewed", bool(base.record(case).get("since")))
    ok &= expect("the text still says 2", "AI review: 2**" in page_of(case))
    base.write(repo, {base.LEAF: "VALUE = 5\n"})
    base.git(repo, "commit", "-q", "-am", "a third round")
    red = {"pr list": open_pr(OURS), "pr edit": [""], "run list": [base.RED], "run view": RED_VIEW}
    stopped = claude(fix=[{"not_a_defect": "the drill is wrong"}])
    code, output = base.run_ship(case, stopped, red, "--pr")
    ok &= base.exits(code, 2, output)
    warned = sorted((case / "state" / "ship_runs").glob("*.outdated.md"))[-1]
    text = warned.read_text(encoding="utf-8")
    ok &= expect(
        "red after the push: the open text says it is out of date",
        text.startswith(ship.pr_text.OUTDATED)
        and base.record(case)["pr_head"][:12] in text
        and "my verdict" in text,
    )
    base.write(repo, {base.LEAF: "VALUE = 6\n"})
    base.git(repo, "commit", "-q", "-am", "a fourth round")
    red["pr edit"] = [{"gh_error": "no connection"}]
    code, output = base.run_ship(case, stopped, red, "--pr")
    ok &= base.exits(code, 1, output)
    ok &= expect("a warning that cannot be set is not silent", "no connection" in output)
    gaps = [{"file": "tools/a.md"}, {"file": "tools/b.md"}]
    step = {"step": "document", "findings": gaps, "not_applied": []}
    run = {"findings": [], "answers": [], "steps": [step], "worktree": "x"}
    ok &= expect("repaired documentation gaps are not open", ship.open_findings(run) == 0)
    run["answers"] = [{"ask": {"step": "document"}, "answer": {"action": "drop"}}]
    ok &= expect("dropped ones are", ship.open_findings(run) == 2)
    return ok


def drill_check(done):
    print("9. the second look at the text")
    case, code, output, _ = done["differs"]
    page = page_of(case)
    ok = base.exits(code, 0, output)
    ok &= expect(
        "wrong twice: the text warns and counts it",
        "**Careful:**" in page and "review: 1**" in page,
    )
    case, code, output, _ = done["adds"]
    ok &= base.exits(code, 0, output)
    ok &= expect(
        "a line it adds is on the list", "`tools/tool.py:1`: it costs money" in page_of(case)
    )
    return ok


def drill_refusals(root, origin):
    print("10. main and a detached HEAD are refused before a run starts")
    ok = True
    for name in ("on_main", "detached"):
        case = base.make_case(root, origin, name, LEAF)
        if name == "detached":
            base.git(case / "repo", "checkout", "-q", "--detach")
        code, output = base.run_ship(case, {}, {}, "--pr")
        ok &= base.exits(code, 1, output)
        ok &= expect(name + " is refused by name", "--pr needs a branch of its own" in output)
        ok &= expect("no run record", not (case / "state" / "ship_runs").exists())
    return ok


def drill_revert_check(done):
    print("11. --revert-check, the step verify.yml runs")
    ok = True
    for name, want in (("opens", 0), ("local_unpinned", 1), ("reused", 0)):
        checked = subprocess.run(
            [sys.executable, str(base.SHIP), "--revert-check", "main~1"],
            cwd=done[name][0] / "repo",
            capture_output=True,
            text=True,
        )
        ok &= base.exits(checked.returncode, want, checked.stdout + checked.stderr)
    flow = (base.REPO_ROOT / ".github" / "workflows" / "verify.yml").read_text(encoding="utf-8")
    ok &= expect("verify.yml runs it", 'ship.py --revert-check "$RANGE_BASE"' in flow)
    ok &= expect(
        "on a branch the range starts at the merge base",
        "git merge-base origin/main HEAD" in flow
        and 'commit_range.py "$RANGE_BASE" "$HEAD_SHA"' in flow,
    )
    return ok


def patched(replacements, function, *args):
    kept = {}
    for name, value in replacements.items():
        kept[name] = getattr(ship, name)
        setattr(ship, name, value)
    try:
        return function(*args)
    finally:
        for name, value in kept.items():
            setattr(ship, name, value)


def drill_tried():
    print("13. the cases a run tried stand in Proof; a run without them gives the page as before")
    run = {"pr_head": "a" * 40, "steps": [{"step": "ci", "gate": "ci"}], "base": "b"}
    fixed = {"changed_paths": lambda _run, _work: [], "second_lines": lambda _run, _work: []}
    undone = ([], [], [])
    rows, _skipped, _headline, _table = patched(fixed, ship.proof_rows, run, ".", {}, undone)
    ok = expect("no tried key, no Tried row", [row[0] for row in rows] == ["All tests"])
    return ok


def visible(page):
    """The page with every <details> fold taken out: what the owner sees without a click."""
    shown = ""
    rest = page
    while "<details>" in rest:
        before, rest = rest.split("<details>", 1)
        shown += before
        rest = rest.split("</details>", 1)[-1]
    return shown + rest


def short_page(count, wrong=0, refused=0):
    run: dict = {"pr_head": "a" * 40, "base": "b"}
    run["steps"] = [{"step": "ci", "gate": "ci", "urls": ["https://example.invalid/runs/9"]}]
    run["steps"].append({"step": "try", "refused": ["case " + str(n) for n in range(refused)]})
    run["tried"] = []
    for number in range(count):
        item = {"case": "input " + str(number), "result": str(number), "ok": True}
        run["tried"].append(dict(item, checked=number % 2 == 0))
    for number in range(wrong):
        run["tried"].append({"case": "bad " + str(number), "result": "x", "ok": False})
    copilot = {"by": "copilot", "reviewed": True, "model": "gpt-6.2-sol", "count": 3, "tokens": 1}
    second = [{"proof": ("Reviewer of src/", "r"), "result": copilot, "confirmed": 2, "fixed": 1}]
    fixed = {"changed_paths": lambda _run, _work: [], "second_lines": lambda _run, _work: second}
    undone = (["src/rule.py"], [(ship.UNDONE, "`src/rule.py`", "undone, and a test failed")], [])
    rows, skipped, headline, table = patched(fixed, ship.proof_rows, run, ".", {}, undone)
    facts = {"proof": rows, "skipped": skipped, "headline": headline, "table": table}
    facts["unanswered"] = ship.pr_text.unanswered(run["tried"])
    return headline, rows, pr_page.page("", facts=facts)


def drill_short_proof():
    print("13b. Proof shows four lines chosen by ship.py below the table; every row is in the fold")
    few, rows, page = short_page(5)
    many, many_rows, many_page = short_page(50)
    labels = [label for label, _said in few]
    order = ["All tests", "The change undone", "The review of src/", "Unusual inputs"]
    ok = expect("four lines in the fixed order, no 'What it does'", labels == order)
    ok &= expect(
        "all tests: green with the link, no pass count",
        few[0][1] == ("green on GitHub, https://example.invalid/runs/9"),
    )
    ok &= expect(
        "the review sums the reviewer's numbers",
        few[2][1] == "GitHub Copilot: 3 findings, 2 confirmed by a fresh Claude, 1 fixed",
    )
    ok &= expect(
        "Unusual inputs counts only the compared ones: 3 of 5",
        few[3][1] == "3 checked, all correct",
    )
    ok &= expect(
        "  the words 'only ran' and 'not compared' are not above the fold",
        "only ran" not in visible(page) and "not compared" not in visible(page),
    )
    ok &= expect(
        "  the other 2 are named in the fold's title, so 3 + 2 = 5",
        "<summary>Show all " + str(len(rows)) + " checks (2 more ran, with no right answer "
        "given)</summary>" in page,
    )
    ok &= expect(
        "the same page with 5 and with 50 cases shows the same number of lines",
        len(visible(page).splitlines()) == len(visible(many_page).splitlines()),
    )
    ok &= expect("  and no row of a case outside the fold", "| Tried |" not in visible(many_page))
    ok &= expect(
        "the fold names how many rows it holds",
        "<summary>Show all " + str(len(many_rows)) + " checks (25 more ran" in many_page
        and many_page.count("\n| ") == len(many_rows) + 1,
    )
    ok &= expect("  50 cases give 45 more rows than 5", len(many_rows) - len(rows) == 45)
    print("13d. an undo that did not run is no line of Proof, only of Risk")
    for why in ("not run: the branch's verify.yml has no such step", "not needed: no code"):
        line = ship.undone_line(([], [], [(ship.UNDONE, why)]))
        ok &= expect("  " + why[:30] + ": no Proof line", line is None)
    some = ([], [(ship.UNDONE, "`src/a.py`", "undone, and a test failed")], [(ship.UNDONE, "x")])
    ok &= expect(
        "  undone ones beside others not undone point to Risk",
        ship.undone_line(some) == "1 src/ file undone one at a time: a test failed each time; "
        "the src/ files not undone are named under Risk",
    )
    print("13c. a check that failed or did not run is never only inside the fold")
    said, _rows, page = short_page(5, wrong=2, refused=3)
    shown = visible(page)
    ok &= expect(
        "the failed ones are counted above the fold",
        "- **Unusual inputs:** 5 checked, 3 correct, 2 wrong; 3 not run, named under Risk" in shown,
    )
    ok &= expect(
        "  the inputs not run stand under Risk, outside the fold",
        "- Tried: 3 inputs not run: case 0; case 1; case 2" in shown.split("## Risk", 1)[-1],
    )
    ok &= expect("  at most four lines still", len(said) <= 4)
    return ok


def tried_item(case, now, **more):
    item = {"case": case, "result": now, "ok": True, "checked": True, "now": now}
    item.update(more)
    return item


def drill_table():
    print(
        "13e. the table of examples: three rows ship.py picks in a fixed order, only real befores"
    )
    odd = tried_item("a count of -1", "refused (ValueError)", before="refused (ValueError)")
    tried = [
        tried_item("an empty cell", "None", before="crash (TypeError)", before_ok=False),
        tried_item("NaN", "None", before="not possible, new", before_ok=True),
        odd,
        tried_item("14 pounds", "6.35029318", normal=True, before="not possible, new"),
        tried_item("a dash", "None", earlier="crash (first version)", before="None"),
        {"case": "a loose one", "result": "3", "ok": True, "checked": False, "now": "3"},
        {"case": "a wrong one", "result": "crashed: X", "ok": False, "checked": True, "now": "x"},
    ]
    rows, skipped = ship.table_rows({"tried": tried})
    ok = expect(
        "normal first, then refused or no value, then wrong before and right now",
        rows
        == [
            ("14 pounds", "not possible, new", "6.35029318"),
            ("NaN", "not possible, new", "None"),
            ("an empty cell", "crash (TypeError)", "None"),
        ],
    )
    ok &= expect("  every before ran, none is named under Risk", skipped == [])
    ok &= expect(
        "a case that was not compared, or went wrong, never stands",
        all(row[0] not in ("a loose one", "a wrong one") for row in rows),
    )
    rows, _skipped = ship.table_rows({"tried": [tried[4]]})
    ok &= expect(
        "a failure of an earlier run of the branch is the before, not the base's answer",
        rows == [("a dash", "crash (first version)", "None")],
    )
    rows, _skipped = ship.table_rows({"tried": [tried[0], tried[4], odd]})
    ok &= expect(
        "with two wrong before, the refused one is the second row and one of them the third",
        rows
        == [
            ("a count of -1", "refused (ValueError)", "refused (ValueError)"),
            ("an empty cell", "crash (TypeError)", "None"),
        ],
    )
    unrun = tried_item("14 pounds", "6.35", normal=True, before_why="the time limit ran out")
    rows, skipped = ship.table_rows({"tried": [unrun]})
    ok &= expect(
        "a before that did not run says 'not run'", rows == [("14 pounds", "not run", "6.35")]
    )
    ok &= expect(
        "  and is named under Risk with why",
        skipped
        == [("Before, for 14 pounds", "not run against the base version: the time limit ran out")],
    )
    ok &= expect("no tried cases, no table", ship.table_rows({}) == ([], []))
    facts = {"proof": [], "skipped": skipped, "headline": [("All tests", "green")]}
    facts["table"] = rows
    page = pr_page.page("", facts=facts)
    proof = page.split("## Proof", 1)[1]
    ok &= expect(
        "the table stands first under Proof, the lines below it",
        proof.index("| What goes in | Before | Now |")
        < proof.index("| 14 pounds | not run | 6.35 |")
        < proof.index("- **All tests:** green"),
    )
    return ok


def drill_questions():
    print("13g. Unusual inputs: an uncompared input is never correct; a question is checked")
    loose = {"case": "14,000 pounds", "result": "6350.29318", "ok": True, "checked": False}
    loose["now"] = "6350.29318"
    right = {"case": "two", "result": "1", "ok": True, "checked": True, "now": "1"}
    wrong = {"case": "three", "result": "wrong value: 2", "ok": False, "checked": True}
    normal = dict(right, case="14 pounds", normal=True)
    text = ship.pr_text
    ok = expect("only uncompared ones: none checked", text.unusual_line([loose]) == "none checked")
    ok &= expect(
        "  a wrong one is named wrong, a normal one is not counted",
        text.unusual_line([loose, right, wrong, normal]) == "2 checked, 1 correct, 1 wrong",
    )
    tried = [loose, right, wrong, normal]
    counts = text.tried_counts(tried)
    ok &= expect(
        "  the counts add up: checked + no right answer = unusual inputs",
        counts["correct"] + counts["wrong"] + counts["loose"] == counts["all"] == 3
        and text.unanswered(tried) == 1,
    )
    ask = "A parcel cannot weigh that much. Keep the number, or give no value?"
    good = {"case": "14,000 pounds", "output": "6350.29318", "question": ask}
    lines = text.questions({"questions": [good]}, tried)
    ok &= expect(
        "a question shows the recorded case and output with the writer's words",
        lines == ["`14,000 pounds` gives `6350.29318`. " + ask],
    )
    for label, bad in (
        ("an output the run did not record", dict(good, output="6,350 kilograms")),
        ("a case the run did not try", dict(good, case="15,000 pounds")),
        ("a case that was compared", dict(good, case="two", output="1")),
        ("a technical word", dict(good, question="Is the float right? Keep it or not?")),
    ):
        ok &= expect(
            "  refused: " + label, pr_page.fails(text.questions, {"questions": [bad]}, tried)
        )
    floating = dict(good, question="Is that a floating price, or exceptional? Keep it or not?")
    ok &= expect(
        "  an everyday word that only starts like a technical one is no technical word",
        len(text.questions({"questions": [floating]}, tried)) == 1
        and pr_page.fails(
            text.questions, {"questions": [dict(good, question="Floats? Keep it?")]}, tried
        ),
    )
    others = []
    for number in range(4):
        item = dict(loose, case="input " + str(number), now=str(number))
        others.append(item)
    asked = []
    for item in others:
        asked.append({"case": item["case"], "output": item["now"], "question": "Keep it, or none?"})
    lines = text.questions({"questions": asked}, others)
    ok &= expect("more than two: two stand", len(lines) == 2 and "input 1" in lines[1])
    facts: dict = {"proof": [("Tried", "input 3", "gave 3, not compared with anything")]}
    facts.update({"skipped": [], "questions": lines, "unanswered": 4})
    page = pr_page.page("", facts=facts)
    decide = page.split("## You decide", 1)[-1].split("## Risk", 1)[0]
    ok &= expect(
        "  under You decide, the rest only in the fold",
        "input 0" in decide and "input 3" not in decide and "| input 3 |" in page,
    )
    return ok


def normal_page(tried):
    run: dict = {"pr_head": "a" * 40, "base": "b", "tried": tried}
    run["steps"] = [{"step": "ci", "gate": "ci"}, {"step": "try"}]
    fixed = {"changed_paths": lambda _run, _work: [], "second_lines": lambda _run, _work: []}
    rows, skipped, headline, table = patched(fixed, ship.proof_rows, run, ".", {}, ([], [], []))
    facts = {"proof": rows, "skipped": skipped, "headline": headline, "table": table}
    facts["unanswered"] = ship.pr_text.unanswered(tried)
    return pr_page.page("", facts=facts)


def drill_normal_wrong():
    print(
        "13h. a normal input that did not go as wanted stands above the fold, never 'all correct'"
    )
    right = tried_item("two", "1")
    bad = {"case": "14 pounds", "result": "wrong value: 7", "ok": False, "checked": True}
    bad.update({"now": "refused (AssertionError)", "normal": True, "finding": "TRY1"})
    dismissed = dict(bad, dismissed="the old scale rounds")
    ok = True
    for label, item in (("dismissed by the owner", dismissed), ("open, not confirmed", bad)):
        page = normal_page([right, item])
        shown = visible(page)
        ok &= expect(
            "  " + label + ": named in plain words above the fold",
            "a normal input did not go as wanted: 14 pounds: wrong value: 7" in shown,
        )
        ok &= expect("  " + label + ": the page never says all correct", "all correct" not in page)
    ok &= expect(
        "  the owner's reason stands with it",
        "(the owner answered: the old scale rounds)" in visible(normal_page([right, dismissed])),
    )
    ok &= expect(
        "a correct normal input stays uncounted under Unusual inputs",
        ship.pr_text.unusual_line([right, tried_item("14 pounds", "6.35", normal=True)])
        == "1 checked, all correct",
    )
    loose = {"case": "14 pounds", "result": "6.35", "ok": True, "checked": False, "normal": True}
    page = normal_page([right, loose, dict(loose, case="NaN", normal=False)])
    ok &= expect(
        "a normal input compared with nothing stands in its row, never correct, and is not"
        " counted in the fold's title, so checked + no right answer = unusual inputs: 1 + 1 = 2",
        "(1 more ran, with no right answer given)</summary>" in page
        and "| Tried, a normal input | 14 pounds | gave 6.35, not compared with anything |" in page
        and "- **Unusual inputs:** 1 checked, all correct" in visible(page),
    )
    ok &= expect(
        "two failed normal inputs: both counted, the first named",
        ship.pr_text.unusual_line([bad, dict(bad, case="1 pound")])
        == "none checked; 2 normal inputs did not go as wanted, the first: 14 pounds: wrong value: 7",
    )
    return ok


def page_fakes(child):
    """pull_request_page without git: only the children's answers make the page."""

    def nothing(*_args):
        return []

    return {
        "call_child": child,
        "changed_pieces": nothing,
        "branch_paths": nothing,
        "comment_only_paths": lambda _run, _work, paths: [],
        "revert_proof": lambda _run, _work: ([], [], []),
        "open_findings": lambda _run: 0,
        "co_authors": lambda _run, _work: "Model W",
        "reviewed_by": lambda _run, _work: [("Reviewed it", "Model R")],
        "subjects": nothing,
        "second_lines": nothing,
        "proof_rows": lambda _run, _work, _answer, _undone: ([], [], [], []),
        "context": lambda _run, _work: "",
    }


def drill_meanings():
    print("14. the second attempt at the text is given the known new meanings and only adds")
    first = {"meaning": "empty is open", "input": "-", "output": "not connected"}
    asked = []
    answers = {
        "pull_request": [dict(TEXT, new_meanings=[first]), dict(TEXT, new_meanings=[first])],
        "pull_request_check": [DIFFERS, FINE],
    }

    def child(role, prompt, _work):
        asked.append((role, prompt))
        return dict(answers[role].pop(0))

    fixed = page_fakes(child)
    run = {"id": "r1"}
    _title, page = patched(fixed, ship.pull_request_page, run, ".")
    writes = [prompt for role, prompt in asked if role == "pull_request"]
    ok = expect("the first attempt is told no meaning", "New meanings your last" not in writes[0])
    ok &= expect(
        "the second is told the first one's, to keep word for word",
        '"meaning": "empty is open"' in writes[1] and "only add" in writes[1],
    )
    ok &= expect("it stands once on the page", page.count("empty is open") == 1)
    print("14b. the second attempt corrects the example the check found wrong: the page shows it")
    wrong = {"meaning": "a dash is open", "input": "--", "output": "price 1"}
    right = dict(wrong, input="-", output="not connected")
    answers["pull_request"] = [dict(TEXT, new_meanings=[wrong]), dict(TEXT, new_meanings=[right])]
    answers["pull_request_check"] = [DIFFERS, FINE]
    _title, page = patched(fixed, ship.pull_request_page, {"id": "r1", "steps": []}, ".")
    ok &= expect(
        "the corrected example stands on the page",
        "a dash is open. Example: `-` -> `not connected`" in page,
    )
    ok &= expect("  the old one does not", "`--`" not in page and "`price 1`" not in page)
    return ok


def main():
    root = Path(tempfile.mkdtemp(prefix="project-drill-ship-pr-"))
    try:
        origin = base.seed_origin(root)
        done, twice = base.run_cases(list(CASES), lambda at, name: run_case(at, origin, name), root)
        if twice:
            print("FAILED: over the limit twice: " + ", ".join(twice))
            return 1
        ok = drill_opens(done)
        ok &= drill_writer(done)
        ok &= drill_settled()
        ok &= drill_reuse(done)
        ok &= drill_red(done)
        ok &= drill_revert_check(done)
        ok &= drill_branch(done)
        ok &= drill_check(done)
        ok &= drill_overtaken()
        ok &= drill_open_count(done)
        ok &= drill_refusals(root, origin)
        ok &= drill_tried()
        ok &= drill_short_proof()
        ok &= drill_table()
        ok &= drill_questions()
        ok &= drill_normal_wrong()
        ok &= drill_meanings()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
