#!/usr/bin/env python3
"""fb_land.py - prove a fetched task and land it. The proof runs on the task's own boat by default; --on laptop runs it here.

  python fb_land.py check --task S --proof "<command>" [--proof ..] [--on boat|laptop] [--timeout <seconds>] [--link <folder> ..]
  python fb_land.py land  --task S --commit <tip> --proof "<command>" --words "<the owner's yes>" [the same options]
  python fb_land.py files --task S
  python fb_land.py look [--task S]   what became of the open pull requests (pull requests on: fb_pull.py)

--on boat (the default): check needs the task's commit to contain the newest base (else it refuses and names fb_crew.py base). It
starts the proof itself on the task's boat, in a clean copy of exactly the fetched commit, in the background (longer than one exec call
of 600 s is fine), and records commit, base commit, command, exit code, last output lines and time in the task. The crewmate's report is
never a proof. A stopped boat is refused (fb_boat.py resume); no answer is no verdict. A proof that changes committed files fails.
land runs nothing here: it moves the base only to exactly the commit with a recorded passed proof for the same --proof, and only while
the base still is the one the proof was made on. --link is for --on laptop only.
--on laptop is the old way, for when the owner asks: the rest of this text.

With the glendonize harness (fb_harness.py) --proof may be left out: the proof is the project's own test command, worked out from the
change between the base and the fetched commit (the targeted drills, else the full free gate); a --proof given there must be one of
its own commands and runs after it. A paid script is never run, the marker that lets one through is taken out of the proof's
environment, and a change to the harness itself runs the base's full gate and is named in look_at. Without the harness --proof is needed.

files lists what the branch changed and "look_at"; it runs and merges nothing. Read it before check.
check merges fb/<slug> into the present base in a temporary worktree outside the project and runs the proof
there. Passed: exit 0, the task is checked. A conflict or a failed proof: exit 3, the base stays as it is.
land does the same again from the base as it is now, then fast-forwards the base in the main checkout to the
very commit the proof ran on. --commit is the task's own commit that the owner said yes to ("tip" in the output of check,
"commit" in that of fetch and files): work that was fetched after the yes is refused. It never pushes: "push" in its output is the command for the owner.

The proof is a program with arguments, run without a shell: no pipe, &&, ;, redirect, variable or wildcard.
Give --proof several times instead; they run in order. --timeout (default 900) counts for each of them.
A program with a slash in its name (tools/check.sh) is the file in the merged copy. On Windows the .exe, .bat or
.cmd of that name is taken (./gradlew is gradlew.bat), a .sh file and `bash` run in Git's bash, and any other
file needs its program in front: "python tools/check.py". The code comes from a
boat, so git and the proof see only the environment variables in KEEP; a failed proof names the others in
"held_back". It is no sandbox: the proof still runs as the owner.
What a proof leaves running is ended with it, so that no old server answers for the next version. On macOS a process that
started a session of its own (a daemon) gets away.
Commits that were taken off the base (a reset, an amend) come back with a task that was sent before. Check and land refuse
that and list them in "would_return". On the owner's word: --returns <commit> for check and land, which also allows the
older ones below it. Found in git's own log of the base branch and the commit the task was sent from.
A proof that changes a committed file is refused, because the changed file would not be what lands. New files
may stay; "left_behind" names those git does not ignore, since a later proof may have passed only through them.

"git_changed" names the project's own git settings that are different after the proof (config, hooks, info, replace refs): the
copy shares them with the main checkout, so what a proof sets there stays, also when it failed or the task is dropped.

--link node_modules: the temporary worktree has only committed files. This links an ignored folder of the main
checkout into it. Only the link is removed afterwards. What the proof writes there, it writes in the owner's folder.
A folder with links back to the project's own files (npm workspaces) is refused: the proof would test the main checkout.
An editable install of Python does the same and is not noticed: --proof "env PYTHONPATH=src python -m pytest".

After a landing the boats are cleaned up (fb_boat.housekeep); "cleaned" says what went, or null when nothing could go.
Then the project's finished worktrees go (fc_sweep.py); "swept" holds that record, its "line" the one line for the owner. A sweep
that fails says so there and never fails the landing.
When it was the last open task of the order, "order_cost" holds what the order cost, in one line (fb_money.py).

"look_at" names changed files that can run something by themselves, and links: read them before the owner says yes. It also
names files that git calls binary (one zero byte is enough, and the diff shows nothing of them), except media files, and files
that only the branch's history holds, added and taken back later: the diff does not show them, a push sends them.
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
import fb_boat  # noqa: E402
import fb_common  # noqa: E402
import fb_crew  # noqa: E402
import fb_harness  # noqa: E402
import fb_pull  # noqa: E402
import fb_task  # noqa: E402
import fc_lease_lib  # noqa: E402
from fb_common import BAD_INPUT, BAD_STATE, REFUSED, FirstboatError, git  # noqa: E402

WINDOWS = os.name == "nt"
TAIL_LINES, TAIL_CHARS = 40, 8000
LOCK_STALE = 330.0   # longer than the 300 s one git call may take
# the owner's git settings must not change what a merge here means, ask for a key, or start a cleanup of the repository
PLAIN = ("-c", "commit.gpgSign=false", "-c", "rerere.enabled=false", "-c", "submodule.recurse=false", "-c", "gc.auto=0",
         "-c", "maintenance.auto=false")
# only for the temporary worktree: every committed file, as it was committed, also with a long path
TREE = PLAIN + ("-c", "core.sparseCheckout=false", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", "-c", "core.fsmonitor=false")
MERGE = ("merge", "--no-squash", "--no-verify-signatures", "--no-stat")
# what git and the proof get to see of the owner's environment, if it does not look like a login
KEEP = re.compile(
    r"PATH|PATHEXT|HOME|HOMEDRIVE|HOMEPATH|USERPROFILE|SYSTEMROOT|SYSTEMDRIVE|WINDIR|COMSPEC|TEMP|TMP|TMPDIR|APPDATA|LOCALAPPDATA"
    r"|PROGRAMDATA|ALLUSERSPROFILE|PUBLIC|(COMMON)?PROGRAM(FILES|W6432).*|COMMONPROGRAMW6432|NUMBER_OF_PROCESSORS|PROCESSOR_.*|OS|MSYSTEM"
    r"|USER|USERNAME|LOGNAME|SHELL|LANG|LANGUAGE|LC_.*|TZ|TERM|COLORTERM|NO_COLOR|CI|DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|XDG_.*"
    r"|LD_LIBRARY_PATH|DYLD_.*|SSL_CERT_(FILE|DIR)|(HTTPS?|NO|ALL)_PROXY|VIRTUAL_ENV|CONDA_PREFIX|PYTHON.*|NODE_.*|NVM_.*|PNPM_HOME|VOLTA_HOME"
    r"|PLAYWRIGHT_BROWSERS_PATH|JAVA_HOME|ANDROID_HOME|GO(PATH|ROOT|CACHE|MODCACHE)|CARGO_HOME|RUSTUP_HOME|DOTNET_ROOT"
    r"|NODEFAULTCURRENTDIRECTORYINEXEPATH", re.I)
LOGIN_NAME = re.compile(r"(?i)TOKEN|SECRET|PASSW|API_?KEY|CREDENTIAL|PRIVATE_?KEY|ACCESS_?KEY|AUTH$")
OURS = ("FIRSTBOAT_HOME", "CLAUDE_CONFIG_DIR", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")   # for git, not for the proof
RUNS_BY_ITSELF = re.compile(   # compared in lower case
    r"(^|/)(\.claude/.*|claude(\.local)?\.md|agents\.md|\.mcp\.json|\.vscode/(tasks|settings|launch)\.json|\.githooks/.*|\.husky/.*"
    r"|\.github/(workflows|actions)/.*|\.devcontainer/.*|\.devcontainer\.json|\.envrc|\.npmrc|\.yarnrc(\.yml)?|\.pnpmfile\.c?js|bunfig\.toml"
    r"|\.?lefthook(-local)?\.(yml|yaml|toml|json)|\.pre-commit-config\.yaml|\.?mise(\.local)?\.toml|\.tool-versions|\.cargo/config(\.toml)?"
    r"|\.gitlab-ci\.yml|\.circleci/.*|jenkinsfile|\.claude-plugin/.*|hooks/hooks\.json|binding\.gyp"
    r"|\.gitmodules|\.gitattributes|\.lfsconfig)$", re.S)   # re.S: a name may hold a line break
MEDIA = re.compile(r"\.(png|jpe?g|gif|webp|avif|heic|ico|icns|bmp|tiff?|psd|mp[34]|m4[av]|wav|ogg|flac|aac|web[am]|mov|avi|mkv|woff2?|ttf|otf|eot|pdf)$")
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


def which_windows(name, folders):
    """The file Windows can start for name. The extensions come first: beside npm.cmd lies npm, a Unix script."""
    startable = [ext.lower() for ext in os.environ.get("PATHEXT", "").split(";") if ext.lower() in (".com", ".exe", ".bat", ".cmd")]
    startable = startable or [".com", ".exe", ".bat", ".cmd"]
    for folder in folders:
        path = os.path.normpath(os.path.join(folder.strip('"'), name.replace("\\", "/")))
        for ext in startable + ([""] if path.lower().endswith(tuple(startable)) else []):
            if os.path.isfile(path + ext):
                return path + ext
    return None


def git_bash(folders):
    """The bash that came with Git. The one in System32 is another system (WSL)."""
    folder = which_windows("git", folders)
    for _ in range(3 if folder else 0):   # Git\\cmd\\git.exe, Git\\bin\\git.exe or Git\\mingw64\\bin\\git.exe
        folder = os.path.dirname(folder)
        bash = which_windows("bash", [os.path.join(os.path.dirname(folder), "bin")])
        if bash:
            return bash
    raise FirstboatError(BAD_INPUT, "Git's bash was not found; write: --proof '\"<path of Git>/bin/bash.exe\" <script> <arguments>'")


def program_windows(name, folder):
    """The words that start the program name on Windows."""
    slash = "/" in name or "\\" in name
    folders = [folder] if slash else [item for item in os.environ.get("PATH", "").split(os.pathsep) if item]
    if name.lower() in ("bash", "sh", "bash.exe", "sh.exe"):
        return [git_bash(folders)]
    found = which_windows(name, folders)
    if name.lower() in ("python", "python3", "python.exe", "python3.exe") and (not found or "windowsapps" in found.lower()):
        return [sys.executable]   # the file in WindowsApps may be only a hint to the Microsoft Store
    file = os.path.join(folder, name.replace("\\", "/"))
    if found or not slash or not os.path.isfile(file):
        return [found]
    if name.lower().endswith(".sh"):
        return [git_bash(os.environ.get("PATH", "").split(os.pathsep)), file.replace("\\", "/")]
    raise FirstboatError(BAD_INPUT, "Windows cannot start %s by itself; write its program in front, for example: --proof \"%s %s\""
                         % (name, "python" if name.lower().endswith(".py") else "bash", name))


def resolve(words, folder, windows=WINDOWS):
    """words with the program as a full path; a name with a slash is a file of the merged copy."""
    name = words[0]
    if windows:
        start = program_windows(name, folder)
    elif "/" in name:
        start = [shutil.which(os.path.join(folder, name))]
    else:
        start = [shutil.which(name) or (sys.executable if name in ("python", "python3") else None)]
    if not start[0]:
        raise FirstboatError(BAD_INPUT, "the proof's program was not found: %s" % name)
    if start[0].lower().endswith((".cmd", ".bat")) and any(re.search(r"[&|<>^%!\"\r\n]", word) for word in words[1:]):
        raise FirstboatError(BAD_INPUT, "%s is a batch file: cmd.exe would act on one of & | < > ^ %% ! \" in its arguments" % start[0])
    return start + words[1:]


def kept(name, value):
    """May git and the proof see this variable? PATH is never judged by its value: nothing runs without it."""
    return bool(KEEP.fullmatch(name)) and not LOGIN_NAME.search(name) and (name.upper() == "PATH" or fb_common.scrub(value) == value)


def hold_back():
    """Take every other variable out of this process, so no git call and no filter it starts sees one. Returns their names."""
    names = sorted(name for name, value in os.environ.items() if name not in OURS and not kept(name, value))
    for name in names:
        del os.environ[name]
    return names


def proof_env(unset=()):
    """unset: the markers that let a paid run through (fb_harness.py); they never reach the proof."""
    return dict({name: value for name, value in os.environ.items() if kept(name, value) and name.upper() not in {n.upper() for n in unset}},
                GIT_TERMINAL_PROMPT="0")


def descendants(pid):
    """Every process below pid, also one that has its own session (a browser started by a test)."""
    try:
        rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=20, start_new_session=True).stdout.decode("ascii", "replace").splitlines()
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


def adopt_orphans():
    """Linux: a process below this one whose parent ends becomes a child of this one, and not of process 1."""
    if sys.platform.startswith("linux"):
        with contextlib.suppress(OSError, AttributeError, ImportError):
            import ctypes
            ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0)   # PR_SET_CHILD_SUBREAPER


def processes_below():
    """Linux: {(pid, start time): the parent's pid} of every process below this one; empty elsewhere."""
    rows = {}
    for name in os.listdir("/proc") if sys.platform.startswith("linux") and os.path.isdir("/proc") else ():
        if name.isdigit():
            with contextlib.suppress(OSError, IndexError, ValueError):
                with open("/proc/%s/stat" % name, "rb") as handle:
                    words = handle.read().rpartition(b")")[2].split()   # the name before it may hold anything
                rows[int(name), int(words[19])] = int(words[1])
    below, ours = {}, {os.getpid()}
    while True:
        more = {key: parent for key, parent in rows.items() if parent in ours and key not in below}
        if not more:
            return below
        below.update(more)
        ours |= {pid for pid, _ in more}


def end_orphans(before, seconds=10.0):
    """End what the proof left running: the children of this process that are new. What was below it before the proof, and what
    those processes start, is the owner's. The children of an ended one come to this process and are found in the next round."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        new = [pid for (pid, start), parent in processes_below().items() if parent == os.getpid() and (pid, start) not in before]
        if not new:
            return
        for pid in new:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
            with contextlib.suppress(OSError):
                os.waitpid(pid, os.WNOHANG)
        time.sleep(0.01)


class Job:
    """A Windows job object: every process of a proof is in it, and all of them end with close(), or when this process
    ends in any way. Looking for children by their parent's number is not enough: Ctrl-C can end the parent first."""
    SUSPENDED = 0x4   # CREATE_SUSPENDED: nothing of the proof runs before it is in the job

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class Limits(ctypes.Structure):   # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("sizes", ctypes.c_size_t * 2),
                        ("count", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("classes", wintypes.DWORD * 2),
                        ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
        self.ctypes, self.kernel, self.nt = ctypes, ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.CloseHandle.argtypes = self.nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        limits = Limits(flags=0x2000)   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        self.check(self.handle and self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))

    def check(self, good):
        if not good:
            raise self.ctypes.WinError(self.ctypes.get_last_error())

    def take(self, process):
        """Put a process that was started SUSPENDED into the job and let it run."""
        handle = int(process._handle)
        self.check(self.kernel.AssignProcessToJobObject(self.handle, handle))
        if self.nt.NtResumeProcess(handle) != 0:
            raise OSError("Windows did not let the proof run")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def kill_tree(process):
    """Where there is no job: the proof's group, and what left the group."""
    if not WINDOWS:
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
    text = fb_common.scrub(fb_common.plain(text))
    return "\n".join(text.splitlines()[-TAIL_LINES:])[-TAIL_CHARS:]


@contextlib.contextmanager
def stop_later():
    """A stop by hand that comes inside this block counts only at its end: a process that just starts is not lost."""
    caught, before = [], {}
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        number = getattr(signal, name, None)
        if number is not None and callable(signal.getsignal(number)):
            before[number] = signal.signal(number, lambda *_: caught.append(1))
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if caught:
        raise KeyboardInterrupt


def run_proof(line, folder, output, timeout, unset=()):
    """Run one command in folder. Returns {"command", "exit", "seconds"}; exit is None after a timeout."""
    words = resolve(split_proof(line), folder)
    adopt_orphans()
    started, job, process, before = time.monotonic(), None, None, processes_below()
    with open(output, "wb") as out:   # a file, not a pipe: a program left behind cannot keep us waiting
        try:
            try:
                with stop_later():
                    job = Job() if WINDOWS else None
                    process = subprocess.Popen(words, cwd=folder, env=proof_env(unset), stdin=subprocess.DEVNULL, stdout=out,
                                               stderr=subprocess.STDOUT, start_new_session=not WINDOWS, creationflags=Job.SUSPENDED if job else 0)
                    if job:
                        job.take(process)
            except (OSError, ValueError) as error:
                raise FirstboatError(BAD_INPUT, "the proof could not be started: %s" % error)
            code = process.wait(timeout=timeout)
        except BaseException as error:
            if job:
                job.close()
            if process:
                with stop_later():   # a second Ctrl-C must not end the killing half way
                    kill_tree(process)
            if not isinstance(error, subprocess.TimeoutExpired):
                raise
            code = None
        finally:
            if job:
                job.close()   # also what the proof left running in the background
            elif process:
                with stop_later():
                    with contextlib.suppress(OSError):
                        os.killpg(process.pid, signal.SIGKILL)   # what the proof left running in the background
                    end_orphans(before)   # and what had left its group
    return {"command": line, "exit": code, "seconds": round(time.monotonic() - started, 1)}


# ---------------------------------------------------------------- linked folders

def is_link(path):
    """A symlink, or a junction on Windows."""
    try:
        os.readlink(path)
        return True
    except (OSError, ValueError):
        return False


def way_back(project, name):
    """The first link in the linked folder that leads to the project's own files, as (link, target), or None. npm makes one for
    each workspace: the proof would then test the main checkout and not the branch. Installed packages may link to each other."""
    root, top = os.path.realpath(project), os.path.join(project, *name.split("/"))
    own, todo = os.path.realpath(top), [top]
    while todo:
        path = todo.pop()
        if is_link(path):
            target = os.path.realpath(path)
            inside = [os.path.normcase(item) for item in (target, root, own)]
            if inside[0] == inside[1] or inside[1].startswith(inside[0].rstrip(os.sep) + os.sep):
                return path, target   # the project itself, or a folder that holds it
            if (inside[0].startswith(inside[1] + os.sep) and "node_modules" not in os.path.relpath(target, root).split(os.sep)
                    and (path == top or not inside[0].startswith(inside[2] + os.sep))):
                return path, target
            if path != top:
                continue
        with contextlib.suppress(OSError), os.scandir(path) as rows:
            todo += [row.path for row in rows if row.is_symlink() or row.is_dir(follow_symlinks=False)]
    return None


def check_link(project, name):
    """The relative path of a folder that may be linked, with / between its parts."""
    parts = name.replace("\\", "/").rstrip("/").split("/")
    if os.path.isabs(name) or ":" in name or any(part.lower() in ("", ".", "..", ".git") for part in parts):
        raise FirstboatError(BAD_INPUT, "--link takes a folder inside the project, relative to it: %s" % name)
    if not os.path.isdir(os.path.join(project, *parts)):
        raise FirstboatError(BAD_INPUT, "--link: no such folder in the main checkout: %s" % name)
    if git(project, "check-ignore", "-q", "--", "/".join(parts), check=False).returncode != 0:
        raise FirstboatError(BAD_INPUT, "--link: %s is not ignored by git, so the branch has its own version of it" % name)
    back = way_back(project, "/".join(parts))
    if back:
        raise FirstboatError(BAD_INPUT, "--link %s: %s in it leads back to %s, so the proof would test the main checkout and not the branch"
                             % (name, os.path.relpath(back[0], project), back[1]),
                             hint="leave this --link out and install in the copy: --proof \"npm ci\" before the other proofs")
    return "/".join(parts)


NO_VALUE_FLAGS = {"-s", "-q", "-d", "-g", "-f", "-y", "--silent", "--quiet", "--verbose", "--frozen-lockfile", "--bun", "--offline",
                  "--ignore-scripts", "--force", "--global", "--dev", "--json", "--yes", "--production", "--prod"}


def changes_packages(program, args):
    """Whether npm, pnpm, yarn or bun with these arguments installs or removes packages.
    A word behind a flag without = may be that flag's value (--prefix test, --cwd start), so it cannot end the search for the
    command: only a word behind no flag, or behind a flag known to take no value (--silent), is a running command (run, exec,
    test...). Every other word is looked at too: too careful is better than an emptied node_modules."""
    words, after_flag = [], False
    for arg in args:
        if arg.startswith("-"):
            after_flag = "=" not in arg and arg.lower() not in NO_VALUE_FLAGS and not arg.lower().startswith("--no-")
            continue
        word, may_be_value, after_flag = arg.lower(), after_flag, False
        words.append(word)
        if word in ("run", "run-script", "exec", "x", "dlx", "test", "start", "t") and not may_be_value:
            return False
        if word in ("ci", "i", "install", "add", "update", "remove", "uninstall", "prune", "clean-install"):
            return True
    return program == "yarn" and not words   # a bare yarn installs


def check_installs(proofs, links):
    """An install would empty or rewrite a linked node_modules, which is the owner's. Another linked folder is not its business."""
    packages = any("node_modules" in re.split(r"[/\\]", name.lower()) for name in links)
    for line in proofs if packages else ():
        words = split_proof(line)
        name = os.path.splitext(os.path.basename(words[0].replace("\\", "/")))[0].lower()
        if name in ("npm", "pnpm", "yarn", "bun") and changes_packages(name, words[1:]):
            raise FirstboatError(BAD_INPUT, "%r changes installed packages, and --link would let it do that in the owner's folder: "
                                 "leave out one of the two" % line)


def make_link(project, tree, name):
    source, target = os.path.join(project, *name.split("/")), os.path.join(tree, *name.split("/"))
    parent, own = os.path.dirname(target), "--link %s: the branch has something of its own at that place" % name
    # the branch may hold a link where a folder was: never create anything outside the worktree
    if os.path.normcase(os.path.realpath(parent)) != os.path.normcase(parent) or os.path.lexists(target):
        refuse(own)
    try:
        os.makedirs(parent, exist_ok=True)
    except (FileExistsError, NotADirectoryError):   # a file, which is also what a link of the branch is on Windows
        refuse(own)
    if WINDOWS:
        import _winapi   # not `cmd /c mklink`: cmd.exe acts on & and % in a folder's name
        try:
            _winapi.CreateJunction(source, target)
        except OSError as error:
            refuse("--link %s: Windows made no junction: %s" % (name, error))
    else:
        os.symlink(source, target, target_is_directory=True)


# ---------------------------------------------------------------- the temporary worktree

def long_path(path, windows=WINDOWS):
    """The form of an absolute path that Windows takes when it is longer than 260 characters."""
    return "\\\\?\\" + os.path.normpath(path).replace("/", "\\") if windows and not path.startswith("\\\\") else path


def make_deletable(_function, path, _error):
    """For rmtree: lift a write protection, never through a link (its target is not ours). The next round deletes."""
    with contextlib.suppress(OSError):
        if not is_link(path) and (WINDOWS or os.path.isdir(path)):
            os.chmod(path, stat.S_IRWXU)
        if not WINDOWS:
            os.chmod(os.path.dirname(path), stat.S_IRWXU)


def remove_folder(path, seconds=10.0):
    """Delete path; a file that another program still holds is tried again for a while. True when it is gone."""
    path = long_path(path)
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


def clean_up(project, holder, links):
    """Remove a temporary copy, its links first. True when it is gone."""
    tree = os.path.join(holder, "tree")
    paths = [os.path.join(tree, *name.split("/")) for name in links]
    for path in paths:
        with contextlib.suppress(OSError):
            if is_link(path):
                fb_common.retry_permission(lambda: os.rmdir(path) if WINDOWS else os.unlink(path), 10.0)
    gone = not any(is_link(path) for path in paths) and remove_folder(holder)
    forget_worktree(project, tree)
    return gone


def hold(handle):
    """Lock an open file until it is closed or this process ends, however it ends. False: another process holds it."""
    try:
        if WINDOWS:
            import msvcrt
            handle.seek(1 << 20)   # far behind the text, which others may still read
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def note_copy(project, holder, links):
    """Write down a new copy in <home>/copies and hold its note. Returns (the open note, the copies whose process is gone)."""
    folder, dead = fb_common.folder("copies"), []
    with fb_common.locked(os.path.join(fb_common.home(), "copies")):
        for name in os.listdir(folder):
            with contextlib.suppress(OSError):
                handle = open(os.path.join(folder, name), "r+b", buffering=0)
                if not hold(handle):
                    handle.close()
                    continue
                handle.seek(0)
                try:
                    old = json.loads(handle.read().decode("utf-8"))
                except ValueError:
                    old = {"project": project, "holder": "", "links": []}   # killed while it wrote the note: there was no copy yet
                if old["project"] == project:
                    dead.append((handle, old))
                else:
                    handle.close()
        note = open(os.path.join(folder, os.path.basename(holder) + ".json"), "w+b", buffering=0)
        note.write(json.dumps({"project": project, "holder": holder, "links": links}).encode("utf-8"))
        hold(note)
    return note, dead


def drop_note(handle):
    handle.close()
    with contextlib.suppress(OSError):
        fb_common.retry_permission(lambda: os.remove(handle.name))


@contextlib.contextmanager
def worktree(project, commit, links):
    """A linked worktree at commit in the system's temp folder; removed whatever happens. Yields (tree, output file).
    Copies of this project that a killed run left behind are removed first."""
    holder = os.path.realpath(tempfile.mkdtemp(prefix="fb-land-"))
    tree, note = os.path.join(holder, "tree"), None
    try:
        note, dead = note_copy(project, holder, links)
        for handle, old in dead:
            if not os.path.basename(old["holder"]).startswith("fb-land-") or clean_up(project, old["holder"], old["links"]):
                drop_note(handle)
            else:
                handle.close()   # the next run tries again
        done = git(project, *TREE, "worktree", "add", "--detach", tree, commit, check=False)
        if done.returncode != 0:
            refuse("git could not make the temporary worktree: %s" % last_lines(done.stderr))
        yield tree, os.path.join(holder, "output.txt")
    finally:
        gone = clean_up(project, holder, links)
        if not gone:
            sys.stderr.write("a program still holds files in %s; the next check removes that folder\n" % holder)
        if note:
            drop_note(note) if gone else note.close()


def picture(tree, commit):
    """What a proof must leave as it is: HEAD, the index with its flags, and every committed file, read without git,
    so that no flag, filter or attribute can hide a change."""
    found = {"HEAD": git(tree, "rev-parse", "HEAD", check=False).stdout.strip(),
             "the index": git(tree, "ls-files", "-s", "-v", "-z", check=False).stdout}
    names = [row.partition("\t")[2] for row in git(tree, "ls-tree", "-r", "-z", "--full-tree", commit, check=False).stdout.split("\0")
             if " blob " in row]
    for name in names + [".git"]:
        path = long_path(os.path.join(tree, *name.split("/")))
        try:
            if os.path.islink(path):
                found[name] = os.readlink(path)
                continue
            digest = hashlib.sha256()
            with open(path, "rb") as handle:
                for block in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(block)
            found[name] = (digest.hexdigest(), not WINDOWS and os.stat(path).st_mode & 0o100)
        except OSError:
            found[name] = None
    return found


def check_unchanged(tree, commit, before, line, record):
    after = picture(tree, commit)
    if after["HEAD"] != commit:
        refuse("the proof moved the worktree to another commit, so it did not prove the merged one: %s" % line, **record)
    files = [name for name in before if after.get(name) != before[name]]
    unread = [name for name in before if before[name] is None]
    if unread:
        record["not_compared"] = unread[:50]   # a name that is not UTF-8
    if files:
        refuse("the proof changed committed files, so it did not prove what would land: %s" % line, files=files[:50], **record)


def git_settings(project):
    """{name: value} of what the temporary copy shares with the main checkout and a proof can change for good."""
    folder = os.path.join(project, git(project, "rev-parse", "--git-common-dir"))
    found = {}
    for name in ("config", "config.worktree"):
        listed = git(project, "config", "--file", os.path.join(folder, name), "--no-includes", "--list", "-z", check=False).stdout
        for row in filter(None, listed.split("\0")):
            key, _, value = row.partition("\n")
            found.setdefault("%s: %s" % (name, key), []).append(value)
    for name in ("hooks", "info"):
        for path in (os.path.join(top, file) for top, _, files in os.walk(os.path.join(folder, name)) for file in files):
            with contextlib.suppress(OSError):
                data = os.readlink(path) if os.path.islink(path) else not os.path.isfile(path)
                if not data:
                    with open(path, "rb") as handle:
                        data = hashlib.sha256(handle.read()).hexdigest()
                found[os.path.relpath(path, folder).replace("\\", "/")] = (data, not WINDOWS and os.lstat(path).st_mode & 0o111)
    for row in git(project, "for-each-ref", "--format=%(refname) %(objectname)", "refs/replace", check=False).stdout.splitlines():
        found[row.split()[0]] = row.split()[1]
    return found


def git_changed(project, before):
    """The settings that are new, gone or different, by name only: a value may hold a login."""
    after = git_settings(project)
    names = ["%s (%s)" % (name, "new" if name not in before else "gone" if name not in after else "changed")
             for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)]
    return names[:50] + (["and %d more" % (len(names) - 50)] if len(names) > 50 else [])


