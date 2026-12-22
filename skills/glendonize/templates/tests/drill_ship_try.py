"""Drill for the try step of ship.py --pr: a fresh child picks inputs no drill covers, the run
executes the changed src/ code with them in a sandbox, a crash becomes a defect finding on the
existing src/ route and run["tried"] keeps what was tried. Free and offline: the
claude children and gh are stubs and origin is a bare repo in a temp folder, as in
drill_ship_pr.py; the sandbox runs for real on invented code.

    python tests/drill_ship_try.py
"""

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import drill_ship as base
import drill_ship_pr as pr
from _drill import expect
from guard_paid_run import PAID_SCRIPTS
from guard_private_paths import PROTECTED_FOLDERS

PRIVATE = "/".join(PROTECTED_FOLDERS[0])
RULE = "src/rule.py"
BROKEN = "# a note\nLIMIT = 1\n\n\ndef half(value):\n    return value // 2\n"
FIXED = (
    "# a note\nLIMIT = 1\n\n\ndef half(value):\n"
    "    if value is None:\n        return None\n    return value // 2\n"
)
RULE_DRILL = (
    "import sys\nsys.path.insert(0, 'src')\nimport rule\n"
    "ok = rule.half(4) == 2\nprint('ok' if ok else 'FAIL'); sys.exit(0 if ok else 1)\n"
)
FIX_DRILL = RULE_DRILL.replace("rule.half(4) == 2", "rule.half(4) == 2 and rule.half(None) is None")
CHANGE = {RULE: BROKEN, "tests/drill_rule.py": RULE_DRILL, **pr.FLOW}
INTENT = "half(n) gives n halved; None gives None"


def case(words, code, raises=None, normal=False):
    return {"case": words, "file": RULE, "code": code, "raises": raises, "normal": normal}


NONE_CASE = case(
    "None", "import rule\nvalue = rule.half(None)\nassert value is None, value\nprint(value)"
)
TEN_CASE = case(
    "ten",
    "import rule\nassert rule.half(10) == 5, rule.half(10)\nprint(rule.half(10))",
    normal=True,
)
LIMIT_CASE = case("the limit", "import rule\nassert rule.LIMIT >= 1, rule.LIMIT\nprint(rule.LIMIT)")
FOUR_CASE = case("four", "import rule\nassert rule.half(4) == 2, rule.half(4)\nprint(rule.half(4))")
PRINTED = case("minus three", "import rule\nprint(rule.half(-3))")
SUBCLASS = case(
    "text that is no JSON",
    "import json\njson.loads('not json')",
    raises="ValueError",
)
REFUSED = [
    case("a socket", "import socket\nsocket.create_connection(('example.invalid', 80))"),
    case("a write into src/", "open('rule.py', 'w').write('x')"),
    case("a read of a private folder", "open('../" + PRIVATE + "/a.txt').read()"),
    case("the paid script", "import " + PAID_SCRIPTS[0]),
    case("a process", "import subprocess\nsubprocess.run(['git', '--version'])"),
    case(
        "a refusal it hides",
        "try:\n    import socket\n    socket.socket()\nexcept Exception:\n    pass\nprint('hid it')",
    ),
]
NOT_RUN = {
    "the case does not compile": case("a snippet that does not compile", "def (:"),
    "the sandbox gave no answer": case("a sandbox that dies", "import os\nos._exit(3)"),
}
ASKED = {
    "case": "minus three",
    "output": "-2",
    "question": "Half of minus three is not a whole number. Keep minus two, or give no value?",
}
DISMISSED = "not a defect because half is never given None"
CRASH = {"try": [{"cases": [NONE_CASE]}], "verify": [base.CONFIRMED]}


def tries(cases):
    return pr.claude(**{"try": [{"cases": cases}]})


