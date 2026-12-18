"""PreToolUse hook for Read, Grep and Glob: denies a file tool call that would read a folder
this repo keeps private (customer data, proprietary documents, anything the rules say must not
reach this session), so the step goes to whoever may read it instead.

PROTECTED_FOLDERS lists them, relative to the repo root, as tuples of folder names. Name each one in
.gitignore too: the Grep tool skips what .gitignore names, and this hook counts on it.
PROTECTED_SUFFIXES (default none) also denies an untracked file of that type anywhere in the repo
(e.g. ".pdf" for report files); a file git tracks passes.

The private folders of this checkout, the main one and every other worktree count as inside the
repo and are denied. A path outside the repo (~/.claude/skills, a temp folder, another project) is
not, whatever its folders are called: an earlier version matched folder names anywhere in a path and
blocked `ls -R` and `grep` on a skills folder (seen 2026-11-26). A path is judged as written and with
symlinks and junctions followed, and on Windows also in its other spellings (an admin share, a
verbatim path, Git Bash's /c/..., a trailing dot, a file stream).

A Grep's `pattern` is the regex searched for, not a path, so only a Glob's `pattern` is checked,
below the call's `path`. For a Grep's `glob` see private_grep_glob.
ALLOWED_ENV names an environment variable whose value "1" turns the hook off, for the one tool that
is cleared to read these folders (leave it empty to have none).

The shell side, a recursive search over those folders, stays with guard_paid_run.py, which
imports reaches_protected from here. Unreadable input passes, and a crash in the decision denies.
"""

import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PATH_KEYS = ("file_path", "path", "notebook_path")
PROTECTED_FOLDERS = (("private_data",),)
PROTECTED_SUFFIXES = ()
ALLOWED_ENV = ""
WILDCARDS = ("*", "?", "[")
BRACES = re.compile(r"\{([^{}]*)\}")
MOST_OPTIONS = 64
FILE_TYPE = re.compile(r"\.[a-z0-9_]+$")
THIS_MACHINE = "localhost|127\\.0\\.0\\.1|" + re.escape(
    os.environ.get("COMPUTERNAME") or "localhost"
)
LOCAL_SHARE = re.compile(
    r"^[\\/]{2}(?:[?.][\\/]UNC[\\/])?(?:" + THIS_MACHINE + r")[\\/]([a-z])\$", re.IGNORECASE
)
VERBATIM = re.compile(r"^[\\/]{2}[?.][\\/](?=[a-z]:)", re.IGNORECASE)
MSYS_DRIVE = re.compile(r"^/([a-z])(?=/)", re.IGNORECASE)


def plain_spelling(path):
    """The path without the blanks around it, which the tools trim, and on Windows with a verbatim
    path, this machine's admin share and Git Bash's `/c/...` written as `C:/...`."""
    path = path.replace("\ufeff", " ").strip()
    if os.name != "nt":
        return path
    path = LOCAL_SHARE.sub(r"\1:", path)
    path = VERBATIM.sub("", path)
    return MSYS_DRIVE.sub(r"\1:", path)


def plain_name(part):
    """Windows drops trailing dots and spaces, and `name::$DATA` or `name:stream` opens `name`."""
    if os.name == "nt":
        part = part.split(":")[0].rstrip(". ") or part
    return part.lower()


def common_git_dir(root):
    """The .git folder a checkout shares with its worktrees, or None when `root` is no checkout."""
    entry = os.path.join(root, ".git")
    if os.path.isdir(entry):
        return os.path.normcase(os.path.realpath(entry))
    try:
        text = Path(entry).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    if not text.startswith("gitdir:"):
        return None
    folder = os.path.join(root, text[len("gitdir:") :].strip())
    return os.path.normcase(os.path.realpath(os.path.join(folder, "..", "..")))


def checkout_of(path):
    """The root of the checkout of this repo that holds `path`: this one, the main one or another
    worktree. The private folders of each hold the same private content."""
    own = os.path.realpath(str(REPO_ROOT))
    common = common_git_dir(own)
    folder = path
    while True:
        if os.path.normcase(folder) == os.path.normcase(own):
            return own
        if common is not None and common_git_dir(folder) == common:
            return folder
        above = os.path.dirname(folder)
        if above == folder:
            return None
        folder = above


