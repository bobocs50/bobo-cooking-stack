"""The text of a pull request ship.py --pr opens: which changed pieces the user must read, and the
page around them. Pure functions, no git and no model; tests/drill_pr_text.py calls them.

Adapt per repo: PLACES (folders where a mistake does damage nobody notices: the product code, the
hooks, CI), GATE and GATE_SETTINGS (the files that decide whether the gate can go red) and RULES
(files only the owner decides; a script that guards money belongs there too).

The must-read rule: the default is "read nothing". A piece is one hunk of
`git diff -U0 --no-renames`, and three questions are asked of it:

1. owner_only()   may only the user decide it? Then it is read even when a test covers it.
2. dangerous()    does it lie in a place where a mistake does damage nobody notices? A fixed list.
3. proven         was it undone and did a test fail? mutation_check.py undoes whole files, so a
                  piece counts as proven only when it is the only piece of a file that was pinned
                  and changes lines that were there before: without a new file or function any
                  test that imports it fails, whatever it checks. Every other one is read.

The models may add a piece and never remove one. They write the sentences and the graphs; every
number, check result and code line on the page comes from ship.py.
"""

import json
import re

import mutation_check

PLACES = ("src/", ".claude/", ".github/workflows/", ".githooks/")
GATE = ("run_drills.py", "_drill.py", "commit_range.py", "untested.txt", "pyright_baseline.txt")
GATE_SETTINGS = ("ruff.toml", "pyrightconfig.json", "greptile.json")
RULES = re.compile(
    r"^(?:\.claude/hooks/guard_[^/]*|\.claude/(?!.*\.py$).*|\.github/(?!workflows/|ISSUE_TEMPLATE/).*"
    r"|(?:.*/)?(?:AGENTS|CLAUDE|copilot-instructions)\.md"
    r"|docs/(?:DECISIONS|REQUIREMENTS)\.md|(?:.*/)?\.gitignore)$"
)
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")
PIECE_ID = re.compile(r"\bread (P\d+)\b")
SPLIT_OVER = 30
PIECE_LINES = 40
SHOWN_CHARACTERS = 40000
LONG_LINE = 2000
LISTED_CHARACTERS = 300
BODY_LIMIT = 60000
MARK = "<!-- ship.py rewrites everything above this line at each push; write below it -->"
OUTDATED = "> **This text is out of date.**"
CLASSES = (
    "  classDef new fill:#c8e6c9,stroke:#2e7d32,color:#000\n"
    "  classDef changed fill:#fff59d,stroke:#f9a825,color:#000\n"
    "  classDef same fill:#eeeeee,stroke:#9e9e9e,color:#000\n"
)
TEXT_FIELDS = ("title", "one_sentence", "problem", "risk", "notice", "undo")
LIST_FIELDS = ("you_decide", "not_part", "bugs")
RAISED = "## Raised while writing this text, not verified"
RAISED_CHARACTERS = 1000
AUTHOR_LINE = "> Claude wrote this text, not the owner of the repo. " + (
    "The owner has not approved anything in it."
)


class TextError(Exception):
    """The model's answer lacks a part the page needs."""


def pieces(diff):
    found = []
    for path, text in mutation_check.split_sections(diff):
        piece = None
        mode = False
        for line in text.split("\n"):
            match = HUNK.match(line)
            if match:
                piece = new_piece(found, path, match.group(5).strip())
                piece["old"] = int(match.group(1))
                piece["new"] = int(match.group(3))
                piece["span"] = int(match.group(4) or 1)
            elif piece is None:
                mode = mode or line.startswith("old mode ")
            elif line.startswith(("+", "-")):
                piece["lines"].append(line.replace("\r", "\u240d"))
            elif line.startswith("\\") and piece["lines"]:
                piece["lines"][-1] += " [no newline at the end of the file]"
        if mode:
            new_piece(found, path, "")["note"] = "the file mode changed"
        elif piece is None:
            new_piece(found, path, "")["note"] = "no text lines: a binary or an empty file"
    return found