CASES = {
    "fixed": (CHANGE, pr.claude(**CRASH)),
    "nothing": (
        CHANGE,
        tries([FOUR_CASE, SUBCLASS, PRINTED, *REFUSED, *NOT_RUN.values()]),
    ),
    "not_fixed": (CHANGE, pr.claude(**CRASH)),
    "dismissed": (CHANGE, pr.claude(**CRASH)),
    "base": (
        CHANGE,
        pr.claude(
            **{"try": [{"cases": [LIMIT_CASE, FOUR_CASE, PRINTED, TEN_CASE]}]},
            pull_request=[pr.TEXT, dict(pr.TEXT, questions=[ASKED])],
        ),
    ),
    "leaf": (pr.LEAF, pr.claude()),
    "no_pr": (CHANGE, {"review": [{"findings": []}], "document": [base.NO_GAPS]}),
}


def run_case(root, origin, name):
    change, children = CASES[name]
    case = base.make_case(root, origin, name, change)
    repo = case / "repo"
    if name == "no_pr":
        return case, base.run_ship(case, children, pr.github(), "--intent", INTENT), []
    base.git(repo, "checkout", "-q", "-b", "feature")
    first = base.run_ship(case, children, pr.github(), "--pr", "--intent", INTENT)
    later = []
    if first[0] != 2:
        return case, first, later
    run = base.record(case)
    later.append((run, pr.page_of(case)))
    answer = "TRY1: drop" if name == "not_fixed" else "TRY1: fix"
    children = {}
    if name == "dismissed":
        answer = "TRY1: " + DISMISSED
        children = pr.claude()
    later.append(
        base.run_ship(case, children, pr.github(), "--resume", run["id"], "--answer", answer)
    )
    if name == "fixed":
        base.write(repo, {RULE: FIXED, "tests/drill_rule.py": FIX_DRILL})
        base.git(repo, "commit", "-q", "-am", "half(None) gives None, with its drill case")
        later.append(base.run_ship(case, tries([]), pr.github(), "--pr", "--intent", INTENT))
    if name == "dismissed":
        later.append((pr.page_of(case), None))
        seen = pr.run_ids(case)
        base.git(repo, "pull", "-q", "--ff-only", str(case / "origin.git"), "feature")
        base.write(repo, {"later.txt": "one more commit\n"})
        base.git(repo, "add", "later.txt")
        base.git(repo, "commit", "-q", "-m", "one more commit after the dismissal")
        later.append(base.run_ship(case, tries([]), pr.github(), "--pr", "--intent", INTENT))
        again = pr.new_record(case, seen)
        path = case / "state" / "ship_runs" / (str(again.get("id")) + ".pr.md")
        later.append((again, path.read_text(encoding="utf-8") if path.is_file() else ""))
    return case, first, later


def tried_row(run, words):
    for row in run.get("tried") or []:
        if row.get("case") == words:
            return row
    return {}


def drill_fixed(done):
    print("1. a crash found is fixed before the page is written")
    case, first, later = done["fixed"]
    ok = base.exits(first[0], 2, first[1])
    if not ok:
        return ok
    run, page = later[0]
    row = tried_row(run, "None")
    ok &= expect("the crash is in run['tried'], not ok", row.get("ok") is False)
    ok &= expect("its result names the crash", "crashed: TypeError" in str(row.get("result")))
    ok &= expect("it is a confirmed finding that asks", run["asks"][0]["kind"] == "try_defect")
    ok &= expect("no page while it stands", page == "" and run.get("pr_url") is None)
    ok &= base.exits(later[1][0], 3, later[1][1])
    ok &= expect("fix hands the change back", "no pull request: TRY1" in later[1][1])
    ok &= base.exits(later[2][0], 0, later[2][1])
    after = base.other_record(case, run["id"])
    row = tried_row(after, "None")
    ok &= expect("the next run tries the same input again", row != {})
    ok &= expect("and records the state after the fix", row.get("ok") is True)
    ok &= expect("its result is the fixed value", row.get("result") == "None")
    names = [step["step"] for step in after["steps"]]
    ok &= expect("the try runs before the page", names.index("try") < names.index("pull_request"))
    ok &= expect("then the pull request opens", after["status"] == "pr_open")
    ok &= expect("with its page", pr.page_of(case) != "")
    ok &= expect(
        "the earlier crash is the before of the table, the value alone is the now",
        row.get("earlier") == "crash (first version)" and row.get("now") == "None",
    )
    ok &= expect(
        "  and stands in the table", "| None | crash (first version) | None |" in pr.page_of(case)
    )
    return ok


