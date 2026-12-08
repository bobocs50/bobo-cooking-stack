#!/usr/bin/env python3
"""test_fc_board.py - the board over all registered projects. Run: python test_fc_board.py

Made-up project folders and a registry under a temp CLAUDE_CONFIG_DIR; fc_board.py
is run as its own process from a folder that is no repo. The real ~/.claude is
never read. No git, no Claude session. It also checks that the run changed no file.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BOARD = os.path.join(HERE, "fc_board.py")
PROJECTS = os.path.join(HERE, "fc_projects.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text, raw=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if raw:
        with open(path, "wb") as fh:
            fh.write(text)
    else:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)


def stamp(minutes_ago):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - minutes_ago * 60))


def crew_md(tasks, backlog):
    """A repo's crew.md in the one-crew shape: First mate line, Tasks, Backlog, History; no Crew table."""
    lines = ["First mate: mate [aa11]", "", "# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    lines += ["| %s | %s | %s | - | - | %s | %s | %s |" % row for row in tasks]
    lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|"]
    lines += ["| %s | %s | %s | %s |" % row for row in backlog]
    lines += ["", "# History", ""]
    return "\n".join(lines) + "\n"


def decisions_md(rows):
    lines = ["# Decisions", "", "| Id | Asked | Task | Question | State | Answer | Closed |", "|---|---|---|---|---|---|---|"]
    lines += ["| %s | %s | %s | %s | %s | | |" % row for row in rows]
    return "\n".join(lines) + "\n"


def snapshot(root):
    found = {}
    for folder, _, files in os.walk(root):
        for name in files:
            path = os.path.join(folder, name)
            with open(path, "rb") as fh:
                found[path] = fh.read()
    return found


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        home = os.path.join(tmp, "mate home")
        work = os.path.join(tmp, "work")
        os.makedirs(home)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)

        def run(*args):
            proc = subprocess.run([sys.executable, BOARD] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
            return proc.returncode, proc.stdout.decode("utf-8", "replace").strip(), proc.stderr.decode("utf-8", "replace").strip()

        code, out, err = run()
        check("no registry: exit 1 and one line that says so", code == 1 and "no project is registered" in out and "\n" not in out and err == "", "exit %d %s %s" % (code, out, err))

        tally = os.path.join(work, "tally")
        shop = os.path.join(work, "shop")
        for path in (tally, shop):
            os.makedirs(os.path.join(path, ".git"))
        write(os.path.join(tally, ".firstclaude", "crew.md"), crew_md(
            [("flag", "ship", "one", "working", stamp(5), ""), ("old", "ship", "one", "landed", stamp(900), "")],
            [("docs-pass", "ship", "the user", "-"), ("rename", "ship", "flag", "flag")]))
        write(os.path.join(tally, ".firstclaude", "decisions.md"), decisions_md(
            [("D1", stamp(180), "flag", "Short or long flag name?", "open"), ("D2", stamp(600), "-", "Old question", "closed")]))
        write(os.path.join(shop, ".firstclaude", "crew.md"), crew_md(
            [("cart", "ship", "two", "reported", stamp(30), "https://example.test/pr/7"), ("prices", "scout", "", "sent", stamp(1), ""), ("gone-task", "ship", "two", "dropped", stamp(50), "")],
            [("checkout", "scout", "cart report", "nothing")]))
        write(os.path.join(shop, ".firstclaude", "decisions.md"), decisions_md([("D1", stamp(3000), "-", "Which payment provider?", "held")]))
        for path, name in ((tally, "tally"), (shop, "shop")):
            proc = subprocess.run([sys.executable, PROJECTS, "add", "--path", path, "--name", name], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
            if proc.returncode != 0:
                raise RuntimeError("could not register %s: %s" % (name, proc.stdout))

        print("-- two made-up projects, one command")
        before = snapshot(tmp)
        code, out, err = run()
        print(out)
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in out.splitlines() if line.startswith("|")][2:]
        check("exit 0, nothing on stderr", code == 0 and err == "", "exit %d %s" % (code, err))
        check("the first line counts projects, tasks, backlog items and decisions", out.splitlines()[0] == "firstclaude board: 2 project(s), 3 open task(s), 3 backlog item(s), 2 open decision(s).", out.splitlines()[0])
        check("one table whose first column is Project", "| Project | Type | Item | Kind | State | Crewmate | Age | Note |" in out and len([l for l in out.splitlines() if l.startswith("|---")]) == 1)
        check("order: the open tasks, then the backlog, then the decisions", [r[1] for r in rows] == ["task"] * 3 + ["backlog"] * 3 + ["decision"] * 2, [r[1] for r in rows])
        check("an open task carries project, kind, state, crewmate and age", ["tally", "task", "flag", "ship", "working", "one", "5 min", ""] in rows, rows[0])
        check("a reported task with a pull request shows its URL; a task without a crewmate shows -", ["shop", "task", "cart", "ship", "reported", "two", "30 min", "https://example.test/pr/7"] in rows and ["shop", "task", "prices", "scout", "sent", "-", "1 min", ""] in rows, rows[1:3])
        check("landed and dropped tasks are not on it", "old" not in [r[2] for r in rows] and "gone-task" not in [r[2] for r in rows])
        check("a backlog item is ready or says what it waits on", ["tally", "backlog", "docs-pass", "ship", "ready", "-", "-", "from the user"] in rows and ["tally", "backlog", "rename", "ship", "waits on flag", "-", "-", "from flag"] in rows and ["shop", "backlog", "checkout", "scout", "ready", "-", "-", "from cart report"] in rows, rows[3:6])
        check("open and held decisions with their question and age; a closed one is left out", ["tally", "decision", "D1", "-", "open", "-", "3 h", "flag: Short or long flag name?"] in rows and ["shop", "decision", "D1", "-", "held", "-", "2 days", "Which payment provider?"] in rows and "Old question" not in out, rows[6:])
        check("read-only: no file was changed or added", snapshot(tmp) == before)

        code, out, err = run("--json")
        data = json.loads(out) if code == 0 else {}
        check("--json: one line with the same rows and counts", code == 0 and "\n" not in out and len(data.get("rows", [])) == 8 and data["counts"]["tasks"] == 3 and data["rows"][0]["project"] == "tally" and [p["status"] for p in data["projects"]] == ["ok", "ok"], out[:200])

        print("-- a missing and a broken project do not stop the board")
        gone = os.path.join(work, "gone")
        bare = os.path.join(work, "bare")
        torn = os.path.join(work, "torn")
        blob = os.path.join(work, "blob")
        for path in (bare, torn, blob):
            os.makedirs(os.path.join(path, ".git"))
        write(os.path.join(torn, ".firstclaude", "crew.md"), "# Crew\n\nnotes only, no tasks table\n")
        write(os.path.join(blob, ".firstclaude", "crew.md"), b"\xff\xfe\x00 not text \xff", raw=True)
        with open(os.path.join(config, "firstclaude", "projects.md"), "a", encoding="utf-8", newline="\n") as fh:
            for path, name in ((gone, "gone"), (bare, "bare"), (torn, "torn"), (blob, "blob")):
                fh.write("- %s `%s` - made up\n" % (name, path.replace("\\", "/")))
        code, out, err = run()
        print(out)
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in out.splitlines() if line.startswith("|")][2:]
        states = {r[0]: r[4] for r in rows if r[1] == "project"}
        check("still exit 0 with the two good projects' rows", code == 0 and err == "" and len([r for r in rows if r[1] != "project"]) == 8, "exit %d %s" % (code, err))
        check("a deleted folder is named missing, with its path", states.get("gone") == "missing" and any(r[0] == "gone" and "folder not found" in r[7] for r in rows), states)
        check("a folder without crew.md is 'no crew yet', not missing", states.get("bare") == "no crew yet", states)
        check("a crew.md without a Tasks table and one that is not text are 'broken'", states.get("torn") == "broken" and states.get("blob") == "broken", states)
        check("the first line counts what could not be read", "6 project(s)" in out.splitlines()[0] and "Not readable: 1 missing, 2 broken." in out.splitlines()[0], out.splitlines()[0])
        check("the project rows come last", [r[1] for r in rows][-4:] == ["project"] * 4)

        print("-- --first-mate: only that first mate's projects")
        write(os.path.join(shop, ".firstclaude", "crew.md"), crew_md(
            [("cart", "ship", "two", "reported", stamp(30), "")], [("checkout", "scout", "cart report", "nothing")]).replace("First mate: mate [aa11]", "First mate: other-mate [zz99]"))
        code, out, err = run("--first-mate", "mate")
        print(out)
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in out.splitlines() if line.startswith("|")][2:]
        check("the project of another first mate is left out, with its tasks, backlog and decisions", code == 0 and err == "" and "shop" not in [r[0] for r in rows] and ["tally", "task", "flag", "ship", "working", "one", "5 min", ""] in rows, rows)
        check("the first line says whose projects and how many are registered", "Only the projects of first mate mate (6 registered)." in out.splitlines()[0] and out.splitlines()[0].startswith("firstclaude board: 5 project(s), 1 open task(s), 2 backlog item(s), 1 open decision(s)."), out.splitlines()[0])
        check("a missing, a broken and a crewless project stay on it", sorted(r[0] for r in rows if r[1] == "project") == ["bare", "blob", "gone", "torn"], rows)
        code, out, err = run("--first-mate", "other-mate", "--json")
        data = json.loads(out)
        check("the other first mate gets its own project only", code == 0 and [p["name"] for p in data["projects"] if p["status"] == "ok"] == ["shop"] and data["first_mate"] == "other-mate" and all(r["project"] != "tally" for r in data["rows"]), out[:200])
        code, out, err = run("--first-mate", "nobody")
        check("a name that is nobody's first mate: exit 0, no task rows", code == 0 and "0 open task(s)" in out.splitlines()[0], out.splitlines()[0])
        code, out, err = run()
        check("without the option every project is shown, as before", code == 0 and "shop" in out and "tally" in out and "Only the projects" not in out)

        sep = os.path.join(work, "sep")
        os.makedirs(os.path.join(sep, ".git"))
        write(os.path.join(sep, ".firstclaude", "crew.md"), "\ufeff" + crew_md([("sep-task", "ship", "one\u2028two", "working", stamp(5), "")], []))
        subprocess.run([sys.executable, PROJECTS, "add", "--path", sep, "--name", "sep"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
        code, out, err = run("--json")
        data = json.loads(out)
        sep_rows = [r for r in data["rows"] if r.get("project") == "sep"]
        check("a BOM crew.md whose cell holds U+2028 keeps the row whole: one working task",
              code == 0 and len(sep_rows) == 1 and "working" in json.dumps(sep_rows[0]), ascii(sep_rows))

        look = os.path.join(work, "look")
        os.makedirs(os.path.join(look, ".git"))
        write(os.path.join(look, ".firstclaude", "crew.md"),
              crew_md([("look-task", "ship", "one", "working", stamp(5), "")], []).replace("First mate: mate [aa11]\n", "") + "First mate: mate-9\n")
        write(os.path.join(look, ".firstclaude", "decisions.md"), decisions_md([("D7", stamp(5), "look-task", "Pick a \\| b or\u2028c?", "open")]))
        write(os.path.join(look, ".firstclaude", "away.md"), "")
        subprocess.run([sys.executable, PROJECTS, "add", "--path", look, "--name", "look"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
        code, out, err = run("--first-mate", "mate-9", "--json")
        data = json.loads(out)
        check("a First mate look-alike under History does not make mate-9 the project's first mate",
              code == 0 and "look" not in [p["name"] for p in data["projects"] if p["status"] == "ok"], out[:300])
        code, out, err = run()
        table_lines = [line for line in out.split("\n") if line.startswith("|")]
        d7 = [line for line in table_lines if "| D7 |" in line]
        check("the board's table keeps 9 separators on every row; an escaped pipe and a U+2028 stay inside their cell",
              all(line.count("|") == 9 for line in table_lines) and "\u2028" not in out and len(d7) == 1 and "| open |" in d7[0] and "Pick a / b or c?" in d7[0], ascii(d7))
        write(os.path.join(look, ".firstclaude", "crew.md"),
              crew_md([("look-task", "ship", "one", "`landed`", stamp(5), "")], []))
        code, out, err = run("--json")
        data = json.loads(out)
        check("a State cell in backticks counts as that state: `landed` is not an open task",
              code == 0 and not [r for r in data["rows"] if r.get("item") == "look-task"], out[:300])

        write(os.path.join(config, "firstclaude", "projects.md"), b"\xff\xfe not a registry", raw=True)
        code, out, err = run()
        check("a registry that cannot be read: exit 4, a reason, no traceback", code == 4 and "cannot read" in out and "Traceback" not in err, "exit %d %s %s" % (code, out, err))
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
