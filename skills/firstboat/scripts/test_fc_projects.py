#!/usr/bin/env python3
"""test_fc_projects.py - offline checks for fc_projects.py. Run: python test_fc_projects.py

Every registry lives under a temp folder named by CLAUDE_CONFIG_DIR; the real
~/.claude is never read or written. The "projects" are made-up folders with an
empty .git folder: the script runs no git.
"""

import json
import os
import subprocess
import time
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


def review2(tmp):
    """Review 2, findings 4, 5, 8, 9, 10: line breaks, separators, BOM, encodings, a path outside cp1252."""
    print("\n[review 2]")
    config = os.path.join(tmp, "r2-config")
    root = os.path.join(tmp, "r2")
    os.makedirs(root)
    tally = make_checkout(root, "tally")
    code, data, _ = run(config, "add", "--path", tally, "--name", "tally\n")
    check("#5: a --name ending in a line break is refused with exit 2", code == 2, str((code, data)))
    code, data, _ = run(config, "list")
    check("#5: and nothing was written", code == 0 and data["projects"] == [], str(data))

    odd = make_checkout(root, "notes\u2028app")
    code, data, _ = run(config, "add", "--path", odd, "--name", "notes")
    run(config, "add", "--path", tally)
    code, data, _ = run(config, "list")
    got = dict((p["name"], p["path"]) for p in data["projects"])
    check("#4: a folder holding U+2028 is listed with its whole path, after a later add too",
          got.get("notes", "").endswith("notes\u2028app") and "tally" in got, str(got))
    code, data, _ = run(config, "remove", "--name", "notes")
    code2, data2, _ = run(config, "list")
    check("#4: and it can be removed", code == 0 and [p["name"] for p in data2["projects"]] == ["tally"], str((data, data2)))

    bom_config = os.path.join(tmp, "r2-bom")
    registry = os.path.join(bom_config, "firstclaude", "projects.md")
    os.makedirs(os.path.dirname(registry))
    with open(registry, "wb") as fh:
        fh.write(("\ufeff- tally `%s` (added 2026-12-08)\n" % tally.replace("\\", "/")).encode("utf-8"))
    code, data, _ = run(bom_config, "list")
    check("#9: a registry opening with a BOM lists its first project", code == 0 and [p["name"] for p in data["projects"]] == ["tally"], str(data))
    code, data, _ = run(bom_config, "add", "--path", tally)
    check("#9: adding that project again is refused (7)", code == 7, str((code, data)))
    other = make_checkout(root, "other")
    code, data, _ = run(bom_config, "add", "--path", other)
    with open(registry, "rb") as fh:
        raw = fh.read()
    check("#9: a write keeps the BOM and the first line", code == 0 and raw.startswith(b"\xef\xbb\xbf- tally ") and raw.count(b"- tally ") == 1, repr(raw[:40]))

    u16_config = os.path.join(tmp, "r2-u16")
    registry = os.path.join(u16_config, "firstclaude", "projects.md")
    os.makedirs(os.path.dirname(registry))
    with open(registry, "wb") as fh:
        fh.write(("- tally `%s`\n" % tally.replace("\\", "/")).encode("utf-16"))
    code, data, _ = run(u16_config, "list")
    check("encoding: a UTF-16 registry is exit 4 and says UTF-16", code == 4 and "UTF-16" in data.get("error", ""), str(data))

    crew_config = os.path.join(tmp, "r2-crew")
    busy = make_checkout(root, "busy", tasks=[("open-one", "working")])
    run(crew_config, "add", "--path", busy)
    crew = os.path.join(busy, ".firstclaude", "crew.md")
    with open(crew, "r", encoding="utf-8") as fh:
        text = fh.read()
    with open(crew, "wb") as fh:
        fh.write(text.encode("utf-16"))
    code, data, _ = run(crew_config, "remove", "--name", "busy")
    code2, data2, _ = run(crew_config, "list")
    check("#10: remove refuses (5) when crew.md is not UTF-8, and the line stays",
          code == 5 and data.get("removed") is False and [p["name"] for p in data2["projects"]] == ["busy"], str((code, data)))
    code, data, _ = run(crew_config, "remove", "--name", "busy", "--with-open-tasks")
    check("#10: --with-open-tasks still removes it", code == 0 and data.get("removed") is True, str((code, data)))

    cp_config = os.path.join(tmp, "r2-cp")
    lukasz = make_checkout(root, "\u0141ukasz")
    run(cp_config, "add", "--path", lukasz, "--name", "lukasz")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=cp_config)
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    proc = subprocess.run([sys.executable, SCRIPT, "path", "lukasz"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    printed = proc.stdout.decode("utf-8", "replace").strip()
    check("#8: path prints a path outside cp1252 as UTF-8, exit 0", proc.returncode == 0 and printed.endswith("\u0141ukasz"), ascii((proc.returncode, printed, proc.stderr[-120:])))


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
        check("the name as a word inside a request: matched, a guess to confirm (an everyday word)", code == 0 and data["match"]["name"] == "tally" and data["how"] == "name" and data.get("guess") is True, str(data))
        code, data, _ = run(config, "find", "the checkout page of shop-web is slow")
        check("a name with a dash, in one quoted request", code == 0 and data["match"]["name"] == "shop-web", str(data))
        code, data, _ = run(config, "find", "fix", "the", "tally-cli", "export")
        check("a longer word that begins with the name is no match: ask, tally offered (review 2, #26)", code == 1 and data["match"] is None and "tally" in names(data), str(data))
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
        looked = make_checkout(work, "looked", tasks=[("scan", "reported")])
        crew = os.path.join(looked, ".firstclaude", "crew.md")
        with open(crew, encoding="utf-8") as fh:
            as_ship = fh.read()
        run(config, "add", "--path", looked)
        code, data, _ = run(config, "remove", "--name", "looked")
        check("a ship at reported still holds its project (exit 3)", code == 3 and data["open_tasks"] == ["scan"], str(data))
        with open(crew, "w", encoding="utf-8") as fh:
            fh.write(as_ship.replace("| ship |", "| scout |"))
        code, data, _ = run(config, "remove", "--name", "looked")
        check("a scout at reported has ended: the project is removed", "| ship |" in as_ship and code == 0 and data["removed"] is True and data["open_tasks"] == [], str(data))
        code, data, _ = run(config, "remove", "--name", "nobody")
        check("an unknown name is bad input (exit 2)", code == 2, str(data))
        code, data, _ = run(config, "list")
        check("the list no longer holds it, the others are as before", [p["name"] for p in data["projects"]] == ["tally", "shop-api", "notes"])
        code, data, _ = run(config, "find", "the", "shop", "is", "slow")
        check("after the removal 'shop' still names no project: ask, shop-api offered (review 2, #26)", code == 1 and data["match"] is None and names(data) == ["shop-api"], str(data))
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
        review2(tmp)

        print("-- the lock on the shared registry (fc_text.locked, a9e4727)")
        lock_cfg = os.path.join(tmp, "lock-config")
        lock_reg = os.path.join(lock_cfg, "firstclaude", "projects.md")
        code, data, _ = run(lock_cfg, "add", "--path", tally)
        before_lock = open(lock_reg, "rb").read()
        with open(lock_reg + ".lock", "w") as fh:
            fh.write("held")
        code, data, _ = run(lock_cfg, "add", "--path", notes)
        check("add while another writer holds projects.md.lock: exit 6, the registry unchanged",
              code == 6 and open(lock_reg, "rb").read() == before_lock and "lock" in data.get("error", ""), str(data))
        code, data, _ = run(lock_cfg, "remove", "--name", "tally", "--with-open-tasks")
        check("remove while the lock is held: exit 6, the registry unchanged",
              code == 6 and open(lock_reg, "rb").read() == before_lock, str(data))
        old = time.time() - 120
        os.utime(lock_reg + ".lock", (old, old))
        code, data, _ = run(lock_cfg, "add", "--path", notes)
        check("a stale lock (2 min old) is taken over: add works and says so in lock_note",
              code == 0 and "stale" in data.get("lock_note", ""), str(data))
        check("the lock is gone after the write", not os.path.exists(lock_reg + ".lock"))
        print("-- find: a name decides only as a whole word, an everyday one is a guess (review 2, #26)")
        fw_cfg = os.path.join(tmp, "find-config")
        fw_work = os.path.join(tmp, "find-work")
        for name in ("tally", "app", "api", "shop-web", "notes"):
            run(fw_cfg, "add", "--path", make_checkout(fw_work, name))

        def found(*words):
            code, data, _ = run(fw_cfg, "find", "--", *words)
            return code, data or {}

        code, data = found("fix the flag parsing in the tally cli")
        check("#26 'the tally cli': tally as a whole word, exit 0, marked a guess to confirm",
              code == 0 and data["match"]["name"] == "tally" and data.get("guess") is True, str(data))
        code, data = found("Tally CLI")
        check("#26 'Tally CLI': tally, any letter case, a guess", code == 0 and data["match"]["name"] == "tally" and data.get("guess") is True, str(data))
        code, data = found("the application settings page is broken")
        check("#26 'application' never matches app: ask (exit 1), app offered, not chosen",
              code == 1 and data["match"] is None and "app" in names(data), str(data))
        code, data = found("rename apiary in the docs")
        check("#26 'apiary' never matches api: ask (exit 1), nothing chosen", code == 1 and data["match"] is None, str(data))
        code, data = found("move the app login into api")
        check("two projects named as whole words: ask, both offered", code == 1 and data["match"] is None and names(data) == ["api", "app"], str(data))
        code, data = found("the test in C:/work/tally/src/main.py fails")
        check("a name as a folder in a path: that project, by path, no guess", code == 0 and data["match"]["name"] == "tally" and data["how"] == "path" and data.get("guess") is False, str(data))
        code, data = found(r"see D:\code\app\README.md")
        check("a name as a folder in a Windows path: that project, no guess", code == 0 and data["match"]["name"] == "app" and data.get("guess") is False, str(data))
        code, data = found("fix the flag in tally")
        check("'in tally' names the project: no guess", code == 0 and data["match"]["name"] == "tally" and data.get("guess") is False, str(data))
        code, data = found("the tally repo is slow")
        check("'the tally repo' names the project: no guess", code == 0 and data.get("guess") is False, str(data))
        code, data = found("the app crashes on start")
        check("an everyday name (app) as a bare word: matched, a guess", code == 0 and data["match"]["name"] == "app" and data.get("guess") is True, str(data))
        code, data = found("tidy up the notes")
        check("an everyday name (notes) as a bare word: matched, a guess", code == 0 and data["match"]["name"] == "notes" and data.get("guess") is True, str(data))
        code, data = found("the checkout of shop-web is slow")
        check("a name with a dash is no everyday word: no guess", code == 0 and data["match"]["name"] == "shop-web" and data.get("guess") is False, str(data))
        code, data = found("fix the shop-web-legacy export")
        check("a name inside a longer dashed word never matches: ask", code == 1 and data["match"] is None, str(data))

        proc = subprocess.run([sys.executable, SCRIPT, "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check("--help works", proc.returncode == 0 and b"remove" in proc.stdout)
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        check("the script starts no process", "subprocess" not in source and "os.system" not in source)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
