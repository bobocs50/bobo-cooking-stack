#!/usr/bin/env python3
"""fb_land.py - prove a fetched task on the newest base, and land it there. Runs on the laptop, calls no boat.

  python fb_land.py check --task S --proof "<command>" [--proof ..] [--link <folder> ..] [--timeout <seconds>]
  python fb_land.py land  --task S --proof "<command>" --words "<the owner's yes>" [the same options]

check merges fb/<slug> into the present base in a temporary worktree outside the project and runs the proof
there. Passed: exit 0, the task is checked. A conflict or a failed proof: exit 3, the base stays as it is.
land does the same again from the base as it is now, then fast-forwards the base in the main checkout to the
very commit the proof ran on. It never pushes: "push" in its output is the command for the owner.

The proof is a program with arguments, run without a shell: no pipe, &&, ;, redirect, variable or wildcard.
Give --proof several times instead; they run in order. --timeout (default 900) counts for each of them.
A program with a slash in its name (tools/check.sh) is the file in the merged copy. The code comes from a
boat, so variables that look like a login are taken out of its environment. It still runs as the owner.

--link node_modules: the temporary worktree has only committed files. This links an ignored folder of the main
checkout into it. Only the link is removed afterwards. What the proof writes there, it writes in the owner's folder.

"look_at" names changed files that can run something by themselves, and links: read them before the owner says yes.
Exit codes: fb_common.py. 3 also covers: conflict, failed proof, main checkout not ready, base moved meanwhile.
"""

import argparse
import contextlib
import hashlib
import json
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fb_common  # noqa: E402
import fb_task  # noqa: E402
from fb_common import BAD_INPUT, BAD_STATE, REFUSED, FirstboatError, git  # noqa: E402

WINDOWS = os.name == "nt"
TAIL_LINES, TAIL_CHARS = 40, 8000
LOCK_STALE = 330.0   # longer than the 300 s one git call may take
# the owner's git settings must not change what a merge here means, ask for a key, or start a cleanup of the repository
PLAIN = ("-c", "commit.gpgSign=false", "-c", "rerere.enabled=false", "-c", "submodule.recurse=false", "-c", "gc.auto=0",
         "-c", "maintenance.auto=false")
MERGE = PLAIN + ("merge", "--no-squash", "--no-verify-signatures", "--no-stat")
LOGIN_NAME = re.compile(r"(?i)TOKEN|SECRET|PASSW|API_?KEY|CREDENTIAL|PRIVATE_?KEY|ACCESS_?KEY|SSH_AUTH_SOCK|ASKPASS|^GIT_")
RUNS_BY_ITSELF = re.compile(
    r"(^|/)(\.claude/(settings[^/]*\.json|hooks/.*)|\.mcp\.json|\.vscode/(tasks|settings|launch)\.json|\.githooks/.*|\.husky/.*"
    r"|\.github/(workflows|actions)/.*|\.devcontainer/.*|\.devcontainer\.json|\.envrc|\.npmrc|\.pre-commit-config\.yaml|\.gitmodules)$")
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer", "BISECT_LOG")


def refuse(message, **extra):
    raise FirstboatError(REFUSED, message, **extra)


# ---------------------------------------------------------------- the proof command

def shell_operator(line, windows=WINDOWS):
    """The first character outside quotes that only a shell would act on, or None."""
    quote, skip = None, False
    for char in line:
        if skip:
            skip = False
        elif char == "\\" and not windows and quote != "'":
            skip = True
        elif quote:
            quote = None if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char in "|&;<>`\r\n":
            return char
    return None


def split_proof(line, windows=WINDOWS):
    """The words of a command line. On Windows a backslash is part of a path, elsewhere it escapes."""
    if not line.strip():
        raise FirstboatError(BAD_INPUT, "--proof is empty: nothing would be proven")
    found = shell_operator(line.strip(), windows)
    if found:
        raise FirstboatError(BAD_INPUT, "the proof runs without a shell, so %r has no meaning: give --proof once per command, "
                             "or put the steps into a script of the project: %s" % (found, line))
    lexer = shlex.shlex(line, posix=True, punctuation_chars=False)
    lexer.whitespace_split, lexer.commenters = True, ""
    if windows:
        lexer.escape = ""
    try:
        words = list(lexer)
    except ValueError as error:
        raise FirstboatError(BAD_INPUT, "the proof cannot be split into words (%s): %s" % (error, line))
    if not words or not words[0]:
        raise FirstboatError(BAD_INPUT, "the proof names no program: %s" % line)
    return words


