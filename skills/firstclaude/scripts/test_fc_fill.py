#!/usr/bin/env python3
"""test_fc_fill.py - checks the fill reader on a throwaway config folder and repo.

Run: python test_fc_fill.py
Offline, no model call, no Claude session. Writes fake fill records the way the
status line does, runs fc_fill.py, prints what it checked, exits non-zero on failure.
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FILL = os.path.join(HERE, "fc_fill.py")
FAILS = []

CREW = """# Crew

First mate: mate-1 [abc]

| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |
|---|---|---|---|---|---|
| crew-a | r1 | s1 | user | 2026-12-08 10:00 | 1 |
| crew-b | r2 | s2 | user | 2026-12-08 10:00 | 0 |
| crew-c | r3 | s3 | user | 2026-12-08 10:00 | 4 |

Launch up to 0

# Tasks

| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |
|---|---|---|---|---|---|---|---|
"""


def check(label, ok, detail=""):
    print("%s  %s%s" % ("ok  " if ok else "FAIL", label, ("  [" + str(detail) + "]") if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def stamp(minutes_ago):
    return (datetime.datetime.now() - datetime.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S")


def put(config, name, used, minutes_ago=0, raw=None):
    folder = os.path.join(config, "firstclaude", "fill")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as handle:
        handle.write(raw if raw is not None else json.dumps(
            {"name": name, "session_id": "s", "used_percentage": used, "time": stamp(minutes_ago)}))


def run(config, *args, home=None):
    env = dict(os.environ)
    env.pop("CLAUDE_CONFIG_DIR", None)
    if home:
        env["HOME"] = home
        env["USERPROFILE"] = home
    else:
        env["CLAUDE_CONFIG_DIR"] = config
    proc = subprocess.run([sys.executable, FILL] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    return proc.returncode, proc.stdout.decode("utf-8", "replace").strip(), proc.stderr.decode("utf-8", "replace")


def main():
    root = tempfile.mkdtemp(prefix="fc-fill-")
    try:
        config = os.path.join(root, "config")
        repo = os.path.join(root, "repo")
        os.makedirs(os.path.join(repo, ".firstclaude"))
        with open(os.path.join(repo, ".firstclaude", "crew.md"), "w", encoding="utf-8") as handle:
            handle.write(CREW)

        put(config, "crew-a", 73.5, minutes_ago=2)
        code, out, err = run(config, "--name", "crew-a")
        check("fresh record: exit 0", code == 0, out + err)
        check("fresh record: prints name, percentage and age in minutes", out == "crew-a 74% 2 min", out)

        code, out, _ = run(config, "--name", "crew-b")
        check("no record: exit 3", code == 3, out)
        check("no record: one-line reason", out.startswith("no fill recorded for crew-b") and "\n" not in out, out)

        put(config, "crew-b", 20, minutes_ago=45)
        code, out, _ = run(config, "--name", "crew-b")
        check("record older than 30 min: exit 3, stale number not printed", code == 3 and "45 min old" in out and "20%" not in out, out)
        code, out, _ = run(config, "--name", "crew-b", "--max-age", "60")
        check("--max-age 60 accepts the 45 min record", code == 0 and out == "crew-b 20% 45 min", out)

        put(config, "crew-c", None, raw="{broken")
        code, out, err = run(config, "--name", "crew-c")
        check("damaged record: exit 3, reason, no traceback", code == 3 and "cannot be read" in out and "Traceback" not in err, out + err)
        put(config, "crew-c", "50")
        code, out, _ = run(config, "--name", "crew-c")
        check("percentage that is not a number: exit 3", code == 3 and "cannot be read" in out, out)

        code, out, _ = run(config, "--name", "../crew-a")
        check("a path-like name is refused with exit 3", code == 3 and "not a crewmate name" in out, out)

        code, out, _ = run(config, "--repo", repo)
        rows = out.splitlines()
        check("table: exit 0 and a header plus one row per crewmate", code == 0 and len(rows) == 5, out)
        check("table: fresh crewmate shows its fill", "| crew-a | 74% | 2 min |" in rows, out)
        check("table: stale crewmate shows no number", any(r.startswith("| crew-b | - |") for r in rows), out)
        check("table: damaged crewmate shows no number", any(r.startswith("| crew-c | - |") for r in rows), out)

        sys.path.insert(0, HERE)
        from fc_crew_fixture import full_crew

        full = os.path.join(root, "full")
        os.makedirs(os.path.join(full, ".firstclaude"))
        later = "# Crew\n\n| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |\n|---|---|---|---|---|---|\n| ghost | x | y | user | 2026-12-08 11:00 | 0 |\n"
        with open(os.path.join(full, ".firstclaude", "crew.md"), "w", encoding="utf-8") as handle:
            handle.write(full_crew() + later)
        code, out, _ = run(config, "--repo", full)
        names = [r.split("|")[1].strip() for r in out.splitlines()[2:]]
        check("full step 1.7 shape: the Crew table's crewmates, nothing from later sections", code == 0 and names == ["crew-a", "crew-b"], out)

        code, out, _ = run(config, "--repo", os.path.join(root, "nothing"))
        check("table without crew.md: exit 4", code == 4, out)

        code, out, _ = run(config, "--name", "crew-a", "--max-age", "-1")
        check("negative --max-age: usage error exit 2", code == 2, out)

        home = os.path.join(root, "home")
        put(os.path.join(home, ".claude"), "crew-h", 41, minutes_ago=0)
        code, out, _ = run(config, "--name", "crew-h", home=home)
        check("without CLAUDE_CONFIG_DIR it reads ~/.claude", code == 0 and out == "crew-h 41% 0 min", out)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    if FAILS:
        print("\n%d failed: %s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
