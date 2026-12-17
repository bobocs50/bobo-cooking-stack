#!/usr/bin/env python3
"""test_fc_text.py - every line a writer does not change stays byte for byte. Run: python test_fc_text.py

An ugly file for each table writer: mixed CRLF and LF lines, a form feed, a
U+2028 and a lone carriage return inside lines, trailing blank lines, a missing
final newline. fc_config.py, fc_decisions.py, fc_crew.py and fc_init.py each
change one line or add one through their command line, and the file must be
the old bytes with exactly that change. Then fc_text.py itself, in process.
Made-up files in a temp folder and a temp CLAUDE_CONFIG_DIR; git for fc_init.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FAILED = []
OWN_TESTS = ("test_fc_text.py", "test_fc_config.py", "test_fc_decisions.py", "test_fc_crew.py", "test_fc_init.py", "test_fc_pointer.py",
             "test_fc_install.py", "test_fc_launch.py", "test_fc_launch_cap.py", "test_fc_one_crew.py")


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%r]" % (detail,)) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data.encode("utf-8"))


def get(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8")


def get_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


NOTE ="\fA note with a\u2028line separator and a lone \r carriage return"


def name_rule():
    """fc_text's one name rule and file stem, which every script uses."""
    import fc_text  # type: ignore[import-not-found]

    for good in ("/firstclaude crew orchestration", "dev terminal 2", "mate-1", "x" * 200, "Bäcker 3"):
        check("%r is a name" % good[:40], fc_text.is_name(good) and fc_text.check_name("  " + good + " ") == good)
    for bad in ("", "   ", "a|b", "mate\n", "mate\r", "a\u2028b", "a\tb", "x" * 201, "C:/Program Files/Git/firstclaude crew orchestration"):
        check("%r is not a name" % bad[:40], not fc_text.is_name(bad))
    try:
        fc_text.check_name("C:/Program Files/Git/firstclaude crew orchestration")
        said = ""
    except fc_text.BadName as error:
        said = str(error)
    check("Git Bash's path form of '/firstclaude ...' is refused with the MSYS_NO_PATHCONV=1 hint", "MSYS_NO_PATHCONV=1" in said, said)
    for plain in ("mate-1", "fc-docs", "a.b_c", "x" * 80):
        check("a plain name %r is its own file stem, so an old pointer is still found" % plain[:20], fc_text.name_stem(plain) == plain)
    stems = [fc_text.name_stem(n) for n in ("/firstclaude crew orchestration", "firstclaude crew orchestration", "firstclaude-crew-orchestration ", "../x", "x" * 81)]
    check("every stem is letters, digits, . _ - only, and no two names share one", all(fc_text.SAFE_STEM.fullmatch(s) for s in stems) and len(set(stems)) == len(stems), str(stems))
    check("a stem never names its folder or the one above", all(s not in ("", ".", "..") and not s.startswith("..") for s in stems), str(stems))
    check("first_mate_name reads a spaced name with or without its ref",
          fc_text.first_mate_name("First mate: /firstclaude crew orchestration [ab12]") == "/firstclaude crew orchestration"
          and fc_text.first_mate_name("First mate: mate-1") == "mate-1" and fc_text.first_mate_name("First mate:") is None)


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(tmp, "config"))

        def run(script, *args):
            done = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
            return done.returncode, done.stdout.decode("utf-8", "replace").strip() + done.stderr.decode("utf-8", "replace").strip()

        repo = os.path.join(tmp, "repo")
        state = os.path.join(repo, ".firstclaude")

        print("-- fc_config.py")
        config = ("# Config\r\n" + NOTE + "\n\r\n| Key | Value |\r\n|---|---|\n| yolo | off |\r\n| mode | local-only |\n"
                  "\n\n# Later\r\n\n\nthe last line has no newline")
        path = os.path.join(state, "config.md")
        put(path, config)
        code, out = run("fc_config.py", "set", "yolo", "on", "--repo", repo)
        check("set: only the yolo row changed, it keeps its CRLF", code == 0 and get(path) == config.replace("| yolo | off |\r\n", "| yolo | on |\r\n"), get(path))
        before = get(path)
        code, out = run("fc_config.py", "set", "fresh-at", "70", "--repo", repo)
        check("set of a new key: one line added after the table's last row, nothing else", code == 0 and get(path) == before.replace("| mode | local-only |\n", "| mode | local-only |\n| fresh-at | 70 |\n"), get(path))
        before = get(path)
        code, out = run("fc_config.py", "unset", "fresh-at", "--repo", repo)
        check("unset: that line goes, nothing else", code == 0 and get(path) == before.replace("| fresh-at | 70 |\n", ""), get(path))

        print("-- fc_decisions.py")
        decisions = ("# Decisions\r\n" + NOTE + "\n\n| Id | Asked | Task | Question | State | Answer | Closed |\r\n|---|---|---|---|---|---|---|\r\n"
                     "| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n\n\n\n## D1\r\nOptions: a\u2028b")
        path = os.path.join(state, "decisions.md")
        put(path, decisions)
        code, out = run("fc_decisions.py", "add", "--repo", repo, "--question", "New one?", "--time", "2026-12-08 11:00")
        check("add: one row after D1 with the file's usual ending (LF here), every other byte kept", code == 0 and get(path) == decisions.replace("| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n", "| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n| D2 | 2026-12-08 11:00 | - | New one? | open |  |  |\n"), get(path))
        before = get(path)
        code, out = run("fc_decisions.py", "state", "--repo", repo, "--id", "D1", "--to", "moot", "--answer", "gone", "--time", "2026-12-08 12:00")
        check("state: the D1 row changes in place and keeps its LF", code == 0 and get(path) == before.replace("| D1 | 2026-12-08 10:00 | - | Old one? | open |  |  |\n", "| D1 | 2026-12-08 10:00 | - | Old one? | moot | gone | 2026-12-08 12:00 |\n"), get(path))

        print("-- fc_crew.py")
        crew = ("# Crew\r\n\r\nFirst mate: mate\n" + NOTE + "\r\n\r\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\r\n|---|---|---|---|---|---|\n"
                "| a |  |  | user |  |  |\r\n\r\nLaunch up to 2\n\n# Tasks\r\n\r\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\r\n\n\n\n")
        path = os.path.join(state, "crew.md")
        put(path, crew)
        code, out = run("fc_crew.py", "add", "--name", "b", "--repo", repo)
        row_b = next((line for line in get(path).split("\n") if line.startswith("| b |")), "") + "\n"
        check("add: one row after a (CRLF, the file's usual ending), the three trailing blank lines and every ending kept", code == 0 and row_b.endswith("\r\n") and get(path) == crew.replace("| a |  |  | user |  |  |\r\n", "| a |  |  | user |  |  |\r\n" + row_b), get(path))
        before = get(path)
        code, out = run("fc_crew.py", "set-cap", "3", "--repo", repo)
        check("set-cap: only the Launch line, which keeps its LF", code == 0 and get(path) == before.replace("Launch up to 2\n", "Launch up to 3\n"), get(path))
        before = get(path)
        code, out = run("fc_crew.py", "remove", "--name", "b", "--repo", repo)
        check("remove: only b's row goes", code == 0 and get(path) == before.replace(row_b, ""), get(path))

        print("-- fc_init.py --first-mate")
        if shutil.which("git"):
            subprocess.run(["git", "init", "-q", repo], check=True)
            before = get(path)
            code, out = run("fc_init.py", "--repo", repo, "--first-mate", "mate-2")
            check("only the First mate: line changes, it keeps its LF", code == 0 and get(path) == before.replace("First mate: mate\n", "First mate: mate-2\n"), out + get(path))
        else:
            check("git is on PATH for the fc_init.py case", False)

        print("-- a UTF-8 byte order mark is read as none and kept")
        BOM = "\ufeff"
        table = "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n| alice |  |  | user |  |  |\n"
        global_crew = os.path.join(tmp, "config", "firstclaude", "crew.md")
        put(global_crew, BOM + "# Crew\n\n" + table + "\nLaunch up to 2\n")
        code, out = run("fc_crew.py", "add", "--name", "bob")
        got = get(global_crew)
        check("fc_crew.py add on a global crew file with a BOM: one Crew table, alice kept, the BOM kept", code == 0 and got.startswith(BOM + "# Crew\n") and got.count("| Crewmate |") == 1 and "| alice |" in got and "| bob |" in got, got)
        bom_repo = os.path.join(tmp, "bomrepo")
        put(os.path.join(bom_repo, ".firstclaude", "crew.md"), BOM + "# Crew\n\nFirst mate: mate\n\n" + table + "\nLaunch up to 1\n")
        code, out = run("fc_crew.py", "list", "--repo", bom_repo)
        check("fc_crew.py list --repo on a crew.md with a BOM finds its Crew table", code == 0 and '"launch_up_to": 1' in out and "alice" in out, out)
        import fc_fill  # type: ignore[import-not-found]

        check("fc_fill.py reads the cap and the crew of a file with a BOM", fc_fill.launch_cap(global_crew) == 2 and "alice" in fc_fill.crew_names_in(global_crew), str((fc_fill.launch_cap(global_crew), fc_fill.crew_names_in(global_crew))))
        put(os.path.join(bom_repo, ".firstclaude", "config.md"), BOM + "# Config\n\n| Key | Value |\n|---|---|\n| mode | local-only |\n")
        code, out = run("fc_config.py", "get", "mode", "--repo", bom_repo)
        check("fc_config.py get on a config.md with a BOM", code == 0 and out == "local-only", out)
        code, out = run("fc_config.py", "set", "yolo", "on", "--repo", bom_repo)
        check("fc_config.py set keeps the BOM and changes nothing else", code == 0 and get(os.path.join(bom_repo, ".firstclaude", "config.md")) == BOM + "# Config\n\n| Key | Value |\n|---|---|\n| mode | local-only |\n| yolo | on |\n", get(os.path.join(bom_repo, ".firstclaude", "config.md")))
        import fc_pointer  # type: ignore[import-not-found]

        check("fc_pointer.py reads the First mate: line of a crew.md with a BOM", fc_pointer.first_mate_of(bom_repo) == "mate", str(fc_pointer.first_mate_of(bom_repo)))

        print("-- a UTF-16 or Latin-1 file is refused with exit 4 and left as it is")
        enc_repo = os.path.join(tmp, "encrepo")
        enc_state = os.path.join(enc_repo, ".firstclaude")
        os.makedirs(enc_state)
        if shutil.which("git"):
            subprocess.run(["git", "init", "-q", enc_repo], check=True)
        texts = {"crew.md": "# Crew\n\nFirst mate: mate\n\n" + table + "\nLaunch up to 1\n",
                 "config.md": "# Config\n\n| Key | Value |\n|---|---|\n| mode | local-only |\n",
                 "decisions.md": "# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"}
        commands = {"crew.md": [("fc_crew.py", "add", "--name", "bob", "--repo", enc_repo), ("fc_crew.py", "set-cap", "3", "--repo", enc_repo), ("fc_init.py", "--repo", enc_repo, "--first-mate", "mate-2")],
                    "config.md": [("fc_config.py", "set", "yolo", "on", "--repo", enc_repo), ("fc_config.py", "get", "mode", "--repo", enc_repo)],
                    "decisions.md": [("fc_decisions.py", "add", "--repo", enc_repo, "--question", "Ship it?")]}
        for name in ("crew.md", "config.md", "decisions.md"):
            for encoding, label in (("utf-16", "UTF-16 with its mark"), ("utf-16-le", "UTF-16 without a mark"), ("latin-1", "Latin-1")):
                raw = ((texts[name] + "\nA café note.\n") if encoding == "latin-1" else texts[name]).encode(encoding)
                path = os.path.join(enc_state, name)
                with open(path, "wb") as fh:
                    fh.write(raw)
                for command in commands[name]:
                    code, out = run(*command)
                    check("%s %s on a %s %s: exit 4, the reason named, the file unchanged, no traceback" % (command[0], command[1], label, name),
                          code == 4 and ("UTF-8" in out) and get_bytes(path) == raw and "Traceback" not in out, out[-200:])
        global_crew_16 = os.path.join(tmp, "config", "firstclaude", "crew.md")
        raw = ("# Crew\n\n" + table).encode("utf-16-le")
        with open(global_crew_16, "wb") as fh:
            fh.write(raw)
        code, out = run("fc_crew.py", "add", "--name", "carol")
        check("fc_crew.py add on a global crew.md in UTF-16 without a mark: exit 4, no second table written into it", code == 4 and get_bytes(global_crew_16) == raw, out[-200:])

        print("-- a name, slug, id or time ending in a line break is refused (fullmatch)")
        names_repo = os.path.join(tmp, "namesrepo")
        names_state = os.path.join(names_repo, ".firstclaude")
        for name in ("crew.md", "config.md", "decisions.md"):
            put(os.path.join(names_state, name), texts[name])
        put(os.path.join(names_state, "briefs", "s.md"), "# s\n")
        if shutil.which("git"):
            subprocess.run(["git", "init", "-q", names_repo], check=True)
        snapshot = dict((name, get_bytes(os.path.join(names_state, name))) for name in ("crew.md", "config.md", "decisions.md"))
        for command in (("fc_crew.py", "add", "--name", "bob\n", "--repo", names_repo), ("fc_crew.py", "remove", "--name", "alice\n", "--repo", names_repo),
                        ("fc_decisions.py", "add", "--repo", names_repo, "--question", "Ship it?", "--time", "2026-12-08 10:00\n"),
                        ("fc_decisions.py", "list", "--repo", names_repo, "--time", "2026-12-08 10:00\n"),
                        ("fc_init.py", "--repo", names_repo, "--first-mate", "mate\n"), ("fc_init.py", "--repo", names_repo, "--first-mate", "mate", "--first-mate-ref", "ab12\n"),
                        ("fc_config.py", "set", "base", "main\n", "--repo", names_repo),
                        ("fc_pointer.py", "set", "--name", "pat\n", "--repo", names_repo, "--slug", "s"), ("fc_pointer.py", "set", "--name", "pat", "--repo", names_repo, "--slug", "s\n"),
                        ("fc_pointer.py", "clear", "--name", "pat\n"), ("fc_pointer.py", "show", "--name", "pat\n")):
            code, out = run(*command)
            shown = " ".join(part.replace("\n", "\\n") for part in command[:6])
            check("%s: exit 2, nothing written" % shown, code == 2 and all(get_bytes(os.path.join(names_state, name)) == snapshot[name] for name in snapshot)
                  and not os.path.exists(os.path.join(tmp, "config", "firstclaude", "crew", "pat.json")), out[-200:])
        put(os.path.join(names_state, "decisions.md"), texts["decisions.md"].rstrip("\n") + "\n| D1 | 2026-12-08 10:00 | - | Old? | open |  |  |\n")
        before = get_bytes(os.path.join(names_state, "decisions.md"))
        code, out = run("fc_decisions.py", "state", "--repo", names_repo, "--id", "D1\n", "--to", "moot", "--answer", "x")
        check("fc_decisions.py state --id 'D1\\n': exit 2, nothing written", code == 2 and get_bytes(os.path.join(names_state, "decisions.md")) == before, out[-200:])
        print("-- numbers are ASCII digits only")
        superscript, arabic = "²", "٦٠"
        snapshot = dict((name, get_bytes(os.path.join(names_state, name))) for name in ("crew.md", "config.md", "decisions.md"))
        for command in (("fc_config.py", "set", "fresh-at", superscript, "--repo", names_repo), ("fc_config.py", "set", "fresh-at", arabic, "--repo", names_repo),
                        ("fc_config.py", "set", "wait-cap", arabic, "--repo", names_repo),
                        ("fc_crew.py", "set-cap", "٣", "--repo", names_repo), ("fc_crew.py", "add", "--name", "bob", "--tasks-done", "٣", "--repo", names_repo),
                        ("fc_decisions.py", "add", "--repo", names_repo, "--question", "Digits?", "--time", "٢٠٢٦-12-08 11:00"),
                        ("fc_init.py", "--repo", names_repo, "--first-mate", "mate", "--fresh-at", superscript),
                        ("fc_init.py", "--repo", names_repo, "--first-mate", "mate", "--crew", "local", "--launch-up-to", "٣")):
            code, out = run(*command)
            check("%s %s %s: exit 2, nothing written, no traceback" % (command[0], command[1], " ".join(a for a in command[2:] if not a.startswith(tmp))), code == 2 and "Traceback" not in out
                  and all(get_bytes(os.path.join(names_state, name)) == snapshot[name] for name in snapshot), out[-200:])
        import fc_text as text_module  # type: ignore[import-not-found]

        check("fc_text.number: ASCII digits, an optional minus", text_module.number("60") == 60 and text_module.number("-1") == -1 and text_module.number("007") == 7)
        check("fc_text.number refuses other digits, signs, spaces and line breaks", all(text_module.number(bad) is None for bad in (superscript, arabic, "+3", " 3", "3\n", "", "3.0", None)))
        launch_odd = os.path.join(tmp, "launchodd")
        put(os.path.join(launch_odd, ".firstclaude", "crew.md"), "# Crew\n\n" + table + "\nLaunch up to ٣\n")
        code, out = run("fc_crew.py", "list", "--repo", launch_odd)
        check("a hand-written Launch line in other digits is no cap line (0, the side that refuses)", code == 0 and '"launch_up_to": 0' in out, out)
        import fc_install  # type: ignore[import-not-found]

        for call, label in ((lambda: fc_install.split_keep("firstclaude\n/SKILL.md"), "--keep 'firstclaude\\n/SKILL.md'"),
                            (lambda: fc_install.install(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), target=os.path.join(tmp, "skills-out"), skills=["firstboat\n"]), "--skill 'firstclaude\\n'")):
            try:
                call()
                code = 0
            except fc_install.InstallError as error:
                code = error.code
            check("fc_install.py %s: exit 2, nothing installed" % label, code == 2 and not os.path.exists(os.path.join(tmp, "skills-out")), str(code))

        print("-- fc_text.py in process")
        import fc_text  # type: ignore[import-not-found]

        for text in ("", "a", "a\n", "a\r\n", "a\n\n\n", "a\r\nb\nc", "\n", "\r\n\r\n", "x\ry\n", "a\u2028b\fc\n"):
            doc = fc_text.parse(text)
            check("parse then render unchanged is the same text: %r" % text, doc.render(doc.lines) == text, doc.render(doc.lines))
        doc = fc_text.parse("a\r\nb\r\nc")
        check("a line added at the end of a file without a final newline: the old last line gets the file's ending, the new one none", doc.render(["a", "b", "c", "d"]) == "a\r\nb\r\nc\r\nd", doc.render(["a", "b", "c", "d"]))
        check("an empty file gets LF lines", fc_text.parse("").render(["x", "y"]) == "x\ny\n", fc_text.parse("").render(["x", "y"]))
        print("-- a git in /usr/bin makes no folder of every name that starts with /")
        real_which, real_homes = shutil.which, list(fc_text._HOMES)
        try:
            for git in ("/usr/bin/git", "C:/Tools/Git/cmd/git.exe"):
                shutil.which = lambda name, git=git: git
                del fc_text._HOMES[:]
                check("git at %s: no empty folder is taken for its home" % git, "" not in fc_text.git_homes() and fc_text.is_name("/crew two"), str(fc_text.git_homes()))
            check("a name Git Bash turned into a path is still refused", not fc_text.is_name("C:/Program Files/Git/crew two"))
        finally:
            shutil.which = real_which
            fc_text._HOMES[:] = real_homes
        print("-- the lock, where Windows says access denied while the last one is being deleted")
        real_open, real_name, tries = os.open, os.name, []

        def denied_twice(*args, **kwargs):
            tries.append(1)
            if len(tries) < 3:
                raise PermissionError(13, "access denied")
            return real_open(*args, **kwargs)

        for name, wanted in (("nt", "taken"), ("posix", "refused")):
            del tries[:]
            os.open, os.name = denied_twice, name
            try:
                with fc_text.locked(os.path.join(tmp, "shared.md")):
                    got = "taken"
            except PermissionError:
                got = "refused"
            finally:
                os.open, os.name = real_open, real_name
            check("on %s the lock is %s" % (name, wanted), got == wanted, got)
        print("-- decode and whole")
        check("decode: UTF-8 bytes give their text", fc_text.decode("# Crew\r\nné\n".encode("utf-8")) == "# Crew\r\nné\n")
        check("decode: a UTF-8 BOM is taken as none", fc_text.decode(b"\xef\xbb\xbf# Crew\n") == "# Crew\n")
        check("decode: empty bytes are an empty text", fc_text.decode(b"") == "")
        for raw, label, word in (("# Crew\n".encode("utf-16"), "UTF-16 with its byte order mark", "UTF-16"), ("# Crew\n".encode("utf-16-be"), "UTF-16 without a byte order mark", "NUL"),
                                 ("# Crew\n".encode("utf-32"), "UTF-32", "UTF-16"), ("# Crew café\n".encode("latin-1"), "Latin-1", "not UTF-8")):
            try:
                fc_text.decode(raw, "crew.md")
                refused = None
            except fc_text.NotUtf8 as error:
                refused = str(error)
            check("decode refuses %s, naming the file and the reason; a ValueError" % label, refused is not None and "crew.md" in refused and word in refused and issubclass(fc_text.NotUtf8, ValueError), str(refused))
        latin = os.path.join(tmp, "latin.md")
        with open(latin, "wb") as fh:
            fh.write("# Config café\n".encode("latin-1"))
        try:
            fc_text.read(latin)
            refused = False
        except fc_text.NotUtf8:
            refused = True
        check("read refuses a Latin-1 file with NotUtf8", refused)
        import re

        slug = re.compile(r"[a-z]+")
        check("whole: a value that fits", fc_text.whole(slug, "abc") is not None and fc_text.whole(r"^[a-z]+$", "abc") is not None)
        for bad in ("abc\n", "abc\r\n", "\nabc", "ab c", "", None, 5):
            check("whole refuses %r, even with a pattern ending in $" % (bad,), fc_text.whole(slug, bad) is None and fc_text.whole(r"^[a-z]+$", bad) is None)
        print(json.dumps({"checked": "round trips"}))

        print("-- a test that stops on an exception still says why on stdout")
        boom = "import runpy, sys, tempfile\n" \
               "class Broken(object):\n" \
               "    def __init__(self, *a, **k): raise OSError('planted: the temp folder cannot be made')\n" \
               "tempfile.TemporaryDirectory = Broken\n" \
               "sys.argv = [sys.argv[1]]\n" \
               "runpy.run_path(sys.argv[0], run_name='__main__')\n"
        for name in OWN_TESTS:
            done = subprocess.run([sys.executable, "-c", boom, os.path.join(HERE, name)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=tmp)
            out = done.stdout.decode("utf-8", "replace")
            check("%s with an uncaught exception: exit 1 and a FAIL line on stdout naming it" % name, done.returncode == 1 and any(line.startswith("FAIL") and "planted" in line for line in out.splitlines()), "exit %d %s" % (done.returncode, out[-200:]))
    name_rule()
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