def resolve(words, folder):
    """words with the program as a full path; a name with a slash is a file of the merged copy."""
    name = words[0]
    if "/" in name or "\\" in name:
        program = shutil.which(os.path.join(folder, name))
    else:
        program = shutil.which(name) or (sys.executable if name in ("python", "python3") else None)
    if not program:
        raise FirstboatError(BAD_INPUT, "the proof's program was not found: %s" % name)
    if program.lower().endswith((".cmd", ".bat")) and any(re.search(r"[&|<>^%!\"\r\n]", word) for word in words[1:]):
        raise FirstboatError(BAD_INPUT, "%s is a batch file: cmd.exe would act on one of & | < > ^ %% ! \" in its arguments" % program)
    return [program] + words[1:]


def proof_env():
    """The environment without anything that looks like a login, by name or by value."""
    env = {name: value for name, value in os.environ.items()
           if not LOGIN_NAME.search(name) and fb_common.scrub(value) == value}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def descendants(pid):
    """Every process below pid, also one that has its own session (a browser started by a test)."""
    try:
        rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=20).stdout.decode("ascii", "replace").splitlines()
    except (OSError, subprocess.SubprocessError):
        return []
    children = {}
    for row in rows:
        child, parent = (int(word) for word in row.split())
        children.setdefault(parent, []).append(child)
    found, queue = [], [pid]
    while queue:
        below = children.get(queue.pop(), [])
        found += below
        queue += below
    return found


def kill_tree(process):
    if WINDOWS:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    else:
        below = descendants(process.pid)
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
        for pid in below:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
    with contextlib.suppress(OSError):
        process.kill()
    with contextlib.suppress(subprocess.SubprocessError):
        process.wait(timeout=30)


def tail(path):
    """The last lines of an output file, scrubbed before anything is cut off."""
    with open(path, "rb") as handle:
        handle.seek(max(0, os.path.getsize(path) - 1000000))
        text = handle.read().decode("utf-8", "replace")
    text = fb_common.scrub(re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text))
    return "\n".join(text.splitlines()[-TAIL_LINES:])[-TAIL_CHARS:]


def run_proof(line, folder, output, timeout):
    """Run one command in folder. Returns {"command", "exit", "seconds"}; exit is None after a timeout."""
    words = resolve(split_proof(line), folder)
    started = time.monotonic()
    with open(output, "wb") as out:   # a file, not a pipe: a program left behind cannot keep us waiting
        try:
            process = subprocess.Popen(words, cwd=folder, env=proof_env(), stdin=subprocess.DEVNULL, stdout=out,
                                       stderr=subprocess.STDOUT, start_new_session=not WINDOWS)
        except (OSError, ValueError) as error:
            raise FirstboatError(BAD_INPUT, "the proof could not be started: %s" % error)
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(process)
            code = None
        except BaseException:
            kill_tree(process)
            raise
    if not WINDOWS:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)   # what the proof left running in the background
    return {"command": line, "exit": code, "seconds": round(time.monotonic() - started, 1)}


# ---------------------------------------------------------------- linked folders

def is_link(path):
    """A symlink, or a junction on Windows."""
    try:
        os.readlink(path)
        return True
    except (OSError, ValueError):
        return False


def check_link(project, name):
    """The relative path of a folder that may be linked, with / between its parts."""
    parts = name.replace("\\", "/").rstrip("/").split("/")
    if os.path.isabs(name) or ":" in name or any(part.lower() in ("", ".", "..", ".git") for part in parts):
        raise FirstboatError(BAD_INPUT, "--link takes a folder inside the project, relative to it: %s" % name)
    if not os.path.isdir(os.path.join(project, *parts)):
        raise FirstboatError(BAD_INPUT, "--link: no such folder in the main checkout: %s" % name)
    if git(project, "check-ignore", "-q", "--", "/".join(parts), check=False).returncode != 0:
        raise FirstboatError(BAD_INPUT, "--link: %s is not ignored by git, so the branch has its own version of it" % name)
    return "/".join(parts)