@contextlib.contextmanager
def watch_settings(project, record):
    """Put git_changed into the record, and into any refusal or stop that comes out of this block."""
    before = git_settings(project)
    try:
        yield
        record["git_changed"] = git_changed(project, before)
    except (FirstboatError, KeyboardInterrupt) as error:
        error.extra = dict(getattr(error, "extra", {}), git_changed=git_changed(project, before))
        raise


def left_behind(tree, links):
    """The new files the proofs wrote that git does not ignore."""
    names = git(tree, "ls-files", "--others", "--exclude-standard", "-z", check=False).stdout.split("\0")
    names = [name for name in names if name and name not in links]
    return names[:50] + (["and %d more" % (len(names) - 50)] if len(names) > 50 else [])


# ---------------------------------------------------------------- git questions

def last_lines(text):
    return fb_common.scrub(text.strip())[-1000:]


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
        how, done = "fast-forward", git(tree, *TREE, *MERGE, "--ff-only", tip, check=False)
    else:
        for key in ("user.name", "user.email"):
            if not git(project, "config", "--get", key, check=False).stdout.strip():
                refuse("git has no %s, and a merge commit needs one: the owner sets it with git config --global %s \"...\"" % (key, key))
        how = "merge commit"
        done = git(tree, *TREE, *MERGE, "--no-ff", "--no-edit", "--no-gpg-sign", "--no-signoff", "--no-log", "-m", message, tip,
                   check=False)
    if done.returncode != 0:
        files = git(tree, "diff", "--name-only", "--diff-filter=U", "-z", check=False).stdout.split("\0")
        files = [name for name in files if name]
        if files:
            refuse("the branch conflicts with the newest %s; nothing was changed" % base, conflicts=files,
                   hint="fb_crew.py base --task %s sends the new base to the boat; the crewmate merges it there" % job["task"])
        refuse("git could not merge the branch: %s" % last_lines(done.stderr or done.stdout))
    return git(tree, "rev-parse", "HEAD"), how