def new_piece(found, path, where):
    piece = {"id": "P" + str(len(found) + 1), "path": path, "where": where, "lines": []}
    piece.update(
        {"old": 0, "new": 0, "span": 0, "note": "", "why": "", "reason": "", "quiet": False}
    )
    found.append(piece)
    return piece


def is_prompt(path):
    return "prompt" in path.lower() or path.startswith(".claude/hooks/ship_briefs/")


def loses_check(piece):
    """More checks removed than added; one that is commented out or always True is no check."""
    if not piece["path"].startswith("tests/"):
        return False
    net = 0
    for line in piece["lines"]:
        code = line[1:].strip()
        if code.startswith("#") or not re.search(r"\b(?:expect\(|assert\b)", code):
            continue
        if line.startswith("-"):
            net -= 1
        elif not re.search(r",\s*True\s*,?\s*\)|\bassert\s+True\b", code):
            net += 1
    return net < 0


def dangerous(piece):
    path = piece["path"]
    if path in GATE_SETTINGS or path.startswith("tests/") and path[len("tests/") :] in GATE:
        return True
    return path.startswith(PLACES) or owner_only(piece) != ""


def owner_only(piece):
    path = piece["path"]
    if is_prompt(path):
        return "a prompt: only you decide it"
    if RULES.match(path):
        return "a rule or decision, such as what an agent may open, spend or delete: only you decide it"
    if loses_check(piece):
        return "a check is removed: only you decide it"
    return ""


def only_adds(piece):
    """New code, or a new name for old code: undoing it breaks the import, which says nothing
    about what the code does."""
    removed = False
    names = {"+": set(), "-": set()}
    for line in piece["lines"]:
        if re.match(r"\+\s*(?:async\s+def|def|class)\b", line):
            return True
        named = re.match(r"([+-])([A-Za-z_]\w*)\s*(?::[^=]+)?=(?!=)", line)
        if named:
            names[named.group(1)].add(named.group(2))
        if line.startswith("-"):
            removed = True
    return not removed or bool(names["+"] - names["-"])


def sort_pieces(found, quiet, pinned):
    """(must read, proven by a test) among the pieces; quiet files hold comments only."""
    per_file = {}
    for piece in found:
        per_file[piece["path"]] = per_file.get(piece["path"], 0) + 1
    must = []
    proven = []
    for piece in found:
        if not dangerous(piece):
            continue
        if piece["path"] in quiet and not is_prompt(piece["path"]):
            piece["quiet"] = True
            continue
        reason = owner_only(piece)
        if reason:
            piece["why"] = reason
            must.append(piece)
        elif only_adds(piece):
            piece["why"] = "new code: no run shows that a test checks what it does"
            must.append(piece)
        elif piece["path"] in pinned and per_file[piece["path"]] == 1:
            proven.append(piece)
        else:
            piece["why"] = "no run shows that a test fails when exactly this piece is undone"
            must.append(piece)
    return must, proven


def same_place(piece, path, line):
    if path != piece["path"] and not path.endswith("/" + piece["path"]):
        return False
    if piece["new"] == 0 and piece["span"] == 0:
        return True
    if piece["span"] == 0:
        return line in (piece["new"], piece["new"] + 1)
    return piece["new"] <= line < piece["new"] + piece["span"]


def add_pieces(must, proven, found, wanted):
    """The pieces a model wants read as well. A place that is no piece is kept as a bare line; an
    entry that cannot be read stops the page, it is never dropped."""
    if not isinstance(wanted, list):
        raise TextError("the lines to read as well are not a list")
    for item in wanted:
        if not isinstance(item, dict) or not one_line(item.get("file")):
            raise TextError("a line to read as well has no file")
        if not re.fullmatch(r"\d+", str(item.get("line"))):
            raise TextError("a line to read as well has no line number")
        path = str(item["file"]).strip().replace("\\", "/").removeprefix("./")
        line = int(item["line"])
        hits = []
        for piece in found:
            if same_place(piece, path, line):
                hits.append(piece)
        if not hits:
            hits = [new_piece(found, path, "")]
            hits[0].update({"new": line, "span": 1, "note": "not a changed line"})
        for hit in hits:
            if hit not in must:
                hit["why"] = one_line(item.get("why")) or "added by the reviewer"
                must.append(hit)
            if hit in proven:
                proven.remove(hit)


