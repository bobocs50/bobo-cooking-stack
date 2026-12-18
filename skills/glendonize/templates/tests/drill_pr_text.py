"""Drill for .claude/hooks/pr_text.py: which changed pieces the user must read
and that the page of a pull request has every part of the format. Free and offline, no git and no
model; the file contents are invented.

    python tests/drill_pr_text.py
"""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / ".claude" / "hooks"))

import pr_text
from _drill import expect

HARMLESS = {
    "README.md": "describes the repo, sets no rule",
    "THIRD_PARTY_NOTICES.md": "license texts",
    ".gitattributes": "line endings",
    ".github/ISSUE_TEMPLATE/config.yml": "the form a person fills in",
    ".github/ISSUE_TEMPLATE/task.yml": "the form a person fills in",
}
ANSWER = {
    "title": "Empty cells say why they are empty",
    "one_sentence": "This gives every empty price a reason, so that you see what is missing.",
    "problem": "An empty cell looked like a forgotten one.",
    "changes": ["Every empty price carries a reason."],
    "before": 'flowchart LR\n  a["Read table"]:::same --> b["Empty price"]:::same',
    "after": 'flowchart LR\n  a["Read table"]:::same --> b["Reason, read P1"]:::new',
    "you_decide": ["Is one reason per price enough?"],
    "risk": "A wrong reason.",
    "notice": "The reason does not fit the cell.",
    "undo": "Revert the merge commit.",
    "not_part": ["The colour of the reason."],
    "bugs": [],
    "decisions": ["one reason per price"],
    "left_out": ["the colour"],
}
FACTS = {
    "proof": [("All tests", "commit abc", "green"), ("A | B", "in", "x")],
    "skipped": [("The checks of frontend/", "not run: --pr does not run them")],
    "open": 0,
    "run": "r1",
    "wrote": "Model W",
    "reviewed": [("Reviewed it", "Model R")],
    "commits": ["one commit"],
}


def hunk(old, new, at=1, where=""):
    text = "@@ -" + str(at) + "," + str(len(old)) + " +" + str(at) + "," + str(len(new)) + " @@"
    text += " " + where + "\n"
    for line in old:
        text += "-" + line + "\n"
    for line in new:
        text += "+" + line + "\n"
    return text


def diff_of(path, *hunks):
    head = "diff --git a/" + path + " b/" + path + "\n--- a/" + path + "\n+++ b/" + path + "\n"
    return head + "".join(hunks)


def sorted_paths(diff, quiet=(), pinned=()):
    found = pr_text.pieces(diff)
    must, proven = pr_text.sort_pieces(found, quiet, pinned)
    return found, must, proven


def must_read(path, *hunks, quiet=(), pinned=()):
    return len(sorted_paths(diff_of(path, *hunks), quiet, pinned)[1])


def drill_rule():
    print("1. the must-read rule: places, the owner's decisions, proven pieces")
    one = hunk(["x = 1"], ["x = 2"])
    two = hunk(["y = 1"], ["y = 2"], at=9)
    ok = expect("a piece outside the places is not read", must_read("tools/a.py", one) == 0)
    ok &= expect("a piece in src/ without proof is read", must_read("src/a.py", one) == 1)
    ok &= expect(
        "one proven piece is not read", must_read("src/a.py", one, pinned=["src/a.py"]) == 0
    )
    ok &= expect(
        "two pieces of a pinned file are both read: the undo is per file",
        must_read("src/a.py", one, two, pinned=["src/a.py"]) == 2,
    )
    ok &= expect("comments only are not read", must_read("src/a.py", one, quiet=["src/a.py"]) == 0)
    owned = ["src/prompt_prices.py", ".claude/hooks/guard_x.py", ".claude/settings.json"]
    owned += ["AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md"]
    owned += [".claude/agents/implementer.md", ".claude/skills/issue-context/SKILL.md"]
    owned += ["docs/DECISIONS.md", ".gitignore", ".claude/new.json", ".github/new.md"]
    owned += ["src/sub/AGENTS.md"]
    for path in owned:
        ok &= expect(path + " is read even when proven", must_read(path, one, pinned=[path]) == 1)
    gates = ["ruff.toml", "tests/untested.txt", "tests/run_drills.py", ".githooks/commit_msg.py"]
    for path in [".github/workflows/verify.yml", ".claude/hooks/ship_briefs/fix.md"] + gates:
        ok &= expect(path + " is read", must_read(path, one) == 1)
    drill = "tests/drill_x.py"
    lost = hunk(['    expect("a", x)', "    y()"], ["    y()"])
    moved = hunk(['    expect("a", x)'], ['    expect("a", x == 1)'])
    ok &= expect("a removed check in tests/ is read", must_read(drill, lost) == 1)
    ok &= expect("a reworded check is not", must_read(drill, moved) == 0)
    added = hunk([], ["def f():", "    return 1"])
    wider = hunk(["x = 1"], ["x = 1", "def f():", "    return 1"])
    for name, new_code in (("a new file or block", added), ("a new function", wider)):
        ok &= expect(
            name + " is read although a drill fails without it",
            must_read("src/a.py", new_code, pinned=["src/a.py"]) == 1,
        )
    binary = "diff --git a/src/t.bin b/src/t.bin\nBinary files differ\n"
    ok &= expect("a dangerous file without text lines is read", len(sorted_paths(binary)[1]) == 1)
    return ok