def spellings_of(path):
    """The absolute path as written and with links followed."""
    joined = os.path.join(os.getcwd(), os.path.expanduser(plain_spelling(path)))
    spellings = [os.path.abspath(joined)]
    try:
        spellings.append(plain_spelling(os.path.realpath(joined)))
    except (OSError, ValueError):
        pass
    return spellings


def places(path):
    """The lower-cased folder names of `path` below its checkout, as written and with links
    followed; empty when both lie outside the repo."""
    found = []
    for spelling in spellings_of(path):
        root = checkout_of(spelling)
        if root is None:
            continue
        parts = []
        for part in os.path.relpath(spelling, root).replace("\\", "/").split("/"):
            if part not in ("", "."):
                parts.append(plain_name(part))
        if parts not in found:
            found.append(parts)
    return found


def part_matches(part, name):
    return fnmatch.fnmatch(part, name.lower()) or fnmatch.fnmatch(name.lower(), part)


def inside(path, folders):
    for parts in places(path):
        for folder in folders:
            if len(parts) < len(folder):
                continue
            matched = True
            for index, name in enumerate(folder):
                if not part_matches(parts[index], name):
                    matched = False
            if matched:
                return True
    return False


def reaches_protected(path):
    """True when a search that walks `path` recursively would read a protected folder: the path
    is inside one, or is a folder above one (the repo root, a parent)."""
    for parts in places(path):
        for folder in PROTECTED_FOLDERS:
            matched = True
            for index in range(min(len(parts), len(folder))):
                if not part_matches(parts[index], folder[index]):
                    matched = False
            if matched:
                return True
    return False


def holds_a_checkout(path):
    """Whether `path` is a folder above this checkout or above the main one."""
    joined = os.path.join(os.getcwd(), os.path.expanduser(plain_spelling(path)))
    above = os.path.normcase(os.path.realpath(joined)).rstrip("\\/") + os.sep
    root = os.path.realpath(str(REPO_ROOT))
    return (os.path.normcase(root) + os.sep).startswith(above) or (
        common_git_dir(root) or ""
    ).startswith(above)


def tracked(path):
    for wildcard in WILDCARDS:
        if wildcard in path:
            return False
    if not places(path):
        return False
    done = subprocess.run(
        [
            "git",
            "--literal-pathspecs",
            "-C",
            str(REPO_ROOT),
            "ls-files",
            "--error-unmatch",
            os.path.join(os.getcwd(), os.path.expanduser(plain_spelling(path))),
        ],
        capture_output=True,
        text=True,
    )
    return done.returncode == 0


def has_suffix(path, suffixes):
    """Whether the path as written, or the file it resolves to, ends in one of `suffixes`."""
    names = [plain_spelling(path).lower().rstrip(". ")]
    for parts in places(path):
        if parts:
            names.append(parts[-1])
    for name in names:
        if name.endswith(suffixes):
            return True
    return False


def is_private(path):
    if inside(path, PROTECTED_FOLDERS):
        return True
    if PROTECTED_SUFFIXES and has_suffix(path, PROTECTED_SUFFIXES):
        if places(path) and not tracked(path):
            return True
    return False


def expand_braces(glob):
    """Every option of a glob with braces, or None when there are more than MOST_OPTIONS."""
    done = []
    waiting = [glob]
    while waiting:
        if len(done) + len(waiting) > MOST_OPTIONS:
            return None
        current = waiting.pop()
        found = BRACES.search(current)
        if found is None:
            done.append(current)
            continue
        for option in found.group(1).split(","):
            waiting.append(current[: found.start()] + option + current[found.end() :])
    return done


def climbs_after_wildcard(glob):
    """`**/../../private_data`: a wildcard can stand for no folder, so where `..` then leads is open."""
    wild = False
    for part in glob.replace("\\", "/").split("/"):
        if part == ".." and wild:
            return True
        for wildcard in WILDCARDS:
            if wildcard in part:
                wild = True
    return False


