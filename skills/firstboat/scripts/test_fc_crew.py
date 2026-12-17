#!/usr/bin/env python3
"""test_fc_crew.py - the command that keeps the one Crew table. Run: python test_fc_crew.py

fc_crew.py is run as its own process under a temp CLAUDE_CONFIG_DIR; one made-up
project with a registry for the open-task check. The real ~/.claude is never
read or written. No git, no Claude session.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CREW = os.path.join(HERE, "fc_crew.py")
FILL = os.path.join(HERE, "fc_fill.py")
PROJECTS = os.path.join(HERE, "fc_projects.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def spaced_names():
    """A crewmate named as ListAgents shows it gets its row; | and a line break do not."""
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(tmp, "config"))
        crew = os.path.join(tmp, "config", "firstclaude", "crew.md")

        def run(*args):
            proc = subprocess.run([sys.executable, CREW] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out

        def text():
            return open(crew, encoding="utf-8").read() if os.path.isfile(crew) else ""

        code, data, out = run("add", "--name", "  dev terminal 2 ", "--ref", "cd34")
        check("add --name 'dev terminal 2': exit 0, one row named without the outer spaces", code == 0 and data.get("row", {}).get("crewmate") == "dev terminal 2" and "| dev terminal 2 |" in text(), out)
        code, data, out = run("add", "--name", "/crew two", "--opened", "launched")
        check("add --name '/crew two': exit 0", code == 0 and "| /crew two |" in text(), out)
        for bad, label in (("a|b", "a |"), ("dev\nterminal", "a line break"), ("   ", "only spaces")):
            before = text()
            code, data, out = run("add", "--name", bad)
            check("add --name with %s: exit 2, the file unchanged" % label, code == 2 and text() == before, out)
        code, data, out = run("remove", "--name", "dev terminal 2")
        check("remove --name 'dev terminal 2': exit 0, its row gone, the other kept", code == 0 and "dev terminal 2" not in text() and "| /crew two |" in text(), out)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        home = os.path.join(tmp, "mate home")
        os.makedirs(home)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
        env["HOME"] = env["USERPROFILE"] = os.path.join(tmp, "empty home")
        env.pop("HOMEDRIVE", None)
        env.pop("HOMEPATH", None)
        crew_file = os.path.join(config, "firstclaude", "crew.md")

        def run(script, *args):
            proc = subprocess.run([sys.executable, script] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out, proc.stderr.decode("utf-8", "replace").strip()

        def text():
            with open(crew_file, encoding="utf-8") as fh:
                return fh.read()

        code, data, out, err = run(CREW, "list")
        check("list without a file: exit 0, an empty crew, cap 0, and nothing is created", code == 0 and data.get("crew") == [] and data.get("launch_up_to") == 0 and data.get("exists") is False and not os.path.exists(crew_file), out)

        print("-- add")
        code, data, out, err = run(CREW, "add", "--name", "one", "--ref", "bb22", "--session-id", "s-one")
        check("add creates the file: exit 0, one JSON line", code == 0 and err == "" and data.get("added") is True and "\n" not in out, "exit %d %s %s" % (code, out, err))
        print(text())
        stamp = time.strftime("%Y-%m-%d")
        check("the file is # Crew, the table in the step 1.7 columns, and Launch up to 0", text().startswith("# Crew\n\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n| one | bb22 | s-one | user | " + stamp) and text().endswith(" | 0 |\n\nLaunch up to 0\n"), text())
        code, data, out, _ = run(CREW, "add", "--name", "two", "--ref", "[cc33]", "--opened", "launched", "--tasks-done", "2")
        check("a second crewmate: appended; a ref given as [ref] is stored bare", code == 0 and "| two | cc33 |  | launched | " in text() and text().rstrip().endswith("| 2 |\n\nLaunch up to 0"), text())
        code, _, out, _ = run(FILL, "--all")
        check("fc_fill.py reads the table the command wrote", code == 0 and [l.split("|")[1].strip() for l in out.splitlines()[2:]] == ["one", "two"], out)
        chosen = [row["chosen"] for row in data["crew"] if row["crewmate"] == "one"][0]
        code, data, out, _ = run(CREW, "add", "--name", "one", "--tasks-done", "3")
        row = [r for r in data.get("crew", []) if r["crewmate"] == "one"]
        check("add for a name already listed updates only the cells given", code == 0 and data.get("added") is False and data.get("updated") is True and len(row) == 1 and row[0] == {"crewmate": "one", "ref": "bb22", "session id": "s-one", "opened": "user", "chosen": chosen, "tasks done": "3"}, out)
        check("and adds no second row", text().count("| one |") == 1, text())
        for args, label in ((("--name", "a|x"), "a name with a |"), (("--name", "x", "--ref", "a|b"), "a cell with | in it"), (("--name", "x", "--opened", "robot"), "an unknown --opened"), (("--name", "x", "--tasks-done", "-1"), "a negative count")):
            before = text()
            code, data, out, _ = run(CREW, "add", *args)
            check("add with %s: exit 2, the file unchanged" % label, code == 2 and text() == before, out)

        print("-- set-cap")
        code, data, out, _ = run(CREW, "set-cap", "3")
        check("set-cap 3 rewrites the Launch line and nothing else", code == 0 and data.get("launch_up_to") == 3 and text().endswith("\n\nLaunch up to 3\n") and text().count("Launch up to") == 1 and "| one | bb22 |" in text() and "| two | cc33 |" in text(), text())
        code, _, out, _ = run(sys.executable if False else CREW, "list")
        check("list shows both crewmates and the cap", code == 0 and [r["crewmate"] for r in json.loads(out)["crew"]] == ["one", "two"] and json.loads(out)["launch_up_to"] == 3, out)
        code, data, out, _ = run(CREW, "set-cap", "-1")
        check("a negative cap: exit 2", code == 2 and "Launch up to 3" in text(), out)
        code, data, out, _ = run(CREW, "set-cap", "many")
        check("a cap that is no number: usage error, exit 2", code == 2 and "Launch up to 3" in text())

        print("-- remove")
        project = os.path.join(tmp, "work", "tally")
        os.makedirs(os.path.join(project, ".git"))
        stamp = time.strftime("%Y-%m-%d %H:%M")
        write(os.path.join(project, ".firstclaude", "crew.md"), "First mate: mate\n\n# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n| flag | ship | one | - | - | working | %s | |\n" % stamp)
        run(PROJECTS, "add", "--path", project, "--name", "tally")
        code, data, out, _ = run(CREW, "remove", "--name", "one")
        print(out)
        check("remove of a crewmate with an open task: exit 3, the line names the task, the row stays", code == 3 and "flag in tally (working)" in data.get("error", "") and "| one |" in text(), out)
        code, data, out, _ = run(CREW, "remove", "--name", "two")
        check("remove of a free crewmate: exit 0, its row is gone, the other and the cap stay", code == 0 and "| two |" not in text() and "| one | bb22 |" in text() and "Launch up to 3" in text(), text())
        code, data, out, _ = run(CREW, "remove", "--name", "two")
        check("remove of a name not in the table: exit 2", code == 2, out)
        write(os.path.join(config, "firstclaude", "crew", "three.json"), "{not json")
        run(CREW, "add", "--name", "three")
        code, data, out, _ = run(CREW, "remove", "--name", "three")
        check("remove while the free check cannot tell: exit 3", code == 3 and "cannot tell" in data.get("error", "") and "| three |" in text(), out)
        code, data, out, _ = run(CREW, "remove", "--name", "one", "--with-open-task")
        check("--with-open-task removes it anyway", code == 0 and "| one |" not in text(), out)

        print("-- a file that holds more than the table")
        write(crew_file, "# Crew\n\nA note the user wrote.\n\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n| old | r1 | s1 | user | 2026-12-01 09:00 | 5 |\n\nLaunch up to 1\n\n# Notes\n\n| a | b |\n|---|---|\n| keep | me |\n")
        code, data, out, _ = run(CREW, "add", "--name", "new")
        got = text()
        check("the other lines are kept as they are: the note, a later section and its table", code == 0 and "A note the user wrote." in got and got.endswith("# Notes\n\n| a | b |\n|---|---|\n| keep | me |\n") and "| old | r1 | s1 | user | 2026-12-01 09:00 | 5 |\n| new |" in got and got.count("Launch up to 1") == 1, got)
        code, data, out, _ = run(CREW, "set-cap", "4")
        check("set-cap there changes only its line", code == 0 and text() == got.replace("Launch up to 1", "Launch up to 4"), text())
        write(crew_file, "Launch up to 2\n")
        code, data, out, _ = run(CREW, "add", "--name", "solo")
        check("a file with only the Launch line: the table is put in, the cap is kept, once", code == 0 and "| solo |" in text() and text().count("Launch up to 2") == 1 and data.get("launch_up_to") == 2, text())
        code, _, out, _ = run(FILL, "--all")
        check("and fc_fill.py still reads it", code == 0 and "| solo |" in out, out)
        with open(crew_file, "wb") as fh:
            fh.write(b"\xff\xfe\x00 not text")
        code, data, out, err = run(CREW, "add", "--name", "x")
        check("a file that cannot be read: exit 4, not overwritten, no traceback", code == 4 and open(crew_file, "rb").read() == b"\xff\xfe\x00 not text" and "Traceback" not in err, out + err)
        check("no temp file is left", [n for n in os.listdir(os.path.dirname(crew_file)) if n.endswith(".tmp")] == [])

        print("-- --repo: the Crew table of a repo of its own")
        os.remove(crew_file)
        solo = os.path.join(tmp, "work", "solo")
        os.makedirs(os.path.join(solo, ".git"))
        solo_crew = os.path.join(solo, ".firstclaude", "crew.md")
        stamp = time.strftime("%Y-%m-%d %H:%M")
        CR = "\r\n"
        rest = CR.join(["# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|",
                        "| t1 | ship | a | - | - | working | %s | |" % stamp, "", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|",
                        "", "# History", "", "## t1", "- %s sent to a" % stamp, ""])
        head = CR.join(["# Crew", "", "First mate: mate [aa11]", "", "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|",
                        "", "Launch up to 0", "", ""])
        os.makedirs(os.path.dirname(solo_crew), exist_ok=True)
        with open(solo_crew, "w", encoding="utf-8", newline="") as fh:
            fh.write(head + rest)

        def solo_text():
            with open(solo_crew, encoding="utf-8", newline="") as fh:
                return fh.read()

        code, data, out, _ = run(CREW, "add", "--name", "a", "--ref", "r1", "--repo", solo)
        got = solo_text()
        print(got.replace(CR, "\n"))
        top = CR.join(["# Crew", "", "First mate: mate [aa11]", "", "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|", "| a | r1 |  | user | "])
        check("add --repo: the row goes into the repo's Crew table, under the First mate: line", code == 0 and data.get("added") is True and got.startswith(top), out)
        check("Tasks, Backlog and History stay byte for byte, CRLF kept", got.endswith("Launch up to 0" + CR + CR + rest) and "\n" not in got.replace(CR, ""), got[-200:])
        check("and the global file is not created", not os.path.exists(crew_file))
        code, data, out, _ = run(CREW, "set-cap", "2", "--repo", solo)
        got = solo_text()
        check("set-cap --repo changes only the repo's Launch line", code == 0 and ("Launch up to 2" + CR) in got and got.count("Launch up to") == 1 and got.endswith(rest), got[-200:])
        mixed = os.path.join(tmp, "work", "mixed")
        mixed_crew = os.path.join(mixed, ".firstclaude", "crew.md")
        os.makedirs(os.path.dirname(mixed_crew))
        before = ("# Crew\r\n\r\nFirst mate: mate [aa11]\n\r\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\r\n|---|---|---|---|---|---|\r\n"
                  "| old | r1 | s1 | user | 2026-12-01 09:00 | 5 |\n\r\nLaunch up to 1\r\n\r\n# Tasks\n\nno newline at the end")
        with open(mixed_crew, "w", encoding="utf-8", newline="") as fh:
            fh.write(before)
        code, data, out, _ = run(CREW, "add", "--name", "new", "--repo", mixed)
        with open(mixed_crew, encoding="utf-8", newline="") as fh:
            got = fh.read()
        new_row = re.findall(r"\| new \|[^\r\n]*\r\n", got)
        check("mixed endings: every line add did not touch keeps its own ending (LF or CRLF), the missing last one stays missing; the new row takes the usual CRLF",
              code == 0 and len(new_row) == 1 and got.replace(new_row[0], "", 1) == before, repr(got))
        code, _, out, _ = run(FILL, "--repo", solo)
        check("fc_fill.py --repo reads the table the command wrote", code == 0 and "| a |" in out and "Project" not in out, out)
        code, data, out, _ = run(CREW, "remove", "--name", "a", "--repo", solo)
        check("remove --repo of a crewmate whose task is open in that repo (not registered): exit 3", code == 3 and "t1 in solo (working)" in data.get("error", ""), out)
        code, data, out, _ = run(CREW, "list", "--repo", solo)
        check("list --repo", code == 0 and [r["crewmate"] for r in data["crew"]] == ["a"] and data["launch_up_to"] == 2, out)
        shared = os.path.join(tmp, "work", "shared")
        write(os.path.join(shared, ".firstclaude", "crew.md"), "# Crew\n\nFirst mate: mate\n\n" + rest.replace(CR, "\n"))
        before = open(os.path.join(shared, ".firstclaude", "crew.md"), "rb").read()
        code, data, out, _ = run(CREW, "add", "--name", "b", "--repo", shared)
        check("--repo on a crew.md without a Crew table: exit 2, it uses the one crew, nothing written", code == 2 and "leave out --repo" in data.get("error", "") and open(os.path.join(shared, ".firstclaude", "crew.md"), "rb").read() == before, out)
        code, data, out, _ = run(CREW, "list", "--repo", os.path.join(tmp, "work", "nothing"))
        check("--repo on a folder without crew.md: exit 4", code == 4, out)

        print("-- the Launch line belongs to the Crew section only")
        odd = os.path.join(tmp, "work", "odd")
        odd_file = os.path.join(odd, ".firstclaude", "crew.md")
        history = "# History\n\n## t9\n- 2026-12-01 10:00 the note said: Launch up to 9\nLaunch up to 9\n"
        write(odd_file, "# Crew\n\nFirst mate: mate\n\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n| a |  |  | user |  |  |\n\n# Tasks\n\n" + history)
        sys.path.insert(0, HERE)
        import fc_fill  # type: ignore[import-not-found]

        check("fc_fill.py reads no cap from a Launch line under History", fc_fill.launch_cap(odd_file) == 0, str(fc_fill.launch_cap(odd_file)))
        code, data, out, _ = run(CREW, "list", "--repo", odd)
        check("list --repo: no cap in the Crew section is 0, whatever History says", code == 0 and data["launch_up_to"] == 0, out)
        code, data, out, _ = run(CREW, "set-cap", "1", "--repo", odd)
        got = open(odd_file, encoding="utf-8").read()
        check("set-cap writes its line under the Crew table and leaves History as it was", code == 0 and got.endswith(history) and "| a |  |  | user |  |  |\n\nLaunch up to 1\n\n# Tasks" in got, got)
        check("fc_fill.py then reads 1", fc_fill.launch_cap(odd_file) == 1)

        print("-- applies_to never falls back from a repo crew.md it cannot read")
        sys.path.insert(0, os.path.dirname(CREW))
        import fc_crew  # type: ignore[import-not-found]

        os.environ["CLAUDE_CONFIG_DIR"] = config
        try:
            check("applies_to: the repo's own crew.md while it is UTF-8", fc_fill.same_path(fc_crew.applies_to(odd), odd_file))
            good = open(odd_file, "rb").read()
            with open(odd_file, "ab") as fh:
                fh.write("A café note.\n".encode("latin-1"))
            try:
                fc_crew.applies_to(odd)
                code, message = 0, ""
            except fc_crew.CrewError as error:
                code, message = error.code, error.message
            check("one Latin-1 byte in it: exit 4 naming that file, never the global crew file", code == 4 and odd_file in message and "UTF-8" in message, "%s %s" % (code, message))
            with open(odd_file, "wb") as fh:
                fh.write(good)
        finally:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)

        print("-- a save whose rename fails leaves crew.md as it was (in process)")
        sys.path.insert(0, os.path.dirname(CREW))
        import fc_crew  # type: ignore[import-not-found]

        before = open(odd_file, "rb").read()
        real_replace = fc_crew.os.replace

        def failing_replace(src, dst):
            raise OSError(13, "denied")

        for call, label in ((lambda: fc_crew.add("zed", path=odd_file), "add"), (lambda: fc_crew.set_cap(4, repo=odd), "set-cap"), (lambda: fc_crew.remove("a", repo=odd), "remove")):
            fc_crew.os.replace = failing_replace
            try:
                failed = None
                try:
                    call()
                except fc_crew.CrewError as error:
                    failed = error.code
            finally:
                fc_crew.os.replace = real_replace
            left = [n for n in os.listdir(os.path.dirname(odd_file)) if n.endswith(".tmp")]
            check("%s with a rename that fails: exit 4, crew.md byte for byte as it was, no temp file left" % label, failed == 4 and open(odd_file, "rb").read() == before and left == [], str((failed, left)))

        print("-- the global crew.md is locked from read to rename")
        lock = crew_file + ".lock"
        write(crew_file, "# Crew\n\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n\nLaunch up to 2\n")
        names = ["w%d" % n for n in range(8)]
        procs = [subprocess.Popen([sys.executable, CREW, "add", "--name", name], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home) for name in names]
        codes = [proc.wait() for proc in procs]
        for proc in procs:
            proc.stdout.close()
            proc.stderr.close()
        got = text()
        check("eight writers at once: all exit 0, all eight rows there, one table, no lock left", codes == [0] * 8 and all("| %s |" % name in got for name in names) and got.count("| Crewmate |") == 1 and not os.path.exists(lock), str(codes) + got)
        import threading

        real_save = fc_crew.save

        def slow_save(*args):
            time.sleep(0.3)
            return real_save(*args)

        os.environ["CLAUDE_CONFIG_DIR"] = config
        fc_crew.save = slow_save
        try:
            results = []
            threads = [threading.Thread(target=lambda name=name: results.append(fc_crew.add(name)["added"])) for name in ("slow-a", "slow-b")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        finally:
            fc_crew.save = real_save
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        got = text()
        check("two writers whose reads overlap (save slowed by 0.3 s): the second waits, both rows are there", results == [True, True] and "| slow-a |" in got and "| slow-b |" in got and not os.path.exists(lock), got)
        before = text()
        write(lock, "999999 held\n")
        start = time.time()
        code, data, out, _ = run(CREW, "add", "--name", "late")
        took = time.time() - start
        check("a held lock: exit 6 after about 2 s of waiting, crew.md as it was, the other writer's lock left alone", code == 6 and took >= 1.9 and text() == before and os.path.exists(lock) and "held by another writer" in data.get("error", ""), "%s %.1fs" % (out, took))
        code, data, out, _ = run(CREW, "set-cap", "5")
        check("set-cap on a held lock: exit 6 too, nothing written", code == 6 and text() == before, out)
        code, data, out, _ = run(CREW, "list")
        check("list takes no lock: exit 0 while it is held", code == 0, out)
        waiter = subprocess.Popen([sys.executable, CREW, "add", "--name", "patient"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
        time.sleep(0.6)
        os.remove(lock)
        out_bytes, _ = waiter.communicate()
        check("the second writer waits: once the lock goes it writes its row", waiter.returncode == 0 and "| patient |" in text() and not os.path.exists(lock), out_bytes.decode("utf-8", "replace"))
        write(lock, "999999 died\n")
        old = time.time() - 60
        os.utime(lock, (old, old))
        code, data, out, _ = run(CREW, "add", "--name", "after-crash")
        check("a lock older than 30 s is taken over with a note, the row written, no lock left", code == 0 and "stale lock" in data.get("lock_note", "") and "| after-crash |" in text() and not os.path.exists(lock)
              and not [n for n in os.listdir(os.path.dirname(crew_file)) if ".stale." in n], out)
        import fc_text  # type: ignore[import-not-found]

        try:
            with fc_text.locked(crew_file):
                held_inside = os.path.exists(lock)
                raise ValueError("boom")
        except ValueError:
            pass
        check("an exception inside the lock: the lock file is gone", held_inside and not os.path.exists(lock))
        odd_lock = odd_file + ".lock"
        write(odd_lock, "999999 held\n")
        code, data, out, _ = run(CREW, "set-cap", "2", "--repo", odd)
        check("a repo's crew.md is locked too, since fc_task.py writes it: set-cap --repo is exit 6 while the lock is held", code == 6, out)
        os.remove(odd_lock)
        code, data, out, _ = run(CREW, "set-cap", "2", "--repo", odd)
        check("and exit 0 once it is gone, no lock left", code == 0 and not os.path.exists(odd_lock), out)
        bare = os.path.join(tmp, "work", "bare-folder")
        os.makedirs(bare)
        code, data, out, _ = run(CREW, "set-cap", "2", "--repo", bare)
        check("a folder without .firstclaude: exit 4, and none is made", code == 4 and os.listdir(bare) == [], out)
    spaced_names()
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        import traceback

        traceback.print_exc(file=sys.stdout)
        print("FAIL  the test stopped on an uncaught exception (traceback above): %s: %s" % (type(error).__name__, error))
        print("\nFAILED: the test did not finish")
        sys.exit(1)
