#!/usr/bin/env python3
"""test_fc_validate.py - offline checks for fc_validate.py. Run: python test_fc_validate.py

Builds one throwaway git repository with a worktree per case. The validate
commands are small Python files committed on each task's branch. No network,
no remote, no Claude session, no terminal.
"""

import json
import os
import shutil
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
SEEN = "import os, sys\nprint('tests:', sorted(os.listdir('tests')) if os.path.isdir('tests') else 'missing')\nsys.exit(0 if os.path.isfile(os.path.join('tests', 'bad.txt')) else 1)\n"
HANG = "import time\nprint('starting', flush=True)\ntime.sleep(120)\n"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        repo = os.path.join(tmp, "repo")
        os.makedirs(repo)
        g(repo, "init", "-q", "-b", "main")
        g(repo, "config", "core.autocrlf", "false")
        commit(repo, "base.txt", "base\n", "base")
        write(os.path.join(repo, ".git", "info", "exclude"), ".firstclaude/\n")
        slugs = ["green", "red", "hang", "dirty", "empty", "moved", "hidden", "nowt", "rel"]
        set_crew(repo, slugs + ["ghost"])
        work = {}
        work["green"] = task(repo, "green", [("check.py", OK), ("second.py", "print('second ran')\n")])
        work["red"] = task(repo, "red", [("check.py", BAD), ("second.py", "print('second ran')\n")])
        work["hang"] = task(repo, "hang", [("check.py", HANG)])
        work["dirty"] = task(repo, "dirty", [("check.py", OK)])
        work["empty"] = task(repo, "empty", [])
        work["moved"] = task(repo, "moved", [("check.py", OK)])
        work["rel"] = task(repo, "rel", [])
        work["nowt"] = task(repo, "nowt", [("check.py", OK)])
        work["hidden"] = task(repo, "hidden", [("seen.py", SEEN), ("tests/bad.txt", "FAIL\n"), (".gitattributes", "tests export-ignore\n")])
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

        print("-- a batch file never goes through cmd.exe with words cmd.exe would act on")
        bat = os.path.join(tmp, "bin", "v.bat").replace("\\", "/")
        os.makedirs(os.path.dirname(bat), exist_ok=True)
        with open(bat, "wb") as fh:
            fh.write(b"@echo branch copy v.bat, failing\r\n@exit /b 1\r\n")
        if os.name != "nt":
            os.chmod(bat, 0o755)  # else it is no program there, and is refused for that
        set_config(repo, validate=[bat + " x&echo INJECTED"])
        rec, code = fv.validate(repo, "green")
        check("a .bat with & inside a word: verdict error, exit 6, nothing of it ran", code == 6 and rec["verdict"] == "error" and "cmd.exe" in rec.get("why", "") and rec["commands"][0]["exit"] is None and rec["commands"][0]["output_tail"] == "", str(rec.get("why")) + " " + json.dumps(rec["commands"])[:300])
        for word in ("a&b", "a|b", "a<b", "a>b", "a^b", "%PATH%", "a!b", 'a"b', "(a)", "a b", "a,b", "a;b", "a=b"):
            check("a batch argument %r is refused" % word, fv.cmd_problem("C:/tools/v.cmd", ["v.cmd", word]) is not None)
        check("a batch argument of plain characters is let through", fv.cmd_problem("C:/tools/v.cmd", ["v.cmd", "run", "lint", "--fix", "a/b.c:d@e+f~g\\h_i"]) is None)
        check("a quoted batch path with spaces and brackets is let through", fv.cmd_problem("C:/Program Files (x86)/nodejs/npm.cmd", ["npm", "run", "lint"]) is None)
        check("a batch path with a bracket but no space is refused", fv.cmd_problem("C:/a(b)/v.bat", ["v.bat"]) is not None)
        check("upper-case .CMD and .BAT count too, a .exe is never checked", fv.cmd_problem("C:/x/V.CMD", ["V", "a&b"]) is not None and fv.cmd_problem("C:/x/V.BAT", ["V", "a&b"]) is not None and fv.cmd_problem("C:/x/p.exe", ["p", "a&b"]) is None)
        if os.name == "nt":
            set_config(repo, validate=[bat + " plain"])
            rec, code = fv.validate(repo, "green")
            check("the same .bat with plain words runs, and its exit 1 is a failure", code == 1 and rec["verdict"] == "failed" and rec["commands"][0]["exit"] == 1, str(rec.get("why")))

        print("-- the clean copy holds every committed file")
        set_config(repo, validate=[PY + " seen.py"])
        rec, code = fv.validate(repo, "hidden")
        check("a branch whose .gitattributes marks tests/ export-ignore still gets tests/ in the copy", code == 0 and rec["verdict"] == "passed" and "bad.txt" in rec["commands"][0]["output_tail"], str(rec.get("why")) + " " + (rec["commands"][0]["output_tail"] if rec["commands"] else ""))

        print("-- a relative program is the one in the clean copy, never one in the caller's folder")
        name = "tools/who.bat" if os.name == "nt" else "tools/who.sh"

        def program_text(words):
            return ("@echo %s\r\n" % words) if os.name == "nt" else ("#!/bin/sh\necho %s\n" % words)

        commit(work["rel"], name, program_text("from-copy"), "a program on the branch")
        if os.name != "nt":
            g(work["rel"], "update-index", "--chmod=+x", name)
            os.chmod(os.path.join(work["rel"], name), 0o755)  # the file as committed, or the worktree is dirty
            g(work["rel"], "commit", "-q", "-m", "make it executable")
        caller = os.path.join(tmp, "caller")
        write(os.path.join(caller, name), program_text("from-caller"))
        if os.name != "nt":
            os.chmod(os.path.join(caller, name), 0o755)
        set_config(repo, validate=[name])
        here = os.getcwd()
        try:
            os.chdir(caller)
            rec, code = fv.validate(repo, "rel")
            check("run from a folder holding its own %s: the branch's program ran" % name, code == 0 and "from-copy" in rec["commands"][0]["output_tail"] and "from-caller" not in rec["commands"][0]["output_tail"], str(rec.get("why")) + " " + (rec["commands"][0]["output_tail"] if rec["commands"] else ""))
            empty = os.path.join(tmp, "empty-caller")
            os.makedirs(empty)
            os.chdir(empty)
            rec, code = fv.validate(repo, "rel")
            check("run from an empty folder: the branch's program is still found and runs", code == 0 and "from-copy" in rec["commands"][0]["output_tail"], str(rec.get("why")))
        finally:
            os.chdir(here)

        print("-- the dirty check says when it did not run")
        set_config(repo, validate=[PY + " check.py"])
        rec, code = fv.validate(repo, "green")
        check("a worktree that was looked at: dirty_check clean", code == 0 and rec.get("dirty_check") == "clean", str(rec.get("dirty_check")))
        g(repo, "worktree", "remove", work["nowt"])
        rec, code = fv.validate(repo, "nowt")
        check("the row's worktree folder is gone: it still runs, and dirty_check says skipped and why", code == 0 and rec.get("dirty_check", "").startswith("skipped") and "does not exist" in rec["dirty_check"], str(rec.get("dirty_check")))
        crew = os.path.join(repo, ".firstclaude", "crew.md")
        with open(crew, encoding="utf-8") as fh:
            crew_text = fh.read()
        write(crew, crew_text.replace("| ../repo-fc-nowt |", "| - |"))
        rec, code = fv.validate(repo, "nowt")
        write(crew, crew_text)
        check("the row names no worktree: dirty_check says skipped and why", code == 0 and rec.get("dirty_check", "").startswith("skipped") and "no worktree" in rec["dirty_check"], str(rec.get("dirty_check")))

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
        check("nothing on stderr: no warning from the clean copy", proc.stderr == b"", proc.stderr.decode("utf-8", "replace")[:200])
        proc = subprocess.run([sys.executable, "-W", "error", SCRIPT, "--repo", repo, "--slug", "green"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check("with every Python warning turned into an error it still passes", proc.returncode == 0 and proc.stderr == b"", proc.stderr.decode("utf-8", "replace")[-200:])

        print("-- byte code left by running the proof in the worktree")
        write(os.path.join(work["green"], "__pycache__", "check.cpython-313.pyc"), "byte code")
        write(os.path.join(work["green"], "stray.pyc"), "byte code")
        before = tree_state(work["green"])
        rec, code = fv.validate(repo, "green")
        check("an untracked __pycache__ folder and a *.pyc file: not dirty, the checks run and pass", code == 0 and rec["verdict"] == "passed", "%s %s" % (rec["verdict"], rec.get("why")))
        check("the JSON line names them as ignored", sorted(rec.get("ignored", [])) == ["__pycache__/", "stray.pyc"], str(rec.get("ignored")))
        check("they are still there, untouched, and not in the copy that was checked", tree_state(work["green"]) == before and "__pycache__" not in rec["commands"][0]["output_tail"] and "stray.pyc" not in rec["commands"][0]["output_tail"], rec["commands"][0]["output_tail"])
        write(os.path.join(work["green"], "notes.txt"), "not committed\n")
        rec, code = fv.validate(repo, "green")
        check("any other untracked file beside them still refuses: dirty, exit 3, only it is listed", code == 3 and rec["verdict"] == "dirty" and rec["files"] == ["notes.txt"] and len(rec.get("ignored", [])) == 2, str(rec))
        os.remove(os.path.join(work["green"], "notes.txt"))
        write(os.path.join(work["green"], "newpkg", "__pycache__", "m.cpython-313.pyc"), "byte code")
        rec, code = fv.validate(repo, "green")
        check("a new untracked folder is dirty even when it so far holds only byte code", code == 3 and rec["files"] == ["newpkg/"], str(rec.get("files")))
        shutil.rmtree(os.path.join(work["green"], "newpkg"))
        write(os.path.join(work["green"], "check.pyc.txt"), "x")
        rec, code = fv.validate(repo, "green")
        check("a name that only looks like byte code is dirty", code == 3 and rec["files"] == ["check.pyc.txt"], str(rec.get("files")))
        os.remove(os.path.join(work["green"], "check.pyc.txt"))
        commit(work["green"], "tracked.pyc", "one", "a tracked pyc")
        write(os.path.join(work["green"], "tracked.pyc"), "two")
        rec, code = fv.validate(repo, "green")
        check("a changed tracked *.pyc is dirty: only untracked byte code is let through", code == 3 and rec["files"] == ["tracked.pyc"], str(rec.get("files")))
        g(work["green"], "checkout", "-q", "--", "tracked.pyc")
        write(os.path.join(work["green"], "__pycache__", "notbytecode.py"), "x = 1\n")
        rec, code = fv.validate(repo, "green")
        check("a __pycache__ folder holding a file that is not *.pyc is dirty, and that file is named", code == 3 and rec["files"] == ["__pycache__/notbytecode.py"], str(rec.get("files")))
        os.remove(os.path.join(work["green"], "__pycache__", "notbytecode.py"))
        g(work["green"], "config", "status.showUntrackedFiles", "no")
        write(os.path.join(work["green"], "untracked_src.py"), "x = 1\n")
        try:
            rec, code = fv.validate(repo, "green")
        finally:
            g(work["green"], "config", "--unset", "status.showUntrackedFiles")
        check("status.showUntrackedFiles=no does not hide an untracked file: dirty", code == 3 and rec["files"] == ["untracked_src.py"], str(rec.get("files")))
        os.remove(os.path.join(work["green"], "untracked_src.py"))
        check("the rule itself", [fv.is_byte_code(p) for p in ("__pycache__/", "a/b/__pycache__/", "a/__pycache__/x.pyc", "x.pyc", '"sp ace/__pycache__/"', "pyc", "a.pyc/", "__pycache__x/", "a.py", "a/__pycache__/x.py")] == [True, True, True, True, True, False, False, False, False, False])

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