def reading_order(must, reading):
    """The order and reasons the model gave; a piece it left out stays on the list, at the end."""
    ordered = []
    for item in reading if isinstance(reading, list) else []:
        if not isinstance(item, dict):
            continue
        for piece in must:
            if piece["id"] == item.get("id") and piece not in ordered:
                ordered.append(piece)
                piece["reason"] = one_line(item.get("why"))
    for piece in must:
        if piece not in ordered:
            ordered.append(piece)
    return ordered


def one_line(value):
    return " ".join(str(value or "").split())


def plain(value):
    """One line of text that cannot hide what follows it: no HTML, no comment, no code fence.
    Short `code` stays code."""
    text = one_line(value)
    parts = text.split("`")
    if len(parts) % 2 == 0 or "``" in text or "\\`" in text:
        parts = [text.replace("`", "'")]
    for number in range(0, len(parts), 2):
        parts[number] = parts[number].replace("&", "&amp;").replace("<", "&lt;")
    text = "`".join(parts)
    return "\\" + text if text.startswith("~~~") else text


def count_of(number, word):
    return str(number) + " " + word + ("" if number == 1 else "s")


def line_count(found):
    total = 0
    for piece in found:
        total += len(piece["lines"])
    return total


def check_answer(answer):
    for name in TEXT_FIELDS:
        if not isinstance(answer.get(name), str) or not answer[name].strip():
            raise TextError("the pull request text has no " + name)
    items = answer.get("changes")
    if not isinstance(items, list) or not items or not all(one_line(item) for item in items):
        raise TextError("the pull request text has no changes")
    for name in LIST_FIELDS:
        items = answer.get(name)
        if items is None:
            continue
        if not isinstance(items, list) or not all(one_line(item) for item in items):
            raise TextError("the " + name + " of the pull request text are not a list of lines")
    if len(answer["changes"]) > 3:
        raise TextError("the pull request text has more than 3 changes")
    for name in ("before", "after"):
        graph = str(answer.get(name) or "").strip()
        if graph and (not graph.startswith("flowchart LR") or "```" in graph):
            raise TextError("the " + name + " graph is not a flowchart LR")


def usable(function, *args):
    """Why an entry of the answer cannot be used, "" when it can."""
    try:
        function(*args)
    except (TextError, ValueError) as error:
        return str(error)
    return ""


def repair(answer, tried):
    """Makes every part of the writer's answer usable, so that its content or wording never stops a
    run. Returns (raised, left out): what the writer names as a bug or a doubt with the lines and
    meanings that could not be read, and what was wrong with the rest. Nothing goes unsaid. A
    missing title or one_sentence is no text at all: check_answer still refuses that."""
    raised = []
    left = []
    for name in LIST_FIELDS + ("changes", "also_read", "new_meanings", "questions"):
        items = answer.get(name) or []
        answer[name] = []
        for item in items if isinstance(items, list) else [items]:
            if one_line(item):
                answer[name].append(item)
    for bug in answer["bugs"]:
        raised.append(one_line(bug))
    for name in TEXT_FIELDS[2:]:
        if not isinstance(answer.get(name), str) or not answer[name].strip():
            answer[name] = "The writer of this text named none."
            left.append("the writer gave no " + name)
    for change in answer["changes"][3:]:
        left.append("a further change: " + one_line(change))
    answer["changes"] = answer["changes"][:3] or ["The writer of this text named none."]
    for name in ("before", "after"):
        graph = str(answer.get(name) or "").strip()
        usual = isinstance(answer.get(name), str) and graph.startswith("flowchart LR")
        if not usual or "```" in graph:
            answer[name] = ""
            if graph or name == "after":
                left.append("the " + name + " graph is missing or no flowchart LR, left out")
    for name, notes in (("also_read", raised), ("new_meanings", raised), ("questions", left)):
        kept = []
        for item in answer[name]:
            if name == "also_read":
                why = usable(add_pieces, [], [], [], [item])
            elif name == "new_meanings":
                why = usable(add_meanings, [], {name: [item]})
            else:
                why = usable(questions, {name: [item]}, tried)
            if why:
                notes.append(why + ": " + json.dumps(item, ensure_ascii=False))
            else:
                kept.append(item)
        answer[name] = kept
    return raised, left