def would_return(job, base_tip, allowed):
    """The commits in the task's branch that were on the base once and are not any more, newest first, without the allowed ones."""
    project = job["project"]
    new = git(project, "rev-list", job["tip"], "^" + base_tip).split()
    once = git(project, "log", "-g", "--no-show-signature", "--format=%H", "refs/heads/" + job["base"], "--", check=False).stdout.split()
    heads = set(new) & set(once + [job["sent"]])
    if not heads:
        return []
    gone = git(project, "rev-list", *sorted(heads), "^" + base_tip).split()
    allowed = [commit for commit in gone if any(commit.startswith(name.lower()) for name in allowed)]   # never a commit that is not one of them
    return git(project, "rev-list", "--topo-order", *sorted(heads), "^" + base_tip, *("^" + commit for commit in allowed)).split()


def waited_for(job, base_tip, gone):
    """The tasks this one waits on and that are not landed, whose commits are all of `gone`: names, when every commit of gone is one of theirs."""
    project, mine = job["project"], next((task for task in fb_common.load()["tasks"] if task["slug"] == job["task"]), None)
    owners, left = [], set(gone)
    for slug in (mine or {}).get("waits_on") or []:
        other = next((task for task in fb_common.load()["tasks"] if task["slug"] == slug), None)
        tip = git(project, "rev-parse", "--verify", "--quiet", "refs/heads/fb/%s^{commit}" % slug, check=False).stdout.strip()
        if not other or other["state"] == "landed" or not tip:
            continue
        theirs = set(git(project, "rev-list", tip, "^" + base_tip).split())
        if left & theirs:
            owners.append(slug)
            left -= theirs
    return owners if owners and not left else []


