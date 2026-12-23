#!/usr/bin/env python3
# Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""fc_claude_trust.py - pre-register Claude Code's workspace trust for the folder a claude launch is about to start in.
Translated from firstmate's bin/fm-claude-trust.sh; the two lab-home names come from its bin/fm-gate-refuse-lib.sh.

  python fc_claude_trust.py <worktree> <project>
  python fc_claude_trust.py --secondmate-home <home> <id>
  python fc_claude_trust.py --lab-home <home>

  <worktree>  the isolated task worktree this spawn launches into
  <project>   the primary checkout that worktree belongs to
  <home>      the seeded secondmate home this spawn launches into
  <id>        the secondmate id that home must already be marked for
  --lab-home  a disposable lab home

Prints one line naming what it registered; refuses loudly on anything else.
Exit codes: 0 registered, 1 refused (nothing registered), 2 usage.

WHY THIS EXISTS. Claude Code gates a folder it has never seen behind an
interactive workspace-trust dialog. Every fresh task worktree hits it, and the
launched session waits there before it ever reads its brief. The dialog renders
with the cursor on "No, exit", so it must never be answered with a key.
Registering the trust before launch is the only control that reaches an
interactive terminal.

TWO PROJECT ENTRIES IN WORKTREE MODE, NOT ONE. Claude Code's trust check reads
the project-root entry first and falls back to a walk from the worktree upward.
Its separate "Allow external CLAUDE.md file imports?" check has no such
fallback: it reads ONLY the project-root entry, and for a linked worktree that
root is the PRIMARY CHECKOUT. So the trust flag is registered on both entries.
The two external-imports flags land on them only when the project entry already
carries standing consent: they are a CONSENT grant, which this script is not
allowed to manufacture. Without it trust still registers and the import dialog
is left exactly as undecided as it was.

THAT PROJECT ENTRY IS ALSO THE USER'S OWN INTERACTIVE CONFIG. When it carries
hasClaudeMdExternalIncludesApproved false WITH
hasClaudeMdExternalIncludesWarningShown true, the pair Claude Code writes on an
explicit "No, disable", the whole registration refuses rather than flipping it.
Approved false with WarningShown false or absent means "never asked" and is
treated like an absent flag.

THE SCOPE TEST IS THE SAFETY PROPERTY, and it is STRUCTURAL rather than a path
policy. In worktree mode <worktree> must be a LINKED git worktree, with its own
git dir, sharing <project>'s common dir, whose top level is exactly the resolved
argument. Git is the ground truth: a primary checkout, a worktree of another
repo, a subdirectory, a plain directory and a home directory are each refused.
When <project> is itself a linked worktree, its primary checkout is derived from
the common dir and verified, never assumed.

In secondmate-home mode the evidence is THE SEED: a .fm-secondmate-home marker
that is a regular file of this user, never a symlink, naming exactly the <id>;
AGENTS.md and bin/; and data, state, config and projects inside the home when
they exist. In lab-home mode it is the .fm-lab-home marker with its token,
AGENTS.md and bin/, and a primary git checkout whose top level is the argument.
Both are trust-only: the import flags are never written there.

Only the launching user's own store is written, ${CLAUDE_CONFIG_DIR:-$HOME}/.claude.json,
which must be a regular file of this user. Every unrelated key and project entry
is preserved, and all entries land in one atomic replacement. No login is read
out of it, printed or written anywhere else.

Python 3, standard library only; Windows, macOS, Linux.
"""

import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time

GIT_TIMEOUT_S = 30
FM_GATE_LAB_MARKER = ".fm-lab-home"
FM_GATE_LAB_TOKEN = "fm-lab-home v1"
TRUST_FLAG = "hasTrustDialogAccepted"
IMPORT_FLAGS = ("hasClaudeMdExternalIncludesApproved", "hasClaudeMdExternalIncludesWarningShown")
SCOPE_NOUNS = {"worktree": "task worktree", "secondmate-home": "secondmate home", "lab-home": "lab home"}
USAGE = """usage: fc_claude_trust.py <worktree> <project>
       fc_claude_trust.py --secondmate-home <home> <id>
       fc_claude_trust.py --lab-home <home>"""

# Path resolution must answer from the filesystem, never from the caller's
# environment, because the refusals below are the safety property. An inherited
# GIT_DIR with GIT_WORK_TREE makes a primary checkout report a linked worktree's
# git dir, and git exports GIT_DIR into every hook environment. The whole class
# is left out of every git call.
GIT_OVERRIDES = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_INDEX_FILE",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CEILING_DIRECTORIES", "GIT_NAMESPACE",
    "GIT_DISCOVERY_ACROSS_FILESYSTEM", "GIT_CONFIG", "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_COUNT",
)


class Refused(Exception):
    """Nothing was registered; the text says why."""


def refuse(reason):
    raise Refused("refusing to pre-register Claude trust: " + reason)


# ------------------------------------------------------------ files and git


def real_dir(path):
    """The fully resolved path of a directory that can be entered, or None."""
    try:
        real = os.path.realpath(path) if path else None
    except (OSError, ValueError):
        return None
    return real if real and os.path.isdir(real) and os.access(real, os.X_OK) else None


def owned(path):
    """Is the file this user's? Windows has no uid to compare: there a file counts as owned."""
    return not hasattr(os, "getuid") or os.stat(path).st_uid == os.getuid()


