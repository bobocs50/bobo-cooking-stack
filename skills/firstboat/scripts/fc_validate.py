#!/usr/bin/env python3
"""fc_validate.py - run the repo's checks on a task's committed work, in a clean copy.

Standard library only; Windows, macOS, Linux. Described in ../validate.md.

  python fc_validate.py --repo <root> --slug <slug> [--timeout <seconds>] [--keep]

The first mate runs it on a ship task before landing. It reads
<root>/.firstclaude/config.md and the task's row in <root>/.firstclaude/crew.md,
and prints one JSON line: what ran, each exit code, and a verdict.

What it checks first, without running anything ("dirty_check" in the JSON line
says "clean", or "skipped: ..." with the reason when the row names no worktree or
its folder is gone, so uncommitted work could not be looked for):
  - the task's worktree has no changed or untracked file (else the branch tip is
    not what the crewmate has in front of it): verdict "dirty". Python byte code
    is left out of this: an untracked *.pyc file, or an untracked __pycache__
    folder that holds nothing but *.pyc files, such as running the proof in the
    worktree leaves behind, does not make it dirty and is named under "ignored".
    A __pycache__ folder with any other file in it is dirty, and that file is
    named. Nothing else untracked is let through, also not a new folder that so
    far holds only byte code, and never a tracked file. Untracked files are asked
    for with --untracked-files=normal, so the repo's status.showUntrackedFiles
    setting cannot hide them.
  - the branch has at least one commit that is not on the base: else "no commits"

Then it writes the files of the branch tip (git read-tree into a temp index, then
checkout-index: every committed file, also one the branch's own .gitattributes
marks export-ignore; no .git folder, nothing untracked or ignored) into a new
temp folder and runs every
`validate` row of config.md there, in file order, stopping at the first one that
does not exit 0. The crewmate's worktree and the main checkout are never the
working folder of a command, and the temp folder is removed afterwards
(--keep leaves it and prints its path).

The commands. Each `validate` row of the Config table is one command line:

  | validate | python -m pytest -q |
  | validate | "C:/Program Files/nodejs/npm.cmd" run lint |

A line is split into arguments with shlex in POSIX mode (quotes group words, a
backslash escapes, so write Windows paths with forward slashes or in single
quotes) and started directly, without a shell. So nothing in it is interpreted:
no pipe, redirect, &&, ;, variable or wildcard. A line that holds one of those
as its own word is refused ("needs a shell") instead of being run with a meaning
it does not have. The lines come from config.md in the main checkout, which only
the first mate and the user write; a branch cannot change what is run, only what
the commands look at.

A program named by a relative path (tools/check.bat) is the branch's file in the
clean copy, never one in the folder the script was started from; a bare name
(python) is looked up on PATH.

A batch file is the exception Windows makes: a program ending in .bat or .cmd,
also one found through PATHEXT (npm is npm.cmd), is started through cmd.exe,
which acts on & | < > ^ % ! " ( ) , ; = and spaces in its words. Such a program
runs only when every argument holds nothing but letters, digits, a backslash
and . _ - / : @ + ~, and its path the same plus spaces, with brackets only in a path that has a
space (Python quotes it then). Anything else is "error", "needs a shell", and the
program is not started.

`ship-command` (one row) names the repo's own push pipeline. This script never
runs it, because it pushes; it prints it under "ship_command" so the first mate
sees that landing goes through it (../validate.md).

Verdicts and exit codes:
  0  "passed"          every validate command exited 0
  1  "failed"          a command exited non-zero or ran past --timeout
  2  bad input: bad slug, no such folder, a scout row, not a git repository
  3  "dirty", "no commits" or "refused" (the harness): refused before anything ran
  4  config.md or crew.md is missing or unreadable, or has no row for the slug
  5  "nothing to run"  config.md has no validate row; this is never "passed"
  6  "error"           a command could not be started: not found, needs a shell,
                       or a line that cannot be split

With the glendonize harness (fb_harness.py, read in git at the base) the project's own proof for the change between the base
and the tip runs first (its targeted drills, else its full free gate), then the validate rows; a row or proof that names a
paid script, or a paid list that cannot be read, is "refused" (exit 3) before anything runs, and the marker that lets a paid run
through is taken out of the environment of every command. "harness" says why, "look_at" names a changed harness file.

It never pushes, merges, commits or deletes anything outside its own temp folder.
"""

import argparse
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_harness  # noqa: E402
import fc_land  # noqa: E402  (the shared readers of config.md and crew.md, and the git helpers)

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3
EXIT_NO_STATE = 4
EXIT_NOTHING = 5
EXIT_ERROR = 6

