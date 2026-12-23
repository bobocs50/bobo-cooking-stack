#!/usr/bin/env python3
"""test_fc_install.py - the install script and the skill's version. Run: python test_fc_install.py

A made-up git checkout with two skill folders (one holds a copy of this folder's
scripts) and a temp config dir as the install target. fc_install.py runs as its
own process. The real ~/.claude is never read or written: CLAUDE_CONFIG_DIR and
the home variables point into the temp folder. Needs git; no Claude session.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "fc_install.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def g(cwd, *args):
    out = subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if out.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), out.stderr.decode("utf-8", "replace")))
    return out.stdout.decode("utf-8", "replace").strip()


def tree(folder):
    found = {}
    for base, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            with open(path, "rb") as fh:
                found[os.path.relpath(path, folder).replace(os.sep, "/")] = fh.read()
    return found


def main():
    if not shutil.which("git"):
        print("FAIL  git is not on PATH; this test needs it")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        src = os.path.join(tmp, "src")
        os.makedirs(src)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
        env["HOME"] = env["USERPROFILE"] = os.path.join(tmp, "empty home")
        env.pop("HOMEDRIVE", None)
        env.pop("HOMEPATH", None)
        skills = os.path.join(config, "skills")

        def run(*args, script=INSTALL, stdin=None, cwd=None):
            proc = subprocess.run([sys.executable, script] + list(args), input=(stdin or "").encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd or tmp)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out, proc.stderr.decode("utf-8", "replace").strip()

        g(src, "init", "-q", "-b", "main")
        g(src, "config", "core.autocrlf", "false")
        write(os.path.join(src, "README.md"), "not a skill\n")
        write(os.path.join(src, "skills", "firstboat", "SKILL.md"), "# firstboat, first version\n")
        write(os.path.join(src, "skills", "firstboat", "old-page.md"), "a page that a later commit deletes\n")
        os.makedirs(os.path.join(src, "skills", "firstboat", "scripts"))
        for name in sorted(os.listdir(HERE)):
            if name.startswith("fc_") and name.endswith(".py"):
                shutil.copyfile(os.path.join(HERE, name), os.path.join(src, "skills", "firstboat", "scripts", name))
        write(os.path.join(src, "skills", "ahoy", "SKILL.md"), "# ahoy\n")
        g(src, "add", "-A")
        g(src, "commit", "-q", "-m", "first")
        first = g(src, "rev-parse", "HEAD")
        date = g(src, "show", "-s", "--format=%cI", "HEAD")

        print("-- install into an empty skills folder")
        write(os.path.join(src, "skills", "firstboat", "SKILL.md"), "# an uncommitted edit\n")
        write(os.path.join(src, "skills", "firstboat", "untracked.md"), "never committed\n")
        code, data, out, err = run("install", "--from", src)
        check("exit 0, one JSON line naming the commit and the target", code == 0 and err == "" and data.get("commit") == first and os.path.normcase(data.get("target", "")) == os.path.normcase(skills), "exit %d %s %s" % (code, out[:200], err))
        committed = {name[len("skills/"):]: None for name in g(src, "ls-tree", "-r", "--name-only", first, "skills").splitlines()}
        got = tree(skills)
        check("every committed file under skills/ is there, and nothing from outside skills/", set(got) - {"firstboat/VERSION", "ahoy/VERSION"} == set(committed) and "README.md" not in got, sorted(set(got) ^ set(committed))[:6])
        check("the files are the commit's, not the checkout's uncommitted edits", got["firstboat/SKILL.md"] == b"# firstboat, first version\n" and "firstboat/untracked.md" not in got)
        check("a script is byte for byte the committed one", got["firstboat/scripts/fc_digest.py"] == open(os.path.join(HERE, "fc_digest.py"), "rb").read())
        version = read(os.path.join(skills, "firstboat", "VERSION"))
        print(version.strip())
        check("VERSION holds the full commit hash, the commit's date, the install time and the source", version.splitlines()[0] == "commit " + first and version.splitlines()[1] == "date " + date and version.splitlines()[2].startswith("installed 20") and version.splitlines()[3].startswith("source "), version)
        check("each installed skill folder gets its VERSION", read(os.path.join(skills, "ahoy", "VERSION")).splitlines()[0] == "commit " + first)
        check("the checkout was not written to", [line.strip() for line in g(src, "status", "--porcelain").splitlines()] == ["M skills/firstboat/SKILL.md", "?? skills/firstboat/untracked.md"], g(src, "status", "--porcelain"))
        g(src, "checkout", "-q", "--", "skills/firstboat/SKILL.md")
        os.remove(os.path.join(src, "skills", "firstboat", "untracked.md"))

        print("-- the installed copy says its version")
        installed = os.path.join(skills, "firstboat", "scripts")
        code, _, out, _ = run("version", script=os.path.join(installed, "fc_install.py"))
        print(out)
        check("fc_install.py version, run from the installed copy: one line with the hash and the date", code == 0 and out.startswith("firstboat %s of %s, installed 20" % (first[:12], date[:10])) and "\n" not in out, out)
        bare = os.path.join(tmp, "hand copy", "firstboat", "scripts")
        os.makedirs(bare)
        shutil.copyfile(INSTALL, os.path.join(bare, "fc_install.py"))
        code, _, out, _ = run("version", script=os.path.join(bare, "fc_install.py"))
        check("a copy without VERSION: exit 1 and says it is no install", code == 1 and "no VERSION file" in out, out)
        code, _, out, _ = run("version", "--skill-dir", os.path.join(skills, "ahoy"))
        check("--skill-dir asks another installed skill", code == 0 and out.startswith("ahoy %s of" % first[:12]), out)

        repo = os.path.join(tmp, "project")
        write(os.path.join(repo, ".firstclaude", "crew.md"), "# Crew\n\nFirst mate: mate [aa11]\n\n# Tasks\n\n| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |\n|---|---|---|---|---|---|---|---|\n")
        write(os.path.join(config, "sessions", "1.json"), json.dumps({"sessionId": "s-mate", "name": "mate"}))
        event = json.dumps({"session_id": "s-mate", "hook_event_name": "SessionStart", "source": "startup", "cwd": repo})
        code, _, out, err = run(script=os.path.join(installed, "fc_digest.py"), stdin=event, cwd=repo)
        print(out.splitlines()[0] if out else "")
        check("the digest of the installed copy names the version in its first line", code == 0 and out.splitlines()[0].endswith("Skill version %s of %s." % (first[:12], date[:10])) and out.count("Skill version") == 1, out[:300] + err)
        code, _, out, _ = run(script=os.path.join(HERE, "fc_digest.py"), stdin=event, cwd=repo)
        has_version = os.path.isfile(os.path.join(os.path.dirname(HERE), "VERSION"))
        check("the digest of a copy without VERSION says nothing about a version", has_version or (code == 0 and out.startswith("firstclaude digest:") and "Skill version" not in out), out[:200])
        home = os.path.join(tmp, "mate home")
        os.makedirs(home)
        write(os.path.join(config, "firstclaude", "projects.md"), "- project `%s` - made up\n" % repo.replace("\\", "/"))
        code, _, out, _ = run(script=os.path.join(installed, "fc_digest.py"), stdin=json.dumps(dict(json.loads(event), cwd=home)), cwd=home)
        check("outside every repo the version stands once, in the first line", code == 0 and out.splitlines()[0].startswith("firstclaude: you are firstboat mate for 1 registered project(s)") and out.splitlines()[0].endswith("Skill version %s of %s." % (first[:12], date[:10])) and out.count("Skill version") == 1, out[:400])

        print("-- a later commit: copied over, never deleted")
        write(os.path.join(src, "skills", "firstboat", "SKILL.md"), "# firstboat, second version\n")
        write(os.path.join(src, "skills", "firstboat", "new-page.md"), "new\n")
        g(src, "rm", "-q", "skills/firstboat/old-page.md")
        g(src, "add", "-A")
        g(src, "commit", "-q", "-m", "second")
        second = g(src, "rev-parse", "HEAD")
        write(os.path.join(skills, "firstboat", "my-notes.md"), "the user's own file\n")
        write(os.path.join(skills, "other-skill", "SKILL.md"), "a skill from somewhere else\n")
        write(os.path.join(skills, "firstboat", "scripts", "fc_fill.py"), "# edited by hand in the installed copy\n")
        code, data, out, _ = run("install", "--from", src)
        got = tree(skills)
        mine = [s for s in data.get("skills", []) if s["skill"] == "firstboat"]
        check("a changed file and a new file arrive, a hand-edited installed file is overwritten", code == 0 and got["firstboat/SKILL.md"] == b"# firstboat, second version\n" and got.get("firstboat/new-page.md") == b"new\n" and got["firstboat/scripts/fc_fill.py"] == open(os.path.join(HERE, "fc_fill.py"), "rb").read(), out[:200])
        check("a file the commit no longer holds, the user's own file and another skill's folder are all still there", "firstboat/old-page.md" in got and "firstboat/my-notes.md" in got and got.get("other-skill/SKILL.md") == b"a skill from somewhere else\n")
        check("the JSON line counts what was written and names what was left", bool(mine) and mine[0]["written"] == 3 and mine[0]["left"] == 2 and mine[0]["left_files"] == ["my-notes.md", "old-page.md"], str(mine)[:300])
        check("VERSION now names the second commit; the other skill got none", read(os.path.join(skills, "firstboat", "VERSION")).splitlines()[0] == "commit " + second and not os.path.exists(os.path.join(skills, "other-skill", "VERSION")))
        code, data, out, _ = run("install", "--from", src)
        mine = [s for s in data.get("skills", []) if s["skill"] == "firstboat"]
        check("the same install again writes no file", code == 0 and mine[0]["written"] == 0 and mine[0]["unchanged"] == mine[0]["files"], str(mine)[:200])

        print("-- --commit, --skill, --to, and refusals")
        code, data, out, _ = run("install", "--from", src, "--commit", first, "--skill", "firstboat")
        check("--commit installs an older commit, and VERSION says which", code == 0 and tree(skills)["firstboat/SKILL.md"] == b"# firstboat, first version\n" and read(os.path.join(skills, "firstboat", "VERSION")).splitlines()[0] == "commit " + first and [s["skill"] for s in data["skills"]] == ["firstboat"], out[:200])
        check("--skill left the other skill at its own commit", read(os.path.join(skills, "ahoy", "VERSION")).splitlines()[0] == "commit " + second)
        elsewhere = os.path.join(tmp, "elsewhere", "skills")
        code, data, out, _ = run("install", "--from", os.path.join(src, "skills"), "--to", elsewhere, "--skill", "ahoy")
        check("--to another folder, --from a folder inside the checkout", code == 0 and sorted(tree(elsewhere)) == ["ahoy/SKILL.md", "ahoy/VERSION"], out[:200])
        before = tree(skills)
        for args, label in ((("--from", src, "--commit", "no-such-rev"), "an unknown commit"), (("--from", tmp), "a folder that is no git checkout"), (("--from", os.path.join(tmp, "nope")), "a folder that is not there"),
                            (("--from", src, "--skill", "nosuch"), "a skill the commit does not hold"), (("--from", src, "--skill", "../x"), "a path as skill name"),
                            (("--from", src, "--to", os.path.join(src, "skills")), "a target inside the checkout"),
                            (("--from", src, "--to", tmp), "a target that holds the checkout"),
                            (("--from", src, "--to", os.path.join(src, "skills", "..", "..")), "a target that holds the checkout, spelt with .."),
                            (("--from", src, "--to", src), "the checkout itself")):
            code, data, out, err = run("install", *args)
            check("install with %s: exit 2, nothing written, no traceback" % label, code == 2 and "error" in data and tree(skills) == before and "Traceback" not in err, "exit %d %s %s" % (code, out[:160], err[-160:]))

        print("-- CLAUDE_CONFIG_DIR set but empty")
        home = os.path.join(tmp, "empty home")
        for blank in ("", "   "):
            env["CLAUDE_CONFIG_DIR"] = blank
            code, data, out, err = run("install", "--from", src)
            check("CLAUDE_CONFIG_DIR=%r: exit 2, the variable named, nothing written into the home folder" % blank, code == 2 and "CLAUDE_CONFIG_DIR" in data.get("error", "") and not os.path.exists(home) and "Traceback" not in err, out + err)
        elsewhere = os.path.join(tmp, "elsewhere")
        code, data, out, _ = run("install", "--from", src, "--to", elsewhere)
        check("with --to the empty variable does not matter: exit 0", code == 0 and os.path.isfile(os.path.join(elsewhere, "firstboat", "SKILL.md")), out)
        env["CLAUDE_CONFIG_DIR"] = config

        print("-- files the owner changed on purpose: --keep and KEEP")
        g(src, "checkout", "-q", "main")
        run("install", "--from", src)
        hand = b"# the owner's own fill script, different on purpose\n"
        write(os.path.join(skills, "firstboat", "scripts", "fc_fill.py"), hand.decode())
        write(os.path.join(skills, "firstboat", "new-page.md"), "the owner's own page\n")
        code, data, out, _ = run("install", "--from", src, "--keep", "firstboat/scripts/fc_fill.py")
        mine = [s for s in data.get("skills", []) if s["skill"] == "firstboat"]
        got = tree(skills)
        check("--keep: the kept file is not written over and is named under kept", code == 0 and got["firstboat/scripts/fc_fill.py"].replace(b"\r\n", b"\n") == hand and mine[0]["kept"] == ["scripts/fc_fill.py"], out[:300])
        check("a changed file that is not kept is still written over", got["firstboat/new-page.md"] == b"new\n")
        keep_text = read(os.path.join(skills, "firstboat", "KEEP"))
        check("--keep wrote the path into the skill's KEEP file, after a comment line", keep_text.splitlines()[-1] == "scripts/fc_fill.py" and keep_text.startswith("#"), keep_text)
        check("KEEP is not counted under left", "KEEP" not in mine[0]["left_files"], str(mine[0]["left_files"]))
        with open(os.path.join(skills, "firstboat", "KEEP"), "a", encoding="utf-8") as fh:
            fh.write("new-page.md  # mine too\n")
        write(os.path.join(skills, "firstboat", "new-page.md"), "the owner's own page\n")
        code, data, out, _ = run("install", "--from", src)
        mine = [s for s in data.get("skills", []) if s["skill"] == "firstboat"]
        got = tree(skills)
        check("a later install without --keep keeps both: the KEEP file is read", code == 0 and got["firstboat/scripts/fc_fill.py"].replace(b"\r\n", b"\n") == hand and got["firstboat/new-page.md"] == b"the owner's own page\n" and mine[0]["kept"] == ["new-page.md", "scripts/fc_fill.py"] and mine[0]["written"] == 0, str(mine)[:300])
        keep_before = read(os.path.join(skills, "firstboat", "KEEP"))
        run("install", "--from", src, "--keep", "firstboat/scripts/fc_fill.py")
        check("the same --keep again does not add a second line", read(os.path.join(skills, "firstboat", "KEEP")) == keep_before)
        os.remove(os.path.join(skills, "firstboat", "new-page.md"))
        code, data, out, _ = run("install", "--from", src)
        check("a kept file that is missing is written from the commit", code == 0 and tree(skills).get("firstboat/new-page.md") == b"new\n", out[:200])
        print("-- a write that fails half way leaves no cut file")
        write(os.path.join(src, "skills", "firstboat", "SKILL.md"), "# firstboat, third version\n")
        write(os.path.join(src, "skills", "ahoy", "SKILL.md"), "# ahoy, third version\n")
        g(src, "add", "-A")
        g(src, "commit", "-q", "-m", "third")
        sys.path.insert(0, HERE)
        import fc_install  # type: ignore[import-not-found]

        before = tree(skills)
        real_replace = fc_install.os.replace
        calls = []

        def replace_fails(*args):
            calls.append(args)
            raise OSError("no space left on the device")

        fc_install.os.replace = replace_fails
        os.environ["CLAUDE_CONFIG_DIR"] = config
        try:
            fc_install.install(src)
            failed = None
        except fc_install.InstallError as error:
            failed = error.code
        finally:
            fc_install.os.replace = real_replace
        check("the failed rename is exit 4, and the files are written through a rename", failed == 4 and calls, str(failed))
        check("every installed file, VERSION included, is as it was, and no temp file is left", tree(skills) == before, sorted(set(tree(skills)) ^ set(before))[:6])
        fc_install.os.replace = replace_fails
        try:
            fc_install.install(src, keep=["ahoy/SKILL.md"])
            failed = None
        except fc_install.InstallError as error:
            failed = error.code
        finally:
            fc_install.os.replace = real_replace
        check("--keep with a rename that fails: exit 4, the KEEP file and every other file as they were, no temp file", failed == 4 and tree(skills) == before, sorted(set(tree(skills)) ^ set(before))[:6] or [n for n in tree(skills) if tree(skills)[n] != before.get(n)][:4])
        code, data, out, _ = run("install", "--from", src)
        check("the next install that can write brings the third version", code == 0 and tree(skills)["firstboat/SKILL.md"] == b"# firstboat, third version\n" and tree(skills)["ahoy/SKILL.md"] == b"# ahoy, third version\n", out[:200])

        before = tree(skills)
        for keep, label in (("firstboat/../x", "a path with .."), ("firstboat", "no path"), ("firstboat/VERSION", "VERSION"), ("other-skill/SKILL.md", "a skill this install does not touch")):
            code, data, out, err = run("install", "--from", src, "--keep", keep)
            check("--keep %s: exit 2, nothing written" % label, code == 2 and tree(skills) == before and "Traceback" not in err, "exit %d %s" % (code, out[:160]))
        check("the checkout holds no VERSION file", not [n for n in tree(src) if n.endswith("VERSION") and not n.startswith(".git/")])
        check("nothing was written into the home folder the test pointed away from", not os.path.exists(os.path.join(tmp, "empty home")))
        print("-- the watcher guard is registered as a Stop hook of the config dir")

        def guard_run(cfg, *extra):
            env2 = dict(env, CLAUDE_CONFIG_DIR=cfg)
            proc = subprocess.run([sys.executable, INSTALL, "install", "--from", src, "--skill", "firstboat", "--watch-hook", "remind"] + list(extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env2, cwd=tmp)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out

        def backups(cfg):
            return sorted(n for n in os.listdir(cfg) if n.startswith("settings.json.fc-backup-"))

        def stop_commands(settings):
            found = []
            for item in settings.get("hooks", {}).get("Stop", []):
                for hook in item.get("hooks", []):
                    found.append(hook.get("command", ""))
            return found

        cfg = os.path.join(tmp, "guard-missing")
        guard_path = os.path.join(cfg, "skills", "firstboat", "scripts", "fc_watch_guard.py")
        word = "python" if shutil.which("python") or not shutil.which("python3") else "python3"
        wanted = word + ' "%s"' % guard_path
        code, data, out = guard_run(cfg)
        settings_file = os.path.join(cfg, "settings.json")
        check("no settings.json: guard added, and the file holds just the Stop hook, command python (python3 where there is no python) plus the quoted installed path, timeout 10",
              code == 0 and data.get("guard") == "added" and os.path.isfile(settings_file) and json.loads(read(settings_file)) == {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": wanted, "timeout": 10}]}]}}, out[:300])
        check("a settings.json that did not exist has nothing to back up", backups(cfg) == [])
        once = read(settings_file)
        code, data, out = guard_run(cfg)
        check("a second install: guard present, settings.json byte for byte as it was, no backup", code == 0 and data.get("guard") == "present" and read(settings_file) == once and backups(cfg) == [], out[:300])

        import fc_install  # type: ignore[import-not-found]

        real_which, real_config = shutil.which, os.environ.get("CLAUDE_CONFIG_DIR")
        try:
            for there, word_wanted in ((("python", "python3"), "python"), (("python",), "python"), (("python3",), "python3"), ((), "python")):
                cfg = os.path.join(tmp, "guard-word-" + "-".join(there))
                os.makedirs(os.path.join(cfg, "skills"))
                os.environ["CLAUDE_CONFIG_DIR"] = cfg
                shutil.which = lambda name, there=there: "/bin/" + name if name in there else None
                states = [fc_install.add_guard(os.path.join(cfg, "skills"))[0] for _ in range(2)]
                command = stop_commands(json.loads(read(os.path.join(cfg, "settings.json"))))
                check("on PATH %s: the hook runs %s, and a second install leaves it" % (", ".join(there) or "neither", word_wanted), states == ["added", "present"] and len(command) == 1 and command[0].startswith(word_wanted + ' "'), str((states, command)))
        finally:
            shutil.which = real_which
            if real_config is None:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = real_config

        cfg = os.path.join(tmp, "guard-beside")
        settings_file = os.path.join(cfg, "settings.json")
        guard_path = os.path.join(cfg, "skills", "firstboat", "scripts", "fc_watch_guard.py")
        other = {"model": "opus", "permissions": {"allow": ["Bash(git status)"]},
                 "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo pre"}]}],
                           "Stop": [{"hooks": [{"type": "command", "command": "echo other stop hook"}]}]}}
        write(settings_file, json.dumps(other, indent=2) + "\n")
        before_text = read(settings_file)
        code, data, out = guard_run(cfg)
        after = json.loads(read(settings_file)) if code == 0 else {}
        check("beside other keys and another Stop hook: guard added, every other key and hook kept, the old Stop hook first",
              code == 0 and data.get("guard") == "added" and after.get("model") == "opus" and after.get("permissions") == other["permissions"] and after["hooks"]["PreToolUse"] == other["hooks"]["PreToolUse"]
              and stop_commands(after) == ["echo other stop hook", word + ' "%s"' % guard_path], out[:300] + str(stop_commands(after)))
        saved = backups(cfg)
        check("a backup settings.json.fc-backup-<YYYYMMDD-HHMMSS> holds the file as it was before the change", len(saved) == 1 and re.fullmatch(r"settings\.json\.fc-backup-\d{8}-\d{6}", saved[0]) and read(os.path.join(cfg, saved[0])) == before_text, str(saved))
        check("no temp file is left beside settings.json", not [n for n in os.listdir(cfg) if n.endswith(".tmp")], str(os.listdir(cfg)))

        cfg = os.path.join(tmp, "guard-old-path")
        settings_file = os.path.join(cfg, "settings.json")
        guard_path = os.path.join(cfg, "skills", "firstboat", "scripts", "fc_watch_guard.py")
        old = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": 'python "/old/place/firstboat/scripts/fc_watch_guard.py"', "timeout": 10}]}]}}
        write(settings_file, json.dumps(old))
        code, data, out = guard_run(cfg)
        after = json.loads(read(settings_file)) if code == 0 else {}
        check("an entry naming an older path of fc_watch_guard.py: guard updated to the installed path, not duplicated",
              code == 0 and data.get("guard") == "updated" and stop_commands(after) == [word + ' "%s"' % guard_path] and len(backups(cfg)) == 1, out[:300] + str(stop_commands(after)))

        cfg = os.path.join(tmp, "guard-bad-json")
        settings_file = os.path.join(cfg, "settings.json")
        write(settings_file, '{"hooks": {"Stop": [ not json')
        before_text = read(settings_file)
        code, data, out = guard_run(cfg)
        check("settings.json that is not valid JSON: install exit 0, guard skipped with a reason, the file untouched, no backup",
              code == 0 and data.get("guard") == "skipped" and data.get("guard_reason") and read(settings_file) == before_text and backups(cfg) == [] and os.path.isfile(os.path.join(cfg, "skills", "firstboat", "VERSION")), out[:300])
        cfg = os.path.join(tmp, "guard-odd-shape")
        settings_file = os.path.join(cfg, "settings.json")
        write(settings_file, json.dumps({"hooks": {"Stop": {"not": "a list"}}}))
        before_text = read(settings_file)
        code, data, out = guard_run(cfg)
        check("hooks/Stop of an unexpected shape: guard skipped with a reason, the file untouched", code == 0 and data.get("guard") == "skipped" and data.get("guard_reason") and read(settings_file) == before_text, out[:300])

        cfg = os.path.join(tmp, "guard-off")
        settings_file = os.path.join(cfg, "settings.json")
        write(settings_file, json.dumps({"model": "opus"}))
        before_text = read(settings_file)
        code, data, out = guard_run(cfg, "--no-guard")
        check("--no-guard: guard off, settings.json byte for byte as it was, no backup", code == 0 and data.get("guard") == "off" and read(settings_file) == before_text and backups(cfg) == [], out[:300])
        cfg = os.path.join(tmp, "guard-no-firstboat")
        env2 = dict(env, CLAUDE_CONFIG_DIR=cfg)
        proc = subprocess.run([sys.executable, INSTALL, "install", "--from", src, "--skill", "ahoy"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env2, cwd=tmp)
        check("an install without firstboat writes no settings.json", proc.returncode == 0 and not os.path.exists(os.path.join(cfg, "settings.json")), proc.stdout.decode("utf-8", "replace")[:200])

        cfg = os.path.join(tmp, "guard-to-config")
        code, data, out = guard_run(cfg, "--to", os.path.join(cfg, "skills"))
        check("--to <config dir>/skills: the settings file is the one in that config dir", code == 0 and data.get("guard") == "added" and os.path.isfile(os.path.join(cfg, "settings.json")), out[:300])
        cfg = os.path.join(tmp, "guard-to-other")
        elsewhere = os.path.join(tmp, "elsewhere")
        code, data, out = guard_run(cfg, "--to", os.path.join(elsewhere, "skills"))
        check("--to a folder whose parent is not the config dir: guard skipped with a reason, no settings.json guessed anywhere",
              code == 0 and data.get("guard") == "skipped" and data.get("guard_reason") and not os.path.exists(os.path.join(elsewhere, "settings.json")) and not os.path.exists(os.path.join(cfg, "settings.json")), out[:300])
        print("-- the hook that starts the watcher itself")
        base = os.path.join(tmp, "start-word")
        script = os.path.join(base, "skills", "firstboat", "scripts", "fc_autoarm.py")
        entries = [{"type": "command", "command": '%s "%s" %s' % (word, script, what), "asyncRewake": True, "timeout": 28800} for what in ("boats", "crew")]
        mirror = {"type": "command", "command": '%s "%s" hook' % (word, script.replace("fc_autoarm", "fc_host_mirror")), "timeout": 15}
        entries.append(mirror)
        prompts = [{"hooks": [mirror]}]
        settings_file = os.path.join(base, "settings.json")
        code, data, out = guard_run(base, "--watch-hook", "start")
        check("start: two entries, boats and crew, with asyncRewake and eight hours, and the dialog mirror under both events", code == 0 and data.get("guard") == "added" and data.get("watch_hook") == "start"
              and json.loads(read(settings_file)) == {"hooks": {"Stop": [{"hooks": entries}], "UserPromptSubmit": prompts}}, out[-300:] + read(settings_file))
        once = read(settings_file)
        code, data, out = guard_run(base, "--watch-hook", "start")
        check("a second install changes nothing", data.get("guard") == "present" and read(settings_file) == once and backups(base) == [])
        stranger = {"type": "command", "command": "echo mine"}
        write(settings_file, json.dumps({"hooks": {"Stop": [{"hooks": entries[:2]}], "UserPromptSubmit": [{"hooks": [stranger]}]}}))
        code, data, out = guard_run(base, "--watch-hook", "start")
        check("an install from before the host gets the mirror, the user's own prompt hook stays", data.get("guard") == "updated"
              and json.loads(read(settings_file))["hooks"] == {"Stop": [{"hooks": entries}], "UserPromptSubmit": [{"hooks": [stranger]}] + prompts}, read(settings_file))
        for backup in backups(base):
            os.remove(os.path.join(base, os.path.basename(str(backup))))
        write(settings_file, json.dumps({"hooks": {"UserPromptSubmit": "odd"}}))
        guard_run(base, "--watch-hook", "start")
        check("a UserPromptSubmit of an odd shape is left alone", json.loads(read(settings_file))["hooks"]["UserPromptSubmit"] == "odd")
        for backup in backups(base):
            os.remove(os.path.join(base, os.path.basename(str(backup))))
        write(settings_file, json.dumps({"hooks": {"Stop": [{"hooks": [stranger, {"type": "command", "command": 'python "C:\\\\old\\\\firstboat\\\\scripts\\\\fc_watch_guard.py"', "timeout": 10}]}]}}))
        code, data, out = guard_run(base, "--watch-hook", "start")
        check("the plain guard with a Windows path is replaced in its place, the user's own hook stays", data.get("guard") == "updated" and len(backups(base)) == 1
              and json.loads(read(settings_file))["hooks"]["Stop"] == [{"hooks": [stranger] + entries}] and json.loads(read(settings_file))["hooks"]["UserPromptSubmit"] == prompts, read(settings_file))
        code, data, out = guard_run(base)
        check("remind takes the two entries out again: never both", data.get("guard") == "updated" and data.get("watch_hook") == "remind"
              and stop_commands(json.loads(read(settings_file))) == ["echo mine", word + ' "%s"' % script.replace("fc_autoarm", "fc_watch_guard")]
              and "asyncRewake" not in read(settings_file) and "host_mirror" not in read(settings_file), read(settings_file))
        real_version = fc_install.claude_version
        try:
            for version, kind in (((2, 1, 357), "start"), ((2, 1, 287), "start"), ((3, 0, 0), "start"), ((2, 1, 286), "remind"), ((1, 9, 999), "remind"), (None, "remind")):
                fc_install.claude_version = lambda version=version: version
                got = fc_install.choose_hook()
                check("Claude Code %s: %s, with the reason" % (version, kind), got[0] == kind and got[1], str(got))
            fc_install.claude_version = lambda: None
            check("a hook that was asked for wins", fc_install.choose_hook("start")[0] == "start")
        finally:
            fc_install.claude_version = real_version
        import fc_autoarm  # type: ignore[import-not-found]
        check("the installer and the hook agree on the eight hours", fc_install.HOOK_TIMEOUT == fc_autoarm.HOOK_SECONDS)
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