def private_pattern(pattern, base):
    """Whether a Glob `pattern` below `base` can name a private file."""
    options = expand_braces(pattern.replace("[^", "[!"))
    if options is None:
        return True
    for option in options:
        for spelling in {option, option.replace("\\", "")}:
            joined = os.path.join(
                os.path.expanduser(plain_spelling(base)), plain_spelling(spelling)
            )
            if is_private(joined):
                return True
            if climbs_after_wildcard(spelling) and (places(base) or places(joined)):
                return True
    return False


def private_grep_glob(value, base):
    """Whether a Grep `glob` can open a private file. ripgrep walks `path` only, but a positive
    glob overrules .gitignore for every file and folder it matches, below `path` or below the
    working directory. So where the walk can meet a private folder, each glob has to end in a
    plain file type: such a glob opens no ignored folder. A glob that starts with a private
    folder's name, or can match a type of PROTECTED_SUFFIXES, is denied too. A `!` glob only
    excludes."""
    near = reaches_protected(base) or holds_a_checkout(base)
    for parts in places(base):
        if parts in ([".claude"], [".claude", "worktrees"]):
            near = True
    if not near and not places(base):
        return False
    options = expand_braces(value.lower().replace("\ufeff", " "))
    if options is None:
        return True
    for option in options:
        for glob in re.split(r"[\s,]+", option):
            if not glob or glob.startswith("!"):
                continue
            if ".." in glob.split("/"):
                return True
            name = glob.split("/")[-1]
            if PROTECTED_SUFFIXES and name.endswith(PROTECTED_SUFFIXES):
                return True
            first = glob.lstrip("/").split("/")[0]
            if "/" in glob.lstrip("/") and not any(mark in first for mark in WILDCARDS):
                if is_private(os.path.join(os.path.expanduser(plain_spelling(base)), first)):
                    return True
            if near and ("[" in glob or "\\" in glob or FILE_TYPE.search(name) is None):
                return True
            ending = name.split(".")[-1]
            for suffix in PROTECTED_SUFFIXES:
                if "." in name and fnmatch.fnmatch(suffix.lstrip("."), ending):
                    return True
    return False


SEARCH_ADVICE = {
    "Glob": "Set `path` to a folder that is not private, or start the pattern with a folder "
    "name, such as tests/**/*.json. ",
    "Grep": "A Grep is let through when its `path` is a folder of code or its glob ends in a "
    "file type such as *.json. ",
}


def reason_for(value, tool_name=""):
    return (
        f"Private: `{value}` is in, or may reach, what this repo keeps out of this session "
        "(PROTECTED_FOLDERS and PROTECTED_SUFFIXES in .claude/hooks/guard_private_paths.py). "
        + SEARCH_ADVICE.get(tool_name, "")
        + "Do not work around this: tell the user in one message starting with 'Private:' what to "
        "check and what answer you need back, and go on with the work that does not depend on it."
    )


def decision(tool_input, tool_name=""):
    if ALLOWED_ENV and os.environ.get(ALLOWED_ENV) == "1":
        return None
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value and is_private(value):
            return "deny", reason_for(value, tool_name)
    base = tool_input.get("path")
    if not isinstance(base, str) or not base.strip():
        base = "."
    pattern = tool_input.get("pattern")
    if tool_name == "Glob" and isinstance(pattern, str) and private_pattern(pattern, base):
        return "deny", reason_for(pattern, tool_name)
    glob = tool_input.get("glob")
    if not isinstance(glob, str):
        glob = ""
    if private_grep_glob(glob, base):
        return "deny", reason_for(glob, tool_name)
    return None


def main():
    try:
        call = json.load(sys.stdin)
        tool_input = call["tool_input"]
        tool_name = call.get("tool_name") or ""
    except Exception:
        return 0
    try:
        result = decision(tool_input, tool_name)
    except Exception as error:
        result = (
            "deny",
            f"Private: the protected-folder hook failed while deciding ({error!r}); fix "
            ".claude/hooks/guard_private_paths.py before reading this path.",
        )
    if result is None:
        return 0
    verdict, reason = result
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": verdict,
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
