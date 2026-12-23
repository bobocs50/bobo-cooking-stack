#!/usr/bin/env python3
"""test_fc_decisions.py - decisions.md through one command each. Run: python test_fc_decisions.py

A made-up repo folder whose decisions.md is the one fc_init.py writes;
fc_decisions.py runs as its own process, then fc_digest.py and fc_board.py read
what it wrote. No git, no Claude session; a temp CLAUDE_CONFIG_DIR.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_init  # type: ignore[import-not-found]  # noqa: E402

FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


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


def main():
    with tempfile.TemporaryDirectory() as tmp:
        config = os.path.join(tmp, "config")
        home = os.path.join(tmp, "boats")
        os.makedirs(home)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=config, FIRSTBOAT_HOME=home)
        repo = os.path.join(tmp, "tally")
        state = os.path.join(repo, ".firstclaude")
        os.makedirs(state)
        path = os.path.join(state, "decisions.md")
        fc_init.write_new(path, fc_init.DECISIONS)
        fc_init.write_new(os.path.join(state, "crew.md"), ["# Crew", "", "First mate: mate", ""] + fc_init.CREW_TABLE + ["", "Launch up to 0", ""] + fc_init.TASKS)

        def run(script, *args, stdin=None, cwd=None):
            proc = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args), input=(stdin or "").encode("utf-8"),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd or tmp)
            out = proc.stdout.decode("utf-8", "replace").strip()
            try:
                data = json.loads(out)
            except ValueError:
                data = {}
            return proc.returncode, data, out, proc.stderr.decode("utf-8", "replace").strip()

        def text():
            with open(path, encoding="utf-8", newline="") as fh:
                return fh.read()

        print("-- add")
        code, data, out, err = run("fc_decisions.py", "add", "--repo", repo, "--question", "Merge the flag pull request?", "--task", "flag",
                                   "--options", "yes, leads to a merge; no, leads to a closed pull request", "--recommendation", "yes, because the checks are green",
                                   "--evidence", "https://example.test/pr/7", "--time", "2026-12-08 10:00")
        print(out)
        check("add: exit 0, id D1, state open, the time asked", code == 0 and err == "" and data["decision"] == {"id": "D1", "asked": "2026-12-08 10:00", "task": "flag", "question": "Merge the flag pull request?", "state": "open", "answer": "", "closed": ""}, out)
        print(text())
        check("the row and the ## D1 block of ahoy.md step 5", text() == "# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
              "| D1 | 2026-12-08 10:00 | flag | Merge the flag pull request? | open |  |  |\n\n## D1\nOptions: yes, leads to a merge; no, leads to a closed pull request\n"
              "Recommendation: yes, because the checks are green\nEvidence: https://example.test/pr/7\n", text())
        code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, "--question", "Keep the old flag?", "--state", "held", "--time", "2026-12-08 10:05")
        check("a second one while the user is away: D2, held, task -, no block", code == 0 and data["decision"]["id"] == "D2" and data["decision"]["state"] == "held" and data["decision"]["task"] == "-" and data["block"] is False, out)
        check("no away record stands: nothing is escalated", not os.path.exists(os.path.join(home, ".subsuper-escalations")))
        other = os.path.join(tmp, "other")
        os.makedirs(os.path.join(other, ".firstclaude"))
        fc_init.write_new(os.path.join(other, ".firstclaude", "decisions.md"), fc_init.DECISIONS)
        with open(os.path.join(home, ".afk-contract"), "w") as fh:
            fh.write("version: 2\nmode: away\n")
        run("fc_decisions.py", "add", "--repo", other, "--question", "Blue?", "--task", "paint", "--state", "held")
        with open(os.path.join(home, ".subsuper-escalations"), encoding="utf-8") as fh:
            check("with an away record a held one is an escalation for the return", fh.read() == "other paint: needs-decision [D1]: Blue?\n")
        os.remove(os.path.join(home, ".afk-contract"))
        check("its row goes into the table, above the D1 block", "| D2 | 2026-12-08 10:05 | - | Keep the old flag? | held |  |  |\n\n## D1" in text(), text())
        code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, "--question", "merge the flag pull request?")
        check("the same question while it is open: exit 3, counted once", code == 3 and "D1" in data.get("error", ""), out)
        for args, label in ((("--question", "a | b"), "a | in the question"), (("--question", "   "), "an empty question"), (("--question", "q", "--state", "answered"), "a new one that is already answered"),
                            (("--question", "q", "--time", "8 Dec"), "a bad time")):
            before = text()
            code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, *args)
            check("add with %s: exit 2, nothing written" % label, code == 2 and text() == before, out)

        print("-- a line break in a cell, and --time on every command")
        before = text()
        for args, label in ((("add", "--question", "Ship it?\nyes"), "a line break in the question"), (("add", "--question", "Ship it?\ryes"), "a carriage return in the question"),
                            (("add", "--question", "q", "--task", "a\nb"), "a line break in the task"), (("add", "--question", "Ship it? yes"), "a line separator in the question"),
                            (("state", "--id", "D1", "--to", "open", "--answer", "later\n(2026-12-09)"), "a line break in the answer")):
            code, data, out, _ = run("fc_decisions.py", args[0], "--repo", repo, *args[1:])
            check("%s: exit 2, nothing written" % label, code == 2 and "line break" in data.get("error", "") and text() == before, out)
        for args in (("list",), ("away", "off"), ("away", "show"), ("state", "--id", "D1", "--to", "open", "--answer", "x")):
            code, data, out, _ = run("fc_decisions.py", *(args + ("--repo", repo, "--time", "garbage")))
            check("%s --time garbage: exit 2" % " ".join(args[:2]), code == 2 and text() == before, out)

        print("-- list, and what the digest and the board read")
        code, data, out, _ = run("fc_decisions.py", "list", "--repo", repo)
        check("list: the open and the held one", code == 0 and [d["id"] for d in data["decisions"]] == ["D1", "D2"] and data["open"] == 1 and data["held"] == 1, out)
        os.makedirs(os.path.join(config, "sessions"))
        with open(os.path.join(config, "sessions", "1.json"), "w") as fh:
            json.dump({"sessionId": "s-mate", "name": "mate"}, fh)
        code, _, out, _ = run("fc_digest.py", stdin=json.dumps({"session_id": "s-mate", "hook_event_name": "SessionStart", "source": "startup", "cwd": repo}), cwd=repo)
        check("the digest lists both", "Decisions open or held: 2." in out and "- D1 (open): Merge the flag pull request?" in out and "- D2 (held): Keep the old flag?" in out, out)
        os.makedirs(os.path.join(repo, ".git"))
        run("fc_projects.py", "add", "--path", repo, "--name", "tally")
        code, _, out, _ = run("fc_board.py")
        check("the board shows both, with the task in the note", "| tally | decision | D1 | - | open |" in out and "flag: Merge the flag pull request?" in out and "| tally | decision | D2 | - | held |" in out, out)

        print("-- state")
        code, data, out, _ = run("fc_decisions.py", "state", "--repo", repo, "--id", "D2", "--to", "open")
        check("held -> open when it is shown", code == 0 and data["decision"]["state"] == "open" and data["was"] == "held", out)
        code, data, out, _ = run("fc_decisions.py", "state", "--repo", repo, "--id", "D2", "--to", "open", "--answer", "later (2026-12-08)")
        check("open -> open with a note: 'later' goes in Answer, still open", code == 0 and data["decision"]["state"] == "open" and data["decision"]["answer"] == "later (2026-12-08)", out)
        code, data, out, _ = run("fc_decisions.py", "state", "--repo", repo, "--id", "D2", "--to", "open")
        check("open -> open without a note: exit 3", code == 3, out)
        code, data, out, _ = run("fc_decisions.py", "state", "--repo", repo, "--id", "D1", "--to", "answered")
        check("answered without --answer: exit 2", code == 2 and "--answer" in data.get("error", ""), out)
        before = text()
        code, data, out, _ = run("fc_decisions.py", "state", "--repo", repo, "--id", "D1", "--to", "answered", "--answer", "yes, merge it", "--time", "2026-12-08 11:00")
        check("answered with the user's words: Answer and Closed filled", code == 0 and data["decision"] == {"id": "D1", "asked": "2026-12-08 10:00", "task": "flag", "question": "Merge the flag pull request?", "state": "answered", "answer": "yes, merge it", "closed": "2026-12-08 11:00"}, out)
        check("only that row changed; the ## D1 block stays", text() == before.replace("| D1 | 2026-12-08 10:00 | flag | Merge the flag pull request? | open |  |  |", "| D1 | 2026-12-08 10:00 | flag | Merge the flag pull request? | answered | yes, merge it | 2026-12-08 11:00 |"), text())
        for args, label, want in ((("--id", "D1", "--to", "open"), "a closed decision reopened", 3), (("--id", "D1", "--to", "moot", "--answer", "x"), "a closed decision closed again", 3),
                                  (("--id", "D9", "--to", "moot", "--answer", "x"), "an id that is not there", 3), (("--id", "D2", "--to", "held"), "open -> held", 3),
                                  (("--id", "X1", "--to", "moot", "--answer", "x"), "a bad id", 2), (("--id", "D2", "--to", "done", "--answer", "x"), "an unknown state", 2),
                                  (("--id", "D2", "--to", "moot", "--answer", "a | b"), "a | in the answer", 2)):
            before = text()
            code, data, out, _ = run("fc_decisions.py", "state", "--repo", repo, *args)
            check("%s: exit %d, nothing written" % (label, want), code == want and text() == before, out)
        code, data, out, _ = run("fc_decisions.py", "state", "--repo", repo, "--id", "D2", "--to", "moot", "--answer", "the flag task was dropped")
        check("moot with the reason", code == 0 and data["decision"]["state"] == "moot" and data["decision"]["answer"] == "the flag task was dropped", out)
        code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, "--question", "Merge the flag pull request?")
        check("the same question once the first one is closed: a new decision, D3 (ids never reused)", code == 0 and data["decision"]["id"] == "D3", out)
        code, data, out, _ = run("fc_decisions.py", "list", "--repo", repo, "--all")
        check("list --all: every row, in order", code == 0 and [(d["id"], d["state"]) for d in data["decisions"]] == [("D1", "answered"), ("D2", "moot"), ("D3", "open")], out)
        check("no temp file is left", [n for n in os.listdir(state) if n.endswith(".tmp")] == [])

        print("-- away")
        away = os.path.join(state, "away.md")
        code, data, out, _ = run("fc_decisions.py", "away", "show", "--repo", repo)
        check("away show before: not away, exit 0", code == 0 and data.get("away") is False, out)
        code, data, out, _ = run("fc_decisions.py", "away", "off", "--repo", repo)
        check("away off while not away: changed false, exit 0", code == 0 and data.get("changed") is False, out)
        code, data, out, _ = run("fc_decisions.py", "away", "on", "--repo", repo)
        check("away on without --note: exit 2, no file", code == 2 and not os.path.exists(away), out)
        code, data, out, _ = run("fc_decisions.py", "away", "on", "--repo", repo, "--note", "back in two hours, merge nothing", "--time", "2026-12-08 12:00")
        with open(away, encoding="utf-8") as fh:
            check("away on: one line, the time and the words unchanged", code == 0 and fh.read() == "2026-12-08 12:00 back in two hours, merge nothing\n", out)
        code, _, out, _ = run("fc_digest.py", stdin=json.dumps({"session_id": "s-mate", "hook_event_name": "SessionStart", "source": "startup", "cwd": repo}), cwd=repo)
        check("the digest sees away mode", "Away mode is on (away.md: 2026-12-08 12:00 back in two hours" in out, out)
        code, data, out, _ = run("fc_decisions.py", "away", "on", "--repo", repo, "--note", "make it three hours", "--time", "2026-12-08 12:30")
        with open(away, encoding="utf-8") as fh:
            check("a second /afk: the words replaced, the first time kept", code == 0 and data.get("again") is True and fh.read() == "2026-12-08 12:00 make it three hours\n", out)
        code, data, out, _ = run("fc_decisions.py", "away", "show", "--repo", repo)
        check("away show: the time and the words", code == 0 and data.get("away") is True and data.get("since") == "2026-12-08 12:00" and data.get("words") == "make it three hours", out)
        code, data, out, _ = run("fc_decisions.py", "away", "off", "--repo", repo)
        check("away off: the time the recap starts from, and away.md is gone", code == 0 and data.get("changed") is True and data.get("since") == "2026-12-08 12:00" and not os.path.exists(away), out)
        code, data, out, _ = run("fc_decisions.py", "away", "on", "--repo", os.path.join(tmp, "nothing"), "--note", "x")
        check("away on in a folder that is not set up: exit 4, nothing made", code == 4 and not os.path.exists(os.path.join(tmp, "nothing")), out)

        print("-- CRLF, a missing or damaged file")
        with open(path, "rb") as fh:
            raw = fh.read()
        with open(path, "wb") as fh:
            fh.write(raw.replace(b"\n", b"\r\n"))
        code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, "--question", "One more?", "--time", "2026-12-08 12:00")
        with open(path, "rb") as fh:
            after = fh.read()
        check("a CRLF file stays CRLF, the new row too", code == 0 and b"\n" not in after.replace(b"\r\n", b"") and b"| D4 | 2026-12-08 12:00 | - | One more? | open |  |  |\r\n" in after, str(after[-200:]))
        code, data, out, _ = run("fc_decisions.py", "list", "--repo", os.path.join(tmp, "nothing"))
        check("no decisions.md: exit 4, naming fc_init.py", code == 4 and "fc_init.py" in data.get("error", ""), out)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# Decisions\n\n| Id | Question |\n|---|---|\n")
        code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, "--question", "q")
        check("a table with other columns: exit 4, nothing written", code == 4 and open(path).read() == "# Decisions\n\n| Id | Question |\n|---|---|\n", out)

        print("-- ids never come back, and a failed save leaves the file (in process)")
        import fc_decisions  # type: ignore[import-not-found]

        orphan = ("# Decisions\n\n| Id | Asked | Task | Question | State | Answer | Closed |\n|---|---|---|---|---|---|---|\n"
                  "| D1 | 2026-12-08 10:00 | - | Kept? | open |  |  |\n\n## D5\nOptions: a row taken out by hand, its block left\n")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(orphan)
        code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, "--question", "Next?", "--time", "2026-12-08 13:00")
        check("a ## D5 block without its row: the next decision is D6, never D5 again", code == 0 and data["decision"]["id"] == "D6", out)
        before = text()
        real_replace = fc_decisions.os.replace

        def failing_replace(src, dst):
            raise OSError(13, "denied")

        for call, label in ((lambda: fc_decisions.add(repo, "Another?", stamp="2026-12-08 13:05"), "add"),
                            (lambda: fc_decisions.set_state(repo, "D1", "moot", answer="gone", stamp="2026-12-08 13:05"), "state")):
            fc_decisions.os.replace = failing_replace
            try:
                failed = None
                try:
                    call()
                except fc_decisions.DecisionError as error:
                    failed = error.code
            finally:
                fc_decisions.os.replace = real_replace
            check("%s with a rename that fails: exit 4, decisions.md as it was, no temp file left" % label, failed == 4 and text() == before and not [n for n in os.listdir(state) if n.endswith(".tmp")], str((failed, os.listdir(state))))
        print("-- two writers at the same moment")
        script = os.path.join(HERE, "fc_decisions.py")
        fresh = "\n".join(fc_init.DECISIONS).rstrip("\n") + "\n"
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(fresh)
        code, out, got = overlapped(path, [script, "add", "--repo", repo, "--question", "Mine?"], env, lambda seen: seen.rstrip("\n") + "\n| D1 | 2026-12-08 10:00 | - | Other? | open |  |  |\n")
        check("add beside another writer: both questions are there, the second is D2", code == 0 and "| Other? |" in got and "| Mine? |" in got and json.loads(out)["decision"]["id"] == "D2", out + got)
        code, out, got = overlapped(path, [script, "state", "--repo", repo, "--id", "D1", "--to", "answered", "--answer", "yes"], env, lambda seen: seen.rstrip("\n") + "\n| D3 | 2026-12-08 10:00 | - | Third? | open |  |  |\n")
        check("state beside another writer: both changes are there", code == 0 and "| Third? |" in got and "| answered | yes |" in got, out + got)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(fresh)
        procs = [subprocess.Popen([sys.executable, script, "add", "--repo", repo, "--question", "Question %d?" % n], stdout=subprocess.PIPE, env=env) for n in range(8)]
        answers = [json.loads(proc.communicate()[0].decode("utf-8")) for proc in procs]
        ids = [a["decision"]["id"] for a in answers if "decision" in a]
        check("eight at once: no id is given twice, every saved one is there", ids and len(set(ids)) == len(ids) and all("| %s |" % i in text() for i in ids) and all(a.get("exit") == 6 for a in answers if "decision" not in a), str(answers))
        with open(path + ".lock", "w") as fh:
            fh.write("999999 held\n")
        before = text()
        code, data, out, _ = run("fc_decisions.py", "add", "--repo", repo, "--question", "Late?")
        check("a lock that stays: exit 6, nothing written", code == 6 and text() == before, out)
        os.remove(path + ".lock")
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
