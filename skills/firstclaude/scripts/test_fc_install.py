#!/usr/bin/env python3
"""test_fc_install.py - the install script and the skill's version. Run: python test_fc_install.py

A made-up git checkout with two skill folders (one holds a copy of this folder's
scripts) and a temp config dir as the install target. fc_install.py runs as its
own process. The real ~/.claude is never read or written: CLAUDE_CONFIG_DIR and
the home variables point into the temp folder. Needs git; no Claude session.
"""

import json
import os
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
        print("git is not on PATH; this test needs it")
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
        write(os.path.join(src, "skills", "firstclaude", "SKILL.md"), "# firstclaude, first version\n")
        write(os.path.join(src, "skills", "firstclaude", "old-page.md"), "a page that a later commit deletes\n")
        os.makedirs(os.path.join(src, "skills", "firstclaude", "scripts"))
        for name in sorted(os.listdir(HERE)):
            if name.startswith("fc_") and name.endswith(".py"):
                shutil.copyfile(os.path.join(HERE, name), os.path.join(src, "skills", "firstclaude", "scripts", name))
        write(os.path.join(src, "skills", "ahoy", "SKILL.md"), "# ahoy\n")
        g(src, "add", "-A")
        g(src, "commit", "-q", "-m", "first")
        first = g(src, "rev-parse", "HEAD")
        date = g(src, "show", "-s", "--format=%cI", "HEAD")

        print("-- install into an empty skills folder")
        write(os.path.join(src, "skills", "firstclaude", "SKILL.md"), "# an uncommitted edit\n")
        write(os.path.join(src, "skills", "firstclaude", "untracked.md"), "never committed\n")
        code, data, out, err = run("install", "--from", src)
        check("exit 0, one JSON line naming the commit and the target", code == 0 and err == "" and data.get("commit") == first and os.path.normcase(data.get("target", "")) == os.path.normcase(skills), "exit %d %s %s" % (code, out[:200], err))
        committed = {name[len("skills/"):]: None for name in g(src, "ls-tree", "-r", "--name-only", first, "skills").splitlines()}
        got = tree(skills)
        check("every committed file under skills/ is there, and nothing from outside skills/", set(got) - {"firstclaude/VERSION", "ahoy/VERSION"} == set(committed) and "README.md" not in got, sorted(set(got) ^ set(committed))[:6])
        check("the files are the commit's, not the checkout's uncommitted edits", got["firstclaude/SKILL.md"] == b"# firstclaude, first version\n" and "firstclaude/untracked.md" not in got)
        check("a script is byte for byte the committed one", got["firstclaude/scripts/fc_digest.py"] == open(os.path.join(HERE, "fc_digest.py"), "rb").read())
        version = read(os.path.join(skills, "firstclaude", "VERSION"))
        print(version.strip())
        check("VERSION holds the full commit hash, the commit's date, the install time and the source", version.splitlines()[0] == "commit " + first and version.splitlines()[1] == "date " + date and version.splitlines()[2].startswith("installed 20") and version.splitlines()[3].startswith("source "), version)
        check("each installed skill folder gets its VERSION", read(os.path.join(skills, "ahoy", "VERSION")).splitlines()[0] == "commit " + first)
        check("the checkout was not written to", [line.strip() for line in g(src, "status", "--porcelain").splitlines()] == ["M skills/firstclaude/SKILL.md", "?? skills/firstclaude/untracked.md"], g(src, "status", "--porcelain"))
        g(src, "checkout", "-q", "--", "skills/firstclaude/SKILL.md")
        os.remove(os.path.join(src, "skills", "firstclaude", "untracked.md"))

        print("-- the installed copy says its version")
        installed = os.path.join(skills, "firstclaude", "scripts")
        code, _, out, _ = run("version", script=os.path.join(installed, "fc_install.py"))
        print(out)
        check("fc_install.py version, run from the installed copy: one line with the hash and the date", code == 0 and out.startswith("firstclaude %s of %s, installed 20" % (first[:12], date[:10])) and "\n" not in out, out)
        bare = os.path.join(tmp, "hand copy", "firstclaude", "scripts")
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
        check("outside every repo the version stands once, in the first line", code == 0 and out.splitlines()[0].startswith("firstclaude: you are the first mate mate for 1 registered project(s)") and out.splitlines()[0].endswith("Skill version %s of %s." % (first[:12], date[:10])) and out.count("Skill version") == 1, out[:400])

        print("-- a later commit: copied over, never deleted")
        write(os.path.join(src, "skills", "firstclaude", "SKILL.md"), "# firstclaude, second version\n")
        write(os.path.join(src, "skills", "firstclaude", "new-page.md"), "new\n")
        g(src, "rm", "-q", "skills/firstclaude/old-page.md")
        g(src, "add", "-A")
        g(src, "commit", "-q", "-m", "second")
        second = g(src, "rev-parse", "HEAD")
        write(os.path.join(skills, "firstclaude", "my-notes.md"), "the user's own file\n")
        write(os.path.join(skills, "other-skill", "SKILL.md"), "a skill from somewhere else\n")
        write(os.path.join(skills, "firstclaude", "scripts", "fc_fill.py"), "# edited by hand in the installed copy\n")
        code, data, out, _ = run("install", "--from", src)
        got = tree(skills)
        mine = [s for s in data.get("skills", []) if s["skill"] == "firstclaude"]
        check("a changed file and a new file arrive, a hand-edited installed file is overwritten", code == 0 and got["firstclaude/SKILL.md"] == b"# firstclaude, second version\n" and got.get("firstclaude/new-page.md") == b"new\n" and got["firstclaude/scripts/fc_fill.py"] == open(os.path.join(HERE, "fc_fill.py"), "rb").read(), out[:200])
        check("a file the commit no longer holds, the user's own file and another skill's folder are all still there", "firstclaude/old-page.md" in got and "firstclaude/my-notes.md" in got and got.get("other-skill/SKILL.md") == b"a skill from somewhere else\n")
        check("the JSON line counts what was written and names what was left", bool(mine) and mine[0]["written"] == 3 and mine[0]["left"] == 2 and mine[0]["left_files"] == ["my-notes.md", "old-page.md"], str(mine)[:300])
        check("VERSION now names the second commit; the other skill got none", read(os.path.join(skills, "firstclaude", "VERSION")).splitlines()[0] == "commit " + second and not os.path.exists(os.path.join(skills, "other-skill", "VERSION")))
        code, data, out, _ = run("install", "--from", src)
        mine = [s for s in data.get("skills", []) if s["skill"] == "firstclaude"]
        check("the same install again writes no file", code == 0 and mine[0]["written"] == 0 and mine[0]["unchanged"] == mine[0]["files"], str(mine)[:200])

        print("-- --commit, --skill, --to, and refusals")
        code, data, out, _ = run("install", "--from", src, "--commit", first, "--skill", "firstclaude")
        check("--commit installs an older commit, and VERSION says which", code == 0 and tree(skills)["firstclaude/SKILL.md"] == b"# firstclaude, first version\n" and read(os.path.join(skills, "firstclaude", "VERSION")).splitlines()[0] == "commit " + first and [s["skill"] for s in data["skills"]] == ["firstclaude"], out[:200])
        check("--skill left the other skill at its own commit", read(os.path.join(skills, "ahoy", "VERSION")).splitlines()[0] == "commit " + second)
        elsewhere = os.path.join(tmp, "elsewhere", "skills")
        code, data, out, _ = run("install", "--from", os.path.join(src, "skills"), "--to", elsewhere, "--skill", "ahoy")
        check("--to another folder, --from a folder inside the checkout", code == 0 and sorted(tree(elsewhere)) == ["ahoy/SKILL.md", "ahoy/VERSION"], out[:200])
        before = tree(skills)
        for args, label in ((("--from", src, "--commit", "no-such-rev"), "an unknown commit"), (("--from", tmp), "a folder that is no git checkout"), (("--from", os.path.join(tmp, "nope")), "a folder that is not there"),
                            (("--from", src, "--skill", "nosuch"), "a skill the commit does not hold"), (("--from", src, "--skill", "../x"), "a path as skill name"),
                            (("--from", src, "--to", os.path.join(src, "skills")), "a target inside the checkout")):
            code, data, out, err = run("install", *args)
            check("install with %s: exit 2, nothing written, no traceback" % label, code == 2 and "error" in data and tree(skills) == before and "Traceback" not in err, "exit %d %s %s" % (code, out[:160], err[-160:]))
        check("the checkout holds no VERSION file", not [n for n in tree(src) if n.endswith("VERSION") and not n.startswith(".git/")])
        check("nothing was written into the home folder the test pointed away from", not os.path.exists(os.path.join(tmp, "empty home")))
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