def check_returns(job, base_tip, allowed):
    gone = would_return(job, base_tip, allowed)
    first = waited_for(job, base_tip, gone) if gone else []
    if first:
        refuse("land %s first: %s built on %s, which is not landed yet, and the commits that would come back are its own; the base was not changed"
               % (" and ".join(first), job["task"], "it" if len(first) == 1 else "them"), land_first=first,
               hint="land %s, then check %s again" % (", ".join(first), job["task"]))
    if gone:
        newest = git(job["project"], "merge-base", "--independent", *gone[:200]).split()   # naming these allows the others too
        rows = [{"commit": commit, "subject": git(job["project"], "log", "-1", "--no-show-signature", "--format=%s", commit)} for commit in gone[:20]]
        refuse("%d commits that were taken off %s would come back with this task; the base was not changed" % (len(gone), job["base"]), would_return=rows,
               hint="ask the owner. Only reworded, or they may come back: run it again with --returns %s. They must stay away: drop the task and "
                    "add a new one" % " --returns ".join(commit[:12] for commit in newest))


def scripts_changed(project, old, new, path):
    """Did the scripts of this changed package.json change? Yes also when it cannot be read: then somebody must look."""
    scripts = []
    for commit in (old, new):
        name = "%s:%s" % (commit, path)
        size = git(project, "cat-file", "-s", name, check=False)
        if size.returncode != 0:
            scripts.append(None)
            continue
        if int(size.stdout) > 1000000:
            return True
        try:
            scripts.append(json.loads(git(project, "cat-file", "blob", name)).get("scripts") or None)
        except (ValueError, AttributeError, RecursionError):
            return True
    try:
        return scripts[0] != scripts[1]
    except RecursionError:
        return True


