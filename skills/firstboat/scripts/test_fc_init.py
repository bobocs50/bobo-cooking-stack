#!/usr/bin/env python3
"""test_fc_init.py - a fresh repo is set up for a crew in one call. Run: python test_fc_init.py

Made-up git repos under a temp folder and a temp CLAUDE_CONFIG_DIR; fc_init.py
runs as its own process. Then the other scripts (fc_task.py, fc_crew.py,
fc_config.py, fc_land.py, fc_digest.py, fc_fill.py) work on what it wrote,
with no file written by hand. Needs git; no Claude session; the real ~/.claude
is never read or written.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
INIT = os.path.join(HERE, "fc_init.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def g(cwd, *args):
    out = subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if out.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), out.stderr.decode("utf-8", "replace")))
    return out.stdout.decode("utf-8", "replace").strip()


def new_repo(path, branch="main"):
    os.makedirs(path)
    g(path, "init", "-q", "-b", branch)
    g(path, "config", "core.autocrlf", "false")
    with open(os.path.join(path, "a.txt"), "w") as fh:
        fh.write("a\n")
    g(path, "add", "a.txt")
    g(path, "commit", "-q", "-m", "first")
    return path


def tree(folder):
    found = {}
    for base, _, names in os.walk(folder):
        for name in names:
            with open(os.path.join(base, name), "rb") as fh:
                found[os.path.relpath(os.path.join(base, name), folder).replace(os.sep, "/")] = fh.read()
    return found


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


def spaced_names():
    """A firstboat session named as ListAgents shows it, spaces and a leading slash, is written as is; | and a line break are not."""
    name = "/firstclaude crew orchestration"
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(tmp, "config"))

        def init(repo, *args):
            proc = subprocess.run([sys.executable, INIT, "--repo", repo, "--base", "main", "--crew", "local"] + list(args),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            return proc.returncode, proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace")

        repo = new_repo(os.path.join(tmp, "spaced"))
        code, out = init(repo, "--first-mate", name, "--first-mate-ref", "ab12")
        crew = os.path.join(repo, ".firstclaude", "crew.md")
        text = open(crew, encoding="utf-8").read() if os.path.isfile(crew) else ""
        check("--first-mate '%s': exit 0 and the line 'First mate: %s [ab12]'" % (name, name), code == 0 and ("First mate: %s [ab12]\n" % name) in text, out)
        code, out = init(repo, "--first-mate", "two words")
        text = open(crew, encoding="utf-8").read() if os.path.isfile(crew) else ""
        check("--first-mate 'two words' on that repo rewrites only the First mate: line", code == 0 and "First mate: two words\n" in text and name not in text, out)
        row = "| other | scout | api | - | - | sent | 2026-12-08 09:59 | |"
        code, out, text = overlapped(crew, [INIT, "--repo", repo, "--first-mate", "third mate"], env, lambda seen: seen.replace("\n# Backlog", row + "\n\n# Backlog"))
        check("--first-mate beside another writer: the new line and the other's row are both there", code == 0 and "First mate: third mate\n" in text and row in text, out + text)
        for bad, label, word in (("a|b", "a |", "|"), ("mate\n", "a line break", "line break"),
                                 ("C:/Program Files/Git" + name, "the path Git Bash makes of a leading /", "MSYS_NO_PATHCONV=1")):
            fresh = new_repo(os.path.join(tmp, "bad%d" % len(word)))
            code, out = init(fresh, "--first-mate", bad)
            check("--first-mate with %s: exit 2, the error names %s, no .firstclaude/ made" % (label, word),
                  code == 2 and word in out and not os.path.exists(os.path.join(fresh, ".firstclaude")), out)


def main():
    if not shutil.which("git"):
        print("FAIL  git is not on PATH; this test needs it")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
        env["HOME"] = env["USERPROFILE"] = os.path.join(tmp, "empty home")
        env.pop("HOMEDRIVE", None)
        env.pop("HOMEPATH", None)

        def run(script, *args, stdin=None, cwd=None):
            proc = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args), input=(stdin or "").encode("utf-8"),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd or tmp)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out, proc.stderr.decode("utf-8", "replace").strip()

        print("-- a fresh repo without a remote, a firstboat session of this repo alone")
        repo = new_repo(os.path.join(tmp, "tally"))
        code, data, out, err = run("fc_init.py", "--repo", repo, "--first-mate", "mate", "--first-mate-ref", "aa11", "--validate", "python -m pytest -q", "--validate", "python lint.py")
        print(out)
        state = os.path.join(repo, ".firstclaude")
        check("one call: exit 0, every file and folder created, changed true", code == 0 and err == "" and data.get("changed") is True and data.get("files") == {"crew.md": "created", "config.md": "created", "decisions.md": "created", "briefs/": "created", "reports/": "created"}, out)
        check("no registry and no global crew: a crew of its own (local)", data.get("crew") == "local", out)
        with open(os.path.join(state, "crew.md"), encoding="utf-8") as fh:
            crew = fh.read()
        print(crew)
        check("crew.md is the step 1.7 shape: First mate: line, Crew table, Launch up to 0, Tasks, Backlog, History", crew == "\n".join([
            "# Crew", "", "First mate: mate [aa11]", "", "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|", "", "Launch up to 0", "",
            "# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|", "",
            "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "", "# History"]) + "\n", crew)
        with open(os.path.join(state, "config.md"), encoding="utf-8") as fh:
            cfg = fh.read()
        print(cfg)
        check("config.md: every key of landing.md step 2 with its default, mode local-only (no remote), base the current branch, the validate rows",
              cfg == "\n".join(["# Config", "", "| Key | Value |", "|---|---|", "| mode | local-only |", "| yolo | off |", "| branch-prefix | fc/ |", "| base | main |",
                                "| merge-method | squash |", "| launch-mode | default |", "| fresh-at | 60 |", "| fresh-hard | 85 |", "| wait-cap | 60 |",
                                "| validate | python -m pytest -q |", "| validate | python lint.py |"]) + "\n", cfg)
        with open(os.path.join(state, "decisions.md"), encoding="utf-8") as fh:
            check("decisions.md: the empty table of ahoy.md step 5", fh.read() == "# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n")
        check(".firstclaude/ is hidden through info/exclude: git status shows nothing", data.get("exclude") == "added" and g(repo, "status", "--porcelain") == "" and ".firstclaude/" in open(os.path.join(repo, ".git", "info", "exclude")).read().splitlines(), g(repo, "status", "--porcelain"))
        check(".gitignore was not made", not os.path.exists(os.path.join(repo, ".gitignore")))

        print("-- the other scripts work on it, nothing written by hand")
        code, data, out, _ = run("fc_crew.py", "add", "--name", "one", "--repo", repo)
        check("fc_crew.py add --repo", code == 0 and data.get("added") is True, out)
        code, data, out, _ = run("fc_task.py", "add", "--repo", repo, "--slug", "flag", "--kind", "ship", "--crewmate", "one", "--worktree", "../tally-fc-flag", "--branch", "fc/flag")
        check("fc_task.py add", code == 0, out)
        code, data, out, _ = run("fc_config.py", "set", "yolo", "on", "--repo", repo)
        check("fc_config.py set", code == 0 and data["config"]["yolo"] == "on", out)
        sys.path.insert(0, HERE)
        import fc_land  # type: ignore[import-not-found]
        check("fc_land.py reads the config and the task", fc_land.load_task(repo, "flag")["config"] == {"base": "main", "mode": "local-only", "prefix": "fc/"})
        code, _, out, _ = run("fc_fill.py", "--repo", repo)
        check("fc_fill.py --repo lists the crew", code == 0 and "| one |" in out, out)
        os.makedirs(os.path.join(config, "sessions"))
        with open(os.path.join(config, "sessions", "1.json"), "w") as fh:
            json.dump({"sessionId": "s-mate", "name": "mate"}, fh)
        code, _, out, _ = run("fc_digest.py", stdin=json.dumps({"session_id": "s-mate", "hook_event_name": "SessionStart", "source": "startup", "cwd": repo}), cwd=repo)
        check("fc_digest.py gives firstboat its digest", code == 0 and out.startswith("firstclaude digest: you are firstboat mate") and "- flag (ship, one): sent" in out, out[:300])

        print("-- run again: nothing changes")
        before = tree(state)
        exclude_before = open(os.path.join(repo, ".git", "info", "exclude"), "rb").read()
        code, data, out, _ = run("fc_init.py", "--repo", repo, "--first-mate", "mate", "--first-mate-ref", "aa11", "--mode", "direct-PR")
        check("a second run: exit 0, changed false, says so, every file kept", code == 0 and data.get("changed") is False and data.get("note") == "already set up; nothing changed" and set(data["files"].values()) == {"kept"}, out)
        check("the config option is not applied and the reply names it and fc_config.py", data.get("not_applied") == ["mode"] and "fc_config.py" in data.get("note_config", ""), out)
        check("no file changed, info/exclude not added to twice", tree(state) == before and open(os.path.join(repo, ".git", "info", "exclude"), "rb").read() == exclude_before)

        print("-- a new firstboat session (SKILL.md step 8)")
        crew_path = os.path.join(state, "crew.md")
        with open(crew_path, "rb") as fh:
            raw = fh.read()
        with open(crew_path, "wb") as fh:
            fh.write(raw.replace(b"\n", b"\r\n"))
        code, data, out, _ = run("fc_init.py", "--repo", repo, "--first-mate", "mate-2")
        with open(crew_path, "rb") as fh:
            after = fh.read()
        check("--first-mate on a set-up repo rewrites only that line", code == 0 and data["files"]["crew.md"] == "first mate updated" and data.get("changed") is True and after == raw.replace(b"\n", b"\r\n").replace(b"First mate: mate [aa11]", b"First mate: mate-2"), str(after[:120]))
        check("and the rest of .firstclaude/ is as it was", {k: v for k, v in tree(state).items() if k != "crew.md"} == {k: v for k, v in before.items() if k != "crew.md"})
        code, data, out, _ = run("fc_init.py", "--repo", repo)
        check("without --first-mate on a set-up repo: nothing changes", code == 0 and data.get("changed") is False, out)
        saved = open(crew_path, "rb").read()
        history = "# History\n\n## t1\n- 2026-12-01 10:00 handed over\nFirst mate: old handed over\n"
        with open(crew_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# Crew\n\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n\nLaunch up to 0\n\n" + history)
        code, data, out, _ = run("fc_init.py", "--repo", repo, "--first-mate", "newfm")
        got = open(crew_path, encoding="utf-8").read()
        check("a First mate: look-alike under History is left alone; the line goes under # Crew", code == 0 and got.endswith(history) and got.startswith("# Crew\n\nFirst mate: newfm\n\n| Crewmate |"), got)
        with open(crew_path, "wb") as fh:
            fh.write(saved)

        print("-- a repo with a remote, one in the registry, one that ignores .firstclaude/ already")
        shop = new_repo(os.path.join(tmp, "shop"), branch="trunk")
        g(shop, "remote", "add", "origin", "https://example.invalid/shop.git")
        code, data, out, _ = run("fc_init.py", "--repo", shop, "--first-mate", "mate")
        check("a remote and no --mode: exit 2, it says to ask the user, nothing written", code == 2 and "landing.md step 2" in data.get("error", "") and not os.path.exists(os.path.join(shop, ".firstclaude")), out)
        run("fc_projects.py", "add", "--path", shop, "--name", "shop")
        with open(os.path.join(shop, ".gitignore"), "w") as fh:
            fh.write(".firstclaude/\n")
        g(shop, "add", ".gitignore")
        g(shop, "commit", "-q", "-m", "ignore")
        exclude_path = os.path.join(shop, ".git", "info", "exclude")
        exclude_before = open(exclude_path, "rb").read() if os.path.exists(exclude_path) else None
        code, data, out, _ = run("fc_init.py", "--repo", shop, "--first-mate", "mate", "--mode", "direct-PR", "--merge-method", "rebase", "--fresh-at", "50")
        check("with --mode: exit 0; a registered repo gets the one crew (global): no Crew table", code == 0 and data.get("crew") == "global" and "| Crewmate | Ref |" not in open(os.path.join(shop, ".firstclaude", "crew.md")).read() and "Launch up to" not in open(os.path.join(shop, ".firstclaude", "crew.md")).read(), out)
        cfg = open(os.path.join(shop, ".firstclaude", "config.md")).read()
        check("the options and the current branch are in config.md", "| mode | direct-PR |" in cfg and "| merge-method | rebase |" in cfg and "| fresh-at | 50 |" in cfg and "| base | trunk |" in cfg, cfg)
        check("git already ignores .firstclaude/: info/exclude untouched", data.get("exclude") == "already ignored" and (open(exclude_path, "rb").read() if os.path.exists(exclude_path) else None) == exclude_before, out)
        code, data, out, _ = run("fc_crew.py", "add", "--name", "two", "--repo", shop)
        check("fc_crew.py --repo on it refuses: the crew is the one across all projects", code == 2 and "leave out --repo" in data.get("error", ""), out)

        other = new_repo(os.path.join(tmp, "other"))
        code, data, out, _ = run("fc_init.py", "--repo", other, "--first-mate", "mate")
        check("with a global crew file present, an unregistered repo is global too, with a note to register it", code == 0 and data.get("crew") == "global" and "fc_projects.py add" in data.get("note_crew", "") if os.path.isfile(os.path.join(config, "firstclaude", "crew.md")) else data.get("crew") == "local", out)
        code, data, out, _ = run("fc_init.py", "--repo", new_repo(os.path.join(tmp, "forced")), "--first-mate", "mate", "--crew", "local", "--launch-up-to", "2")
        check("--crew local --launch-up-to 2 writes the Crew table and that cap", code == 0 and "Launch up to 2" in open(os.path.join(tmp, "forced", ".firstclaude", "crew.md")).read() and "| Crewmate |" in open(os.path.join(tmp, "forced", ".firstclaude", "crew.md")).read(), out)

        print("-- refusals: nothing written")
        plain = os.path.join(tmp, "plain")
        os.makedirs(plain)
        sub = os.path.join(repo, "sub")
        os.makedirs(sub)
        g(repo, "worktree", "add", "-q", "-b", "fc/w", os.path.join(tmp, "tally-fc-w"))
        fresh = new_repo(os.path.join(tmp, "fresh"))
        g(fresh, "checkout", "-q", "--detach")
        cases = ((("--repo", plain, "--first-mate", "mate"), "a folder that is no git checkout", plain),
                 (("--repo", sub, "--first-mate", "mate"), "a folder below the root", sub),
                 (("--repo", os.path.join(tmp, "tally-fc-w"), "--first-mate", "mate"), "a linked worktree", os.path.join(tmp, "tally-fc-w")),
                 (("--repo", fresh, "--first-mate", "mate"), "a detached HEAD without --base", fresh),
                 (("--repo", fresh, "--first-mate", "mate", "--base", "main", "--yolo", "yes"), "a value fc_config.py refuses", fresh),
                 (("--repo", fresh, "--first-mate", "mate", "--base", "main", "--fresh-at", "90"), "fresh-at above fresh-hard", fresh),
                 (("--repo", fresh, "--first-mate", "mate", "--base", "main", "--validate", "pytest | tee x"), "a validate line that needs a shell", fresh),
                 (("--repo", fresh, "--first-mate", "a|x", "--base", "main"), "a bad firstboat name", fresh),
                 (("--repo", fresh, "--base", "main"), "no --first-mate on a repo without crew.md", fresh),
                 (("--repo", fresh, "--first-mate", "mate", "--base", "main", "--crew", "global", "--launch-up-to", "3"), "--launch-up-to with --crew global", fresh),
                 (("--repo", fresh, "--first-mate", "mate", "--base", "main", "--crew", "global", "--launch-up-to", "0"), "--launch-up-to 0 with --crew global", fresh))
        for args, label, where in cases:
            code, data, out, err = run("fc_init.py", *args)
            check("%s: exit 2, no .firstclaude/ made, no traceback" % label, code == 2 and not os.path.exists(os.path.join(where, ".firstclaude")) and "Traceback" not in err, "exit %d %s %s" % (code, out[:160], err[-160:]))
            if "--launch-up-to" in args:
                check("  and the line names fc_crew.py set-cap as the way to set the one crew's cap", "fc_crew.py set-cap" in data.get("error", ""), out)
        code, data, out, _ = run("fc_init.py", "--repo", fresh, "--first-mate", "mate", "--base", "main")
        check("the detached HEAD with --base: exit 0", code == 0 and "| base | main |" in open(os.path.join(fresh, ".firstclaude", "config.md")).read(), out)
        check("nothing was written into the home folder the test pointed away from", not os.path.exists(os.path.join(tmp, "empty home")))

        print("-- a write that fails leaves no cut file (in process)")
        sys.path.insert(0, HERE)
        import fc_init  # type: ignore[import-not-found]

        target = os.path.join(tmp, "atomic", "config.md")
        os.makedirs(os.path.dirname(target))
        real_open = open

        class CutWrite(object):
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()
                return False

            def write(self, text):
                self.handle.write(text[: len(text) // 2])
                raise OSError(28, "No space left on device")

        def cut_open(path, *args, **kwargs):
            return CutWrite(real_open(path, *args, **kwargs))

        fc_init.open = cut_open
        try:
            failed = None
            try:
                fc_init.write_new(target, ["# Config", "", "| Key | Value |", "|---|---|", "| mode | local-only |"])
            except fc_init.InitError as error:
                failed = error
        finally:
            del fc_init.open
        check("write_new with a write that fails half way: InitError, no config.md, no temp file left", failed is not None and not os.path.exists(target) and os.listdir(os.path.dirname(target)) == [], str(os.listdir(os.path.dirname(target))))
        with real_open(target, "w") as fh:
            fh.write("theirs\n")
        check("write_new on a file that exists: False, the file untouched, no temp file left", fc_init.write_new(target, ["mine"]) is False and real_open(target).read() == "theirs\n" and os.listdir(os.path.dirname(target)) == ["config.md"], str(os.listdir(os.path.dirname(target))))
        bare = os.path.join(tmp, "bare-exclude")
        new_repo(bare)
        exclude_file = os.path.join(bare, ".git", "info", "exclude")
        with real_open(exclude_file, "wb") as fh:
            fh.write(b"# mine\r\n*.log")
        before = real_open(exclude_file, "rb").read()
        real_replace = fc_init.os.replace

        def failing_replace(src, dst):
            raise OSError(13, "denied")

        fc_init.os.replace = failing_replace
        try:
            failed = None
            try:
                fc_init.exclude(bare)
            except fc_init.InitError as error:
                failed = error
        finally:
            fc_init.os.replace = real_replace
        check("exclude with a rename that fails: InitError, info/exclude unchanged, no temp file left", failed is not None and real_open(exclude_file, "rb").read() == before and os.listdir(os.path.dirname(exclude_file)) == ["exclude"], str(os.listdir(os.path.dirname(exclude_file))))
        check("exclude adds the line after a last line without a newline, every old byte kept", fc_init.exclude(bare) == "added" and real_open(exclude_file, "rb").read() == before + b"\n.firstclaude/\n", repr(real_open(exclude_file, "rb").read()))
        mate_file = os.path.join(tmp, "atomic", "crew.md")
        with real_open(mate_file, "wb") as fh:
            fh.write(b"# Crew\r\n\r\nFirst mate: old\r\n\r\n| Crewmate | Ref |\r\n|---|---|\r\n")
        before = real_open(mate_file, "rb").read()
        fc_init.os.replace = failing_replace
        try:
            failed = None
            try:
                fc_init.replace_first_mate(mate_file, "First mate: new")
            except fc_init.InitError as error:
                failed = error.code
        finally:
            fc_init.os.replace = real_replace
        left = [n for n in os.listdir(os.path.dirname(mate_file)) if n.endswith(".tmp")]
        check("--first-mate with a rename that fails: exit 4, crew.md byte for byte as it was, no temp file left", failed == 4 and real_open(mate_file, "rb").read() == before and left == [], str((failed, left)))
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
