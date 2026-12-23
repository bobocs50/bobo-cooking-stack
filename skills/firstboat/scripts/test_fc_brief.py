#!/usr/bin/env python3
"""test_fc_brief.py - the command that writes, checks and extends briefs. Run: python test_fc_brief.py

fc_brief.py is run as its own process on made-up repos in a temp folder. No git,
no Claude session, nothing outside the temp folder is written.
"""

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BRIEF = os.path.join(HERE, "fc_brief.py")
FAILED = []
T1 = "2026-12-08 15:00"
READ_BACK = "Make the date test stable, nothing else."


def check(label, condition, detail: object = ""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def write(path, text, newline="\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(text.replace("\n", newline).encode("utf-8"))


def read(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8")


def run(*args):
    out = subprocess.run([sys.executable, BRIEF] + list(args), capture_output=True, text=True)
    lines = out.stdout.strip().splitlines()
    try:
        data: dict = json.loads(lines[-1]) if lines else {}
    except ValueError:
        data = {"raw": out.stdout, "stderr": out.stderr}
    return out.returncode, dict(data)


def make_repo(base, name, config=None):
    repo = os.path.join(base, name).replace("\\", "/")
    os.makedirs(os.path.join(repo, ".firstclaude"), exist_ok=True)
    write(os.path.join(repo, ".firstclaude", "crew.md"), "# Crew\n\nFirst mate: mate\n")
    rows = "".join("| %s | %s |\n" % kv for kv in (config or []))
    write(os.path.join(repo, ".firstclaude", "config.md"), "# Config\n\n| Key | Value |\n|---|---|\n" + rows)
    return repo


def brief_file(repo, slug):
    return os.path.join(repo, ".firstclaude", "briefs", slug + ".md")


def new_ship(repo, slug, *extra):
    return run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", slug, "--kind", "ship", "--report-to", "mate",
               "--read-back", READ_BACK, "--ask", "make the date test stable", "--step", "find the flaky part", "--step", "fix it",
               "--out-of-scope", "the parser", "--done-when", "the test passes 20 times",
               "--proof", "python test_dates.py", "--worktree", repo + "-fc-" + slug, *extra)


def check_swarm(kind, text):
    """Subagents only where they make the result better or faster, limited by memory, and the report says why; both kinds of brief carry it."""
    rules, _, report = text.partition("## Report")
    for label, words in (
        ("only for a better or faster result, as few as that takes", "Use subagents only when the result gets better or faster, and only as few as that takes."),
        ("the report names the reason either way", "The report names the reason either way, for a swarm and for working alone."),
        ("independent pieces, one writer per file", "Independent pieces only, one writer per file"),
        ("free memory is checked before a heavy step, which queues", "Browsers, builds and test runs are heavy: check free memory before each one"),
        ("no swarm by default", None),
    ):
        ok = "swarm is the default" not in rules if words is None else words in rules
        check("swarm rule (%s): %s" % (kind, label), ok, rules)
    check("swarm line (%s): the Report block asks for it, with both forms" % kind,
          "`Swarm: <n> agents, <what each did>, <why that was better or faster>` or `Swarm: none, <why>`" in report, report)


def skill_says_swarm():
    skill = read(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "laptop.md"))
    step4 = skill.split("## Step 4", 1)[-1].split("## Step 5", 1)[0]
    step6 = skill.split("## Step 6", 1)[-1].split("## Step 7", 1)[0]
    check("SKILL.md: a swarm only for a better or faster result inside a crew terminal, never one of firstboat's own",
          "uses subagents only when the result gets better or faster, and only as few as that takes" in skill and "swarm by default" not in skill and "no hidden subagents of your own" in skill)
    check("SKILL.md step 4: a brief names pieces for parallel work only where that helps", "name pieces for parallel work only where that makes the result better or faster" in step4)
    check("SKILL.md step 6.4: firstboat reads the report's Swarm line", "Read its `Swarm:` line" in step6)


def spaced_names(base):
    """--report-to takes firstboat's name as ListAgents shows it; | , a line break and Git Bash's path form are refused."""
    name = "/firstclaude crew orchestration"
    repo = make_repo(base, "spaced")
    code, data = run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", "sp", "--kind", "scout", "--report-to", name,
                     "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p")
    text = read(brief_file(repo, "sp")) if os.path.isfile(brief_file(repo, "sp")) else ""
    check("new --report-to '%s': exit 0, the line 'Report to: %s'" % (name, name), code == 0 and ("Report to: %s\n" % name) in text, data)
    code, data = run("retarget", "--repo", repo, "--slug", "sp", "--report-to", "firstboat two")
    check("retarget --report-to 'firstboat two': exit 0, the line changed", code == 0 and "Report to: firstboat two\n" in read(brief_file(repo, "sp")), data)
    for bad, label in (("a|b", "a |"), ("C:/Program Files/Git" + name, "the path Git Bash makes of a leading /")):
        before = read(brief_file(repo, "sp"))
        code, data = run("retarget", "--repo", repo, "--slug", "sp", "--report-to", bad)
        check("retarget --report-to with %s: exit 2, the brief unchanged" % label, code == 2 and read(brief_file(repo, "sp")) == before, data)
        code, data = run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", "sp-bad", "--kind", "scout", "--report-to", bad,
                         "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p")
        check("new --report-to with %s: exit 2, no brief" % label, code == 2 and not os.path.exists(brief_file(repo, "sp-bad")), data)