def raw_changes(project, old, new):
    """[(path, status, old mode, new mode, new blob)] of the files that differ"""
    done = git(project, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--no-ext-diff", "--ignore-submodules=none",
               old, new, check=False)
    if done.returncode != 0:
        refuse("git could not list what the branch changes: %s" % last_lines(done.stderr))
    fields = done.stdout.split("\0")
    rows = [(path, info.split()) for info, path in zip(fields[0::2], fields[1::2])]
    return [(path, info[4], info[0].lstrip(":"), info[1], info[3]) for path, info in rows]


def replaced_submodules(rows):
    """{a new file or link: the submodules whose folder git would delete to make room for it}"""
    placed = {path for path, _, _, mode, _ in rows if mode[:2] in ("10", "12")}
    found = {}
    for path, _, before, mode, _ in rows:
        if before == "160000" and mode != "160000":
            parts = path.split("/")
            for place in ("/".join(parts[:count]) for count in range(1, len(parts) + 1)):
                if place in placed:
                    found.setdefault(place, []).append(path)
    return found


def keep_submodules(project, old, new):
    """Refuse when moving the main checkout from old to new would delete a submodule's folder with everything the owner has in
    it. git does that without a word, ignored files and an embedded .git too. A submodule that is only removed keeps its folder."""
    gone = sorted(path for paths in replaced_submodules(raw_changes(project, old, new)).values() for path in paths)
    full = []
    for path in gone:
        with contextlib.suppress(OSError):   # no such folder: nothing to lose
            if os.listdir(os.path.join(project, *path.split("/"))):
                full.append(path)
    if full:
        refuse("the branch puts a file where a submodule is, and git would delete the submodule's folder with all that is in it; "
               "nothing was changed", submodules=full, hint="the owner moves the folder away first, or the task goes back")


def changes(project, old, new):
    """(the changed files, the ones among them that somebody must read before the owner says yes)"""
    rows, files, found = raw_changes(project, old, new), [], []
    replaced, binary = replaced_submodules(rows), binary_files(project, old, new)
    for path, status, _, mode, blob in rows:
        files.append({"path": path, "status": status})
        name, why = path.lower(), None
        if mode == "120000":
            why = "symlink to %s" % fb_common.scrub(git(project, "cat-file", "blob", blob, check=False).stdout)[:300]
        elif mode == "160000":
            why = "submodule"
        elif RUNS_BY_ITSELF.search(name):
            why = "can run something by itself or steer a tool" + (" (deleted)" if status == "D" else "")
        elif os.path.basename(name) == "package.json" and scripts_changed(project, old, new, path):
            why = "its scripts changed, or it cannot be read"
        elif path in binary and status != "D" and not MEDIA.search(name):
            why = "binary for git: the diff does not show what is in it"
        if path in replaced:
            why = "takes the place of the submodule %s, whose folder git would delete%s" % (", ".join(replaced[path]), "; " + why if why else "")
        if why:
            found.append({"path": path, "why": why})
    return files, found + only_in_history(project, old, new, {row["path"] for row in files})


def binary_files(project, old, new):
    done = git(project, "diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", old, new, check=False)
    if done.returncode != 0:
        refuse("git could not list the binary files of the branch: %s" % last_lines(done.stderr))
    return {row[4:] for row in done.stdout.split("\0") if row.startswith("-\t-\t")}


