# Adapt per repo: set these before the first run; the rest of the file is generic.
#   REMOTE        the push URL of the repo (https://github.com/OWNER/REPO.git).
#   TRUNK         the path prefix whose changes reach the user instead of the fixer ("src/");
#                 leaf_answer() matches it anywhere in a path, so a UI folder holding its own
#                 src/ makes every answer naming it ask: pick a prefix no other folder uses.
#   DOCS          the folder of the numbered documents ("docs/"): its DECISIONS.md and
#                 OPEN_QUESTIONS.md hold the ids, and a change there selects only the drills that
#                 open it.
#   FRONTEND      the repo's UI folder: a range touching it runs the npm gate and the optional
#                 ui-compare step; set it to a folder that never exists when the repo has no UI.
#   the branch    "main" is written out in fetch(), the ls-remote of step_push (refs/heads/main)
#                 and its git push target (head + ":refs/heads/main"); origin/main in messages. For --pr also in
#                 open_pull_request() (--base main), the gh pr create of step_pull_request() and
#                 the refusal in branch_for_pull_request().
#   MEMORY_FILES  the agent memory files that select drill_boundaries (AGENTS.md, CLAUDE.md).
#   RUFF          the linter the lint step runs and tests/drill_ruff.py checks; drop the lint
#                 step's ruff calls if the repo has another linter.
#   the CI workflow  "verify.yml" in the gh run list of the ci step.
#   the drill glob   tests/drill_*.py (select_drills, run_one, drops_expects, CI_FAIL, and
#                 mutation_check.drills_naming); the extra drills drill_ruff.py, drill_pyright.py,
#                 drill_boundaries.py in select_drills run only when the file exists.
#   PROJECT_*     the env names (PROJECT_SHIP_STUB, PROJECT_SHIP_TRIES, PROJECT_SHIP_MODEL,
#                 PROJECT_SHIP_CHILD, PROJECT_REVIEW_CHILD, ...); rename to the repo's prefix and
#                 in tests/drill_ship.py.
#   ui-compare    optional: for a range touching FRONTEND the ui_compare() step runs
#                 ~/.claude/skills/ui-compare/ui_compare.py and prints its one-line result; it is
#                 skipped when that skill or the repo's .ui-compare.json is missing, and never
#                 blocks a push.
#   ship_briefs/  review.md, verify.md, fix.md, document.md, pull_request.md and
#                 pull_request_check.md name the repo's paths and rules; rewrite them from the
#                 target's own AGENTS.md.
#   second_review.py  who reviews a --pr run that touches TRUNK: claude (also without a setting),
#                 codex, copilot or off, named in .claude/ship.local.json (gitignore it); its
#                 private folders come from the repo's guard_private_paths.py.
#   state folder  .claude/orchestration/ship_runs and ship_log.jsonl in the main checkout (gitignore it).
# Keep the no-mistakes notice below and THIRD_PARTY_NOTICES.md (MIT, Kun Chen).
"""The push pipeline: an agent runs this in the background instead of `git push`.

    python .claude/hooks/ship.py [--pr] [--intent TEXT | --intent-file F]
    python .claude/hooks/ship.py --resume <run id> --answer "<finding id>: fix|drop|not a defect because ..."
             (also approve, the owner's word only, once the fix rounds of the branch are used up)
    python .claude/hooks/ship.py --status
    python .claude/hooks/ship.py --revert-check BASE     (the CI step: undo src/, a drill must fail)

Portions ported from no-mistakes, Copyright (c) 2026 Kun Chen, MIT License (the step order of
AllSteps, the fix-and-rerun loop of executeStep, the protected-path refusal, the review-approved
push head, the no-force ls-remote check and the CI polling; THIRD_PARTY_NOTICES.md).

Run from a checkout whose HEAD is ahead of origin/main. On main or a detached HEAD the run lands on
main; on any other branch it pushes that branch, and with --pr it opens its pull request (both
below). The caller's checkout is never edited:
the run adds a detached worktree of its HEAD under the system temp folder and works there, with
the git hooks active. The steps run in this fixed order:

1. intent    --intent text, else the commit subjects, any cited #N (gh issue view, best effort)
             and the heading line of every cited D-xxx. Never blocks.
2. rebase    fetch and rebase onto origin/main. A conflict in src/ asks; a leaf conflict goes
             to the fixer, at most PROJECT_SHIP_TRIES (default 3) times. A D- or Q- heading the
             range adds that origin/main already has with other text asks (renumber).
3. review    one read-only opus child judges the range diff against the intent, bloated drills
             included; findings are defects or questions (questions only go into the record),
             each with a severity: error (a wrong, invented or silently filled value in what the
             product gives out, data lost or sent out, or money spent without the gate or a record),
             warning (any other real defect), info; ship_briefs/review.md defines them.
             From the second run of a branch on, the prompt also lists what its earlier runs raised
             and how each was answered (earlier_findings), so an answered one is not raised again,
             and each new finding says whether it sits in code an earlier fix added (in_fix).
             A retry (a fresh ship of a branch whose earlier commits a run already reviewed)
             reads only the commits added since that reviewed commit, here and in verify, when
             the earlier run's record proves it: the reviewed commit is an ancestor of HEAD, its
             patch-id is unchanged by the rebase and that run's verify step closed every finding.
             Anything unproven reads the whole range.
4. verify    one fresh opus child per defect. A leaf defect is fixed only when confirmed, then
             rechecked, at most 3 tries; a refuted one is dropped and logged. A src/ defect is
             asked with the verdict and evidence attached as advice, never hidden.
             The verifier states a severity of its own; the higher of the two counts, and one not
             stated counts as error (weigh). Only an error is fixed or asked: a confirmed warning
             or info stays open, stands with its severity in the run record and in the text of the
             pull request, and nowhere else.
             A run that ended with a finding answered fix, by a person or by the fixer, is one fix
             round of its push range, which starts anew once the branch reached GitHub
             (earlier_runs, fix_round, count_rounds). From the run after round
             FIX_ROUNDS (3) on, the fixer is not called for a finding: every confirmed one goes to
             the owner, who may also answer "approve": it is accepted as it is, does not stop the
             run and stays listed as open in the run record and in the text of every later pull
             request run.
5. test      the targeted drills (changed drills, the drills mutation_check.drills_naming
             selects for a changed file, for a docs/*.md only the drills that open it,
             drill_ruff, drill_pyright when a .py changed, drill_boundaries when a .md, AGENTS.md
             or CLAUDE.md changed), then the rest of the gate before anything is pushed: the
             per-commit rule "every src/ change carries a drill" (python tests/commit_range.py,
             and, for a range touching frontend/, npm ci, npm run lint, build and test:ui
             with C:/Program Files/nodejs on PATH. The full python tests/run_drills.py run is
             not made here: GitHub Actions runs it for the pushed commit. Then the
             revert-and-rerun of mutation_check.py
             for a src/ .py change, except a file whose change leaves every statement as it was
             (comments, docstrings and layout: the syntax trees without docstrings are equal),
             which is skipped and recorded as comment_only. A red drill or frontend command goes to the fixer when the
             range is leaf only; with a src/ change in the range it asks, as does an unpinned
             src/ file and any commit_range finding (only a new commit can repair a commit's
             shape). The fixer and the ask get the drill's name, every line of its whole output
             that holds FAIL, then the tail, so a long log no longer cuts the failing expect off.
5a. try      runs of a branch that change src/ .py code only (not comments only): one fresh read-only
             child (ship_briefs/try.md, the limits of every child, the guards on) gets the intent and
             the diff and writes at most TRY_MOST_CASES (12) snippets of invented input no drill
             covers. Each runs once in try_sandbox.py (python -I -B, src/ first on sys.path, no
             credential in its environment), which refuses the network, new processes, the paid
             scripts, the private folders and any write; a refused case is printed, not
             counted. A case has PROJECT_SHIP_TRY_CASE_SECONDS (20), the step PROJECT_SHIP_TRY_SECONDS
             (300); there is no second round. The cases the last earlier run of the branch saw fail
             run first, except one answered "not a defect because ...", each with what it gave
             then (earlier); a dismissed one is not run again and stays in run["tried"] as that
             run recorded it, marked carried (earlier_dismissed), so it never drops off the page. Every case that was compared and went as wanted runs once more, in
             the same sandbox and time limit, against src/ of the base version (git archive into
             a temp folder): before is what came back, "not possible, new" when that run finds the file or name
             is not there, or before_why when it could not run. run["tried"] keeps
             [{case, result, ok, checked, now, normal, earlier, before, before_ok, before_why}];
             checked is true only when the sandbox counted an assert that can fail as run, or the
             wanted exception came; now is the value alone; normal marks an ordinary input. A crash, a wrong value (AssertionError) or a missing refusal is a
             defect finding TRY<n> on the src/ route: verified; a confirmed error asks (kind try_defect),
             and "fix" or "drop" hands the change back with no pull request and says why in the run
             (no_pr); not confirmed, it stays open and is counted. The fix is the session's, with a
             drill case; its new run tries the case again, and CI runs the tests and the
             revert-and-rerun on the fixed branch.
6. document  one read-only child names the owner note of each stale fact; a leaf gap goes to the
             fixer once, anything else is logged. A gap under .claude/, which the fixer cannot
             edit, and a gap the fixer left unchanged print "not applied: <file>" and are
             recorded as not_applied.
7. lint      ruff format and ruff check --fix on the changed .py files outside src/, then
             drill_ruff; a src/ lint failure asks, a leaf one goes to the fixer.
8. push      only a HEAD that descends from the reviewed commit, never forced; when origin/main
             moved, rebase once more and test again first, for at most MAIN_MOVES (3) moves;
             a fourth fails the run with the count. When the rebase changed the reviewed diff
             (patch-id), review and verify run again on the rebased range before that test.
             A push refused as non-fast-forward or "fetch first" (origin/main moved after the
             look) takes that rebase path PUSH_RACES (1) more time; a second refusal fails.
9. ci        poll verify.yml for the pushed commit, which runs every drill (the step's result
             says gate "ci"); a red leaf run goes to the fixer and steps 5-8 again; a red drill
             that step 5 did not select is logged as selection_miss. A run GitHub never started
             (no run for the commit, a run without jobs or whose jobs have no steps; never read
             from the log text) has the reason "CI not started (GitHub Actions minutes or
             billing)" and the full python tests/run_drills.py run is made here on the pushed
             commit instead, through the memory gate: green is the ci step's pass (gate "local",
             with the reason), red is handled like a red CI run. A started run still going when
             PROJECT_SHIP_CI_TIMEOUT ends takes the same way (reason "CI did not finish in time"). A commit can reach main before
             the full suite is green; a red result is fixed after landing.

A run without --pr whose range changes only note files takes the short path; on a branch the range is
what no push has reviewed or tested yet, and the page of the pull request names those commits as not
reviewed. A note file is a path
ending in .md, except AGENTS.md and CLAUDE.md at the top level and every path under .claude/ or
.github/, which steer agents and reviewers; the names before a rename count too, so
a deleted or renamed non-note file takes the full pipeline, as does a repo without
tests/drill_boundaries.py. The short path starts no model child: it takes the slot, rebases (a
conflict fails the run, no fixer), runs tests/drill_boundaries.py alone (red: nothing is pushed,
exit 3), pushes as step 8 (a moved origin/main reruns drill_boundaries.py, no review) and runs the
ci step (red CI ends the run as landed with CI red, no fixer). Skipped: intent, review, verify, try,
document and lint, Ruff, Pyright, the targeted drills and the src/ revert-and-rerun; the console,
its last line, the run record (short_path) and the ship_log line say so.

Review through test, every retest after a rebase and the fixes of a --resume pass a memory
gate: a run enters while fewer than PROJECT_SHIP_SLOTS (3) runs are inside and more than
PROJECT_SHIP_MIN_FREE_GB (6) of physical memory is free, holding a slot file in ship_slots/ of the
main checkout's .claude/orchestration. A run that waits prints and records "waiting: <n> runs
inside, <x> GB free" (--status shows it) and checks again every 30 s; a slot whose holder
process is gone is taken over.

After every fixer call any src/ path the fixer changed is restored and the user is asked. The
fixer may also answer "not a defect because ...": on a leaf problem the change is dropped, with no
ask and no ship_log line, except in the document step, where the run goes on to lint; an
answer with needs_main set or naming src/ still asks. Fix commits are normal commits, subject
`ship: <step> fix - <summary>`.

A push of a branch (push_only) never writes to origin/main and never rewrites the branch, and
runs every step above on the commits no push has covered yet (new_commits):
- review and verify read the commits after the last one whose review closed every finding (since);
  a run handed back for a fix did not close it, so its commits are read again with the fix. The first
  push of a branch, or one whose reviewed commit a rebase removed, which is said, starts at the
  merge base with origin/main.
- test, try, document and lint take the commits after the last one the pipeline pushed (tested), so
  what a stopped run did not push is tested again.
- main merged into the branch does not read as the branch's change (range_start).
- rebase, review by the chosen reviewer, verify and push work as told for --pr below.
The run ends as pushed (exit 0) or, with CI left red, as pushed_ci_red (exit 3).

With --pr the run ends in a pull request of the caller's branch and nothing in it writes to
origin/main; it never merges. It refuses to start on main or on a detached HEAD. When pushes of the
branch covered every commit, review, verify, test, try, document and lint are skipped (covered);
commits no push covered are printed, and only they go through those steps. What differs:
- text: a step of its own right after rebase: one read-only child writes the sentences and graphs of
  the page (ship_briefs/pull_request.md), a second one checks them against the code. No
  text at all, or a failing child, stops the run there, before the review. The text is written again
  at the pull_request step only when a commit, a case to ask about or an owner's answer came after
  it; what the first writing raised stays.
- rebase: the branch is never rewritten, so a later push of it stays a fast-forward. The base is the
  merge base with origin/main; a conflict with origin/main, or a branch on GitHub that holds commits
  this one lacks, fails the run before any review is paid for.
- review: a range that touches src/ is reviewed by the program the owner chose in
  .claude/ship.local.json of the main checkout (second_review.py): claude, codex, copilot or off;
  without the file a fresh Claude. A value it does not know is refused before the run starts. A
  chosen program that is missing, not signed in or fails is replaced by a fresh Claude; the run goes
  on and the pull request says who reviewed and why ("Reviewed src/: Claude, because <reason>"). The
  prompt holds the whole range; "Reviewed the files outside src/" names who read those in each round
  when that was not the same. off: no AI reads a branch and the page says so under Risk; commits
  pushed that way are read once a reviewer is chosen again. A push to main is still reviewed by Claude.
- verify: a src/ finding the verifier did not confirm does not ask; it stays open and is counted.
- test: no drill runs with --pr. verify.yml runs the full suite, commit_range.py and --revert-check for
  the pushed branch. When GitHub starts no run, the ci step makes all three here.
- push: to the caller's branch, never forced. The text of its open pull request gets a warning on
  top that it is out of date, until the checks are green and the text is written anew.
- ci: red CI opens no pull request, whatever the answer to its ask is.
- pull_request: pr_text.py sets the page from the checked text, the facts of this run and those of
  the pushes it builds on (review rounds, open findings, documentation gaps, tried cases; one tried
  before src/ changed again says so, branch_tries), and holds the must-read rule. The open pull request of the branch is reused: its title and text are
  replaced, what people wrote below the mark stays, a text ship.py did not write is left alone. The
  number of open findings stands in the text, what they say does not, except the approved ones and
  the confirmed warnings and infos (listed_findings), named in a fold. Proof holds only what ran:
  first a table of at most three tried cases (table_rows: a normal input, one that gives no value
  or is refused, one that was wrong before and is right now; columns What goes in, Before, Now),
  then four lines ship.py picks (proof_headline), then a fold of every row; a check that failed is
  counted above the fold, one that did not run, a Before included, stands under Risk. Unusual
  inputs counts only the compared ones ("10 checked, all correct") and names a normal input that
  did not go as wanted, which then rules out "all correct"; one that ran with no right
  answer given is counted in the fold's title, and the writer may ask about at most two of them
  under You decide, each checked against the recorded case and output (pr_text.questions). The writing child
  never stops a run: a bug, a doubt or an entry of its answer that cannot be used stands in the text
  under a heading of its own and as a warning in run["writer_raised"], and it is told what was
  answered to the findings of the branch (settled_answers). Only no text at all, or a failing child
  or gh, fails the step. The text is kept as
  ship_runs/<run id>.pr.md.
The run ends as pr_open (exit 0) or, with CI left red, as pr_ci_red (exit 3), never as landed.

Every git fetch is tried 3 times, with a growing pause (PROJECT_SHIP_RETRY_PAUSE, 5 s), when it
fails on DNS or a connection, not on authentication; the push is tried 3 times when the server
fails it ("remote: fatal error", "remote rejected" without "non-fast-forward"). A run that failed
at the text, the push or the pull request step keeps its tree, and --resume <run id> with no answer
restarts it at that step.

Exit 0: landed and CI green (or nothing to push). Exit 2: asks the user in
.claude/orchestration/ship_runs/<run id>.ask.md, worktree kept, continue with --resume. Exit 3:
nothing landed after 3 tries, or the user's answer hands the change back to the session, or CI
stayed red, all logged; or the fixer answered "not a defect" on a leaf problem before the push,
not logged (in the CI step the change has landed, so the run ends as landed with CI red, logged);
the worktree is removed; a hand-back first prints the SHAs of the run's own fix commits
(cherry-pick them, oldest first), which are otherwise lost with the tree, and keeps them in the
record as kept_commits. Exit 1: the pipeline itself failed, worktree kept.

The run record .claude/orchestration/ship_runs/<run id>.json of the main checkout is written after
every step, and every finished or stopped run adds one line to
.claude/orchestration/ship_log.jsonl, except a leaf "not a defect" drop before the push.
A run cut off with its session is not resumed; --status prints one line per such run, and first
removes the ship tree of every run that is no longer running (one that ended with its tree left,
one whose process is gone); an asking or failed run keeps its tree.

PROJECT_SHIP_STUB=<json file> {"review": [...], "verify": [...], "fix": [...], "document": [...], "try": [...],
"pull_request": [...], "pull_request_check": [...]}
replaces every claude child with the next answer of its role (a fix answer may carry
"write": {path: text}, written into the worktree); PROJECT_SHIP_GH_STUB=<json file>
{"run list": [...], "run view": [...], "issue view": [...], "pr list": [...], "pr create": [...],
"pr edit": [...]} replaces gh, the last answer of a
key repeating. PROJECT_SHIP_REMOTE, PROJECT_SHIP_STATE, PROJECT_SHIP_CI_POLL, PROJECT_SHIP_CI_TIMEOUT,
PROJECT_SHIP_TRIES, PROJECT_SHIP_LOCK_POLL, PROJECT_SHIP_FREE_GB_FILE and PROJECT_SHIP_MODEL move the remote,
the record and slot folder and the limits for the drill (tests/drill_ship.py); PROJECT_SHIP_FRONTEND, a JSON list of
argument lists, replaces the npm commands of the frontend gate; PROJECT_SHIP_UI_COMPARE and
PROJECT_SHIP_UI_COMPARE_TIMEOUT replace the ui-compare skill script and its time limit.

"""

import argparse
import ast
import concurrent.futures
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

HOOK_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOK_DIR))

import mutation_check
import pr_text
import second_review
from guard_private_paths import PROTECTED_FOLDERS