def mailbox(tmp):
    """The commands a brief prints are run as they stand there: the note arrives, and the answer is where the brief says."""
    repo = make_repo(tmp, "with space")
    code, data = new_ship(repo, "m1")
    text = read(brief_file(repo, "m1")) if code == 0 else ""
    check("no brief tells a crewmate to message firstboat", code == 0 and "never with SendMessage" in text and text.count("SendMessage") == 1, data)
    commands = [line for line in re.findall(r"`(python [^`]*fb_inbox\.py[^`]*)`", text)]
    check("the brief holds the note command and the receipts command", len(commands) == 2, commands)
    argv = [shlex.split(one) for one in commands]

    def call(words):
        done = subprocess.run([sys.executable] + words[1:], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return json.loads(done.stdout.decode("utf-8").splitlines()[-1])

    made = call([word if word != "<text>" else "which port?" for word in argv[0]])
    notes = json.loads(read(os.path.join(repo, ".firstclaude", "inbox", made.get("id", "none") + ".json")))
    check("the note is saved under the task's name", made.get("outcome") == "created" and notes["source"] == "m1", (made, notes))
    subprocess.run([sys.executable, os.path.join(HERE, "fb_inbox.py"), "reply", "--repo", repo, made["id"], "8080"], stdout=subprocess.DEVNULL, check=True)
    handled = call(argv[1])["handled"]
    check("the receipts show the answer at the note's id", [(one["id"], one["reply"]) for one in handled] == [(made["id"], "8080")], handled)


def standing_text(tmp):
    """The user's standing text (fb_brief_include.py) is the last section of a ship's and a scout's brief."""
    repo = make_repo(tmp, "standing")
    home_file = os.path.join(os.environ["FIRSTBOAT_HOME"], "config", "brief-include.md")
    write(home_file, "Prefer small commits.\n")
    write(os.path.join(repo, ".firstclaude", "brief-include.md"), "## Report\nIn German.\n")
    code, data = new_ship(repo, "s1")
    text = read(brief_file(repo, "s1")) if code == 0 else ""
    check("the standing text of the home, then of the repo, ends a ship's brief",
          text.endswith("conflicts.\nPrefer small commits.\n\n## Report\nIn German.\n") and "\n# Home brief additions\n" in text, (data, text[-300:]))
    code, data = run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", "s2", "--kind", "scout", "--report-to", "m", "--ask", "a", "--step", "s",
                     "--done-when", "d", "--proof", "p")
    check("and a scout's", code == 0 and read(brief_file(repo, "s2")).endswith("In German.\n"), data)
    write(home_file, "Delivery contract: mode=local-only\n")
    code, data = new_ship(repo, "s3")
    check("a standing text that cannot be used: exit 2, nothing written", code == 2 and "must not carry" in data.get("error", "")
          and not os.path.exists(brief_file(repo, "s3")), data)
    os.remove(home_file)