def drill_every_file():
    print("1b. every file outside docs/, tests/ and scripts/ is a place or named here as harmless")
    command = ["git", "ls-files"]
    tracked = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    unsorted = []
    for path in tracked.stdout.splitlines():
        if path.startswith(("docs/", "tests/", "scripts/")) or path in HARMLESS:
            continue
        if must_read(path, hunk(["a"], ["b"])) == 0:
            unsorted.append(path)
    for path in unsorted:
        print("       add it to pr_text.py or to HARMLESS: " + path)
    return expect("a new file is sorted before it can be skipped", unsorted == [])


def drill_models():
    print("2. a model adds a piece, orders the list and never removes one")
    diff = diff_of("src/a.py", hunk(["x"], ["z"], at=3), hunk(["y"], ["w"], at=9))
    diff += diff_of("tools/b.py", hunk(["q"], ["r"], at=5))
    found, must, proven = sorted_paths(diff)
    order = pr_text.reading_order(must, [{"id": "P2", "why": "first"}, {"id": "P9"}])
    ids = [piece["id"] for piece in order]
    ok = expect("the named piece leads, the unnamed one stays", ids == ["P2", "P1"])
    pr_text.add_pieces(must, proven, found, [{"file": "tools/b.py", "line": 5, "why": "money"}])
    ok &= expect("a changed line it names is added", must[-1]["path"] == "tools/b.py")
    pr_text.add_pieces(must, proven, found, [{"file": "src/c.py", "line": 7, "why": "caller"}])
    ok &= expect("an unchanged line it names is added as a place", must[-1]["new"] == 7)
    found, must, proven = sorted_paths(
        diff_of("src/a.py", hunk(["x"], ["z"], at=3)), pinned=["src/a.py"]
    )
    pr_text.add_pieces(must, proven, found, [{"file": "src/a.py", "line": 3, "why": "unsure"}])
    ok &= expect("a proven piece it names is read after all", len(must) == 1 and not proven)
    return ok


def page(diff, answer=None, facts=None, **sorting):
    found, must, proven = sorted_paths(diff, **sorting)
    whole = dict(ANSWER, **(answer or {}))
    return pr_text.render(whole, must, proven, found, dict(FACTS, **(facts or {})))