def only_in_history(project, old, new, shown):
    """Files that a commit between old and new changed and the diff of the two does not show. -c: a merge counts only with what
    it made itself, so a newer base that was merged in adds nothing."""
    done = git(project, "-c", "log.showRoot=true", "log", "--no-show-signature", "--format=", "--name-only", "--no-renames", "--no-ext-diff",
               "--ignore-submodules=none", "-c", "-z", "%s..%s" % (old, new), "--", check=False)
    if done.returncode != 0:
        refuse("git could not list what the commits of the branch change: %s" % last_lines(done.stderr))
    return [{"path": path, "why": "only in the history of the branch, not in the diff: a commit changed it and a later one took that back; "
             "a push sends it too"} for path in sorted(set(done.stdout.split("\0")) - shown - {""})]


def push_command(project, base):
    """The command the owner runs, or None without a remote."""
    remotes = git(project, "remote").split()
    if not remotes:
        return None
    wanted = git(project, "config", "--get", "branch.%s.remote" % base, check=False).stdout.strip()
    remote = next((name for name in (wanted, "origin") if name in remotes), remotes[0])
    return "git -C %s push %s %s" % (shlex.quote(project), shlex.quote(remote), shlex.quote(base))


# ---------------------------------------------------------------- the three commands

def read_task(state, slug):
    """What a check or land works on: {"task", "project", "base", "tip", "sent", "message"}; refuses a task that is not ready."""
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
    return {"task": slug, "project": row["path"], "base": work["base"], "tip": tip, "sent": work["base_commit"], "message": "Merge %s: %s" % (branch, fb_common.scrub(first)),
            "pull_request": fb_pull.wanted(state, task), "ask": task.get("ask")}


def harness_proofs(job, base_tip, given):
    """(proofs, markers, look_at): with the glendonize harness the proof is worked out from the change (fb_harness.py), else given as before."""
    found = fb_harness.proofs_for_task(job["project"], base_tip, job["tip"], given)
    if found is None:
        if not given:
            raise FirstboatError(BAD_INPUT, "--proof is needed: %s has no glendonize harness whose gate could be the proof" % job["project"])
        return list(given), (), []
    return found["proofs"], found["markers"], found["look_at"]


def prove(job, proofs, links, timeout, returns=()):
    """Merge and run the proofs in a temporary worktree. Returns the record of what passed."""
    project, base_tip = job["project"], tip_of(job["project"], job["base"])
    check_returns(job, base_tip, returns)
    proofs, unset, harness = harness_proofs(job, base_tip, proofs)
    with worktree(project, base_tip, links) as (tree, output):
        commit, how = merge(job, tree, base_tip)
        record = {"base": job["base"], "base_commit": base_tip, "tip": job["tip"], "commit": commit, "merge": how, "proof": [],
                  "look_at": changes(project, base_tip, commit)[1] + harness}
        keep_submodules(project, base_tip, commit)
        for name in links:
            make_link(project, tree, name)
        before = picture(tree, commit)
        with watch_settings(project, record):
            for line in proofs:
                result = run_proof(line, tree, output, timeout, unset)
                record["proof"].append(result)
                if result["exit"] != 0:
                    why = "ran longer than %g s and was stopped" % timeout if result["exit"] is None else "ended with exit code %d" % result["exit"]
                    refuse("the proof %s: %s; the base was not changed" % (why, line), output=tail(output), **record)
                check_unchanged(tree, commit, before, line, record)
        record["left_behind"] = left_behind(tree, links)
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


def prove_again(slug, job, proofs, links, timeout, returns=()):
    """prove(); a task that was checked and fails now, because the base moved, is only reported again."""
    try:
        return prove(job, proofs, links, timeout, returns)
    except FirstboatError as error:
        if error.code == fb_common.REFUSED:
            with fb_common.change() as state:
                task = fb_common.find_task(state, slug)
                if task["state"] == "checked" and task.get("commit") == job["tip"]:
                    fb_task.set_state(state, task, "reported", "a new check failed")
        raise


def files_of(slug):
    """What the branch changed since it left the base. Runs nothing, merges nothing."""
    job = read_task(fb_common.load(), slug)
    fork = git(job["project"], "merge-base", tip_of(job["project"], job["base"]), job["tip"], check=False).stdout.strip()
    if not fork:
        refuse("the branch shares no history with %s" % job["base"])
    files, found = changes(job["project"], fork, job["tip"])
    return {"task": slug, "base": job["base"], "from": fork, "commit": job["tip"], "files": files, "look_at": found}


def check(slug, proofs, links, timeout, returns=()):
    job = read_task(fb_common.load(), slug)
    links = [check_link(job["project"], name) for name in links]
    record = prove_again(slug, job, proofs, links, timeout, returns)
    write_state(slug, job["tip"], "checked", proof_note(record))
    return dict({"task": slug, "state": "checked"}, **record)


def land_lock(project):
    """One lock per project folder, whatever name it was allowed under."""
    digest = hashlib.sha256(os.path.normcase(os.path.realpath(project)).encode("utf-8")).hexdigest()[:16]
    return fb_common.locked(os.path.join(fb_common.home(), "land-" + digest), stale=LOCK_STALE)


def move_base(job, record, again="run land again"):
    """Fast-forward the main checkout to the proven commit; git itself refuses to overwrite an untracked file."""
    project, base = job["project"], job["base"]
    if tip_of(project, base) != record["base_commit"]:
        refuse("%s moved while the proof ran; nothing was changed, %s" % (base, again))
    check_main(project, base)
    keep_submodules(project, record["base_commit"], record["commit"])   # again: the proof took a while
    done = git(project, *PLAIN, *MERGE, "--ff-only", "--no-overwrite-ignore", record["commit"], check=False)
    if done.returncode != 0:
        refuse("git did not move %s: %s" % (base, last_lines(done.stderr or done.stdout)))
    if tip_of(project, base) != record["commit"]:
        raise FirstboatError(BAD_STATE, "%s is not at the proven commit %s after the merge; look at the project" % (base, record["commit"]))


def check_yes(slug, tip, commit):
    """The owner said yes to one commit of the task. Newer work needs a new look and a new yes."""
    if not tip.startswith(commit.lower()):
        refuse("%s is at %s, and the owner's yes is for %s; nothing was changed. Read and check it again, and ask again" % (slug, tip, commit), tip=tip)


def check_words(words, commit):
    if not words.strip():
        raise FirstboatError(BAD_INPUT, "--words is empty: landing needs the owner's yes, in the owner's words")
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", commit):
        raise FirstboatError(BAD_INPUT, "--commit is the task's commit that the owner said yes to, at least 7 characters of it: %r" % commit)


def land(slug, proofs, links, timeout, words, commit, returns=(), environment=None):
    check_words(words, commit)
    job = read_task(fb_common.load(), slug)
    check_yes(slug, job["tip"], commit)
    links = [check_link(job["project"], name) for name in links]
    if job["pull_request"]:
        fb_pull.ready(job, environment)   # refused before a long proof, not after it
    else:
        check_main(job["project"], job["base"])   # before a long proof; looked at again before the base moves
    record = prove_again(slug, job, proofs, links, timeout, returns)
    back = "; back on the base: " + " ".join(returns) if returns else ""
    if job["pull_request"]:
        with land_lock(job["project"]):
            check_yes(slug, read_task(fb_common.load(), slug)["tip"], job["tip"])   # fetched again while the proof ran
            return as_pull_request(job, record, words, back, environment)
    with land_lock(job["project"]):
        try:
            check_yes(slug, read_task(fb_common.load(), slug)["tip"], job["tip"])   # fetched again while the proof ran
            move_base(job, record)
        except FirstboatError as error:
            error.extra.setdefault("git_changed", record["git_changed"])
            raise
        try:
            state = write_state(slug, job["tip"], "landed", "%s%s; the owner: %s" % (proof_note(record), back, words))
        except FirstboatError as error:
            raise FirstboatError(error.code, "%s is at %s now, but the task could not be set to landed: %s; run land again"
                                 % (job["base"], record["commit"], error))
    project = fb_common.find_task(state, slug)["project"]
    waiting = [task["slug"] for task in state["tasks"] if task["kind"] == "ship" and task["project"] == project
               and task["state"] in ("reported", "checked")]
    return dict({"task": slug, "state": "landed"}, push=push_command(job["project"], job["base"]), next=waiting, **record)


