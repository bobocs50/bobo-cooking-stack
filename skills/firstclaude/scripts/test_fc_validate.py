#!/usr/bin/env python3
"""test_fc_validate.py - offline checks for fc_validate.py. Run: python test_fc_validate.py

Builds one throwaway git repository with a worktree per case. The validate
commands are small Python files committed on each task's branch. No network,
no remote, no Claude session, no terminal.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_validate as fv  # noqa: E402

SCRIPT = os.path.join(HERE, "fc_validate.py")
PY = '"%s"' % sys.executable.replace("\\", "/")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail else ""))
    if not condition:
        FAILED.append(label)


def g(cwd, *args):
    out = subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if out.returncode != 0:
        raise RuntimeError("git %s failed in %s: %s" % (" ".join(args), cwd, out.stderr.decode("utf-8", "replace")))
    return out.stdout.decode("utf-8", "replace").strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def commit(cwd, name, text, message):
    write(os.path.join(cwd, name), text)
    g(cwd, "add", "--", name)
    g(cwd, "commit", "-q", "-m", message)


def set_config(repo, validate=(), ship=""):
    rows = ["| mode | local-only |", "| yolo | off |", "| branch-prefix | fc/ |", "| base | main |"]
    rows += ["| validate | %s |" % line for line in validate]
    if ship:
        rows.append("| ship-command | %s |" % ship)
    write(os.path.join(repo, ".firstclaude", "config.md"), "# Config\n\n| Key | Value |\n|---|---|\n" + "\n".join(rows) + "\n")


def set_crew(repo, slugs):
    lines = ["# Crew", "", "First mate: mate [aa11]", "", "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|",
             "| one | bb22 | s-1 | user | 2026-01-01 10:00 | 0 |", "", "# Tasks", "",
             "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    for slug in slugs:
        lines.append("| %s | ship | one | ../repo-fc-%s | fc/%s | working | 2026-01-01 10:00 | |" % (slug, slug, slug))
    lines += ["| look | scout | one | - | - | reported | 2026-01-01 10:00 | |", "", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "",
              "# History", "", "## green", "- 2026-01-01 10:01 sent to one", ""]
    write(os.path.join(repo, ".firstclaude", "crew.md"), "\n".join(lines))


def task(repo, slug, files):
    work = repo + "-fc-" + slug
    g(repo, "worktree", "add", "-q", work, "-b", "fc/" + slug)
    for name, text in files:
        commit(work, name, text, "add " + name)
    return work


def tree_state(folder):
    """Every file of a folder with size and time, plus git's view: to prove nothing touched it."""
    seen = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in names:
            path = os.path.join(root, name)
            info = os.stat(path)
            seen.append((os.path.relpath(path, folder), info.st_size, info.st_mtime_ns))
    return sorted(seen), g(folder, "status", "--porcelain"), g(folder, "rev-parse", "HEAD")


def temp_leftovers():
    return sorted(name for name in os.listdir(tempfile.gettempdir()) if name.startswith("fc-validate-"))


def refused(label, code, call):
    try:
        call()
    except fv.fc_land.LandError as error:
        check(label, error.code == code, "exit %d: %s" % (error.code, error.message[:70]))
        return
    check(label, False, "no refusal")