def drill_page():
    print("3. the page has every part, in the order of the format")
    text = page(diff_of("src/a.py", hunk(["x = 1"], ["x = 2"], where="def pin_of(row):")))
    parts = [pr_text.AUTHOR_LINE, "**In one sentence:**", "## Problem", "## Changes"]
    parts += ["**Before**", "**After**"]
    parts += [
        "## How to review this PR",
        "**You must read: 2 lines in 1 place**",
        "**You can skip: 0 lines**",
    ]
    parts += [
        "## Proof",
        "<summary>Show all 2 checks</summary>",
        "| Check | Input | Result |",
        "| All tests | commit abc | green |",
        "**Open findings of the AI review: 0**",
    ]
    parts += [
        "## You decide",
        "- Is one reason per price enough?",
        "## Risk",
        "Checks that did not run:",
        "- The checks of frontend/: not run: --pr does not run them",
        "How to undo it:",
        "## Not part of this",
        "- The colour of the reason.",
        "<summary>Agent context</summary>",
        "Wrote it: Model W",
        "Reviewed it: Model R",
    ]
    parts += [pr_text.MARK]
    places = [text.find(part) for part in parts]
    ok = expect("all parts are there, in order", -1 not in places and places == sorted(places))
    ok &= expect("the page starts with who wrote it", text.startswith(pr_text.AUTHOR_LINE + "\n"))
    ok &= expect("Proof holds no line that was not run", "NOT tested" not in text)
    ok &= expect(
        "a skipped check stands outside Proof",
        text.find("Checks that did not run:") > text.find("## Risk") > text.find("## Proof"),
    )
    empty = page("", {"you_decide": [], "not_part": []}, {"proof": [], "skipped": []})
    ok &= expect(
        "nothing ran: Proof says so", "## Proof\n\nOnly what was run.\n\nNothing was" in empty
    )
    ok &= expect(
        "empty sections are left out",
        "## You decide" not in empty
        and "## Not part of this" not in empty
        and "Checks that did not run" not in empty,
    )
    ok &= expect(
        "the piece shows file, function and lines", "`src/a.py:1` in `def pin_of(row):`" in text
    )
    ok &= expect("and the changed lines", "   +x = 2" in text)
    ok &= expect("the graph names the place in the list", "Reason, read 1" in text)
    ok &= expect("the colours are set by the pipeline", text.count("classDef new") == 2)
    ok &= expect("a pipe in a result does not break the table", "| A \\| B | in | x |" in text)
    ok &= expect("a new feature shows no Before", "**Before**" not in page("", {"before": ""}))
    return ok


def drill_nothing():
    print("4. nothing to read says why, and only claims an undo that happened")
    one = hunk(["x = 1"], ["x = 2"])
    text = page(diff_of("tools/a.py", one))
    ok = expect("no dangerous line", "**Nothing to read.** 0 lines in dangerous places." in text)
    text = page(diff_of("src/a.py", one), pinned=["src/a.py"])
    ok &= expect(
        "every dangerous line proven",
        "**Nothing to read.** 2 dangerous lines in 1 piece(s). Each" in text,
    )
    text = page(diff_of("src/a.py", one))
    ok &= expect("unproven: never 'Nothing to read'", "Nothing to read" not in text)
    meaning = [{"meaning": "empty is open", "input": "-", "output": "not connected"}]
    text = page(diff_of("tools/a.py", one), {"new_meanings": meaning})
    ok &= expect(
        "a new meaning is read as one example",
        "Nothing to read" not in text and "Example: `-` -> `not connected`" in text,
    )
    many = hunk([], ["v = " + str(number) for number in range(90)])
    text = page(diff_of("src/a.py", many))
    ok &= expect("over 30 lines proposes a split", "consider asking for a split" in text)
    ok &= expect("a long piece says what it cuts", "50 more lines are under Files changed" in text)
    rule = "word " * 80
    text = page(diff_of("AGENTS.md", hunk([rule + "may ask"], [rule + "never asks"])))
    ok &= expect(
        "a change late in a long line is shown", "may ask" in text and "never asks" in text
    )
    text = page(diff_of("AGENTS.md", hunk([], ["x" * 2100])))
    ok &= expect("a longer line says what it cuts", "[cut: 101 more characters under" in text)
    text = page(diff_of("AGENTS.md", hunk([], ["y" * 1900] * 40), hunk([], ["z"] * 40, at=90)))
    ok &= expect("a huge piece still fits the page", "more lines are under Files" in text)
    quiet = page(diff_of("src/a.py", one), quiet=["src/a.py"])
    ok &= expect(
        "comments in a dangerous place are called that",
        "**Nothing to read.** 2 lines in dangerous places, and they change comments or layout only"
        in quiet
        and "(2 comments or layout only)" in quiet,
    )
    both = diff_of("src/a.py", one) + diff_of("src/b.py", one)
    quiet = page(both, quiet=["src/a.py"], pinned=["src/b.py"])
    ok &= expect("also beside proven ones", "2 more change comments or layout only." in quiet)
    return ok