def tidy_up(environment):
    """The housekeeping of the boats after a landing. The boat program gets the owner's whole environment back; the proof is over,
    and no git runs here any more. Nothing in here makes the landing look failed."""
    os.environ.update(environment)
    try:
        return fb_boat.housekeep()
    except KeyboardInterrupt:
        return {"error": "stopped before the boats were cleaned; run fb_boat.py clean", "deleted": []}


# ---------------------------------------------------------------- the proof on the task's boat (the default)

def next_step(slug):
    return ("fb_crew.py base --task %s sends the newest base to the boat and the crewmate merges it there; then fetch it again, read the "
            "new diff, run check again, and ask the owner again" % slug)


def need_base(job, base_tip):
    """The task's commit must contain the newest base: then landing it is a fast-forward and the proof ran on what lands."""
    if not is_ancestor(job["project"], base_tip, job["tip"]):
        refuse("the commit of %s does not contain the newest %s (%s); nothing was run and nothing was changed" % (job["task"], job["base"], base_tip),
               base_commit=base_tip, tip=job["tip"], hint=next_step(job["task"]))


def proved_record(slug, record, passed):
    """Note the boat's proof in the task, unless somebody changed the task meanwhile. A failed proof of a checked task puts it back to reported."""
    with fb_common.change() as state:
        task = fb_common.find_task(state, slug)
        if task["state"] not in ("reported", "checked") or task.get("commit") != record["commit"]:
            refuse("the task %s changed while the proof ran (it is %s)" % (slug, task["state"]))
        task["proved"] = {key: record[key] for key in ("on", "commit", "base_commit", "command", "proof", "exit", "passed", "why", "last_lines", "time")}
        if passed:
            note = proof_note(record)
            if task["state"] == "checked":
                fb_common.add_history(task, "checked again: " + note)
            else:
                fb_task.set_state(state, task, "checked", note)
        elif task["state"] == "checked":
            fb_task.set_state(state, task, "reported", "a new proof on the boat failed")


def boat_of_task(state, slug):
    """The boat of the task. When the night boat gave that boat to a later task (reuse), the task's own row is a ghost, and the boat is the live row with its id:
    the commits of the first task are still in the work folder there."""
    boat = fb_common.task_boat(state, slug)
    if boat is not None:
        return boat
    ghost = next((row for row in reversed(state["boats"]) if row.get("task") == slug and row["state"] == "gone" and row.get("id")), None)
    live = next((row for row in reversed(state["boats"]) if ghost and row.get("id") == ghost["id"] and row["state"] not in ("gone", "deleted")), None)
    return live or fb_crew.boat_of(state, slug)


def check_on_boat(slug, proofs, timeout, returns=(), client=None, poll=None):
    """The proof on the task's own boat, started by this script, on exactly the fetched commit. Only the output of that run counts.
    A stopped boat is resumed for it and stopped again when the proof has ended; with no verdict it is left running."""
    job = read_task(fb_common.load(), slug)
    project, base_tip = job["project"], tip_of(job["project"], job["base"])
    check_returns(job, base_tip, returns)
    need_base(job, base_tip)
    proofs, unset, harness = harness_proofs(job, base_tip, proofs)
    keep_submodules(project, base_tip, job["tip"])
    look_at = changes(project, base_tip, job["tip"])[1] + harness
    client = client or fb_boat.Client()
    fb_boat.sync(client)   # a boat stops by itself: the list says what is true now
    boat = boat_of_task(fb_common.load(), slug)
    woken = boat["state"] == "stopped"
    if woken:
        fb_boat.resume_boat(boat["name"], client)
    try:
        boat = fb_crew.running(boat_of_task(fb_common.load(), slug))
        work = fb_crew.sent_work(boat)
        result = fb_crew.prove_in_clean_copy(client, boat, work["dir"], job["tip"], proofs, timeout, poll, unset)
    except FirstboatError as error:
        if woken and error.code != fb_common.UNREACHABLE:    # no answer is no end: the proof may still run there
            error.extra.update(fb_crew.stop_done(client, boat))
        raise
    stop = fb_crew.stop_done(client, boat) if woken else {}
    record = dict(result, **stop, on="boat", base=job["base"], base_commit=base_tip, tip=job["tip"], merge="the commit holds the base already",
                  look_at=look_at, git_changed=[])
    proved_record(slug, record, record["passed"])
    if not record["passed"]:
        refuse("the proof %s on %s: %s; the base was not changed" % (record["why"], boat["name"], proofs[len(record["proof"]) - 1 if record["proof"] else 0]),
               output="\n".join(record["last_lines"]), **{key: value for key, value in record.items() if key != "passed"})
    return dict({"task": slug, "state": "checked"}, **record)


def land_on_boat(slug, proofs, words, commit, returns=(), environment=None):
    """No test runs here. The base moves to exactly the commit with a recorded, passed proof of the same commands, if it still is the base of that proof.
    With pull requests on (fb_pull.py) the base does not move: fb/<task> is pushed at that commit and its pull request opened."""
    check_words(words, commit)
    job = read_task(fb_common.load(), slug)
    check_yes(slug, job["tip"], commit)
    project, base = job["project"], job["base"]
    if not job["pull_request"]:   # a pull request leaves the owner's checkout alone
        check_main(project, base)
    proofs = harness_proofs(job, tip_of(project, base), proofs)[0]

    def proved_commit():
        found = fb_common.find_task(fb_common.load(), slug).get("proved") or {}
        if found.get("on") != "boat" or not found.get("passed") or found.get("commit") != job["tip"]:
            refuse("there is no recorded proof on the boat that passed for the commit %s of %s%s; nothing was changed" % (
                job["tip"], slug, " (the last one was for %s)" % found["commit"] if found.get("commit") else ""),
                hint="fb_land.py check --task %s --proof \"<command>\" proves it on the boat" % slug)
        if found["command"] != list(proofs):
            refuse("the recorded proof ran %s, not %s; nothing was changed" % (" ; ".join(found["command"]), " ; ".join(proofs)),
                   hint="land with the same --proof, or run check again with the new one")
        return found

    found = proved_commit()
    base_tip = tip_of(project, base)
    if base_tip != found["base_commit"]:
        refuse("%s moved since the proof (it was %s, it is %s); nothing was changed" % (base, found["base_commit"], base_tip), hint=next_step(slug))
    check_returns(job, base_tip, returns)
    record = {"on": "boat", "base": base, "base_commit": base_tip, "tip": job["tip"], "commit": job["tip"], "merge": "fast-forward to the proven commit",
              "proof": found["proof"], "git_changed": []}
    back = "; back on the base: " + " ".join(returns) if returns else ""
    with land_lock(project):
        check_yes(slug, read_task(fb_common.load(), slug)["tip"], job["tip"])   # fetched again meanwhile
        proved_commit()
        if job["pull_request"]:
            return as_pull_request(job, record, words, back + " (proven on the boat)", environment)
        with watch_settings(project, record):
            move_base(job, record, "the proof was for the older base: " + next_step(slug))
        try:
            state = write_state(slug, job["tip"], "landed", "%s on the boat%s; the owner: %s" % (proof_note(record), back, words))
        except FirstboatError as error:
            raise FirstboatError(error.code, "%s is at %s now, but the task could not be set to landed: %s; run land again" % (base, job["tip"], error))
    waiting = [task["slug"] for task in state["tasks"] if task["kind"] == "ship" and task["project"] == fb_common.find_task(state, slug)["project"]
               and task["state"] in ("reported", "checked")]
    return dict({"task": slug, "state": "landed", "push": push_command(project, base), "next": waiting}, **record)


