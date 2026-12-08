#!/usr/bin/env python3
"""fc_install.py - copy the skills of one git commit into Claude Code's skills folder, and say which commit an install came from.

  python fc_install.py install --from <git checkout> [--commit <rev>] [--to <skills folder>] [--skill <name> ...]
  python fc_install.py version [--skill-dir <skill folder>]

install takes the files under skills/ exactly as they are in the commit (default
HEAD; uncommitted changes in the checkout are not installed) and writes them over
the same paths in <config dir>/skills (config dir: CLAUDE_CONFIG_DIR, else
~/.claude; or --to). It copies over and never deletes: a file that is in the
target but not in the commit stays, and is counted under "left". Without --skill
every folder under skills/ in that commit is installed. Then it writes a file
VERSION into each installed skill folder:

  commit <full hash>
  date <the commit's date>
  installed <YYYY-MM-DD HH:MM>
  source <the checkout>

so a copy can say where it came from, and a stale copy can be noticed. The
target may not lie inside the checkout.

version prints the VERSION of the skill folder this script sits in (or
--skill-dir) as one line, "firstclaude <hash> of <date>, installed <time>". The
start-up digest (fc_digest.py) names the same hash in its first line. A folder
without a VERSION file is a working copy or a hand copy: exit 1.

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


class InstallError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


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
    return found if re.match(r"^[0-9a-f]{7,64}$", found.get("commit", "")) else None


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


def install(source, commit="HEAD", target=None, skills=None):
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
    if inside(target, top):
        raise InstallError(EXIT_BAD_INPUT, "the target %s lies inside the checkout %s; an install goes into the config dir's skills folder" % (target, top))
    for name in skills or []:
        if not SKILL_NAME.match(name):
            raise InstallError(EXIT_BAD_INPUT, "not a skill name: %r" % name)

    packed = git(top, "archive", "--format=tar", full, "skills")
    if packed.returncode != 0:
        raise InstallError(EXIT_FAILED, "git archive failed (does the commit hold a skills/ folder?): %s" % packed.stderr.decode("utf-8", "replace").strip()[-200:])
    files = {}
    with tarfile.open(fileobj=io.BytesIO(packed.stdout), mode="r:") as archive:
        for member in archive.getmembers():
            parts = member.name.split("/")
            if not member.isfile() or len(parts) < 3 or parts[0] != "skills" or any(part in ("", ".", "..") for part in parts):
                continue
            if skills and parts[1] not in skills:
                continue
            files.setdefault(parts[1], {})["/".join(parts[2:])] = archive.extractfile(member).read()
    missing = [name for name in skills or [] if name not in files]
    if missing:
        raise InstallError(EXIT_BAD_INPUT, "commit %s holds no skill named %s" % (full[:12], ", ".join(missing)))
    if not files:
        raise InstallError(EXIT_BAD_INPUT, "commit %s holds no file under skills/" % full[:12])

    stamp = "commit %s\ndate %s\ninstalled %s\nsource %s\n" % (full, date, time.strftime("%Y-%m-%d %H:%M"), top)
    report = []
    try:
        for name in sorted(files):
            folder = os.path.join(target, name)
            written = unchanged = 0
            for relative, content in sorted(files[name].items()):
                path = os.path.join(folder, *relative.split("/"))
                try:
                    with open(path, "rb") as handle:
                        same = handle.read() == content
                except OSError:
                    same = False
                if same:
                    unchanged += 1
                    continue
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as handle:
                    handle.write(content)
                written += 1
            left = []
            for base, folders, names in os.walk(folder):
                folders[:] = [f for f in folders if f != "__pycache__"]
                for one in names:
                    relative = os.path.relpath(os.path.join(base, one), folder).replace(os.sep, "/")
                    if relative != VERSION_FILE and relative not in files[name] and not one.endswith(".pyc"):
                        left.append(relative)
            with open(os.path.join(folder, VERSION_FILE), "w", encoding="utf-8", newline="\n") as handle:
                handle.write(stamp)
            report.append({"skill": name, "folder": folder, "files": len(files[name]), "written": written, "unchanged": unchanged, "left": len(left), "left_files": sorted(left)[:20]})
    except OSError as error:
        raise InstallError(EXIT_FAILED, "could not write into %s: %s" % (target, error))
    return {"command": "install", "commit": full, "date": date, "source": top, "target": target, "skills": report,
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
        record = install(args.source, args.commit, args.target, args.skill)
    except InstallError as error:
        print(json.dumps({"command": "install", "error": error.message, "exit": error.code}))
        return error.code
    print(json.dumps(record, sort_keys=True))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
