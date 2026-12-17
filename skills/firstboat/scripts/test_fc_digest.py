#!/usr/bin/env python3
"""test_fc_digest.py - checks the start-up digest on a throwaway config folder and repo.

Run: python test_fc_digest.py
Offline, no model call, no Claude session, no terminal. Builds a repo with the full
crew.md of laptop.md step 1.7, decisions, config, away mode, a watcher lock and fill
records, feeds the hook's JSON on stdin, prints what it checked, exits non-zero on failure.
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DIGEST = os.path.join(HERE, "fc_digest.py")
FAILS = []


def ago(minutes):
    return (datetime.datetime.now() - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")


CREW = """# Crew

First mate: mate-1 [abc123]

| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |
|---|---|---|---|---|---|
| crew-a | r1 | sid-a | user | {t0} | 1 |
| crew-b | r2 | sid-b | user | {t0} | 0 |
| crew-c | r3 | sid-c | user | {t0} | 2 |

Launch up to 0

# Tasks

| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |
|---|---|---|---|---|---|---|---|
| fix-date | ship | crew-a | ../demo-fc-fix-date | fc/fix-date | working | {t1} | |
| env-reads | scout | crew-b | - | - | sent | {t2} | |
| old-thing | ship | crew-c | ../demo-fc-old-thing | fc/old-thing | landed | {t0} | |
| pr-wait | ship | crew-c | ../demo-fc-pr-wait | fc/pr-wait | reported | {t3} | https://example.invalid/pr/1 |
| look-a | scout | crew-b | - | - | reported | {t0} | |
| look-b | scout | crew-b | - | - | reported | {t3} | |

# Backlog

| Item | Kind | From | Waits on |
|---|---|---|---|
| check the fix-date diff | scout | crew-busy | fix-date |
| add a --help example | ship | the order | nothing |

# History

## fix-date
- {t1} sent to crew-a
| ghost | ship | crew-x | ../x | fc/x | working | {t1} | |
"""

DECISIONS = """# Decisions

