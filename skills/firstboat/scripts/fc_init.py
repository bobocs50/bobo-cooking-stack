#!/usr/bin/env python3
"""fc_init.py - set a repo up for a crew in one call.

  python fc_init.py --repo <root> --first-mate <name> [--first-mate-ref <ref>]
                    [--crew local|global] [--launch-up-to <N>]
                    [--mode local-only|direct-PR] [--yolo on|off] [--base <branch>]
                    [--branch-prefix <p>] [--merge-method squash|merge|rebase]
                    [--launch-mode <mode>] [--fresh-at <n>] [--fresh-hard <n>]
                    [--wait-cap <minutes>] [--validate <command> ...] [--ship-command <command>]

It makes, in <root>/.firstclaude/, whatever is not there yet:
  - crew.md in the shape of SKILL.md step 1.7: "# Crew" with the line
    "First mate: <name> [<ref>]", then empty Tasks and Backlog tables and
    "# History". With --crew local (a first mate of this repo alone) the Crew
    table and "Launch up to <N>" (default 0) stand under the First mate line;
    with --crew global they do not, because the one crew across all projects
    lives in <config dir>/firstclaude/crew.md (fc_crew.py). Without --crew:
    global when the repo is in the project registry (fc_projects.py) or that
    global crew file exists, else local.
  - config.md, the Config table of landing.md step 2, every key from its option
    or its default (fc_config.py names them and checks each value). mode
    defaults to local-only when `git remote` prints nothing; with a remote it
    has to be given, because landing.md step 2 asks the user. base defaults to
    the branch the main checkout is on.
  - decisions.md: the empty table of ahoy.md step 5.
  - the folders briefs/ and reports/.
and adds the line ".firstclaude/" to the repo's info/exclude (in the folder
`git rev-parse --git-common-dir` names) unless git already ignores the folder.
It never touches .gitignore.

It never overwrites a file. Run on a repo that is set up, it changes nothing and
says so; the config options are then not applied (the reply lists them: change
a key with fc_config.py set). One exception, the restart of SKILL.md step 8:
--first-mate on an existing crew.md rewrites only its "First mate:" line in
the Crew part (under "# Crew", or before the first heading or table of a file
without that heading), or puts one there; a look-alike line elsewhere, such as
under History, is left alone. Every other line stays byte for byte.

Prints one JSON line: what each file is now ("created", "kept", "first mate
updated"), whether info/exclude changed, and "changed".

Exit codes:
  0  done
  2  bad input: not the root of a git checkout, a bad name, a value fc_config.py
     refuses, no --mode for a repo with a remote, no --base on a detached HEAD,
     no --first-mate for a repo without crew.md
  4  a file could not be written
  6  another writer held crew.md.lock for more than 2 s, so the First mate line was
     not rewritten; run the call again

Python 3, standard library only. It runs git only to read (rev-parse, remote,
branch, check-ignore) and never commits. A linked worktree is refused: the
crew's state lives in the main checkout.
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fc_config  # type: ignore[import-not-found]  # noqa: E402
import fc_fill  # type: ignore[import-not-found]  # noqa: E402
import fc_text  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_BAD_INPUT = 2
EXIT_FAILED = 4
EXIT_LOCKED = 6
SAFE_REF = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
FIRST_MATE = re.compile(r"^First mate:", re.IGNORECASE)
CONFIG_OPTIONS = ("mode", "yolo", "branch-prefix", "base", "merge-method", "launch-mode", "fresh-at", "fresh-hard", "wait-cap", "validate", "ship-command")
TASKS = ["# Tasks", "", "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|", "",
         "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "", "# History", ""]
CREW_TABLE = ["| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|"]
DECISIONS = ["# Decisions", "", "| Id | Asked | Task | Question | State | Answer | Closed |", "|---|---|---|---|---|---|---|", ""]


class InitError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def git(repo, *args):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        done = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as error:
        raise InitError(EXIT_FAILED, "git did not run: %s" % error)
    return done.returncode, done.stdout.decode("utf-8", "replace").strip()


def first_mate_line(name, ref):
    return "First mate: %s [%s]" % (name, ref) if ref else "First mate: %s" % name


def write_new(path, lines):
    """Write a file that does not exist yet; never replaces one, never leaves half of one.

    The text goes to a temp file beside it, which is then hard-linked to the path:
    the link appears whole or not at all, and refuses a path that exists. Where
    the file system has no hard links, Windows' rename, which also refuses an
    existing path, stands in.
    """
    if os.path.lexists(path):
        return False
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(lines).rstrip("\n") + "\n")
            try:
                os.link(tmp, path)
            except FileExistsError:
                return False
            except OSError:
                if os.name != "nt":
                    raise
                try:
                    os.rename(tmp, path)
                except FileExistsError:
                    return False
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    except OSError as error:
        raise InitError(EXIT_FAILED, "cannot write %s: %s" % (path, error))
    return True


@fc_text.one_writer(lambda path: path, lambda busy, text: InitError(EXIT_LOCKED if busy else EXIT_FAILED, text))
def replace_first_mate(path, line):
    """Rewrite only the First mate line of an existing crew.md. Returns True when it changed."""
    try:
        doc = fc_text.read(path)
    except fc_text.NotUtf8 as error:
        raise InitError(EXIT_FAILED, str(error))
    except OSError as error:
        raise InitError(EXIT_FAILED, "cannot read %s: %s" % (path, error))
    lines = list(doc.lines)
    heading = next((i for i, current in enumerate(lines) if current.strip().lstrip("#").strip().lower() == "crew" and current.strip().startswith("#")), None)
    start = 0 if heading is None else heading + 1
    found = None
    for index in range(start, len(lines)):
        stripped = lines[index].strip()
        if stripped.startswith("#") or (heading is None and stripped.startswith("|")):
            break
        if FIRST_MATE.match(stripped):
            found = index
            break
    if found is not None:
        if lines[found] == line:
            return False
        lines[found] = line
    elif heading is None:
        lines[0:0] = ["# Crew", "", line, ""]
    else:
        lines[heading + 1:heading + 1] = ["", line]
    try:
        fc_text.write(path, doc, lines)
    except OSError as error:
        raise InitError(EXIT_FAILED, "cannot write %s: %s" % (path, error))
    return True


def registered(repo):
    try:
        import fc_projects  # type: ignore[import-not-found]

        for project in fc_projects.read_projects():
            if fc_fill.same_path(project["path"], repo):
                return project["name"]
    except Exception:
        return None
    return None


def config_lines(repo, options):
    """The Config table from the options and the defaults; InitError for a value fc_config.py refuses."""
    values = {}
    for key in CONFIG_OPTIONS:
        given = options.get(key)
        if given is None or given == []:
            continue
        if key == "validate":
            values[key] = [fc_config.check_value(key, one) for one in given]
        else:
            values[key] = fc_config.check_value(key, given)
    if "mode" not in values:
        code, out = git(repo, "remote")
        if code == 0 and out.strip():
            raise InitError(EXIT_BAD_INPUT, "this repo has a remote (%s): ask the user for the landing mode (landing.md step 2) and pass --mode local-only or --mode direct-PR" % out.split()[0])
        values["mode"] = "local-only"
    if "base" not in values:
        code, out = git(repo, "branch", "--show-current")
        if code != 0 or not out:
            raise InitError(EXIT_BAD_INPUT, "the main checkout has no current branch (a detached HEAD): pass --base <branch>")
        values["base"] = fc_config.check_value("base", out)
    for key in ("yolo", "branch-prefix", "merge-method", "launch-mode", "fresh-at", "fresh-hard", "wait-cap"):
        values.setdefault(key, fc_config.KEYS[key]["default"])
    if int(values["fresh-at"]) >= int(values["fresh-hard"]):
        raise InitError(EXIT_BAD_INPUT, "fresh-at (%s) must stay below fresh-hard (%s)" % (values["fresh-at"], values["fresh-hard"]))
    lines = ["# Config", "", "| Key | Value |", "|---|---|"]
    for key in CONFIG_OPTIONS:
        if key == "validate":
            for one in values.get(key, []):
                lines.append("| validate | %s |" % one)
        elif key in values:
            lines.append("| %s | %s |" % (key, values[key]))
    return lines + [""], values


def exclude(repo):
    """'already ignored' or 'added': .firstclaude/ in the repo's info/exclude."""
    code, _ = git(repo, "check-ignore", "-q", ".firstclaude/")
    if code == 0:
        return "already ignored"
    code, out = git(repo, "rev-parse", "--git-common-dir")
    if code != 0 or not out:
        raise InitError(EXIT_FAILED, "git rev-parse --git-common-dir failed in %s" % repo)
    common = out if os.path.isabs(out) else os.path.join(repo, out)
    path = os.path.join(common, "info", "exclude")
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            with open(path, "rb") as handle:
                old = handle.read()
        except FileNotFoundError:
            old = b""
        try:
            with open(tmp, "wb") as handle:
                handle.write(old + (b"\n" if old and not old.endswith(b"\n") else b"") + b".firstclaude/\n")
            os.replace(tmp, path)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    except OSError as error:
        raise InitError(EXIT_FAILED, "cannot write %s: %s" % (path, error))
    return "added"