def refused(answer):
    try:
        pr_text.check_answer(dict(ANSWER, **answer))
    except pr_text.TextError:
        return True
    return False


def drill_refusals():
    print("5. an incomplete answer is refused, people's words below the mark stay")
    ok = expect("the full answer passes", not refused({}))
    ok &= expect("no risk", refused({"risk": " "}))
    ok &= expect("an answer without the optional lists passes", not refused({"you_decide": None}))
    for name in ("you_decide", "not_part", "bugs"):
        ok &= expect(name + " that is no list is refused", refused({name: "x"}))
        ok &= expect(name + " with a blank line is refused", refused({name: [" "]}))
    ok &= expect("four changes", refused({"changes": ["a", "b", "c", "d"]}))
    ok &= expect("a graph that is no flowchart LR", refused({"after": "graph TD\n a-->b"}))
    ok &= expect("a graph that closes its fence", refused({"after": "flowchart LR\n```\n# x"}))
    new = "new\n" + pr_text.MARK + "\n"
    kept = pr_text.keep_below("old\r\n" + pr_text.MARK + "\r\nmy verdict\r\n", new)
    ok &= expect("the words stay, the old text goes", kept == new + "my verdict\n")
    ok &= expect("a text without the mark is not ours", pr_text.keep_below("by hand", new) is None)
    return ok


def fails(function, *args):
    try:
        function(*args)
    except pr_text.TextError:
        return True
    return False


def drill_hiding():
    print("6. no sentence can hide a part of the page")
    one = diff_of("src/a.py", hunk(["x = 1"], ["x = 2"]))
    ok = True
    for bad in ("close a <details> block", "<!-- note", "~~~ note", "```", "a \\`<details>` b"):
        for field in ("one_sentence", "problem", "risk", "notice", "undo"):
            text = page(one, {field: bad})
            rest = text.replace("<details>\n<summary>", "").replace(pr_text.MARK, "")
            hidden = "<details>" in rest or "<!--" in rest or "\n~~~" in rest
            fences = text.count("```mermaid") * 2 + text.count("````diff") * 2
            ok &= expect(field + " with " + bad[:9], not hidden and text.count("```") == fences)
    found, must, proven = sorted_paths(one)
    pr_text.reading_order(must, [{"id": "P1", "why": "a <details> here"}])
    text = pr_text.render(ANSWER, must, proven, found, FACTS)
    ok &= expect("a reason of a piece neither", "a &lt;details> here" in text)
    ok &= expect("code in a sentence stays code", pr_text.plain("`a < b` & c") == "`a < b` &amp; c")
    return ok


def drill_odd_answers():
    print("7. an odd answer stops the page, it is never dropped")
    diff = diff_of("tools/pay.py", hunk(["q"], ["r"], at=5))
    gone = "diff --git a/tools/old.py b/tools/old.py\ndeleted file mode 100644\n"
    gone += "@@ -1,2 +0,0 @@\n-a\n-b\n"
    near = diff_of("tools/n.py", hunk(["a"], ["b"], at=3)) + "@@ -5,1 +4,0 @@\n-check_money()\n"
    ok = True
    odd = ["tools/pay.py:5", {"file": "tools/pay.py", "line": 5}, [{"line": 5}]]
    odd += [["tools/pay.py:5"], [{"file": "tools/pay.py"}]]
    for wanted in odd:
        ok &= expect(str(wanted), fails(pr_text.add_pieces, [], [], [], wanted))
    for name, text, path, line, want in (
        ("a line number as text", diff, "tools/pay.py", "5", ["-q", "+r"]),
        ("a path with ./", diff, "./tools/pay.py", 5, ["-q", "+r"]),
        ("a full path", diff, "C:\\t\\tools\\pay.py", 5, ["-q", "+r"]),
        ("a deleted file by its old line", gone, "tools/old.py", 2, ["-a", "-b"]),
        ("a deletion beside another piece", near, "tools/n.py", 4, ["-check_money()"]),
    ):
        found, must, proven = sorted_paths(text)
        pr_text.add_pieces(must, proven, found, [{"file": path, "line": line, "why": "money"}])
        ok &= expect(name + " finds its piece", [piece["lines"] for piece in must] == [want])
    found, must, proven = sorted_paths(diff)
    for _time in (1, 2):
        pr_text.add_pieces(must, proven, found, [{"file": "src/c.py", "line": 7}])
    ok &= expect("a place named twice is listed once", len(must) == 1)
    for meanings in ("empty is open", {"meaning": "x"}, ["x"], [{"input": "-"}]):
        bad = {"new_meanings": meanings}
        ok &= expect("meanings " + str(meanings), fails(pr_text.add_meanings, [], bad))
    known = pr_text.add_meanings([], {"new_meanings": [{"meaning": "x"}]})
    ok &= expect("a meaning named once stays", len(pr_text.add_meanings(known, {})) == 1)
    return ok


