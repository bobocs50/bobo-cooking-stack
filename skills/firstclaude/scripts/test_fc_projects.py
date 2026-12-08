#!/usr/bin/env python3
"""test_fc_projects.py - offline checks for fc_projects.py. Run: python test_fc_projects.py

Every registry lives under a temp folder named by CLAUDE_CONFIG_DIR; the real
~/.claude is never read or written. The "projects" are made-up folders with an
empty .git folder: the script runs no git.
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fc_projects.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def make_checkout(root, name, tasks=None):
    path = os.path.join(root, name)
    os.makedirs(os.path.join(path, ".git"))
    if tasks is not None:
        lines = ["# Crew", "", "First mate: mate [aa11]", "", "# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
        lines += ["| %s | ship | one | - | fc/%s | %s | 2026-01-01 10:00 | |" % (slug, slug, state) for slug, state in tasks]
        lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "", "# History", ""]
        write(os.path.join(path, ".firstclaude", "crew.md"), "\n".join(lines))
    return path


def tree(folder):
    seen = []
    for root, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(root, name)
            seen.append((os.path.relpath(path, folder), os.stat(path).st_size, os.stat(path).st_mtime_ns))
    return sorted(seen)


def run(config, *args, cwd=None):
    env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
    proc = subprocess.run([sys.executable, SCRIPT] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd or tempfile.gettempdir())
    out = proc.stdout.decode("utf-8").strip()
    try:
        data = json.loads(out) if out.startswith("{") else None
    except ValueError:
        data = None
    return proc.returncode, data, out


def names(data, key="candidates"):
    return sorted(p["name"] for p in data.get(key, []))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config dir")
        registry = os.path.join(config, "firstclaude", "projects.md")
        work = os.path.join(tmp, "work")
        tally = make_checkout(work, "tally", tasks=[("flag", "working"), ("old", "landed")])
        shop = make_checkout(work, "shop api")
        shop_web = make_checkout(work, "shop-web", tasks=[("done", "landed"), ("gone", "dropped")])
        notes = make_checkout(work, "notes")
        plain = os.path.join(work, "plain")
        os.makedirs(plain)
        before = {p: tree(p) for p in (tally, shop, shop_web, notes)}

        print("-- an empty registry")
        code, data, _ = run(config, "list")
        check("list without a registry file: no projects, exit 0, no file made", code == 0 and data["projects"] == [] and not os.path.exists(registry))
        code, data, _ = run(config, "find", "tally")
        check("find with nothing registered: ask (exit 1)", code == 1 and data["ask"] is True and data["match"] is None, str(data))

        print("-- add")
        code, data, _ = run(config, "add", "--path", tally, "--desc", "counts things in a text file")
        check("add takes the folder's name and writes the registry under the temp config dir", code == 0 and data["project"]["name"] == "tally" and os.path.isfile(registry) and data["project"]["has_state"] is True, str(data))
        code, data, _ = run(config, "add", "--path", shop, "--name", "shop-api", "--desc", "the  order\tservice, written in Go")
        check("add with a name; a path with a space; the description is put on one line", code == 0 and data["project"]["name"] == "shop-api" and data["project"]["desc"] == "the order service, written in Go", str(data))
        code, data, _ = run(config, "add", "--path", shop_web, "--desc", "the web shop front end")
        check("a third project", code == 0 and data["project"]["name"] == "shop-web")
        code, data, _ = run(config, "add", "--path", notes, "--desc", "meeting notes and the order of the day")
        check("a fourth project", code == 0)
        with open(registry, encoding="utf-8") as fh:
            text = fh.read()
        check("one line per project in the documented shape", text.count("\n- ") == 4 and "- shop-api `%s` - the order service, written in Go (added " % shop.replace("\\", "/") in text, text[-200:])
        code, data, _ = run(config, "add", "--path", tally, "--name", "other")
        check("the same folder twice is refused (exit 7)", code == 7 and "already registered as tally" in data["error"], str(data))
        code, data, _ = run(config, "add", "--path", plain, "--name", "TALLY")
        check("a folder without .git is refused (exit 2)", code == 2 and ".git" in data["error"], str(data))
        os.makedirs(os.path.join(plain, ".git"))
        code, data, _ = run(config, "add", "--path", plain, "--name", "TALLY")
        check("the same name in other letters is refused (exit 7)", code == 7, str(data))
        code, data, _ = run(config, "add", "--path", plain, "--name", "bad name")
        check("a name with a space is refused (exit 2)", code == 2, str(data))
        code, data, _ = run(config, "add", "--path", os.path.join(work, "nowhere"))
        check("a folder that does not exist is refused (exit 2)", code == 2, str(data))
        with open(registry, encoding="utf-8") as fh:
            check("the refused adds wrote nothing", fh.read() == text)

        print("-- list and path")
        code, data, _ = run(config, "list")
        check("list gives the four projects in file order with what their folders hold", code == 0 and [p["name"] for p in data["projects"]] == ["tally", "shop-api", "shop-web", "notes"] and [p["has_state"] for p in data["projects"]] == [True, False, True, False] and all(p["exists"] for p in data["projects"]), str(data))
        code, _, out = run(config, "path", "Shop-API")
        check("path prints the bare path for a name, whatever its letters' case", code == 0 and out == shop.replace("\\", "/"), out)
        code, _, out = run(config, "path", "shop")
        check("path takes a full name only (exit 1, nothing printed)", code == 1 and out == "", out)

        print("-- find: one confident match goes on")
        code, data, _ = run(config, "find", "tally")
        check("the name itself", code == 0 and data["match"]["name"] == "tally" and data["how"] == "name", str(data))
        code, data, _ = run(config, "find", "--", "add", "a", "--version", "flag", "to", "Tally", "please")
        check("the name as a word inside a request", code == 0 and data["match"]["name"] == "tally" and data["how"] == "name", str(data))
        code, data, _ = run(config, "find", "the checkout page of shop-web is slow")
        check("a name with a dash, in one quoted request", code == 0 and data["match"]["name"] == "shop-web", str(data))
        code, data, _ = run(config, "find", "fix", "the", "tally-cli", "export")
        check("a word that begins with the name: partial, the only one", code == 0 and data["match"]["name"] == "tally" and data["how"] == "partial", str(data))
        code, data, _ = run(config, "find", "not")
        check("an everyday word that begins a name (not / notes) is no match", code == 1 and data["match"] is None, str(data))

        print("-- find: two or none ask")
        code, data, _ = run(config, "find", "the", "shop", "is", "slow")
        check("a word that begins two names: ask, both offered", code == 1 and data["ask"] is True and data["match"] is None and names(data) == ["shop-api", "shop-web"], str(data))
        code, data, _ = run(config, "find", "move", "tally", "data", "into", "shop-api")
        check("two names in one request: ask, both offered", code == 1 and names(data) == ["shop-api", "tally"], str(data))
        code, data, _ = run(config, "find", "the", "order", "total", "is", "wrong")
        check("no name, a description word fits two: ask, never chosen", code == 1 and data["match"] is None and names(data) == ["notes", "shop-api"], str(data))
        code, data, _ = run(config, "find", "counts", "are", "off")
        check("no name, a description word fits one: still ask, offered and not chosen", code == 1 and data["match"] is None and names(data) == ["tally"], str(data))
        code, data, _ = run(config, "find", "upgrade", "everything")
        check("nothing fits: ask, every project offered", code == 1 and len(data["candidates"]) == 4 and data["why"] == "no project fits", str(data))
        code, data, _ = run(config, "find", "--", "...")
        check("a query without a word is bad input (exit 2)", code == 2, str(data))

        print("-- remove")
        code, data, _ = run(config, "remove", "--name", "tally")
        check("a project whose crew.md lists an open task is not removed (exit 3)", code == 3 and data["removed"] is False and data["open_tasks"] == ["flag"], str(data))
        code, data, _ = run(config, "remove", "--name", "shop-web")
        check("landed and dropped tasks do not hold a project: removed", code == 0 and data["removed"] is True and data["open_tasks"] == [], str(data))
        code, data, _ = run(config, "remove", "--name", "nobody")
        check("an unknown name is bad input (exit 2)", code == 2, str(data))
        code, data, _ = run(config, "list")
        check("the list no longer holds it, the others are as before", [p["name"] for p in data["projects"]] == ["tally", "shop-api", "notes"])
        code, data, _ = run(config, "find", "the", "shop", "is", "slow")
        check("after the removal the same request has one match", code == 0 and data["match"]["name"] == "shop-api" and data["how"] == "partial", str(data))
        code, data, _ = run(config, "remove", "--name", "tally", "--with-open-tasks")
        check("--with-open-tasks removes it and says which tasks were open", code == 0 and data["removed"] is True and data["open_tasks"] == ["flag"], str(data))

        print("-- the file and the folders")
        with open(registry, encoding="utf-8") as fh:
            text = fh.read()
        check("the heading and the other lines survive adds and removals", text.startswith("# Projects") and text.count("\n- ") == 2, text[:60])
        write(registry, "# Projects\n\nmy own note\n- tally `%s` - counts\n- tally `%s` - a second line with the same name\n- broken line without a path\n- `no name`\n" % (tally.replace("\\", "/"), notes.replace("\\", "/")))
        code, data, _ = run(config, "list")
        check("a hand-edited file: notes and broken lines are skipped, the first of two equal names counts", code == 0 and len(data["projects"]) == 1 and data["projects"][0]["path"] == tally.replace("\\", "/"), str(data))
        code, data, _ = run(config, "add", "--path", notes)
        with open(registry, encoding="utf-8") as fh:
            check("an add keeps the user's own note in the file", code == 0 and "my own note" in fh.read())
        os.makedirs(os.path.join(tmp, "blocked", "firstclaude", "projects.md"))
        code, data, _ = run(os.path.join(tmp, "blocked"), "list")
        check("a registry that cannot be read is exit 4", code == 4 and "error" in data, str(data))
        check("no project folder was written to, by any command", all(tree(p) == before[p] for p in before))
        proc = subprocess.run([sys.executable, SCRIPT, "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check("--help works", proc.returncode == 0 and b"remove" in proc.stdout)
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        check("the script starts no process", "subprocess" not in source and "os.system" not in source)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