def model_rules(tmp):
    """Without --model the user's rules file picks model and effort (fb_crew_dispatch.py)."""
    for name in ("TYPESAFE_API_KEY", "FM_DISPATCH_PROVIDER"):
        os.environ.pop(name, None)
    repo = make_repo(tmp, "ruled")
    write(os.path.join(repo, ".firstclaude", "crew-dispatch.json"), json.dumps({
        "rules": [{"when": "A typo fix.", "use": {"harness": "claude", "model": "opus", "effort": "low"}}], "default": {"harness": "claude", "effort": "high"}}))
    code, data = new_ship(repo, "r1")
    check("rules and no --rule: exit 3 with the rules, nothing written", code == 3 and [row["rule"] for row in data.get("rules", [])] == ["1", "default"]
          and not os.path.exists(brief_file(repo, "r1")), data)
    code, data = new_ship(repo, "r1", "--rule", "1")
    check("--rule 1: its model and effort stand in the header", code == 0 and "\nModel: opus\nEffort: low\nReport to:" in read(brief_file(repo, "r1")), data)
    code, data = new_ship(repo, "r2", "--rule", "default")
    check("--rule default: the default's effort, the kind's model", (data.get("model"), data.get("effort")) == ("sonnet", "high"), data)
    code, data = new_ship(repo, "r3", "--model", "fable")
    check("a named model wins, with no effort line", code == 0 and "\nModel: fable\nReport to:" in read(brief_file(repo, "r3")), data)
    code, data = new_ship(repo, "r4", "--rule", "7")
    check("a rule that is not there: exit 2", code == 2, data)


