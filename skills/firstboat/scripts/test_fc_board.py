#!/usr/bin/env python3
"""test_fc_board.py - the board over all registered projects. Run: python test_fc_board.py

Made-up project folders and a registry under a temp CLAUDE_CONFIG_DIR; fc_board.py
is run as its own process from a folder that is no repo. The real ~/.claude is
never read. No Claude session. It also checks that the run changed no file.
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
    """A repo's crew.md in the one-crew shape: First mate: line, Tasks, Backlog, History; no Crew table."""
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


def git(cwd, *args, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    if when is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = "@%d +0000" % int(when)
    return subprocess.run(["git", "-C", cwd] + list(args), env=env, capture_output=True, text=True, check=True).stdout


def health_repo(root, rows):
    """A git repo with one worktree per ship row (branch fc/<slug>) and a crew.md with the given rows.

    rows: (slug, kind, crewmate, state); every Time is now, so every sign is after Since.
    """
    repo = os.path.join(root, "proj")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    since = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 60))
    table = ["First mate: mate [aa11]", "", "# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    for slug, kind, crewmate, state in rows:
        if kind == "ship":
            worktree = os.path.join(root, "proj-" + slug)
            git(repo, "worktree", "add", "-q", worktree, "-b", "fc/" + slug)
            git(worktree, "commit", "-q", "--allow-empty", "-m", "begin " + slug)
            table.append("| %s | ship | %s | %s | fc/%s | %s | %s | |" % (slug, crewmate, worktree.replace("\\", "/"), slug, state, since))
        else:
            table.append("| %s | scout | %s | - | - | %s | %s | |" % (slug, crewmate, state, since))
    write(os.path.join(repo, ".firstclaude", "crew.md"), "\n".join(table) + "\n")
    return repo


def put_fill(config, name, when, used=41, tokens=None, size=None, compact_at=None):
    record = {"name": name, "used_percentage": used, "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(when))}
    if tokens is not None:
        record.update({"total_input_tokens": tokens, "context_window_size": size, "compact_at": compact_at})
    write(os.path.join(config, "firstclaude", "fill", name + ".json"), json.dumps(record))


def health_run(config, repo, clock, *extra):
    env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
    proc = subprocess.run([sys.executable, BOARD, "--health", "--repo", repo, "--json", "--test-clock", repr(clock)] + list(extra),
                          env=env, capture_output=True, text=True, encoding="utf-8")
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        data = {}
    rows = {}
    for row in data.get("rows", []):
        rows[row["task"]] = row
    return proc.returncode, rows, proc.stdout + proc.stderr


def health_checks(tmp):
    print("-- --health: signs of life per task (fill, commit, files, report), on the fake clock")
    later = time.time() + 3 * 3600
    root = os.path.join(tmp, "h1")
    repo = health_repo(root, [("alpha", "ship", "one", "working"), ("look", "scout", "two", "working"),
                              ("idle", "scout", "three", "sent"), ("bad slug", "scout", "four", "working")])
    config = os.path.join(root, "config")
    before = snapshot(root)
    code, rows, raw = health_run(config, repo, later)
    alpha = rows.get("alpha", {})
    check("every sign three hours old, no fill record: stalled, fill and context '-', commit and files aged",
          code == 0 and alpha.get("health") == "stalled" and alpha.get("fill") is None and alpha.get("context") == "-" and (alpha.get("commit") or 0) >= 170, raw[:400])
    check("a scout with no sign at all: unknown, never stalled", rows.get("look", {}).get("health") == "unknown", rows.get("look"))
    check("a refused slug: unknown, with a note, never a path", rows.get("bad slug", {}).get("health") == "unknown" and "refused" in rows.get("bad slug", {}).get("note", ""), rows.get("bad slug"))
    check("the run changed no file", snapshot(root) == before)

    put_fill(config, "one", later - 60, used=73, tokens=219000, size=1000000, compact_at=300000)
    code, rows, raw = health_run(config, repo, later)
    alpha = rows.get("alpha", {})
    check("a fill record one minute old: alive, however old the other signs", alpha.get("health") == "alive" and round(alpha.get("fill") or 0) == 1, alpha)
    check("context from the fill record: used, tokens and the compaction point", alpha.get("context") == "73% \u00b7 219k of ~300k", ascii(alpha.get("context")))
    code, rows, raw = health_run(config, repo, later + 30 * 60)
    check("the same fill record half an hour later: stalled", rows.get("alpha", {}).get("health") == "stalled", rows.get("alpha"))
    code, rows, raw = health_run(config, repo, later + 10 * 60)
    check("eleven minutes after the last sign, under --stall 15: quiet", rows.get("alpha", {}).get("health") == "quiet", rows.get("alpha"))
    code, rows, raw = health_run(config, repo, later + 10 * 60, "--stall", "5")
    check("the same with --stall 5: stalled", rows.get("alpha", {}).get("health") == "stalled", rows.get("alpha"))

    put_fill(config, "three", later - 3 * 3600)
    code, rows, raw = health_run(config, repo, later)
    check("a sent row with old signs is quiet, not stalled (only working stalls)", rows.get("idle", {}).get("health") == "quiet", rows.get("idle"))
    put_fill(config, "two", later - 3 * 3600)
    code, rows, raw = health_run(config, repo, later)
    check("a scout without a worktree, its fill three hours old: stalled; commit and files '-'",
          rows.get("look", {}).get("health") == "stalled" and rows["look"]["commit"] is None and rows["look"]["files"] is None, rows.get("look"))
    put_fill(config, "two", later - 120, used=22)
    code, rows, raw = health_run(config, repo, later)
    check("the scout's fill two minutes old: alive, context '22%'", rows.get("look", {}).get("health") == "alive" and rows["look"]["context"] == "22%", rows.get("look"))

    root = os.path.join(tmp, "h2")
    repo = health_repo(root, [("alpha", "ship", "one", "working")])
    config = os.path.join(root, "config")
    draft = os.path.join(root, "proj-alpha", "draft.txt")
    write(draft, "x\n")
    os.utime(draft, (later - 120, later - 120))
    code, rows, raw = health_run(config, repo, later)
    check("an uncommitted file two minutes old: alive (files 2 min)", rows.get("alpha", {}).get("health") == "alive" and round(rows["alpha"]["files"] or 0) == 2, rows.get("alpha"))
    os.remove(draft)
    git(os.path.join(root, "proj-alpha"), "commit", "-q", "--allow-empty", "-m", "more", when=later - 180)
    code, rows, raw = health_run(config, repo, later)
    check("a commit on the branch three minutes old: alive (commit 3 min)", rows.get("alpha", {}).get("health") == "alive" and round(rows["alpha"]["commit"] or 0) == 3, rows.get("alpha"))
    write(os.path.join(repo, ".firstclaude", "reports", "alpha.md"), "# alpha\n")
    os.utime(os.path.join(repo, ".firstclaude", "reports", "alpha.md"), (later - 240, later - 240))
    code, rows, raw = health_run(config, repo, later + 3600)
    check("a report file: its age in the report column", round(rows.get("alpha", {}).get("report") or 0) == 64, rows.get("alpha"))
    write(os.path.join(repo, ".firstclaude", "waits", "alpha.json"), json.dumps({"declared": later + 3000, "until": later + 4000, "reason": "CI run"}))
    code, rows, raw = health_run(config, repo, later + 3600)
    check("a declared wait still holding wins: waiting, the note says on what",
          rows.get("alpha", {}).get("health") == "waiting" and "CI run" in rows["alpha"]["note"], rows.get("alpha"))
    os.remove(os.path.join(repo, ".firstclaude", "waits", "alpha.json"))
    transcript = os.path.join(root, "alpha.jsonl")
    write(os.path.join(repo, ".firstclaude", "dialogs", "alpha.json"),
          json.dumps({"slug": "alpha", "crewmate": "one", "type": "permission_prompt", "message": "Bash: npm test", "time": later + 3500, "transcript_path": transcript}))
    code, rows, raw = health_run(config, repo, later + 3600)
    check("an open dialog (fc_dialog.py's marker) wins: waiting on the owner?, the note says what it asks",
          rows.get("alpha", {}).get("health") == "waiting on the owner?" and "permission_prompt" in rows["alpha"]["note"]
          and "Bash: npm test" in rows["alpha"]["note"] and "2 min" in rows["alpha"]["note"], rows.get("alpha"))
    write(transcript, "{}\n")
    os.utime(transcript, (later + 3550, later + 3550))
    code, rows, raw = health_run(config, repo, later + 3600)
    check("a dialog the transcript moved past (answered) no longer shows",
          rows.get("alpha", {}).get("health") != "waiting on the owner?" and "dialog" not in rows["alpha"]["note"], rows.get("alpha"))
    os.remove(os.path.join(repo, ".firstclaude", "dialogs", "alpha.json"))
    git(repo, "worktree", "remove", "--force", os.path.join(root, "proj-alpha"))
    code, rows, raw = health_run(config, repo, later + 3600)
    check("the worktree is gone: files '-', a note naming it, still judged by the other signs (stalled)",
          rows.get("alpha", {}).get("files") is None and "worktree not found" in rows["alpha"]["note"] and rows["alpha"]["health"] == "stalled", rows.get("alpha"))

    env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
    proc = subprocess.run([sys.executable, BOARD, "--health", "--repo", repo, "--test-clock", repr(later + 3600)], env=env, capture_output=True, text=True, encoding="utf-8")
    lines = [line for line in proc.stdout.split("\n") if line.startswith("| proj")]
    check("the table: one line per task, 12 separators, the signs in minutes",
          proc.returncode == 0 and len(lines) == 1 and lines[0].count("|") == 12 and "64 min" in lines[0], proc.stdout[-400:])
    proc = subprocess.run([sys.executable, BOARD, "--health", "--repo", os.path.join(tmp, "nowhere")], env=env, capture_output=True, text=True)
    check("--repo without a crew.md: exit 4, one line", proc.returncode == 4 and "crew.md" in proc.stdout, proc.stdout + proc.stderr)
    with open(BOARD, encoding="utf-8") as fh:
        source = fh.read()
    check("--health messages nobody: no SendMessage, no fc_launch, no subprocess of its own", "SendMessage" not in source and "fc_launch" not in source and "subprocess" not in source)


def no_registry_checks(tmp):
    print("-- a repo with its own crew.md boards without any registry")
    root = os.path.join(tmp, "solo")
    repo = os.path.join(root, "alone")
    write(os.path.join(repo, ".firstclaude", "crew.md"), crew_md([("solo-task", "ship", "one", "working", stamp(5), "")], []))
    config = os.path.join(root, "config")
    os.makedirs(os.path.join(root, "elsewhere"))
    env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
    for label, args, cwd in (("--repo", ["--repo", repo], os.path.join(root, "elsewhere")), ("no flag, run inside the repo", [], os.path.join(repo, ".firstclaude"))):
        proc = subprocess.run([sys.executable, BOARD] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd)
        out = proc.stdout.decode("utf-8", "replace")
        check("%s: exit 0 and the board names the task, no registry file" % label,
              proc.returncode == 0 and "solo-task" in out and "alone" in out and not os.path.exists(os.path.join(config, "firstclaude")), "exit %d %s" % (proc.returncode, out[:200]))


def tangle_checks(tmp):
    print("-- a main checkout left on a task branch is warned about on the board")
    root = os.path.join(tmp, "tangled")
    repo = os.path.join(root, "proj")
    write(os.path.join(repo, ".firstclaude", "crew.md"), crew_md([("t", "ship", "one", "working", stamp(5), "")], []))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(root, "config"))

    def run(*args):
        return subprocess.run([sys.executable, BOARD, "--repo", repo] + list(args), env=env, cwd=root, capture_output=True, text=True, encoding="utf-8").stdout

    check("no TANGLE line while it is on main", "TANGLE" not in run() and json.loads(run("--json"))["tangles"] == [])
    git(repo, "checkout", "-q", "-b", "fc/t")
    out = run()
    check("on a task branch the line stands under the count line", out.splitlines()[1].startswith("TANGLE: primary checkout on feature branch 'fc/t' (expected 'main')"), out)
    check("--json carries it under tangles", json.loads(run("--json"))["tangles"] == [out.splitlines()[1]])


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
            [("cart", "ship", "two", "reported", stamp(30), "https://example.test/pr/7"), ("prices", "scout", "", "sent", stamp(1), ""), ("gone-task", "ship", "two", "dropped", stamp(50), ""), ("looked", "scout", "one", "reported", stamp(70), "")],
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
        check("a scout that reported has ended: not on it, not counted", "looked" not in [r[2] for r in rows])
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

        print("-- --first-mate: only that firstboat session's projects")
        write(os.path.join(shop, ".firstclaude", "crew.md"), crew_md(
            [("cart", "ship", "two", "reported", stamp(30), "")], [("checkout", "scout", "cart report", "nothing")]).replace("First mate: mate [aa11]", "First mate: other-mate [zz99]"))
        code, out, err = run("--first-mate", "mate")
        print(out)
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in out.splitlines() if line.startswith("|")][2:]
        check("the project of another firstboat session is left out, with its tasks, backlog and decisions", code == 0 and err == "" and "shop" not in [r[0] for r in rows] and ["tally", "task", "flag", "ship", "working", "one", "5 min", ""] in rows, rows)
        check("the first line says whose projects and how many are registered", "Only the projects of firstboat mate (6 registered)." in out.splitlines()[0] and out.splitlines()[0].startswith("firstclaude board: 5 project(s), 1 open task(s), 2 backlog item(s), 1 open decision(s)."), out.splitlines()[0])
        check("a missing, a broken and a crewless project stay on it", sorted(r[0] for r in rows if r[1] == "project") == ["bare", "blob", "gone", "torn"], rows)
        code, out, err = run("--first-mate", "other-mate", "--json")
        data = json.loads(out)
        check("the other firstboat session gets its own project only", code == 0 and [p["name"] for p in data["projects"] if p["status"] == "ok"] == ["shop"] and data["first_mate"] == "other-mate" and all(r["project"] != "tally" for r in data["rows"]), out[:200])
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
        check("a First mate: look-alike under History does not make mate-9 the project's firstboat",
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
        no_registry_checks(tmp)
        tangle_checks(tmp)
        health_checks(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