def drill_meanings():
    print("10. a second attempt keeps the new meanings of the first and only adds")
    first = {"meaning": "empty is open", "input": "-", "output": "not connected"}
    told = pr_text.known_meanings([first])
    ok = expect("nothing known, nothing told", pr_text.known_meanings([]) == "")
    ok &= expect("the known meaning is told word for word", '"meaning": "empty is open"' in told)
    ok &= expect("the attempt may only add", "only add" in told and "never reword or drop" in told)
    known = pr_text.add_meanings([first], {"new_meanings": [dict(first, meaning="Empty is OPEN")]})
    ok &= expect("the same words again are not counted twice", len(known) == 1)
    other = {"meaning": "a dash is a gap", "input": "-", "output": "none"}
    ok &= expect(
        "a new one is added", len(pr_text.add_meanings(known, {"new_meanings": [other]})) == 2
    )
    ok &= expect(
        "the example may be corrected, the meaning not", "may change only to correct" in told
    )
    wrong = {"meaning": "a dash is open", "input": "--", "output": "price 1"}
    fixed = dict(wrong, input="-", output="not connected")
    known = pr_text.add_meanings([dict(wrong)], {"new_meanings": [fixed]})
    ok &= expect(
        "the same meaning with a corrected example takes the new input and output",
        known == [fixed],
    )
    return ok


def drill_tried():
    print("11. the cases a run tried stand in Proof; without them the page is as before")
    ok = expect("no list, no row", pr_text.tried_rows(None) == [])
    tried = [{"case": "an empty cell", "result": "price is null", "ok": True, "checked": True}]
    tried.append({"case": "a split table", "result": "price 3 missing", "ok": False})
    rows = pr_text.tried_rows(tried)
    ok &= expect(
        "a case that went well", rows[0] == ("Tried", "an empty cell", "as wanted: price is null")
    )
    tried.append({"case": "a merged cell", "result": "price 4 doubled", "ok": False})
    rows = pr_text.tried_rows(tried)
    failed = ("Tried", "2 more inputs", "did not go as wanted; counted under the open findings")
    ok &= expect("failed ones are one row, by number only", rows[1:] == [failed])
    text = page("", facts={"proof": list(FACTS["proof"]) + rows})
    ok &= expect(
        "they are rows of Proof", "| Tried | an empty cell | as wanted: price is null |" in text
    )
    hidden = ("a split table", "price 3 missing", "a merged cell", "price 4 doubled")
    ok &= expect(
        "neither the case nor the result of a failed one is on the page",
        not any(word in text for word in hidden),
    )
    print("11b. a value that was only printed was compared with nothing, so it is no 'as wanted'")
    loose = [{"case": "minus three", "result": "-2", "ok": True, "checked": False}]
    loose.append({"case": "minus five", "result": "-3", "ok": True})
    said = pr_text.tried_rows(loose)
    ok &= expect(
        "unchecked: 'gave -2, not compared with anything'",
        said[0] == ("Tried", "minus three", "gave -2, not compared with anything"),
    )
    ok &= expect(
        "no checked field is no comparison either, never the child's word",
        said[1] == ("Tried", "minus five", "gave -3, not compared with anything"),
    )
    text = page("", facts={"proof": list(FACTS["proof"]) + said})
    ok &= expect("  the page never says 'as wanted' for them", "as wanted" not in text)
    one = pr_text.tried_rows([{"case": "a split table", "result": "x", "ok": False}])
    ok &= expect("one failed is '1 more input'", one == [("Tried", "1 more input", failed[2])])
    for bad in ("x", [{"result": "r", "ok": True}], [{"case": "c", "result": "r"}], ["c"]):
        ok &= expect(
            "an odd tried list stops the page: " + str(bad)[:30], fails(pr_text.tried_rows, bad)
        )
    return ok


