#!/usr/bin/env python3
"""test_fc_launch_cap.py - spawn keeps to "Launch up to" and writes the Crew row. Run: python test_fc_launch_cap.py

Three made-up git repos set up by fc_init.py under a temp folder and a temp
CLAUDE_CONFIG_DIR: two registered ones that share the global crew, one with a
crew of its own. fc_launch.py's spawn, relaunch and stop run with the
launcher's stand-in, as in test_fc_pointer.py: no terminal is opened and no
claude runs; the one real process per launch is a sleeping Python child behind
the check-in wrapper. The real ~/.claude is never read or written.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LAUNCH = os.path.join(HERE, "fc_launch.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def g(cwd, *args):
    done = subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), done.stderr.decode("utf-8", "replace")))


def main():
    if not shutil.which("git"):
        print("FAIL  git is not on PATH; this test needs it")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        os.environ["CLAUDE_CONFIG_DIR"] = config
        env = dict(os.environ)
        env["HOME"] = env["USERPROFILE"] = os.path.join(tmp, "empty home")
        env.pop("HOMEDRIVE", None)
        env.pop("HOMEPATH", None)

        def run(script, *args):
            done = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
            out = done.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return done.returncode, data, out

        def repo(name, *init_args):
            path = os.path.join(tmp, name)
            os.makedirs(path)
            g(path, "init", "-q", "-b", "main")
            with open(os.path.join(path, "a.txt"), "w") as fh:
                fh.write("a\n")
            g(path, "add", "a.txt")
            g(path, "commit", "-q", "-m", "first")
            code, _, out = run("fc_init.py", "--repo", path, "--first-mate", "mate", *init_args)
            if code != 0:
                raise RuntimeError(out)
            return path

        tally = repo("tally", "--crew", "global")
        shop = repo("shop", "--crew", "global")
        solo = repo("solo", "--crew", "local", "--launch-up-to", "1")
        run("fc_projects.py", "add", "--path", tally, "--name", "tally")
        run("fc_projects.py", "add", "--path", shop, "--name", "shop")
        global_crew = os.path.join(config, "firstclaude", "crew.md")

        sys.path.insert(0, HERE)
        import fc_launch as fc  # type: ignore[import-not-found]

        sleeper = '"%s" -c "import time; time.sleep(60)"' % sys.executable
        wrappers = []

        def headless(terminal, argv, inner, worktree):
            wrappers.append(subprocess.Popen(inner, cwd=worktree, env=env))
            return None

        options = dict(command=sleeper, platform="linux", which=lambda name: {"xterm": "xterm"}.get(name), env={"DISPLAY": ":0"}, opener=headless)

        def task(where, slug):
            worktree = os.path.join(tmp, "%s-fc-%s" % (os.path.basename(where), slug))
            os.makedirs(worktree, exist_ok=True)
            brief = os.path.join(where, ".firstclaude", "briefs", slug + ".md")
            with open(brief, "w") as fh:
                fh.write("# %s\n" % slug)
            return os.path.join(where, ".firstclaude"), worktree, brief

        def refused(label, call):
            try:
                call()
            except fc.LaunchError as error:
                check(label, error.code == fc.EXIT_CAP, "exit %d: %s" % (error.code, error.message[:200]))
                return error.message
            check(label, False, "no refusal")
            return ""

        def crew_rows(path):
            import fc_crew  # type: ignore[import-not-found]

            return {row["crewmate"]: row for row in fc_crew.load(path)[2]}

        print("-- no cap yet")
        state, wt_a, brief_a = task(tally, "a")
        message = refused("no Launch up to line: exit 9", lambda: fc.spawn(state, "a", wt_a, brief_a, **options))
        check("the line says how to set one and names --allow-once; nothing was launched", "fc_crew.py set-cap" in message and "--allow-once" in message and "nothing was launched" in message and fc.read_record(state, "a") is None and wrappers == [], message)
        done = subprocess.run([sys.executable, LAUNCH, "spawn", "--repo", tally, "--slug", "a", "--worktree", wt_a, "--brief", brief_a, "--command", sleeper], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
        line = json.loads(done.stdout.decode("utf-8"))
        check("cli: exit 9, launched false, one JSON line", done.returncode == 9 and line["launched"] is False and line["exit"] == 9, done.stdout.decode("utf-8").strip())
        result = fc.spawn(state, "a", wt_a, brief_a, allow_once=True, **options)
        check("--allow-once on the user's word: launched, and the result says so", result["launched"] is True and result["cap"].get("allowed_once") is True, json.dumps(result)[:300])
        rows = crew_rows(global_crew)
        check("the launch wrote the crewmate's Crew row, Opened launched, in the global crew file", result["crew_row"] and fc.crew_modules()[1].same_path(result["crew_row"], global_crew) and rows.get("fc-a", {}).get("opened") == "launched", str(rows))
        check("the repo's crew.md (no Crew table) is left alone", "| Crewmate | Ref |" not in open(os.path.join(tally, ".firstclaude", "crew.md")).read())

        print("-- Launch up to 1 across the registered projects")
        code, _, out = run("fc_crew.py", "set-cap", "1")
        check("fc_crew.py set-cap 1", code == 0, out)
        state_b, wt_b, brief_b = task(shop, "b")
        message = refused("a second launch in another project while fc-a lives: exit 9", lambda: fc.spawn(state_b, "b", wt_b, brief_b, **options))
        check("the line says how many are alive and which", "1 launched crewmate alive (fc-a (a))" in message and "Launch up to 1" in message and fc.read_record(state_b, "b") is None, message)
        refused("--allow-once does not pass a cap that is set", lambda: fc.spawn(state_b, "b", wt_b, brief_b, allow_once=True, **options))
        again = fc.relaunch(state, "a", platform="linux", which=options["which"], env=options["env"], opener=headless)
        check("a relaunch of fc-a at the cap: its own slug does not count", again["launched"] is True and again["cap"] == {"replaces": "a"}, json.dumps(again)[:200])
        rows = crew_rows(global_crew)
        check("the relaunch keeps one Crew row for fc-a", list(rows).count("fc-a") == 1 and rows["fc-a"]["opened"] == "launched", str(rows))
        fc.stop(state, "a")
        code, _, out = run("fc_crew.py", "add", "--name", "fc-b", "--ref", "bb22", "--opened", "user", "--tasks-done", "3")
        result = fc.spawn(state_b, "b", wt_b, brief_b, **options)
        rows = crew_rows(global_crew)
        check("fc-a stopped: fc-b launches", result["launched"] is True and result["cap"] == {"cap": 1, "cap_file": global_crew, "alive": 0}, json.dumps(result)[:300])
        check("a row that was there gets Opened launched and keeps its other cells", rows["fc-b"]["opened"] == "launched" and rows["fc-b"]["ref"] == "bb22" and rows["fc-b"]["tasks done"] == "3", str(rows))
        message = refused("a relaunch of the stopped fc-a while fc-b holds Launch up to 1: exit 9, it counts like a spawn", lambda: fc.relaunch(state, "a", platform="linux", which=options["which"], env=options["env"], opener=headless))
        check("the refusal names fc-b; fc-a is not started, fc-b still runs", "fc-b (b)" in message and fc.status(state, "a")["state"] == "gone" and fc.status(state_b, "b")["state"] == "alive", message)

        print("-- a repo with a crew of its own")
        state_s, wt_c, brief_c = task(solo, "c")
        global_before = open(global_crew, "rb").read()
        result = fc.spawn(state_s, "c", wt_c, brief_c, **options)
        solo_crew = os.path.join(solo, ".firstclaude", "crew.md")
        check("its own cap counts its own launches only: fc-b alive elsewhere does not block it", result["launched"] is True and fc.crew_modules()[1].same_path(result["cap"]["cap_file"], solo_crew) and result["cap"]["alive"] == 0, json.dumps(result)[:300])
        rows = crew_rows(solo_crew)
        check("the Crew row goes into the repo's own crew.md; the global file is unchanged", rows.get("fc-c", {}).get("opened") == "launched" and open(global_crew, "rb").read() == global_before, str(rows))
        state_s, wt_d, brief_d = task(solo, "d")
        message = refused("a second launch there: exit 9 by its own Launch up to 1", lambda: fc.spawn(state_s, "d", wt_d, brief_d, **options))
        check("the refusal names fc-c and the repo's crew file", "fc-c (c)" in message and solo_crew in message, message)

        print("-- relaunch: every refusal comes before the stop, and it replaces a session the cap already allowed")
        state_s = os.path.join(solo, ".firstclaude")
        code, _, out = run("fc_crew.py", "set-cap", "0", "--repo", solo)
        live = fc.status(state_s, "c")
        try:
            fc.relaunch(state_s, "c", platform="linux", which=lambda name: None, env={}, opener=headless)
            got = None
        except fc.LaunchError as error:
            got = error.code
        after = fc.status(state_s, "c")
        check("a relaunch with no terminal is refused (exit 3) and the live session still runs, same pid", got == fc.EXIT_NO_TERMINAL and after["state"] == "alive" and after["pid"] == live["pid"], "exit %s, %s" % (got, after))
        os.rename(brief_c, brief_c + ".away")
        try:
            fc.relaunch(state_s, "c", **{k: v for k, v in options.items() if k != "command"})
            got = None
        except fc.LaunchError as error:
            got = error.code
        os.rename(brief_c + ".away", brief_c)
        after = fc.status(state_s, "c")
        check("a relaunch whose brief is gone is refused (exit 2) and the session still runs", got == fc.EXIT_BAD_INPUT and after["state"] == "alive" and after["pid"] == live["pid"], "exit %s, %s" % (got, after))
        again = fc.relaunch(state_s, "c", platform="linux", which=options["which"], env=options["env"], opener=headless)
        check("with Launch up to 0, a relaunch of a launched crewmate is not refused: it replaces its own session", again["launched"] is True and again["stopped_first"] is True and again["cap"].get("replaces") == "c", json.dumps(again)[:300])
        fc.stop(state_s, "c")
        refused("a stopped launched crewmate is not relaunched at Launch up to 0: it counts like a spawn", lambda: fc.relaunch(state_s, "c", platform="linux", which=options["which"], env=options["env"], opener=headless))
        refused("a spawn of a new slug there is still refused at Launch up to 0", lambda: fc.spawn(state_s, "d", wt_d, brief_d, **options))
        run("fc_crew.py", "set-cap", "1", "--repo", solo)
        again = fc.relaunch(state_s, "c", platform="linux", which=options["which"], env=options["env"], opener=headless)
        check("with Launch up to 1 and nothing else alive, the stopped one is relaunched, counted like a spawn", again["launched"] is True and again["cap"].get("cap") == 1 and fc.status(state_s, "c")["state"] == "alive", json.dumps(again)[:300])

        print("-- a state dir that is no .firstclaude folder")
        odd = os.path.join(tmp, "odd-state")
        refused("it counts against the global cap too (fc-b alive): exit 9", lambda: fc.spawn(odd, "loose", wt_a, brief_a, **options))
        fc.stop(state_b, "b")

        print("-- a launch in flight (a record without a pid yet)")
        import time as clock

        state_f, wt_f, brief_f = task(tally, "f")
        state_g, wt_g, brief_g = task(tally, "g")
        flight = {"slug": "f", "worktree": wt_f, "brief": brief_f, "name": "fc-f", "pid": None, "child_pid": None, "requested": clock.strftime("%Y-%m-%d %H:%M:%S")}
        fc.write_record(state_f, "f", flight)
        message = refused("a launch that has not checked in yet counts against Launch up to 1: exit 9", lambda: fc.spawn(state_g, "g", wt_g, brief_g, **options))
        check("the refusal names it as in flight", "fc-f (f, launching)" in message, message)
        fc.write_record(state_f, "f", dict(flight, requested=clock.strftime("%Y-%m-%d %H:%M:%S", clock.localtime(clock.time() - 61))))
        result = fc.spawn(state_g, "g", wt_g, brief_g, **options)
        check("a record without a pid older than 60 s does not block for ever", result["launched"] is True and result["cap"]["alive"] == 0, json.dumps(result)[:200])
        fc.write_record(state_f, "f", dict(flight, error="no check-in within 20s"))
        check("a young record that already failed (error set) is not counted", fc.alive_launched(state_f, "zz", every_project=True) == ["fc-g (g)"], str(fc.alive_launched(state_f, "zz", every_project=True)))
        fc.stop(state_g, "g", clear=True)

        print("-- stop --clear-pointer on a record with no pid (a launch that never checked in)")
        fc.pointer_module().write("fc-f", tally, "f", brief_f, wt_f)
        pointer_file = fc.pointer_module().pointer_path("fc-f")
        done = subprocess.run([sys.executable, LAUNCH, "stop", "--repo", tally, "--slug", "f", "--clear-pointer"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
        text = done.stdout.decode("utf-8", "replace").strip()
        line = json.loads(text) if text.startswith("{") else {}
        check("exit 0: nothing to stop, and it says so", done.returncode == 0 and line.get("stopped") is False and "nothing to stop" in line.get("note", ""), text)
        check("the pointer is cleared", line.get("pointer_cleared") is True and not os.path.exists(pointer_file), text)
        done = subprocess.run([sys.executable, LAUNCH, "stop", "--repo", tally, "--slug", "f"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
        check("without --clear-pointer the same record is still exit 6, as before", done.returncode == 6, done.stdout.decode("utf-8", "replace").strip())

        print("-- a stop while the launch is still checking in")
        state_h, wt_h, brief_h = task(tally, "h")
        fc.write_record(state_h, "h", {"slug": "h", "worktree": wt_h, "brief": brief_h, "name": "fc-h", "command": sleeper, "argv": None,
                                       "pid": None, "child_pid": None, "requested": clock.strftime("%Y-%m-%d %H:%M:%S")})
        fc.pointer_module().write("fc-h", tally, "h", brief_h, wt_h)
        done = subprocess.run([sys.executable, LAUNCH, "stop", "--repo", tally, "--slug", "h", "--clear-pointer"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
        text = done.stdout.decode("utf-8", "replace").strip()
        line = json.loads(text) if text.startswith("{") else {}
        check("stop --clear-pointer in flight: exit 0, a stop request written and said so, the pointer cleared", done.returncode == 0 and line.get("stop_requested") is True and "check-in" in line.get("note", "")
              and line.get("pointer_cleared") is True and fc.read_record(state_h, "h").get("stop_requested"), text)
        late = subprocess.run(fc.build_inner_argv(sys.executable, LAUNCH, state_h, "h"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp, timeout=60)
        record_h = fc.read_record(state_h, "h")
        check("the late check-in honours it: the wrapper exits 0 at once, starts nothing, the record is ended, not alive",
              late.returncode == 0 and record_h.get("ended") and not record_h.get("child_pid") and fc.status(state_h, "h")["state"] == "gone" and "fc-h (h" not in " ".join(fc.alive_launched(state_h, "zz", every_project=True)),
              "exit %d %s %s" % (late.returncode, late.stdout.decode("utf-8", "replace")[-200:], record_h))
        fc.write_record(state_h, "h", {"slug": "h", "worktree": wt_h, "brief": brief_h, "name": "fc-h", "command": sleeper, "argv": None,
                                       "pid": None, "child_pid": None, "requested": clock.strftime("%Y-%m-%d %H:%M:%S")})
        done = subprocess.run([sys.executable, LAUNCH, "stop", "--repo", tally, "--slug", "h"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp)
        text = done.stdout.decode("utf-8", "replace").strip()
        check("a plain stop in flight writes the same request: exit 0", done.returncode == 0 and '"stop_requested": true' in text, text)
        late = subprocess.run(fc.build_inner_argv(sys.executable, LAUNCH, state_h, "h"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=tmp, timeout=60)
        check("and the late check-in exits 0 without a session", late.returncode == 0 and fc.status(state_h, "h")["state"] == "gone", str(fc.read_record(state_h, "h")))

        print("-- the Crew row cannot be written at a confirmed launch")
        import fc_crew  # type: ignore[import-not-found]

        real_add = fc_crew.add

        def full_disk(*args, **kwargs):
            raise fc_crew.CrewError(4, "cannot write %s: no space left on the device" % global_crew)

        state_e, wt_e, brief_e = task(tally, "e")
        crew_before = open(global_crew, "rb").read()
        fc_crew.add = full_disk
        try:
            result = fc.spawn(state_e, "e", wt_e, brief_e, **options)
        finally:
            fc_crew.add = real_add
        check("the launch still counts: launched, the session is alive, the pointer is written", result["launched"] is True and fc.status(state_e, "e")["state"] == "alive" and result.get("pointer") is not None, json.dumps(result)[:300])
        check("the result says the Crew row is missing, and why", result["crew_row"] is None and "could not be written" in result.get("crew_note", "") and "no space left" in result.get("crew_note", ""), json.dumps(result)[:300])
        check("the crew file is as it was", open(global_crew, "rb").read() == crew_before)
        fc.stop(state_e, "e", clear=True)
        result = fc.spawn(odd, "loose", wt_a, brief_a, **options)
        check("once there is room: launched, no Crew row, and the result says why", result["launched"] is True and result["crew_row"] is None and "not a .firstclaude folder" in result.get("crew_note", "") and "fc-loose" not in crew_rows(global_crew), json.dumps(result)[:300])

        print("-- a repo crew.md that cannot be read is no reason to use the global cap")
        solo_good = open(solo_crew, "rb").read()
        with open(solo_crew, "ab") as fh:
            fh.write("A café note.\n".encode("latin-1"))
        state_k, wt_k, brief_k = task(solo, "k")
        try:
            fc.spawn(state_k, "k", wt_k, brief_k, **options)
            got, message = 0, ""
        except fc.LaunchError as error:
            got, message = error.code, error.message
        check("spawn: exit 9 naming the repo's crew.md as unreadable, nothing launched", got == fc.EXIT_CAP and solo_crew in message and "UTF-8" in message and fc.read_record(state_k, "k") is None, "exit %s %s" % (got, message))
        with open(solo_crew, "wb") as fh:
            fh.write(solo_good)

        print("-- an unreadable pid record of another slug")
        junk = os.path.join(state, "pids", "junk.json")
        with open(junk, "w") as fh:
            fh.write("{not json")
        run("fc_crew.py", "set-cap", "3")
        state_i, wt_i, brief_i = task(tally, "i")
        try:
            result = fc.spawn(state_i, "i", wt_i, brief_i, **options)
            got = 0
        except fc.LaunchError as error:
            result, got = {"error": error.message}, error.code
        check("it does not block a spawn: launched, the record named as unreadable and counted as alive (1 of 3)",
              got == 0 and result.get("launched") is True and result["cap"]["alive"] == 1 and any("junk" in item and "unreadable" in item for item in result["cap"].get("unreadable", [])), "exit %s %s" % (got, json.dumps(result.get("cap", result))[:400]))
        run("fc_crew.py", "set-cap", "2")
        state_j, wt_j, brief_j = task(tally, "j")
        message = refused("with Launch up to 2 it fills a place beside fc-i: the next spawn is refused (exit 9)", lambda: fc.spawn(state_j, "j", wt_j, brief_j, **options))
        check("and the refusal names it as unreadable", "junk" in message and "unreadable" in message, message)
        fc.stop(state_i, "i")
        os.remove(junk)
        print("-- --dry-run: every check and write, no terminal")
        code, _, out = run("fc_launch.py", "spawn", "--help")
        check("spawn --help names --dry-run and says --command still opens a real terminal", "--dry-run" in out and "real terminal" in " ".join(out.split()), out[-600:])
        run("fc_crew.py", "set-cap", "2")
        state_m, wt_m, brief_m = task(shop, "m")
        before = len(wrappers)
        code, data, out = run("fc_launch.py", "spawn", "--repo", shop, "--slug", "m", "--worktree", wt_m, "--brief", brief_m, "--command", sleeper, "--dry-run")
        check("spawn --dry-run: exit 0, launched false, dry_run true, the exact command and terminal command it would have started",
              code == 0 and data.get("launched") is False and data.get("dry_run") is True and data.get("command") == sleeper and data.get("terminal") and isinstance(data.get("terminal_command"), list) and data.get("cap", {}).get("cap") == 2, out[:400])
        check("no pid record, no wrapper started", fc.read_record(state_m, "m") is None and len(wrappers) == before, out[:200])
        check("the pointer and the Crew row are written as at a launch", data.get("pointer") and os.path.isfile(data["pointer"]) and crew_rows(global_crew).get("fc-m", {}).get("opened") == "launched", out[:400])
        run("fc_crew.py", "set-cap", "0")
        state_n, wt_n, brief_n = task(shop, "n")
        code, data, out = run("fc_launch.py", "spawn", "--repo", shop, "--slug", "n", "--worktree", wt_n, "--brief", brief_n, "--command", sleeper, "--dry-run")
        check("spawn --dry-run with Launch up to 0: exit 9 as a launch would, nothing written", code == 9 and fc.read_record(state_n, "n") is None and "fc-n" not in crew_rows(global_crew), out[:300])
        live = fc.status(state_s, "c")
        code, data, out = run("fc_launch.py", "relaunch", "--repo", solo, "--slug", "c", "--dry-run")
        after = fc.status(state_s, "c")
        check("relaunch --dry-run of a live session: exit 0, dry_run, the session is not stopped (same pid, alive)",
              code == 0 and data.get("dry_run") is True and data.get("would_stop") is True and after["state"] == "alive" and after["pid"] == live["pid"] and len(wrappers) == before, out[:400])
        for state_dir, slug in ((odd, "loose"), (state_s, "c")):
            fc.stop(state_dir, slug)
        for wrapper in wrappers:
            try:
                wrapper.wait(timeout=15)
            except subprocess.TimeoutExpired:
                wrapper.kill()
        check("every stand-in session has ended", all(w.poll() is not None for w in wrappers))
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
