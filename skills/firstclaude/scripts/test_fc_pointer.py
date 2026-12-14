#!/usr/bin/env python3
"""test_fc_pointer.py - a launch and a dispatch leave a correct pointer, with no hand-written file.
Run: python test_fc_pointer.py

Two made-up project folders and a registry under a temp CLAUDE_CONFIG_DIR. Part 1
runs fc_pointer.py as its own process (the dispatch to a terminal the user
opened). Part 2 calls fc_launch.py's spawn, relaunch and stop with the launcher's
stand-in: no terminal is opened and no claude runs; the one real process is a
sleeping Python child behind the check-in wrapper. Part 3 feeds the pointers the
scripts wrote to fc_after_compact.py and fc_fill.py. The real ~/.claude is never
read or written.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
POINTER = os.path.join(HERE, "fc_pointer.py")
FILL = os.path.join(HERE, "fc_fill.py")
HOOK = os.path.join(HERE, "fc_after_compact.py")
LAUNCH = os.path.join(HERE, "fc_launch.py")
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


def crew_md(repo, tasks, first_mate="mate"):
    stamp = time.strftime("%Y-%m-%d %H:%M")
    lines = ["First mate: %s [aa11]" % first_mate, "", "# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    lines += ["| %s | %s | %s | - | - | %s | %s | |" % (slug, kind, mate, state, stamp) for slug, kind, mate, state in tasks]
    lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "", "# History", ""]
    write(os.path.join(repo, ".firstclaude", "crew.md"), "\n".join(lines) + "\n")


def same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def spaced_names():
    """A crewmate and a first mate named as ListAgents shows them: the pointer round trip through
    fc_pointer.py, the after-compaction hook and fc_fill.py; a pointer under an old plain name still found."""
    mate = "/firstclaude crew orchestration"
    name = "dev terminal 2"
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        repo = os.path.join(tmp, "work", "shop")
        crew_dir = os.path.join(config, "firstclaude", "crew")
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config)
        env["HOME"] = env["USERPROFILE"] = os.path.join(tmp, "empty home")
        env.pop("HOMEDRIVE", None)
        env.pop("HOMEPATH", None)
        crew_md(repo, [("cart", "ship", name, "working"), ("old", "ship", "old-mate", "working")], first_mate=mate)
        for slug in ("cart", "old"):
            write(os.path.join(repo, ".firstclaude", "briefs", slug + ".md"), "# %s\n" % slug)

        def run(script, *args, stdin=None):
            proc = subprocess.run([sys.executable, script] + list(args), input=(stdin or "").encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out

        def hook(session_name):
            event = {"hook_event_name": "SessionStart", "source": "compact", "cwd": repo, "session_id": "none", "session_name": session_name}
            return run(HOOK, stdin=json.dumps(event))[2]

        code, data, out = run(POINTER, "set", "--name", name, "--repo", repo, "--slug", "cart")
        path = data.get("path", "")
        on = {}
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                on = json.load(fh)
        check("set --name '%s': exit 0, one file inside crew/, the full name and the first mate '%s' inside it" % (name, mate),
              code == 0 and same(os.path.dirname(path), crew_dir) and on.get("name") == name and on.get("first_mate") == mate, out)
        out = hook(name)
        check("the after-compaction hook finds it by the session name and names the first mate", ("You are crewmate %s of %s, working on task cart" % (name, mate)) in out, out)
        code, data, out = run(POINTER, "show", "--name", name)
        check("show --name '%s': exit 0, the pointer" % name, code == 0 and (data.get("pointer") or {}).get("slug") == "cart", out)
        code, _, out = run(FILL, "--free", name)
        check("fc_fill.py --free '%s': exit 1, it holds cart" % name, code == 1 and "cart" in out, out)

        write(os.path.join(crew_dir, "old-mate.json"), json.dumps({"name": "old-mate", "repo": repo, "slug": "old",
                                                                    "brief": os.path.join(repo, ".firstclaude", "briefs", "old.md"), "worktree": "", "first_mate": mate, "time": "2026-12-01 10:00"}))
        code, data, out = run(POINTER, "show", "--name", "old-mate")
        check("a pointer written under the old rule, crew/old-mate.json, is still found by show", code == 0 and (data.get("pointer") or {}).get("slug") == "old" and same(data.get("path", ""), os.path.join(crew_dir, "old-mate.json")), out)
        check("and by the after-compaction hook", "You are crewmate old-mate of %s, working on task old" % mate in hook("old-mate"), "")

        code, data, out = run(POINTER, "set", "--name", "../x", "--repo", repo, "--slug", "cart", "--force")
        check("a path-like name '../x' stays inside crew/", same(os.path.dirname(data.get("path", "") or tmp), crew_dir) or code != 0, out)
        run(POINTER, "clear", "--name", "../x", "--force")
        for bad, label, word in (("dev\nterminal", "a line break", "line break"), ("a|b", "a |", "|"),
                                 ("C:/Program Files/Git" + mate, "the path Git Bash makes of a leading /", "MSYS_NO_PATHCONV=1")):
            before = sorted(os.listdir(crew_dir))
            code, data, out = run(POINTER, "set", "--name", bad, "--repo", repo, "--slug", "cart")
            check("set --name with %s: exit 2, the error names %s, nothing written" % (label, word), code == 2 and word in data.get("error", "") and sorted(os.listdir(crew_dir)) == before, out)
        code, data, out = run(POINTER, "clear", "--name", name, "--slug", "cart", "--repo", repo)
        check("clear --name '%s': its file removed, the old-mate one kept" % name, code == 0 and data.get("cleared") is True and sorted(os.listdir(crew_dir)) == ["old-mate.json"], out)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        home = os.path.join(tmp, "mate home")
        work = os.path.join(tmp, "work")
        os.makedirs(home)
        os.environ["CLAUDE_CONFIG_DIR"] = config
        # a launch cap, so the launches below are not refused for want of one (test_fc_launch_cap.py tests the cap)
        write(os.path.join(config, "firstclaude", "crew.md"), "# Crew\n\nLaunch up to 20\n")
        env = dict(os.environ)
        env["HOME"] = env["USERPROFILE"] = os.path.join(tmp, "empty home")
        env.pop("HOMEDRIVE", None)
        env.pop("HOMEPATH", None)
        crew_dir = os.path.join(config, "firstclaude", "crew")

        def run(script, *args, cwd=None, stdin=None):
            proc = subprocess.run([sys.executable, script] + list(args), input=(stdin or "").encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd or home)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out, proc.stderr.decode("utf-8", "replace").strip()

        def on_disk(name):
            path = os.path.join(crew_dir, name + ".json")
            if not os.path.isfile(path):
                return None
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)

        tally = os.path.join(work, "tally")
        shop = os.path.join(work, "shop")
        for path, name in ((tally, "tally"), (shop, "shop")):
            os.makedirs(os.path.join(path, ".git"))
            code, _, out, _ = run(PROJECTS, "add", "--path", path, "--name", name)
            if code != 0:
                raise RuntimeError("could not register %s: %s" % (name, out))
        crew_md(tally, [("flag", "ship", "one", "sent")])
        crew_md(shop, [("cart", "ship", "two", "sent")], first_mate="mate-2")
        brief_flag = os.path.join(tally, ".firstclaude", "briefs", "flag.md")
        write(brief_flag, "# flag\n")
        write(os.path.join(shop, ".firstclaude", "briefs", "cart.md"), "# cart\n")
        write(os.path.join(shop, ".firstclaude", "briefs", "prices.md"), "# prices\n")
        wt_flag = os.path.join(work, "tally-fc-flag")
        os.makedirs(wt_flag)

        print("-- part 1: fc_pointer.py, the dispatch to a terminal the user opened")
        code, data, out, err = run(POINTER, "set", "--name", "one", "--repo", tally, "--slug", "flag", "--worktree", wt_flag)
        print(out)
        pointer = on_disk("one") or {}
        check("set: exit 0, one JSON line, written true", code == 0 and err == "" and data.get("written") is True and "\n" not in out, "exit %d %s %s" % (code, out, err))
        check("the file is <config dir>/firstclaude/crew/<name>.json", os.path.isfile(os.path.join(crew_dir, "one.json")) and same(data.get("path", ""), os.path.join(crew_dir, "one.json")))
        check("it holds name, repo, slug, brief, worktree, first_mate and time", sorted(pointer) == ["brief", "first_mate", "name", "repo", "slug", "time", "worktree"] and pointer["name"] == "one" and pointer["slug"] == "flag" and same(pointer["repo"], tally) and same(pointer["worktree"], wt_flag), pointer)
        check("the brief defaults to <repo>/.firstclaude/briefs/<slug>.md, absolute", same(pointer.get("brief", ""), brief_flag) and os.path.isabs(pointer.get("brief", "")), pointer.get("brief"))
        check("first_mate is read from the repo's crew.md", pointer.get("first_mate") == "mate", pointer.get("first_mate"))
        check("the time is local, YYYY-MM-DD HH:MM", len(pointer.get("time", "")) == 16 and pointer["time"][:10] == time.strftime("%Y-%m-%d"), pointer.get("time"))
        check("no temp file is left beside it", sorted(os.listdir(crew_dir)) == ["one.json"], os.listdir(crew_dir))
        check("the row is already sent: no note", data.get("task") == "held" and "note" not in data, out)

        code, data, out, _ = run(POINTER, "set", "--name", "one", "--repo", tally, "--slug", "flag")
        check("the same task again: rewritten, exit 0 (a scout without a worktree: empty)", code == 0 and data.get("replaced") is True and on_disk("one")["worktree"] == "", out)
        run(POINTER, "set", "--name", "one", "--repo", tally, "--slug", "flag", "--worktree", wt_flag)

        code, data, out, _ = run(POINTER, "set", "--name", "one", "--repo", shop, "--slug", "prices")
        print(out)
        check("a second open task for the same crewmate: exit 7, naming the task and its project", code == 7 and "flag" in data.get("error", "") and "tally" in data["error"], out)
        check("and the pointer still names the first task", on_disk("one")["slug"] == "flag")
        code, data, out, _ = run(POINTER, "set", "--name", "one", "--repo", shop, "--slug", "prices", "--force")
        check("--force does not override an open task", code == 7 and on_disk("one")["slug"] == "flag", out)

        code, data, out, _ = run(POINTER, "set", "--name", "two", "--repo", tally, "--slug", "flag")
        check("no pointer, but a Tasks row in another project names the crewmate: exit 7 by the free check", code == 7 and "cart in shop" in data.get("error", "") and on_disk("two") is None, out)
        code, data, out, _ = run(POINTER, "set", "--name", "two", "--repo", shop, "--slug", "cart")
        check("its own task, already sent in its table, is not counted against it", code == 0 and on_disk("two")["slug"] == "cart" and on_disk("two")["first_mate"] == "mate-2", out)

        code, data, out, _ = run(POINTER, "set", "--name", "three", "--repo", shop, "--slug", "prices")
        check("a task not yet in the Tasks table: written, with a note to set its row", code == 0 and data.get("task") == "unlisted" and "does not list" in data.get("note", ""), out)
        for bad, label in ((("--name", "x|y", "--repo", shop, "--slug", "prices"), "a name with a |"), (("--name", "x", "--repo", shop, "--slug", "../p"), "a bad slug"),
                           (("--name", "x", "--repo", os.path.join(work, "nope"), "--slug", "prices"), "a repo that is not there"), (("--name", "x", "--repo", shop, "--slug", "no-brief"), "a missing brief"),
                           (("--name", "x", "--repo", shop, "--slug", "prices", "--worktree", os.path.join(work, "nope")), "a missing worktree")):
            code, data, out, _ = run(POINTER, "set", *bad)
            check("set with %s: exit 2, nothing written" % label, code == 2 and on_disk("x") is None, out)

        code, data, out, _ = run(POINTER, "show", "--name", "one")
        check("show: the pointer and whether its task is still held", code == 0 and data["pointer"]["slug"] == "flag" and data.get("task") == "held", out)
        code, data, out, _ = run(POINTER, "show", "--name", "nobody")
        check("show without a pointer: exit 1", code == 1 and data.get("pointer") is None, out)

        code, data, out, _ = run(POINTER, "clear", "--name", "one", "--slug", "cart", "--repo", shop)
        check("clear --slug of another task: exit 7, nothing removed", code == 7 and on_disk("one") is not None, out)
        code, data, out, _ = run(POINTER, "clear", "--name", "one", "--slug", "flag", "--repo", shop)
        check("clear with the right slug but another repo: exit 7, nothing removed", code == 7 and on_disk("one") is not None, out)
        crew_md(tally, [("flag", "ship", "one", "landed")])
        code, data, out, _ = run(POINTER, "set", "--name", "one", "--repo", shop, "--slug", "prices")
        check("once the first task has landed, the next set replaces the stale pointer without a word", code == 0 and on_disk("one")["slug"] == "prices" and same(on_disk("one")["repo"], shop), out)
        code, data, out, _ = run(POINTER, "clear", "--name", "one", "--slug", "flag", "--repo", tally)
        check("a late clear for the landed task leaves the next task's pointer alone", code == 7 and on_disk("one")["slug"] == "prices", out)
        code, data, out, _ = run(POINTER, "clear", "--name", "one", "--slug", "prices", "--repo", shop)
        print(out)
        check("clear at the task's end: exit 0, cleared true, the file is gone", code == 0 and data.get("cleared") is True and on_disk("one") is None, out)
        code, data, out, _ = run(POINTER, "clear", "--name", "one")
        check("clear again: exit 0, cleared false", code == 0 and data.get("cleared") is False, out)

        write(os.path.join(crew_dir, "four.json"), "{not json")
        code, data, out, _ = run(POINTER, "set", "--name", "four", "--repo", shop, "--slug", "prices")
        check("a present pointer that cannot be read: exit 5, left as it is", code == 5 and open(os.path.join(crew_dir, "four.json")).read() == "{not json", out)
        code, data, out, _ = run(POINTER, "set", "--name", "four", "--repo", shop, "--slug", "prices", "--force")
        check("--force replaces it", code == 0 and on_disk("four")["slug"] == "prices", out)
        write(os.path.join(crew_dir, "five.json"), json.dumps({"repo": os.path.join(work, "deleted"), "slug": "lost", "brief": "x"}))
        code, data, out, _ = run(POINTER, "set", "--name", "five", "--repo", shop, "--slug", "prices")
        check("a present pointer into a repo that is gone: exit 5, with the clear command in the line", code == 5 and "fc_pointer.py clear --name five" in data.get("error", ""), out)
        code, data, out, _ = run(POINTER, "clear", "--name", "five")
        check("clear without --slug removes it", code == 0 and data.get("cleared") is True and on_disk("five") is None, out)
        six = os.path.join(crew_dir, "six.json")
        write(six, "{not json")
        code, data, out, _ = run(POINTER, "set", "--name", "six", "--repo", shop, "--slug", "prices")
        check("set on an unreadable pointer names the clear command with --force", code == 5 and "fc_pointer.py clear --name six --force" in data.get("error", ""), out)
        for args, label in ((("clear", "--name", "six"), "clear"), (("clear", "--name", "six", "--slug", "prices", "--repo", shop), "clear --slug")):
            code, data, out, _ = run(POINTER, *args)
            check("%s on a pointer that cannot be read: exit 5, the file left as it is, --force named" % label, code == 5 and open(six).read() == "{not json" and "--force" in data.get("error", ""), out)
        code, data, out, _ = run(POINTER, "clear", "--name", "six", "--force")
        check("clear --force removes the unreadable pointer and says so", code == 0 and data.get("cleared") is True and not os.path.exists(six) and "could not be read" in data.get("note", ""), out)
        for name in ("two", "three", "four"):
            run(POINTER, "clear", "--name", name)

        sys.path.insert(0, os.path.dirname(POINTER))
        import fc_pointer  # type: ignore[import-not-found]

        seven = os.path.join(crew_dir, "seven.json")
        write(seven, json.dumps({"name": "seven", "repo": shop, "slug": "old", "brief": "x"}))
        before = open(seven, "rb").read()
        real_replace, real_sleep = fc_pointer.os.replace, fc_pointer.time.sleep

        def failing_replace(src, dst):
            raise OSError(13, "denied")

        fc_pointer.os.replace = failing_replace
        fc_pointer.time.sleep = lambda seconds: None
        try:
            failed = False
            try:
                fc_pointer.write("seven", shop, "new", os.path.join(shop, "brief.md"))
            except OSError:
                failed = True
        finally:
            fc_pointer.os.replace, fc_pointer.time.sleep = real_replace, real_sleep
        check("a pointer write whose rename fails: an error, the old pointer byte for byte as it was", failed and open(seven, "rb").read() == before, str(failed))
        os.remove(seven)
        for name in [n for n in os.listdir(crew_dir) if n.endswith(".tmp")]:
            os.remove(os.path.join(crew_dir, name))

        print("-- part 2: fc_launch.py spawn, relaunch and stop (stand-in process, no terminal)")
        sys.path.insert(0, HERE)
        import fc_launch as fc

        state = os.path.join(tally, ".firstclaude")
        wt_docs = os.path.join(work, "tally-fc-docs")
        os.makedirs(wt_docs)
        brief_docs = os.path.join(state, "briefs", "docs.md")
        write(brief_docs, "# docs\n")
        sleeper = '"%s" -c "import time; time.sleep(60)"' % sys.executable
        wrappers = []

        def headless(terminal, argv, inner, worktree):
            wrappers.append(subprocess.Popen(inner, cwd=worktree, env=env))
            return None

        options = dict(command=sleeper, platform="linux", which=lambda name: {"xterm": "xterm"}.get(name), env={"DISPLAY": ":0"}, opener=headless)

        def refused(label, code, call):
            try:
                call()
            except fc.LaunchError as error:
                check(label, error.code == code, "exit %d: %s" % (error.code, error.message[:120]))
                return error.message
            check(label, False, "no refusal")
            return ""

        try:
            fc.spawn(state, "nope", wt_docs, brief_docs, platform="linux", which=lambda name: None, env={}, opener=headless)
        except fc.LaunchError:
            pass
        check("a launch that opens no terminal writes no pointer", on_disk("fc-nope") is None)

        result = fc.spawn(state, "docs", wt_docs, brief_docs, **options)
        pointer = on_disk("fc-docs") or {}
        print(json.dumps(pointer, sort_keys=True))
        check("spawn: launched, and the result names the pointer it wrote", result["launched"] is True and same(result.get("pointer") or "", os.path.join(crew_dir, "fc-docs.json")), json.dumps(result)[:200])
        check("the pointer is under the crewmate's name fc-<slug>, with name, repo, slug, brief, worktree", pointer.get("name") == "fc-docs" and pointer.get("slug") == "docs" and same(pointer.get("repo", ""), tally) and same(pointer.get("brief", ""), brief_docs) and same(pointer.get("worktree", ""), wt_docs), pointer)
        check("first_mate from the repo's crew.md, and the time", pointer.get("first_mate") == "mate" and len(pointer.get("time", "")) == 16, pointer)
        check("no temp file is left", all(name.endswith(".json") for name in os.listdir(crew_dir)), os.listdir(crew_dir))

        before = open(os.path.join(crew_dir, "fc-docs.json"), encoding="utf-8").read()
        again = fc.relaunch(state, "docs", platform="linux", which=options["which"], env=options["env"], opener=headless)
        pointer = on_disk("fc-docs") or {}
        check("relaunch (a stop, then a spawn) keeps the pointer: same task, same brief", again["launched"] is True and again["stopped_first"] is True and pointer.get("slug") == "docs" and same(pointer.get("brief", ""), brief_docs), json.dumps(again)[:200])
        check("the relaunched session is alive", fc.status(state, "docs")["state"] == "alive")
        del before

        state_shop = os.path.join(shop, ".firstclaude")
        wt_other = os.path.join(work, "shop-fc-docs")
        os.makedirs(wt_other)
        brief_other = os.path.join(state_shop, "briefs", "docs.md")
        write(brief_other, "# docs in shop\n")
        crew_md(tally, [("docs", "ship", "fc-docs", "working")])
        message = refused("the same slug in another project while the first is open: exit 8", fc.EXIT_POINTER, lambda: fc.spawn(state_shop, "docs", wt_other, brief_other, **options))
        check("the refusal names the task and its project, and nothing was launched", "docs in tally" in message and "nothing was launched" in message and fc.read_record(state_shop, "docs") is None and len(wrappers) == 2, message)
        done = subprocess.run([sys.executable, LAUNCH, "spawn", "--repo", shop, "--slug", "docs", "--worktree", wt_other, "--brief", brief_other, "--command", sleeper], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
        line = json.loads(done.stdout.decode("utf-8"))
        check("cli: the same refusal is exit 8 with launched false", done.returncode == 8 and line["launched"] is False and line["exit"] == 8, done.stdout.decode("utf-8").strip())
        check("the first task's pointer is untouched", same(on_disk("fc-docs")["repo"], tally))

        stopped = fc.stop(state, "docs")
        check("stop without the flag (it may be a stop before a relaunch): the pointer stays", stopped["stopped"] is True and "pointer_cleared" not in stopped and on_disk("fc-docs") is not None, json.dumps(stopped)[:160])
        again = fc.relaunch(state, "docs", platform="linux", which=options["which"], env=options["env"], opener=headless)
        check("a relaunch after that stop still finds its pointer", again["launched"] is True and on_disk("fc-docs")["slug"] == "docs")
        done = subprocess.run([sys.executable, LAUNCH, "stop", "--repo", tally, "--slug", "docs", "--clear-pointer"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=home)
        line = json.loads(done.stdout.decode("utf-8"))
        print(done.stdout.decode("utf-8").strip())
        check("cli: stop --clear-pointer at the task's end ends the session and removes the pointer", done.returncode == 0 and line["stopped"] is True and line["pointer_cleared"] is True and on_disk("fc-docs") is None, done.stdout.decode("utf-8").strip())
        stopped = fc.stop(state, "docs", clear=True)
        check("stop --clear-pointer on a session already gone: no error, nothing to clear", stopped["stopped"] is False and stopped["pointer_cleared"] is False, json.dumps(stopped))

        crew_md(tally, [("docs", "ship", "fc-docs", "landed")])
        result = fc.spawn(state_shop, "docs", wt_other, brief_other, **options)
        check("once it has landed, the same slug launches in the other project and the pointer names that one", result["launched"] is True and same(on_disk("fc-docs")["repo"], shop) and on_disk("fc-docs")["first_mate"] == "mate-2", json.dumps(result)[:160])
        write(os.path.join(crew_dir, "fc-late.json"), json.dumps({"repo": shop, "slug": "other-task", "brief": "x"}))
        stopped = fc.stop(state_shop, "docs", clear=True)
        check("stop --clear-pointer removes only its own crewmate's pointer", stopped["pointer_cleared"] is True and on_disk("fc-docs") is None and on_disk("fc-late") is not None, json.dumps(stopped)[:160])
        os.remove(os.path.join(crew_dir, "fc-late.json"))

        odd = os.path.join(tmp, "odd-state")
        result = fc.spawn(odd, "loose", wt_docs, brief_docs, **options)
        check("a state dir that is not a repo's .firstclaude: launched, no pointer, and the result says why", result["launched"] is True and result["pointer"] is None and "pointer_note" in result and on_disk("fc-loose") is None, json.dumps(result)[:200])
        fc.stop(odd, "loose")
        for wrapper in wrappers:
            try:
                wrapper.wait(timeout=15)
            except subprocess.TimeoutExpired:
                wrapper.kill()

        print("-- part 3: the pointers the scripts wrote, read by the hook and the free check")
        crew_md(tally, [("flag", "ship", "one", "working"), ("docs", "ship", "fc-docs", "working")])
        write(os.path.join(config, "sessions", "1.json"), json.dumps({"sessionId": "s-one", "name": "one"}))
        write(os.path.join(config, "sessions", "2.json"), json.dumps({"sessionId": "s-docs", "name": "fc-docs"}))
        code, data, out, _ = run(POINTER, "set", "--name", "one", "--repo", tally, "--slug", "flag", "--worktree", wt_flag)
        result = fc.spawn(state, "docs", wt_docs, brief_docs, **options)
        event = {"hook_event_name": "SessionStart", "source": "compact", "cwd": shop}
        code, _, out, err = run(HOOK, stdin=json.dumps(dict(event, session_id="s-one")), cwd=shop)
        check("after a compaction the dispatched crewmate is told its brief from the pointer fc_pointer.py wrote", code == 0 and err == "" and ("Read this brief again from the top: " + on_disk("one")["brief"]) in out and "task flag" in out and "of mate," in out, out)
        code, _, out, err = run(HOOK, stdin=json.dumps(dict(event, session_id="s-docs")), cwd=wt_docs)
        check("and the launched crewmate from the pointer spawn wrote", code == 0 and ("Read this brief again from the top: " + on_disk("fc-docs")["brief"]) in out and "crewmate fc-docs" in out and ('git -C "%s" status' % on_disk("fc-docs")["worktree"]) in out, out)
        code, _, out, _ = run(FILL, "--free", "one")
        check("fc_fill.py --free sees the dispatched crewmate as busy", code == 1 and "flag in tally (working)" in out, out)
        fc.stop(state, "docs", clear=True)
        code, data, out, _ = run(POINTER, "clear", "--name", "one", "--slug", "flag", "--repo", tally)
        crew_md(tally, [("flag", "ship", "one", "landed"), ("docs", "ship", "fc-docs", "landed")])
        code, _, out, _ = run(FILL, "--free", "one")
        check("and as free once the task has landed and the pointer is cleared", code == 0, out)
        check("at the end no pointer is left", os.listdir(crew_dir) == [], os.listdir(crew_dir))
        wrappers[-1].wait(timeout=15)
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