def main():
    skill_says_swarm()
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FIRSTBOAT_HOME"] = os.path.join(tmp, "firstboat")    # never the user's own standing text or model rules
        standing_text(tmp)
        mailbox(tmp)
        model_rules(tmp)
        # --- new, plain ship, no config.md
        repo = make_repo(tmp, "plain")
        code, data = new_ship(repo, "dates")
        check("new ship exits 0", code == 0, data)
        text = read(brief_file(repo, "dates"))
        check("a brief made by new passes its own check", data.get("check", {}).get("ok") is True, data)
        check("the header names every absolute path", "Worktree: %s-fc-dates" % repo in text and "Brief: %s/.firstclaude/briefs/dates.md" % repo in text, text[:300])
        check("branch defaults to fc/<slug>", "Branch: fc/dates" in text)
        check("the ask is kept word for word", "## The ask\nmake the date test stable\n" in text)
        check("steps are numbered", "1. find the flaky part\n2. fix it" in text)
        check("done when carries the proving command", "the test passes 20 times, proven by: `python test_dates.py`" in text)
        check("the Ship rule names the worktree", 'git -C "%s-fc-dates" rev-parse --show-toplevel' % repo in text)
        check("no Scout rule in a ship brief", "- Scout:" not in text)
        check("without a ship-command: do not push", "Do not push, do not merge" in text)
        check("a readable config.md: no config note", "config_note" not in data, data)
        check("no template marker is left", "\n?" not in text and "{" not in text.replace("{n}", ""), text)
        code, data = run("check", "--repo", repo, "--slug", "dates")
        check("check on it: exit 0, nothing missing", code == 0 and data.get("missing") == [], data)

        check("without --expect-minutes: no Expected minutes line", "Expected minutes" not in text and "expect_minutes" not in data, text[:300])
        code, data = new_ship(repo, "timed", "--expect-minutes", "45")
        timed = read(brief_file(repo, "timed")) if os.path.isfile(brief_file(repo, "timed")) else ""
        check("--expect-minutes 45: the header line Expected minutes: 45, above The ask, returned in the JSON, and the brief passes its check",
              code == 0 and "\nExpected minutes: 45\n" in timed.split("## The ask", 1)[0] and data.get("expect_minutes") == 45 and data.get("check", {}).get("ok") is True, data)
        for bad in ("0", "-5", "10000"):
            code, data = new_ship(repo, "timed-bad", "--expect-minutes=" + bad)
            check("--expect-minutes %s: exit 2, no brief" % bad, code == 2 and not os.path.exists(brief_file(repo, "timed-bad")), data)

        # --- new never overwrites
        before = read(brief_file(repo, "dates"))
        code, data = new_ship(repo, "dates")
        check("a second new on the same slug: exit 5", code == 5, data)
        check("the brief is unchanged", read(brief_file(repo, "dates")) == before)

        # --- config: ship-command, validate, branch prefix, model
        conf = make_repo(tmp, "conf", [("mode", "direct-PR"), ("branch-prefix", "crew/"), ("ship-command", "python ship.py"),
                                        ("validate", "python -m pytest"), ("validate", "ruff check .")])
        code, data = new_ship(conf, "x1", "--model", "sonnet")
        text = read(brief_file(conf, "x1"))
        check("with config: exit 0 and passes check", code == 0 and data.get("check", {}).get("ok"), data)
        check("branch takes the configured prefix", "Branch: crew/x1" in text)
        check("ship-command: push only through it", "Push only by running `python ship.py`" in text and "Do not push" not in text)
        check("ship-command: added as the last step", "3. When the work is committed and the proving command passes, run `python ship.py`" in text)
        check("validate rows: the commit-everything rule names them", "(`python -m pytest`; `ruff check .`)" in text)
        check("dialog rule: a dialog only the user can answer goes to firstboat at once, with the recommended choice",
              "only the user can answer" in text and "leave firstboat a note of one line at once: what it asks and the choice you recommend" in text, text)
        check("ask rule: a crewmate never opens a question dialog for the user; firstboat asks",
              "Never ask the user with a question dialog (AskUserQuestion)" in text and "firstboat asks the user" in text, text)
        check("hand-back rule: an irreversible act (a delete, a user-setting edit) goes back to firstboat, not done or asked",
              "hand it back to firstboat" in text and "a delete outside your worktree, an edit to a user setting" in text, text)
        check("dialog rule: the dialog line is one of the messages a crewmate sends",
              'Leave four kinds of note only: "started" (as soon as you have read this brief), a question, a dialog line, the final report.' in text, text)
        check("a subagent of the crewmate is told the brief's limits word for word in its own prompt", "word for word into its own prompt" in text, text)
        check_swarm("ship", text)
        check("memory rule: the crewmate follows the user's memory index while it works",
              "Follow the user's memory while you work: the MEMORY.md index" in text, text)
        check("ambition rule: the bold version, proven by a free check; no check, no claim; beyond scope is a proposal",
              "aim for its bold version (10x to 100x faster, safer or simpler, every past failure caught by a check)" in text
              and "a bold goal with no check is not claimed" in text
              and "goes to firstboat as a proposal with its check, not built unasked" in text, text)
        check("model: the agents line", "Your agents use sonnet." in text)
        check("model: the header names it, for the launcher", "\nModel: sonnet\n" in text, text[:300])
        check("model: the rule for the agents' models, at every start, with the limit line",
              "Opus or Fable for planning, splitting, briefs, design decisions and the check of a report; Sonnet first for building, Opus when the piece is hard or Sonnet failed at it once, Fable last." in text
              and "Name the model (`sonnet`, `opus` or `fable`) at every start of an agent." in text
              and "You've hit your Fable limit, resets ..." in text and "Fable by Opus, Opus by Sonnet; say so in the report." in text, text)
        code, data = new_ship(conf, "x2")
        check("model: a ship without --model gets sonnet", "\nModel: sonnet\n" in read(brief_file(conf, "x2")), data)
        code, data = new_ship(conf, "x3", "--model", "opus")
        check("model: --model opus is kept", "\nModel: opus\n" in read(brief_file(conf, "x3")), data)
        code, data = new_ship(conf, "x4", "--model", "gpt-9")
        check("model: a name claude does not take is refused", code == 2, data)

        # --- the ask carries the read-back; the rules from today's mistakes
        check("read-back: written into The ask as its own line", "## The ask\nmake the date test stable\nRead back to the user: %s\n" % READ_BACK in text, text)
        code, data = new_ship(repo, "rb")
        check("read-back: returned in the JSON with the note to put it in the dispatch message",
              data.get("read_back") == READ_BACK and data.get("read_back_note") == "Put this line, word for word, in the same message to the user as the dispatch, so a wrong reading is corrected before work starts.", data)
        check("proof rule: says what it does not test, tolerance paired with a content check, browsers muted",
              "A proof says what it does not test (an emulator or headless browser is not the device; list the gap under Skipped); pair any visual tolerance with a content check (element counts, text present) in each engine; every browser you launch runs muted." in text, text)
        check("cleanup rule: a missing worktree after landing is expected",
              "After your report firstboat may remove your worktree when it lands the task; a missing worktree after landing is expected, your commits are on the branch." in text, text)
        check("SHEET rule: a change the user will see names its sheet on a SHEET: line, in the Report block",
              "A change the user will see (a page, a screen, a layout) names its before/after sheet on a line of its own, `SHEET: <absolute path to the image>`, so firstboat opens it before any push question; the sheet shows that change, never the unchanged screen. Any other change (data, tests, docs, a script) writes `SHEET: none (no visible change)` on a line of its own and lists no screenshot as a sheet: a sheet opens on the user's screen." in text.split("## Report", 1)[-1], text.split("## Report", 1)[-1])
        check("SHEET rule: a change the user does not see writes SHEET: none and lists no sheet (2026-12-14)",
              "writes `SHEET: none (no visible change)` on a line of its own and lists no screenshot as a sheet" in text.split("## Report", 1)[-1], text.split("## Report", 1)[-1])

        # --- scout
        code, data = run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", "tz", "--kind", "scout", "--report-to", "mate",
                         "--ask", "where do we parse time zones", "--step", "list every file",
                         "--done-when", "the report lists the files", "--proof", "type report")
        text = read(brief_file(repo, "tz"))
        check("scout: exit 0 and passes check", code == 0 and data.get("check", {}).get("ok"), data)
        check_swarm("scout", text)
        check("scout: model defaults to opus", "\nModel: opus\n" in text, text[:200])
        check("scout: worktree none, read only in the repo", "Worktree: none, read only in %s" % repo in text)
        check("scout: branch -", "Branch: -\n" in text)
        check("scout: report file defaults under reports/", "Report file: %s/.firstclaude/reports/tz.md" % repo in text)
        check("scout: the Scout rule, no Ship rule", "- Scout: change no file except your report" in text and "- Ship:" not in text)
        check("scout: no commit, push or worktree rule", "Commit on your branch" not in text and "Do not push" not in text and "remove the worktree" not in text, text)
        check("scout: no wait rule", "fc_wait.py" not in text, text)
        check("scout: none of the ship-only rules (emulation, tolerance, mute, SHEET)",
              "emulates" not in text and "visual tolerance" not in text and "runs muted" not in text and "SHEET:" not in text, text)
        check("scout: the rules files are read in the repo, if present", "- Read AGENTS.md and CLAUDE.md in %s first, if present: they are this project's rules." % repo in text, text)
        check("scout: the Report section names the report file as the deliverable",
              text.split("## Report", 1)[-1].find("`%s/.firstclaude/reports/tz.md`, is your deliverable" % repo) > 0, text.split("## Report", 1)[-1])
        code, data = run("new", "--read-back", READ_BACK, "--repo", conf, "--slug", "look", "--kind", "scout", "--report-to", "mate",
                         "--ask", "where is the cache", "--step", "list it", "--done-when", "the report names it", "--proof", "type report")
        text = read(brief_file(conf, "look"))
        check("scout in a repo with ship-command and validate: passes check", code == 0 and data.get("check", {}).get("ok"), data)
        check("scout in that repo: no ship step, no push rule, no commit-everything rule", "python ship.py" not in text and "Commit everything" not in text and "Commit on your branch" not in text, text)
        text = read(brief_file(repo, "dates"))
        check("ship: the rules files are read in the worktree, if present", "- Read AGENTS.md and CLAUDE.md in %s-fc-dates first, if present: they are this project's rules." % repo in text, text)
        check("ship: the wait rule names the slug, and the Report section has no deliverable line", "--slug dates --minutes" in text and "is your deliverable" not in text)

        # --- bad input
        for label, args in (
            ("a ship without --worktree", ["new", "--read-back", READ_BACK, "--repo", repo, "--slug", "w", "--kind", "ship", "--report-to", "m", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p"]),
            ("a bad kind", ["new", "--read-back", READ_BACK, "--repo", repo, "--slug", "w", "--kind", "build", "--report-to", "m", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p"]),
            ("no step", ["new", "--read-back", READ_BACK, "--repo", repo, "--slug", "w", "--kind", "scout", "--report-to", "m", "--ask", "a", "--done-when", "d", "--proof", "p"]),
            ("a relative worktree", ["new", "--read-back", READ_BACK, "--repo", repo, "--slug", "w", "--kind", "ship", "--report-to", "m", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p", "--worktree", "rel/wt"]),
            ("a bad slug", ["new", "--repo", repo, "--slug", "a b", "--kind", "scout", "--report-to", "m", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p"]),
        ):
            code, data = run(*args)
            check(label + ": exit 2, nothing written", code == 2 and not os.path.exists(brief_file(repo, "w")), data)

        # --- read-back refused when missing, empty or multi-line
        base = ["new", "--repo", repo, "--slug", "rbx", "--kind", "scout", "--report-to", "m", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p"]
        for label, extra in (("missing", []), ("empty", ["--read-back", "  "]), ("multi-line", ["--read-back", "one\ntwo"])):
            code, data = run(*(base + extra))
            check("--read-back %s: exit 2, nothing written" % label, code == 2 and not os.path.exists(brief_file(repo, "rbx")), data)

        # --- no .firstclaude/ set up: refuse, write nothing, name the fix
        bare = os.path.join(tmp, "bare").replace("\\", "/")
        os.makedirs(bare)
        code, data = new_ship(bare, "b1")
        err = data.get("error", "")
        check("no crew.md and config.md: exit 6, nothing written", code == 6 and not os.path.exists(os.path.join(bare, ".firstclaude")), data)
        check("the error names both files and the fc_init.py command with the repo",
              "crew.md" in err and "config.md" in err and 'python "%s"' % os.path.join(HERE, "fc_init.py").replace("\\", "/") in err and '--repo "%s"' % bare in err, err)
        half = make_repo(tmp, "half")
        os.remove(os.path.join(half, ".firstclaude", "crew.md"))
        code, data = new_ship(half, "h1")
        check("only crew.md missing: exit 6, it names crew.md alone, no brief written",
              code == 6 and "crew.md" in data.get("error", "") and "config.md" not in data.get("error", "") and not os.path.exists(brief_file(half, "h1")), data)
        os.remove(os.path.join(half, ".firstclaude", "config.md"))
        write(os.path.join(half, ".firstclaude", "crew.md"), "# Crew\n")
        code, data = new_ship(half, "h2")
        check("only config.md missing: exit 6, it names config.md alone", code == 6 and "config.md" in data.get("error", "") and "crew.md" not in data.get("error", ""), data)
        broken = make_repo(tmp, "broken")
        with open(os.path.join(broken, ".firstclaude", "config.md"), "wb") as fh:
            fh.write(b"\xff\xfe\x00bad")
        code, data = new_ship(broken, "k1")
        check("a config.md that exists but cannot be read: the brief is written, with a config note", code == 0 and "config_note" in data, data)

        # --- check finds what a hand-written brief lacks
        hand = make_repo(tmp, "hand")
        write(brief_file(hand, "old"), "# old\n\nKind: ship\nWorktree: /x\nBranch: fc/old\nBrief: /b\n\n## The ask\ndo it\n\n## Done when\nit works\n\n## Rules\n- Commit.\n")
        code, data = run("check", "--repo", hand, "--slug", "old")
        missing = data.get("missing", [])
        check("check on a short brief: exit 1", code == 1, data)
        check("it names Report to, the proving command, the AGENTS.md line, the re-read line, the dialog line, the mailbox line, the Report section",
              set(missing) == {"report to", "done when with a proving command", "the AGENTS.md line", "the re-read line", "the dialog line", "the mailbox line", "the Report section"}, missing)
        code, data = run("check", "--repo", hand, "--slug", "none")
        check("check on a missing brief: exit 3", code == 3, data)

        # --- append keeps everything above
        before = read(brief_file(repo, "dates"))
        code, data = run("append", "--repo", repo, "--slug", "dates", "--heading", "Fix sent back", "--text", "The test still fails on Mondays.", "--text", "Run it with TZ=UTC.", "--time", T1)
        after = read(brief_file(repo, "dates"))
        check("append exits 0", code == 0, data)
        check("append keeps every byte above", after.startswith(before))
        check("append adds the dated heading and the lines", after[len(before):] == "\n## Fix sent back (%s)\nThe test still fails on Mondays.\nRun it with TZ=UTC.\n" % T1, after[len(before):])
        code, data = run("check", "--repo", repo, "--slug", "dates")
        check("still passes check after append", code == 0, data)
        code, data = run("append", "--repo", repo, "--slug", "nope", "--heading", "x", "--text", "y")
        check("append to a missing brief: exit 3", code == 3, data)

        # --- CRLF kept
        crlf = make_repo(tmp, "crlf")
        write(brief_file(crlf, "c"), read(brief_file(repo, "dates")), newline="\r\n")
        run("append", "--repo", crlf, "--slug", "c", "--heading", "Note", "--text", "one line", "--time", T1)
        raw = read(brief_file(crlf, "c"))
        check("append on a CRLF brief: no bare LF", raw.count("\n") == raw.count("\r\n"), repr(raw[-60:]))
        run("retarget", "--repo", crlf, "--slug", "c", "--report-to", "mate2")
        raw = read(brief_file(crlf, "c"))
        check("retarget on a CRLF brief: still no bare LF, line changed", raw.count("\n") == raw.count("\r\n") and "Report to: mate2\r\n" in raw)

        # --- retarget
        before = read(brief_file(repo, "dates"))
        code, data = run("retarget", "--repo", repo, "--slug", "dates", "--report-to", "mate-2")
        after = read(brief_file(repo, "dates"))
        check("retarget exits 0 and names the old value", code == 0 and data.get("from") == "mate" and data.get("to") == "mate-2", data)
        check("retarget changes only the Report to line", after == before.replace("Report to: mate\n", "Report to: mate-2\n", 1))

        # --- promotion of a scout
        before = read(brief_file(repo, "tz"))
        wt = repo + "-fc-tz"
        code, data = run("append", "--repo", repo, "--slug", "tz", "--heading", "Promoted to ship", "--promote",
                         "--worktree", wt, "--done-when", "times parse in UTC", "--proof", "python test_tz.py",
                         "--text", "User: fix the parsing.", "--text", "1. Change parse_tz.", "--time", T1)
        after = read(brief_file(repo, "tz"))
        check("promote exits 0 and names the header lines it changed", code == 0 and data.get("header_changed") == ["Kind", "Worktree", "Branch"], data)
        check("promote: header is ship, with the worktree and fc/<slug>", "Kind: ship\n" in after and "Worktree: %s\n" % wt in after and "Branch: fc/tz\n" in after)
        check("promote: the scout part below the header is unchanged",
              after.split("## The ask", 1)[1].startswith(before.split("## The ask", 1)[1]))
        tail = after.split("## Promoted to ship (%s)" % T1, 1)[-1]
        check("promote: new done when, Ship rule and commit rule, with the replace line",
              "proven by: `python test_tz.py`" in tail and "These rules replace the Scout rule above:" in tail and "- Ship: before the first edit" in tail and "- Commit on your branch." in tail, tail)
        check("promote: the wait rule comes with it, filled in", "fc_wait.py\" declare --repo \"%s\" --slug tz --minutes" % repo in tail and "{" not in tail, tail)
        code, data = run("append", "--repo", repo, "--slug", "dates", "--heading", "P", "--promote", "--worktree", wt, "--done-when", "d", "--proof", "p", "--text", "x")
        check("promote on a ship brief: exit 3", code == 3, data)

        # --- review 2, #22: a slug or a --time with a line break at the end
        code, data = run("check", "--repo", repo, "--slug", "dates\n")
        check("a slug ending in a line break: exit 2", code == 2, data)
        before = read(brief_file(repo, "dates"))
        code, data = run("append", "--repo", repo, "--slug", "dates", "--heading", "Fix", "--text", "x", "--time", T1 + "\n")
        check("a --time ending in a line break: exit 2, the brief unchanged", code == 2 and read(brief_file(repo, "dates")) == before, data)

        # --- review 2, #17: a --text with a line break, or a character Python reads as one
        before = read(brief_file(crlf, "c"))
        for value, what in (("first\nsecond", "a line break"), ("first second", "U+2028"), ("first\x0csecond", "a form feed"), ("first\x85second", "U+0085")):
            code, data = run("append", "--repo", crlf, "--slug", "c", "--heading", "Fix", "--text", value, "--time", T1)
            check("append --text with %s: exit 2, the CRLF brief unchanged" % what, code == 2 and read(brief_file(crlf, "c")) == before, data)
        code, data = run("retarget", "--repo", crlf, "--slug", "c", "--report-to", "mate 3")
        check("retarget --report-to with U+2028: exit 2", code == 2 and read(brief_file(crlf, "c")) == before, data)

        # --- review 2, open question: a promotion in a repo with validate rows
        run("new", "--read-back", READ_BACK, "--repo", conf, "--slug", "pv", "--kind", "scout", "--report-to", "m", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p")
        code, data = run("append", "--repo", conf, "--slug", "pv", "--heading", "Promoted to ship", "--promote", "--worktree", conf + "-fc-pv",
                         "--done-when", "ok", "--proof", "python t.py", "--text", "go", "--time", T1)
        tail = read(brief_file(conf, "pv")).split("## Promoted to ship", 1)[-1]
        check("promote in a repo with validate rows brings the commit-everything rule that new gives a ship", code == 0 and "(`python -m pytest`; `ruff check .`)" in tail and "Push only by running `python ship.py`" in tail, tail)

        # --- review 2, open question: a brief that appears after new looked for it
        sys.path.insert(0, HERE)
        import fc_brief
        before = read(brief_file(repo, "dates"))
        real_exists = fc_brief.os.path.exists
        fc_brief.os.path.exists = lambda p: False if p.endswith("dates.md") else real_exists(p)
        try:
            code = fc_brief.main(["new", "--read-back", READ_BACK, "--repo", repo, "--slug", "dates", "--kind", "scout", "--report-to", "m", "--ask", "a",
                                  "--step", "s", "--done-when", "d", "--proof", "p"])
        finally:
            fc_brief.os.path.exists = real_exists
        check("a brief that appears between the look and the write is not overwritten: exit 5", code == 5 and read(brief_file(repo, "dates")) == before, code)
        leftovers = [n for n in os.listdir(os.path.join(repo, ".firstclaude", "briefs")) if n.endswith(".tmp")]
        check("and no temp file is left", leftovers == [], leftovers)

        # --- review 2, #16: an ask whose line starts a new section
        code, data = run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", "hd", "--kind", "scout", "--report-to", "m", "--ask", "## Context\nfix the date parser",
                         "--step", "s", "--done-when", "d", "--proof", "p")
        check("an ask with a '## ' line: exit 2, it names the ask, nothing written", code == 2 and "the ask" in data.get("error", "") and not os.path.exists(brief_file(repo, "hd")), data)
        code, data = run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", "hd", "--kind", "scout", "--report-to", "m", "--ask", "# Context\nfix the date parser",
                         "--step", "s", "--done-when", "d", "--proof", "p")
        check("an ask with a '# ' line is the user's words and passes", code == 0 and data.get("check", {}).get("ok") is True, data)

        # --- review 2, #24: a backtick in the proof of a promotion
        run("new", "--read-back", READ_BACK, "--repo", repo, "--slug", "tz2", "--kind", "scout", "--report-to", "mate", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p")
        before = read(brief_file(repo, "tz2"))
        code, data = run("append", "--repo", repo, "--slug", "tz2", "--heading", "Promoted to ship", "--promote", "--worktree", repo + "-fc-tz2",
                         "--done-when", "ok", "--proof", "a`b", "--text", "go", "--time", T1)
        check("promote with a backtick in --proof: exit 2, the brief unchanged", code == 2 and read(brief_file(repo, "tz2")) == before, data)

        # --- review 2, #25: a --repo that does not exist
        ghost = os.path.join(tmp, "ghost").replace("\\", "/")
        code, data = run("new", "--read-back", READ_BACK, "--repo", ghost, "--slug", "s3", "--kind", "scout", "--report-to", "m", "--ask", "a", "--step", "s", "--done-when", "d", "--proof", "p")
        check("new with a --repo that does not exist: exit 2, nothing created", code == 2 and not os.path.exists(ghost), data)

        leftovers = [n for n in os.listdir(os.path.join(repo, ".firstclaude", "briefs")) if n.endswith(".tmp")]
        check("no temp file is left behind", leftovers == [], leftovers)
        spaced_names(tmp)

    print()
    if FAILED:
        print("%d check(s) failed" % len(FAILED))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