DEFAULT_TIMEOUT_S = 900
TAIL_LINES = 20
TAIL_CHARS = 2000
# A word that only a shell would act on. Run without a shell it would reach the
# program as a plain argument and the line would mean something else.
SHELL_WORDS = ("|", "||", "&", "&&", ";", ">", ">>", "<", "<<", "2>", "2>&1", "&>")
BATCH_EXTENSIONS = (".bat", ".cmd")
PLAIN_WORD = re.compile(r"[A-Za-z0-9._/\\:@+~-]+\Z")
PLAIN_PATH = re.compile(r"[A-Za-z0-9._/\\:@+~ ()-]+\Z")


# ---------------------------------------------------------------- config


def read_commands(repo):
    """(validate command lines in file order, ship command or "")."""
    path = os.path.join(repo, ".firstclaude", "config.md")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as error:
        raise fc_land.LandError(EXIT_NO_STATE, "cannot read .firstclaude/config.md: %s" % error)
    lines = []
    ship = ""
    for raw in text.splitlines():
        # The value is everything after the key's cell, so a | inside a command is
        # kept and then refused as shell syntax, not cut off as a table cell.
        stripped = raw.strip()
        if not stripped.startswith("|") or stripped.count("|") < 3:
            continue
        key, _, rest = stripped[1:].partition("|")
        key = key.strip().strip("`").strip().lower()
        value = rest.strip()
        if value.endswith("|"):
            value = value[:-1].strip()
        if len(value) > 1 and value.startswith("`") and value.endswith("`"):
            value = value[1:-1].strip()
        if value.lower() in fc_land.NO_VALUE:
            continue
        if key == "validate":
            lines.append(value)
        elif key == "ship-command" and not ship:
            ship = value
    return lines, ship


def split_command(line):
    """(argv, None) or (None, why the line cannot be run without a shell)."""
    try:
        argv = shlex.split(line, posix=True)
    except ValueError as error:
        return None, "cannot be split: %s" % error
    if not argv:
        return None, "empty command"
    for word in argv:
        if word in SHELL_WORDS:
            return None, "needs a shell: %r is not run as shell syntax here" % word
    return argv, None


def cmd_problem(program, argv):
    """Why a batch file with these words would mean something else through cmd.exe, or None."""
    if os.path.splitext(program)[1].lower() not in BATCH_EXTENSIONS:
        return None
    if not PLAIN_PATH.match(program) or (("(" in program or ")" in program) and " " not in program):
        return "needs a shell: %s is a batch file, which cmd.exe runs, and its path holds a character cmd.exe acts on" % program
    for word in argv[1:]:
        if not PLAIN_WORD.match(word):
            return "needs a shell: %s is a batch file, which cmd.exe runs, and cmd.exe would act on the word %r" % (program, word)
    return None


# ---------------------------------------------------------------- clean copy


def is_byte_code(path):
    """Is this untracked path named like Python byte code: a __pycache__ folder or a *.pyc file?"""
    path = path.strip().strip('"').replace("\\", "/")
    parts = [part for part in path.split("/") if part]
    if not parts:
        return False
    if path.endswith("/"):
        return parts[-1] == "__pycache__"
    return parts[-1].endswith(".pyc")


def not_byte_code_in(worktree, folder):
    """The files in an untracked __pycache__ folder that are not *.pyc; the folder itself when it cannot be read."""
    name = folder.strip().strip('"').replace("\\", "/")
    path = os.path.join(worktree, name)
    if not os.path.isdir(path):
        return [folder]
    found = []
    for root, _dirs, names in os.walk(path):
        for item in names:
            if not item.endswith(".pyc"):
                found.append(os.path.relpath(os.path.join(root, item), worktree).replace("\\", "/"))
    return sorted(found)


def worktree_changes(worktree):
    """(files that make the worktree dirty, untracked byte code left out), or (None, None) when git failed."""
    code, out, _ = fc_land.git(worktree, "status", "--porcelain", "--untracked-files=normal")
    if code != 0:
        return None, None
    files = []
    ignored = []
    for line in out.splitlines():
        if len(line) <= 3:
            continue
        path = line[3:]
        if line[:2] != "??" or not is_byte_code(path):
            files.append(path)
            continue
        others = not_byte_code_in(worktree, path) if path.rstrip('"').endswith("/") else []
        if others:
            files.extend(others)
        else:
            ignored.append(path)
    return files, ignored