def drill_nothing(done):
    print("2. nothing found goes straight on; the sandbox refuses network, processes and writes")
    case, first, _ = done["nothing"]
    ok = base.exits(first[0], 0, first[1])
    run = base.record(case)
    ok &= expect("the pull request opens", run["status"] == "pr_open")
    tried = run.get("tried") or []
    four = {"case": "four", "result": "2", "ok": True, "checked": True, "normal": False}
    four.update({"now": "2", "before": "not possible, new", "before_ok": True})
    ok &= expect(
        "run['tried'] holds the three cases that ran", tried[:1] == [four] and len(tried) == 3
    )
    ok &= expect(
        "a subclass of the wanted exception is the wanted refusal, a comparison",
        tried_row(run, SUBCLASS["case"]).get("ok") is True
        and tried_row(run, SUBCLASS["case"]).get("checked") is True,
    )
    page = pr.page_of(case)
    row = tried_row(run, PRINTED["case"])
    ok &= expect("a printed value only: the sandbox counted no check", row.get("checked") is False)
    said = "| Tried | minus three | gave -2, not compared with anything |"
    ok &= expect("  and Proof says so, not 'as wanted'", said in page)
    ok &= expect("  'as wanted' stands only for the compared ones", page.count("| as wanted") == 2)
    refused = base.step_of(run, "try").get("refused") or []
    count = len(REFUSED) + len(NOT_RUN)
    ok &= expect("all " + str(count) + " others are refused", len(refused) == count)
    for item in REFUSED:
        said = [line for line in refused if line.startswith(item["case"] + ": ")]
        ok &= expect("  refused: " + item["case"], len(said) == 1)
    for why, item in NOT_RUN.items():
        said = [line for line in refused if line.startswith(item["case"] + ": not run, " + why)]
        ok &= expect("  not run, no crash of src/: " + why, len(said) == 1)
    ok &= expect("no finding from the try", base.step_of(run, "try").get("findings") == [])
    risk = pr.page_of(case).split("## Risk", 1)[-1]
    ok &= expect(
        "the page names the inputs not run under Risk",
        "- Tried: " + str(count) + " inputs not run: a socket: " in risk,
    )
    return ok


def page_text(case):
    return pr.page_of(case)


def drill_base(done):
    print("2b. each compared case ran once more against the base version, in the same sandbox")
    case, first, _ = done["base"]
    ok = base.exits(first[0], 0, first[1])
    run = base.record(case)
    limit = tried_row(run, "the limit")
    ok &= expect(
        "a name the base has gives the base's value alone",
        limit.get("before") == "1" and limit.get("before_ok") is True,
    )
    ok &= expect(
        "a name the base lacks is 'not possible, new'",
        tried_row(run, "four").get("before") == "not possible, new",
    )
    ok &= expect(
        "a case not compared is not run against the base",
        "before" not in tried_row(run, PRINTED["case"]),
    )
    ten = tried_row(run, "ten")
    ok &= expect("the normal case is marked normal", ten.get("normal") is True)
    ok &= expect(
        "  and is the first row of the table, the value alone",
        "| What goes in | Before | Now |\n|---|---|---|\n| ten | not possible, new | 5 |\n"
        in page_text(case),
    )
    ok &= expect(
        "  and not counted under Unusual inputs",
        "- **Unusual inputs:** 2 checked, all correct\n" in page_text(case),
    )
    ok &= expect(
        "the uncompared one is asked under You decide with its recorded output",
        "- `minus three` gives `-2`. " + ASKED["question"]
        in page_text(case).split("## You decide", 1)[-1].split("## Risk", 1)[0],
    )
    ok &= expect(
        "  and counted in the fold's title",
        "checks (1 more ran, with no right answer given)</summary>" in page_text(case),
    )
    return ok


