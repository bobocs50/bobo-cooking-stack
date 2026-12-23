#!/usr/bin/env python3
"""fc_install.py - copy the skills of one git commit into Claude Code's skills folder, and say which commit an install came from.

  python fc_install.py install --from <git checkout> [--commit <rev>] [--to <skills folder>] [--skill <name> ...]
                               [--keep <skill>/<path> ...]
  python fc_install.py version [--skill-dir <skill folder>]

install takes the files under skills/ exactly as they are in the commit (default
HEAD; uncommitted changes in the checkout are not installed) and writes them over
the same paths in <config dir>/skills (config dir: CLAUDE_CONFIG_DIR, else
~/.claude; a CLAUDE_CONFIG_DIR set but empty is refused; or --to). It copies over and never deletes: a file that is in the
target but not in the commit stays, and is counted under "left". Without --skill
every folder under skills/ in that commit is installed. Then it writes a file
VERSION into each installed skill folder:

  commit <full hash>
  date <the commit's date>
  installed <YYYY-MM-DD HH:MM>
  source <the checkout>

so a copy can say where it came from, and a stale copy can be noticed. The
target may not lie inside the checkout nor hold it (both resolved).

A file the owner changed on purpose in the installed copy is kept: list it in
the file KEEP of its installed skill folder, one path per line relative to that
folder (# starts a comment), or pass --keep <skill>/<path>, which also adds the
path to that KEEP file, so every later install keeps it too. install never
writes over a kept file that exists, reports it under "kept" when the commit's
version differs, and writes it only when it is missing. KEEP itself is never
written over and is not counted under "left". A --keep for a skill this run
does not install, or a path with "..", is refused before anything is written.

version prints the VERSION of the skill folder this script sits in (or
--skill-dir) as one line, "firstboat <hash> of <date>, installed <time>". The
start-up digest (fc_digest.py) names the same hash in its first line. A folder
without a VERSION file is a working copy or a hand copy: exit 1.

Each file is written to a temp file beside it and renamed over the old one, so
a failed write leaves the old file whole, never a cut one; the temp file is
removed. A failure stops the install with exit 4: skills before it are done.

Installing firstboat also registers the watcher's Stop hook in <config dir>/settings.json
("guard": "added", "updated" when an entry of ours was there in another form,
"present", "skipped" with "guard_reason", or "off" with --no-guard). "watch_hook"
says which one, "watch_hook_reason" why: "start" is scripts/fc_autoarm.py, which runs
the watcher itself (two entries, boats and crew, with asyncRewake); "remind" is the
plain scripts/fc_watch_guard.py, for a Claude Code older than 2.1.287 or one whose
version cannot be read. --watch-hook names one. One replaces the other, never both.
"start" also registers the dialog mirror of the supervision host (scripts/fc_host_mirror.py,
under UserPromptSubmit and Stop); the host is on by default, see supervision.md for its off file.
Other keys and hooks are kept; a backup settings.json.fc-backup-<time> is written
before a change; a settings.json that is not valid JSON or has an unexpected
hooks/Stop shape is left alone. With --to the file is the config dir's only when
the target is <config dir>/skills, else the guard is skipped.

install prints one JSON line. It runs git only to read: rev-parse, show, archive.

Exit codes:
  0  done
  1  version: no VERSION file
  2  bad input: no such checkout, commit or skill; a target inside the checkout
  4  git archive failed, or a file could not be written

Python 3, standard library only.
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

EXIT_OK = 0
EXIT_NONE = 1
EXIT_BAD_INPUT = 2
EXIT_FAILED = 4
SKILL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
VERSION_FILE = "VERSION"
KEEP_FILE = "KEEP"


class InstallError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def config_dir():
    """CLAUDE_CONFIG_DIR, else ~/.claude. Set but blank is refused: the install would land in ~/.claude unasked."""
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    if value is None:
        return os.path.join(os.path.expanduser("~"), ".claude")
    if not value.strip():
        raise InstallError(EXIT_BAD_INPUT, "CLAUDE_CONFIG_DIR is set but empty; unset it to install into ~/.claude, set it to the config folder, or pass --to")
    return value


def own_skill_dir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_version(skill_dir=None):
    """The VERSION file of a skill folder as a dict (commit, date, installed, source), or None."""
    path = os.path.join(skill_dir or own_skill_dir(), VERSION_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    found = {}
    for line in lines:
        key, _, value = line.strip().partition(" ")
        if key and value.strip() and key not in found:
            found[key] = value.strip()
    return found if re.fullmatch(r"[0-9a-f]{7,64}", found.get("commit", "")) else None


def version_text(version):
    """abc1234def56 of 2026-12-08"""
    return "%s of %s" % (version["commit"][:12], version.get("date", "?")[:10])


def git(repo, *args):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        return subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=120, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as error:
        raise InstallError(EXIT_FAILED, "git did not run: %s" % error)


def inside(path, folder):
    path = os.path.normcase(os.path.realpath(path))
    folder = os.path.normcase(os.path.realpath(folder))
    return path == folder or path.startswith(folder + os.sep)


def write_file(path, content):
    """Write bytes to a temp file beside path, then rename it over path: a failed write never leaves a cut file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "wb") as handle:
            handle.write(content)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def read_keep(folder):
    """The paths the KEEP file of an installed skill folder names, as a list in file order."""
    try:
        with open(os.path.join(folder, KEEP_FILE), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as error:
        raise InstallError(EXIT_FAILED, "cannot read %s: %s" % (os.path.join(folder, KEEP_FILE), error))
    found = []
    for line in lines:
        line = line.split("#", 1)[0].strip().replace("\\", "/")
        if line and line not in found:
            found.append(line)
    return found


def split_keep(entry):
    """(skill, path) of a --keep value, or InstallError."""
    parts = [part for part in str(entry).replace("\\", "/").split("/")]
    if len(parts) < 2 or not SKILL_NAME.fullmatch(parts[0]) or any(part in ("", ".", "..") for part in parts[1:]):
        raise InstallError(EXIT_BAD_INPUT, "--keep is <skill>/<path inside it>, like glendonize/templates/hooks/ship_briefs/fix.md: not %r" % entry)
    if "/".join(parts[1:]) in (VERSION_FILE, KEEP_FILE):
        raise InstallError(EXIT_BAD_INPUT, "%s is written by the install itself and cannot be kept" % entry)
    return parts[0], "/".join(parts[1:])


def python_word():
    """The word a hook starts Python with: python, or python3 where only that one exists (plain Ubuntu, macOS)."""
    return "python3" if not shutil.which("python") and shutil.which("python3") else "python"


# A hook that the user wrote by hand from compaction.md or watch.md, with the old place of the script: the path ends in
# skills/firstclaude/scripts/fc_<name>.py and a quote. / or \\ (or a doubled one) between the parts, as on Windows.
OLD_HOOK = re.compile(r'(?<![\w.-])(skills[\\/]+)firstclaude([\\/]+scripts[\\/]+fc_(?:after_compact|digest|dialog)\.py")$')


def rewrite_old_hooks(hooks):
    """Point every hand-written firstclaude hook command at firstboat, in place: the number of commands changed. Any other entry stays."""
    changed = 0
    if not isinstance(hooks, dict):
        return 0
    for items in hooks.values():
        for item in items if isinstance(items, list) else []:
            for hook in item.get("hooks", []) if isinstance(item, dict) and isinstance(item.get("hooks"), list) else []:
                command = hook.get("command") if isinstance(hook, dict) else None
                if isinstance(command, str) and OLD_HOOK.search(command):
                    hook["command"] = OLD_HOOK.sub(r"\1firstboat\2", command)
                    changed += 1
    return changed


# asyncRewake: named in Claude Code's changelog since 2.1.287, which also reports a missing script once instead of in a loop.
# An older version does not know the word and would hold every turn until the watcher ends.
REWAKE_SINCE = (2, 1, 287)
HOOK_TIMEOUT = 28800     # fc_autoarm.HOOK_SECONDS
OURS = re.compile(r"fc_(?:watch_guard|autoarm|host_mirror)\.py")
MIRROR_TIMEOUT = 15


def claude_version():
    """(2, 1, 357) of the claude on PATH, or None."""
    program = shutil.which("claude")
    if not program:
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        out = subprocess.run([program, "--version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=30, creationflags=flags).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", out.decode("utf-8", "replace"))
    return tuple(int(part) for part in found.groups()) if found else None


def choose_hook(asked="auto"):
    """("start" or "remind", why): start is fc_autoarm.py, remind the plain fc_watch_guard.py."""
    if asked != "auto":
        return asked, "asked for with --watch-hook"
    version = claude_version()
    if version is None:
        return "remind", "the version of Claude Code could not be read; with %d.%d.%d or newer: --watch-hook start" % REWAKE_SINCE
    said = "Claude Code %d.%d.%d" % version
    return ("start", said) if version >= REWAKE_SINCE else ("remind", said + " is older than %d.%d.%d and has no asyncRewake" % REWAKE_SINCE)


def mirror_hook(target):
    """Copies what the user and firstboat say to the file that the supervision host reads."""
    return {"type": "command", "command": python_word() + ' "%s" hook' % os.path.join(target, "firstboat", "scripts", "fc_host_mirror.py"), "timeout": MIRROR_TIMEOUT}


def usual_shape(items):
    return isinstance(items, list) and all(isinstance(item, dict) and isinstance(item.get("hooks", []), list) and all(isinstance(hook, dict) for hook in item.get("hooks", []))
                                           for item in items)


def wanted_hooks(target, kind, old):
    """The hook entries this install wants in settings.json; the plain guard keeps what the user changed on it."""
    script = python_word() + ' "%s"' % os.path.join(target, "firstboat", "scripts", "fc_autoarm.py" if kind == "start" else "fc_watch_guard.py")
    if kind == "start":
        return [{"type": "command", "command": script + " " + what, "asyncRewake": True, "timeout": HOOK_TIMEOUT} for what in ("boats", "crew")] + [mirror_hook(target)]
    guard = next((hook for hook in old if "fc_watch_guard.py" in hook["command"]), {"type": "command", "timeout": 10})
    return [dict(guard, command=script)]


def put_hooks(stops, wanted):
    """Put our hooks (wanted(the old ones)) into the list of one event, in the place of the old ones: "added", "updated" or "present".
    Every other hook stays."""
    def ours(hook):
        return bool(OURS.search(str(hook.get("command", ""))))

    old = [hook for item in stops for hook in item.get("hooks", []) if ours(hook)]
    wanted = wanted(old)
    if old == wanted:
        return "present"
    if not old:
        stops.append({"hooks": wanted})
        return "added"
    left = wanted
    for item in list(stops):
        hooks = item.get("hooks", [])
        if any(ours(hook) for hook in hooks):
            at = next(index for index, hook in enumerate(hooks) if ours(hook))
            item["hooks"] = hooks[:at] + left + [hook for hook in hooks[at:] if not ours(hook)]
            left = []
            if not item["hooks"]:
                stops.remove(item)
    return "updated"


def sync_settings(target, guard=True, kind="remind"):
    """Merge our Stop hooks (kind: see choose_hook) into the config dir's settings.json and rewrite the old hand-written hooks:
    (state, reason, hooks rewritten). With guard False our Stop hooks are left alone (state "off")."""
    try:
        config = config_dir()
        if os.path.normcase(os.path.realpath(os.path.dirname(target))) != os.path.normcase(os.path.realpath(config)):
            return "skipped", "%s is not <config dir>/skills, so its settings.json is not known" % target, 0
        path = os.path.join(config, "settings.json")
        settings = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                settings = json.load(handle)
        hooks = settings.get("hooks", {}) if isinstance(settings, dict) else None
        stops = hooks.get("Stop", []) if isinstance(hooks, dict) else None
        prompts = hooks.get("UserPromptSubmit", []) if isinstance(hooks, dict) else None
        if not usual_shape(stops):
            return "skipped", "%s has no hooks/Stop list of the usual shape" % path, 0
        rewritten = rewrite_old_hooks(hooks)
        state, mirror = "off", "present"
        if guard:
            state = put_hooks(stops, lambda old: wanted_hooks(target, kind, old))
            if usual_shape(prompts):
                mirror = put_hooks(prompts, lambda old: [mirror_hook(target)] if kind == "start" else [])
                if mirror != "present":
                    hooks["UserPromptSubmit"] = prompts
                    if not prompts:
                        del hooks["UserPromptSubmit"]
                    state = "updated" if state == "present" else state
        if state in ("present", "off") and not rewritten:
            return state, "", 0
        if state == "added":
            hooks["Stop"] = stops
            settings["hooks"] = hooks
        if os.path.exists(path):
            shutil.copyfile(path, "%s.fc-backup-%s" % (path, time.strftime("%Y%m%d-%H%M%S")))
        write_file(path, (json.dumps(settings, indent=2) + "\n").encode("utf-8"))
        return state, "", rewritten
    except InstallError as error:
        return "skipped", error.message, 0
    except (OSError, ValueError) as error:
        return "skipped", "settings.json not changed: %s" % error, 0


def add_guard(target, kind="remind"):
    """Our Stop hooks (and the old hooks rewritten with them): (state, reason)."""
    state, reason, _ = sync_settings(target, True, kind)
    return state, reason


def install(source, commit="HEAD", target=None, skills=None, keep=None, guard=True, watch_hook="auto"):
    if not source or not os.path.isdir(source):
        raise InstallError(EXIT_BAD_INPUT, "no such folder: %s" % source)
    source = os.path.abspath(source)
    top = git(source, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise InstallError(EXIT_BAD_INPUT, "%s is not a git checkout" % source)
    top = top.stdout.decode("utf-8", "replace").strip()
    found = git(source, "rev-parse", "--verify", "--quiet", "%s^{commit}" % commit)
    if found.returncode != 0:
        raise InstallError(EXIT_BAD_INPUT, "no such commit in %s: %s" % (source, commit))
    full = found.stdout.decode("ascii", "replace").strip()
    date = git(source, "show", "-s", "--format=%cI", full).stdout.decode("ascii", "replace").strip()
    target = os.path.abspath(target or os.path.join(config_dir(), "skills"))
    if inside(target, top) or inside(top, target):
        raise InstallError(EXIT_BAD_INPUT, "the target %s and the checkout %s hold one another; an install goes into the config dir's skills folder" % (target, top))
    for name in skills or []:
        if not SKILL_NAME.fullmatch(name if isinstance(name, str) else ""):
            raise InstallError(EXIT_BAD_INPUT, "not a skill name: %r" % name)
    wanted = list(skills or [])
    asked = {}
    for entry in keep or []:
        name, relative = split_keep(entry)
        asked.setdefault(name, []).append(relative)

    packed = git(top, "archive", "--format=tar", full, "skills")
    if packed.returncode != 0:
        raise InstallError(EXIT_FAILED, "git archive failed (does the commit hold a skills/ folder?): %s" % packed.stderr.decode("utf-8", "replace").strip()[-200:])
    files = {}
    with tarfile.open(fileobj=io.BytesIO(packed.stdout), mode="r:") as archive:
        for member in archive.getmembers():
            parts = member.name.split("/")
            if not member.isfile() or len(parts) < 3 or parts[0] != "skills" or any(part in ("", ".", "..") for part in parts):
                continue
            if skills and parts[1] not in wanted:
                continue
            files.setdefault(parts[1], {})["/".join(parts[2:])] = archive.extractfile(member).read()
    missing = [name for name in skills or [] if name not in files]
    if missing:
        raise InstallError(EXIT_BAD_INPUT, "commit %s holds no skill named %s" % (full[:12], ", ".join(missing)))
    if not files:
        raise InstallError(EXIT_BAD_INPUT, "commit %s holds no file under skills/" % full[:12])
    outside = sorted(name for name in asked if name not in files)
    if outside:
        raise InstallError(EXIT_BAD_INPUT, "--keep names %s, which this install does not touch" % ", ".join(outside))

    stamp = "commit %s\ndate %s\ninstalled %s\nsource %s\n" % (full, date, time.strftime("%Y-%m-%d %H:%M"), top)
    report = []
    try:
        for name in sorted(files):
            folder = os.path.join(target, name)
            written = unchanged = 0
            kept_list = read_keep(folder)
            added = [relative for relative in asked.get(name, []) if relative not in kept_list]
            if added:
                keep_path = os.path.join(folder, KEEP_FILE)
                try:
                    with open(keep_path, "rb") as handle:
                        old = handle.read()
                except FileNotFoundError:
                    old = b""
                new = old + (b"\n" if old and not old.endswith(b"\n") else b"")
                if not old:
                    new += b"# files fc_install.py never writes over: the owner changed them on purpose\n"
                for relative in added:
                    new += relative.encode("utf-8") + b"\n"
                write_file(keep_path, new)
                kept_list = kept_list + added
            kept = []
            for relative, content in sorted(files[name].items()):
                path = os.path.join(folder, *relative.split("/"))
                if relative in kept_list and os.path.isfile(path):
                    with open(path, "rb") as handle:
                        if handle.read() != content:
                            kept.append(relative)
                        else:
                            unchanged += 1
                    continue
                try:
                    with open(path, "rb") as handle:
                        same = handle.read() == content
                except OSError:
                    same = False
                if same:
                    unchanged += 1
                    continue
                write_file(path, content)
                written += 1
            left = []
            for base, folders, names in os.walk(folder):
                folders[:] = [f for f in folders if f != "__pycache__"]
                for one in names:
                    relative = os.path.relpath(os.path.join(base, one), folder).replace(os.sep, "/")
                    if relative not in (VERSION_FILE, KEEP_FILE) and relative not in files[name] and not one.endswith(".pyc"):
                        left.append(relative)
            write_file(os.path.join(folder, VERSION_FILE), stamp.encode("utf-8"))
            report.append({"skill": name, "folder": folder, "files": len(files[name]), "written": written, "unchanged": unchanged, "left": len(left), "left_files": sorted(left)[:20],
                           "kept": kept, "keep_list": kept_list})
    except OSError as error:
        raise InstallError(EXIT_FAILED, "could not write into %s: %s" % (target, error))
    kind = why = ""
    if "firstboat" in files:
        if guard:
            kind, why = choose_hook(watch_hook)
        state, reason, rewritten = sync_settings(target, guard, kind)
    else:
        state, reason, rewritten = ("off" if not guard else "skipped"), ("" if not guard else "firstboat is not among the installed skills"), 0
    return {"command": "install", "commit": full, "date": date, "source": top, "target": target, "skills": report, "guard": state, "guard_reason": reason, "watch_hook": kind, "watch_hook_reason": why, "hooks_rewritten": rewritten,
            "note": "copied over, nothing deleted; 'left' counts files in the target that the commit does not hold"}


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: install the skills of one git commit, and say which commit an install came from.",
                                     epilog="What install does and the exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    part = sub.add_parser("install", help="copy the skills of a commit over the config dir's skills folder and write VERSION")
    part.add_argument("--from", dest="source", required=True, help="the git checkout that holds skills/")
    part.add_argument("--commit", default="HEAD", help="the commit to install (default HEAD)")
    part.add_argument("--to", dest="target", help="the skills folder to write into (default <config dir>/skills)")
    part.add_argument("--skill", action="append", help="install only this skill folder; may be given more than once")
    part.add_argument("--no-guard", action="store_true", help="do not register the watcher's Stop hook in settings.json")
    part.add_argument("--watch-hook", choices=("auto", "start", "remind"), default="auto",
                      help="start: the Stop hook runs the watcher itself (needs Claude Code %d.%d.%d); remind: it only asks for the watcher; auto: by the version of claude on PATH" % REWAKE_SINCE)
    part.add_argument("--keep", action="append", help="<skill>/<path>: never write over this installed file, now and in later installs (added to the skill's KEEP file)")
    part = sub.add_parser("version", help="print the commit this copy of the skill was installed from")
    part.add_argument("--skill-dir", help="the skill folder to ask (default: the one this script sits in)")
    args = parser.parse_args(argv)
    if args.command == "version":
        folder = os.path.abspath(args.skill_dir) if args.skill_dir else own_skill_dir()
        version = read_version(folder)
        if version is None:
            print("no VERSION file in %s: a working copy or a hand copy, not an install by fc_install.py" % folder)
            return EXIT_NONE
        print("%s %s, installed %s" % (os.path.basename(folder), version_text(version), version.get("installed", "?")))
        return EXIT_OK
    try:
        record = install(args.source, args.commit, args.target, args.skill, args.keep, not args.no_guard, args.watch_hook)
    except InstallError as error:
        print(json.dumps({"command": "install", "error": error.message, "exit": error.code}))
        return error.code
    print(json.dumps(record, sort_keys=True))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