def drill_small_print():
    print("8. what git says beside the lines, and checks that only look like checks")
    kept = '    ok &= expect("limit", f() == 2)'
    drill = "tests/drill_x.py"
    commented = hunk([kept], ['    # ok &= expect("limit", f() == 2)'])
    always = hunk([kept], ['    ok &= expect("limit", True)'])
    ok = expect("a commented-out check is a removed one", must_read(drill, commented) == 1)
    ok &= expect("one that is always True as well", must_read(drill, always) == 1)
    renamed = hunk(["LIMIT = 2"], ["PIN_LIMIT = 999"])
    ok &= expect("a new name is read", must_read("src/a.py", renamed, pinned=["src/a.py"]) == 1)
    mode = "diff --git a/src/a.py b/src/a.py\nold mode 100644\nnew mode 100755\n"
    text = page(mode + hunk(["x = 1"], ["x = 2"]), pinned=["src/a.py"])
    ok &= expect("a file mode beside text is said", "(the file mode changed)" in text)
    ok &= expect("places are counted too", "**You must read: 2 lines in 2 places**" in text)
    end = "@@ -1,1 +1,1 @@\n-x\n\\ No newline at end of file\n+x\n"
    text = page(diff_of("src/a.py", end))
    ok &= expect("a lost final newline is visible", "-x [no newline at the end" in text)
    text = page(diff_of("src/a.py", hunk(["a\r"], ["a\u2028b ````"])))
    ok &= expect("a line is shown as it is", "+a\u2028b ````" in text and "-a\u240d" in text)
    text = page("diff --git a/tools/t.bin b/tools/t.bin\nBinary files differ\n")
    ok &= expect("a skipped binary file is named", "`tools/t.bin` (no text lines" in text)
    return ok


def drill_updates():
    print("9. the second and third update of a page that shows the mark as code")
    diff = diff_of(".claude/hooks/pr_text.py", hunk([], ['MARK = "x"', pr_text.MARK]))
    first = page(diff)
    second = pr_text.keep_below(first + "my words\n", page(diff)) or ""
    third = pr_text.keep_below(second, page(diff)) or ""
    ok = expect(
        "one Proof section, the words kept", third.count("## Proof") == 1 and second == third
    )
    ok &= expect("the words are there once", third.count("my words") == 1)
    long = first + "y" * 60000
    ok &= expect("too long with the words: refused", fails(pr_text.keep_below, long, first))
    old = pr_text.outdated(first, "abc") or ""
    again = pr_text.outdated(old, "def") or ""
    ok &= expect("the warning leads the old text", old.startswith(pr_text.OUTDATED))
    ok &= expect("it stands there once", again.count(pr_text.OUTDATED) == 1 and "def" in again)
    ok &= expect("and goes with the update", pr_text.keep_below(again, first) == first)
    ok &= expect("a person's text gets none", pr_text.outdated("by hand", "abc") is None)
    return ok


def main():
    ok = drill_rule()
    ok &= drill_every_file()
    ok &= drill_models()
    ok &= drill_page()
    ok &= drill_nothing()
    ok &= drill_refusals()
    ok &= drill_hiding()
    ok &= drill_odd_answers()
    ok &= drill_small_print()
    ok &= drill_updates()
    ok &= drill_meanings()
    ok &= drill_tried()
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