def drill_before():
    print("8. what the base version gave, in words; never a guess")
    four = case("four", "x")
    said = {"raised": "AssertionError", "message": "a dash must give None"}
    ok = expect(
        "a failed check gives its message as the check's, never as the value the base gave",
        base.ship.before_of(four, said) == ("the check failed: a dash must give None", False),
    )
    ok &= expect(
        "  one without a message says only that it failed",
        base.ship.before_of(four, {"raised": "AssertionError"}) == ("the check failed", False),
    )
    said = {"raised": "TypeError", "message": "x"}
    ok &= expect(
        "a crash gives its kind",
        base.ship.before_of(four, said) == ("crash (TypeError)", False),
    )
    said = {"raised": "AttributeError", "message": "module 'rule' has no attribute 'half'"}
    ok &= expect(
        "a name the base lacks is new",
        base.ship.before_of(four, said) == ("not possible, new", True),
    )
    said = {"raised": "AttributeError", "message": "'NoneType' object has no attribute 'strip'"}
    crashed = base.ship.before_of(four, said)
    ok &= expect(
        "an AttributeError on None in a function the base had is a crash, not new",
        crashed == ("crash (AttributeError)", False),
    )
    said = {"raised": "AttributeError", "message": "module 'other' has no attribute 'half'"}
    ok &= expect(
        "  and so is a name missing from another module",
        base.ship.before_of(four, said) == ("crash (AttributeError)", False),
    )
    ten = {"case": "ten", "ok": True, "checked": True, "now": "5", "normal": True}
    none = {"case": "None", "ok": True, "checked": True, "now": "None"}
    strip = {"case": "four", "ok": True, "checked": True, "now": "2"}
    strip["before"], strip["before_ok"] = crashed
    rows = base.ship.table_rows({"tried": [ten, none, strip]})[0]
    ok &= expect(
        "  and that crash is picked for the wrong-before row",
        rows[-1] == ("four", "crash (AttributeError)", "2"),
    )
    said = {"raised": "ImportError", "message": "cannot import name 'half' from 'rule' (x.py)"}
    ok &= expect(
        "a name the changed module lacks, imported from it, is new",
        base.ship.before_of(four, said) == ("not possible, new", True),
    )
    said = {"raised": "ImportError", "message": "cannot import name 'half' from 'other' (x.py)"}
    ok &= expect(
        "  but one missing from another module is a crash of the base",
        base.ship.before_of(four, said) == ("crash (ImportError)", False),
    )
    said = {"raised": "ImportError", "message": "cannot import name 'g' from 'b' (x.py)"}
    ok &= expect(
        "a name the branch adds to another changed module is new",
        base.ship.before_of(four, said, ["b"], []) == ("not possible, new", True),
    )
    said = {"raised": "AttributeError", "message": "module 'b' has no attribute 'g'"}
    ok &= expect(
        "  also reached as an attribute",
        base.ship.before_of(four, said, ["b"], []) == ("not possible, new", True),
    )
    said = {"raised": "ModuleNotFoundError", "message": "No module named 'c'"}
    ok &= expect(
        "  and so is a module the branch adds",
        base.ship.before_of(four, said, ["c"], ["c"]) == ("not possible, new", True),
    )
    ok &= expect(
        "  a changed module that is in the base and cannot be found is a crash",
        base.ship.before_of(four, said, ["c"], []) == ("crash (ModuleNotFoundError)", False),
    )
    said = {"raised": "ModuleNotFoundError", "message": "No module named 'yaml'"}
    ok &= expect(
        "  and so is a module the base cannot import, its file being there",
        base.ship.before_of(four, said) == ("crash (ModuleNotFoundError)", False),
    )
    said = {"raised": "ModuleNotFoundError", "message": "No module named 'pkg'"}
    ok &= expect(
        "a package the branch adds, missing as a whole, is new",
        base.ship.before_of(four, said, [], ["pkg.fresh"]) == ("not possible, new", True),
    )
    said = {"refused": "write x"}
    ok &= expect(
        "a base run the sandbox refused is no before",
        base.ship.before_of(four, said) == (None, "write x"),
    )
    refusing = case("minus one", "x", raises="ValueError")
    said = {"raised": None, "printed": "-1"}
    ok &= expect(
        "a value where a refusal is wanted is that value, not as wanted",
        base.ship.before_of(refusing, said) == ("-1", False),
    )
    for result, want in (
        ("crashed: TypeError: x", "crash (first version)"),
        ("wrong value: 3", "the check failed: 3 (first version)"),
        ("returned 7; the intent wants ValueError", "7 (first version)"),
    ):
        ok &= expect(
            "an earlier run's " + result[:12] + " is " + want,
            base.ship.first_version(result) == want,
        )
    return ok