BRIEFS = HOOK_DIR / "ship_briefs"
RUFF = [sys.executable, "-m", "ruff"]
REMOTE = "https://github.com/OWNER/REPO.git"
STEPS = ("intent", "rebase", "review", "verify", "test", "try", "document", "lint", "push", "ci")
PULL_REQUEST = "pull_request"
PR_STEPS = (*STEPS[:2], "text", *STEPS[2:], PULL_REQUEST)
COVERED = ("review", "verify", "test", "try", "document", "lint")
TRUNK = "src/"
DOCS = "docs/"
MEMORY_FILES = ("AGENTS.md", "CLAUDE.md")
READ_TOOLS = "Read,Grep,Glob"
READ_DENIED = "Bash,PowerShell,Edit,Write,NotebookEdit,WebFetch,WebSearch"
FIX_TOOLS = "Read,Grep,Glob,Edit,Write"
FIX_DENIED = "Bash,PowerShell,NotebookEdit,WebFetch,WebSearch"
OUTPUT_TAIL = 6000
LONG_LINE = 2000
LONG_LINE_KEPT = 200
FINISHED = ("landed", "empty", "dropped", "handed_back", "landed_ci_red", "pr_open", "pr_ci_red")
FINISHED += ("pushed", "pushed_ci_red")
EXIT_CODES = {
    "landed": 0,
    "empty": 0,
    "failed": 1,
    "asking": 2,
    "dropped": 3,
    "handed_back": 3,
    "landed_ci_red": 3,
    "pr_open": 0,
    "pr_ci_red": 3,
    "pushed": 0,
    "pushed_ci_red": 3,
}
EARLIER_REVIEW = "an earlier run without --pr reviewed it"
SHA = re.compile(r"[0-9a-f]{40}")
ANSWER = re.compile(r"^\s*([A-Z]+\d+)\s*:\s*(.+?)\s*$", re.DOTALL)
CI_FAIL = re.compile(r"FAIL\s+(drill_\w+\.py)")
DRILL_FAIL = re.compile(r"^FAIL\s+(drill_\w+\.py)", re.MULTILINE)
GH_STAMP = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+Z$")
DRILLS_FAILED = re.compile(r"^FAILED: (.+)$", re.MULTILINE)
NET_TRIES = 3
AUTH_FAILED = re.compile(
    r"authentication failed|could not read (?:username|password)|permission denied"
    r"|invalid username|repository not found|returned error: 40[13]",
    re.IGNORECASE,
)
NETWORK_FAILED = re.compile(
    r"could not resolve host|temporary failure in name resolution|name or service not known"
    r"|connection (?:timed out|reset|refused)|timed out|failed to connect|unable to access"
    r"|early eof|rpc failed|remote end hung up|network is unreachable",
    re.IGNORECASE,
)
NOT_STARTED_REASON = "CI not started (GitHub Actions minutes or billing)"
TIMED_OUT_REASON = "CI did not finish in time (PROJECT_SHIP_CI_TIMEOUT)"
NODE_DIR = r"C:\Program Files\nodejs"
FRONTEND = "frontend/"
GATE_SECONDS = 1800
UI_COMPARE_SECONDS = 600
HEAVY = ("review", "verify", "test", "try")
STEERING = ("AGENTS.md", "CLAUDE.md")
STEERING_DIRS = (".claude/", ".github/")
NOTE_STEPS = ("rebase", "boundaries", "push", "ci")
NOTE_HEAVY = ("rebase", "boundaries")
SHORT_PATH = (
    "short path: only note files changed, so drill_boundaries.py was the one check before the"
    " push; skipped: the intent, review, verify, try, document and lint steps (no model child),"
    " Ruff, Pyright, the targeted drills and the src/ revert-and-rerun"
)
SLOTS_DIR = "ship_slots"
SLOTS = 3
MIN_FREE_GB = 6.0
LOCK: dict[str, str | None] = {"path": None, "run": None}
MAIN_MOVES = 3
PUSH_RACES = 1
FIX_ROUNDS = 3
TRY_MOST_CASES = 12
TRY_CASE_SECONDS = 20
TRY_SECONDS = 300
STUBS: dict[str, dict | None] = {"claude": None, "gh": None}


class ShipError(Exception):
    full = ""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def limit(name, default):
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def tries():
    return limit("PROJECT_SHIP_TRIES", 3)


def remote():
    return os.environ.get("PROJECT_SHIP_REMOTE") or REMOTE


def repo_path(work, path):
    path = str(path).strip().replace("\\", "/")
    top = str(work).replace("\\", "/").rstrip("/") + "/"
    if path.lower().startswith(top.lower()):
        path = path[len(top) :]
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def is_trunk(path):
    return str(path).replace("\\", "/").startswith(TRUNK)


def fixer_can_edit(path):
    return not str(path).replace("\\", "/").startswith(".claude/")


def leaf_ask(ask):
    return (
        ask["step"] == "verify"
        and ask["kind"] not in ("main_defect", "hook_defect")
        and not is_trunk(ask["file"])
        and fixer_can_edit(ask["file"])
    )


def git(folder, *args, check=True, env=None, timeout=600):
    done = subprocess.run(
        ["git", *args],
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )
    if check and done.returncode != 0:
        detail = (done.stderr or done.stdout).strip()
        error = ShipError("git " + " ".join(args[:3]) + " failed: " + detail[:400])
        error.full = detail
        raise error
    return done


def transient_network(text):
    return NETWORK_FAILED.search(text) is not None and AUTH_FAILED.search(text) is None


def server_rejected(text):
    lowered = text.lower()
    if main_moved(text):
        return False
    return "remote: fatal error" in lowered or "remote rejected" in lowered


def main_moved(text):
    lowered = text.lower()
    return "non-fast-forward" in lowered or "fetch first" in lowered


def git_retrying(folder, *args, again, timeout=600):
    pause = float(os.environ.get("PROJECT_SHIP_RETRY_PAUSE") or 5)
    for attempt in range(1, NET_TRIES + 1):
        try:
            return git(folder, *args, timeout=timeout)
        except ShipError as error:
            if attempt == NET_TRIES or not again(error.full or str(error)):
                raise
            print(
                "ship: " + str(error)[:200] + "; try " + str(attempt + 1) + " of " + str(NET_TRIES)
            )
            time.sleep(pause * attempt)
    raise ShipError("git " + " ".join(args[:3]) + " was not tried")


def out(folder, *args):
    return git(folder, *args).stdout.strip()


def lines(text):
    found = []
    for line in text.splitlines():
        if line.strip():
            found.append(line.strip())
    return found


def is_ancestor(folder, older, newer):
    return git(folder, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


def fetch(work):
    git_retrying(work, "fetch", remote(), "main", again=transient_network)
    return out(work, "rev-parse", "FETCH_HEAD")


def range_diff(run, work, binary=False, start=None):
    args = ["diff", "--no-color", "--no-ext-diff"]
    if binary:
        args.append("--binary")
    done = subprocess.run(
        ["git", *args, start or run["base"], "HEAD"], cwd=work, capture_output=True, timeout=600
    )
    if done.returncode != 0:
        raise ShipError("git diff failed: " + done.stderr.decode("utf-8", errors="replace")[:400])
    return done.stdout.decode("utf-8", errors="replace")


def changed_paths(run, work):
    if run.get("pr_branch"):
        return branch_paths(run, work)
    return lines(out(work, "diff", "--name-only", run["base"], "HEAD"))


def is_note(path):
    return path.endswith(".md") and path not in STEERING and not path.startswith(STEERING_DIRS)


def notes_only(run, work):
    """True for a push without --pr whose range changes note files only: the names after a rename
    and, with --no-renames, the names before it, so a renamed or deleted non-note file counts. On a
    branch the range is what no push has reviewed or tested yet."""
    if run.get("pr_branch") and not run.get("push_only"):
        return False
    if not os.path.isfile(os.path.join(work, "tests", "drill_boundaries.py")):
        return False
    if run.get("push_only"):
        run["base"] = out(work, "merge-base", run["base"], "HEAD")
        new_commits(run, work)
        paths = branch_paths({"base": run.get("since") or run["base"]}, work)
        paths += branch_paths(span(run), work)
        return bool(paths) and all(is_note(path) for path in paths)
    paths = changed_paths(run, work)
    paths += lines(out(work, "diff", "--name-only", "--no-renames", run["base"], "HEAD"))
    if not paths:
        return False
    for path in paths:
        if not is_note(path):
            return False
    return True


def span(run):
    """The run with its base moved to the commit the branch was last pushed at through the
    pipeline: what a branch push tests, tries, lints and documents."""
    return dict(run, base=run["tested"]) if run.get("tested") else run


def subjects(run, work):
    return lines(out(work, "log", "--reverse", "--format=%s", run["base"] + "..HEAD"))


def gh(args, folder):
    stub = STUBS["gh"]
    if stub is not None:
        key = args[0] + " " + args[1]
        answers = stub.get(key)
        if not answers:
            raise ShipError("no gh stub answer for " + key)
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, dict) and "gh_error" in answer:
            raise ShipError("gh " + key + " failed: " + answer["gh_error"])
        return answer if isinstance(answer, str) else json.dumps(answer)
    exe = shutil.which("gh")
    if exe is None:
        raise ShipError("the gh CLI is not on PATH")
    command = [exe, *args]
    slug = re.search(r"github\.com[/:]([^/]+/[^/]+?)(?:\.git)?$", remote())
    if slug:
        command += ["-R", slug.group(1)]
    done = subprocess.run(
        command,
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if done.returncode != 0:
        raise ShipError("gh " + " ".join(args[:2]) + " failed: " + done.stderr.strip()[:300])
    return done.stdout


def parse_answer(text):
    text = text.strip()
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1).strip())
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except ValueError:
            continue
    raise ShipError("a child's answer is not JSON: " + json.dumps(text[:300]))


def call_child(role, prompt, work):
    stub = STUBS["claude"]
    if stub is not None:
        answers = stub.get(role)
        if not answers:
            raise ShipError("no stub answer left for " + role)
        answer = dict(answers.pop(0))
        for relative, text in (answer.pop("write", None) or {}).items():
            path = Path(work) / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return answer
    exe = shutil.which("claude")
    if exe is None:
        raise ShipError("the claude CLI is not on PATH")
    fixer = role == "fix"
    command = [
        exe,
        "-p",
        "--model",
        claude_model(),
        "--output-format",
        "json",
        "--allowedTools",
        FIX_TOOLS if fixer else READ_TOOLS,
        "--disallowedTools",
        FIX_DENIED if fixer else READ_DENIED,
        "--permission-mode",
        "dontAsk",
        "--no-session-persistence",
    ]
    env = dict(os.environ)
    env.pop("BUN_INSPECT", None)
    env["PROJECT_REVIEW_CHILD"] = "1"
    env["PROJECT_SHIP_CHILD"] = "1"
    timeout = limit("PROJECT_SHIP_CHILD_TIMEOUT", 900)
    for attempt in (1, 2):
        try:
            return child_answer(role, command, prompt, timeout, env, work)
        except ShipError as error:
            if attempt == 2 or fixer or "not JSON" not in str(error):
                raise
            print("ship: " + role + " child answered without JSON, asking again: " + str(error))
    raise ShipError(role + " child gave no answer")


def child_answer(role, command, prompt, timeout, env, work):
    try:
        done = subprocess.run(
            command,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            cwd=work,
        )
    except subprocess.TimeoutExpired:
        raise ShipError(role + " child timed out after " + str(timeout) + " s")
    if done.returncode != 0:
        shown = (done.stderr or done.stdout or "").strip()[-800:]
        raise ShipError(role + " child exited " + str(done.returncode) + ": " + shown)
    try:
        outer = json.loads(done.stdout)
    except ValueError:
        raise ShipError(role + " child printed no JSON")
    if (
        not isinstance(outer, dict)
        or outer.get("is_error")
        or not isinstance(outer.get("result"), str)
    ):
        raise ShipError(role + " child returned an error result")
    answer = parse_answer(outer["result"])
    if not isinstance(answer, dict):
        raise ShipError(role + " child's answer is not a JSON object")
    return answer


def brief(name):
    return (BRIEFS / name).read_text(encoding="utf-8")


def context(run, work, diff=True, start=None):
    text = "\n\nIntent:\n" + (run.get("intent") or "(none given)") + "\n"
    text += "\nBase commit: " + (start or run["base"]) + "\nTarget commit: the worktree's HEAD\n"
    if start:
        text += "\nThe commits up to the base commit were reviewed by run "
        text += str((run.get("prior") or {}).get("run")) + "; this range is only what came after.\n"
    text += "\nChanged files:\n"
    whole = range_diff(run, work, start=start)
    for path, _section in mutation_check.split_sections(whole):
        text += "- " + path + "\n"
    if diff:
        text += "\nRange diff:\n```diff\n" + shortened(whole) + "\n```\n"
    return text


def shortened(diff):
    kept = []
    for line in diff.split("\n"):
        if len(line) > LONG_LINE:
            cut = str(len(line) - LONG_LINE_KEPT)
            line = line[:LONG_LINE_KEPT] + " [" + cut + " characters shortened for the review]"
        kept.append(line)
    return "\n".join(kept)


def tail(text):
    return text[-OUTPUT_TAIL:]


def fail_lines(text):
    found = []
    for line in text.splitlines():
        body = line.rsplit("\t", 1)[-1].strip()
        words = body.split(None, 1)
        if words and GH_STAMP.match(words[0]):
            body = words[1] if len(words) > 1 else ""
        if body == "ok" or body.startswith("ok "):
            continue
        if "FAIL" in line:
            found.append(line.strip()[:400])
    return found


def with_fails(fails, shown, name):
    if not fails:
        return shown
    text = "FAIL lines of " + name + ":\n" + "\n".join(fails)
    return text + "\n\nEnd of its output:\n" + shown


def main_checkout(caller):
    common = out(caller, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common).parent


def state_dir(caller):
    if os.environ.get("PROJECT_SHIP_STATE"):
        return Path(os.environ["PROJECT_SHIP_STATE"])
    return main_checkout(caller) / ".claude" / "orchestration"


def runs_dir(run):
    return Path(run["state"]) / "ship_runs"


def save(run):
    folder = runs_dir(run)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (run["id"] + ".json")).write_text(json.dumps(run, indent=1), encoding="utf-8")


def pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return kernel.GetLastError() == 5
        code = ctypes.c_ulong()
        try:
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_holder(path):
    try:
        holder = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return holder if isinstance(holder, dict) else {}


def create_lock(path, run):
    text = json.dumps({"pid": os.getpid(), "run": run["id"], "at": now()})
    spare = Path(str(path) + "." + uuid.uuid4().hex[:8] + ".new")
    spare.write_text(text, encoding="utf-8")
    try:
        os.link(spare, path)
        return True
    except FileExistsError:
        return False
    finally:
        spare.unlink(missing_ok=True)


def take_over(path, holder):
    aside = Path(str(path) + "." + uuid.uuid4().hex[:8] + ".stale")
    try:
        os.rename(path, aside)
    except OSError:
        return
    if lock_holder(aside) != holder:
        try:
            os.link(aside, path)
        except OSError:
            pass
    aside.unlink(missing_ok=True)