def raised_part(raised):
    """What the writer raised, folded like the open findings: the owner's verdict comes first."""
    if not raised:
        return ""
    text = RAISED + "\n\n<details>\n<summary>" + count_of(len(raised), "point")
    text += ". Read after you have written your verdict; nobody checked them</summary>\n\n"
    room = SHOWN_CHARACTERS // 8
    for number, said in enumerate(raised):
        if len(said) > RAISED_CHARACTERS:
            said = said[:RAISED_CHARACTERS] + " [cut, whole in the run file]"
        if len(plain(said)) > room:
            text += "- " + str(len(raised) - number) + " more in the run file\n"
            break
        room -= len(plain(said))
        text += "- " + plain(said) + "\n"
    return text + "\n</details>\n\n"


def graph_block(title, graph, order):
    numbers = {}
    for position, piece in enumerate(order, 1):
        numbers[piece["id"]] = "read " + str(position)

    def renumber(match):
        return numbers.get(match.group(1), "")

    text = PIECE_ID.sub(renumber, graph.strip())
    return "**" + title + "**\n\n```mermaid\n" + text + "\n" + CLASSES + "```\n\n"


def piece_place(piece):
    place = "`" + piece["path"].replace("`", "'")
    if piece["new"]:
        place += ":" + str(piece["new"])
    place += "`"
    if piece["where"]:
        place += " in `" + piece["where"].replace("`", "'")[:100] + "`"
    return place


def shown_line(line):
    left = len(line) - LONG_LINE
    if left > 0:
        line = line[:LONG_LINE] + " [cut: " + str(left) + " more characters under Files changed]"
    return "   " + line + "\n"


def piece_code(piece, room):
    """The changed lines as a block of at most `room` characters; what is cut is said."""
    if not piece["lines"]:
        return "   (" + piece["note"] + ")\n"
    shown = ""
    count = 0
    for line in piece["lines"][:PIECE_LINES]:
        if len(shown) + len(shown_line(line)) > room:
            break
        shown += shown_line(line)
        count += 1
    text = "\n   ````diff\n" + shown + "   ````\n" if shown else ""
    left = len(piece["lines"]) - count
    if left:
        text += "\n   " + str(left) + " more lines are under Files changed.\n"
    return text


def reading_part(order, proven, found, meanings):
    count = line_count(order)
    silent = []
    for piece in found:
        if piece["quiet"] and piece not in order:
            silent.append(piece)
    comments = str(line_count(silent)) if silent else ""
    text = "## How to review this PR\n\n"
    if order or meanings:
        text += "**You must read: " + count_of(count, "line") + " in "
        text += count_of(len(order), "place")
        text += " and " + count_of(len(meanings), "new meaning") if meanings else ""
        text += "**\n\n"
        if count > SPLIT_OVER:
            text += "That is more than " + str(SPLIT_OVER) + " lines: consider asking for a split."
            text += "\n\n"
    elif proven:
        text += "**Nothing to read.** " + str(line_count(proven)) + " dangerous lines in "
        text += str(len(proven)) + " piece(s). Each piece was undone, and a test failed every time."
        text += (
            " " + comments + " more change comments or layout only." if comments else ""
        ) + "\n\n"
    elif comments:
        text += "**Nothing to read.** " + comments + " lines in dangerous places, and they change "
        text += "comments or layout only.\n\n"
    else:
        text += "**Nothing to read.** 0 lines in dangerous places.\n\n"
    room = SHOWN_CHARACTERS
    for number, piece in enumerate(order, 1):
        text += str(number) + ". " + piece_place(piece) + ": " + plain(piece["why"])
        text += (". " + plain(piece["reason"]) if piece["reason"] else "") + "\n"
        code = piece_code(piece, room)
        text += code + "\n"
        room -= len(code)
    for item in meanings:
        text += "- A new meaning, only you decide it: " + plain(item.get("meaning"))
        text += ". Example: `" + one_line(item.get("input")).replace("`", "'") + "` -> `"
        text += one_line(item.get("output")).replace("`", "'") + "`\n"
    if meanings:
        text += "\n"
    return text + skip_part(order, proven, found)