def drill_not_fixed(done):
    print("3. a confirmed crash not fixed opens no pull request, and the run says why")
    case, first, later = done["not_fixed"]
    ok = base.exits(first[0], 2, first[1])
    if not ok:
        return ok
    ok &= base.exits(later[1][0], 3, later[1][1])
    run = base.record(case)
    ok &= expect("handed back", run["status"] == "handed_back")
    ok &= expect("drop opens no pull request", run.get("pr_url") is None and pr.page_of(case) == "")
    ok &= expect("the run says why", "no pull request: TRY1" in later[1][1])
    ok &= expect(
        "and keeps it", run.get("no_pr") == ["TRY1 (src/rule.py) is confirmed and not fixed"]
    )
    return ok


def drill_dismissed(done):
    print("3b. a crash the owner dismisses: the page says so and does not call it counted")
    case, first, later = done["dismissed"]
    ok = base.exits(first[0], 2, first[1])
    if not ok:
        return ok
    ok &= base.exits(later[1][0], 0, later[1][1])
    page = later[2][0]
    path = case / "state" / "ship_runs" / (later[0][0]["id"] + ".json")
    status = json.loads(path.read_text(encoding="utf-8"))["status"]
    ok &= expect("the pull request opens", status == "pr_open")
    row = "| Tried | None | did not go as wanted; the owner answered: " + DISMISSED + " |"
    ok &= expect("the row gives the owner's answer", row in page)
    ok &= expect("  and claims no count", "counted under the open findings" not in page)
    ok &= expect(
        "  it is counted wrong above the fold, not only in it",
        "- **Unusual inputs:** 1 checked, 0 correct, 1 wrong" in pr.visible(page),
    )
    ok &= base.exits(later[3][0], 0, later[3][1])
    again, after = later[4]
    ok &= expect(
        "the next push of the branch does not run the dismissed case again",
        "None"
        not in base.ship.pr_text.one_line([c.get("case") for c in again.get("try_cases") or []]),
    )
    row = "| Tried | None | did not go as wanted in an earlier run of the branch, not run again; "
    ok &= expect(
        "  but its page still holds it, marked as from an earlier run, with the owner's answer",
        row + "the owner answered: " + DISMISSED + " |" in after,
    )
    ok &= expect(
        "  and still counts it wrong above the fold, saying it did not run this time",
        "- **Unusual inputs:** 1 checked, 0 correct, 1 wrong (1 of them in an earlier run of the"
        " branch, not run again)" in pr.visible(after),
    )
    tried = again.get("tried") or []
    tried.append({"case": "new", "result": "crashed: X", "ok": False, "finding": "TRY1"})
    base.ship.dismiss_try({"tried": tried}, {"id": "TRY1"}, {"text": "not a defect because Y"})
    ok &= expect(
        "  a new TRY1 dismissed in the next run leaves the earlier case's answer as it was",
        tried_row(again, "None").get("dismissed") == DISMISSED
        and tried_row(again, "new").get("dismissed") == "not a defect because Y",
    )
    normal = dict(tried_row(again, "None"), normal=True)
    ok &= expect(
        "  a dismissed normal one from an earlier run is named above the fold as such",
        "a normal input did not go as wanted: None: " in base.ship.pr_text.unusual_line([normal])
        and "in an earlier run of the branch, not run again (the owner answered: "
        in base.ship.pr_text.unusual_line([normal]),
    )
    return ok