def clean_copy(repo, tip, target):
    """Write every committed file of tip into target through a temp index. Raises LandError when git fails."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    # git archive would obey export-ignore in the branch's own .gitattributes and leave
    # committed files out; read-tree and checkout-index write every file of the commit
    env = dict(os.environ, GIT_INDEX_FILE=os.path.abspath(target.rstrip("/\\") + ".index"))
    prefix = os.path.abspath(target).replace("\\", "/").rstrip("/") + "/"
    for args in (["read-tree", tip], ["checkout-index", "--all", "--force", "--prefix=" + prefix]):
        try:
            out = subprocess.run(["git", "-C", repo] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                 timeout=fc_land.GIT_TIMEOUT_S, creationflags=flags, env=env)
        except (OSError, subprocess.SubprocessError) as error:
            raise fc_land.LandError(EXIT_ERROR, "git %s did not run: %s" % (args[0], error))
        if out.returncode != 0:
            raise fc_land.LandError(EXIT_ERROR, "git %s failed: %s" % (args[0], fc_land.last_line(out.stderr.decode("utf-8", "replace"))))


def remove_tree(path):
    def retry(function, name, _info):
        try:
            os.chmod(name, stat.S_IWRITE | stat.S_IREAD)
            function(name)
        except OSError:
            pass

    shutil.rmtree(path, onerror=retry)


# ---------------------------------------------------------------- running


def kill_tree(process):
    """End the command and whatever it started."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        process.kill()
    except OSError:
        pass


def tail(text):
    lines = text.splitlines()[-TAIL_LINES:]
    return "\n".join(lines)[-TAIL_CHARS:]


def run_command(argv, cwd, timeout, env=None):
    """One result record for one command."""
    record = {"argv": argv, "exit": None, "timed_out": False, "seconds": 0.0, "output_tail": ""}
    name = argv[0]
    if not os.path.isabs(name) and ("/" in name or "\\" in name):
        # a relative path names a file of the branch: look for it in the copy, never in the caller's folder
        name = os.path.join(cwd, name)
    program = shutil.which(name)
    if program is None:
        record["error"] = "not found: %s" % argv[0]
        return record
    problem = cmd_problem(program, argv)
    if problem:
        record["error"] = problem
        return record
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    started = time.time()
    try:
        process = subprocess.Popen([program] + argv[1:], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   creationflags=flags, start_new_session=os.name != "nt")
    except (OSError, ValueError) as error:
        record["error"] = "could not start: %s" % error
        return record
    try:
        out, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(process)
        try:
            out, _ = process.communicate(timeout=30)
        except (subprocess.SubprocessError, OSError):
            out = b""
        record["timed_out"] = True
    record["seconds"] = round(time.time() - started, 1)
    record["exit"] = None if record["timed_out"] else process.returncode
    record["output_tail"] = tail((out or b"").decode("utf-8", "replace"))
    return record


# ---------------------------------------------------------------- validate