def check_installs(proofs, links):
    """An install would empty or rewrite the linked folder, which is the owner's."""
    for line in proofs if links else ():
        words = split_proof(line)
        name = os.path.splitext(os.path.basename(words[0].replace("\\", "/")))[0].lower()
        if name in ("npm", "pnpm", "yarn", "bun") and (len(words) == 1 and name == "yarn" or any(
                word in ("ci", "i", "install", "add", "update", "remove", "uninstall", "prune", "clean-install") for word in words[1:2])):
            raise FirstboatError(BAD_INPUT, "%r changes installed packages, and --link would let it do that in the owner's folder: "
                                 "leave out one of the two" % line)


def make_link(project, tree, name):
    source, target = os.path.join(project, *name.split("/")), os.path.join(tree, *name.split("/"))
    parent = os.path.dirname(target)
    # the branch may hold a link where a folder was: never create anything outside the worktree
    if os.path.normcase(os.path.realpath(parent)) != os.path.normcase(parent) or os.path.lexists(target):
        refuse("--link %s: the branch has something of its own at that place" % name)
    os.makedirs(parent, exist_ok=True)
    if WINDOWS:
        done = subprocess.run(["cmd", "/c", "mklink", "/J", target, source], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        if done.returncode != 0:
            refuse("--link %s: mklink failed: %s" % (name, done.stdout.decode("utf-8", "replace").strip()))
    else:
        os.symlink(source, target, target_is_directory=True)


# ---------------------------------------------------------------- the temporary worktree

def make_deletable(_function, path, _error):
    """For rmtree: lift a write protection, never through a link (its target is not ours). The next round deletes."""
    with contextlib.suppress(OSError):
        if not is_link(path) and (WINDOWS or os.path.isdir(path)):
            os.chmod(path, stat.S_IRWXU)
        if not WINDOWS:
            os.chmod(os.path.dirname(path), stat.S_IRWXU)


def remove_folder(path, seconds=10.0):
    """Delete path; a file that another program still holds is tried again for a while. True when it is gone."""
    handler = {"onexc" if sys.version_info >= (3, 12) else "onerror": make_deletable}
    deadline, pause = time.monotonic() + seconds, 0.02
    while os.path.lexists(path):
        shutil.rmtree(path, **handler)
        if os.path.lexists(path):
            if time.monotonic() >= deadline:
                return False
            time.sleep(pause)
            pause = min(pause * 2, 1.0)
    return True


def forget_worktree(project, tree):
    """Take this one worktree out of git's list. Not `git worktree prune`: that would also drop the owner's."""
    common = git(project, "rev-parse", "--git-common-dir")
    folder = os.path.join(project, common, "worktrees")
    wanted = os.path.normcase(os.path.realpath(os.path.join(tree, ".git")))
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        with contextlib.suppress(OSError, UnicodeDecodeError):
            listed = fb_common.read_text(os.path.join(folder, name, "gitdir")).strip()
            if os.path.normcase(os.path.realpath(listed)) == wanted:
                remove_folder(os.path.join(folder, name))
    with contextlib.suppress(OSError):
        os.rmdir(folder)   # only when empty, as git does


def clean_up(project, holder, tree, links):
    for name in links:
        path = os.path.join(tree, *name.split("/"))
        with contextlib.suppress(OSError):
            if is_link(path):
                fb_common.retry_permission(lambda: os.rmdir(path) if WINDOWS else os.unlink(path), 10.0)
    linked = any(is_link(os.path.join(tree, *name.split("/"))) for name in links)
    if linked or not remove_folder(holder):
        sys.stderr.write("a program still holds files in %s; delete that folder later\n" % holder)
    forget_worktree(project, tree)


@contextlib.contextmanager
def worktree(project, commit, links):
    """A linked worktree at commit in the system's temp folder; removed whatever happens. Yields (tree, output file)."""
    holder = os.path.realpath(tempfile.mkdtemp(prefix="fb-land-"))
    tree = os.path.join(holder, "tree")
    try:
        done = git(project, *PLAIN, "worktree", "add", "--detach", tree, commit, check=False)
        if done.returncode != 0:
            refuse("git could not make the temporary worktree: %s" % last_lines(done.stderr))
        yield tree, os.path.join(holder, "output.txt")
    finally:
        clean_up(project, holder, tree, links)


# ---------------------------------------------------------------- git questions

def last_lines(text):
    return fb_common.scrub(text.strip()[-1000:])


def tip_of(project, branch):
    done = git(project, "rev-parse", "--verify", "--quiet", "refs/heads/%s^{commit}" % branch, check=False)
    if done.returncode != 0:
        refuse("the project has no branch %s" % branch)
    return done.stdout.strip()


def is_ancestor(project, old, new):
    return git(project, "merge-base", "--is-ancestor", old, new, check=False).returncode == 0


def check_main(project, base):
    """Refuse unless the main checkout is on the base, without changed tracked files or a half-done operation."""
    head = git(project, "symbolic-ref", "--quiet", "HEAD", check=False).stdout.strip()
    if head != "refs/heads/" + base:
        refuse("the main checkout is on %s, not on %s; nothing was changed" % (head.replace("refs/heads/", "") or "no branch", base))
    folder = git(project, "rev-parse", "--absolute-git-dir")
    busy = [name for name in IN_PROGRESS if os.path.exists(os.path.join(folder, name))]
    if busy:
        refuse("the main checkout is in the middle of a git operation (%s); nothing was changed" % ", ".join(busy))
    changed = git(project, "--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=no", check=False)
    if changed.returncode != 0:
        refuse("git status failed in the main checkout: %s" % last_lines(changed.stderr))
    if changed.stdout:
        files = [row[3:] if row[2:3] == " " else row for row in changed.stdout.split("\0") if row]
        refuse("the main checkout has changed files; nothing was changed", files=files[:20])


def merge(job, tree, base_tip):
    """Merge the task's tip in the worktree that is at base_tip. Returns (merged commit, how)."""
    project, base, tip, message = job["project"], job["base"], job["tip"], job["message"]
    if is_ancestor(project, tip, base_tip):
        return base_tip, "already on the base"   # an earlier land moved the base and was cut off before the state was written
    if is_ancestor(project, base_tip, tip):
        how, done = "fast-forward", git(tree, *MERGE, "--ff-only", tip, check=False)
    else:
        for key in ("user.name", "user.email"):
            if not git(project, "config", "--get", key, check=False).stdout.strip():
                refuse("git has no %s, and a merge commit needs one: the owner sets it with git config --global %s \"...\"" % (key, key))
        how = "merge commit"
        done = git(tree, *MERGE, "--no-ff", "--no-edit", "--no-gpg-sign", "--no-signoff", "--no-log", "-m", message, tip, check=False)
    if done.returncode != 0:
        files = git(tree, "diff", "--name-only", "--diff-filter=U", "-z", check=False).stdout.split("\0")
        files = [name for name in files if name]
        if files:
            refuse("the branch conflicts with the newest %s; nothing was changed" % base, conflicts=files,
                   hint="fb_crew.py base --task %s sends the new base to the boat; the crewmate merges it there" % job["task"])
        refuse("git could not merge the branch: %s" % last_lines(done.stderr or done.stdout))
    return git(tree, "rev-parse", "HEAD"), how


def scripts_in(project, commit, path):
    """The scripts of a package.json; None when there is none; the text itself when it cannot be read."""
    done = git(project, "show", "%s:%s" % (commit, path), check=False)
    if done.returncode != 0:
        return None
    try:
        return json.loads(done.stdout).get("scripts") or None
    except (ValueError, AttributeError):
        return done.stdout


def look_at(project, old, new):
    """The changed files the first mate reads before the owner says yes."""
    fields = git(project, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--no-ext-diff", "--ignore-submodules=none",
                 old, new, check=False)
    if fields.returncode != 0:
        refuse("git could not list what the branch changes: %s" % last_lines(fields.stderr))
    fields, found = fields.stdout.split("\0"), []
    for info, path in zip(fields[0::2], fields[1::2]):
        _, mode, _, blob, status = info.split()
        name = path.lower()
        if mode == "120000":
            found.append({"path": path, "why": "symlink to %s" % git(project, "cat-file", "blob", blob, check=False).stdout})
        elif mode == "160000":
            found.append({"path": path, "why": "submodule"})
        elif RUNS_BY_ITSELF.search(name):
            found.append({"path": path, "why": "can run something by itself" + (" (deleted)" if status == "D" else "")})
        elif os.path.basename(name) == "package.json" and scripts_in(project, old, path) != scripts_in(project, new, path):
            found.append({"path": path, "why": "its scripts changed"})
    return found


def push_command(project, base):
    """The command the owner runs, or None without a remote."""
    remotes = git(project, "remote").split()
    if not remotes:
        return None
    wanted = git(project, "config", "--get", "branch.%s.remote" % base, check=False).stdout.strip()
    remote = next((name for name in (wanted, "origin") if name in remotes), remotes[0])
    return "git -C %s push %s %s" % (shlex.quote(project), shlex.quote(remote), shlex.quote(base))


# ---------------------------------------------------------------- the two commands

def read_task(state, slug):
    """What a check or land works on: {"task", "project", "base", "tip", "message"}; refuses a task that is not ready."""
    task = fb_common.find_task(state, fb_common.check_slug(slug))
    if task["kind"] != "ship":
        refuse("%s is a scout: it has a report and nothing to land" % slug)
    if task["state"] not in ("reported", "checked"):
        refuse("%s is %s; only a reported or checked task can be proven and landed" % (slug, task["state"]))
    row = state["projects"].get(task["project"])
    if not row:
        refuse("the project %s is not allowed (any more), so its folder is not known" % task["project"])
    branch = "fb/" + slug
    work = next((boat["work"] for boat in reversed(state["boats"]) if (boat.get("work") or {}).get("branch") == branch
                 and boat.get("project") in (None, task["project"])), None)
    if not work:
        refuse("no boat row says which base %s was cut from" % branch)
    tip = tip_of(row["path"], branch)
    if tip != task.get("commit"):
        refuse("%s changed since it was fetched (it is at %s, fetched was %s); fetch it again" % (branch, tip, task.get("commit")))
    if tip == work.get("base_commit"):
        refuse("%s has no commit of its own: there is nothing to land" % branch)
    first = next((line.strip() for line in str(task.get("ask") or "").splitlines() if line.strip()), slug)
    return {"task": slug, "project": row["path"], "base": work["base"], "tip": tip, "message": "Merge %s: %s" % (branch, fb_common.scrub(first))}


def prove(job, proofs, links, timeout):
    """Merge and run the proofs in a temporary worktree. Returns the record of what passed."""
    project, base_tip = job["project"], tip_of(job["project"], job["base"])
    with worktree(project, base_tip, links) as (tree, output):
        commit, how = merge(job, tree, base_tip)
        record = {"base": job["base"], "base_commit": base_tip, "commit": commit, "merge": how, "proof": [],
                  "look_at": look_at(project, base_tip, commit)}
        for name in links:
            make_link(project, tree, name)
        for line in proofs:
            result = run_proof(line, tree, output, timeout)
            record["proof"].append(result)
            if result["exit"] != 0:
                why = "ran longer than %g s and was stopped" % timeout if result["exit"] is None else "ended with exit code %d" % result["exit"]
                refuse("the proof %s: %s; the base was not changed" % (why, line), output=tail(output), **record)
            if git(tree, "rev-parse", "HEAD", check=False).stdout.strip() != commit:
                refuse("the proof moved the worktree to another commit, so it did not prove the merged one: %s" % line, **record)
    return record


def proof_note(record):
    return "proof %s on %s" % ("; ".join("`%s` exit %d" % (row["command"], row["exit"]) for row in record["proof"]), record["commit"])


def write_state(slug, tip, to, note):
    """Move the task, unless somebody changed it while the proof ran. Returns the state."""
    with fb_common.change() as state:
        task = fb_common.find_task(state, slug)
        if task["state"] not in ("reported", "checked") or task.get("commit") != tip:
            refuse("the task %s changed while the proof ran (it is %s)" % (slug, task["state"]))
        if task["state"] == to:
            fb_common.add_history(task, "checked again: " + note)
        else:
            if to == "landed" and task["state"] == "reported":
                fb_task.set_state(state, task, "checked", "proven by land")
            fb_task.set_state(state, task, to, note)
    return state


def check(slug, proofs, links, timeout):
    job = read_task(fb_common.load(), slug)
    links = [check_link(job["project"], name) for name in links]
    record = prove(job, proofs, links, timeout)
    write_state(slug, job["tip"], "checked", proof_note(record))
    return dict({"task": slug, "state": "checked"}, **record)


def land_lock(project):
    """One lock per project folder, whatever name it was allowed under."""
    digest = hashlib.sha256(os.path.normcase(os.path.realpath(project)).encode("utf-8")).hexdigest()[:16]
    return fb_common.locked(os.path.join(fb_common.home(), "land-" + digest), stale=LOCK_STALE)


def move_base(job, record):
    """Fast-forward the main checkout to the proven commit; git itself refuses to overwrite an untracked file."""
    project, base = job["project"], job["base"]
    if tip_of(project, base) != record["base_commit"]:
        refuse("%s moved while the proof ran; nothing was changed, run land again" % base)
    check_main(project, base)
    done = git(project, *MERGE, "--ff-only", "--no-overwrite-ignore", record["commit"], check=False)
    if done.returncode != 0:
        refuse("git did not move %s: %s" % (base, last_lines(done.stderr or done.stdout)))
    if tip_of(project, base) != record["commit"]:
        raise FirstboatError(BAD_STATE, "%s is not at the proven commit %s after the merge; look at the project" % (base, record["commit"]))


def land(slug, proofs, links, timeout, words):
    if not words.strip():
        raise FirstboatError(BAD_INPUT, "--words is empty: landing needs the owner's yes, in the owner's words")
    job = read_task(fb_common.load(), slug)
    links = [check_link(job["project"], name) for name in links]
    check_main(job["project"], job["base"])   # before a long proof; looked at again before the base moves
    record = prove(job, proofs, links, timeout)
    with land_lock(job["project"]):
        if read_task(fb_common.load(), slug)["tip"] != job["tip"]:
            refuse("the task %s was fetched again while the proof ran; run land again" % slug)
        move_base(job, record)
        try:
            state = write_state(slug, job["tip"], "landed", "%s; the owner: %s" % (proof_note(record), words))
        except FirstboatError as error:
            raise FirstboatError(error.code, "%s is at %s now, but the task could not be set to landed: %s; run land again"
                                 % (job["base"], record["commit"], error))
    project = fb_common.find_task(state, slug)["project"]
    waiting = [task["slug"] for task in state["tasks"] if task["kind"] == "ship" and task["project"] == project
               and task["state"] in ("reported", "checked")]
    return dict({"task": slug, "state": "landed"}, push=push_command(job["project"], job["base"]), next=waiting, **record)


# ---------------------------------------------------------------- command line

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise FirstboatError(BAD_INPUT, message)


def stopped(_number, _frame):
    raise KeyboardInterrupt


def main(argv=None):
    parser = Parser(description="Prove a fetched task on the newest base, and land it.", epilog="More: the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "land"):
        part = sub.add_parser(name)
        part.add_argument("--task", required=True)
        part.add_argument("--proof", action="append", required=True, help="a command without shell operators; may be repeated")
        part.add_argument("--link", action="append", default=[], help="an ignored folder of the main checkout, such as node_modules")
        part.add_argument("--timeout", type=float, default=900, help="seconds for each proof (default 900)")
        if name == "land":
            part.add_argument("--words", required=True, help="the owner's yes, in the owner's words")
    args = parser.parse_args(argv)
    if not 0 < args.timeout < 1000000:
        raise FirstboatError(BAD_INPUT, "--timeout is a number of seconds above 0")
    for line in args.proof:
        split_proof(line)
    check_installs(args.proof, args.link)
    signal.signal(signal.SIGTERM, stopped)   # so that the temporary worktree is removed then too
    try:
        if args.command == "check":
            record = check(args.task, args.proof, args.link, args.timeout)
        else:
            record = land(args.task, args.proof, args.link, args.timeout, args.words)
    except KeyboardInterrupt:
        refuse("stopped before the end; run %s again" % args.command)
    fb_common.emit(dict({"ok": True}, **record))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