def git(folder, *args):
    """The stripped stdout of git in the folder, or None when git failed."""
    env = {key: value for key, value in os.environ.items() if key not in GIT_OVERRIDES}
    try:
        done = subprocess.run(["git", "-C", folder] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=GIT_TIMEOUT_S, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return os.fsdecode(done.stdout).rstrip("\r\n") if done.returncode == 0 else None


def git_dir_of(folder):
    """The resolved git dir of a checkout, or None."""
    return real_dir(git(folder, "rev-parse", "--absolute-git-dir"))


def common_dir_of(folder):
    """The resolved common dir of a git worktree, or None. --git-common-dir can be relative, so it is resolved from the folder."""
    common = git(folder, "rev-parse", "--git-common-dir")
    return real_dir(os.path.join(folder, common)) if common else None


# -------------------------------------------------------------- scope tests


def check_worktree(target, project):
    """Refuse anything but a linked worktree of the project. Returns the project's primary checkout."""
    top = git(target, "rev-parse", "--show-toplevel")
    if not top:
        refuse("'%s' is not inside a git repository" % target)
    top_real = real_dir(top)
    if top_real != target:
        refuse("'%s' is not a worktree root (its root is '%s')" % (target, top_real or "unresolvable"))
    git_dir = git_dir_of(target)
    if not git_dir:
        refuse("'%s' has no resolvable git directory" % target)
    common = common_dir_of(target)
    if not common:
        refuse("'%s' has no resolvable git common directory" % target)
    if git_dir == common:
        refuse("'%s' is a primary checkout, not an isolated worktree" % target)

    project_common = common_dir_of(project)
    if not project_common:
        refuse("project '%s' is not inside a git repository" % project)
    if common != project_common:
        refuse("'%s' is not a worktree of project '%s'" % (target, project))

    # The external-imports flags must land on the primary checkout, whose own git
    # dir equals the common dir: that is the path Claude Code collapses every
    # linked worktree to. A project that is itself a linked worktree is resolved
    # to it, and the candidate is verified by the same definition.
    project_git_dir = git_dir_of(project)
    if not project_git_dir:
        refuse("project '%s' has no resolvable git directory" % project)
    if project_git_dir == project_common:
        return project
    canonical = real_dir(os.path.dirname(project_common))
    if not canonical or git_dir_of(canonical) != project_common:
        refuse("project '%s' is a linked worktree whose primary checkout could not be resolved" % project)
    return canonical


def check_instance_files(target):
    if not os.path.isfile(os.path.join(target, "AGENTS.md")):
        refuse("'%s' has no AGENTS.md, so it is not a firstmate home" % target)
    if not os.path.isdir(os.path.join(target, "bin")):
        refuse("'%s' has no bin/, so it is not a firstmate home" % target)


def read_marker(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def check_lab_home(target):
    marker = os.path.join(target, FM_GATE_LAB_MARKER)
    if os.path.islink(marker):
        refuse("'%s' is a symlink; a lab home carries the marker as a regular file" % marker)
    if not (os.path.isfile(marker) and owned(marker) and read_marker(marker).split("\n")[0] == FM_GATE_LAB_TOKEN):
        refuse("'%s' carries no lab-home marker owned by this user, so it is not a disposable lab home" % target)
    check_instance_files(target)
    if real_dir(git(target, "rev-parse", "--show-toplevel")) != target:
        refuse("'%s' is not the top level of a git checkout" % target)
    git_dir = git_dir_of(target)
    if not git_dir or git_dir != common_dir_of(target):
        refuse("'%s' is a linked worktree, not the primary checkout a lab primary launches in" % target)


def check_secondmate_home(target, sub_id):
    """The seed evidence, in the order that names the most useful reason first. The marker is judged as a file rather than as
    a value: a symlink is refused, because a link is a way to make some other file's bytes stand in for the seed."""
    if not sub_id:
        refuse("no secondmate id was supplied, so '%s' cannot be matched against its seed marker" % target)
    marker = os.path.join(target, ".fm-secondmate-home")
    if os.path.islink(marker):
        refuse("'%s' is a symlink; a seeded secondmate home carries the marker as a regular file" % marker)
    if not os.path.isfile(marker):
        refuse("'%s' carries no .fm-secondmate-home marker, so it is not a seeded secondmate home" % target)
    if not owned(marker):
        refuse("'%s' is not owned by this user" % marker)
    marker_id = read_marker(marker).rstrip("\n")
    if marker_id != sub_id:
        refuse("'%s' is marked for secondmate '%s', not '%s'" % (target, marker_id or "unknown", sub_id))
    check_instance_files(target)
    for name in ("data", "state", "config", "projects"):
        folder = os.path.join(target, name)
        if os.path.islink(folder) and not os.path.exists(folder):
            refuse("'%s' is a broken symlink, so this home's %s directory cannot be shown to stay inside it" % (folder, name))
        if not os.path.exists(folder):
            continue
        if not os.path.isdir(folder):
            refuse("'%s' is not a directory, so '%s' is not a seeded secondmate home" % (folder, target))
        real = real_dir(folder)
        if not real:
            refuse("'%s' cannot be resolved" % folder)
        if not real.startswith(target + os.sep):
            refuse("'%s' resolves to '%s', outside the home, so '%s' is not a safe secondmate home" % (folder, real, target))


# ---------------------------------------------------------------- the store


def config_dir():
    """(folder of the user's .claude.json, home folder or None), both resolved. The first is made when it is missing, as claude does."""
    named = os.environ.get("CLAUDE_CONFIG_DIR") or ""
    home = os.environ.get("USERPROFILE" if os.name == "nt" else "HOME") or ""
    folder = named or home
    if not folder:
        refuse("neither CLAUDE_CONFIG_DIR nor HOME is set, so the store cannot be located")
    # A relative value resolves against this process's folder here but against the
    # worker's own at the launch, so the two sides could name different stores.
    if named and not os.path.isabs(named):
        refuse("CLAUDE_CONFIG_DIR '%s' is a relative path, so the store the worker reads cannot be guaranteed to be the one written here; "
               "set it to an absolute path" % named)
    real = real_dir(folder)
    if not real:
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass
        real = real_dir(folder)
    if not real:
        refuse("Claude config directory '%s' does not exist and could not be created" % folder)
    return real, real_dir(home)


def store_path(folder):
    """The user's .claude.json. A symlink is followed to its final target, which is judged and written, so the link stays in place."""
    store = os.path.join(folder, ".claude.json")
    if os.path.islink(store):
        if not os.path.exists(store):
            refuse("'%s' is a symlink whose target cannot be resolved" % store)
        store = os.path.realpath(store)
    if os.path.exists(store):
        if not stat.S_ISREG(os.stat(store).st_mode):
            refuse("'%s' is not a regular file" % store)
        if not owned(store):
            refuse("'%s' is not owned by this user" % store)
        if not os.access(store, os.W_OK):
            refuse("'%s' is not writable" % store)
    return store


class StoreError(Exception):
    pass


def store_key(path):
    """The key of a folder under "projects". Claude Code writes forward slashes on Windows too."""
    return path.replace("\\", "/") if os.name == "nt" else path


def read_store(store):
    try:
        with open(store, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def fingerprint(raw):
    return "absent" if raw is None else hashlib.sha256(raw).hexdigest()


def not_json(word):
    raise ValueError("%s is not JSON" % word)


def dump(root):
    """Two-space pretty-printed, because that is the format Claude Code itself writes; half of a surrogate pair stays escaped."""
    text = json.dumps(root, indent=2, ensure_ascii=False, allow_nan=False)
    return (re.sub("[\ud800-\udfff]", lambda found: "\\u%04x" % ord(found.group()), text) + "\n").encode("utf-8")


def set_flags(projects, key, flags):
    entry = projects.get(key)
    if not isinstance(entry, dict):
        entry = projects[key] = {}
    for flag in flags:
        entry[flag] = True


def flags_landed(projects, key, flags):
    entry = projects.get(key) if isinstance(projects, dict) else None
    return isinstance(entry, dict) and all(entry.get(flag) is True for flag in flags)


def replace_unless_moved(tmp, store, before):
    """Rename tmp over the store unless the store changed since it was read. On Windows a reader can hold the file for a moment."""
    for attempt in range(10):
        if fingerprint(read_store(store)) != before:
            return False
        try:
            os.replace(tmp, store)
            return True
        except PermissionError:
            if os.name != "nt" or attempt == 9:
                raise
            time.sleep(0.1)


def attempt_write(store, mode, target, project):
    """One read-modify-write with a readback: recorded, moved (the store changed meanwhile) or dropped (the flags did not stay)."""
    original = read_store(store)
    root = {}
    if original is not None:
        raw = original.decode("utf-8")
        if raw.strip():
            root = json.loads(raw, parse_constant=not_json)
            if not isinstance(root, dict):
                raise StoreError("%s is not a JSON object" % store)
    projects = root.setdefault("projects", {})
    if not isinstance(projects, dict):
        raise StoreError('%s has a non-object "projects" value' % store)
    flags, keys = [TRUST_FLAG], [target]
    if mode == "worktree":
        entry = projects.get(project)
        entry = entry if isinstance(entry, dict) else {}
        approved, shown = (entry.get(flag) for flag in IMPORT_FLAGS)
        if approved is False and shown is True:
            raise StoreError(
                "project entry for %s in %s already declined external CLAUDE.md imports; refusing to override that consent. To recover, "
                "remove hasClaudeMdExternalIncludesApproved and hasClaudeMdExternalIncludesWarningShown from that project entry and approve "
                "the imports dialog interactively once" % (project, store))
        if approved is True:
            flags += IMPORT_FLAGS
        keys.append(project)
    for key in keys:
        set_flags(projects, key, flags)
    # Unpredictable name plus an exclusive create: a predictable path could be
    # pre-created as a symlink that a plain write would follow.
    tmp = os.path.join(os.path.dirname(store), ".claude.json.fm-trust.%d.%s" % (os.getpid(), secrets.token_hex(8)))
    data = dump(root)
    handle = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    renamed = False
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        renamed = replace_unless_moved(tmp, store, fingerprint(original))
    finally:
        if not renamed:
            try:
                os.remove(tmp)
            except FileNotFoundError:
                pass
    if not renamed:
        return "moved"
    back = json.loads((read_store(store) or b"").decode("utf-8"))
    return "recorded" if all(flags_landed(back.get("projects"), key, flags) for key in keys) else "dropped"


def record(store, mode, target, project):
    """Read-modify-write, then read back and confirm. Running claude sessions write this same file, so the bytes read are
    fingerprinted and checked again right before the rename: a store that moved is not overwritten, the whole step is retried
    once, and a second move refuses. That narrows the window; it does not close it. A flag that a running session's own
    rewrite dropped is caught by the readback."""
    for attempt in range(3):
        result = attempt_write(store, mode, target, project)
        if result == "recorded":
            return
        if result == "moved" and attempt >= 1:
            raise StoreError("%s was modified while trust was being recorded; refusing to overwrite it" % store)
    raise StoreError("%s did not retain trust for %s%s after 3 attempts" % (store, target, " and " + project if project else ""))


# ------------------------------------------------------------------ actions


def register(mode, target_arg, project_arg=None, sub_id=None):
    """Register the folder a claude launch starts in. Returns (folder, primary checkout or None); raises Refused."""
    noun = SCOPE_NOUNS[mode]
    target = real_dir(target_arg)
    if not target:
        refuse("%s '%s' is not an accessible directory" % (noun, target_arg))
    project = None
    if mode == "worktree":
        project = real_dir(project_arg)
        if not project:
            refuse("project '%s' is not an accessible directory" % project_arg)
    config, home = config_dir()

    # The filesystem root, a home directory and the config directory are never
    # something this registers. Checked first so the refusal names the real reason.
    if os.path.dirname(target) == target:
        refuse("'%s' is the filesystem root, not a %s" % (target, noun))
    if target == config:
        refuse("'%s' is the Claude config directory, not a %s" % (target, noun))
    if home and target == home:
        refuse("'%s' is the home directory, not a %s" % (target, noun))

    if mode == "worktree":
        project = check_worktree(target, project)
    elif mode == "lab-home":
        check_lab_home(target)
    else:
        check_secondmate_home(target, sub_id)

    store = store_path(config)
    try:
        record(store, mode, store_key(target), project and store_key(project))
    except (StoreError, OSError, ValueError, RecursionError) as error:
        also = " and project '%s'" % project if project else ""
        refuse("could not record trust for '%s'%s in '%s': %s" % (target, also, store, error))
    return target, project


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 3 and args[0] == "--secondmate-home":
        call = ("secondmate-home", args[1], None, args[2])
    elif len(args) == 2 and args[0] == "--lab-home":
        call = ("lab-home", args[1])
    elif len(args) == 2 and args[0] not in ("", "-h", "--help", "--secondmate-home"):
        call = ("worktree", args[0], args[1])
    else:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        target, project = register(*call)
    except Refused as error:
        print("error: %s" % error, file=sys.stderr)
        return 1
    print("trusted: %s" % target)
    if project:
        print("trusted (project root): %s" % project)
    return 0


if __name__ == "__main__":
    sys.exit(main())