def skip_part(order, proven, found):
    groups = {}
    bare = []
    for piece in found:
        if piece in order:
            continue
        if not piece["lines"]:
            bare.append(piece_place(piece) + " (" + piece["note"] + ")")
            continue
        if piece in proven:
            kind = "undone by the pipeline, and a test failed"
        elif piece["path"].startswith("tests/"):
            kind = "tests"
        elif piece["path"].endswith(".md"):
            kind = "docs"
        elif piece["quiet"]:
            kind = "comments or layout only"
        else:
            kind = "outside the dangerous places"
        groups[kind] = groups.get(kind, 0) + len(piece["lines"])
    total = 0
    words = []
    for kind, count in groups.items():
        total += count
        words.append(str(count) + " " + kind)
    words += bare
    text = "**You can skip: " + str(total) + " lines**"
    return text + (" (" + "; ".join(words) + ")" if words else "") + "\n\n"


def add_meanings(known, answer):
    """The new meanings of every attempt; one named once is never dropped, one named again in the
    same words is not added twice, and its input and output are taken from the later attempt, so
    an example the check found wrong and the writer corrected stands corrected."""
    items = answer.get("new_meanings") or []
    if not isinstance(items, list):
        raise TextError("the new meanings are not a list")
    for item in items:
        if not isinstance(item, dict) or not one_line(item.get("meaning")):
            raise TextError("a new meaning does not say what it is")
        named = one_line(item.get("meaning")).lower()
        same = None
        for old in known:
            if one_line(old.get("meaning")).lower() == named:
                same = old
        if same is None:
            known.append(item)
            continue
        for name in ("input", "output"):
            if name in item:
                same[name] = item[name]
    return known


def known_meanings(known):
    """What the next attempt is told: the new meanings named so far, which it may only add to; the
    meaning stays word for word, its example may be corrected."""
    if not known:
        return ""
    text = "\n\nNew meanings your last text named. Repeat each meaning word for word in"
    text += " new_meanings and only add one that is not here; never reword or drop one. Its input"
    text += " and output may change only to correct an example the check found wrong:\n"
    for item in known:
        text += "- " + json.dumps(item, ensure_ascii=False) + "\n"
    return text


def tried_counts(tried):
    """How many unusual cases were tried, and of them: correct (compared, as wanted), loose (ran,
    compared with nothing) and wrong (not as wanted, the dismissed ones included); the three add
    up. A case marked normal is no unusual input and is not counted; one that did not go as wanted
    is named by normal_wrong instead."""
    counts = {"all": 0, "correct": 0, "loose": 0, "wrong": 0}
    for item in tried or []:
        if item.get("normal") is True:
            continue
        counts["all"] += 1
        if item.get("ok") is True and item.get("checked") is True:
            counts["correct"] += 1
        elif item.get("ok") is True:
            counts["loose"] += 1
        else:
            counts["wrong"] += 1
    return counts


QUESTIONS = 2
TECHNICAL = re.compile(r"\b(?:float|exception|assert|intent)s?\b", re.IGNORECASE)