def drill_no_child(done):
    print("4. no src/ change, or a push to main, starts no try child")
    ok = True
    for name, status in (("leaf", "pr_open"), ("no_pr", "landed")):
        case, first, _ = done[name]
        ok &= base.exits(first[0], 0, first[1])
        run = base.record(case)
        ok &= expect(name + ": " + status, run["status"] == status)
        ok &= expect(
            name + ": the try step skips", base.step_of(run, "try").get("status") == "skip"
        )
        ok &= expect(name + ": nothing tried", "tried" not in run)
    return ok


def stubbed(swaps, act):
    """act() with names of ship.py swapped for stubs, put back after."""
    kept = {}
    for name, stub in swaps.items():
        kept[name] = getattr(base.ship, name)
        setattr(base.ship, name, stub)
    try:
        return act()
    finally:
        for name, value in kept.items():
            setattr(base.ship, name, value)


def slow_search(_run, _work, _files):
    time.sleep(2.5)
    return [FOUR_CASE]


def drill_budget():
    print("5. the time limit of the cases starts after the try child answered")
    swaps = {
        "try_files": lambda _run, _work: [RULE],
        "porcelain": lambda _work: [],
        "earlier_tries": lambda _run: [],
        "earlier_dismissed": lambda _run, _kept: [],
        "try_search": slow_search,
        "try_case": lambda _work, _case, _temp, _seconds: {"raised": None, "printed": "2"},
    }
    run = {"pr_branch": "feature", "findings": []}
    os.environ["PROJECT_SHIP_TRY_SECONDS"] = "2"
    try:
        step = stubbed(swaps, lambda: base.ship.step_try(run, "x"))
    finally:
        del os.environ["PROJECT_SHIP_TRY_SECONDS"]
    ok = expect("a child slower than the limit still leaves time to run", step["refused"] == [])
    ran = [{"case": "four", "result": "2", "ok": True, "checked": False, "normal": False}]
    ran[0]["now"] = "2"
    ok &= expect(
        "  the case ran, and a sandbox that counted nothing compared nothing", run["tried"] == ran
    )
    return ok


def made_base(_run, _work, folder):
    os.makedirs(os.path.join(folder, "src"), exist_ok=True)
    Path(folder, RULE).write_text("LIMIT = 1\n", encoding="utf-8")
    return True


def drill_cut_short():
    print("5b. a timeout the step's deadline cut short is not run, never a failure or a Before")
    timeout = {"try_case": lambda _work, _case, _temp, _seconds: {"raised": "timeout"}}
    soon = time.monotonic() + 5
    kept, refused = stubbed(timeout, lambda: base.ship.run_cases("x", [FOUR_CASE], soon, 20))
    ok = expect(
        "cut below its own 20 s: not run, named as such",
        kept == [] and refused == ["four: not run, the time limit ran out"],
    )
    later = time.monotonic() + 100
    kept, refused = stubbed(timeout, lambda: base.ship.run_cases("x", [FOUR_CASE], later, 20))
    ok &= expect("  its full 20 s ran out: a failure", refused == [] and kept[0]["ok"] is False)
    swaps = dict(timeout, base_copy=made_base)
    for label, deadline, wanted in (("cut short", soon, None), ("full time", later, False)):
        case = dict(FOUR_CASE, ok=True, checked=True)
        stubbed(swaps, lambda case=case, at=deadline: base.ship.base_runs({}, "x", [case], at, 20))
        ok &= expect(
            "  base run, " + label + ": before_ok " + str(wanted),
            case.get("before_ok") is wanted
            and (wanted is not None or case.get("before_why") == "the time limit ran out"),
        )
    lacking = {"raised": "ImportError", "message": "cannot import name 'g' from 'b' (b.py)"}
    swaps = {"try_case": lambda _work, _case, _temp, _seconds: lacking, "base_copy": made_base}
    case = dict(FOUR_CASE, ok=True, checked=True)
    files = [RULE, "src/b.py"]
    stubbed(swaps, lambda: base.ship.base_runs({}, "x", [case], later, 20, files))
    ok &= expect(
        "the base run knows every changed src/ file: g of src/b.py is new",
        case.get("before") == "not possible, new",
    )
    for said, wanted in (
        ({"raised": "TypeError", "message": "x"}, "crash (TypeError)"),
        (
            {"raised": "ModuleNotFoundError", "message": "No module named 'fresh'"},
            "not possible, new",
        ),
    ):
        swaps = {"try_case": lambda _w, _c, _t, _s, said=said: said, "base_copy": made_base}
        case = dict(FOUR_CASE, file="src/fresh.py", ok=True, checked=True)
        stubbed(swaps, lambda case=case: base.ship.base_runs({}, "x", [case], later, 20, [RULE]))
        ok &= expect(
            "a case labelled with a file the base lacks still runs there: " + wanted,
            case.get("before") == wanted,
        )
    return ok


