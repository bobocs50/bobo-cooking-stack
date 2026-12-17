#!/usr/bin/env python3
"""test_fc_one_crew.py - one crew across several projects. Run: python test_fc_one_crew.py

Two made-up project folders (tally, shop) whose crew.md holds Tasks, Backlog and
History but no Crew table, the one Crew table in <config dir>/firstclaude/crew.md,
a registry, pointer files, fill records and a sessions folder, all under a temp
CLAUDE_CONFIG_DIR, and a "home" folder that is no repo, where the first mate sits.
Checks fc_fill.py (the global table, the free check), fc_after_compact.py (a
crewmate working in another project gets that project's brief) and fc_digest.py
(the global crew). Each script runs as its own process. The real ~/.claude is
never read. No git, no Claude session.
"""

import datetime
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FILL = os.path.join(HERE, "fc_fill.py")
HOOK = os.path.join(HERE, "fc_after_compact.py")
DIGEST = os.path.join(HERE, "fc_digest.py")
PROJECTS = os.path.join(HERE, "fc_projects.py")
FAILED = []

GLOBAL_CREW = """# Crew

| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |
|---|---|---|---|---|---|
| one | bb22 | s-one | user | 2026-12-08 10:00 | 1 |
| two | cc33 | s-two | user | 2026-12-08 10:00 | 0 |
| three | dd44 | s-three | user | 2026-12-08 10:00 | 0 |

Launch up to 2
"""


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def repo_crew(first_mate, tasks, crew_table=False):
    """A repo's crew.md: First mate line, Tasks, Backlog, History; a Crew table only on request."""
    stamp = time.strftime("%Y-%m-%d %H:%M")
    lines = ["# Crew", "", "First mate: %s [aa11]" % first_mate, ""]
    if crew_table:
        lines += ["| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|", "| local | ee55 | s-local | user | %s | 0 |" % stamp, ""]
    lines += ["# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    lines += ["| %s | %s | %s | - | - | %s | %s | |" % (slug, kind, mate, state, stamp) for slug, kind, mate, state in tasks]
    lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "", "# History", ""]
    return "\n".join(lines) + "\n"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        home = os.path.join(tmp, "mate home")
        work = os.path.join(tmp, "work")
        os.makedirs(home)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
        # the home variables point at an empty folder, so a script that forgot CLAUDE_CONFIG_DIR finds nothing
        env["HOME"] = env["USERPROFILE"] = os.path.join(tmp, "empty home")
        env.pop("HOMEDRIVE", None)
        env.pop("HOMEPATH", None)

        def run(script, *args, cwd=None, stdin=None, config_dir=None):
            its_env = dict(env, CLAUDE_CONFIG_DIR=config_dir) if config_dir else env
            proc = subprocess.run([sys.executable, script] + list(args), input=(stdin or "").encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=its_env, cwd=cwd or home)
            return proc.returncode, proc.stdout.decode("utf-8", "replace").strip(), proc.stderr.decode("utf-8", "replace").strip()

        def crew_md(repo, tasks, crew_table=False, first_mate="mate"):
            write(os.path.join(repo, ".firstclaude", "crew.md"), repo_crew(first_mate, tasks, crew_table))

        def pointer(name, repo, slug):
            brief = os.path.join(repo, ".firstclaude", "briefs", slug + ".md")
            write(brief, "# %s\n" % slug)
            write(os.path.join(config, "firstclaude", "crew", name + ".json"), json.dumps(
                {"repo": repo, "slug": slug, "brief": brief, "worktree": repo + "-fc-" + slug, "first_mate": "mate-old", "time": "2026-12-08 10:05"}))
            return brief

        def fill(name, used):
            write(os.path.join(config, "firstclaude", "fill", name + ".json"), json.dumps(
                {"name": name, "used_percentage": used, "time": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}))

        def table_rows(out):
            return [[c.strip() for c in line.strip().strip("|").split("|")] for line in out.splitlines() if line.startswith("|")]

        tally = os.path.join(work, "tally")
        shop = os.path.join(work, "shop")
        for path, name in ((tally, "tally"), (shop, "shop")):
            os.makedirs(os.path.join(path, ".git"))
        crew_md(tally, [("flag", "ship", "one", "working"), ("old", "ship", "two", "landed")])
        crew_md(shop, [("cart", "ship", "two", "sent")])
        for path, name in ((tally, "tally"), (shop, "shop")):
            code, out, _ = run(PROJECTS, "add", "--path", path, "--name", name)
            if code != 0:
                raise RuntimeError("could not register %s: %s" % (name, out))
        for number, name in enumerate(("mate", "one", "two", "three")):
            write(os.path.join(config, "sessions", "%d.json" % number), json.dumps({"sessionId": "s-" + name, "name": name}))
        write(os.path.join(config, "firstclaude", "crew.md"), GLOBAL_CREW)
        pointer("one", tally, "flag")
        brief_cart = pointer("two", shop, "cart")
        fill("one", 72)
        fill("two", 12)

        print("-- fc_fill.py: the one Crew table, with each crewmate's project")
        code, out, err = run(FILL)
        print(out)
        rows = table_rows(out)
        check("outside a repo, no option: the global table, exit 0", code == 0 and err == "" and rows[0] == ["Crewmate", "Fill", "Age", "Project", "Task"], "exit %d %s" % (code, err))
        check("it names each crewmate's project and task", ["one", "72%", "0 min", "tally", "flag (working)"] in rows and ["two", "12%", "0 min", "shop", "cart (sent)"] in rows, rows)
        check("a crewmate without a task shows - and -; without a fill record, no number", any(r[0] == "three" and r[1] == "-" and r[3:] == ["-", "-"] for r in rows), rows)
        check("one row per crewmate of the global table", [r[0] for r in rows[2:]] == ["one", "two", "three"], rows)

        local = os.path.join(work, "local")
        crew_md(local, [("solo", "ship", "local", "working")], crew_table=True)
        code, out, _ = run(FILL, cwd=local)
        check("inside a repo with its own Crew table: that table, three columns, as before", code == 0 and table_rows(out)[0] == ["Crewmate", "Fill", "Age"] and [r[0] for r in table_rows(out)[2:]] == ["local"], out)
        code, out, _ = run(FILL, "--repo", local)
        check("--repo of such a repo, from outside: the same", code == 0 and [r[0] for r in table_rows(out)[2:]] == ["local"], out)
        code, out, _ = run(FILL, "--all", cwd=local)
        check("--all inside that repo: the global table", code == 0 and [r[0] for r in table_rows(out)[2:]] == ["one", "two", "three"] and "Project" in out, out)
        code, out, _ = run(FILL, "--repo", tally)
        check("--repo of a repo whose crew.md holds no Crew table: the global table", code == 0 and [r[0] for r in table_rows(out)[2:]] == ["one", "two", "three"] and ["one", "72%", "0 min", "tally", "flag (working)"] in table_rows(out), out)

        empty = os.path.join(tmp, "empty config")
        os.makedirs(empty)
        code, out, _ = run(FILL, config_dir=empty)
        check("outside a repo and no global crew.md: exit 4, naming that file", code == 4 and os.path.join(empty, "firstclaude", "crew.md") in out, "exit %d %s" % (code, out))
        code, out, _ = run(FILL, "--repo", tally, config_dir=empty)
        check("a repo without a Crew table and no global one: exit 4, naming the repo's crew.md, as before", code == 4 and os.path.join(tally, ".firstclaude", "crew.md") in out, "exit %d %s" % (code, out))
        code, out, _ = run(FILL, cwd=local, config_dir=empty)
        check("inside a repo without a registry: its own table, as before", code == 0 and [r[0] for r in table_rows(out)[2:]] == ["local"], out)

        print("-- fc_fill.py --free: is this crewmate free anywhere")
        code, out, _ = run(FILL, "--free", "one")
        print(out)
        check("a crewmate with an open task in one project: exit 1, naming project, task and state", code == 1 and out == "one holds 1 open task(s): flag in tally (working)", "exit %d %s" % (code, out))
        code, out, _ = run(FILL, "--free", "two", cwd=tally)
        print(out)
        check("asked from inside another project: still busy, by the task in shop", code == 1 and "cart in shop (sent)" in out, "exit %d %s" % (code, out))
        code, out, _ = run(FILL, "--free", "three")
        print(out)
        check("a crewmate with no task anywhere: exit 0", code == 0 and out == "three is free: no open task in any project", "exit %d %s" % (code, out))

        os.remove(os.path.join(config, "firstclaude", "crew", "two.json"))
        code, out, _ = run(FILL, "--free", "two")
        check("a forgotten pointer does not make a busy crewmate look free: the Tasks row counts", code == 1 and "cart in shop (sent)" in out, "exit %d %s" % (code, out))
        crew_md(shop, [("cart", "ship", "two", "reported")])
        code, out, _ = run(FILL, "--free", "two")
        check("a ship that is reported and only waits for the merge does not hold its crewmate: free", code == 0 and out == "two is free: no open task in any project", "exit %d %s" % (code, out))
        crew_md(shop, [("cart", "scout", "two", "reported")])
        code, out, _ = run(FILL, "--free", "two")
        check("a reported scout is over: free", code == 0, "exit %d %s" % (code, out))
        for state in ("landed", "dropped", "taken back"):
            crew_md(shop, [("cart", "ship", "two", state)])
            pointer("two", shop, "cart")
            code, out, _ = run(FILL, "--free", "two")
            check("task %s, pointer still there: free" % state, code == 0, "exit %d %s" % (code, out))
        crew_md(tally, [("flag", "ship", "one", "working")])
        crew_md(shop, [("cart", "ship", "one", "working")])
        code, out, _ = run(FILL, "--free", "one")
        check("two open tasks in two projects (a state that must not be): both are named", code == 1 and "2 open task(s)" in out and "flag in tally" in out and "cart in shop" in out, out)
        crew_md(shop, [("cart", "ship", "two", "sent")])

        side = os.path.join(work, "side")
        crew_md(side, [("extra", "ship", "three", "working")])
        code, out, _ = run(FILL, "--free", "three")
        check("a task in a repo that is not registered is not seen without --repo", code == 0, out)
        code, out, _ = run(FILL, "--free", "three", "--repo", side)
        check("with --repo it is: exit 1, the folder name as project", code == 1 and "extra in side (working)" in out, "exit %d %s" % (code, out))
        pointer("three", side, "extra")
        code, out, _ = run(FILL, "--free", "three")
        check("and the pointer finds it without --repo", code == 1 and "extra in side (working)" in out, "exit %d %s" % (code, out))

        pointer("three", os.path.join(work, "deleted"), "lost")
        code, out, _ = run(FILL, "--free", "three")
        print(out)
        check("a pointer into a repo that is gone: exit 5, cannot tell", code == 5 and out.startswith("cannot tell whether three is free"), "exit %d %s" % (code, out))
        code, out, _ = run(FILL)
        check("the table shows ? for that crewmate", any(r[0] == "three" and r[3:] == ["?", "?"] for r in table_rows(out)), out)
        pointer("three", tally, "no-such-task")
        code, out, _ = run(FILL, "--free", "three")
        check("a pointer to a task its repo does not list: exit 5", code == 5 and "does not list" in out, "exit %d %s" % (code, out))
        write(os.path.join(config, "firstclaude", "crew", "three.json"), "{not json")
        code, out, err = run(FILL, "--free", "three")
        check("a damaged pointer: exit 5, no traceback", code == 5 and "Traceback" not in err, "exit %d %s %s" % (code, out, err))
        os.remove(os.path.join(config, "firstclaude", "crew", "three.json"))
        code, out, _ = run(FILL, "--free", "one|two")
        check("a name with a |: usage error, exit 2", code == 2, "exit %d %s" % (code, out))
        code, out, _ = run(FILL, "--free", "one", "--name", "one")
        check("--free with --name: usage error, exit 2", code == 2, "exit %d" % code)
        pointer("two", shop, "cart")

        print("-- fc_after_compact.py: a crewmate working in another project")
        event = {"session_id": "s-two", "hook_event_name": "SessionStart", "source": "compact", "cwd": tally}
        code, out, err = run(HOOK, stdin=json.dumps(event), cwd=tally)
        print(out)
        check("crewmate two, whose terminal sits in tally, gets the brief of its task in shop", code == 0 and err == "" and ("Read this brief again from the top: " + brief_cart) in out, "exit %d %s %s" % (code, out, err))
        check("it names the task, the first mate from shop's crew.md and the worktree of shop", "task cart" in out and "of mate," in out and "mate-old" not in out and ('git -C "%s-fc-cart" status' % shop) in out, out)
        check("nothing of tally is in it", "flag" not in out and os.path.join(tally, ".firstclaude") not in out, out)
        code, out, _ = run(HOOK, stdin=json.dumps(dict(event, session_id="s-one")), cwd=shop)
        check("crewmate one, sitting in shop, gets tally's brief", os.path.join(tally, ".firstclaude", "briefs", "flag.md") in out and "cart" not in out, out)
        code, out, _ = run(HOOK, stdin=json.dumps(dict(event, session_id="s-three")), cwd=home)
        check("a crewmate without a task: nothing", code == 0 and out == "", out)
        code, out, _ = run(HOOK, stdin=json.dumps(dict(event, session_id="s-mate")), cwd=home)
        check("the first mate itself: nothing", code == 0 and out == "", out)
        code, out, _ = run(HOOK, stdin=json.dumps(event), cwd=tally, config_dir=empty)
        check("the pointers are read from CLAUDE_CONFIG_DIR: another config dir gives nothing", code == 0 and out == "", out)

        print("-- fc_digest.py: the global crew")
        start = {"hook_event_name": "SessionStart", "source": "startup"}
        code, out, err = run(DIGEST, stdin=json.dumps(dict(start, session_id="s-three", cwd=tally)), cwd=tally)
        check("a crewmate of the global table, idle, starting inside a project: no take-over line", code == 0 and out == "" and err == "", out)
        write(os.path.join(config, "sessions", "9.json"), json.dumps({"sessionId": "s-guest", "name": "guest"}))
        code, out, _ = run(DIGEST, stdin=json.dumps(dict(start, session_id="s-guest", cwd=tally)), cwd=tally)
        check("a session that is in no Crew table still gets the take-over line", "first mate is mate" in out, out)
        code, out, _ = run(DIGEST, stdin=json.dumps(dict(start, session_id="s-mate", cwd=home)), cwd=home)
        check("the first mate outside: a part per project, and the full crewmate named once", "Project tally" in out and "Project shop" in out and out.count("one is 72% full (at or above fresh-at).") == 1, out)
        code, out, _ = run(DIGEST, stdin=json.dumps(dict(start, session_id="s-mate", cwd=tally)), cwd=tally)
        check("the first mate inside a project without a Crew table: its digest names the full crewmate from the global table", out.startswith("firstclaude digest:") and "one is 72% full" in out, out)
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