| Id | Asked | Task | Question | State | Answer | Closed |
|---|---|---|---|---|---|---|
| D1 | {t1} | pr-wait | Merge the pr-wait pull request? | held | | |
| D2 | {t1} | old-thing | Keep the old flag? | closed | yes | {t1} |
"""

CONFIG = """| Key | Value |
|---|---|
| mode | local-only |
| fresh-at | 60 |
| fresh-hard | 85 |
"""


def check(label, ok, detail=""):
    print("%s  %s%s" % ("ok  " if ok else "FAIL", label, ("  [" + str(detail) + "]") if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def fill(config, name, used):
    stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    write(os.path.join(config, "firstclaude", "fill", name + ".json"),
          json.dumps({"name": name, "session_id": "s", "used_percentage": used, "time": stamp}))


def run(config, home, stdin):
    env = dict(os.environ, CLAUDE_CONFIG_DIR=config, HOME=home, USERPROFILE=home)
    proc = subprocess.run([sys.executable, DIGEST], input=stdin.encode("utf-8"),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")


def event(cwd, **extra):
    data = {"session_id": "sid-mate", "hook_event_name": "SessionStart", "source": "startup", "cwd": cwd}
    data.update(extra)
    return json.dumps(data)


def main():
    root = tempfile.mkdtemp(prefix="fc-digest-")
    try:
        home = os.path.join(root, "home")
        config = os.path.join(home, ".claude")
        repo = os.path.join(root, "repo")
        fc = os.path.join(repo, ".firstclaude")
        stamps = {"t0": ago(3000), "t1": ago(90), "t2": ago(5), "t3": ago(200)}
        write(os.path.join(fc, "crew.md"), CREW.format(**stamps))
        write(os.path.join(fc, "decisions.md"), DECISIONS.format(**stamps))
        write(os.path.join(fc, "config.md"), CONFIG)
        write(os.path.join(config, "sessions", "1.json"), json.dumps({"sessionId": "sid-mate", "name": "mate-1"}))
        write(os.path.join(config, "sessions", "2.json"), json.dumps({"sessionId": "sid-a", "name": "crew-a"}))
        write(os.path.join(config, "sessions", "3.json"), json.dumps({"sessionId": "sid-new", "name": "mate-2"}))
        write(os.path.join(config, "sessions", "4.json"), json.dumps({"sessionId": "sid-q", "name": "fc-queued"}))
        write(os.path.join(config, "firstclaude", "crew", "fc-queued.json"), json.dumps({"repo": repo}))
        fill(config, "crew-a", 72.4)
        fill(config, "crew-b", 30)
        fill(config, "crew-c", 91)
        write(os.path.join(fc, "watch.lock"), json.dumps({"pid": os.getpid(), "interval": 30}))
        sub = os.path.join(repo, "src", "deep")
        os.makedirs(sub)

        code, out, err = run(config, home, event(repo))
        check("first mate: exit 0, nothing on stderr", code == 0 and err == "", err)
        check("first mate: names itself and the repo", "you are the first mate mate-1" in out and repo in out, out)
        skill, laptop = os.path.join(os.path.dirname(HERE), "SKILL.md"), os.path.join(os.path.dirname(HERE), "laptop.md")
        check("its second line says to read SKILL.md and laptop.md again after a compaction, by their full paths", "After a compaction" in out.split("\n")[1] and "read %s and %s again" % (skill, laptop) in out.split("\n")[1] and os.path.isfile(skill) and os.path.isfile(laptop), out)
        check("open task working with its age", "- fix-date (ship, crew-a): working for 90 min" in out, out)
        check("open task sent, a scout", "- env-reads (scout, crew-b): sent for 5 min" in out, out)
        check("reported task with a pull request still open, age in hours", "- pr-wait (ship, crew-c): reported for 3 h" in out, out)
        check("scouts that reported are one line, not open tasks", "\nScouts reported: 2 (look-a, look-b)\n" in out and "- look-a" not in out and "- look-b" not in out, out)
        check("landed task left out", "old-thing" not in out, out)
        check("a row after a heading (History) is not a task: headings end the table", "ghost" not in out, out)
        check("backlog: 2 items, 1 ready", "Backlog: 2 items, 1 ready." in out, out)
        check("held decision listed, closed one not", "D1 (held): Merge the pr-wait pull request?" in out and "D2" not in out, out)
        check("decision count", "Decisions open or held: 1." in out, out)
        check("watcher with a live pid and a fresh lock: running", "Watcher running." in out, out)
        check("crewmate at fresh-at", "crew-a is 72% full (at or above fresh-at)." in out, out)
        check("crewmate at fresh-hard", "crew-c is 91% full (at or above fresh-hard)." in out, out)
        check("crewmate below fresh-at not named", "crew-b is" not in out, out)
        check("no away line when away.md is missing", "Away mode" not in out, out)

        code, out, _ = run(config, home, event(sub, source="compact"))
        check("cwd below the repo root finds crew.md (compact)", "you are the first mate mate-1" in out, out)
        for source in ("resume", "clear"):
            code, out, _ = run(config, home, event(repo, source=source))
            check("source %s: digest" % source, "Open tasks:" in out, out)
        code, out, _ = run(config, home, event(repo, session_id="x", session_title="mate-1"))
        check("name from session_title", "you are the first mate mate-1" in out, out)

        write(os.path.join(fc, "away.md"), "2026-12-08 12:00 back in two hours\n")
        code, out, _ = run(config, home, event(repo))
        check("away mode shown with its first line", "Away mode is on (away.md: 2026-12-08 12:00 back in two hours)" in out, out)
        os.remove(os.path.join(fc, "away.md"))

        os.utime(os.path.join(fc, "watch.lock"), (0, 0))
        code, out, _ = run(config, home, event(repo))
        check("an old lock: watcher not running", "Watcher not running (stale lock)." in out, out)
        os.remove(os.path.join(fc, "watch.lock"))
        code, out, _ = run(config, home, event(repo))
        check("no lock: no watcher running", "No watcher running." in out, out)

        code, out, _ = run(config, home, event(repo, session_id="sid-a"))
        check("a crewmate in the Crew table: nothing", code == 0 and out == "", out)
        code, out, _ = run(config, home, event(repo, session_id="sid-q"))
        check("a launched crewmate with a pointer, not yet in Crew: nothing", code == 0 and out == "", out)
        code, out, _ = run(config, home, event(repo, session_id="sid-new"))
        check("another session in the repo: one take-over line, no digest",
              out.count("\n") == 1 and "first mate is mate-1" in out and "/firstboat ahoy" in out and "Open tasks" not in out, out)
        code, out, _ = run(config, home, event(repo, source="fork"))
        check("source fork, a session with the first mate's name: the digest, as on resume", code == 0 and out.startswith("firstclaude digest: you are the first mate mate-1") and "Open tasks:" in out and "- fix-date (ship, crew-a): working" in out, out)
        check("and its second line says it is a fork", out.splitlines()[1].startswith("This session is a fork of another one") and out.count("This session is a fork") == 1, out)
        code, out, _ = run(config, home, event(repo))
        check("no fork line on a normal start", "fork" not in out, out)
        code, out, _ = run(config, home, event(repo, source="fork", session_id="sid-new"))
        check("source fork, another session: nothing, not even the take-over line", code == 0 and out == "", out)
        code, out, _ = run(config, home, event(repo, source="fork", session_id="sid-a"))
        check("source fork, a crewmate: nothing", code == 0 and out == "", out)
        code, out, _ = run(config, home, event(repo, source="something-new"))
        check("a source the hook does not know: nothing", code == 0 and out == "", out)

        plain = os.path.join(root, "plain")
        os.makedirs(plain)
        code, out, err = run(config, home, event(plain))
        check("no .firstclaude above the cwd: nothing, exit 0", code == 0 and out == "" and err == "", out + err)

        write(os.path.join(fc, "crew.md"), CREW.format(**stamps).replace("First mate: mate-1 [abc123]\n", ""))
        code, out, _ = run(config, home, event(repo))
        check("no First mate line: nothing", code == 0 and out == "", out)
        write(os.path.join(fc, "crew.md"), "\x00\xff garbage | |\n# Tasks\n| broken")
        code, out, err = run(config, home, event(repo))
        check("damaged crew.md: nothing, exit 0, no traceback", code == 0 and out == "" and "Traceback" not in err, out + err)
        write(os.path.join(fc, "crew.md"), CREW.format(**stamps))
        write(os.path.join(fc, "decisions.md"), "{not a table")
        write(os.path.join(config, "firstclaude", "fill", "crew-a.json"), "{broken")
        code, out, err = run(config, home, event(repo))
        check("damaged decisions and fill: digest still printed, no traceback",
              code == 0 and "Decisions open or held: none." in out and "crew-a is" not in out and "Traceback" not in err, out + err)
        write(os.path.join(fc, "config.md"), "| fresh-at | 95 |\n")
        code, out, _ = run(config, home, event(repo))
        check("fresh-at read from config.md (95): crew-c at 91 not named", "crew-c is" not in out, out)

        # review 2, findings 6 and 27: UTF-8 whatever the console code page; an unreadable crew is not "no crew"
        sys.path.insert(0, os.path.dirname(DIGEST))
        from fc_crew_fixture import full_crew
        plain_env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}

        def run_raw(cfg, cwd, title="mate-1"):
            data = json.dumps({"hook_event_name": "SessionStart", "source": "startup", "cwd": cwd, "session_title": title}, ensure_ascii=False)
            env = dict(plain_env, CLAUDE_CONFIG_DIR=cfg)
            proc = subprocess.run([sys.executable, DIGEST], input=data.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            return proc.returncode, proc.stdout.decode("utf-8", "replace")

        def cp_repo(name, question):
            path = os.path.join(root, name)
            write(os.path.join(path, ".firstclaude", "crew.md"), full_crew(first_mate="mate-1 [abc123]"))
            write(os.path.join(path, ".firstclaude", "decisions.md"),
                  "# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
                  "| D1 | 2026-12-08 10:00 | fix-date | %s | open | - | - |\n" % question)
            return path

        cfg2 = os.path.join(root, "cfg-r2")
        os.makedirs(cfg2)
        code, out = run_raw(cfg2, cp_repo("arrow", "Merge fix-date \u2192 main?"))
        check("#6: a question holding an arrow (outside cp1252) still gives the digest, in UTF-8",
              code == 0 and out.startswith("firstclaude digest") and "\u2192" in out, ascii(out[:120]))
        code, out = run_raw(cfg2, cp_repo("J\u00fcrgen", "Merge fix-date to main?"))
        check("#6: a cwd holding a non-ASCII letter is found", code == 0 and out.startswith("firstclaude digest"), ascii(out[:120]))
        bom_repo = cp_repo("bom", "Merge?")
        crew_path = os.path.join(bom_repo, ".firstclaude", "crew.md")
        with open(crew_path, "rb") as fh:
            body = fh.read()
        with open(crew_path, "wb") as fh:
            fh.write(b"\xef\xbb\xbf" + body)
        code, out = run_raw(cfg2, bom_repo)
        check("BOM: a crew.md opening with a BOM still gives the digest", code == 0 and out.startswith("firstclaude digest"), ascii(out[:120]))

        cfg3 = os.path.join(root, "cfg-r2-registry")
        alpha = cp_repo("alpha", "Merge?")
        beta = cp_repo("beta", "Merge?")
        beta_crew = os.path.join(beta, ".firstclaude", "crew.md")
        with open(beta_crew, "r", encoding="utf-8") as fh:
            beta_text = fh.read()
        with open(beta_crew, "wb") as fh:
            fh.write(beta_text.encode("utf-16"))
        write(os.path.join(cfg3, "firstclaude", "projects.md"),
              "# Projects\n\n- alpha `%s` (added 2026-12-08)\n- beta `%s` (added 2026-12-08)\n" % (alpha.replace("\\", "/"), beta.replace("\\", "/")))
        outside = os.path.join(root, "outside")
        os.makedirs(outside)
        code, out = run_raw(cfg3, outside)
        check("#27: an unreadable crew.md is named as unreadable, never as a project without a crew",
              code == 0 and "without a crew yet: beta" not in out and "beta" in out and "cannot read" in out.lower(), ascii(out[-300:]))

        # round 3: the session name, the First mate head, cells with a separator, backticks or an escaped pipe
        def run_id(cfg, cwd, **extra):
            data = dict({"hook_event_name": "SessionStart", "source": "startup", "cwd": cwd, "session_id": "sid-mate"}, **extra)
            env = dict(plain_env, CLAUDE_CONFIG_DIR=cfg)
            proc = subprocess.run([sys.executable, DIGEST], input=json.dumps(data, ensure_ascii=False).encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            return proc.returncode, proc.stdout.decode("utf-8", "replace")

        cfg4 = os.path.join(root, "cfg-r3")
        write(os.path.join(cfg4, "sessions", "1.json"), json.dumps({"sessionId": "sid-mate", "name": "mate-1"}))
        named = cp_repo("named", "Merge?")
        code, out = run_id(cfg4, named, session_title="Fix the date parsing bug")
        check("an automatic session_title does not hide the name in sessions/*.json: the digest", code == 0 and out.startswith("firstclaude digest"), ascii(out[:120]))
        head = cp_repo("head", "Merge?")
        head_crew = os.path.join(head, ".firstclaude", "crew.md")
        write(head_crew, full_crew(first_mate="mate-1 [abc123]").replace("First mate: mate-1 [abc123]\n", "") + "\nFirst mate: mate-1\n")
        code, out = run_id(cfg4, head)
        check("a First mate look-alike under History makes no first mate: nothing", code == 0 and out == "", ascii(out[:120]))
        cells = cp_repo("cells", "Merge?")
        rows = [("fix-date", "ship", "crew-a", "-", "-", "`landed`", "2026-12-08 10:05", ""), ("env-reads", "scout", "crew-b", "-", "-", "working", "2026-12-08 10:06", "")]
        write(os.path.join(cells, ".firstclaude", "crew.md"), full_crew(first_mate="mate-1 [abc123]", task_rows=rows))
        write(os.path.join(cells, ".firstclaude", "decisions.md"),
              "# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
              "| D1 | 2026-12-08 10:00 | fix-date | Use a \\| b or\u2028c? | open | - | - |\n")
        code, out = run_id(cfg4, cells)
        check("a State cell in backticks counts as that state: `landed` is not open", code == 0 and "- fix-date" not in out and "- env-reads" in out, ascii(out[:400]))
        check("an escaped pipe stays in its cell and a U+2028 prints as a space: the decision is one whole line",
              "- D1 (open): Use a | b or c?" in out and "\u2028" not in out, ascii(out[-300:]))

        # an empty or blank CLAUDE_CONFIG_DIR counts as unset (edat-a8's rule, 3d05910) in every reader of the eight scripts
        import importlib
        saved = os.environ.get("CLAUDE_CONFIG_DIR")
        try:
            for value in ("", "   "):
                os.environ["CLAUDE_CONFIG_DIR"] = value
                wrong = []
                for name in ("fc_digest", "fc_after_compact", "fc_watch_guard", "fc_task", "fc_fill", "fc_projects"):
                    module = importlib.import_module(name)
                    if module.config_dir() != os.path.join(os.path.expanduser("~"), ".claude"):
                        wrong.append(name)
                check("CLAUDE_CONFIG_DIR=%r counts as unset in every reader" % value, not wrong, wrong)
        finally:
            if saved is None:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = saved

        # fixes-review #9: ASCII digits only; a Unicode digit in config.md or a Time cell is no number
        sup = cp_repo("sup", "Merge?")
        write(os.path.join(sup, ".firstclaude", "config.md"), "| Setting | Value |\n|---|---|\n| fresh-at | \u00b2 |\n")
        code, out = run_raw(cfg2, sup)
        check("a fresh-at of a superscript two: the digest still comes, with the default", code == 0 and out.startswith("firstclaude digest"), ascii(out[:120]))
        import fc_digest as digest_module
        check("a Time cell in Arabic-Indic digits has no age", digest_module.age("\u0662\u0660\u0662\u0666-12-08 11:00", datetime.datetime.now()) == "age unknown")

        for stdin, label in (("", "empty stdin"), ("{oops", "damaged stdin"), ("[1, 2]", "stdin not an object")):
            code, out, err = run(config, home, stdin)
            check(label + ": nothing, exit 0", code == 0 and out == "" and "Traceback" not in err, out + err)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    if FAILS:
        print("\n%d failed: %s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
