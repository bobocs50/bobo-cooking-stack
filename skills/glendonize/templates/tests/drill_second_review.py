"""Drill for .claude/hooks/second_review.py, the choice of who reviews a src/ change of a pull
request. The setting: no file means claude, each of claude, codex, copilot and off is taken, an
unknown value is refused with a sentence that names the four, and so is any other key, such as a
login. The two programs run against stubs put first on PATH, tests/fake_copilot.py and
tests/fake_codex.py: findings come back in the shape ship.py's review step gives them; the session
starts in a new empty folder outside the repo; no flag opens more than reading; the prompt holds
the whole text of the changed code file; a changed file under a private folder stops before the
program starts while a folder's name in code passes; each failure (missing, not signed in, credits
used up, model not allowed, no answer in time, no JSON, wrong shape, a dead process) ends with one
plain reason within the time limit, and no process of the stub is left. The pull request gets a
co-author line only when the program really reviewed and its address is set. When ship.py calls it
is in drill_ship_second.py. No model is called; the stubs read no file.

    python tests/drill_second_review.py
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / ".claude" / "hooks"))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import second_review
from _drill import expect

# No check may depend on how fast the machine is. A case that ends by itself gets PATIENCE; only the
# two about the time limit run with a short one, and again with the next when the fake had not yet
# come as far as the note named here. SLACK stays below the 120 s the fake sleeps, so a limit that
# does not work is still seen.
PATIENCE = 90.0
SHORT_LIMITS = (2.0, 8.0, 32.0)
REACHED = {"hang": "prompt", "noread": "session_cwd"}
SLACK = 60.0
CLEANUP = 30.0
SETUP = {"reviewer": "copilot", "model": "gpt-6.2-sol"}
CODEX = {"reviewer": "codex", "model": None}
PRIVATE = "/".join(second_review.PROTECTED_FOLDERS[0])
BRIEF = (REPO_ROOT / ".claude" / "hooks" / "ship_briefs" / "review.md").read_text(encoding="utf-8")
PROMPT = BRIEF + "\n\nIntent:\nkeep a null price\n\nRange diff:\n```diff\n+    return None\n```\n"
FOLDERS = 'CACHE = "' + PRIVATE + '/cache"\n'
CODE = "def price(cell):\n    if not cell:\n        return None\n    return cell\n"


def git(folder, *args):
    command = ["git", "-c", "user.name=drill", "-c", "user.email=drill@example.invalid"]
    subprocess.run(command + list(args), cwd=folder, check=True, capture_output=True)


def make_work(top):
    work = Path(top) / "work"
    (work / "src").mkdir(parents=True)
    (work / "src" / "prices.py").write_text(CODE, encoding="utf-8")
    (work / "src" / "folders.py").write_text(FOLDERS, encoding="utf-8")
    git(work, "init", "-q")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "invented shop")
    return work


def make_shim(top):
    """A folder with a `copilot` and a `codex` that are the stubs in tests/."""
    folder = Path(top) / "bin"
    folder.mkdir()
    for name in ("copilot", "codex"):
        fake = str(REPO_ROOT / "tests" / ("fake_" + name + ".py"))
        if os.name == "nt":
            shim = folder / (name + ".cmd")
            shim.write_text('@"' + sys.executable + '" "' + fake + '" %*\r\n', encoding="utf-8")
        else:
            shim = folder / name
            shim.write_text('#!/bin/sh\nexec "' + sys.executable + '" "' + fake + '" "$@"\n')
            shim.chmod(0o755)
    return folder


def alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        done = subprocess.run(["tasklist", "/FI", "PID eq " + str(pid)], capture_output=True)
        return re.search(rb"\b" + str(pid).encode("ascii") + rb"\b", done.stdout or b"") is not None
    try:
        state = Path("/proc/" + str(pid) + "/stat").read_text().split(")")[-1].split()[0]
        return state != "Z"
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def gone(pids):
    """SIGKILL lands a moment after it is sent, later on a busy machine."""
    until = time.monotonic() + CLEANUP
    while time.monotonic() < until:
        left = False
        for pid in pids:
            left = left or alive(pid)
        if not left:
            return True
        time.sleep(0.05)
    return False


def run_once(top, shim, work, mode, changed, prompt, path, limit, setup):
    log = Path(top) / (mode + ".json")
    if log.exists():
        log.unlink()
    for name in ("FAKE_COPILOT_", "FAKE_CODEX_"):
        os.environ[name + "MODE"] = mode
        os.environ[name + "LOG"] = str(log)
    old_path = os.environ["PATH"]
    os.environ["PATH"] = path if path is not None else str(shim) + os.pathsep + old_path
    started = time.monotonic()
    try:
        result = second_review.review(prompt, list(changed), str(work), dict(setup), timeout=limit)
    finally:
        os.environ["PATH"] = old_path
    took = time.monotonic() - started
    try:
        seen = json.loads(log.read_text(encoding="utf-8")) if log.exists() else None
    except ValueError:
        seen = None
    return result, seen, took


def run_case(
    top, shim, work, mode, changed=("src/prices.py",), prompt=PROMPT, path=None, setup=None
):
    """(the answer, what the fake saw, whether it ended in time)."""
    limits = list(SHORT_LIMITS) if mode in REACHED else [PATIENCE]
    while True:
        limit = limits.pop(0)
        result, seen, took = run_once(
            top, shim, work, mode, changed, prompt, path, limit, setup or SETUP
        )
        if not limits or REACHED[mode] in (seen or {}):
            return result, seen, took < limit + SLACK


def drill_findings(top, shim, work):
    print(
        "1. Copilot's findings come back in the shape of ship.py's review step, with what it used"
    )
    result, seen, _in_time = run_case(top, shim, work, "ok")
    ok = expect("reviewed", result["reviewed"] is True)
    unsaid = {"severity": "error", "severity_why": "none was stated, so it counts as error"}
    unsaid["in_fix"] = False
    want = [
        {
            **unsaid,
            "id": "R1",
            "file": "src/prices.py",
            "line": 3,
            "claim": "a plausible value where a null belonged",
            "kind": "defect",
            "bloat": False,
        },
        {
            **unsaid,
            "id": "R2",
            "file": "src/prices.py",
            "line": 1,
            "claim": "is this needed?",
            "kind": "question",
            "bloat": False,
        },
    ]
    ok &= expect(
        "findings numbered R1.., each with the severity of one nobody stated",
        result.get("findings") == want,
    )
    ok &= expect(
        "count and model for the pull request",
        result["count"] == 2 and result["model"] == "gpt-6.2-sol",
    )
    ok &= expect(
        "the tokens the CLI reported",
        result["tokens"] == 1234,
    )
    argv = (seen or {}).get("argv", [])
    ok &= expect(
        "started with --acp and the model", "--acp" in argv and "--model=gpt-6.2-sol" in argv
    )
    ok &= expect("never --allow-all or --yolo", "--allow-all" not in argv and "--yolo" not in argv)
    ok &= expect(
        "shell and write are denied", "--deny-tool=shell" in argv and "--deny-tool=write" in argv
    )
    cwd = (seen or {}).get("cwd", "")
    ok &= expect("starts in an empty folder", (seen or {}).get("cwd_files") == [])
    for flag in (
        "--excluded-tools=store_memory",
        "--excluded-tools=vote_memory",
        "--deny-tool=url",
        "--deny-tool=memory",
    ):
        ok &= expect("started with " + flag, flag in argv)
    temp = (seen or {}).get("temp") or [None]
    own = str(temp[0] or "")
    ok &= expect(
        "TEMP, TMP and TMPDIR name one folder of its own",
        temp[0] is not None and temp == [temp[0]] * 3 and temp[0] != cwd,
    )
    ok &= expect("  which is empty", (seen or {}).get("temp_files") == [])
    system_temp = os.path.realpath(tempfile.gettempdir())
    ok &= expect(
        "  and is not the system temp folder",
        own != "" and os.path.realpath(own) != system_temp,
    )
    ok &= expect("  and is removed afterwards", own != "" and not os.path.exists(own))
    ok &= expect("the folder is outside the repo", not cwd.startswith(str(REPO_ROOT)))
    ok &= expect("the session is opened in that folder", (seen or {}).get("session_cwd") == cwd)
    ok &= expect("the empty folder is removed afterwards", cwd != "" and not os.path.exists(cwd))
    ok &= expect("  and nothing is reported left over", result.get("leftover") is None)
    kept_rmtree = second_review.shutil.rmtree
    kept_seconds = second_review.REMOVE_SECONDS
    second_review.shutil.rmtree = lambda *args, **kwargs: None
    second_review.REMOVE_SECONDS = 0.3
    said = io.StringIO()
    try:
        with contextlib.redirect_stderr(said):
            stuck, _seen, _in_time = run_case(top, shim, work, "ok")
    finally:
        second_review.shutil.rmtree = kept_rmtree
        second_review.REMOVE_SECONDS = kept_seconds
    left = stuck.get("leftover")
    ok &= expect("a folder that stays is reported, not ignored", bool(left) and os.path.isdir(left))
    ok &= expect("  on stderr too", "could not remove " + str(left) in said.getvalue())
    if left:
        kept_rmtree(left, ignore_errors=True)
    prompt = (seen or {}).get("prompt", "")
    ok &= expect("the prompt holds the whole changed code file", CODE in prompt)
    ok &= expect(
        "the prompt carries the intent and the diff",
        "keep a null price" in prompt and "+    return None" in prompt,
    )
    return ok


def drill_refusals(top, shim, work):
    print("2. every permission request is refused, reading too, and the review still ends")
    result, seen, _in_time = run_case(top, shim, work, "permission")
    answer = (seen or {}).get("permission_answer", {}).get("result", {})
    ok = expect(
        "the permission answer picks the reject option",
        answer == {"outcome": {"outcome": "selected", "optionId": "no"}},
    )
    read = (seen or {}).get("read_answer", {})
    ok &= expect(
        "a file read request gets an error, no text", "error" in read and "result" not in read
    )
    ok &= expect(
        "the findings still come back", result["reviewed"] is True and result["count"] == 2
    )
    no_reject = second_review.refusal({"options": [{"optionId": "yes", "kind": "allow_once"}]})
    ok &= expect(
        "without a reject option the request is cancelled",
        no_reject == {"outcome": {"outcome": "cancelled"}},
    )
    return ok


def drill_codex(top, shim, work):
    print("3. Codex: the same shape, read-only, not interactive, and its failures are reasons")
    result, seen, _in_time = run_case(top, shim, work, "ok", setup=CODEX)
    ok = expect(
        "reviewed by codex: " + str(result.get("reason")),
        result["reviewed"] is True and result["by"] == "codex",
    )
    same, _seen, _in_time = run_case(top, shim, work, "ok")
    ok &= expect("the findings have Copilot's shape", result.get("findings") == same["findings"])
    ok &= expect("its tokens, input and output", result["tokens"] == 1234)
    argv = (seen or {}).get("argv", [])
    ok &= expect("`codex exec`, the prompt on stdin", argv[:1] == ["exec"] and argv[-1:] == ["-"])
    pairs = list(zip(argv, argv[1:], strict=False))
    ok &= expect("the sandbox is read-only", ("--sandbox", "read-only") in pairs)
    for setting in (
        "approval_policy=never",
        "web_search=disabled",
        "features.shell_tool=false",
        "features.apps=false",
    ):
        ok &= expect("started with " + setting, ("-c", setting) in pairs)
    for flag in ("--ephemeral", "--ignore-user-config", "--ignore-rules", "--json"):
        ok &= expect("started with " + flag, flag in argv)
    opened = [word for word in argv if "danger" in word or "bypass" in word or "write" in word]
    ok &= expect("nothing opens more than reading", opened == [])
    ok &= expect("no model is named: Codex takes its own", "--model" not in argv)
    ok &= expect("the prompt holds the whole changed code file", CODE in (seen or {}).get("prompt"))
    ok &= expect("it starts in an empty folder", (seen or {}).get("cwd_files") == [])
    cwd = (seen or {}).get("cwd", "")
    ok &= expect("  which is removed afterwards", cwd != "" and not os.path.exists(cwd))
    named = dict(CODEX, model="some-model")
    _result, seen, _in_time = run_case(top, shim, work, "ok", setup=named)
    argv = (seen or {}).get("argv", [])
    ok &= expect(
        "a named model is passed on", ("--model", "some-model") in zip(argv, argv[1:], strict=False)
    )
    kept = os.environ.pop("CODEX_API_KEY", None)
    try:
        for mode, words in (
            ("auth", "Codex is not signed in"),
            ("credits", "You have hit your usage limit"),
            ("hang", "no answer within the time limit"),
            ("noread", "no answer within the time limit"),
            ("badjson", "no valid JSON"),
            ("badshape", "lacked file, claim or kind"),
            ("die", "exit code 3"),
        ):
            big = PROMPT + "x" * (1024 * 1024 if mode == "noread" else 0)
            result, seen, in_time = run_case(top, shim, work, mode, setup=CODEX, prompt=big)
            reason = str(result.get("reason"))
            ok &= expect(
                mode + ": not reviewed, reason: " + reason,
                result["reviewed"] is False and words in reason and result["count"] == 0,
            )
            ok &= expect(mode + ": ended within the limit", in_time)
            pids = [(seen or {}).get("pid"), (seen or {}).get("grandchild")]
            ok &= expect(mode + ": the stub and its child are gone", all(pids) and gone(pids))
            if result["leftover"]:
                second_review.remove_folder(result["leftover"])
        os.environ["CODEX_API_KEY"] = "invented"
        result, _seen, _in_time = run_case(top, shim, work, "auth", setup=CODEX)
        ok &= expect(
            "with an API key in the environment a failure is not called signed out",
            "not signed in" not in result["reason"],
        )
    finally:
        os.environ.pop("CODEX_API_KEY", None)
        if kept is not None:
            os.environ["CODEX_API_KEY"] = kept
    retried = [
        b'{"type":"error","message":"reconnecting"}',
        b'{"type":"item.completed","item":{"type":"agent_message","text":"x"}}',
        b'{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":2}}',
    ]
    ok &= expect(
        "an error Codex got over is no failure", second_review.codex_events(retried) == ("x", 3, "")
    )
    return ok


def drill_private(top, shim, work):
    print("4. a private folder never reaches either program")
    ok = True
    for setup in (SETUP, CODEX):
        for path in (PRIVATE + "/x/a.json", PRIVATE.upper() + "/b.json"):
            result, seen, _in_time = run_case(
                top, shim, work, "ok", changed=("src/prices.py", path), setup=setup
            )
            ok &= expect(
                setup["reviewer"] + ": a change to " + path + " stops before it starts",
                result["reviewed"] is False and seen is None,
            )
            ok &= expect("  and says why", path in str(result.get("reason")))
        result, seen, _in_time = run_case(
            top, shim, work, "ok", changed=("src/folders.py",), setup=setup
        )
        ok &= expect("a change whose code names the folder is reviewed", result["reviewed"] is True)
        ok &= expect("  and its text arrives whole", FOLDERS in (seen or {}).get("prompt", ""))
    return ok


def drill_failures(top, shim, work):
    print(
        "5. Copilot: each failure ends with one plain reason within the limit, and no process is left"
    )
    ok = True
    cases = (
        ("auth", "not signed in"),
        ("credits", "credits are used up"),
        ("model", "does not offer the model gpt-6.2-sol"),
        ("hang", "no answer within the time limit"),
        ("badjson", "no valid JSON"),
        ("badshape", "lacked file, claim or kind"),
        ("die", "process ended"),
    )
    for mode, words in cases:
        result, seen, in_time = run_case(top, shim, work, mode)
        reason = str(result.get("reason"))
        ok &= expect(
            mode + ": not reviewed, reason: " + reason,
            result["reviewed"] is False and words in reason,
        )
        ok &= expect(mode + ": ended within the limit", in_time)
        ok &= expect(mode + ": no findings counted", result["count"] == 0)
        pids = [(seen or {}).get("pid"), (seen or {}).get("grandchild")]
        ok &= expect(mode + ": the fake ran", pids[0] is not None and pids[1] is not None)
        ok &= expect(mode + ": the fake and its child are gone", gone(pids))
        if result["leftover"]:
            second_review.remove_folder(result["leftover"])
    for said in (
        "prompt token count of 9 exceeds the limit",
        "maximum prompt length exceeded",
        "This model's maximum context length is 9 tokens",
        "The prompt is too long for the model gpt-6.2-sol",
        "Rate limit reached, try again in 20 s",
        "Could not parse the author field",
    ):
        reason = second_review.error_reason("session/prompt", {"message": said}, "gpt-6.2-sol")
        ok &= expect(
            "no cause is guessed: " + reason,
            reason == "Copilot answered session/prompt with an error (" + said + ")",
        )
    big = PROMPT + "x" * (1024 * 1024) + "\n"
    box = []
    writer = threading.Thread(
        target=lambda: box.append(run_case(top, shim, work, "noread", prompt=big)), daemon=True
    )
    writer.start()
    writer.join(sum(SHORT_LIMITS) + SLACK)
    if not box:
        expect("a 1 MB prompt to a fake that never reads ends: it blocked past the limit", False)
        return False
    result, seen, in_time = box[0]
    reason = str(result.get("reason"))
    ok &= expect(
        "a 1 MB prompt to a fake that never reads: " + reason,
        result["reviewed"] is False and "time limit" in reason,
    )
    ok &= expect("  ended within the limit", in_time)
    pids = [(seen or {}).get("pid"), (seen or {}).get("grandchild")]
    ok &= expect("  and the fake and its child are gone", pids[0] is not None and gone(pids))
    empty = Path(top) / "empty"
    empty.mkdir(exist_ok=True)
    for setup in (SETUP, CODEX):
        result, seen, _in_time = run_case(top, shim, work, "ok", path=str(empty), setup=setup)
        ok &= expect(
            "not on PATH: " + str(result.get("reason")),
            result["reason"] == "the " + setup["reviewer"] + " CLI is not on PATH" and seen is None,
        )
    return ok


def drill_setup(top):
    print("6. the one setting, .claude/ship.local.json")
    root = Path(top) / "checkout"
    (root / ".claude").mkdir(parents=True)
    chosen = {"reviewer": "claude", "model": None}
    ok = expect("without the file: claude", second_review.settings(root) == chosen)
    settings_file = root / ".claude" / "ship.local.json"

    def read(value):
        settings_file.write_text(json.dumps(value), encoding="utf-8")
        return second_review.settings(root)

    for name in ("claude", "codex", "copilot", "off"):
        ok &= expect(name + " is taken", read({"reviewer": name}).get("reviewer") == name)
    ok &= expect("a file without a reviewer: claude", read({}) == chosen)
    ok &= expect("the model is kept", read(SETUP) == SETUP)
    for value, words in (
        ({"reviewer": "gemini"}, '"gemini"; it can be claude, codex, copilot, off'),
        ({"reviewer": ["codex"]}, "it can be claude, codex, copilot, off"),
        ({"reviewer": "codex", "token": "x"}, 'holds "token"'),
        ({"reviewer": "claude", "model": "m"}, "goes with codex or copilot only"),
        ({"reviewer": "codex", "model": "--danger"}, "names no valid model"),
        (["codex"], "is not a JSON object"),
    ):
        reason = str(read(value).get("reason"))
        ok &= expect("refused: " + reason, words in reason)
    settings_file.write_text("{codex", encoding="utf-8")
    reason = str(second_review.settings(root).get("reason"))
    ok &= expect("refused: " + reason, "not readable JSON" in reason)
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", ".claude/ship.local.json"], cwd=REPO_ROOT
    ).returncode
    ok &= expect("git ignores .claude/ship.local.json", ignored == 0)
    return ok


def drill_pr_lines():
    print("7. the pull request credits a program only when it really reviewed")
    reviewed = {"by": "copilot", "reviewed": True, "model": "m-1", "count": 3, "tokens": 9}
    lines = second_review.pr_lines(reviewed, confirmed=2, fixed=1)
    want = "reviewed by GitHub Copilot: 3 findings, 2 confirmed by a fresh Claude, 1 fixed"
    ok = expect("proof row as the cells (check, result)", lines["proof"][1] == want)
    said = lines["agent_context"]
    ok &= expect("the model and the tokens", "(m-1), 9 tokens used" in said)
    ok &= expect("no co-author line while the address is empty", lines["coauthor"] is None)
    kept = dict(second_review.COAUTHORS)
    second_review.COAUTHORS["codex"] = "codex@example.invalid"
    failed = {"by": "codex", "reviewed": False, "reason": "Codex is not signed in"}
    try:
        credit = second_review.pr_lines(dict(reviewed, by="codex"))["coauthor"]
        failed = second_review.pr_lines(failed)
    finally:
        second_review.COAUTHORS.update(kept)
    ok &= expect("with one", credit == "Co-Authored-By: Codex <codex@example.invalid>")
    want = "reviewed by Claude, because Codex is not signed in"
    ok &= expect(
        "not reviewed: no co-author, and both places say why",
        failed["coauthor"] is None
        and failed["proof"][1] == want
        and want in failed["agent_context"],
    )
    off = second_review.pr_lines({"by": "off", "reviewed": False, "reason": "it is off"})
    ok &= expect("switched off: no row of Proof", off["proof"] is None)
    return ok


def main():
    with tempfile.TemporaryDirectory() as top:
        work = make_work(top)
        shim = make_shim(top)
        second_review.REMOVE_SECONDS = CLEANUP
        ok = drill_findings(top, shim, work)
        ok &= drill_refusals(top, shim, work)
        ok &= drill_codex(top, shim, work)
        ok &= drill_private(top, shim, work)
        ok &= drill_failures(top, shim, work)
        ok &= drill_setup(top)
        ok &= drill_pr_lines()
    print("ALL PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
