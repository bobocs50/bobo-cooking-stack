#!/usr/bin/env python3
"""test_fc_task.py - the command that changes Tasks, Backlog and History. Run: python test_fc_task.py

fc_task.py is run as its own process on made-up crew.md files in a temp folder,
under a temp CLAUDE_CONFIG_DIR for the pointer check. The real ~/.claude is
never read or written. No git, no Claude session.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TASK = os.path.join(HERE, "fc_task.py")
FAILED = []

T1 = "2026-12-08 10:00"
T2 = "2026-12-08 10:05"

HEAD = "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n"

FULL = (
    "# Crew\n\nFirst mate: mate [r1]\n\n"
    "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n"
    "| api | aa | | user | 2026-12-08 09:00 | 0 |\n\nLaunch up to 0\n\n"
    "# Tasks\n\n" + HEAD + "| old | scout | api | - | - | reported | 2026-12-07 09:00 | |\n\n"
    "# Backlog\n\n| Item | Kind | From | Waits on |\n|---|---|---|---|\n"
    "| write the docs | ship | the order | nothing |\n| tune it | ship | a remark | old |\n\n"
    "# History\n\n## old\n- 2026-12-07 09:00 sent to api\n"
)


def check(label, condition, detail: object = ""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text, newline="\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(text.replace("\n", newline).encode("utf-8"))


def read(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8")


class Runner(object):
    def __init__(self, config):
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=config)

    def __call__(self, repo, *args, **kw):
        argv = [sys.executable, TASK, args[0], "--repo", repo] + list(args[1:])
        if args[0] != "list" and not kw.get("no_time"):
            argv += ["--time", kw.get("time", T1)]
        out = subprocess.run(argv, capture_output=True, text=True, env=self.env)
        lines = out.stdout.strip().splitlines()
        try:
            data: dict = json.loads(lines[-1]) if lines else {}
        except ValueError:
            data = {"raw": out.stdout, "stderr": out.stderr}
        return out.returncode, dict(data)


def in_order(old, new):
    """True when old is a subsequence of new: every old line kept, same order."""
    position = 0
    for line in new:
        if position < len(old) and line == old[position]:
            position += 1
    return position == len(old)


def repo_with(base, name, text, newline="\n"):
    repo = os.path.join(base, name)
    write(os.path.join(repo, ".firstclaude", "crew.md"), text, newline)
    return repo


def crew_path(repo):
    return os.path.join(repo, ".firstclaude", "crew.md")


def overlapped(path, argv, env, change):
    """(exit code, JSON, text) of a writer started while another one, which has read the file already, is about to write."""
    with open(path, encoding="utf-8", newline="") as fh:
        seen = fh.read()
    with open(path + ".lock", "w") as fh:
        fh.write("999999 held\n")
    proc = subprocess.Popen([sys.executable] + argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    time.sleep(0.8)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(change(seen))
    os.remove(path + ".lock")
    out, _ = proc.communicate()
    with open(path, encoding="utf-8", newline="") as fh:
        return proc.returncode, out.decode("utf-8", "replace"), fh.read()


def two_writers(run, base):
    print("\n[two writers] at the same moment, nothing is lost")
    repo = repo_with(base, "two-writers", FULL)
    path = crew_path(repo)
    other = "| other | scout | api | - | - | sent | 2026-12-08 09:59 | |\n"
    for args, wanted in ((["add", "--slug", "mine", "--kind", "ship", "--crewmate", "api"], "| mine | ship |"), (["state", "--slug", "old", "--to", "dropped"], "reported -> dropped"),
                         (["set", "--slug", "old", "--note", "a set note"], "a set note"), (["history", "--slug", "old", "--line", "a history line"], "a history line"),
                         (["backlog-add", "--item", "new item", "--kind", "ship", "--from", "the order"], "| new item |"), (["backlog-wait", "--item", "tune it", "--waits-on", "rain"], "| rain |"),
                         (["backlog-take", "--item", "write the docs", "--slug", "docs", "--crewmate", "api"], "| docs | ship |")):
        write(path, FULL)
        code, out, text = overlapped(path, [TASK, args[0], "--repo", repo, "--time", T1] + args[1:], run.env, lambda seen: seen.replace("| old | scout", other + "| old | scout"))
        check("%s beside another writer: both changes are there" % args[0], code == 0 and wanted in text and other in text and not os.path.exists(path + ".lock"), out + text)
    write(path, FULL)
    procs = [subprocess.Popen([sys.executable, TASK, "add", "--repo", repo, "--slug", "s%d" % n, "--kind", "ship", "--crewmate", "api"], stdout=subprocess.DEVNULL, env=run.env) for n in range(8)]
    codes = [proc.wait() for proc in procs]
    text = read(path)
    check("eight adds at once: every one that says it was saved is there", set(codes) <= {0, 6} and 0 in codes and all(("| s%d |" % n in text) == (codes[n] == 0) for n in range(8)), str(codes) + text)
    write(path + ".lock", "999999 held\n")
    before = read(path)
    code, data = run(repo, "history", "--slug", "old", "--line", "late")
    check("a lock that stays: exit 6, nothing written", code == 6 and read(path) == before and "another writer" in data.get("error", ""), data)
    code, data = run(repo, "list")
    check("list takes no lock", code == 0, data)
    os.remove(path + ".lock")
    bare = os.path.join(base, "bare-folder")
    os.makedirs(bare)
    code, data = run(bare, "history", "--slug", "old", "--line", "x")
    check("a folder without .firstclaude: exit 4, and none is made", code == 4 and os.listdir(bare) == [], data)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        os.makedirs(config)
        run = Runner(config)

        # --- the time said at dispatch goes into the History line (fc_brief.py new --expect-minutes)
        erepo = repo_with(tmp, "expect", "# Crew\n\nFirst mate: mate [r1]\n")
        write(os.path.join(erepo, ".firstclaude", "briefs", "timed.md"), "# timed\n\nKind: ship\nExpected minutes: 45\n\n## The ask\nx\n")
        write(os.path.join(erepo, ".firstclaude", "briefs", "plain.md"), "# plain\n\nKind: ship\n\n## The ask\nExpected minutes: 45\n")
        code, data = run(erepo, "add", "--slug", "timed", "--kind", "ship", "--crewmate", "api", "--note", "first try")
        check("add: a brief with Expected minutes: 45 gives the History line 'sent to api; expected 45 min; first try'",
              code == 0 and data.get("history") == "- %s sent to api; expected 45 min; first try" % T1, data)
        code, data = run(erepo, "add", "--slug", "plain", "--kind", "ship", "--crewmate", "api")
        check("add: no Expected minutes line in the brief's header, the History line is as before",
              code == 0 and data.get("history") == "- %s sent to api" % T1, data)

        # --- a ship reports with its sheet or says it has none
        srepo = repo_with(tmp, "sheet", "# Crew\n\nFirst mate: mate [r1]\n")
        sheet = os.path.join(tmp, "sheet.png")
        write(sheet, "x")
        marker = sheet + ".opened"
        fake = json.dumps([sys.executable, "-c", "import sys; open(sys.argv[1] + '.opened', 'w').write('x')"])
        for slug, kind in (("s1", "ship"), ("s2", "ship"), ("s3", "ship"), ("sc", "scout")):
            run(srepo, "add", "--slug", slug, "--kind", kind, "--crewmate", "api")
            run(srepo, "state", "--slug", slug, "--to", "working")
        code, data = run(srepo, "state", "--slug", "s1", "--to", "reported")
        check("sheet: a ship reported with neither --sheet nor --no-sheet is refused (exit 2) and says which flags", code == 2 and "--sheet" in data.get("error", "") and "--no-sheet" in data.get("error", ""), data)
        check("sheet: the refused ship is still working", run(srepo, "list", no_time=True)[1]["tasks"][0]["state"] == "working")
        code, data = run(srepo, "state", "--slug", "s1", "--to", "reported", "--no-sheet")
        check("sheet: --no-sheet lets a ship report, and lists no sheet", code == 0 and "sheets" not in data, data)
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--sheet", "relative.png", "--opener", fake)
        check("sheet: a relative path is exit 2", code == 2, data)
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--sheet", os.path.join(tmp, "missing.png"), "--opener", fake)
        check("sheet: a file that does not exist is exit 2, nothing opened and the ship still working", code == 2 and not os.path.exists(marker) and run(srepo, "list", no_time=True)[1]["tasks"][1]["state"] == "working", data)
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--sheet", sheet, "--no-sheet", "--opener", fake)
        check("sheet: --sheet together with --no-sheet is exit 2", code == 2, data)
        # 2026-12-14: test data, no visible change, two shots of the unchanged screen opened on the user's laptop.
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--sheet", sheet, "--opener", fake)
        check("sheet: --sheet without --shows is exit 2, nothing opened, the ship still working", code == 2 and "--shows" in data.get("error", "") and "--no-sheet" in data.get("error", "") and not os.path.exists(marker) and run(srepo, "list", no_time=True)[1]["tasks"][1]["state"] == "working", data)
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--sheet", sheet, "--shows", "  ", "--opener", fake)
        check("sheet: a blank --shows is exit 2 and opens nothing", code == 2 and not os.path.exists(marker), data)
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--no-sheet", "--shows", "the new header")
        check("sheet: --shows without --sheet is exit 2", code == 2, data)
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--sheet", sheet, "--shows", "the header | strip", "--opener", fake)
        check("sheet: a --shows holding a | is exit 2 before anything opens", code == 2 and not os.path.exists(marker), data)
        code, data = run(srepo, "state", "--slug", "s2", "--to", "reported", "--sheet", sheet, "--shows", "the restyled header, before and after", "--opener", fake)
        check("sheet: --sheet with --shows reports, runs the viewer on the file and lists it with what it shows and the note", code == 0 and os.path.exists(marker) and data.get("sheets") == [sheet] and data.get("shows") == "the restyled header, before and after" and data.get("note") == "Describe each panel to the user before any push question.", data)
        check("sheet: the History line says what the sheet shows", "sheet shows the restyled header, before and after" in data.get("history", ""), data)
        code, data = run(srepo, "state", "--slug", "sc", "--to", "reported")
        check("sheet: a scout reports without either flag", code == 0 and "sheets" not in data, data)

        # --- a task's whole life in six calls, on a crew.md that has only its First mate: line
        repo = repo_with(tmp, "life", "# Crew\n\nFirst mate: mate [r1]\n")
        wt = os.path.join(tmp, "life-fc-flag")
        code, data = run(repo, "add", "--slug", "flag", "--kind", "ship", "--crewmate", "api", "--worktree", wt, "--branch", "fc/flag")
        check("life 1: add exits 0", code == 0, data)
        check("life 1: row in state sent with its time", data.get("task", {}).get("state") == "sent" and data["task"].get("time") == T1, data)
        code, data = run(repo, "state", "--slug", "flag", "--to", "working", time=T2)
        check("life 2: sent -> working exits 0", code == 0 and data.get("from") == "sent", data)
        check("life 2: working sets the time cell", data.get("task", {}).get("time") == T2, data)
        check("life 2: working names no pointers", "pointers" not in data, data)
        code, data = run(repo, "state", "--slug", "flag", "--to", "reported", "--no-sheet", "--note", "diff read, proof passed")
        check("life 3: working -> reported exits 0", code == 0, data)
        code, data = run(repo, "set", "--slug", "flag", "--pr", "https://example.invalid/pr/1")
        check("life 4: set --pr fills the PR cell", code == 0 and data.get("task", {}).get("pr") == "https://example.invalid/pr/1", data)
        code, data = run(repo, "state", "--slug", "flag", "--to", "landed")
        check("life 5: reported -> landed exits 0", code == 0, data)
        check("life 5: landed reports the pointers (none)", data.get("pointers") == [], data)
        code, data = run(repo, "history", "--slug", "flag", "--line", "worktree removed")
        check("life 6: history exits 0", code == 0, data)
        text = read(crew_path(repo))
        check("life: the file starts with its Crew part unchanged", text.startswith("# Crew\n\nFirst mate: mate [r1]\n"), text[:80])
        check("life: Tasks, Backlog, History created in that order",
              text.index("# Tasks") < text.index("# Backlog") < text.index("# History"), text)
        expected = [
            "## flag",
            "- %s sent to api" % T1,
            "- %s sent -> working" % T2,
            "- %s working -> reported; diff read, proof passed" % T1,
            "- %s reported -> landed" % T1,
            "- %s worktree removed" % T1,
        ]
        history = text[text.index("# History"):].splitlines()
        check("life: six History lines under ## flag, in order", [h for h in history if h.startswith(("## ", "- "))] == expected, history)
        row = [line for line in text.splitlines() if line.startswith("| flag |")]
        check("life: one row, landed, PR kept", len(row) == 1 and "| landed |" in row[0] and "pr/1" in row[0], row)
        code, data = run(repo, "list")
        check("life: list shows the task and its History heading", code == 0 and data.get("tasks", [{}])[0].get("state") == "landed" and data.get("history") == ["flag"], data)

        # --- refusals change nothing
        before = read(crew_path(repo))
        for label, args, want in (
            ("landed -> working refused", ("state", "--slug", "flag", "--to", "working"), 3),
            ("unknown state refused", ("state", "--slug", "flag", "--to", "finished"), 2),
            ("unknown slug refused", ("state", "--slug", "nope", "--to", "working"), 3),
            ("duplicate add refused", ("add", "--slug", "flag", "--kind", "ship", "--crewmate", "api"), 3),
            ("bad slug refused", ("add", "--slug", "a b", "--kind", "ship", "--crewmate", "api"), 2),
            ("bad kind refused", ("add", "--slug", "x", "--kind", "build", "--crewmate", "api"), 2),
            ("a | in a cell refused", ("add", "--slug", "x", "--kind", "ship", "--crewmate", "a|b"), 2),
            ("set with nothing to change refused", ("set", "--slug", "flag", "--pr", "https://example.invalid/pr/1"), 2),
        ):
            code, data = run(repo, *args)
            check(label + " (exit %d)" % want, code == want, data)
        code, data = run(repo, "state", "--slug", "flag", "--to", "working", "--time", "yesterday", no_time=True)
        check("a bad --time refused (exit 2)", code == 2, data)
        check("refusals left the file byte for byte", read(crew_path(repo)) == before)

        # --- the moves of the skill
        moves = repo_with(tmp, "moves", FULL)
        code, data = run(moves, "state", "--slug", "old", "--to", "landed")
        check("a scout is never landed (exit 3)", code == 3 and "scout" in data.get("error", ""), data)
        code, data = run(moves, "state", "--slug", "old", "--to", "working")
        check("a reported scout does not go back to working (exit 3)", code == 3, data)
        code, data = run(moves, "state", "--slug", "old", "--to", "sent")
        check("reported -> sent without --kind ship refused (exit 3)", code == 3, data)
        code, data = run(moves, "state", "--slug", "old", "--to", "sent", "--kind", "ship", "--worktree", "../m-fc-old", "--branch", "fc/old")
        check("a scout promoted: reported -> sent with kind ship", code == 0 and data.get("task", {}).get("kind") == "ship" and data["task"].get("branch") == "fc/old", data)
        check("the promotion's History line says so", data.get("history", "").endswith("reported -> sent; promoted to ship"), data)
        code, data = run(moves, "add", "--slug", "s2", "--kind", "ship", "--crewmate", "api")
        run(moves, "state", "--slug", "s2", "--to", "working")
        code, data = run(moves, "state", "--slug", "s2", "--to", "sent")
        check("working -> sent refused (exit 3)", code == 3, data)
        code, data = run(moves, "state", "--slug", "s2", "--to", "orphaned")
        check("working -> orphaned allowed", code == 0, data)
        code, data = run(moves, "state", "--slug", "s2", "--to", "working")
        check("orphaned -> working allowed", code == 0, data)
        code, data = run(moves, "state", "--slug", "s2", "--to", "taken back")
        check("working -> taken back allowed and names pointers", code == 0 and "pointers" in data, data)
        code, data = run(moves, "state", "--slug", "s2", "--to", "dropped")
        check("taken back -> dropped allowed", code == 0, data)
        code, data = run(moves, "state", "--slug", "s2", "--to", "sent")
        check("dropped is final (exit 3)", code == 3, data)

        # --- the pointer report at the end of a task
        point = repo_with(tmp, "point", FULL)
        run(point, "add", "--slug", "p1", "--kind", "ship", "--crewmate", "api")
        write(os.path.join(config, "firstclaude", "crew", "api.json"),
              json.dumps({"name": "api", "repo": point, "slug": "p1", "brief": "b", "worktree": "w", "first_mate": "mate", "time": T1}))
        write(os.path.join(config, "firstclaude", "crew", "other.json"),
              json.dumps({"name": "other", "repo": point, "slug": "p9", "brief": "b", "worktree": "w", "first_mate": "mate", "time": T1}))
        code, data = run(point, "state", "--slug", "p1", "--to", "dropped")
        found = data.get("pointers", [])
        check("dropped names the pointer still set for that slug, and only it",
              code == 0 and [p.get("name") for p in found] == ["api"], data)
        check("the pointer call it names is fc_pointer.py clear for that slug",
              bool(found) and "fc_pointer.py" in found[0].get("clear", "") and "--slug p1" in found[0].get("clear", ""), found)
        check("it clears nothing itself", os.path.isfile(os.path.join(config, "firstclaude", "crew", "api.json")))

        # --- Backlog
        back = repo_with(tmp, "back", FULL)
        code, data = run(back, "backlog-add", "--item", "add a flag", "--kind", "ship", "--from", "the order")
        check("backlog-add exits 0, Waits on nothing", code == 0 and data.get("item", {}).get("waits on") == "nothing", data)
        code, data = run(back, "backlog-add", "--item", "add a flag", "--kind", "ship", "--from", "the order")
        check("the same item twice refused (exit 3)", code == 3, data)
        code, data = run(back, "backlog-take", "--item", "tune it", "--slug", "tune", "--crewmate", "api")
        check("an item that still waits is not taken (exit 3)", code == 3 and "waits on" in data.get("error", ""), data)
        code, data = run(back, "backlog-wait", "--item", "tune it", "--waits-on", "nothing")
        check("backlog-wait sets Waits on", code == 0 and data.get("item", {}).get("waits on") == "nothing", data)
        code, data = run(back, "backlog-take", "--item", "1", "--slug", "docs", "--crewmate", "api", "--worktree", "../b-fc-docs", "--branch", "fc/docs")
        check("backlog-take by number makes a sent task", code == 0 and data.get("task", {}).get("state") == "sent" and data.get("from_backlog", {}).get("item") == "write the docs", data)
        text = read(crew_path(back))
        check("the taken item left the Backlog", "| write the docs |" not in text)
        check("the other items stayed", "| tune it |" in text and "| add a flag |" in text)
        check("its History line names the Backlog item", "- %s sent to api; from the Backlog: write the docs" % T1 in text)
        check("the new task row sits after the old one, in Tasks", text.index("| old |") < text.index("| docs |") < text.index("# Backlog"))
        code, data = run(back, "backlog-take", "--item", "9", "--slug", "x", "--crewmate", "api")
        check("a missing Backlog number refused (exit 3)", code == 3, data)

        # --- untouched lines byte for byte, two calls in a row, sections after Tasks
        keep = repo_with(tmp, "keep", FULL)
        old_lines = read(crew_path(keep)).splitlines()
        run(keep, "add", "--slug", "k1", "--kind", "scout", "--crewmate", "api")
        run(keep, "add", "--slug", "k2", "--kind", "ship", "--crewmate", "api", time=T2)
        new_lines = read(crew_path(keep)).splitlines()
        added = [line for line in new_lines if line not in old_lines]
        check("two calls in a row both land", any("| k1 |" in a for a in added) and any("| k2 |" in a for a in added), added)
        check("every old line is still there, in order", in_order(old_lines, new_lines), new_lines)
        check("the Crew table and First mate: line are untouched",
              new_lines[:8] == old_lines[:8], new_lines[:8])
        hist = "\n".join(new_lines[new_lines.index("# History"):])
        check("each new task gets its own History heading after ## old",
              hist.index("## old") < hist.index("## k1") < hist.index("## k2"), hist)
        check("a blank line separates History blocks", "\n\n## k1\n" in hist and "\n\n## k2\n" in hist, hist)

        # --- line endings kept
        crlf = repo_with(tmp, "crlf", FULL, newline="\r\n")
        run(crlf, "add", "--slug", "c1", "--kind", "ship", "--crewmate", "api")
        raw = read(crew_path(crlf))
        check("a CRLF file stays CRLF, no bare LF added", raw.count("\n") == raw.count("\r\n"), repr(raw[-80:]))
        lf = repo_with(tmp, "lf", FULL)
        run(lf, "add", "--slug", "l1", "--kind", "ship", "--crewmate", "api")
        check("an LF file gets no CR", "\r" not in read(crew_path(lf)))
        tail = repo_with(tmp, "tail", "# Crew\n\nFirst mate: mate [r1]")
        code, data = run(tail, "add", "--slug", "t1", "--kind", "ship", "--crewmate", "api")
        text = read(crew_path(tail))
        check("a file without a final line break: its last line kept, then the new sections",
              code == 0 and text.startswith("# Crew\n\nFirst mate: mate [r1]\n\n# Tasks\n"), text[:90])

        # --- damaged tables: refused, nothing changed
        for name, text in (
            ("wrong columns", FULL.replace("| Task | Kind | Crewmate |", "| Task | Type | Crewmate |")),
            ("a row with too few cells", FULL.replace("| old | scout | api | - | - | reported | 2026-12-07 09:00 | |", "| old | scout | api | reported |")),
            ("a slug twice", FULL.replace("\n\n# Backlog", "\n| old | ship | api | - | - | sent | 2026-12-07 09:00 | |\n\n# Backlog")),
        ):
            bad = repo_with(tmp, "bad-" + name.replace(" ", "-"), text)
            before = read(crew_path(bad))
            code, data = run(bad, "add", "--slug", "z", "--kind", "ship", "--crewmate", "api")
            check("damaged (%s): add refused with exit 4" % name, code == 4, data)
            code, data = run(bad, "history", "--slug", "old", "--line", "x")
            check("damaged (%s): history refused with exit 4" % name, code == 4, data)
            check("damaged (%s): the file is byte for byte as before" % name, read(crew_path(bad)) == before)

        # --- review 2: line breaks, look-alike separators, blank cells, encodings
        r2 = repo_with(tmp, "r2-slug", FULL)
        before = read(crew_path(r2))
        code, data = run(r2, "add", "--slug", "evil\n", "--kind", "scout", "--crewmate", "api")
        check("review 2 #1: a slug ending in a line break is refused with exit 2, file unchanged",
              code == 2 and read(crew_path(r2)) == before, data)
        code, data = run(r2, "state", "--slug", "old", "--to", "dropped", "--time", "2026-12-08 11:00\n", no_time=True)
        check("review 2 #2: a --time ending in a line break is refused with exit 2, file unchanged",
              code == 2 and read(crew_path(r2)) == before, data)

        code, data = run(r2, "add", "--slug", "udig", "--kind", "scout", "--crewmate", "api", "--time", "\u0662\u0660\u0662\u0666-12-08 11:00", no_time=True)
        check("fixes-review #9: a --time in Arabic-Indic digits is refused with exit 2, file unchanged",
              code == 2 and read(crew_path(r2)) == before, ascii(data))

        ff = repo_with(tmp, "r2-ff", FULL.replace("| reported | 2026-12-07 09:00 | |\n", "| reported | 2026-12-07 09:00 | |\x0c\n| two | ship | api | - | - | sent | 2026-12-07 09:00 | |\n"))
        before = read(crew_path(ff))
        code, data = run(ff, "add", "--slug", "two", "--kind", "ship", "--crewmate", "api")
        check("review 2 #12: a form feed after a row does not end the table: the slug already there is refused (3)",
              code == 3 and read(crew_path(ff)) == before, data)
        ls = repo_with(tmp, "r2-ls", FULL.replace("| old | scout | api |", "| old | scout | a\u2028pi |"))
        code, data = run(ls, "add", "--slug", "nu", "--kind", "ship", "--crewmate", "api")
        text = read(crew_path(ls))
        check("review 2 #12: a U+2028 inside a row is no line break: that row kept whole, the new row added",
              code == 0 and "| old | scout | a\u2028pi | - | - | reported | 2026-12-07 09:00 | |\n" in text and "| nu | ship | api |" in text, repr((code, data)))

        blank = repo_with(tmp, "r2-blank", FULL)
        before = read(crew_path(blank))
        code, data = run(blank, "set", "--slug", "old", "--crewmate", " ")
        check("review 2 #11: set --crewmate ' ' is refused with exit 2, file unchanged",
              code == 2 and read(crew_path(blank)) == before, data)
        code, data = run(blank, "state", "--slug", "old", "--to", "sent", "--kind", "ship", "--worktree", " ", "--branch", " ")
        check("review 2 #11: a promotion with blank --worktree and --branch is refused, file unchanged",
              code in (2, 3) and read(crew_path(blank)) == before, data)
        code, data = run(blank, "backlog-wait", "--item", "\u00b2", "--waits-on", "x")
        check("review 2 #15: --item with a non-ASCII digit is refused with exit 3, no traceback",
              code == 3 and "error" in data, data)

        bom = repo_with(tmp, "r2-bom", "\ufeff# Tasks\n\n" + HEAD + "| old | scout | api | - | - | reported | 2026-12-07 09:00 | |\n")
        code, data = run(bom, "add", "--slug", "nu", "--kind", "ship", "--crewmate", "api")
        raw = open(crew_path(bom), "rb").read()
        check("BOM: a crew.md opening with a BOM and # Tasks gets the row in that table, one Tasks heading",
              code == 0 and raw.count(b"# Tasks") == 1 and b"| nu | ship | api |" in raw, repr((code, data, raw[:60])))
        check("BOM: the BOM is kept on write", raw.startswith(b"\xef\xbb\xbf# Tasks"), repr(raw[:20]))
        u16 = os.path.join(tmp, "r2-u16")
        os.makedirs(os.path.join(u16, ".firstclaude"))
        with open(crew_path(u16), "wb") as fh:
            fh.write(FULL.encode("utf-16"))
        before = open(crew_path(u16), "rb").read()
        code, data = run(u16, "add", "--slug", "nu", "--kind", "ship", "--crewmate", "api")
        check("encoding: a UTF-16 crew.md is refused with exit 4 and says so, file unchanged",
              code == 4 and "UTF-16" in data.get("error", "") and open(crew_path(u16), "rb").read() == before, data)

        # --- no crew.md
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty)
        code, data = run(empty, "add", "--slug", "e", "--kind", "ship", "--crewmate", "api")
        check("no crew.md: exit 4, nothing created", code == 4 and not os.path.exists(crew_path(empty)), data)

        two_writers(run, tmp)
        leftovers = [n for n in os.listdir(os.path.join(repo, ".firstclaude")) if n.endswith(".tmp")]
        check("no temp file is left behind", leftovers == [], leftovers)

    print()
    if FAILED:
        print("%d check(s) failed" % len(FAILED))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