def questions(answer, tried):
    """The writer's questions on inputs whose right answer nobody gave, as lines of You decide: at
    most QUESTIONS, the rest stay in the fold. Each names a tried case of the record that ran and was
    compared with nothing, and the output it gave there; any other stops the page."""
    items = answer.get("questions") or []
    if not isinstance(items, list):
        raise TextError("the questions are not a list")
    lines = []
    for item in items[:QUESTIONS]:
        if not isinstance(item, dict) or not one_line(item.get("question")):
            raise TextError("a question does not say what it asks")
        if TECHNICAL.search(one_line(item["question"])):
            raise TextError("a question uses a technical word: " + one_line(item["question"]))
        found = None
        for case in tried or []:
            if one_line(case.get("case")) == one_line(item.get("case")):
                found = case
        if found is None or found.get("ok") is not True or found.get("checked") is True:
            raise TextError("a question names no tried case that ran without a right answer")
        output = one_line(found.get("now") or found.get("result"))
        if one_line(item.get("output")) != output:
            raise TextError("a question shows an output the run did not record: " + output)
        line = "`" + one_line(found["case"]).replace("`", "'") + "` gives `"
        lines.append(line + output.replace("`", "'") + "`. " + plain(item["question"]))
    return lines


def normal_wrong(tried):
    """The cases marked normal that did not go as wanted, dismissed or not."""
    found = []
    for item in tried or []:
        if item.get("normal") is True and item.get("ok") is not True:
            found.append(item)
    return found


def normal_said(failed):
    """A normal input that did not go as wanted in plain words, the first one named."""
    item = failed[0]
    said = one_line(item.get("case")) + ": " + one_line(item.get("result") or item.get("now"))
    if item.get("carried") is True:
        said += " in an earlier run of the branch, not run again"
    if one_line(item.get("dismissed")):
        said += " (the owner answered: " + one_line(item["dismissed"]) + ")"
    if len(failed) == 1:
        return "a normal input did not go as wanted: " + said
    return count_of(len(failed), "normal input") + " did not go as wanted, the first: " + said


def unusual_line(tried):
    """The Unusual inputs line: only the inputs whose answer was compared, correct or wrong; one
    that ran with no right answer given is counted in the fold's title, never as correct. A normal
    input that did not go as wanted is named here too, and then nothing reads 'all correct'. A
    case carried from an earlier run is said to be one, since it did not run in this one."""
    counts = tried_counts(tried)
    failed = normal_wrong(tried)
    checked = counts["correct"] + counts["wrong"]
    if checked == 0:
        said = "none checked"
    elif counts["wrong"] == 0 and not failed:
        said = str(checked) + " checked, all correct"
    else:
        said = str(checked) + " checked, " + str(counts["correct"]) + " correct, "
        said += str(counts["wrong"]) + " wrong"
    carried = 0
    for item in tried or []:
        carried += item.get("normal") is not True and item.get("carried") is True
    if carried:
        said += " (" + str(carried) + " of them in an earlier run of the branch, not run again)"
    if failed:
        said += "; " + normal_said(failed)
    return said


def unanswered(tried):
    """How many unusual tried cases ran with no right answer given: with the checked ones of
    unusual_line they add up to the unusual inputs. A normal one stands in its row only."""
    count = 0
    for item in tried or []:
        if item.get("normal") is True:
            continue
        if item.get("ok") is True and item.get("checked") is not True:
            count += 1
    return count