def drill_counted():
    print("7. the sandbox itself counts the asserts that can fail and ran, not the child's word")
    snippets = {
        "assert 1 + 1 == 2\nprint(2)": (1, True),
        "assert True\nprint(3)": (0, False),
        "if False:\n    assert 1 == 2\nprint(4)": (0, False),
        "def f():\n    assert 2 > 1\n\n\nf()\nf()": (2, True),
        "print(5)": (0, False),
    }
    work = Path(tempfile.mkdtemp(prefix="project-drill-ship-try-count-"))
    ok = True
    try:
        (work / "src").mkdir()
        temp = str(work / "temp")
        os.mkdir(temp)
        for code, (count, checked) in snippets.items():
            said = base.ship.try_case(work, case("c", code), temp, 20)
            verdict = base.ship.try_verdict(case("c", code), said)
            ok &= expect(
                repr(code)[:40] + ": " + str(count) + " counted, compared " + str(checked),
                said.get("checked") == count and verdict[2] is checked,
            )
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return ok


def drill_open_count():
    print("6. the open count takes no try finding of the earlier run, whose cases run again")
    tried = {"kind": "defect", "by": "try", "outcome": "open"}
    dropped = {"ask": {"step": "verify", "kind": "try_defect"}, "answer": {"action": "drop"}}
    prior = {"id": "earlier", "findings": [tried, {"kind": "question"}], "answers": [dropped]}
    state = Path(tempfile.mkdtemp(prefix="project-drill-ship-try-open-"))
    try:
        (state / "ship_runs").mkdir()
        (state / "ship_runs" / "earlier.json").write_text(json.dumps(prior), encoding="utf-8")
        run = {"state": str(state), "since": "abc", "prior": {"run": "earlier"}}
        run.update(findings=[dict(tried)], answers=[])
        count = base.ship.open_review(run)
    finally:
        shutil.rmtree(state, ignore_errors=True)
    return expect("this run's try finding and the earlier question: 2", count == 2)


def main():
    root = Path(tempfile.mkdtemp(prefix="project-drill-ship-try-"))
    try:
        origin = base.seed_origin(root)
        done, twice = base.run_cases(list(CASES), lambda at, name: run_case(at, origin, name), root)
        if twice:
            print("FAILED: over the limit twice: " + ", ".join(twice))
            return 1
        ok = drill_fixed(done)
        ok &= drill_nothing(done)
        ok &= drill_base(done)
        ok &= drill_not_fixed(done)
        ok &= drill_dismissed(done)
        ok &= drill_no_child(done)
        ok &= drill_budget()
        ok &= drill_cut_short()
        ok &= drill_open_count()
        ok &= drill_counted()
        ok &= drill_before()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