def free_gb():
    stub = os.environ.get("PROJECT_SHIP_FREE_GB_FILE")
    if stub:
        try:
            return float(Path(stub).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None
    if sys.platform == "win32":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return status.ullAvailPhys / 2**30
    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 2**20
    except (OSError, ValueError, IndexError):
        return None
    return None


def claim(path, run):
    if create_lock(path, run):
        return True
    holder = lock_holder(path)
    if holder is None:
        return create_lock(path, run)
    if not holder:
        try:
            old = time.time() - path.stat().st_mtime > 60
        except OSError:
            old = False
        if not old:
            return False
    elif pid_alive(holder.get("pid")):
        return False
    else:
        print("ship: took over the slot of run " + str(holder.get("run")) + " (process gone)")
    take_over(path, holder)
    return create_lock(path, run)


def inside(folder):
    count = 0
    for path in folder.glob("slot-*.lock"):
        holder = lock_holder(path)
        if holder and pid_alive(holder.get("pid")):
            count += 1
    return count


def take_lock(run):
    if LOCK["run"] == run["id"]:
        return
    folder = Path(run["state"]) / SLOTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    slots = max(1, limit("PROJECT_SHIP_SLOTS", SLOTS))
    try:
        floor = float(os.environ.get("PROJECT_SHIP_MIN_FREE_GB") or MIN_FREE_GB)
    except ValueError:
        floor = MIN_FREE_GB
    pause = float(os.environ.get("PROJECT_SHIP_LOCK_POLL") or 30)
    while True:
        free = free_gb()
        if free is None or free > floor or inside(folder) == 0:
            for number in range(slots):
                path = folder / ("slot-" + str(number) + ".lock")
                if claim(path, run):
                    LOCK["path"] = str(path)
                    LOCK["run"] = run["id"]
                    if run.get("waiting"):
                        run.setdefault("waited", []).append(run.pop("waiting"))
                        save(run)
                    return
        shown = "unknown" if free is None else format(free, ".1f")
        text = "waiting: " + str(inside(folder)) + " runs inside, " + shown + " GB free"
        if run.get("waiting") != text:
            run["waiting"] = text
            run["pid"] = os.getpid()
            save(run)
            print("ship: " + text, flush=True)
        time.sleep(pause)


def drop_lock():
    if not LOCK["path"]:
        return
    path = Path(LOCK["path"])
    holder = lock_holder(path)
    if holder and holder.get("run") == LOCK["run"] and holder.get("pid") == os.getpid():
        path.unlink(missing_ok=True)
    LOCK["path"] = None
    LOCK["run"] = None


def locked(run, function, work):
    take_lock(run)
    try:
        return function(run, work)
    finally:
        drop_lock()


def log_line(run, entry):
    path = Path(run["state"]) / "ship_log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def outcome(step, status, started, findings=None, attempts=0, **extra):
    result = {
        "step": step,
        "status": status,
        "findings": findings or [],
        "attempts": attempts,
        "seconds": round(time.monotonic() - started, 2),
    }
    result.update(extra)
    return result


def new_ask(run, prefix, step, kind, path, line, claim, verdict=None, evidence=""):
    run["ask_seq"] = run.get("ask_seq", 0) + 1
    return {
        "id": prefix + str(run["ask_seq"]),
        "step": step,
        "kind": kind,
        "file": path,
        "line": line,
        "claim": claim,
        "verdict": verdict,
        "evidence": evidence,
    }


def verdict_words(verdict):
    if verdict.get("confirmed"):
        return "confirmed"
    if verdict.get("said") is True:
        return "confirmed without evidence (counts as not confirmed)"
    return "refuted"


def finding_ask(run, finding, kind, note=""):
    verdict = finding.get("verdict") or {}
    ask = {
        "id": finding["id"],
        "step": "verify",
        "kind": kind,
        "file": finding["file"],
        "line": finding["line"],
        "claim": finding["claim"] + (" [" + note + "]" if note else ""),
        "verdict": verdict_words(verdict),
        "evidence": verdict.get("evidence", ""),
    }
    if finding.get("severities"):
        ask["severity"] = severity_words(finding)
    if at_limit(run) and verdict.get("confirmed"):
        ask["approve"] = True
    return ask


def severity_words(finding):
    said = finding["severities"]
    text = finding["severity"] + " (verifier: " + said["verifier"]
    text += ", " + str(finding["verdict"].get("severity_why"))
    if "reviewer" in said:
        text += "; reviewer: " + said["reviewer"] + ", " + str(finding.get("severity_why"))
    return text + ")"


KIND_WORDS = {
    "main_defect": "a reviewer finding on src/ (the verdict is advice only)",
    "fixer_main": "the fixer changed src/; those paths were restored",
    "fixer_not_a_defect": "the fixer answered that this is not a defect",
    "hook_defect": "a confirmed finding under .claude/, which the fixer cannot edit",
    "limit_defect": "a confirmed finding after the last fix round, not given to the fixer",
    "rebase_conflict": "the rebase onto origin/main conflicts in src/",
    "id_collision": "the change adds a D- or Q- id that origin/main already has with other text",
    "test_red": "a drill naming a changed src/ file is red",
    "unpinned": "the revert-and-rerun found a src/ change no drill pins",
    "lint_main": "ruff fails on a changed src/ file",
    "ci_red": "CI is red and the cause may be in src/",
    "commit_range": "a commit breaks the per-commit drill rule",
    "try_defect": "the try step ran the changed src/ code and it crashed or broke the intent",
}


APPROVE_LINE = (
    "  - approve: the finding is accepted as it is; it does not stop the run and stays listed as "
    "open in the run file and in the pull request text. Only the owner gives this answer, in their "
    "own words; the pipeline or an agent never gives it on its own\n"
)


def round_lines(run):
    """Who answers the findings of this ask file: the owner once the fix rounds are used up, before
    that the session, for a confirmed finding whose fix is clear."""
    for ask in run["asks"]:
        if ask.get("approve"):
            text = (
                "This push range has had " + str(run["fix_rounds"]) + " fix rounds; the limit is "
            )
            text += str(FIX_ROUNDS) + ". The owner answers every finding below: no session, agent "
            return text + "or pipeline answers fix, approve or anything else for them.\n\n"
    for ask in run["asks"]:
        if ask["step"] == "verify" and ask.get("verdict") == "confirmed":
            text = "Fix round " + str(run.get("fix_rounds", 0) + 1) + " of " + str(FIX_ROUNDS)
            text += ": the session answers fix to a confirmed finding whose fix is clear and does "
            return text + "not put it in front of the owner.\n\n"
    return ""


def option_lines(ask, branch=None):
    if ask["step"] == "rebase":
        return (
            "  - any answer: the run hands the change back; nothing can be pushed from this HEAD\n"
        )
    if ask["kind"] == "try_defect":
        return try_option_lines() + (APPROVE_LINE if ask.get("approve") else "")
    if ask["step"] == "ci":
        place = "on the branch " + branch if branch else "already on origin/main"
        lines = "  - fix: the run ends handed back; the commit is " + place + " with CI "
        lines += "red, the session fixes it and ships a new commit\n"
        lines += "  - not a defect because ... / drop: the run ends; the commit is " + place + " "
        lines += "and stays as it is" + (", without a pull request\n" if branch else "\n")
        return lines
    if leaf_ask(ask):
        fix = "the pipeline's fixer repairs it (up to 3 tries); if all 3 fail or the fixer "
        fix += "answers not a defect, the change is dropped and nothing is pushed; if the fixer "
        fix += "touches or names src/, the run asks again"
    else:
        fix = "the run stops and hands the change back, whatever the other answers say; the "
        fix += "session fixes it and ships again"
    lines = "  - fix: " + fix + "\n"
    lines += "  - not a defect because ...: the finding is dismissed with your reason\n"
    lines += "  - drop: the finding is dismissed without a reason "
    lines += "(drop does NOT throw the change away)\n"
    lines += APPROVE_LINE if ask.get("approve") else ""
    lines += "  - then: once every finding is answered and none stops the run, it goes on from "
    lines += "the next step towards the push; that step can still ask, fail or drop\n"
    return lines


def write_ask(run):
    text = "# ship run " + run["id"] + " asks the user\n\n"
    text += "Commit " + out(run["worktree"], "rev-parse", "HEAD") + ", worktree " + run["worktree"]
    text += ", stopped after " + run["last_step"] + ".\n\n"
    text += round_lines(run)
    for ask in run["asks"]:
        text += "## " + ask["id"] + ": " + KIND_WORDS.get(ask["kind"], ask["kind"]) + "\n\n"
        text += "- where: " + str(ask["file"]) + ":" + str(ask["line"]) + "\n"
        text += "- finding: " + str(ask["claim"]) + "\n"
        if ask.get("severity"):
            text += "- severity: " + ask["severity"] + "\n"
        if ask.get("verdict"):
            text += "- verifier verdict: " + ask["verdict"] + "\n"
        if ask.get("evidence"):
            text += "- evidence: " + str(ask["evidence"]) + "\n"
        text += "- options:\n" + option_lines(ask, run.get("pr_branch")) + "\n"
    text += "Answer with:\n\n    python .claude/hooks/ship.py --resume " + run["id"]
    more = "|approve" if any(ask.get("approve") for ask in run["asks"]) else ""
    text += ' --answer "<id>: fix|drop' + more + '|not a defect because ..."\n'
    path = runs_dir(run) / (run["id"] + ".ask.md")
    path.write_text(text, encoding="utf-8")
    return path


def remove_worktree(run):
    work = run.get("worktree")
    if not work:
        return
    caller = run.get("caller")
    if caller and Path(caller).is_dir():
        try:
            git(caller, "worktree", "remove", "--force", work, check=False)
        except OSError:
            pass
    shutil.rmtree(Path(work).parent, ignore_errors=True)


def pushed_head(run):
    return run.get("landed") or run.get("pr_head")


def fixer_commits(run):
    since = pushed_head(run) or run.get("base")
    if not since or not run.get("worktree"):
        return []
    try:
        text = out(
            run["worktree"],
            "log",
            "--reverse",
            "--format=%H %s",
            "--grep",
            "^Ship-Run: " + str(run.get("id")),
            since + "..HEAD",
        )
    except (ShipError, OSError, TypeError):
        return []
    return lines(text)


def sweep(folder):
    swept = []
    for path in sorted((Path(folder) / "ship_runs").glob("*.json")):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        work = run.get("worktree")
        if not work or not run.get("caller") or not Path(work).exists():
            continue
        if not Path(work).parent.name.startswith("project-ship-"):
            continue
        state = run.get("status")
        pid = run.get("pid")
        cut_off = state == "running" and isinstance(pid, int) and not pid_alive(pid)
        if cut_off:
            kept = fixer_commits(run)
            if kept:
                run["kept_commits"] = kept
                path.write_text(json.dumps(run, indent=1), encoding="utf-8")
                print(
                    "ship: run "
                    + str(run.get("id"))
                    + " was cut off with fix commits not on any branch; its tree stays at "
                    + str(work)
                    + "; cherry-pick, oldest first:"
                )
                for line in kept:
                    sha, _space, subject = line.partition(" ")
                    print("  git cherry-pick " + sha + "  # " + subject)
                continue
        if state in FINISHED or cut_off:
            remove_worktree(run)
            swept.append(str(run.get("id")) + " (" + str(state) + ")")
    return swept


def finish(run, status, logged=True):
    drop_lock()
    run["status"] = status
    run["finished"] = now()
    if status == "handed_back":
        run["kept_commits"] = fixer_commits(run)
        if run["kept_commits"]:
            print("ship: the fixer's commits are not on your branch; cherry-pick, oldest first:")
            for kept in run["kept_commits"]:
                sha, _space, subject = kept.partition(" ")
                print("  git cherry-pick " + sha + "  # " + subject)
    save(run)
    if status == "asking":
        print("ship asks: " + str(write_ask(run)))
    if status in FINISHED:
        remove_worktree(run)
    entry = {
        "kind": "run",
        "run": run["id"],
        "status": status,
        "at": run["finished"],
        "head": run["head"],
        "landed": run.get("landed"),
        "steps": [],
        "error": run.get("error"),
    }
    if run.get("push_only"):
        entry["branch"] = run["pr_branch"]
    elif run.get("pr_branch"):
        entry["pr"] = run.get("pr_url")
    if run.get("short_path"):
        entry["short_path"] = run["short_path"]
    for step in run["steps"]:
        entry["steps"].append([step["step"], step["status"], step["attempts"]])
    if logged:
        log_line(run, entry)
    said = "; " + run["short_path"] if run.get("short_path") else ""
    print("ship run " + run["id"] + ": " + status + said)
    return EXIT_CODES[status]


def porcelain(work):
    text = git(
        work, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"
    ).stdout
    paths = []
    for record in text.split("\0"):
        if len(record) > 3:
            paths.append(record[3:])
    return paths


def read_bytes(work, path):
    try:
        return Path(work, path).read_bytes()
    except OSError:
        return None


def trunk_snapshot(work):
    snapshot = {}
    for path in porcelain(work):
        if is_trunk(path):
            snapshot[path] = read_bytes(work, path)
    return snapshot


def restore_trunk(work, snapshot):
    restored = []
    for path in porcelain(work):
        if not is_trunk(path):
            continue
        if path in snapshot:
            before = snapshot[path]
            if read_bytes(work, path) == before:
                continue
            if before is None:
                Path(work, path).unlink(missing_ok=True)
            else:
                Path(work, path).write_bytes(before)
        elif git(work, "cat-file", "-e", "HEAD:" + path, check=False).returncode == 0:
            git(work, "checkout", "HEAD", "--", path)
        else:
            git(work, "rm", "--cached", "-q", "--", path, check=False)
            Path(work, path).unlink(missing_ok=True)
        restored.append(path)
    return restored


def fixer(run, work, step, problem):
    prompt = brief("fix.md") + "\n\nStep: " + step + "\n\nProblem:\n" + problem
    prompt += context(span(run), work, diff=False)
    snapshot = trunk_snapshot(work)
    answer = call_child("fix", prompt, work)
    summary = " ".join(str(answer.get("summary") or "agent fix").split())[:80]
    reason = str(answer.get("not_a_defect") or "").strip()
    if answer.get("needs_main") is True:
        reason = "the fix needs src/: " + (reason or "(no reason given)")
    restored = restore_trunk(work, snapshot)
    if (restored or reason) and step != "rebase":
        git(work, "reset", "-q", "--hard", "HEAD")
        git(work, "clean", "-fdq")
    return summary, reason, restored


def leaf_answer(reason):
    if not reason:
        return False
    return re.search(r"(?<![\w-])src/", reason.replace("\\", "/")) is None


def dropped(step, started, reason, attempts=0):
    return outcome(step, "drop", started, attempts=attempts, not_a_defect=reason)


def drops_expects(diff):
    for path, text in mutation_check.split_sections(diff):
        if not path.startswith("tests/drill_"):
            continue
        net = 0
        for line in text.splitlines():
            if line.startswith(("+++", "---")) or "expect(" not in line:
                continue
            if line.startswith("-"):
                net -= 1
            elif line.startswith("+"):
                net += 1
        if net < 0:
            return True
    return False


def commit_fix(run, work, step, summary, dropped_because=""):
    git(work, "add", "-A")
    paths = lines(out(work, "diff", "--cached", "--name-only"))
    if not paths:
        return None
    staged = subprocess.run(
        ["git", "diff", "--cached", "--binary", "--no-color", "--no-ext-diff"],
        cwd=work,
        capture_output=True,
        check=True,
    ).stdout
    if drops_expects(staged.decode("utf-8", "replace")):
        if not dropped_because:
            git(work, "reset", "-q", "--hard", "HEAD")
            git(work, "clean", "-fdq")
            return None
        summary = "drop drill: " + dropped_because
    message = "ship: " + step + " fix - " + summary + "\n\nShip-Run: " + run["id"]
    handle, name = tempfile.mkstemp(prefix="project-ship-msg-", suffix=".txt")
    os.close(handle)
    try:
        Path(name).write_text(message + "\n", encoding="utf-8")
        git(work, "commit", "-q", "-F", name)
    finally:
        Path(name).unlink(missing_ok=True)
    return True


def step_intent(run, work):
    started = time.monotonic()
    if run.get("intent_arg"):
        run["intent"] = run["intent_arg"]
        return outcome("intent", "pass", started, source="argument")
    parts = []
    issues = []
    decisions = []
    for subject in subjects(run, work):
        parts.append("- " + subject)
        for number in re.findall(r"(?<![\w&])#(\d+)\b", subject):
            if number not in issues:
                issues.append(number)
        for found in re.findall(r"\bD-\d{3}\b", subject):
            if found not in decisions:
                decisions.append(found)
    text = "Commit subjects:\n" + "\n".join(parts)
    for number in issues:
        try:
            shown = json.loads(gh(["issue", "view", number, "--json", "title,body"], work))
            text += "\n\nIssue #" + number + ": " + str(shown.get("title"))
            text += "\n" + str(shown.get("body") or "")[:2000]
        except (ShipError, ValueError, AttributeError, OSError, subprocess.SubprocessError):
            continue
    register = Path(work) / DOCS / "DECISIONS.md"
    if decisions and register.is_file():
        for line in register.read_text(encoding="utf-8").splitlines():
            for found in decisions:
                if line.startswith("## " + found + " "):
                    text += "\n\n" + line[:800]
    run["intent"] = text
    return outcome("intent", "pass", started, source="commits")


def conflict_markers(work, paths):
    for path in paths:
        try:
            text = Path(work, path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "<<<<<<<" in text or ">>>>>>>" in text:
            return True
    return False


ID_FILES = (DOCS + "DECISIONS.md", DOCS + "OPEN_QUESTIONS.md")


def heading_ids(text):
    found = {}
    for line in text.splitlines():
        match = re.match(r"##\s+([DQ]-\d+)\b", line)
        if match:
            found[match.group(1)] = line.strip()
    return found


def id_collisions(work, base, fork=None):
    found = []
    for path in ID_FILES:
        before = git(work, "show", base + ":" + path, check=False)
        if before.returncode != 0:
            continue
        old = heading_ids(before.stdout)
        added = out(work, "diff", "-U0", (fork or base) + "..HEAD", "--", path)
        for line in added.splitlines():
            if not line.startswith("+##"):
                continue
            for ident, heading in heading_ids(line[1:]).items():
                if ident in old and old[ident] != heading:
                    found.append((path, ident, old[ident], heading))
    return found


def closed_review(entry):
    """Whether a run's review closed every finding: its verify step passed, or its findings were
    all answered without a fix, so that the run went on to the test step. A note-only push asks for
    no review, so its boundaries step closes it."""
    closed = False
    for step in entry.get("steps") or []:
        if isinstance(step, dict) and step.get("step") == "verify":
            closed = step.get("status") in ("pass", "fixed", "skip")
        elif isinstance(step, dict) and step.get("step") == "test":
            closed = True
        elif isinstance(step, dict) and step.get("step") == "boundaries":
            closed = step.get("status") == "pass"
    return closed


def unread(entry, run):
    """Whether nobody read a run's range because the review was off. That proves nothing once a
    reviewer is chosen again; while it is still off it closes the range like any other."""
    if (entry.get("second") or {}).get("by") != "off":
        return False
    found = second_review.settings(main_checkout(run["caller"]))
    return not run.get("pr_branch") or found.get("reviewer") != "off"


def earlier_review(run, work):
    best = None
    for path in sorted(runs_dir(run).glob("*.json")):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(entry, dict) or entry.get("id") == run["id"]:
            continue
        if unread(entry, run) or not closed_review(entry):
            continue
        reviewed = entry.get("reviewed")
        base = entry.get("base")
        if not (isinstance(reviewed, str) and isinstance(base, str)):
            continue
        if not (SHA.fullmatch(reviewed) and SHA.fullmatch(base)):
            continue
        if not is_ancestor(work, reviewed, run["head"]) or is_ancestor(work, reviewed, run["base"]):
            continue
        if best is None or is_ancestor(work, best["reviewed"], reviewed):
            best = {"run": entry.get("id"), "reviewed": reviewed, "base": base}
    if best is not None:
        best["after"] = int(out(work, "rev-list", "--count", best["reviewed"] + "..HEAD"))
        if best["after"] == 0 and not run.get("pr_branch"):
            return None
    return best


def own_branch(name):
    return name if name and name != "main" else None


def earlier_runs(run, work):
    """The records of the earlier runs of this branch, oldest first. A run started on main or on a
    detached HEAD has no branch of its own: there only runs whose commit this one builds on count.
    A run that landed closes the ones before it, and so does a commit origin/main already holds."""
    branch = own_branch(run.get("branch"))
    found = []
    landed = ""
    for path in runs_dir(run).glob("*.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            written = path.stat().st_mtime_ns
        except (OSError, ValueError):
            continue
        if not isinstance(entry, dict) or entry.get("id") == run["id"]:
            continue
        if own_branch(entry.get("branch") or entry.get("pr_branch")) != branch:
            continue
        head = str(entry.get("head"))
        if branch is None and not is_ancestor(work, head, run["head"]):
            continue
        started = str(entry.get("started") or "")
        if entry.get("landed"):
            landed = max(landed, started)
        if not is_ancestor(work, head, run["base"]):
            found.append((started, written, entry))
    found.sort(key=lambda item: item[:2])
    return [entry for started, _written, entry in found if not landed or started > landed]


def fix_round(entry):
    """Whether a run ended with a finding answered fix, by a person or by the pipeline's fixer."""
    for given in entry.get("answers") or []:
        if given["ask"]["step"] == "verify" and given["answer"]["action"] == "fix":
            return True
    for finding in entry.get("findings") or []:
        if finding.get("attempts") and finding.get("outcome") != "not_a_defect":
            return True
    return False


def count_rounds(run, work):
    """The fix rounds of this push range: a run that pushed the branch ends its range."""
    run["earlier"] = []
    run["fix_rounds"] = 0
    for entry in earlier_runs(run, work):
        run["earlier"].append(entry["id"])
        run["fix_rounds"] += fix_round(entry)
        if entry.get("pr_head"):
            run["fix_rounds"] = 0


def at_limit(run):
    return run.get("fix_rounds", 0) >= FIX_ROUNDS


def earlier_records(run, key="earlier"):
    found = []
    for name in run.get(key) or []:
        path = runs_dir(run) / (name + ".json")
        found.append(json.loads(path.read_text(encoding="utf-8")))
    return found


def prove_earlier_review(run, work):
    prior = run.get("prior")
    if not prior:
        return
    try:
        twin = out(work, "rev-parse", "HEAD~" + str(prior["after"]))
        before = patch_id(work, prior["base"], prior["reviewed"])
        after = patch_id(work, run["base"], twin)
    except ShipError:
        return
    if before and before == after:
        run["since"] = twin


def tip_on_github(run, work):
    listed = out(work, "ls-remote", remote(), "refs/heads/" + run["pr_branch"]).split()
    return listed[0] if listed else None


def remote_branch_tip(run, work):
    tip = tip_on_github(run, work)
    if tip and not is_ancestor(work, tip, "HEAD"):
        raise ShipError(
            "the branch "
            + run["pr_branch"]
            + " on GitHub holds commits this one lacks; nothing is overwritten. Merge it into "
            + "your branch and ship again"
        )
    return tip


def same_tree(work, one, two):
    return out(work, "rev-parse", one + "^{tree}") == out(work, "rev-parse", two + "^{tree}")


def range_start(run, work, commit):
    """Where the new commits after an earlier commit of the branch start. When main was merged into
    the branch since, that is a commit of its own holding both, so main's changes do not read as
    the branch's; a merge that needed hands starts at the earlier commit, main's changes included."""
    start = commit
    if not is_ancestor(work, run["base"], commit):
        merged = git(work, "merge-tree", "--write-tree", commit, run["base"], check=False)
        if merged.returncode == 0:
            tree = merged.stdout.split()[0]
            both = ["-p", commit, "-p", run["base"], "-m", "the reviewed branch with main"]
            start = out(work, "commit-tree", tree, *both)
    return out(work, "rev-parse", "HEAD") if same_tree(work, start, "HEAD") else start


def last_closed(run):
    """The last commit of this branch whose review closed every finding, by the run records."""
    found = None
    for entry in earlier_records(run):
        if unread(entry, run):
            continue
        if closed_review(entry) and SHA.fullmatch(str(entry.get("reviewed"))):
            found = entry["reviewed"]
    return found


def new_commits(run, work):
    """Sets where this run reviews from (since) and tests from (tested), and says so. The branch is
    never rewritten here, so a reviewed commit HEAD holds needs no proof by patch-id."""
    run["prior"] = earlier_review(run, work)
    if run["prior"]:
        run["since"] = range_start(run, work, run["prior"]["reviewed"])
    run["tested"] = run["base"]
    run["pushes"] = []
    for entry in earlier_records(run):
        head = str(entry.get("pr_head"))
        if entry.get("push_only") and SHA.fullmatch(head) and is_ancestor(work, head, "HEAD"):
            run["pushes"].append(entry["id"])
            run["tested"] = head
    if run["pushes"]:
        run["tested"] = range_start(run, work, run["tested"])
    start = run["prior"]["reviewed"] if run["prior"] else run["base"]
    gone = last_closed(run)
    if gone and not is_ancestor(work, gone, "HEAD"):
        run["rewritten"] = gone
        place = "commit " + start[:12] if run["prior"] else "the merge base " + start[:12]
        print(
            "ship: the last reviewed commit " + gone[:12] + " is no longer in this branch (rebased,"
        )
        print("ship: or the pipeline's fix commits were not taken over)")
        print("ship: this run reviews from " + place)
    run["unreviewed"] = []
    head = out(work, "rev-parse", "HEAD")
    run["covered"] = run.get("since") == head == run["tested"] and not run.get("push_only")
    if run["covered"]:
        run["reviewed"] = head
        run["review_paths"] = []
        print("ship: every commit was reviewed and tested at a push of the branch, none again")
    if run.get("since") != head:
        args = ["log", "--reverse", "--no-merges", "--format=%h %s", start + "..HEAD"]
        run["unreviewed"] = lines(out(work, *args, "^" + run["base"]))
    print("ship: " + str(len(run["unreviewed"])) + " commit(s) not reviewed yet")
    for line in run["unreviewed"]:
        print("  " + line)


def branch_base(run, work):
    started = time.monotonic()
    trunk = fetch(work)
    tip = remote_branch_tip(run, work)
    if run.get("reviewed") is None:
        if "prior" not in run:
            run["base"] = out(work, "merge-base", trunk, "HEAD")
            new_commits(run, work)
        head = out(work, "rev-parse", "HEAD")
        if run.get("push_only") and head == tip == run.get("since") == run["tested"]:
            print("ship: nothing to push: " + head[:12] + " was reviewed and pushed before")
            return outcome("rebase", "skip", started, empty=True)
    merged = git(work, "merge-tree", "--write-tree", "--name-only", trunk, "HEAD", check=False)
    if merged.returncode != 0:
        raise ShipError(
            "the branch conflicts with origin/main: merge origin/main into it and ship again. "
            + " ".join((merged.stdout or merged.stderr).split())[:300]
        )
    collisions = id_collisions(work, trunk, run["base"])
    if collisions:
        path, ident, old, new = collisions[0]
        said = ident + " is already on origin/main as [" + old + "] and this change adds [" + new
        ask = new_ask(run, "B", "rebase", "id_collision", path, 0, said + "]; renumber it")
        return outcome("rebase", "ask", started, asks=[ask])
    return outcome("rebase", "pass", started, rewritten=False)


def step_rebase(run, work):
    if run.get("pr_branch"):
        return branch_base(run, work)
    started = time.monotonic()
    first = run.get("reviewed") is None and "prior" not in run
    base = fetch(work)
    if first:
        run["prior"] = earlier_review(run, work)
    env = dict(os.environ)
    env["GIT_EDITOR"] = "true"
    attempts = 0
    done = git(work, "rebase", base, check=False, env=env)
    while done.returncode != 0:
        conflicted = lines(out(work, "diff", "--name-only", "--diff-filter=U"))
        if not conflicted:
            git(work, "rebase", "--abort", check=False)
            raise ShipError("git rebase failed: " + (done.stderr or done.stdout).strip()[:300])
        trunk = []
        for path in conflicted:
            if is_trunk(path):
                trunk.append(path)
        if trunk:
            git(work, "rebase", "--abort", check=False)
            ask = new_ask(
                run,
                "B",
                "rebase",
                "rebase_conflict",
                trunk[0],
                0,
                "conflicted: " + ", ".join(trunk),
            )
            return outcome("rebase", "ask", started, attempts=attempts, asks=[ask])
        if run.get("short_path"):
            git(work, "rebase", "--abort", check=False)
            print(
                "ship: the rebase of a note-only push stopped on conflicts in "
                + ", ".join(conflicted)
                + "; the short path starts no fixer: rebase by hand and ship again"
            )
            return outcome("rebase", "fail", started, attempts=attempts, conflicted=conflicted)
        if attempts >= tries():
            git(work, "rebase", "--abort", check=False)
            return outcome("rebase", "fail", started, attempts=attempts)
        attempts += 1
        problem = "A rebase onto origin/main stopped on conflicts in: " + ", ".join(conflicted)
        _summary, reason, restored = fixer(run, work, "rebase", problem)
        if not restored and leaf_answer(reason):
            git(work, "rebase", "--abort", check=False)
            return dropped("rebase", started, reason, attempts)
        if restored or reason:
            git(work, "rebase", "--abort", check=False)
            kind = "fixer_main" if restored else "fixer_not_a_defect"
            where = restored[0] if restored else conflicted[0]
            said = (
                "restored: " + ", ".join(restored)
                if restored
                else "conflicted: " + ", ".join(conflicted)
            )
            ask = new_ask(run, "B", "rebase", kind, where, 0, said, evidence=reason)
            return outcome("rebase", "ask", started, attempts=attempts, asks=[ask])
        if conflict_markers(work, conflicted):
            continue
        git(work, "add", "--", *conflicted)
        done = git(work, "rebase", "--continue", check=False, env=env)
    run["base"] = base
    if first:
        prove_earlier_review(run, work)
    if out(work, "rev-list", "--count", base + "..HEAD") == "0":
        return outcome("rebase", "skip", started, attempts=attempts, empty=True)
    collisions = id_collisions(work, base)
    if collisions:
        path, ident, old, new = collisions[0]
        said = ident + " is already on origin/main as [" + old + "] and this change adds [" + new
        said += "]; renumber to the next free id"
        ask = new_ask(run, "B", "rebase", "id_collision", path, 0, said)
        return outcome("rebase", "ask", started, attempts=attempts, asks=[ask])
    return outcome("rebase", "fixed" if attempts else "pass", started, attempts=attempts)


def claude_model():
    return os.environ.get("PROJECT_SHIP_MODEL") or "opus"


def claude_review(run, work, since):
    answer = call_child("review", review_prompt(run, work, since), work)
    raw = answer.get("findings")
    if not isinstance(raw, list):
        raise ShipError("the reviewer's answer has no findings list")
    findings = []
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("file"), str)
            or not isinstance(item.get("claim"), str)
            or item.get("kind") not in ("defect", "question")
        ):
            raise ShipError("a reviewer finding lacks file, claim or kind")
        line = item.get("line")
        findings.append(
            {
                "id": "R" + str(len(findings) + 1),
                "file": repo_path(work, item["file"]),
                "line": line if isinstance(line, int) else 0,
                "claim": item["claim"],
                "kind": item["kind"],
                "bloat": item.get("bloat") is True,
                **second_review.stated_severity(item),
                "in_fix": item.get("in_fix") is True,
            }
        )
    return findings


EARLIER_CLAIM = 160
EARLIER_NOTE = """

Findings the earlier runs of this branch raised, and how each was answered. Do not raise a variation of a
finding already answered, unless it is an "error" by the definition above. What the owner approved stays
accepted: do not raise that same finding again. Say for each new finding in "in_fix" whether it sits in
code an earlier fix added.
"""


def commits_since(work, since, path):
    """The commits after an earlier run's commit that touch a file, newest first, at most three."""
    done = git(work, "log", "-3", "--format=%h", since + "..HEAD", "--", path, check=False)
    return ", ".join(lines(done.stdout)) if done.returncode == 0 else ""


def answer_words(entry, finding, work):
    """How a finding of an earlier run was answered, in a few words."""
    given = {}
    for item in entry.get("answers") or []:
        if item["ask"]["id"] == finding["id"]:
            given = item["answer"]
    result = finding.get("outcome")
    fixed = finding.get("fixed_in")
    if result == "fixed" and fixed and is_ancestor(work, fixed, "HEAD"):
        return "fixed in " + fixed[:9]
    if result == "fixed" or given.get("action") == "fix":
        found = commits_since(work, str(entry.get("head")), finding["file"])
        if found:
            return "answered fix; commits since then that touch the file: " + found
        return "answered fix; no commit since then touches the file"
    if result == "approved":
        return "approved by the owner as it is"
    if given.get("action") == "answered":
        return " ".join(given["text"].split())[:EARLIER_CLAIM]
    if given.get("action") == "drop":
        return "dropped"
    if result == "not_a_defect":
        said = " ".join(str(finding.get("not_a_defect")).split())
        return "not a defect: " + said[:EARLIER_CLAIM]
    if result == "refuted":
        return "not a defect: refuted by the verifier"
    if result == "open":
        confirmed = (finding.get("verdict") or {}).get("confirmed") is True
        return "left open, " + (str(finding.get("severity")) if confirmed else "not confirmed")
    if result == "failed":
        return "not fixed, the fixer failed"
    return "a question, left open" if finding.get("kind") == "question" else "not answered"


def earlier_findings(run, work):
    """The part of the reviewer's prompt on the earlier runs of the branch, "" in the first run."""
    text = ""
    for number, entry in enumerate(earlier_records(run), 1):
        for finding in entry.get("findings") or []:
            claim = " ".join(str(finding["claim"]).split())
            if len(claim) > EARLIER_CLAIM:
                claim = claim[:EARLIER_CLAIM] + "..."
            text += "- run " + str(number) + " " + finding["id"] + ", " + finding["file"] + ": "
            text += claim + " -> " + answer_words(entry, finding, work) + "\n"
    return EARLIER_NOTE + text if text else ""


def review_prompt(run, work, since):
    return brief("review.md") + earlier_findings(run, work) + context(run, work, start=since)


def chosen_review(run, work, since):
    """The chosen reviewer's answer on the part of a branch's range this run reads, None when src/ is
    not in it. With the review switched off nobody reads a branch, whatever it touches."""
    if not run.get("pr_branch"):
        return None
    found = second_review.settings(main_checkout(run["caller"]))
    by = found.get("reviewer")
    if by == "off":
        said = "the review is switched off in " + second_review.SETTINGS
        return second_review.outcome("off", None, said)
    changed = branch_paths({"base": since or run["base"]}, work)
    if not touches_trunk(changed):
        return None
    if by == "claude":
        findings = claude_review(run, work, since)
        return second_review.outcome("claude", claude_model(), findings=findings)
    prompt = review_prompt(run, work, since)
    try:
        return second_review.review(prompt, changed, work, found)
    except Exception as error:
        reason = "the call of " + second_review.NAMES.get(by, "the reviewer") + " broke ("
        reason += " ".join(str(error).split())[:160] + ")"
        return second_review.outcome(by, found.get("model"), reason)


def step_review(run, work):
    started = time.monotonic()
    since = run.get("since")
    run["second"] = None
    if since and since == out(work, "rev-parse", "HEAD"):
        run["findings"] = []
        run["review_paths"] = []
        return outcome("review", "skip", started, since=since, nothing_new=True)
    run["review_paths"] = branch_paths({"base": since or run["base"]}, work)
    second = chosen_review(run, work, since)
    if second and second["reviewed"]:
        findings = second.pop("findings")
    elif second and second["by"] == "off":
        findings = []
    else:
        findings = claude_review(run, work, since)
    if second:
        run["second"] = second
        print("ship: src/ is reviewed by " + second_review.who_reviewed(second))
    run["findings"] = findings
    return outcome("review", "pass", started, findings=findings, since=since)


def verify_finding(run, work, finding, recheck):
    prompt = brief("verify.md")
    if recheck:
        prompt += "\n\nRecheck after a fix: judge the current files."
    prompt += "\n\nFinding " + finding["id"] + " (" + finding["file"] + ":" + str(finding["line"])
    prompt += "): " + finding["claim"]
    if finding.get("by") == "try":
        prompt += context(span(run), work)
    else:
        prompt += context(run, work, start=run.get("since"))
    answer = call_child("verify", prompt, work)
    evidence = str(answer.get("evidence") or "").strip()
    return {
        "confirmed": answer.get("confirmed") is True and bool(evidence),
        "gone": answer.get("confirmed") is False and bool(evidence),
        "said": answer.get("confirmed"),
        "evidence": evidence,
        **second_review.stated_severity(answer),
    }


def weigh(finding):
    """Sets the severity that counts for a finding with its verdict and says whether it is a
    confirmed error, the only one that stops a run. The higher of the reviewer's and the
    verifier's counts, so neither lowers the other's. A finding of the try step has no reviewer."""
    verdict = finding["verdict"]
    if not verdict["confirmed"]:
        finding.setdefault("severity", "error")
        return False
    said = {"verifier": verdict["severity"]}
    if finding.get("severity"):
        said["reviewer"] = finding["severity"]
    finding["severities"] = said
    finding["severity"] = max(said.values(), key=second_review.SEVERITIES.index)
    return finding["severity"] == "error"


def fix_loop(run, work, finding):
    for _attempt in range(tries()):
        finding["attempts"] = finding.get("attempts", 0) + 1
        problem = "Review finding " + finding["id"] + " at " + finding["file"] + ":"
        problem += str(finding["line"]) + ", confirmed by the verifier: " + finding["claim"]
        problem += "\nVerifier evidence: " + str((finding.get("verdict") or {}).get("evidence"))
        summary, reason, restored = fixer(run, work, "review", problem)
        if restored:
            return finding_ask(run, finding, "fixer_main", "restored: " + ", ".join(restored))
        if leaf_answer(reason):
            finding["outcome"] = "not_a_defect"
            finding["not_a_defect"] = reason
            return "drop"
        if reason:
            return finding_ask(run, finding, "fixer_not_a_defect", "fixer: " + reason)
        because = ""
        if finding.get("bloat"):
            because = finding["id"] + " bloated drill, confirmed: " + finding["claim"][:160]
        if not commit_fix(run, work, "review", summary, " ".join(because.split())):
            continue
        again = verify_finding(run, work, finding, recheck=True)
        finding["recheck"] = again
        if again["gone"]:
            finding["outcome"] = "fixed"
            finding["fixed_in"] = out(work, "rev-parse", "HEAD")
            return "fixed"
    finding["outcome"] = "failed"
    return "fail"


def attempts(run):
    total = 0
    for finding in run.get("findings", []):
        total += finding.get("attempts", 0)
    return total


def step_verify(run, work):
    started = time.monotonic()
    asks = []
    fixed = 0
    for finding in run.get("findings", []):
        if finding["kind"] != "defect":
            continue
        finding["verdict"] = verify_finding(run, work, finding, recheck=False)
        stops = weigh(finding)
        if finding["verdict"]["confirmed"] and not stops:
            finding["outcome"] = "open"
            continue
        if is_trunk(finding["file"]):
            unasked = run.get("pr_branch") or finding["severity"] != "error"
            if unasked and not finding["verdict"]["confirmed"]:
                finding["outcome"] = "open"
                continue
            asks.append(finding_ask(run, finding, "main_defect"))
            continue
        if not finding["verdict"]["confirmed"]:
            unsure = run.get("pr_branch") and finding["verdict"]["said"] is True
            finding["outcome"] = "open" if unsure else "refuted"
            continue
        if not fixer_can_edit(finding["file"]):
            asks.append(finding_ask(run, finding, "hook_defect"))
            continue
        if at_limit(run):
            asks.append(finding_ask(run, finding, "limit_defect"))
            continue
        result = fix_loop(run, work, finding)
        if result == "fail":
            return outcome(
                "verify", "fail", started, findings=run["findings"], attempts=attempts(run)
            )
        if result == "drop":
            return dropped("verify", started, finding["not_a_defect"], attempts(run))
        if result == "fixed":
            fixed += 1
        else:
            asks.append(result)
    run["reviewed"] = out(work, "rev-parse", "HEAD")
    if asks:
        return outcome(
            "verify", "ask", started, findings=run["findings"], attempts=attempts(run), asks=asks
        )
    return outcome(
        "verify",
        "fixed" if fixed else "pass",
        started,
        findings=run["findings"],
        attempts=attempts(run),
    )


def drills_opening(notes, tests):
    folder = re.escape(DOCS.rstrip("/"))
    patterns = []
    for name in notes:
        patterns.append(
            re.compile(
                r"""["']""" + folder + r"""["']\s*/\s*["']""" + re.escape(name) + r"""["']"""
            )
        )
    names = []
    for drill in sorted(Path(tests).glob("drill_*.py")):
        text = drill.read_text(encoding="utf-8", errors="replace")
        for pattern in patterns:
            if pattern.search(text):
                names.append(drill.name)
                break
    return names


def select_drills(work, sections):
    """The drills in the diff, the drills naming a changed file, and the standing checks. A note
    selects only the drills that open it ("docs" / "<name>.md"): its name is also a plain word,
    and drill_ship.py's invented DECISIONS.md made every push of a decision run all its cases."""
    tests = os.path.join(work, "tests")
    names = mutation_check.drills_in_diff(sections)
    stems = []
    notes = []
    python = False
    prose = False
    for path, _text in sections:
        if path.startswith(DOCS) and path.endswith(".md"):
            notes.append(path[len(DOCS) :])
        else:
            stems.append(Path(path).stem)
        if path.endswith(".py"):
            python = True
        if path.endswith(".md") or path in MEMORY_FILES:
            prose = True
    for name in mutation_check.drills_naming(stems, tests) + drills_opening(notes, tests):
        if name not in names:
            names.append(name)
    extra = ["drill_ruff.py"]
    if python:
        extra.append("drill_pyright.py")
    if prose:
        extra.append("drill_boundaries.py")
    for name in extra:
        if name not in names and os.path.isfile(os.path.join(tests, name)):
            names.append(name)
    return names


def touches_trunk(paths):
    for path in paths:
        if is_trunk(path):
            return True
    return False


def run_one(work, name, env):
    began = time.monotonic()
    try:
        done = subprocess.run(
            [sys.executable, os.path.join(work, "tests", name)],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
        ok = done.returncode == 0
        text = done.stdout + done.stderr
    except subprocess.TimeoutExpired:
        ok = False
        text = name + " timed out after 600 s"
    return {
        "ok": ok,
        "output": tail(text),
        "fails": fail_lines(text),
        "seconds": round(time.monotonic() - began, 2),
    }


def run_drills(work, names):
    env = mutation_check.drill_env(work)
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {}
        for name in names:
            futures[pool.submit(run_one, work, name, env)] = name
        for future in concurrent.futures.as_completed(futures):
            results[futures[future]] = future.result()
    return results


def trunk_commits(run, work):
    found = []
    for line in lines(out(work, "log", "--format=%H %s", run["base"] + "..HEAD")):
        sha, _space, subject = line.partition(" ")
        touches = False
        for path in lines(out(work, "diff-tree", "--no-commit-id", "--name-only", "-r", sha)):
            if is_trunk(path) and path.endswith(".py"):
                touches = True
        found.append((subject, touches))
    return found


def trunk_messages(run, work):
    found = []
    for sha in lines(out(work, "log", "--reverse", "--format=%H", run["base"] + "..HEAD")):
        found.append(out(work, "log", "-1", "--format=%B", sha))
    return (chr(10) * 2).join(found)


def no_drill_message(commits):
    said = []
    for subject, touches in commits:
        if not touches:
            continue
        if not mutation_check.no_drill_subject(subject):
            return ""
        said.append(subject)
    return said[0] if said else ""


def unpinned_trunk(revert, exempt=()):
    if revert.get("status") == "error":
        return "the revert-and-rerun could not run: " + str(revert.get("detail"))
    found = []
    for entry in revert.get("files") or []:
        if entry.get("path") in exempt:
            continue
        if is_trunk(entry.get("path", "")) and entry.get("status") != "pinned":
            found.append(entry["path"] + " (" + str(entry.get("status")) + ")")
    if found:
        return "not pinned by any drill: " + ", ".join(found)
    return ""


def file_at(work, revision, path):
    done = git(work, "show", revision + ":" + path, check=False)
    return done.stdout if done.returncode == 0 else None


def code_shape(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            first = body[0] if body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree)


def comment_only(before, after):
    shape = code_shape(before)
    return shape is not None and shape == code_shape(after)


def comment_only_paths(run, work, paths):
    found = []
    for path in paths:
        before = file_at(work, run["base"], path)
        after = file_at(work, "HEAD", path)
        if before is not None and after is not None and comment_only(before, after):
            found.append(path)
    return found


def mutation_budget(diff_text):
    count = 0
    for path, _text in mutation_check.split_sections(diff_text):
        if path.endswith(".py") and not path.startswith("tests/"):
            count += 1
    return min(21600, max(300, 300 * count))


def mutation(run, work, quiet=()):
    holder = tempfile.mkdtemp(prefix="project-ship-base-")
    base_tree = os.path.join(holder, "tree")
    try:
        git(work, "worktree", "add", "--detach", base_tree, run["base"])
        message = no_drill_message(trunk_commits(run, work))
        diff = range_diff(run, work, binary=True)
        if quiet:
            kept = ""
            for path, text in mutation_check.split_sections(diff):
                if path not in quiet:
                    kept += text
            diff = kept
        return mutation_check.check(
            base_tree,
            diff,
            message,
            mutation_budget(diff),
            worktree_message=trunk_messages(run, work),
        )
    finally:
        git(work, "worktree", "remove", "--force", base_tree, check=False)
        shutil.rmtree(holder, ignore_errors=True)


def branch_paths(run, work):
    """Every changed path, a moved file as both its names, non-ASCII names unquoted."""
    args = ["-c", "core.quotepath=off", "diff", "--no-renames", "--name-only", run["base"], "HEAD"]
    return lines(out(work, *args))


def trunk_python(run, work):
    """(changed src/ .py files, those among them that change comments only)"""
    found = []
    for path in branch_paths(run, work):
        if is_trunk(path) and path.endswith(".py"):
            found.append(path)
    return found, comment_only_paths(run, work, found)


def exempt_files(run, work, paths):
    """The files that only commits saying `no drill:` touch; commit_range.py lets those pass."""
    found = []
    for path in paths:
        args = ["log", "--no-merges", "--full-history", "--format=%s", run["base"] + "..HEAD"]
        said = lines(out(work, *args, "--", path))
        if said and all(mutation_check.no_drill_subject(subject) for subject in said):
            found.append(path)
    return found


def revert_check(base):
    work = out(os.getcwd(), "rev-parse", "--show-toplevel")
    run = {"base": out(work, "rev-parse", base + "^{commit}")}
    changed, quiet = trunk_python(run, work)
    exempt = exempt_files(run, work, changed)
    for path in exempt:
        print("no drill is asked for, its commits say no drill: " + path)
    if len(set(quiet) | set(exempt)) == len(changed):
        print("ok: no src/ code to undo")
        return 0
    revert = mutation(run, work, quiet)
    problem = unpinned_trunk(revert, exempt)
    if problem:
        print("FAIL  revert-and-rerun: " + problem)
        print("Add a drill, or say why none is possible in the commit's subject: no drill: <why>")
        return 1
    print("ok: revert-and-rerun " + str(revert.get("status")) + ": " + str(revert.get("detail")))
    return 0


def gate_env(work, base):
    env = mutation_check.drill_env(work)
    env["PROJECT_RATCHET_BASE"] = base
    return env


def run_gate_command(folder, label, command, env):
    began = time.monotonic()
    try:
        done = subprocess.run(
            command,
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GATE_SECONDS,
        )
        ok = done.returncode == 0
        text = done.stdout + done.stderr
    except subprocess.TimeoutExpired:
        ok = False
        text = label + " timed out after " + str(GATE_SECONDS) + " s"
    except OSError as error:
        ok = False
        text = label + " could not start: " + str(error)
    return {
        "ok": ok,
        "output": tail(text),
        "fails": fail_lines(text),
        "failed": failed_drills(text),
        "seconds": round(time.monotonic() - began, 2),
    }


def frontend_commands():
    stub = os.environ.get("PROJECT_SHIP_FRONTEND")
    found = []
    if stub:
        for command in json.loads(stub):
            found.append((" ".join(command), command))
        return found
    npm = shutil.which("npm", path=NODE_DIR + os.pathsep + os.environ.get("PATH", ""))
    for script in (["ci"], ["run", "lint"], ["run", "build"], ["run", "test:ui"]):
        found.append(("npm " + " ".join(script), [npm or "npm", *script]))
    return found


def ui_compare(run, work, paths):
    front = False
    for path in paths:
        if path.startswith(FRONTEND):
            front = True
    if not front:
        return ""
    script = os.environ.get("PROJECT_SHIP_UI_COMPARE") or os.path.join(
        os.path.expanduser("~"), ".claude", "skills", "ui-compare", "ui_compare.py"
    )
    if not os.path.isfile(script):
        return "ui-compare: skipped (skill missing)"
    if not os.path.isfile(os.path.join(work, ".ui-compare.json")):
        return "ui-compare: skipped (no .ui-compare.json)"
    try:
        wait = float(os.environ.get("PROJECT_SHIP_UI_COMPARE_TIMEOUT", UI_COMPARE_SECONDS))
        done = subprocess.run(
            [
                sys.executable,
                script,
                "--repo",
                work,
                "--base",
                run["base"],
                "--head",
                out(work, "rev-parse", "HEAD"),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=wait,
        )
    except subprocess.TimeoutExpired:
        return "ui-compare: skipped (timed out)"
    except (OSError, ShipError) as error:
        return "ui-compare: skipped (" + str(error) + ")"
    last = ""
    for line in lines(done.stdout):
        last = line
    if done.returncode == 0 and last.startswith("UI_COMPARE ") and "FAILED" not in last:
        return "ui-compare: " + last[len("UI_COMPARE ") :].strip()
    return "ui-compare: skipped (exit " + str(done.returncode) + ")"


def failed_drills(text):
    found = []
    for line in DRILLS_FAILED.findall(text):
        for name in line.split(","):
            if name.strip():
                found.append(name.strip())
    if not found:
        found = DRILL_FAIL.findall(text)
    return found


def full_drills(run, work):
    return run_gate_command(
        work,
        "run_drills.py",
        [sys.executable, os.path.join(work, "tests", "run_drills.py")],
        gate_env(work, run["base"]),
    )


def branch_checks(run, work):
    """What verify.yml runs for a branch, made here when GitHub starts no run."""
    result = full_drills(run, work)
    if not result["ok"]:
        return result
    hook = str(Path(__file__).resolve())
    ranged = [os.path.join(work, "tests", "commit_range.py"), run["base"], "HEAD"]
    for label, command in (
        ("commit_range.py", ranged),
        ("revert-and-rerun", [hook, "--revert-check", run["base"]]),
    ):
        env = gate_env(work, run["base"])
        checked = run_gate_command(work, label, [sys.executable, *command], env)
        if not checked["ok"]:
            return checked
    return result


def full_gate(run, work, paths):
    env = gate_env(work, run["base"])
    found = {}
    committed = run_gate_command(
        work,
        "commit_range.py",
        [sys.executable, os.path.join(work, "tests", "commit_range.py"), run["base"], "HEAD"],
        env,
    )
    if not committed["ok"]:
        found["commit_range.py"] = committed
    front = False
    for path in paths:
        if path.startswith(FRONTEND):
            front = True
    if front:
        front_env = dict(env)
        front_env["PATH"] = NODE_DIR + os.pathsep + front_env.get("PATH", "")
        for label, command in frontend_commands():
            result = run_gate_command(os.path.join(work, "frontend"), label, command, front_env)
            if not result["ok"]:
                found[label] = result
                break
    return found


def step_test(run, work):
    started = time.monotonic()
    if run.get("pr_branch") and not run.get("push_only"):
        return outcome("test", "skip", started, reason="GitHub Actions runs it for the branch")
    pushed = span(run)
    attempts = 0
    while True:
        sections = mutation_check.split_sections(range_diff(pushed, work))
        names = select_drills(work, sections)
        for name in names:
            if name not in run["selected"]:
                run["selected"].append(name)
        results = run_drills(work, names)
        gate = full_gate(pushed, work, [path for path, _text in sections])
        for name in gate:
            names.append(name)
            results[name] = gate[name]
        red = []
        for name in names:
            if not results[name]["ok"] and name not in ("drill_ruff.py", "commit_range.py"):
                red.append(name)
        if not red:
            break
        output = ""
        for name in red:
            shown = with_fails(results[name]["fails"], results[name]["output"], name)
            output += "\n--- " + name + "\n" + shown
        if touches_trunk([path for path, _text in sections]):
            ask = new_ask(
                run,
                "T",
                "test",
                "test_red",
                "tests/" + red[0],
                0,
                "red: " + ", ".join(red),
                evidence=output,
            )
            return outcome("test", "ask", started, attempts=attempts, asks=[ask], drills=names)
        if attempts >= tries():
            return outcome("test", "fail", started, attempts=attempts, drills=names)
        attempts += 1
        summary, reason, restored = fixer(run, work, "test", "These drills are red:" + output)
        if not restored and leaf_answer(reason):
            return dropped("test", started, reason, attempts)
        if restored or reason:
            kind = "fixer_main" if restored else "fixer_not_a_defect"
            ask = new_ask(
                run,
                "T",
                "test",
                kind,
                "tests/" + red[0],
                0,
                "red: " + ", ".join(red),
                evidence=reason or "restored: " + ", ".join(restored),
            )
            return outcome("test", "ask", started, attempts=attempts, asks=[ask], drills=names)
        commit_fix(run, work, "test", summary)
    trunk_py = []
    for path, _text in sections:
        if is_trunk(path) and path.endswith(".py"):
            trunk_py.append(path)
    quiet = comment_only_paths(pushed, work, trunk_py)
    for path in quiet:
        print("ship: the revert-and-rerun skips " + path + " (comments and docstrings only)")
    revert = None
    asks = []
    if len(quiet) < len(trunk_py):
        revert = mutation(pushed, work, quiet)
        problem = unpinned_trunk(revert)
        if problem:
            asks.append(new_ask(run, "M", "test", "unpinned", "src/", 0, problem))
    if "commit_range.py" in results and not results["commit_range.py"]["ok"]:
        asks.append(
            new_ask(
                run,
                "T",
                "test",
                "commit_range",
                "tests/commit_range.py",
                0,
                "red: commit_range.py",
                evidence=results["commit_range.py"]["output"],
            )
        )
    if asks:
        return outcome(
            "test", "ask", started, attempts=attempts, asks=asks, drills=names, mutation=revert
        )
    status = "fixed" if attempts else "pass"
    compared = ui_compare(pushed, work, [path for path, _text in sections])
    if compared:
        print("ship: " + compared)
    return outcome(
        "test",
        status,
        started,
        attempts=attempts,
        drills=names,
        mutation=revert,
        comment_only=quiet,
        ui_compare=compared,
    )


def step_boundaries(run, work):
    started = time.monotonic()
    run["reviewed"] = out(work, "rev-parse", "HEAD")
    run["review_paths"] = []
    name = "drill_boundaries.py"
    if name not in run["selected"]:
        run["selected"].append(name)
    result = run_drills(work, [name])[name]
    if not result["ok"]:
        print("ship: " + name + " is red on a note-only push; nothing is pushed")
        print(with_fails(result["fails"], result["output"], name))
        return outcome("boundaries", "fail", started, drills=[name], output=result["output"])
    return outcome("boundaries", "pass", started, drills=[name])


def step_document(run, work):
    started = time.monotonic()
    try:
        answer = call_child("document", brief("document.md") + context(span(run), work), work)
    except ShipError as error:
        return outcome("document", "skip", started, error=str(error))
    gaps = answer.get("gaps") if isinstance(answer.get("gaps"), list) else []
    leaf = []
    logged = []
    denied = []
    for gap in gaps:
        if not isinstance(gap, dict):
            continue
        path = repo_path(work, gap.get("file") or "")
        if path and not is_trunk(path) and path not in MEMORY_FILES:
            if fixer_can_edit(path):
                leaf.append(gap)
            else:
                denied.append(path)
                print(
                    "ship: not applied: "
                    + path
                    + " (the fixer cannot edit .claude/): "
                    + str(gap.get("claim") or "")
                )
        else:
            logged.append(gap)
    if not leaf:
        return outcome("document", "pass", started, findings=gaps, not_applied=denied)
    summary, reason, restored = fixer(
        run, work, "document", "Documentation gaps: " + json.dumps(leaf)
    )
    if restored:
        ask = new_ask(
            run, "D", "document", "fixer_main", restored[0], 0, "restored: " + ", ".join(restored)
        )
        return outcome(
            "document", "ask", started, findings=gaps, attempts=1, asks=[ask], not_applied=denied
        )
    if leaf_answer(reason):
        return outcome(
            "document",
            "pass",
            started,
            findings=gaps,
            attempts=1,
            not_a_defect=reason,
            not_applied=denied,
        )
    if reason:
        ask = new_ask(
            run,
            "D",
            "document",
            "fixer_not_a_defect",
            leaf[0].get("file"),
            0,
            str(leaf[0].get("claim")),
            evidence=reason,
        )
        return outcome(
            "document", "ask", started, findings=gaps, attempts=1, asks=[ask], not_applied=denied
        )
    if not commit_fix(run, work, "document", summary):
        changed = []
    else:
        changed = lines(out(work, "show", "--name-only", "--format=", "HEAD"))
    for gap in leaf:
        path = repo_path(work, gap.get("file") or "")
        if path not in changed:
            denied.append(path)
            print("ship: not applied: " + path + " (the fixer left it unchanged)")
    if not changed:
        return outcome(
            "document",
            "pass",
            started,
            findings=gaps,
            attempts=1,
            unchanged=True,
            not_applied=denied,
        )
    return outcome("document", "fixed", started, findings=gaps, attempts=1, not_applied=denied)


def ruff(work, *args):
    return subprocess.run(
        RUFF + list(args),
        cwd=work,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


def autofix(run, work):
    leaf = []
    for path in changed_paths(span(run), work):
        if path.endswith(".py") and not is_trunk(path) and Path(work, path).is_file():
            leaf.append(path)
    if leaf:
        ruff(work, "format", *leaf)
        ruff(work, "check", "--fix", "--quiet", *leaf)
        commit_fix(run, work, "lint", "ruff format and ruff check --fix")


def step_lint(run, work):
    started = time.monotonic()
    attempts = 0
    autofix(run, work)
    while os.path.isfile(os.path.join(work, "tests", "drill_ruff.py")):
        result = run_drills(work, ["drill_ruff.py"])["drill_ruff.py"]
        if result["ok"]:
            break
        trunk = []
        for path in changed_paths(span(run), work):
            if is_trunk(path) and path.endswith(".py") and Path(work, path).is_file():
                trunk.append(path)
        if trunk:
            checked = ruff(work, "check", *trunk)
            formatted = ruff(work, "format", "--check", *trunk)
            if checked.returncode != 0 or formatted.returncode != 0:
                ask = new_ask(
                    run,
                    "L",
                    "lint",
                    "lint_main",
                    trunk[0],
                    0,
                    "ruff fails on src/",
                    evidence=tail(checked.stdout + formatted.stdout),
                )
                return outcome("lint", "ask", started, attempts=attempts, asks=[ask])
        if attempts >= tries():
            return outcome("lint", "fail", started, attempts=attempts)
        attempts += 1
        summary, reason, restored = fixer(
            run, work, "lint", "tests/drill_ruff.py is red:\n" + result["output"]
        )
        if not restored and leaf_answer(reason):
            return dropped("lint", started, reason, attempts)
        if restored or reason:
            kind = "fixer_main" if restored else "fixer_not_a_defect"
            ask = new_ask(
                run,
                "L",
                "lint",
                kind,
                "tests/drill_ruff.py",
                0,
                "drill_ruff red",
                evidence=reason or ", ".join(restored),
            )
            return outcome("lint", "ask", started, attempts=attempts, asks=[ask])
        commit_fix(run, work, "lint", summary)
        autofix(run, work)
    return outcome("lint", "fixed" if attempts else "pass", started, attempts=attempts)


def assert_reviewed(work, reviewed):
    head = out(work, "rev-parse", "HEAD")
    if not reviewed:
        raise ShipError("refusing to push: no reviewed commit recorded")
    if head != reviewed and not is_ancestor(work, reviewed, head):
        raise ShipError(
            "refusing to push: HEAD "
            + head[:12]
            + " does not descend from the reviewed commit "
            + reviewed[:12]
        )
    return head


def patch_id(work, older, newer):
    diff = git(work, "diff", "--no-color", "--no-ext-diff", older, newer).stdout
    done = subprocess.run(
        ["git", "patch-id", "--stable"],
        cwd=work,
        input=diff,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return (done.stdout.split() or [""])[0]


def nested(step, inner, started):
    return outcome(
        step,
        inner["status"],
        started,
        asks=inner.get("asks", []),
        resume_at=inner.get("resume_at") or "push",
        not_a_defect=inner.get("not_a_defect"),
    )


def open_pull_request(run, work):
    asked = ["pr", "list", "--head", run["pr_branch"], "--base", "main", "--state", "open"]
    listed = json.loads(gh(asked + ["--json", "url,body"], work))
    return listed[0] if listed else None


def mark_outdated(run, work, commit):
    found = open_pull_request(run, work)
    text = pr_text.outdated(found.get("body") or "", commit[:12]) if found else None
    if text:
        path = runs_dir(run) / (run["id"] + ".outdated.md")
        path.write_text(text, encoding="utf-8", newline="\n")
        gh(["pr", "edit", found["url"], "--body-file", str(path)], work)
        if run.get("push_only"):
            print("ship: the text of " + found["url"] + " is out of date; --pr writes it anew")


def push_branch(run, work):
    started = time.monotonic()
    head = assert_reviewed(work, run["reviewed"])
    before = remote_branch_tip(run, work)
    if before != head:
        target = head + ":refs/heads/" + run["pr_branch"]
        git_retrying(work, "push", remote(), target, again=server_rejected, timeout=3600)
    run["pr_head"] = head
    if before and before != head:
        mark_outdated(run, work, head)
    return outcome("push", "pass", started, branch=run["pr_branch"])


def open_review(run, tries=True):
    """Open questions, src/ findings the verifier did not confirm and findings dropped without a
    reason, with those of the earlier run whose commits this run did not read again. The try step
    runs the earlier run's failed cases again, so only this run's try findings count. What
    listed_findings names is counted there, not here."""
    count = 0
    for finding in run["findings"]:
        if not tries and finding.get("by") == "try":
            continue
        if is_listed(finding):
            continue
        if finding["kind"] == "question" or finding.get("outcome") == "open":
            count += 1
    for given in run["answers"]:
        if not tries and given["ask"].get("kind") == "try_defect":
            continue
        if given["ask"]["step"] == "verify" and given["answer"]["action"] == "drop":
            count += 1
    if run.get("since"):
        path = runs_dir(run) / (run["prior"]["run"] + ".json")
        count += open_review(json.loads(path.read_text(encoding="utf-8")), tries=False)
    return count


def is_listed(finding):
    """A finding the page names: one the owner approved, or a confirmed warning or info."""
    confirmed = (finding.get("verdict") or {}).get("confirmed") is True
    return finding.get("outcome") == "approved" or finding.get("outcome") == "open" and confirmed


def last_tried(run):
    """The newest run of the branch that tried cases, this one or an earlier push: the failed cases
    run again in each, so only its try findings say how things stand."""
    found = run
    for entry in earlier_records(run, "pushes"):
        if entry.get("tried") is not None:
            found = entry
    return run if run.get("tried") is not None else found


def branch_records(run):
    """The records of the branch's earlier runs, those whose review this run builds on included."""
    entries = earlier_records(run)
    known = [entry["id"] for entry in entries]
    for entry in review_rounds(run)[:-1]:
        if entry["id"] not in known:
            entries.append(entry)
    return entries


def listed_findings(run):
    """The findings the page names, those of the branch's earlier runs first: a later run does not
    look at them again, so each carries the run that raised it. The try step does run its failed
    cases again, so of its findings an earlier run gives only the approved ones."""
    found = []
    seen = []
    latest = last_tried(run).get("id")
    for entry in [*branch_records(run), run]:
        for finding in entry.get("findings") or []:
            place = (finding.get("file"), finding.get("claim"))
            if not is_listed(finding) or place in seen:
                continue
            again = entry.get("id") != latest and finding.get("by") == "try"
            if again and finding["outcome"] != "approved":
                continue
            seen.append(place)
            found.append(dict(finding, run=None if entry is run else entry["id"]))
    return found


def open_gaps(entry):
    """How many documentation gaps of a run nobody settled."""
    step = last_step(entry, "document")
    gaps = step.get("findings", [])
    for given in entry["answers"]:
        if given["ask"]["step"] == "document" and given["answer"]["action"] == "drop":
            return len(gaps)
    count = 0
    for gap in gaps:
        path = repo_path(entry["worktree"], gap.get("file") or "") if isinstance(gap, dict) else ""
        if not path or is_trunk(path) or path in MEMORY_FILES or path in step["not_applied"]:
            count += 1
    return count


def open_findings(run):
    """How many findings of the AI review nobody settled. The document step of a run reads what no
    earlier push covered, so the gaps of each push count beside this run's."""
    tried = last_tried(run)
    count = open_review(run, tries=tried is run) + len(listed_findings(run))
    if tried is not run:
        alone = dict(tried, since=None)
        count += open_review(alone) - open_review(alone, tries=False)
    for entry in [*earlier_records(run, "pushes"), run]:
        count += open_gaps(entry)
    return count


UNDONE = "The change undone, a test must fail"


def revert_proof(run, work):
    """(src/ files whose undoing turned a drill red, its proof rows, the checks that did not run).
    Before CI ran (step_text) it says what a green CI will have shown; a red one opens no page."""
    changed, quiet = trunk_python(run, work)
    exempt = exempt_files(run, work, changed)
    pinned = []
    others = []
    for path in branch_paths(run, work):
        if not is_trunk(path) or path in quiet:
            continue
        if path in exempt:
            others.append("`" + path + "` (its commit says no drill:)")
        elif path in changed and file_at(work, "HEAD", path) is not None:
            pinned.append(path)
        else:
            others.append("`" + path + "`")
    skipped = [(UNDONE, "not undone: " + ", ".join(others))] if others else []
    if not pinned:
        return [], [], skipped or [(UNDONE, "not needed: no code or data in src/ changed")]
    flow = file_at(work, "HEAD", ".github/workflows/verify.yml") or ""
    if last_step(run, "ci").get("gate") != "local" and "--revert-check" not in flow:
        said = "not run: the branch's verify.yml has no such step"
        return [], [], [(UNDONE, said)] + skipped
    rows = []
    for path in pinned:
        if file_at(work, run["base"], path) is None:
            said = "a new file: it was removed and a test failed. That does not show the test "
            rows.append((UNDONE, "`" + path + "`", said + "checks what the file does"))
        else:
            rows.append((UNDONE, "`" + path + "`", "undone, and a test failed"))
    return pinned, rows, skipped


def last_step(run, name):
    found = {}
    for step in run.get("steps") or []:
        if step["step"] == name:
            found = step
    return found


SHOWN = "The test that shows it works"


def no_value(item):
    """A case that must give no value or be refused, and did."""
    return bool(item.get("now", "").startswith("refused (") or item.get("now") == "None")


def wrong_before(item):
    return bool(item.get("earlier")) or item.get("before_ok") is False


def first(picks, usable, normal, fits):
    """Adds the first usable case not yet picked whose normal mark is normal and that fits."""
    for item in usable:
        if item not in picks and (item.get("normal") is True) == normal and fits(item):
            picks.append(item)
            return True
    return False


def branch_tries(run, work):
    """The run as the page shows it: with the cases its earlier pushes tried (tried) and could not
    run (refused). A later run's result replaces an earlier one of the same case. A case is marked
    carried when src/ changed after it ran, so an old result never reads as today's."""
    kept = {}
    refused = []
    ran = run.get("tried") is not None
    for entry in [*earlier_records(run, "pushes"), run]:
        same = entry is run
        if not same:
            ran = ran or entry.get("tried") is not None
            args = ["diff", "--quiet", entry["pr_head"], "HEAD", "--", TRUNK]
            same = git(work, *args, check=False).returncode == 0
        for item in entry.get("tried") or []:
            kept[pr_text.one_line(item["case"])] = item if same else dict(item, carried=True)
        refused += last_step(entry, "try").get("refused") or []
    return dict(run, tried=list(kept.values()) if ran else None, refused=refused)


def table_rows(run):
    """(rows of what goes in, before and now; (check, why) for a before that did not run) for at
    most three tried cases, chosen here in a fixed order and never by the writer: a normal input,
    one that gives no value or is refused (one that was right before first, so a case wrong before
    is left for the third row), one that was wrong before and is right now. Only a case that was
    compared and went as wanted stands; its before is the earlier run's record, else the run
    against the base version, else "not run", named under Risk."""
    usable = []
    for item in run.get("tried") or []:
        if item.get("carried") is True:
            continue
        if item.get("ok") is True and item.get("checked") is True and "now" in item:
            usable.append(item)
    picks = []
    first(picks, usable, True, lambda _item: True)
    if not first(picks, usable, False, lambda item: no_value(item) and not wrong_before(item)):
        first(picks, usable, False, no_value)
    first(picks, usable, False, wrong_before)
    rows = []
    skipped = []
    for item in picks:
        before = item.get("earlier") or item.get("before")
        if not before:
            before = "not run"
            why = "not run against the base version: " + str(item.get("before_why") or "no record")
            skipped.append(("Before, for " + pr_text.one_line(item["case"]), why))
        rows.append((item["case"], before, item["now"]))
    return rows, skipped


def undone_line(undone):
    """The undo line of Proof; None when nothing was undone, since a check that did not run
    stands under Risk and never under Proof."""
    if not undone[1]:
        return None
    fresh = 0
    for _check, _given, result in undone[1]:
        fresh += result.startswith("a new file")
    text = (
        pr_text.count_of(len(undone[1]), "src/ file")
        + " undone one at a time: a test failed each time"
    )
    if fresh:
        text += "; " + str(fresh) + " of them new, which shows only that a test needs it, "
        text += "not that a test checks what it does"
    if undone[2]:
        text += "; the src/ files not undone are named under Risk"
    return text


def review_line(second):
    sums = {}
    said = []
    for item in second:
        who = second_review.who_reviewed(item["result"])
        if item["result"].get("reviewed"):
            counts = sums.setdefault(who, [0, 0, 0])
            counts[0] += item["result"].get("count") or 0
            counts[1] += item["confirmed"]
            counts[2] += item["fixed"]
        elif who not in said:
            said.append(who)
    named = []
    for who, (found, confirmed, fixed) in sums.items():
        text = who + ": " + pr_text.count_of(found, "finding") + ", "
        text += str(confirmed) + " confirmed by a fresh Claude, " + str(fixed) + " fixed"
        named.append(text)
    return "; ".join(named + said) or None


TESTS_LATER = "not run yet; no pull request opens unless they are green on GitHub"


def proof_headline(run, undone, second):
    """At most four lines below the table of examples and above the folded table, in a fixed order,
    chosen here and never by the writer: all tests, the change undone, the review of src/, the
    unusual inputs. Their size does not grow with the number of checks."""
    found = []
    ci = last_step(run, "ci")
    if ci.get("gate") == "ci":
        tests = "green on GitHub"
        if ci.get("urls"):
            tests += ", " + ci["urls"][0]
    elif not ci:
        tests = TESTS_LATER
    else:
        tests = "green on the laptop; " + str(ci.get("reason"))
    found.append(("All tests", tests))
    undo = undone_line(undone)
    if undo:
        found.append(("The change undone", undo))
    review = review_line(second)
    if review:
        found.append(("The review of src/", review))
    if run.get("tried") is not None:
        said = pr_text.unusual_line(run["tried"])
        refused = run.get("refused") or last_step(run, "try").get("refused") or []
        if refused:
            said += "; " + str(len(refused)) + " not run, named under Risk"
        found.append(("Unusual inputs", said))
    return found


def proof_rows(run, work, answer, undone):
    """(rows of check, input and result for what ran, (check, why) for what did not, the headline
    lines above the fold, the table of examples above them)"""
    ci = last_step(run, "ci")
    short = "commit " + str(run.get("pr_head") or run["head"])[:12]
    if ci.get("gate") == "ci":
        rows = [("All tests", short, "green on GitHub")]
    elif not ci:
        rows = [("All tests", short, TESTS_LATER)]
    else:
        rows = [("All tests", short, "green on the laptop; " + str(ci.get("reason")))]
    skipped = []
    named = repo_path(work, answer.get("shown_by") or "")
    if re.fullmatch(r"tests/drill_\w+\.py", named) and Path(work, named).is_file():
        rows.append((SHOWN, "`" + named + "`", "green in that run"))
    else:
        skipped.append((SHOWN, "no test was named"))
    rows += undone[1]
    skipped += undone[2]
    for path in changed_paths(span(run), work):
        if path.startswith(FRONTEND):
            skipped.append(("The checks of " + FRONTEND, "not run: --pr does not run them"))
            break
    failed = ""
    for entry in [*earlier_records(run, "pushes"), run]:
        failed = failed or last_step(entry, "document").get("error")
    if failed:
        skipped.append(("The notes still match the code", "not checked: " + str(failed)[:200]))
    second = second_lines(run, work)
    for said in second:
        if said["proof"] is None:
            skipped.append(("The AI review", str(said["result"].get("reason"))))
            continue
        check, result = said["proof"]
        rows.append((check, "the src/ changes", result))
    rows += pr_text.tried_rows(run.get("tried"))
    refused = run.get("refused") or last_step(run, "try").get("refused") or []
    if refused:
        said = pr_text.count_of(len(refused), "input") + " not run: " + "; ".join(refused)
        skipped.append(("Tried", " ".join(said.split())[:600]))
    table, unrun = table_rows(run)
    skipped += unrun
    return rows, skipped, proof_headline(run, undone, second), table


def co_authors(run, work):
    trailers = "--format=%(trailers:key=Co-Authored-By,valueonly)"
    names = []
    for line in lines(out(work, "log", trailers, run["base"] + "..HEAD")):
        name = line.split("<")[0].strip()
        if name and name not in names:
            names.append(name)
    return ", ".join(names) or "the commits name no model"


def piece_list(found):
    text = "\n\nPieces the owner must read:\n"
    for piece in found:
        text += "- " + piece["id"] + ": " + pr_text.piece_place(piece) + ", " + piece["why"] + "\n"
    return text if found else text + "(none)\n"


def unanswered_list(run):
    """The tried cases with no right answer given, case and output as the record holds them: all
    the writer may ask about under questions."""
    text = (
        "\n\nTried cases that ran with no right answer given (the only ones questions may name):\n"
    )
    count = 0
    for item in run.get("tried") or []:
        if item.get("ok") is True and item.get("checked") is not True:
            output = pr_text.one_line(item.get("now") or item.get("result"))
            said = {"case": pr_text.one_line(item["case"]), "output": output}
            text += "- " + json.dumps(said, ensure_ascii=False) + "\n"
            count += 1
    return text if count else text + "(none)\n"


def settled_answers(run):
    """The findings of this run and the branch's earlier ones that were approved or answered "not a
    defect", with the words of the answer: the writer of the text does not raise them again."""
    text = ""
    for entry in [*branch_records(run), run]:
        for given in entry.get("answers") or []:
            if given["answer"]["action"] not in ("approve", "answered"):
                continue
            text += (
                "- " + str(given["ask"]["file"]) + ": " + pr_text.one_line(given["ask"]["claim"])
            )
            text += " -> " + pr_text.one_line(given["answer"]["text"]) + "\n"
    if not text:
        return ""
    return "\n\nFindings already settled for the owner; do not raise them again:\n" + text


def changed_pieces(run, work):
    command = ["git", "-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff"]
    command += ["--no-textconv", "--no-renames", "-U0", "--inter-hunk-context=0"]
    command += ["--src-prefix=a/", "--dst-prefix=b/", run["base"], "HEAD"]
    done = subprocess.run(command, cwd=work, capture_output=True, timeout=600)
    if done.returncode != 0:
        raise ShipError("git diff failed: " + done.stderr.decode("utf-8", "replace")[:400])
    found = pr_text.pieces(done.stdout.decode("utf-8", "replace"))
    shown = {piece["path"] for piece in found}
    if shown != set(branch_paths(run, work)):
        raise ShipError("the pull request text would miss a changed file; no text is written")
    return found


def review_rounds(run):
    """This run and the earlier ones whose review it builds on, oldest first."""
    rounds = [run]
    while rounds[0].get("since"):
        path = runs_dir(run) / (rounds[0]["prior"]["run"] + ".json")
        rounds.insert(0, json.loads(path.read_text(encoding="utf-8")))
    return rounds


def second_lines(run, work):
    """The pull request's lines about who reviewed src/, for each round that read src/; a finding
    of the try step is no finding of the review. Each is a Proof row, since a round the chosen
    reviewer could not do, Claude did; only a review switched off stands under Risk instead."""
    found = []
    for entry in review_rounds(run):
        if not entry.get("second"):
            continue
        confirmed = 0
        fixed = 0
        for finding in entry["findings"]:
            if finding.get("by") == "try":
                continue
            confirmed += (finding.get("verdict") or {}).get("confirmed") is True
            fixed += finding.get("outcome") == "fixed"
        said = second_review.pr_lines(entry["second"], confirmed, fixed)
        found.append(dict(said, result=entry["second"], confirmed=confirmed, fixed=fixed))
    if not found and touches_trunk(branch_paths(run, work)):
        result = {"by": "claude", "reviewed": False, "reason": EARLIER_REVIEW}
        found.append(dict(second_review.pr_lines(result), result=result, confirmed=0, fixed=0))
    return found


def in_rounds(said):
    """One name when every round had the same, else each round with its own."""
    names = []
    rounds = []
    for number, who in said:
        rounds.append("round " + str(number) + ": " + who)
        if who not in names:
            names.append(who)
    return names[0] if len(names) == 1 else "; ".join(rounds)


def round_reviewer(second, claude):
    """Who read the files of a round: Claude itself when it was chosen or nobody else was asked."""
    if not second or (second.get("by") == "claude" and second.get("reviewed")):
        return claude
    return second_review.who_reviewed(second)


def main_reviewers(run, claude):
    """Who reviewed src/ in each round that read it."""
    said = []
    for number, entry in enumerate(review_rounds(run), 1):
        if entry.get("second"):
            said.append((number, round_reviewer(entry["second"], claude)))
    return in_rounds(said or [(1, "Claude, because " + EARLIER_REVIEW)])


def outside_reviewers(run, claude, rest):
    """(who read the files outside src/ in each round that had such files, whether Claude did in
    any): the chosen reviewer reads the whole range of a round it reviewed, Claude every other
    round, nobody a round with the review switched off. A round counts by the paths it reviewed
    (run["review_paths"]); a record without that field falls back on rest, whether the whole
    branch has such files."""
    said = []
    by_claude = False
    for number, entry in enumerate(review_rounds(run), 1):
        paths = entry.get("review_paths")
        has = rest
        if isinstance(paths, list):
            has = False
            for path in paths:
                if not is_trunk(path):
                    has = True
        if not has:
            continue
        second = entry.get("second") or {}
        who = claude
        if second.get("reviewed") or second.get("by") == "off":
            who = round_reviewer(second, claude)
        by_claude = by_claude or who == claude
        said.append((number, who))
    return in_rounds(said) if said else "", by_claude


def reviewed_by(run, work):
    """The agent context's lines on who did which job: the chosen reviewer reads the range and a
    fresh Claude checks its findings; Claude reviews it when the chosen one could not. A reviewer's
    prompt holds the whole range, so a line names Claude for the files outside src/ only when it
    read them and another line names someone else for src/."""
    claude = "Claude (" + claude_model() + ")"
    paths = branch_paths(run, work)
    notes = []
    read = False
    for entry in review_rounds(run):
        read = read or entry.get("review_paths") != []
        if entry.get("short_path"):
            notes += entry.get("unreviewed") or []
    rest = False
    for path in paths:
        if not is_trunk(path):
            rest = True
    outside, by_claude = outside_reviewers(run, claude, rest)
    if not touches_trunk(paths):
        found = [("Reviewed it", outside + (", read-only" if by_claude else ""))] if read else []
    else:
        who = main_reviewers(run, claude)
        if not by_claude or outside == who:
            found = [("Reviewed it", who)]
        else:
            found = [("Reviewed src/", who)]
        for entry in review_rounds(run):
            if (entry.get("second") or {}).get("reviewed"):
                found.append(("Checked its findings", claude + ", a fresh session"))
                break
        if by_claude and outside != who:
            found.append(("Reviewed the files outside src/", outside))
    if notes:
        found.append(("NOT reviewed, pushed as note files only", "; ".join(notes)))
    later = []
    if run["reviewed"]:
        later = lines(out(work, "log", "--reverse", "--format=%s", run["reviewed"] + "..HEAD"))
    if later:
        found.append(("NOT reviewed, made by the pipeline after the review", "; ".join(later)))
    return found


def page_pieces(run, work):
    """(every changed piece, those the owner must read, those a test proves, the undo proof)"""
    found = changed_pieces(run, work)
    quiet = []
    for path in branch_paths(run, work):
        if path.endswith(".py"):
            quiet.append(path)
    quiet = comment_only_paths(run, work, quiet)
    undone = revert_proof(run, work)
    must, proven = pr_text.sort_pieces(found, quiet, undone[0])
    return found, must, proven, undone


def page_facts(run, work, answer, undone):
    facts = {"open": open_findings(run), "run": run["id"], "wrote": co_authors(run, work)}
    facts.update(
        {"reviewed": reviewed_by(run, work), "commits": subjects(run, work), "graph_note": ""}
    )
    facts.update({"second": [], "coauthors": [], "listed": listed_findings(run)})
    for said in second_lines(run, work):
        facts["second"].append(said["agent_context"])
        if said["coauthor"] and said["coauthor"] not in facts["coauthors"]:
            facts["coauthors"].append(said["coauthor"])
    proof = proof_rows(run, work, answer, undone)
    facts["proof"], facts["skipped"], facts["headline"], facts["table"] = proof
    facts["questions"] = pr_text.questions(answer, run.get("tried"))
    facts["unanswered"] = pr_text.unanswered(run.get("tried"))
    return facts


def text_key(run, work):
    """What the sentences of the page rest on: the commit, the cases they may ask about and the
    findings the owner settled."""
    return [out(work, "rev-parse", "HEAD"), unanswered_list(run), settled_answers(run)]


def write_text(run, work):
    """The sentences and graphs of the page, written by one child and checked by a second, at most
    twice; kept in run["text"] with what they rest on, so the page is set later without a child."""
    shown = branch_tries(run, work)
    found, must, proven, undone = page_pieces(shown, work)
    prompt = brief("pull_request.md") + piece_list(must) + unanswered_list(shown)
    prompt += settled_answers(run) + context(run, work)
    raised = list((run.get("text") or {}).get("raised") or [])
    left = []
    differs = []
    meanings = []
    missing = []
    answer = {}
    for _attempt in (1, 2):
        again = pr_text.known_meanings(meanings)
        if differs:
            again += "\n\nA check of your last text against the code found, correct it:\n"
            again += pr_text.bullets(differs)
        answer = call_child("pull_request", prompt + again, work)
        named, left = pr_text.repair(answer, shown["tried"])
        pr_text.check_answer(answer)
        for said in named:
            if said not in raised:
                raised.append(said)
        missing += answer.get("also_read") or []
        pr_text.add_pieces(must, proven, found, answer.get("also_read") or [])
        answer["new_meanings"] = pr_text.add_meanings(meanings, answer)
        order = pr_text.reading_order(must, answer.get("reading"))
        page = pr_text.render(answer, order, proven, found, page_facts(shown, work, answer, undone))
        asked = brief("pull_request_check.md") + "\n\nText:\n" + page + context(run, work)
        checked = call_child("pull_request_check", asked, work)
        if not isinstance(checked.get("missing"), list) or not isinstance(
            checked.get("differs"), list
        ):
            raise ShipError("the check of the pull request text lacks missing or differs")
        missing += checked["missing"]
        pr_text.add_pieces(must, proven, found, checked["missing"])
        differs = checked["differs"]
        if not differs:
            break
    run["text_differs"] = differs
    run["text"] = {"key": text_key(shown, work), "answer": answer, "missing": missing}
    run["text"].update({"raised": raised, "left": left})


def pull_request_page(run, work):
    """The page with the facts of the finished run; the text of step_text stands unless a commit or
    a case to ask about came after it."""
    shown = branch_tries(run, work)
    if (run.get("text") or {}).get("key") != text_key(shown, work):
        write_text(run, work)
    answer = run["text"]["answer"]
    differs = run["text_differs"]
    found, must, proven, undone = page_pieces(shown, work)
    pr_text.add_pieces(must, proven, found, run["text"]["missing"])
    facts = page_facts(shown, work, answer, undone)
    if differs:
        facts["open"] += len(differs)
        facts["graph_note"] = "**Careful:** the check says this text or a graph does not match the "
        facts["graph_note"] += "code in " + str(len(differs)) + " place(s). Trust the code."
    facts["raised"] = run["text"]["raised"] + run["text"]["left"]
    run["writer_raised"] = []
    for said in facts["raised"]:
        run["writer_raised"].append({"severity": "warning", "claim": said})
    order = pr_text.reading_order(must, answer.get("reading"))
    return pr_text.one_line(answer["title"]), pr_text.render(answer, order, proven, found, facts)


def overtaken(run, tip):
    """Another run pushed to the branch: this run's results say nothing about its tip."""
    said = "the branch on GitHub is at " + str(tip)[:12] + ", this run checked "
    return ShipError(said + run["pr_head"][:12] + "; the run of the newer commit writes the text")


def say_fix_commits(run):
    """The pipeline's own fix commits are on GitHub only; the next push needs them in the branch."""
    if run["pr_head"] != run["head"]:
        print("ship: the branch on GitHub holds fix commits yours lacks; before the next change:")
        print("  git pull --ff-only " + remote() + " " + run["pr_branch"])


def step_text(run, work):
    """Writes and checks the text of the pull request before anything long runs."""
    started = time.monotonic()
    write_text(run, work)
    return outcome("text", "pass", started)


def step_pull_request(run, work):
    started = time.monotonic()
    if not run.get("pr_head"):
        raise ShipError("no pushed commit recorded, so no pull request")
    branch = run["pr_branch"]
    title, page = pull_request_page(run, work)
    listed = open_pull_request(run, work)
    if listed:
        run["pr_url"] = listed["url"]
        kept = pr_text.keep_below(listed.get("body") or "", page)
        page = kept or page
    path = runs_dir(run) / (run["id"] + ".pr.md")
    path.write_text(page, encoding="utf-8", newline="\n")
    said = ["--title", title, "--body-file", str(path)]
    tip = tip_on_github(run, work)
    if tip != run["pr_head"]:
        raise overtaken(run, tip)
    if not listed:
        command = ["pr", "create", "--base", "main", "--head", branch]
        run["pr_url"] = gh(command + said, work).strip()
        print("ship: opened the pull request " + run["pr_url"])
    elif kept:
        gh(["pr", "edit", run["pr_url"]] + said, work)
        print("ship: updated the open pull request " + run["pr_url"])
    else:
        print("ship: the text of " + run["pr_url"] + " is not ship.py's, left as it is")
        print("ship: the new text is in " + str(path))
    tip = tip_on_github(run, work)
    if tip != run["pr_head"]:
        mark_outdated(run, work, str(tip))
        raise overtaken(run, tip)
    say_fix_commits(run)
    return outcome(PULL_REQUEST, "pass", started, url=run["pr_url"], reused=bool(listed))


def step_push(run, work):
    if run.get("pr_branch"):
        return push_branch(run, work)
    started = time.monotonic()
    races = 0
    while True:
        head = assert_reviewed(work, run["reviewed"])
        listed = out(work, "ls-remote", remote(), "refs/heads/main").split()
        tip = listed[0] if listed else ""
        if not tip or tip == run["base"] or is_ancestor(work, tip, head):
            try:
                git_retrying(
                    work,
                    "push",
                    remote(),
                    head + ":refs/heads/main",
                    again=server_rejected,
                    timeout=3600,
                )
            except ShipError as error:
                if races >= PUSH_RACES or not main_moved(error.full or str(error)):
                    raise
                races += 1
                print("ship: origin/main moved during the push; rebasing and pushing again")
                continue
            run["landed"] = head
            return outcome("push", "pass", started, landed=run["landed"])
        moves = run.get("main_moves", 0) + 1
        if moves > MAIN_MOVES:
            raise ShipError(
                "origin/main moved "
                + str(moves)
                + " times during the run (at most "
                + str(MAIN_MOVES)
                + " are rebased); run ship again"
            )
        run["main_moves"] = moves
        old_base = run["base"]
        old_reviewed = run["reviewed"]
        after = out(work, "rev-list", "--count", old_reviewed + "..HEAD")
        rebased = step_rebase(run, work)
        run["steps"].append(rebased)
        save(run)
        if rebased.get("empty"):
            return outcome("push", "skip", started, empty=True)
        if rebased["status"] in ("ask", "fail", "drop"):
            return nested("push", rebased, started)
        twin = out(work, "rev-parse", "HEAD~" + after)
        run["retest_open"] = True
        save(run)
        take_lock(run)
        try:
            if run.get("short_path"):
                run["reviewed"] = twin
            elif patch_id(work, old_base, old_reviewed) == patch_id(work, run["base"], twin):
                run["reviewed"] = twin
            else:
                print(
                    "ship: the rebase onto the moved origin/main changed the diff; reviewing again"
                )
                run["since"] = None
                for function in (step_review, step_verify):
                    again = function(run, work)
                    run["steps"].append(again)
                    save(run)
                    if again["status"] in ("ask", "fail", "drop"):
                        return outcome(
                            "push",
                            again["status"],
                            started,
                            asks=again.get("asks", []),
                            resume_at="test",
                            not_a_defect=again.get("not_a_defect"),
                        )
            tested = step_boundaries(run, work) if run.get("short_path") else step_test(run, work)
        finally:
            drop_lock()
        run["steps"].append(tested)
        save(run)
        if tested["status"] in ("ask", "fail", "drop"):
            return nested("push", tested, started)
        run["retest_open"] = False


def ci_runs(work, sha):
    deadline = time.monotonic() + limit("PROJECT_SHIP_CI_TIMEOUT", 1200)
    pause = limit("PROJECT_SHIP_CI_POLL", 30)
    while True:
        text = gh(
            [
                "run",
                "list",
                "--commit",
                sha,
                "--workflow",
                "verify.yml",
                "--json",
                "status,conclusion,databaseId,url",
            ],
            work,
        )
        try:
            runs = json.loads(text)
        except ValueError:
            raise ShipError("gh run list printed no JSON")
        done = bool(runs)
        for entry in runs:
            if entry.get("status") != "completed":
                done = False
        if done:
            return runs
        if time.monotonic() > deadline:
            return None if runs else []
        time.sleep(pause)


def run_jobs(work, number):
    text = gh(["run", "view", number, "--json", "jobs"], work)
    try:
        jobs = json.loads(text).get("jobs")
    except (ValueError, AttributeError):
        return True
    for job in jobs or []:
        if job.get("steps"):
            return True
    return False


def step_ci(run, work):
    started = time.monotonic()
    attempts = 0
    suite = branch_checks if run.get("pr_branch") else full_drills
    while True:
        sha = pushed_head(run)
        runs = ci_runs(work, sha)
        local = None
        why = NOT_STARTED_REASON
        if runs is None:
            why = TIMED_OUT_REASON
            local = locked(run, suite, work)
        elif not runs:
            local = locked(run, suite, work)
        else:
            run["ci_watched"] = True
            failed = []
            for entry in runs:
                if entry.get("conclusion") != "success":
                    failed.append(entry)
            if not failed:
                urls = []
                for entry in runs:
                    if isinstance(entry.get("url"), str) and entry["url"]:
                        urls.append(entry["url"])
                status = "fixed" if attempts else "pass"
                return outcome("ci", status, started, attempts=attempts, gate="ci", urls=urls)
            number = str(failed[0].get("databaseId"))
            broken = failed[0].get("conclusion") == "startup_failure"
            if not broken and not run_jobs(work, number):
                local = locked(run, suite, work)
        if local is not None:
            if local["ok"]:
                return outcome(
                    "ci",
                    "fixed" if attempts else "pass",
                    started,
                    attempts=attempts,
                    gate="local",
                    reason=why,
                    drills=local["output"],
                )
            where = "the full suite run locally (" + why + ")"
            log = local["output"]
            fails = local["fails"]
            red = sorted(set(local["failed"]))
        else:
            where = "CI"
            fails = None
            try:
                log = gh(["run", "view", number, "--log-failed"], work)
            except ShipError as error:
                if not broken:
                    raise
                log = str(error)
            red = sorted(set(CI_FAIL.findall(log)))
        if fails is None:
            fails = fail_lines(log)
        shown = with_fails(fails, tail(log), "the failing log")
        for name in red:
            if name not in run["selected"] and (run.get("push_only") or not run.get("pr_branch")):
                log_line(
                    run,
                    {
                        "kind": "selection_miss",
                        "run": run["id"],
                        "drill": name,
                        "commit": sha,
                        "at": now(),
                    },
                )
        if touches_trunk(changed_paths(run, work)):
            ask = new_ask(
                run,
                "C",
                "ci",
                "ci_red",
                "src/",
                0,
                where + " red on " + sha[:12] + ": " + ", ".join(red),
                evidence=shown,
            )
            return outcome("ci", "ask", started, attempts=attempts, asks=[ask])
        if run.get("short_path"):
            print("ship: " + where + " is red on a note-only push; the short path starts no fixer")
            print(shown)
            return outcome("ci", "fail", started, attempts=attempts)
        if attempts >= tries():
            return outcome("ci", "fail", started, attempts=attempts)
        attempts += 1
        summary, reason, restored = fixer(
            run, work, "ci", where + " is red on the pushed commit. Failing log:\n" + shown
        )
        if not restored and leaf_answer(reason):
            return dropped("ci", started, reason, attempts)
        if restored or reason:
            kind = "fixer_main" if restored else "fixer_not_a_defect"
            ask = new_ask(
                run,
                "C",
                "ci",
                kind,
                "src/" if restored else "-",
                0,
                where + " red: " + ", ".join(red),
                evidence=reason or ", ".join(restored),
            )
            return outcome("ci", "ask", started, attempts=attempts, asks=[ask])
        commit_fix(run, work, "ci", summary)
        for function in (step_test, step_document, step_lint, step_push):
            if function is step_test:
                again = locked(run, step_test, work)
            else:
                again = function(run, work)
            run["steps"].append(again)
            save(run)
            if again["status"] in ("ask", "fail", "drop"):
                return nested("ci", again, started)


def try_files(run, work):
    """The changed src/ .py files the try step runs: still there at HEAD, not comments only."""
    changed, quiet = trunk_python(run, work)
    found = []
    for path in changed:
        if path not in quiet and Path(work, path).is_file():
            found.append(path)
    return found


def earlier_tries(run):
    """The cases the last earlier run of this branch saw fail, run again so the record shows the
    state after the fix, each with what it gave then (earlier, the Before of the Proof table); a
    case a person answered "not a defect because ..." stays settled (earlier_dismissed)."""
    latest = latest_try_run(run)
    if latest is None:
        return []
    settled = set()
    for given in latest.get("answers") or []:
        if given["answer"]["action"] in ("answered", "approve"):
            settled.add(given["ask"]["id"])
    kept = []
    for case in latest["try_cases"]:
        if case.get("ok") is False and case.get("finding") not in settled:
            kept.append(
                {
                    "case": case["case"],
                    "file": case["file"],
                    "code": case["code"],
                    "raises": case.get("raises"),
                    "normal": case.get("normal") is True,
                    "earlier": first_version(str(case.get("result") or "")),
                }
            )
    return kept


def earlier_dismissed(run, kept):
    """The failed cases the owner dismissed in an earlier run of this branch, as that run recorded
    them: they are not run again, and still stand on the page, marked as from an earlier run, so a
    dismissed failure never drops off it at the next push. One this run tried again is left out.
    Its finding id is dropped: ids start at TRY1 in every run, and a new TRY1 is another case."""
    latest = latest_try_run(run)
    found = []
    for item in (latest or {}).get("tried") or []:
        if item.get("ok") is True or not pr_text.one_line(item.get("dismissed")):
            continue
        again = False
        for case in kept:
            again = again or pr_text.one_line(case["case"]) == pr_text.one_line(item.get("case"))
        if not again:
            carried = dict(item, carried=True)
            carried.pop("finding", None)
            found.append(carried)
    return found


def latest_try_run(run):
    """The record of the last earlier run of this branch that tried cases; None without one."""
    latest = None
    newest = -1
    for path in runs_dir(run).glob("*.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            written = path.stat().st_mtime_ns
        except (OSError, ValueError):
            continue
        if not isinstance(entry, dict) or entry.get("id") == run["id"]:
            continue
        if entry.get("pr_branch") == run["pr_branch"] and entry.get("try_cases"):
            if written > newest:
                latest = entry
                newest = written
    return latest


def first_version(result):
    """What an earlier run's case gave, from its recorded result: the value alone where the record
    allows it, else what kind of failure it was."""
    if result.startswith("crashed: "):
        return "crash (first version)"
    if result.startswith("wrong value: "):
        return "the check failed: " + result[len("wrong value: ") :] + " (first version)"
    if result.startswith("returned ") and "; the intent wants " in result:
        return result[len("returned ") :].split("; the intent wants ")[0] + " (first version)"
    return result + " (first version)"


def try_search(run, work, files):
    prompt = brief("try.md") + "\n\nChanged src/ .py files to try:\n"
    for path in files:
        prompt += "- " + path + "\n"
    answer = call_child("try", prompt + context(span(run), work), work)
    raw = answer.get("cases")
    if not isinstance(raw, list):
        raise ShipError("the try child's answer has no cases list")
    cases = []
    for item in raw[:TRY_MOST_CASES]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("case"), str)
            or not isinstance(item.get("code"), str)
        ):
            raise ShipError("a try case lacks case or code")
        path = repo_path(work, str(item.get("file") or ""))
        wanted = item.get("raises")
        cases.append(
            {
                "case": " ".join(item["case"].split())[:200],
                "file": path if path in files else files[0],
                "code": item["code"],
                "raises": wanted if isinstance(wanted, str) and wanted else None,
                "normal": item.get("normal") is True,
            }
        )
    return cases


def try_case(work, case, temp, seconds):
    request = json.dumps(
        {"code": case["code"], "work": str(work), "code_dir": TRUNK.rstrip("/"), "temp": temp}
    )
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    for name in ("PATH", "SYSTEMROOT", "LANG"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    for name in ("TMP", "TEMP", "TMPDIR"):
        env[name] = temp
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(HOOK_DIR / "try_sandbox.py")],
            input=request,
            cwd=os.path.join(work, TRUNK.rstrip("/")),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
        )
    except subprocess.TimeoutExpired:
        return {"raised": "timeout", "message": "did not finish in " + str(round(seconds)) + " s"}
    found = lines(done.stdout)
    try:
        return json.loads(found[-1])
    except (IndexError, ValueError):
        shown = " ".join((done.stderr or done.stdout).split())[-300:]
        return {"refused": "not run, the sandbox gave no answer: " + shown}


def value_now(case, said):
    """The value a case gave, alone, for the Now column: what it printed last, or the refusal."""
    if said.get("raised"):
        return "refused (" + str(said["raised"]) + ")"
    return said.get("printed") or "(nothing printed)"


def base_copy(run, work, folder):
    """src/ of the base version unpacked into folder, private folders left out; False when
    it could not be made."""
    trunk = TRUNK.rstrip("/")
    os.makedirs(os.path.join(folder, trunk), exist_ok=True)
    try:
        listed = git(work, "ls-tree", "-d", "--name-only", run["base"], trunk, check=False)
        if listed.returncode != 0:
            return False
        if not listed.stdout.strip():
            return True
        command = ["git", "archive", "--format=tar", run["base"], trunk]
        for parts in PROTECTED_FOLDERS:
            command.append(":(exclude)" + "/".join(parts))
        done = subprocess.run(command, cwd=work, capture_output=True, timeout=600)
        if done.returncode != 0:
            return False
        with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
            tar.extractall(folder, filter="data")
    except (OSError, ShipError, subprocess.TimeoutExpired, tarfile.TarError):
        return False
    return True


def module_of(path):
    """The import name of a src/ file, as the sandbox imports it from src/: src/a/b.py is a.b."""
    name = str(path).replace("\\", "/")
    if name.startswith(TRUNK):
        name = name[len(TRUNK) :]
    if name.endswith(".py"):
        name = name[: -len(".py")]
    return name.replace("/", ".")


def lacks_name(case, raised, message, changed=(), missing=()):
    """Whether the base crashed only because a module the branch changed lacks the name the case
    uses (the case's own module or changed, another changed src/ module), or a module the branch
    adds is not there (missing); any other AttributeError or ImportError, such as one on None or a
    module the base cannot import, is a crash of the base."""
    modules = [module_of(case["file"]), *changed]
    if raised == "ModuleNotFoundError":
        for module in missing:
            for name in (module, module.split(".")[0]):
                if message == "No module named '" + name + "'":
                    return True
        return False
    for module in modules:
        if raised == "AttributeError":
            head = "module '" + module + "' has no attribute '"
            if message.startswith(head) and message.endswith("'") and len(message) > len(head) + 1:
                return True
        if raised == "ImportError":
            head = "cannot import name '"
            if not message.startswith(head) or "'" not in message[len(head) :]:
                return False
            rest = message[len(head) :].split("'", 1)[1]
            if rest == " from '" + module + "'" or rest.startswith(" from '" + module + "' ("):
                return True
    return False


def before_of(case, said, changed=(), missing=()):
    """(what the base version gave for a case, whether that went as wanted) or (None, why not
    run). A file or name the base lacks is "not possible, new", and only when the run against the
    base said so, since the case's file is the child's label; never a guess, and a base that
    crashed is never new. A failed assert gives the check's own message, said to be that, since
    the child wrote it and the value itself was never printed."""
    if said.get("refused"):
        return None, str(said["refused"])
    raised = said.get("raised")
    message = str(said.get("message") or "")
    if lacks_name(case, raised, message, changed, missing):
        return "not possible, new", True
    ok, _result, _checked = try_verdict(case, said)
    if raised == "AssertionError":
        return "the check failed" + (": " + message if message else ""), False
    if raised == "timeout":
        return "did not finish", False
    if raised and not ok:
        return "crash (" + str(raised) + ")", False
    return value_now(case, said), ok


def base_runs(run, work, kept, deadline, each, files=()):
    """Each compared case that went as wanted runs once more, in the same sandbox, against the base
    version of src/; its "before" says what came back, or "before_why" why it did not run. files
    are the changed src/ files: a name or module the branch adds to any of them is new."""
    wanted = []
    for case in kept:
        if case["ok"] and case["checked"]:
            wanted.append(case)
    if not wanted:
        return
    folder = tempfile.mkdtemp(prefix="project-ship-base-")
    temp = tempfile.mkdtemp(prefix="project-ship-try-")
    try:
        made = base_copy(run, work, folder)
        changed = []
        missing = []
        for path in files:
            changed.append(module_of(path))
            if not Path(folder, path).is_file():
                missing.append(module_of(path))
        for case in wanted:
            left = deadline - time.monotonic()
            if not made:
                case["before_why"] = "the base version of src/ could not be unpacked"
                continue
            if left < 1:
                case["before_why"] = "the time limit ran out"
                continue
            said = try_case(folder, case, temp, min(left, each))
            if cut_short(said, left, each):
                case["before_why"] = "the time limit ran out"
                continue
            lacking = list(missing)
            if not Path(folder, case["file"]).is_file():
                lacking.append(module_of(case["file"]))
            before, why = before_of(case, said, changed, lacking)
            if before is None:
                case["before_why"] = why
            else:
                case["before"] = before
                case["before_ok"] = why
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(temp, ignore_errors=True)


def cut_short(said, seconds, each):
    """A timeout of a case whose time the step's deadline cut below its own: it did not run, it
    did not fail."""
    return said.get("raised") == "timeout" and seconds < each


def run_cases(work, cases, deadline, each):
    """(cases that ran, with ok, result, checked and now; reasons of those that did not run)"""
    kept = []
    refused = []
    temp = tempfile.mkdtemp(prefix="project-ship-try-")
    try:
        for case in cases:
            left = deadline - time.monotonic()
            if left < 1:
                refused.append(case["case"] + ": not run, the time limit ran out")
                continue
            said = try_case(work, case, temp, min(left, each))
            if cut_short(said, left, each):
                refused.append(case["case"] + ": not run, the time limit ran out")
                continue
            if said.get("refused"):
                refused.append(case["case"] + ": " + str(said["refused"]))
                continue
            ok, result, checked = try_verdict(case, said)
            result = " ".join(result.split())[:300]
            now = " ".join(value_now(case, said).split())[:300]
            kept.append(dict(case, ok=ok, result=result, checked=checked, now=now))
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return kept, refused


def try_verdict(case, said):
    """(ok, the result in plain words, whether it was compared with what the intent wants) for what
    one case brought back. Only an assert the sandbox counted as run, or the wanted exception, is a
    comparison; a value that was only printed is not judged, whatever the child said."""
    raised = said.get("raised")
    printed = said.get("printed") or ""
    wanted = case.get("raises")
    shown = str(raised) + ": " + str(said.get("message") or "")
    if raised is None and not wanted:
        checked = isinstance(said.get("checked"), int) and said["checked"] > 0
        return True, printed or "(nothing printed)", checked
    ok, result = try_failure(raised, wanted, said, printed, shown)
    return ok, result, True


def try_failure(raised, wanted, said, printed, shown):
    if raised is None:
        return False, "returned " + (printed or "without an error") + "; the intent wants " + wanted
    if raised == wanted or wanted in (said.get("bases") or []):
        return True, "refused as the intent says: " + shown
    if raised == "timeout":
        return False, str(said.get("message"))
    if raised == "AssertionError":
        return False, "wrong value: " + str(said.get("message") or "(no message)")
    return False, "crashed: " + shown


def try_finding(case, number):
    claim = "The try step ran " + case["file"] + " with " + case["case"] + ": " + case["result"]
    claim += ". Reproduction (run from src/):\n```python\n" + case["code"] + "\n```"
    return {
        "id": "TRY" + str(number),
        "file": case["file"],
        "line": 0,
        "claim": claim,
        "kind": "defect",
        "bloat": False,
        "by": "try",
    }


def step_try(run, work):
    """Runs the changed src/ code with inputs no drill covers, once, in a sandbox (branches only)."""
    started = time.monotonic()
    if not run.get("pr_branch"):
        return outcome("try", "skip", started, reason="only a run of a branch tries src/ code")
    files = try_files(span(run), work)
    if not files:
        return outcome("try", "skip", started, reason="no src/ .py code changed")
    before = porcelain(work)
    cases = earlier_tries(run) + try_search(run, work, files)
    deadline = time.monotonic() + limit("PROJECT_SHIP_TRY_SECONDS", TRY_SECONDS)
    each = limit("PROJECT_SHIP_TRY_CASE_SECONDS", TRY_CASE_SECONDS)
    kept, refused = run_cases(work, cases, deadline, each)
    base_runs(run, work, kept, deadline, each, files)
    if porcelain(work) != before:
        raise ShipError("the try step changed files of the worktree: " + ", ".join(porcelain(work)))
    for reason in refused:
        print("ship: try case refused: " + reason)
    asks = []
    findings = []
    for case in kept:
        if case["ok"]:
            continue
        finding = try_finding(case, len(findings) + 1)
        case["finding"] = finding["id"]
        finding["verdict"] = verify_finding(run, work, finding, recheck=False)
        if weigh(finding):
            asks.append(finding_ask(run, finding, "try_defect"))
        else:
            finding["outcome"] = "open"
        findings.append(finding)
        run["findings"].append(finding)
    run["try_cases"] = kept
    run["tried"] = []
    for case in kept:
        item = {"case": case["case"], "result": case["result"], "ok": case["ok"]}
        item["checked"] = case["checked"]
        for name in ("finding", "normal", "now", "earlier", "before", "before_ok", "before_why"):
            if case.get(name) is not None:
                item[name] = case[name]
        run["tried"].append(item)
    run["tried"] += earlier_dismissed(run, kept)
    loose = 0
    for case in kept:
        loose += case["ok"] and not case["checked"]
    said = "ship: tried " + str(len(kept)) + " cases, " + str(len(findings)) + " failed, "
    print(said + str(loose) + " not compared with anything")
    status = "ask" if asks else "pass"
    return outcome("try", status, started, findings=findings, asks=asks, refused=refused)


def unfixed_try(ask, answer):
    """A confirmed try finding answered anything but "not a defect because ..." opens no pull
    request: ship.py cannot fix src/, so the session fixes it and ships again."""
    return ask.get("kind") == "try_defect" and answer["action"] != "answered"


def try_option_lines():
    text = "  - fix or drop: the run ends handed back, with no push or pull request; the session fixes "
    text += "src/ with a drill case for this input and ships again, which runs the case again\n"
    text += "  - not a defect because ...: the finding is dismissed with your reason, the run goes "
    text += "on and later runs of the branch do not try this case again\n"
    return text


def dismiss_try(run, ask, answer):
    """A confirmed try finding answered "not a defect because ...": its tried case says so."""
    for item in run.get("tried") or []:
        if item.get("finding") == ask["id"]:
            item["dismissed"] = " ".join(answer["text"].split())[:300]


def approve_finding(run, ask, answer):
    """The owner accepts a finding as it is: it stays open in the record and stops nothing."""
    for finding in run["findings"]:
        if finding["id"] == ask["id"]:
            finding["outcome"] = "approved"
    if ask["kind"] == "try_defect":
        dismiss_try(run, ask, answer)


def say_no_pull_request(run, ask):
    why = ask["id"] + " (" + str(ask["file"]) + ") is confirmed and not fixed"
    run.setdefault("no_pr", []).append(why)
    place = "nothing pushed: " if run.get("push_only") else "no pull request: "
    print("ship: " + place + why + "; fix it with a drill case and ship again")


FUNCTIONS = {
    "intent": step_intent,
    "rebase": step_rebase,
    "review": step_review,
    "verify": step_verify,
    "test": step_test,
    "try": step_try,
    "document": step_document,
    "lint": step_lint,
    "push": step_push,
    "ci": step_ci,
    "boundaries": step_boundaries,
    "text": step_text,
    PULL_REQUEST: step_pull_request,
}


def drive(run, first):
    work = run["worktree"]
    branch = run.get("pr_branch")
    push_only = run.get("push_only")
    steps = PR_STEPS if branch and not push_only else STEPS
    done, ci_red = ("pr_open", "pr_ci_red") if branch else ("landed", "landed_ci_red")
    if push_only:
        done, ci_red = "pushed", "pushed_ci_red"
    if first == "done":
        return finish(run, ci_red)
    if first == "intent" and notes_only(run, work):
        run["short_path"] = SHORT_PATH
        print("ship: " + SHORT_PATH)
        first = "rebase"
    heavy = HEAVY
    if run.get("short_path"):
        steps = NOTE_STEPS
        heavy = NOTE_HEAVY
    position = steps.index(first)
    while position < len(steps):
        name = steps[position]
        run["current"] = name
        save(run)
        covered = run.get("covered") and name in COVERED
        if name in heavy and not covered:
            take_lock(run)
        else:
            drop_lock()
        if covered:
            why = "the pushes of the branch did it"
            result = outcome(name, "skip", time.monotonic(), reason=why)
        else:
            result = FUNCTIONS[name](run, work)
        run["steps"].append(result)
        run["last_step"] = name
        save(run)
        if result["status"] == "ask":
            run["asks"] = result["asks"]
            following = steps[position + 1] if name != "ci" else "done"
            run["next_step"] = result.get("resume_at") or following
            return finish(run, "asking")
        if result["status"] == "fail":
            return finish(run, ci_red if pushed_head(run) else "dropped")
        if result["status"] == "drop":
            if pushed_head(run):
                return finish(run, ci_red)
            print("ship: the fixer answered not a defect: " + str(result.get("not_a_defect")))
            return finish(run, "dropped", logged=False)
        if result.get("empty"):
            return finish(run, "empty")
        position += 1
    if push_only:
        say_fix_commits(run)
    return finish(run, done)


def branch_for_pull_request(caller):
    name = git(caller, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    branch = name.removeprefix("refs/heads/")
    if not branch or branch == "main":
        raise ShipError("--pr needs a branch of its own, not main or a detached HEAD")
    return branch


def start(intent, pull_request=False):
    caller = out(os.getcwd(), "rev-parse", "--show-toplevel")
    named = git(caller, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    branch = own_branch(named.removeprefix("refs/heads/"))
    if pull_request:
        branch = branch_for_pull_request(caller)
    if branch:
        wrong = second_review.settings(main_checkout(caller)).get("reason")
        if wrong:
            raise ShipError(wrong + ". Nothing was started; correct the file and ship again")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run = {
        "id": stamp + "-" + uuid.uuid4().hex[:6],
        "branch": branch,
        "status": "running",
        "started": now(),
        "caller": caller,
        "pid": os.getpid(),
        "state": str(state_dir(caller)),
        "head": out(caller, "rev-parse", "HEAD"),
        "worktree": None,
        "base": None,
        "reviewed": None,
        "landed": None,
        "intent_arg": intent,
        "intent": "",
        "findings": [],
        "selected": [],
        "steps": [],
        "asks": [],
        "answers": [],
        "last_step": "start",
        "current": "start",
        "ci_watched": False,
    }
    if branch:
        run.update({"pr_branch": branch, "pr_head": None, "pr_url": None})
        run["push_only"] = not pull_request
    save(run)
    return run


def prepare(run):
    holder = tempfile.mkdtemp(prefix="project-ship-")
    work = os.path.join(holder, "tree")
    git(run["caller"], "worktree", "add", "--detach", work, run["head"])
    run["worktree"] = work
    save(run)
    run["base"] = fetch(work)
    if out(work, "rev-list", "--count", run["base"] + "..HEAD") == "0":
        print("nothing to push: HEAD holds no commit that origin/main lacks")
        return False
    count_rounds(run, work)
    save(run)
    return True


def parse_answers(texts):
    parsed = {}
    for text in texts:
        match = ANSWER.match(text)
        if not match:
            raise ShipError(
                "an answer reads '<id>: fix|drop|approve|not a defect because ...': " + text
            )
        said = match.group(2)
        lowered = said.lower()
        if lowered == "fix":
            action = "fix"
        elif lowered == "drop":
            action = "drop"
        elif lowered == "approve":
            action = "approve"
        elif lowered.startswith("not a defect because") and len(said) > len("not a defect because"):
            action = "answered"
        else:
            raise ShipError("unknown answer for " + match.group(1) + ": " + said)
        parsed[match.group(1)] = {"action": action, "text": said}
    return parsed


def refuse_approval(run, texts):
    """approve is an answer only where the ask file offers it: after the last fix round."""
    parsed = parse_answers(texts)
    for ask in run.get("asks") or []:
        answer = parsed.get(ask["id"])
        if answer and answer["action"] == "approve" and not ask.get("approve"):
            raise ShipError(
                ask["id"] + " cannot be approved: only the owner approves, and only a confirmed "
                "finding after " + str(FIX_ROUNDS) + " fix rounds of the push range"
            )


def resume(run, texts):
    work = run["worktree"]
    parsed = parse_answers(texts)
    remaining = []
    hand_back = False
    fixed = False
    for ask in run["asks"]:
        answer = parsed.get(ask["id"])
        if answer is None:
            remaining.append(ask)
            continue
        run["answers"].append({"ask": ask, "answer": answer, "at": now()})
        if ask["step"] == "rebase":
            hand_back = True
        elif answer["action"] == "approve":
            approve_finding(run, ask, answer)
        elif unfixed_try(ask, answer):
            hand_back = True
            say_no_pull_request(run, ask)
        elif ask.get("kind") == "try_defect":
            dismiss_try(run, ask, answer)
        elif answer["action"] != "fix":
            continue
        elif leaf_ask(ask):
            finding = None
            for candidate in run["findings"]:
                if candidate["id"] == ask["id"]:
                    finding = candidate
            if finding is None:
                raise ShipError("no finding " + ask["id"] + " in the run record")
            run["status"] = "running"
            save(run)
            take_lock(run)
            result = fix_loop(run, work, finding)
            if result == "fail":
                return finish(run, "dropped")
            if result == "drop":
                return finish(run, "dropped", logged=False)
            elif result == "fixed":
                fixed = True
            else:
                remaining.append(result)
        else:
            hand_back = True
    if hand_back:
        return finish(run, "handed_back")
    if remaining:
        run["asks"] = remaining
        return finish(run, "asking")
    run["asks"] = []
    run["main_moves"] = 0
    run["retest_open"] = False
    if fixed:
        run["reviewed"] = out(work, "rev-parse", "HEAD")
    run["status"] = "running"
    save(run)
    return drive(run, run["next_step"])


def resume_push(run):
    work = run.get("worktree")
    refusal = None
    unready = run.get("current") != "text" and not run.get("reviewed")
    if not work or not Path(work).is_dir() or unready:
        refusal = "cannot restart at the " + str(run.get("current")) + ": its tree is gone"
    elif run.get("retest_open"):
        refusal = "failed in the retest after a rebase, so its range is not tested"
    if refusal:
        print("ship: run " + run["id"] + " " + refusal, file=sys.stderr)
        return 1
    run["pid"] = os.getpid()
    run["status"] = "running"
    run["error"] = None
    run["main_moves"] = 0
    save(run)
    return drive(run, run["current"])


def status_lines(folder):
    found = []
    for path in sorted((Path(folder) / "ship_runs").glob("*.json")):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        state = run.get("status")
        commit = str(pushed_head(run) or run.get("head") or "")[:12]
        watched = "CI watched" if run.get("ci_watched") else "CI not watched"
        if state == "running" and run.get("waiting") and pid_alive(run.get("pid")):
            found.append(
                "ship run "
                + run["id"]
                + " "
                + str(run["waiting"])
                + ", before "
                + str(run.get("current"))
                + ", commit "
                + commit
            )
        elif state == "running":
            found.append(
                "ship run "
                + run["id"]
                + " stopped after "
                + str(run.get("last_step"))
                + ", "
                + watched
                + ", commit "
                + commit
            )
        elif state == "asking":
            found.append(
                "ship run "
                + run["id"]
                + " asks the user after "
                + str(run.get("last_step"))
                + ", see "
                + str(path.with_suffix(".ask.md"))
                + ", commit "
                + commit
            )
        elif state == "failed":
            found.append(
                "ship run "
                + run["id"]
                + " failed in "
                + str(run.get("current"))
                + ": "
                + str(run.get("error"))[:160]
                + ", worktree "
                + str(run.get("worktree"))
            )
    return found


def load_stubs():
    for key, name in (("claude", "PROJECT_SHIP_STUB"), ("gh", "PROJECT_SHIP_GH_STUB")):
        path = os.environ.get(name)
        STUBS[key] = json.loads(Path(path).read_text(encoding="utf-8")) if path else None


def main(argv=None):
    parser = argparse.ArgumentParser(description="the push pipeline")
    parser.add_argument("--intent")
    parser.add_argument("--intent-file")
    parser.add_argument("--pr", action="store_true")
    parser.add_argument("--revert-check", metavar="BASE")
    parser.add_argument("--resume")
    parser.add_argument("--answer", action="append", default=[])
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)
    if args.status:
        folder = state_dir(out(os.getcwd(), "rev-parse", "--show-toplevel"))
        for swept in sweep(folder):
            print("ship: removed the tree of run " + swept)
        for line in status_lines(folder):
            print(line)
        return 0
    if args.revert_check:
        return revert_check(args.revert_check)
    load_stubs()
    run = None
    try:
        if args.resume:
            try:
                parse_answers(args.answer)
            except ShipError as error:
                print("ship: " + str(error) + "; the run still asks", file=sys.stderr)
                return 2
            folder = state_dir(out(os.getcwd(), "rev-parse", "--show-toplevel")) / "ship_runs"
            record = json.loads((folder / (args.resume + ".json")).read_text(encoding="utf-8"))
            failed_at = record.get("current") in ("text", "push", PULL_REQUEST)
            failed_push = record.get("status") == "failed" and failed_at
            if failed_push and args.answer:
                print(
                    "ship: run "
                    + args.resume
                    + " failed at the "
                    + record["current"]
                    + "; resume it without an answer",
                    file=sys.stderr,
                )
                return 1
            if record.get("status") != "asking" and not failed_push:
                state = str(record.get("status"))
                print("ship: run " + args.resume + " is " + state + ", not asking", file=sys.stderr)
                return 1
            try:
                refuse_approval(record, args.answer)
            except ShipError as error:
                print("ship: " + str(error) + "; the run still asks", file=sys.stderr)
                return 2
            run = record
            if failed_push:
                return resume_push(run)
            run["pid"] = os.getpid()
            return resume(run, args.answer)
        intent = args.intent
        if args.intent_file:
            intent = Path(args.intent_file).read_text(encoding="utf-8")
        run = start(intent, args.pr)
        if not prepare(run):
            return finish(run, "empty")
        return drive(run, "intent")
    except Exception as error:
        message = (
            type(error).__name__ + ": " + str(error)
            if not isinstance(error, ShipError)
            else str(error)
        )
        print("ship failed: " + message, file=sys.stderr)
        if run is None or not run.get("state"):
            return 1
        run["error"] = message
        return finish(run, "failed")
    finally:
        drop_lock()


if __name__ == "__main__":
    sys.exit(main())