def tried_rows(tried):
    """The cases a run tried by hand, as rows of the proof table; none when the run has no list.
    A case that went wrong is an open finding, counted there, so only their number stands here;
    one the owner dismissed stands alone, with the owner's reason. Only a case whose "checked" is
    true compared what came back with anything; any other reads as not compared."""
    if tried is None:
        return []
    if not isinstance(tried, list):
        raise TextError("the tried cases of the run are not a list")
    rows = []
    failed = 0
    for item in tried:
        if not isinstance(item, dict) or not one_line(item.get("case")):
            raise TextError("a tried case does not say what was tried")
        if not isinstance(item.get("ok"), bool):
            raise TextError("a tried case does not say whether it went as wanted")
        label = "Tried, a normal input" if item.get("normal") is True else "Tried"
        if item["ok"] and item.get("carried") is True:
            label += ", in an earlier push, before src/ changed again"
        if item["ok"] and item.get("checked") is True:
            rows.append((label, item["case"], "as wanted: " + one_line(item.get("result"))))
        elif item["ok"]:
            said = "gave " + one_line(item.get("result")) + ", not compared with anything"
            rows.append((label, item["case"], said))
        elif one_line(item.get("dismissed")):
            said = "did not go as wanted"
            if item.get("carried") is True:
                said += " in an earlier run of the branch, not run again"
            said += "; the owner answered: " + one_line(item["dismissed"])
            rows.append((label, item["case"], said))
        else:
            failed += 1
    if failed:
        said = "did not go as wanted; counted under the open findings"
        rows.append(("Tried", count_of(failed, "more input"), said))
    return rows


def bullets(items):
    text = ""
    for item in items if isinstance(items, list) else []:
        text += "- " + plain(item) + "\n"
    return text


def cell(value):
    return plain(value).replace("|", "\\|")


def listed_part(listed):
    """The open findings the page names, folded: the owner's verdict comes first."""
    if not listed:
        return ""
    text = "<details>\n<summary>Open findings listed by name: " + str(len(listed))
    text += ". Read them after you have written your verdict</summary>\n\n"
    for item in listed:
        place = str(item.get("file")).replace("`", "'") + ":" + str(item.get("line"))
        said = one_line(item.get("claim"))
        if len(said) > LISTED_CHARACTERS:
            said = said[:LISTED_CHARACTERS] + " [cut, whole in the run file]"
        text += "- " + listed_label(item) + ", `" + place + "`: " + plain(said)
        if item.get("run"):
            text += " (from run " + plain(item["run"]) + ", not looked at again since)"
        text += "\n"
    return text + "\n</details>\n\n"


def listed_label(item):
    said = str(item.get("severity") or "error")
    return said + (", approved by the owner as it is" if item["outcome"] == "approved" else "")