# ---------------------------------------------------------------- as a pull request (fb_pull.py)

def as_pull_request(job, record, words, back, environment=None):
    """Instead of the merge: push fb/<task> at the proven commit and open its pull request, or renew the open one. The task stays checked
    and holds the pull request; fb_land.py look lands it when GitHub says it is merged."""
    slug = job["task"]
    found = fb_pull.open_pull_request(job, record, {"slug": slug, "ask": job["ask"]}, environment)
    note = "pull request #%d %s at %s: %s; %s%s; the owner: %s" % (found["number"], "renewed by the push" if found["renewed"] else "opened",
                                                                  job["tip"][:12], found["url"], proof_note(record), back, words)
    with fb_common.change() as state:
        task = fb_common.find_task(state, slug)
        if task["state"] not in ("reported", "checked") or task.get("commit") != job["tip"]:
            raise FirstboatError(REFUSED, "pull request #%d is open at %s, but the task %s changed meanwhile (it is %s); look at it"
                                 % (found["number"], found["url"], slug, task["state"]), pull_request=found)
        if task["state"] == "reported":
            fb_task.set_state(state, task, "checked", "proven by land")
        task["pull_request"] = dict(found, state="open", since=fb_common.stamp())
        fb_common.add_history(task, note)
    return dict({"task": slug, "state": "pull request open", "pull_request": task["pull_request"]}, **record)


def stop_for_pull_request(environment, slug):
    """The boat is stopped while the pull request is open: a fix goes back to it (fb_boat.py resume). Never makes the landing look failed."""
    os.environ.update(environment)
    try:
        boat = boat_of_task(fb_common.load(), slug)
        return {"stopped": fb_boat.stop_boat(boat["name"])["name"]} if boat else {"stopped": None}
    except Exception as error:   # noqa: BLE001
        return {"error": "the boat was not stopped: %s; run fb_boat.py stop" % fb_common.scrub(str(error))[:200]}


def sweep_project(slug, base=None):
    """The finished worktrees of the task's project go (fc_sweep.py), as after a landing on the laptop. Never makes the landing look failed."""
    try:
        state = fb_common.load()
        task = fb_common.find_task(state, slug)
        path = state["projects"][task["project"]]["path"]
        if base is None:
            base = next((boat["work"]["base"] for boat in reversed(state["boats"]) if (boat.get("work") or {}).get("branch") == "fb/" + slug), None)
        import fc_sweep
        return fc_sweep.safely(path, base=base)
    except Exception as error:   # noqa: BLE001
        return {"command": "sweep", "error": fb_common.scrub(str(error))[:200], "line": "Worktrees: not swept: %s." % fb_common.scrub(str(error))[:200]}


# ---------------------------------------------------------------- command line

def order_cost(slug):
    """What the order cost when slug was its last open task, else None. The landing is done: nothing here may make it look failed."""
    try:
        import fb_money
        return fb_money.end_of_order(fb_common.load(), slug)
    except Exception:   # noqa: BLE001
        return None


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise FirstboatError(BAD_INPUT, message)


def stopped(_number, _frame):
    raise KeyboardInterrupt


def main(argv=None):
    parser = Parser(description="Prove a fetched task on the newest base, and land it.", epilog="More: the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("files").add_argument("--task", required=True)
    sub.add_parser("look", help="ask gh what became of the open pull requests").add_argument("--task")
    for name in ("check", "land"):
        part = sub.add_parser(name)
        part.add_argument("--task", required=True)
        part.add_argument("--on", choices=("boat", "laptop"), default="boat",
                          help="where the proof runs: on the task's boat (default; land then runs nothing) or on this laptop, when the owner asks")
        part.add_argument("--proof", action="append", default=[],
                          help="a command without shell operators; may be repeated. With the glendonize harness it may be left out (fb_harness.py)")
        part.add_argument("--link", action="append", default=[], help="an ignored folder of the main checkout, such as node_modules")
        part.add_argument("--timeout", type=float, default=900, help="seconds for each proof (default 900)")
        part.add_argument("--returns", action="append", default=[], metavar="COMMIT",
                          help="a commit under would_return that may come back, on the owner's word; may be repeated")
        if name == "land":
            part.add_argument("--words", required=True, help="the owner's yes, in the owner's words")
            part.add_argument("--commit", required=True, help="the task's commit the owner said yes to: \"tip\" in the output of check")
    args = parser.parse_args(argv)
    fc_lease_lib.guard_command("fb_land.py", args.command)
    if args.command != "files":
        fb_common.refuse_at_night("fb_land.py " + args.command)
        fb_common.refuse_second_session("fb_land.py " + args.command)
    whole = dict(os.environ)
    if args.command == "files":
        hold_back()
        fb_common.emit(dict({"ok": True}, **files_of(args.task)))
        return 0
    if args.command == "look":
        rows, landed = fb_pull.look(args.task)
        record = {"pull_requests": rows, "parent": fb_task.tell_parent(landed)}
        if landed:
            record["cleaned"] = tidy_up(whole)   # a merged pull request: its boat goes as after a landing
            record["swept"] = sweep_project(landed[-1])
            record["order_cost"] = order_cost(landed[-1])
        fb_common.emit(dict({"ok": True}, **{key: value for key, value in record.items() if value is not None}))
        return 0
    on_boat = args.on == "boat"
    held_back = [] if on_boat else hold_back()   # the boat program needs its own environment; nothing from a boat runs here
    if not 0 < args.timeout < 1000000:
        raise FirstboatError(BAD_INPUT, "--timeout is a number of seconds above 0")
    for line in args.proof:
        split_proof(line)
    if on_boat and args.link:
        raise FirstboatError(BAD_INPUT, "--link is for a proof on the laptop (--on laptop); a boat's clean copy has only committed files")
    if not on_boat:
        check_installs(args.proof, args.link)
    if not all(re.fullmatch(r"[0-9a-fA-F]{7,64}", name) for name in args.returns):
        raise FirstboatError(BAD_INPUT, "--returns takes a commit under would_return, at least 7 characters of it")
    for name in ("SIGTERM", "SIGBREAK"):   # so that the temporary worktree is removed then too; SIGBREAK: Ctrl-Break on Windows
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stopped)
    try:
        if on_boat:
            if args.command == "check":
                record = check_on_boat(args.task, args.proof, args.timeout, args.returns)
            else:
                record = land_on_boat(args.task, args.proof, args.words, args.commit, args.returns, whole)
        elif args.command == "check":
            record = check(args.task, args.proof, args.link, args.timeout, args.returns)
        else:
            record = land(args.task, args.proof, args.link, args.timeout, args.words, args.commit, args.returns, whole)
    except FirstboatError as error:
        if "output" in error.extra and held_back:
            error.extra["held_back"] = held_back
        raise
    except KeyboardInterrupt as stop:
        refuse("stopped before the end; run %s again" % args.command, **getattr(stop, "extra", {}))
    parent = fb_task.tell_parent([args.task])
    if parent:
        record["parent"] = parent
    if args.command == "land" and record.get("pull_request"):
        record["boat"] = stop_for_pull_request(whole, args.task)
    elif args.command == "land":
        record["cleaned"] = tidy_up(whole)
        record["swept"] = sweep_project(args.task, record.get("base"))
        ended = order_cost(args.task)
        if ended:
            record["order_cost"] = ended   # the last task of the order: firstboat says it in one line
    fb_common.emit(dict({"ok": True}, **record))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