def init(repo, first_mate=None, first_mate_ref=None, crew=None, launch_up_to=None, **options):
    if not repo or not os.path.isdir(repo):
        raise InitError(EXIT_BAD_INPUT, "no such folder: %s" % repo)
    repo = os.path.abspath(repo)
    code, top = git(repo, "rev-parse", "--show-toplevel")
    if code != 0:
        raise InitError(EXIT_BAD_INPUT, "%s is not a git checkout" % repo)
    if not fc_fill.same_path(top, repo):
        raise InitError(EXIT_BAD_INPUT, "%s is not the root of its checkout; the root is %s" % (repo, top))
    _, own = git(repo, "rev-parse", "--absolute-git-dir")
    _, common = git(repo, "rev-parse", "--git-common-dir")
    common = common if os.path.isabs(common) else os.path.join(repo, common)
    if own and common and not fc_fill.same_path(own, common):
        raise InitError(EXIT_BAD_INPUT, "%s is a linked worktree; set up the main checkout, whose .firstclaude/ the crew reads" % repo)
    if first_mate is not None:
        try:
            first_mate = fc_text.check_name(first_mate)
        except fc_text.BadName as error:
            raise InitError(EXIT_BAD_INPUT, str(error))
    if first_mate_ref is not None and not fc_text.whole(SAFE_REF, first_mate_ref.strip("[]")):
        raise InitError(EXIT_BAD_INPUT, "not a ref: %r" % first_mate_ref)
    ref = first_mate_ref.strip("[]") if first_mate_ref else None
    if crew not in (None, "local", "global"):
        raise InitError(EXIT_BAD_INPUT, "--crew is local or global, not %r" % crew)
    if launch_up_to is not None and launch_up_to < 0:
        raise InitError(EXIT_BAD_INPUT, "--launch-up-to must be 0 or more")

    state = os.path.join(repo, ".firstclaude")
    crew_path = os.path.join(state, "crew.md")
    config_path = os.path.join(state, "config.md")
    decisions_path = os.path.join(state, "decisions.md")
    has_crew = os.path.isfile(crew_path)
    has_config = os.path.isfile(config_path)
    if not has_crew and first_mate is None:
        raise InitError(EXIT_BAD_INPUT, "%s has no crew.md yet: pass --first-mate <your session name>" % repo)
    project = registered(repo)
    if crew is None:
        crew = "global" if project or os.path.isfile(fc_fill.global_crew_path()) else "local"
    if launch_up_to is not None and (has_crew or crew != "local"):
        where = "--repo %s" % repo if has_crew and crew == "local" else "without --repo, for the one crew in %s" % fc_fill.global_crew_path()
        raise InitError(EXIT_BAD_INPUT, "--launch-up-to sets the cap of a new local crew only; %s, so it would not be written: set the cap with fc_crew.py set-cap <N> %s" % ("this repo has a crew.md already" if has_crew else "the crew here is the global one", where))
    config_text, chosen = (None, None) if has_config else config_lines(repo, options)
    if has_config:
        # not applied to a config.md that is there, but a value that could never be stored is still refused
        for key in CONFIG_OPTIONS:
            given = options.get(key)
            for one in (given if isinstance(given, list) else [given] if given is not None else []):
                fc_config.check_value(key, one)

    files = {}
    try:
        os.makedirs(state, exist_ok=True)
    except OSError as error:
        raise InitError(EXIT_FAILED, "cannot make %s: %s" % (state, error))
    if has_crew:
        files["crew.md"] = "first mate updated" if first_mate and replace_first_mate(crew_path, first_mate_line(first_mate, ref)) else "kept"
    else:
        lines = ["# Crew", "", first_mate_line(first_mate, ref), ""]
        if crew == "local":
            lines += CREW_TABLE + ["", "Launch up to %d" % (launch_up_to or 0), ""]
        files["crew.md"] = "created" if write_new(crew_path, lines + TASKS) else "kept"
    files["config.md"] = "created" if config_text and write_new(config_path, config_text) else "kept"
    files["decisions.md"] = "created" if write_new(decisions_path, DECISIONS) else "kept"
    for folder in ("briefs", "reports"):
        path = os.path.join(state, folder)
        if os.path.isdir(path):
            files[folder + "/"] = "kept"
        else:
            try:
                os.makedirs(path)
            except OSError as error:
                raise InitError(EXIT_FAILED, "cannot make %s: %s" % (path, error))
            files[folder + "/"] = "created"
    excluded = exclude(repo)
    changed = excluded == "added" or any(value != "kept" for value in files.values())
    record = {"command": "init", "repo": repo, "state": state, "files": files, "exclude": excluded, "changed": changed,
              "crew": "local" if not has_crew and crew == "local" else ("as it was" if has_crew else "global")}
    if chosen:
        record["config"] = chosen
    if has_config:
        skipped = [key for key in CONFIG_OPTIONS if options.get(key) not in (None, [])]
        if skipped:
            record["not_applied"] = skipped
            record["note_config"] = "config.md was there and is kept; change a key with fc_config.py set <key> <value>"
    if not changed:
        record["note"] = "already set up; nothing changed"
    if record["crew"] == "global":
        record["note_crew"] = ("the crew is the one in %s (fc_crew.py)" % fc_fill.global_crew_path()) + ("" if project else "; register this repo with fc_projects.py add --path <root>")
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: set a repo up for a crew in one call.",
                                     epilog="What it writes, what it never overwrites and the exit codes: see the top of this file.")
    parser.add_argument("--repo", default=".", help="the root of the checkout (default: the current folder)")
    parser.add_argument("--first-mate", help="the first mate's session name; on a set-up repo it rewrites only that line")
    parser.add_argument("--first-mate-ref", help="the first mate's ListAgents ref")
    parser.add_argument("--crew", choices=("local", "global"), help="local: a Crew table in this repo; global: the one crew across all projects")
    parser.add_argument("--launch-up-to", type=fc_text.arg_number, default=None, help="a new --crew local only: the Launch up to line (default 0); refused (exit 2) for the global crew or a crew.md already there, set that cap with fc_crew.py set-cap")
    for key in CONFIG_OPTIONS:
        if key == "validate":
            parser.add_argument("--validate", action="append", default=[], help="a validate row; may be given more than once")
        else:
            parser.add_argument("--" + key, dest=key.replace("-", "_"), help="config.md: %s" % key)
    args = parser.parse_args(argv)
    options = {key: getattr(args, key.replace("-", "_")) for key in CONFIG_OPTIONS}
    try:
        record = init(args.repo, args.first_mate, args.first_mate_ref, args.crew, args.launch_up_to, **options)
    except (InitError, fc_config.ConfigError) as error:
        print(json.dumps({"command": "init", "error": error.message, "exit": error.code}))
        return error.code
    print(json.dumps(record, sort_keys=True))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