def render(answer, order, proven, found, facts):
    """The page. facts: table (at most three rows of what goes in, before and now, shown first),
    headline (at most four pairs of label and line, shown below it and above the fold), proof
    (rows of check, input and result that ran, folded), unanswered (how many of those ran with no
    right answer given, named in the fold's title), questions (lines of You decide that ship.py
    checked against the record), listed (open findings named in a fold), raised (what the writer of
    the text raised, unverified), skipped (check and why it did not run), open, run, wrote,
    reviewed (pairs of job and who did it), commits, graph_note, second (lines on who reviewed
    src/), coauthors (trailer lines)."""
    text = AUTHOR_LINE + "\n\n"
    text += "**In one sentence:** " + plain(answer["one_sentence"]) + "\n\n"
    text += "## Problem\n\n" + plain(answer["problem"]) + "\n\n"
    text += "## Changes\n\n" + bullets(answer["changes"]) + "\n"
    if str(answer.get("before") or "").strip():
        text += graph_block("Before", answer["before"], order)
    if str(answer.get("after") or "").strip():
        text += graph_block("After", answer["after"], order)
        text += "Green is new, yellow is changed, grey is as before.\n\n"
    if facts.get("graph_note"):
        text += facts["graph_note"] + "\n\n"
    text += reading_part(order, proven, found, add_meanings([], answer))
    text += "## Proof\n\nOnly what was run.\n\n"
    if facts.get("table"):
        text += "| What goes in | Before | Now |\n|---|---|---|\n"
        for given, before, now in facts["table"]:
            text += "| " + cell(given) + " | " + cell(before) + " | " + cell(now) + " |\n"
        text += "\n"
    for label, said in facts.get("headline") or []:
        text += "- **" + plain(label) + ":** " + plain(said) + "\n"
    if facts["proof"]:
        title = "Show all " + str(len(facts["proof"])) + " checks"
        if facts.get("unanswered"):
            title += " (" + str(facts["unanswered"]) + " more ran, with no right answer given)"
        text += "\n<details>\n<summary>" + title + "</summary>\n\n"
        text += "| Check | Input | Result |\n|---|---|---|\n"
    else:
        text += "Nothing was run.\n"
    for check, given, result in facts["proof"]:
        text += "| " + cell(check) + " | " + cell(given) + " | " + cell(result) + " |\n"
    if facts["proof"]:
        text += "\n</details>\n"
    text += "\n**Open findings of the AI review: " + str(facts["open"]) + "**"
    listed = facts.get("listed") or []
    unnamed = facts["open"] - len(listed)
    if unnamed > 0 and listed:
        text += (
            ". What " + str(unnamed) + " of them say you see after you have written your verdict."
        )
    elif unnamed > 0:
        text += ". You see what they say after you have written your verdict."
    text += "\n\n" + listed_part(listed) + raised_part(facts.get("raised"))
    if answer.get("you_decide") or facts.get("questions"):
        text += "## You decide\n\n" + bullets(answer.get("you_decide"))
        for line in facts.get("questions") or []:
            text += "- " + line + "\n"
        text += "\n"
    text += "## Risk\n\n" + plain(answer["risk"]) + "\n\n"
    if facts.get("skipped"):
        text += "Checks that did not run:\n\n"
        for check, why in facts["skipped"]:
            text += "- " + plain(check) + ": " + plain(why) + "\n"
        text += "\n"
    text += "How you would notice: " + plain(answer["notice"]) + "\n\n"
    text += "How to undo it: " + plain(answer["undo"]) + "\n\n"
    if answer.get("not_part"):
        text += "## Not part of this\n\n" + bullets(answer["not_part"]) + "\n"
    text += "<details>\n<summary>Agent context</summary>\n\n"
    text += "- Wrote it: " + plain(facts["wrote"]) + "\n"
    for job, who in facts["reviewed"]:
        text += "- " + plain(job) + ": " + plain(who) + "\n"
    text += bullets(facts.get("second"))
    text += "- Pipeline run: " + facts["run"] + "\n\nDecisions:\n\n"
    text += (bullets(answer.get("decisions")) or "- none named\n") + "\nLeft out on purpose:\n\n"
    text += (bullets(answer.get("left_out")) or "- nothing named\n") + "\nCommits:\n\n"
    text += bullets(facts["commits"]) + "\n</details>\n\n"
    text += "\U0001f916 Generated with [Claude Code](https://claude.com/claude-code)\n\n"
    for line in facts.get("coauthors") or []:
        text += one_line(line) + "\n"
    text += "\n" + MARK if facts.get("coauthors") else MARK
    if len(text) > BODY_LIMIT:
        raise TextError("the pull request text is longer than GitHub takes; split the change")
    return text + "\n"


def keep_below(old, new):
    """The new text, with what people wrote below the mark of the old one; None when the old text
    was not written by ship.py. A mark inside shown code is not at the start of a line."""
    old = old.replace("\r\n", "\n")
    if "\n" + MARK not in old:
        return None
    text = new.rstrip("\n") + old.rsplit("\n" + MARK, 1)[1].rstrip("\n") + "\n"
    if len(text) > BODY_LIMIT:
        raise TextError("the text with what people wrote below it is longer than GitHub takes")
    return text


def outdated(old, commit):
    """The old text under a warning, for the time until the checks of a new push are green."""
    old = old.replace("\r\n", "\n")
    if "\n" + MARK not in old:
        return None
    if old.startswith(OUTDATED):
        old = old.split("\n\n", 1)[1]
    text = OUTDATED + " Commit " + commit + " was pushed after it was written, and its checks are "
    return text + "still running or red. Do not merge on this text.\n\n" + old
