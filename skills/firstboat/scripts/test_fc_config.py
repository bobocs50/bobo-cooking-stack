#!/usr/bin/env python3
"""test_fc_config.py - one key of config.md at a time. Run: python test_fc_config.py

A made-up repo folder with a config.md in the shape of landing.md step 2;
fc_config.py runs as its own process. fc_land.py and fc_validate.py then read
what it wrote. No git, no Claude session, nothing outside the temp folder.
"""

import difflib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "fc_config.py")
FAILED = []

START = ("# Config\r\n\r\nNotes the user keeps above the table.\r\n\r\n| Key | Value |\r\n|---|---|\r\n| mode | local-only |\r\n| yolo | off |\r\n"
         "| branch-prefix | fc/ |\r\n| base | main |\r\n| merge-method | squash |\r\n\r\n# Later\r\n\r\n| a | b |\r\n|---|---|\r\n| mode | not this one |\r\n")


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def fc_config_value(value):
    import fc_config  # type: ignore[import-not-found]

    return fc_config.check_value("keep", value)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        repo = os.path.join(tmp, "repo")
        path = os.path.join(repo, ".firstclaude", "config.md")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(START)

        def run(*args, cwd=None):
            proc = subprocess.run([sys.executable, CONFIG] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd or tmp)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out, proc.stderr.decode("utf-8", "replace").strip()

        def text():
            with open(path, encoding="utf-8", newline="") as fh:
                return fh.read()

        print("-- list and get")
        code, data, out, err = run("list", "--repo", repo)
        print(out)
        check("list: exit 0, every known key with its value or default", code == 0 and err == "" and data["config"]["mode"] == "local-only" and data["config"]["fresh-at"] == "60" and data["config"]["wait-cap"] == "60" and data["config"]["long-running"] == "20" and data["config"]["validate"] == [] and data["config"]["ship-command"] is None, out)
        check("list names the keys without a row", data.get("unset") == ["launch-mode", "fresh-at", "fresh-hard", "wait-cap", "long-running", "low-memory", "validate", "ship-command", "keep"], str(data.get("unset")))
        check("a table under a later heading is not the Config table", data["config"]["mode"] == "local-only")
        code, _, out, _ = run("get", "base", "--repo", repo)
        check("get base: the bare value, exit 0", code == 0 and out == "main", out)
        code, _, out, _ = run("get", "fresh-hard", cwd=repo)
        check("get of a key without a row: its default, exit 0; --repo defaults to the current folder", code == 0 and out == "85", out)
        code, _, out, _ = run("get", "ship-command", "--repo", repo)
        check("get of a key without a row and without a default: nothing, exit 1", code == 1 and out == "", out)
        code, _, out, _ = run("get", "colour", "--repo", repo)
        check("get of an unknown key: exit 2", code == 2 and "unknown key" in out, out)

        print("-- set")
        code, data, out, _ = run("set", "yolo", "on", "--repo", repo)
        check("set yolo on: the row changes in place, exit 0", code == 0 and data.get("changed") is True and data.get("was") == "off" and "| yolo | on |\r\n" in text() and "| yolo | off |" not in text(), out)
        check("every other line stays byte for byte, CRLF kept", text() == START.replace("| yolo | off |", "| yolo | on |"), text())
        code, data, out, _ = run("set", "fresh-at", "70", "--repo", repo)
        got = text()
        check("set of a key without a row adds it at the end of the Config table", code == 0 and "| merge-method | squash |\r\n| fresh-at | 70 |\r\n\r\n# Later" in got, got)
        code, data, out, _ = run("set", "fresh-at", "70", "--repo", repo)
        check("the same value again: changed false, the file is not rewritten", code == 0 and data.get("changed") is False and text() == got, out)
        bad = (("mode", "github"), ("yolo", "yes"), ("merge-method", "fast-forward"), ("launch-mode", "bypassPermissions"), ("launch-mode", "dontAsk"),
               ("fresh-at", "sixty"), ("fresh-at", "0"), ("fresh-at", "101"), ("fresh-at", "90"), ("fresh-hard", "50"), ("wait-cap", "-5"), ("wait-cap", "2000"), ("long-running", "0"), ("long-running", "1441"), ("long-running", "abc"),
               ("branch-prefix", "fc"), ("branch-prefix", "my prefix/"), ("branch-prefix", "../x/"), ("base", "-main"), ("base", "ma..in"), ("base", "main/"),
               ("ship-command", "python ship.py | tee log"), ("ship-command", "python ship.py && echo done"), ("ship-command", "python 'open"), ("ship-command", ""),
               ("colour", "blue"), ("validate", "python -m pytest"))
        for value, want in (("6", 0), ("0", 0), ("-1", 2), ("1025", 2), ("4.5", 2)):
            code, data, out, _ = run("set", "low-memory", value, "--repo", repo)
            check("set low-memory %s: exit %d" % (value, want), code == want, out)
        run("unset", "low-memory", "--repo", repo)
        code, _, out, _ = run("get", "low-memory", "--repo", repo)
        check("get low-memory without a row: 4", code == 0 and out == "4", out)
        code, data, out, _ = run("set", "long-running", "30", "--repo", repo)
        check("set long-running 30 succeeds", code == 0 and data.get("value") == "30", out)
        code, data, out, err = run("get", "long-running", "--repo", repo)
        check("get long-running returns 30", code == 0 and out.strip() == "30", out)
        got = text()
        for key, value in bad:
            code, data, out, _ = run("set", key, value, "--repo", repo)
            check("set %s %r: exit 2, nothing written" % (key, value), code == 2 and text() == got, out)
        code, data, out, _ = run("set", "launch-mode", "acceptEdits", "--repo", repo)
        check("set launch-mode acceptEdits", code == 0 and "| launch-mode | acceptEdits |" in text(), out)
        code, data, out, _ = run("set", "branch-prefix", "team/fc-", "--repo", repo)
        check("set branch-prefix team/fc-", code == 0 and "| branch-prefix | team/fc- |" in text(), out)
        code, data, out, _ = run("set", "base", "release/2.0", "--repo", repo)
        check("set base release/2.0", code == 0 and "| base | release/2.0 |" in text(), out)
        run("set", "base", "main", "--repo", repo)
        run("set", "branch-prefix", "fc/", "--repo", repo)

        print("-- keep rows: what fc_clean.py never stops")
        import fc_clean  # type: ignore[import-not-found]

        entries, problem = fc_clean.keep_list(repo)
        check("no keep row: fc_clean.py says so and has no list", entries is None and "no `keep` row" in str(problem), str(problem))
        code, data, out, _ = run("add", "keep", "Port  5180", "--repo", repo)
        code2, data2, out2, _ = run("add", "keep", "C:/work/demo site", "--repo", repo)
        check("add keep twice: two rows, the port in its one spelling", code == 0 and code2 == 0 and data2["config"]["keep"] == ["port 5180", "C:/work/demo site"], out2)
        check("fc_clean.py reads them: a port as a number, a folder as text", fc_clean.keep_list(repo) == ([5180, "C:/work/demo site"], None), str(fc_clean.keep_list(repo)))
        code, data, out, _ = run("add", "keep", "port 5180", "--repo", repo)
        check("add the same keep row: changed false", code == 0 and data.get("changed") is False, out)
        home = os.path.expanduser("~/demo")
        for given, stored, read in (("localhost:5181", "port 5181", 5181), ("http://127.0.0.1:5182", "port 5182", 5182), ("http://LOCALHOST:5183/app?x=1", "port 5183", 5183), ("[::1]:5184", "port 5184", 5184), ("~/demo", home, home)):
            code, data, out, _ = run("add", "keep", given, "--repo", repo)
            check("add keep %s: stored as %s, and fc_clean.py reads it so" % (given, stored), code == 0 and stored in data["config"]["keep"] and read in fc_clean.keep_list(repo)[0], out)
            code, data, out, _ = run("remove", "keep", given, "--repo", repo)
            check("remove keep %s finds that row" % given, code == 0 and stored not in data["config"]["keep"], out)
        check("a kept ~/demo protects a program in that folder", fc_clean.keeps(fc_config_value("~/demo"), os.path.join(os.path.expanduser("~"), "demo", "server.js")))
        code, data, out, _ = run("add", "keep", "https://example.test:5180/x", "--repo", repo)
        check("an address of another machine stays a text", code == 0 and "https://example.test:5180/x" in data["config"]["keep"], out)
        run("remove", "keep", "https://example.test:5180/x", "--repo", repo)
        before = text()
        for bad in ("localhost:70000", "5180", "port", "port 70000", "port 5180, 5181", "ports 5180", "a | b", ""):
            code, _, out, _ = run("add", "keep", bad, "--repo", repo)
            check("add keep %r: exit 2, nothing written" % bad, code == 2 and text() == before, out)
        code, _, out, _ = run("set", "keep", "none", "--repo", repo)
        check("set keep is refused: use add and remove", code == 2 and text() == before, out)
        run("remove", "keep", "port 5180", "--repo", repo)
        code, data, out, _ = run("unset", "keep", "--repo", repo)
        check("remove one, unset the rest: no keep row", code == 0 and data["config"]["keep"] == [], out)
        run("add", "keep", "none", "--repo", repo)
        check("keep none: an empty list, and no problem", fc_clean.keep_list(repo) == ([], None), str(fc_clean.keep_list(repo)))
        run("unset", "keep", "--repo", repo)

        print("-- validate rows and ship-command")
        code, data, out, _ = run("add", "validate", "python -m pytest -q", "--repo", repo)
        code2, data2, out2, _ = run("add", "validate", "python tools/lint.py", "--repo", repo)
        check("add validate twice: two rows, in order", code == 0 and code2 == 0 and data2["config"]["validate"] == ["python -m pytest -q", "python tools/lint.py"], out2)
        code, data, out, _ = run("add", "validate", "python -m pytest -q", "--repo", repo)
        check("the same command again: not added twice", code == 0 and data.get("changed") is False and text().count("python -m pytest -q") == 1, out)
        code, data, out, _ = run("add", "validate", "pytest | tee out", "--repo", repo)
        check("a validate line that needs a shell: exit 2", code == 2, out)
        code, _, out, _ = run("get", "validate", "--repo", repo)
        check("get validate: one command per line", code == 0 and out.splitlines() == ["python -m pytest -q", "python tools/lint.py"], out)
        code, data, out, _ = run("set", "ship-command", '"C:/Program Files/tool/ship.exe" --fast', "--repo", repo)
        check("set ship-command with a quoted path", code == 0 and data["config"]["ship-command"] == '"C:/Program Files/tool/ship.exe" --fast', out)

        sys.path.insert(0, HERE)
        import fc_land  # type: ignore[import-not-found]
        import fc_validate  # type: ignore[import-not-found]
        cfg = fc_land.read_config(repo)
        lines, ship = fc_validate.read_commands(repo)
        check("fc_land.py reads what it wrote", cfg["base"] == "main" and cfg["mode"] == "local-only" and cfg["prefix"] == "fc/", str(cfg))
        check("fc_validate.py reads the validate rows and the ship command", lines == ["python -m pytest -q", "python tools/lint.py"] and ship == '"C:/Program Files/tool/ship.exe" --fast', str((lines, ship)))

        code, data, out, _ = run("remove", "validate", "python -m pytest -q", "--repo", repo)
        check("remove one validate row", code == 0 and data["config"]["validate"] == ["python tools/lint.py"], out)
        code, data, out, _ = run("remove", "validate", "python nothing.py", "--repo", repo)
        check("remove of a command that is not there: exit 2", code == 2, out)
        code, data, out, _ = run("unset", "ship-command", "--repo", repo)
        check("unset ship-command takes the row out", code == 0 and data.get("changed") is True and "ship-command" not in text(), out)
        code, data, out, _ = run("unset", "fresh-at", "--repo", repo)
        check("unset fresh-at: the row goes, the default stands, the reply says so", code == 0 and data["config"]["fresh-at"] == "60" and "default" in data.get("note", ""), out)
        check("after all that, the lines it never touched are still byte for byte there", text().startswith("# Config\r\n\r\nNotes the user keeps above the table.\r\n\r\n| Key | Value |\r\n|---|---|\r\n| mode | local-only |\r\n") and text().endswith("\r\n\r\n# Later\r\n\r\n| a | b |\r\n|---|---|\r\n| mode | not this one |\r\n"), text())

        print("-- a | that no other check refuses, and a write that fails")
        got = text()
        code, data, out, _ = run("add", "validate", 'python -c "print(1|2)"', "--repo", repo)
        check("a | inside a quoted word: exit 2, nothing written (it would end the table cell)", code == 2 and "|" in data.get("error", "") and text() == got, out)
        import fc_config  # type: ignore[import-not-found]

        real_replace = fc_config.os.replace

        def refuse_replace(*args):
            raise OSError("the disk is full")

        fc_config.os.replace = refuse_replace
        try:
            fc_config.set_key(repo, "yolo", "on" if "| yolo | off |" in got else "off")
            failed = None
        except fc_config.ConfigError as error:
            failed = error.code
        finally:
            fc_config.os.replace = real_replace
        check("the final rename fails: exit 4 and config.md is as it was, never half written", failed == 4 and text() == got, str(failed))
        for name in os.listdir(os.path.dirname(path)):
            if name.endswith(".tmp"):
                os.remove(os.path.join(os.path.dirname(path), name))

        print("-- shell operators inside a word, line breaks, quoted whitespace")
        got = text()
        for bad in ("make test>log;rm -rf x", "tools/v.bat x&echo INJECTED", "python a.py x^y", "python a.py %PATH%", "python a.py `id`", "python a.py $HOME",
                    "python a.py x<y", "python a.py a;b", "python a.py\nrm -rf x", "python a.py\rx"):
            code, data, out, _ = run("add", "validate", bad, "--repo", repo)
            check("validate %r: exit 2, nothing written" % bad, code == 2 and text() == got, out)
            code, data, out, _ = run("set", "ship-command", bad, "--repo", repo)
            check("ship-command %r: exit 2, nothing written" % bad, code == 2 and text() == got, out)
        code, data, out, _ = run("set", "mode", "local-only\ndirect-PR", "--repo", repo)
        check("a line break in any value: exit 2", code == 2 and text() == got, out)
        code, data, out, _ = run("add", "validate", "python -c 'print(\"a  b\")'", "--repo", repo)
        code2, _, out2, _ = run("get", "validate", "--repo", repo)
        check("whitespace inside quotes is kept as written", code == 0 and "python -c 'print(\"a  b\")'" in out2.splitlines(), out + out2)
        run("remove", "validate", "python -c 'print(\"a  b\")'", "--repo", repo)

        print("-- add and remove agree on one form: the command's words")
        got = text()
        code, data, out, _ = run("add", "validate", "pytest  -q", "--repo", repo)
        code2, data2, out2, _ = run("remove", "validate", "pytest  -q", "--repo", repo)
        check("a row add wrote with two spaces is removed by the same text", code == 0 and code2 == 0 and text() == got, out + out2)
        run("add", "validate", "pytest  -q", "--repo", repo)
        code, data, out, _ = run("add", "validate", "pytest -q", "--repo", repo)
        check("the same words with other spacing are already there: nothing added", code == 0 and data.get("changed") is False and text().count("pytest") == 1, out)
        code, data, out, _ = run("remove", "validate", "pytest -q", "--repo", repo)
        check("and remove takes the row out by its words", code == 0 and "pytest" not in text(), out)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            mode_end = got.index("\n", got.index("| mode | local-only |")) + 1
            fh.write(got[:mode_end] + "|  validate  |   make    test   |\n" + got[mode_end:])
        code, data, out, _ = run("remove", "validate", "make test", "--repo", repo)
        check("a hand-written row with odd spacing is removed too, nothing else changes", code == 0 and text() == got, repr([line for line in difflib.ndiff(got.splitlines(True), text().splitlines(True)) if line[:1] in "+-?"]))
        code, data, out, _ = run("add", "validate", "python -c 'print(\"a  b\")'", "--repo", repo)
        code, data, out, _ = run("remove", "validate", "python -c 'print(\"a b\")'", "--repo", repo)
        check("whitespace inside quotes still counts: another command is not removed (exit 2)", code == 2 and "a  b" in text(), out)
        run("remove", "validate", "python -c 'print(\"a  b\")'", "--repo", repo)

        print("-- a damaged row")
        saved = text()
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(saved.replace("| mode | local-only |", "| mode | local-only |\r\n| fresh-hard | abc |"))
        damaged = text()
        code, data, out, err = run("set", "fresh-at", "50", "--repo", repo)
        check("set fresh-at beside a damaged fresh-hard row: exit 4, the row named, no traceback, nothing written", code == 4 and "fresh-hard" in data.get("error", "") and "abc" in data.get("error", "") and "Traceback" not in err and text() == damaged, out + err)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(saved)

        print("-- a missing or damaged file")
        code, data, out, _ = run("set", "yolo", "on", "--repo", os.path.join(tmp, "nothing"))
        check("no config.md: exit 4, naming fc_init.py", code == 4 and "fc_init.py" in data.get("error", ""), out)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("| Key | Value |\n|---|---|\n| mode | local-only |\n")
        code, data, out, _ = run("set", "yolo", "on", "--repo", repo)
        check("no # Config heading: exit 4, naming it, nothing written", code == 4 and "# Config" in data.get("error", "") and "yolo" not in open(path).read(), out)
        with open(path, "wb") as fh:
            fh.write(b"\xff\xfe not text")
        code, data, out, err = run("list", "--repo", repo)
        check("a file that is not text: exit 4, no traceback", code == 4 and "Traceback" not in err, out + err)
        check("no temp file is left", [n for n in os.listdir(os.path.dirname(path)) if n.endswith(".tmp")] == [])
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