def validate(repo, slug, timeout=DEFAULT_TIMEOUT_S, keep=False):
    """(record, exit code). Raises fc_land.LandError for bad input or missing state."""
    fc_land.check_repo(repo)
    task = fc_land.load_task(repo, slug)
    lines, ship = read_commands(repo)
    base = task["config"]["base"]
    branch = task["branch"]
    record = {"command": "validate", "slug": slug, "branch": branch, "base": base, "state": task["state"],
              "verdict": None, "ship_command": ship, "commands": []}

    tip = fc_land.rev(repo, "refs/heads/" + branch)
    if tip is None:
        raise fc_land.LandError(EXIT_NO_STATE, "the local branch %s does not exist" % branch)
    record["tip"] = tip

    worktree = task["worktree"]
    if worktree is None:
        record["dirty_check"] = "skipped: the row names no worktree, so no uncommitted work could be looked for"
    elif not os.path.isdir(worktree):
        record["dirty_check"] = "skipped: the worktree %s does not exist, so no uncommitted work could be looked for" % worktree
    else:
        files, ignored = worktree_changes(worktree)
        if files is None:
            raise fc_land.LandError(EXIT_NO_STATE, "git status failed in the worktree %s" % worktree)
        if ignored:
            record["ignored"] = ignored[:20]
        head = fc_land.rev(worktree, "HEAD")
        if files:
            record["verdict"] = "dirty"
            record["why"] = "%d changed or untracked file(s) in the worktree: the branch tip is not what the crewmate has" % len(files)
            record["files"] = files[:20]
            return record, EXIT_REFUSED
        if head != tip:
            record["verdict"] = "dirty"
            record["why"] = "the worktree is at %s, the branch %s at %s" % ((head or "?")[:12], branch, tip[:12])
            return record, EXIT_REFUSED
        record["dirty_check"] = "clean"

    base_ref = None
    if fc_land.rev(repo, "refs/heads/" + base) is not None:
        base_ref = base
    else:
        remote = fc_land.pick_remote(repo)
        if remote and fc_land.rev(repo, "refs/remotes/%s/%s" % (remote, base)) is not None:
            base_ref = "%s/%s" % (remote, base)
    if base_ref is None:
        raise fc_land.LandError(EXIT_NO_STATE, "the base branch %s does not exist in this repository" % base)
    count = fc_land.git_out(repo, "rev-list", "--count", "%s..%s" % (base_ref, tip))
    record["commits"] = int(count) if count and count.isdigit() else 0
    if record["commits"] == 0:
        record["verdict"] = "no commits"
        record["why"] = "%s has no commit that is not on %s" % (branch, base_ref)
        return record, EXIT_REFUSED

    env, harness = None, None
    try:   # the glendonize harness (fb_harness.py): the proof is worked out from the change, before the validate rows
        harness = fb_harness.proofs_for_task(repo, fc_land.rev(repo, base_ref), tip, [])
        if harness:
            fb_harness.refuse_paid(lines, harness["paid"], harness["markers"])
    except fb_harness.FirstboatError as error:
        record["verdict"] = "refused"
        record["why"] = str(error)
        return record, EXIT_REFUSED
    if harness:
        record["harness"] = harness["why"]
        record["look_at"] = harness["look_at"]
        lines = [line for line in harness["proofs"] if line not in lines] + lines
        drop = {name.upper() for name in harness["markers"]}
        env = {name: value for name, value in os.environ.items() if name.upper() not in drop and not name.upper().endswith("_PAID_OK")}
    if not lines:
        record["verdict"] = "nothing to run"
        record["why"] = "config.md has no validate row; nothing was checked"
        return record, EXIT_NOTHING

    commands = []
    for line in lines:
        argv, problem = split_command(line)
        if harness and argv and argv[0] == "python3":
            argv[0] = sys.executable   # the harness names python3; the laptop's own Python runs it
        if argv is None:
            record["verdict"] = "error"
            record["why"] = "%r %s" % (line, problem)
            return record, EXIT_ERROR
        commands.append(argv)

    folder = tempfile.mkdtemp(prefix="fc-validate-")
    copy = os.path.join(folder, "copy")
    os.makedirs(copy)
    code = EXIT_PASSED
    try:
        clean_copy(repo, tip, copy)
        for index, argv in enumerate(commands):
            result = run_command(argv, copy, timeout, env)
            record["commands"].append(result)
            if "error" in result:
                record["verdict"] = "error"
                record["why"] = result["error"]
                code = EXIT_ERROR
            elif result["timed_out"]:
                record["verdict"] = "failed"
                record["why"] = "command %d ran past %s seconds and was stopped" % (index + 1, timeout)
                code = EXIT_FAILED
            elif result["exit"] != 0:
                record["verdict"] = "failed"
                record["why"] = "command %d exited %d" % (index + 1, result["exit"])
                code = EXIT_FAILED
            if code != EXIT_PASSED:
                record["not_run"] = len(commands) - index - 1
                break
        if code == EXIT_PASSED:
            record["verdict"] = "passed"
            record["why"] = "%d command(s) exited 0 on %s" % (len(commands), tip[:12])
    finally:
        if keep:
            record["kept"] = copy
        else:
            remove_tree(folder)
    return record, code


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: run the repo's validate commands on a task's branch tip, in a clean copy.",
                                     epilog="Verdicts, exit codes and how a command line is split: see the top of this file.")
    parser.add_argument("--repo", required=True, help="the repo root: the main checkout that holds .firstclaude/")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="seconds one command may run (default %d)" % DEFAULT_TIMEOUT_S)
    parser.add_argument("--keep", action="store_true", help="leave the clean copy in place and print its path")
    args = parser.parse_args(argv)
    try:
        if args.timeout <= 0:
            raise fc_land.LandError(EXIT_BAD_INPUT, "--timeout must be more than 0")
        record, code = validate(os.path.abspath(args.repo), args.slug, timeout=args.timeout, keep=args.keep)
    except fc_land.LandError as error:
        fc_land.emit({"command": "validate", "error": error.message})
        return error.code
    fc_land.emit(record)
    return code


if __name__ == "__main__":
    sys.exit(main())