OK = "import os, sys\nprint('files:', sorted(os.listdir('.')))\nopen('marker.txt', 'w').write('ran')\nsys.exit(0)\n"
BAD = "import sys\nprint('line one')\nprint('the check found a problem')\nsys.exit(3)\n"
HANG = "import time\nprint('starting', flush=True)\ntime.sleep(120)\n"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        repo = os.path.join(tmp, "repo")
        os.makedirs(repo)
        g(repo, "init", "-q", "-b", "main")
        g(repo, "config", "core.autocrlf", "false")
        commit(repo, "base.txt", "base\n", "base")
        write(os.path.join(repo, ".git", "info", "exclude"), ".firstclaude/\n")
        slugs = ["green", "red", "hang", "dirty", "empty", "moved"]
        set_crew(repo, slugs + ["ghost"])
        work = {}
        work["green"] = task(repo, "green", [("check.py", OK), ("second.py", "print('second ran')\n")])
        work["red"] = task(repo, "red", [("check.py", BAD), ("second.py", "print('second ran')\n")])
        work["hang"] = task(repo, "hang", [("check.py", HANG)])
        work["dirty"] = task(repo, "dirty", [("check.py", OK)])
        work["empty"] = task(repo, "empty", [])
        work["moved"] = task(repo, "moved", [("check.py", OK)])
        write(os.path.join(work["dirty"], "scratch.txt"), "not committed\n")
        write(os.path.join(work["green"], ".gitignore"), "")  # placeholder removed below; keeps the helper honest
        os.remove(os.path.join(work["green"], ".gitignore"))
        before_temp = temp_leftovers()

        print("-- how a command line is split")
        check("quotes group words and nothing else is interpreted", fv.split_command('prog "a b" c$HOME *.py') == (["prog", "a b", "c$HOME", "*.py"], None))
        for line in ("a | b", "a && b", "a > out.txt", "a ; b", "a 2>&1"):
            argv, why = fv.split_command(line)
            check("%r is refused as needing a shell" % line, argv is None and "needs a shell" in why, str(why))
        check("an unclosed quote is refused", fv.split_command('prog "open')[0] is None)
        check("an empty line is refused", fv.split_command("   ")[0] is None)

        print("-- green")
        set_config(repo, validate=[PY + " check.py", PY + " second.py"])
        before = tree_state(work["green"])
        main_before = tree_state(repo)
        rec, code = fv.validate(repo, "green")
        check("two commands that exit 0: verdict passed, exit 0", code == 0 and rec["verdict"] == "passed" and [c["exit"] for c in rec["commands"]] == [0, 0], str(rec.get("why")))
        check("the record names the commit that was checked", rec["tip"] == g(repo, "rev-parse", "fc/green") and rec["commits"] == 2)
        check("the commands saw the committed files only: no .git, nothing of another task", "'base.txt', 'check.py', 'second.py'" in rec["commands"][0]["output_tail"] and ".git" not in rec["commands"][0]["output_tail"], rec["commands"][0]["output_tail"])
        check("the crewmate's worktree is untouched, the file a command wrote is not in it", tree_state(work["green"]) == before and not os.path.exists(os.path.join(work["green"], "marker.txt")))
        check("the main checkout is untouched", tree_state(repo) == main_before and not os.path.exists(os.path.join(repo, "marker.txt")))
        check("the temp folder is gone afterwards", temp_leftovers() == before_temp, str(temp_leftovers()))
        rec, code = fv.validate(repo, "green", keep=True)
        check("--keep leaves the clean copy with the command's file in it", code == 0 and os.path.isfile(os.path.join(rec["kept"], "marker.txt")) and not os.path.isdir(os.path.join(rec["kept"], ".git")), rec.get("kept", ""))
        fv.remove_tree(os.path.dirname(rec["kept"]))

        print("-- red")
        before = tree_state(work["red"])
        rec, code = fv.validate(repo, "red")
        check("a command that exits 3: verdict failed, exit 1", code == 1 and rec["verdict"] == "failed" and rec["commands"][0]["exit"] == 3, str(rec.get("why")))
        check("its last output lines are in the record, and the second command did not run", "the check found a problem" in rec["commands"][0]["output_tail"] and len(rec["commands"]) == 1 and rec["not_run"] == 1)
        check("the red task's worktree is untouched", tree_state(work["red"]) == before)

        print("-- refused before anything runs")
        before = tree_state(work["dirty"])
        rec, code = fv.validate(repo, "dirty")
        check("an untracked file in the worktree: verdict dirty, exit 3, nothing ran", code == 3 and rec["verdict"] == "dirty" and rec["commands"] == [] and rec["files"] == ["scratch.txt"], str(rec.get("why")))
        check("the dirty worktree and its file are untouched", tree_state(work["dirty"]) == before)
        rec, code = fv.validate(repo, "empty")
        check("a branch with no commit over the base: verdict no commits, exit 3", code == 3 and rec["verdict"] == "no commits" and rec["commands"] == [], str(rec.get("why")))
        g(work["moved"], "checkout", "-q", "--detach", "HEAD~1")
        rec, code = fv.validate(repo, "moved")
        check("a worktree that is not at the branch tip: verdict dirty, exit 3", code == 3 and rec["verdict"] == "dirty" and "branch" in rec["why"], str(rec.get("why")))

        print("-- nothing to run, and the ship command")
        set_config(repo)
        rec, code = fv.validate(repo, "green")
        check("no validate row: verdict nothing to run, exit 5, never passed", code == 5 and rec["verdict"] == "nothing to run" and rec["commands"] == [], rec["verdict"])
        set_config(repo, ship="python tools/ship.py --intent")
        marker = os.path.join(tmp, "ship-ran.txt")
        rec, code = fv.validate(repo, "green")
        check("a ship command is printed and never run", code == 5 and rec["ship_command"] == "python tools/ship.py --intent" and rec["commands"] == [] and not os.path.exists(marker), str(rec.get("ship_command")))
        set_config(repo, validate=["-", PY + " check.py"])
        rec, code = fv.validate(repo, "green")
        check("a validate row holding only - is no command", code == 0 and len(rec["commands"]) == 1)

        print("-- commands that cannot start")
        set_config(repo, validate=["no-such-program-fc-xyz --flag", PY + " check.py"])
        rec, code = fv.validate(repo, "green")
        check("a program that does not exist: verdict error, exit 6", code == 6 and rec["verdict"] == "error" and "not found" in rec["why"] and rec["not_run"] == 1, str(rec.get("why")))
        set_config(repo, validate=[PY + " check.py | tee out.txt"])
        rec, code = fv.validate(repo, "green")
        check("a line with a pipe: verdict error, exit 6, nothing ran", code == 6 and rec["verdict"] == "error" and rec["commands"] == [] and "needs a shell" in rec["why"], str(rec.get("why")))
        check("no temp folder was left by the refused runs", temp_leftovers() == before_temp, str(temp_leftovers()))

        print("-- a command that hangs")
        set_config(repo, validate=[PY + " check.py", PY + " second.py"])
        started = time.time()
        rec, code = fv.validate(repo, "hang", timeout=3)
        took = time.time() - started
        check("stopped after the timeout: verdict failed, exit 1, timed_out set", code == 1 and rec["verdict"] == "failed" and rec["commands"][0]["timed_out"] is True and rec["commands"][0]["exit"] is None, str(rec.get("why")))
        check("it came back in well under the command's 120 seconds, with the output so far", took < 60 and "starting" in rec["commands"][0]["output_tail"], "%.0f s" % took)
        check("the temp folder is gone after the timeout too", temp_leftovers() == before_temp, str(temp_leftovers()))

        print("-- bad input and the command line")
        refused("a scout row is bad input (exit 2)", 2, lambda: fv.validate(repo, "look"))
        refused("a slug with no row is exit 4", 4, lambda: fv.validate(repo, "nobody"))
        refused("a row whose branch does not exist is exit 4", 4, lambda: fv.validate(repo, "ghost"))
        set_config(repo, validate=[PY + " check.py"])
        proc = subprocess.run([sys.executable, SCRIPT, "--repo", repo, "--slug", "green"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        lines = proc.stdout.decode("utf-8").strip().splitlines()
        check("the script prints one JSON line and exits 0 for passed", proc.returncode == 0 and len(lines) == 1 and json.loads(lines[0])["verdict"] == "passed", str(proc.returncode))
        proc = subprocess.run([sys.executable, SCRIPT, "--repo", repo, "--slug", "red"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check("and exits 1 for failed", proc.returncode == 1 and json.loads(proc.stdout.decode("utf-8"))["verdict"] == "failed")
        proc = subprocess.run([sys.executable, SCRIPT, "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check("--help works", proc.returncode == 0 and b"--timeout" in proc.stdout)
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        check("the script never uses a shell and never pushes, merges or commits", "shell=True" not in source and "os.system" not in source and '"push"' not in source and '"merge"' not in source and '"commit"' not in source)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
