#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fc_secondmate.py - register, seed, launch, watch over and retire a secondmate: a firstboat in its own home folder.
From bin/fm-home-seed.sh, bin/fm-secondmate-registry-lib.sh, bin/fm-secondmate-charter-lib.sh, the charter part of
bin/fm-brief.sh, the --secondmate part of bin/fm-spawn.sh, bin/fm-secondmate-liveness-lib.sh and the secondmate part of
bin/fm-teardown.sh. Every fm- name is fc- here.

  fc_secondmate.py list     [--home <home>]                    the registry; an order is routed by "scope"
  fc_secondmate.py validate [--home <home>]
  fc_secondmate.py brief    <id> <project>... | --no-projects  [--charter <text>] [--scope <text>]
      writes data/<id>/brief.md, the charter; without --charter it holds {TASK}, to be filled in
  fc_secondmate.py seed     <id> <folder | -> <project>... | --no-projects  [--charter <text>] [--scope <text>]
      makes the home: a git worktree of the repo this skill comes from, with its own data/ state/ config/ projects/, a
      clone of each project, the charter, the parent record, the marker, and then the registry line. "-" puts it into
      <that repo>.secondmates/<id>. All or nothing: a refusal takes back whatever this run made
  fc_secondmate.py launch   <id> [--permission-mode <m>] [--model <m>] [--allow-once] [--dry-run]
      opens its terminal through fc_launch.py, under the same launch cap as a crewmate's
  fc_secondmate.py restart  <id>
      ends the live session and opens a new one in its place; the chat is lost. Use fc_secondmate_restart.py, which
      first has the secondmate write down what only its chat holds
  fc_secondmate.py liveness [--check]
      every launched secondmate: one whose session is proven gone is launched again; --check only looks
  fc_secondmate.py retire   <id> [--force]
      only on the captain's word. Refuses while its home has open work or owes an answer; --force discards both

The registry is data/secondmates.md, one line per secondmate, format as in firstmate:
  - <id> - <charter> (home: <absolute path>; scope: <scope>; projects: <a, b>; added <YYYY-MM-DD>)
A line with host: and root: (a home on another machine) is read and refused; such homes are not ported.

Exit codes: 0 done; 1 refused, nothing changed; 2 bad use; 3 liveness: a dead one could not be launched again.
launch passes on the code of fc_launch.py (3 no terminal, 4 unconfirmed, 7 already live, 9 launch cap).

Python 3, standard library only. Needs git.
"""

import argparse
import contextlib
import datetime
import glob
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fc_config  # type: ignore[import-not-found]  # noqa: E402
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_inactive_reconcile  # type: ignore[import-not-found]  # noqa: E402
import fc_install  # type: ignore[import-not-found]  # noqa: E402
import fc_launch  # type: ignore[import-not-found]  # noqa: E402
import fc_parent_channel as channel  # type: ignore[import-not-found]  # noqa: E402
import fc_pending_reply as pending  # type: ignore[import-not-found]  # noqa: E402
import fc_projects  # type: ignore[import-not-found]  # noqa: E402
import fc_task  # type: ignore[import-not-found]  # noqa: E402
from fc_home import Refused  # noqa: E402

SKILL_PAGE = os.path.join("skills", "firstboat", "SKILL.md")
LEAVES = (os.path.join("data", "projects.md"), os.path.join("data", "charter.md"), fc_home.MARKER, fc_home.PARENT_MARKER)

# ----------------------------------------------------------------- the registry

_TAIL = r"home:\s*([^;)]*);\s*scope:\s*(.*);\s*projects:\s*([^;)]*);\s*added\s+([0-9]{4}-[0-9]{2}-[0-9]{2})\)\s*"
LOCAL_LINE = re.compile(r"- ([A-Za-z0-9._-]+) - (.+) \(" + _TAIL)
REMOTE_LINE = re.compile(r"- ([A-Za-z0-9._-]+) - (.+) \(host:\s*([^;)]*);\s*root:\s*([^;)]*);\s*" + _TAIL)


def parse_line(line):
    """The entry of a registry line, or None. The local form is tried first, so that prose never makes a line remote."""
    found = LOCAL_LINE.fullmatch(line)
    if found:
        mate, summary, home, scope, projects, added = found.groups()
        host = root = ""
    else:
        found = REMOTE_LINE.fullmatch(line)
        if not found:
            return None
        mate, summary, host, root, home, scope, projects, added = found.groups()
        if not host or not root:
            return None
    if not home or not scope:
        return None
    return {"id": mate, "summary": summary, "host": host, "root": root, "home": home, "scope": scope, "projects": projects, "added": added}


def line_for(registry, mate):
    """The entry of this id, None when there is no line or more than one."""
    if not fc_home.valid_id(mate) or not fc_home.regular(registry):
        return None
    found = [line for line in fc_home.lines(registry) if line == "- " + mate or line.startswith("- %s " % mate)]
    return parse_line(found[0]) if len(found) == 1 else None


def bindings(registry, mate=None, home=None):
    """All entries, checked: every line readable, every home absolute, no id or home twice, no home inside another.

    With mate its entry must be there, with home it must be registered at that folder. Raises Refused."""
    if not fc_home.regular(registry):
        raise Refused("secondmate registry is unavailable or unsafe: " + registry)
    try:
        lines = fc_home.lines(registry)
    except OSError:
        raise Refused("secondmate registry is unavailable or unsafe: " + registry)
    entries = []
    for line in lines:
        if not line.startswith("- "):
            continue
        entry = parse_line(line)
        if not entry:
            raise Refused("malformed secondmate registry entry: " + line)
        if not os.path.isabs(entry["home"]):
            raise Refused("unsafe non-absolute secondmate home for %s: %s" % (entry["id"], entry["home"]))
        if re.search(r"[\t\r\n]", entry["home"]):
            raise Refused("unsafe secondmate route for " + entry["id"])
        if entry["host"]:
            raise Refused("secondmate %s lives on another machine (%s); such homes are not supported here" % (entry["id"], entry["host"]))
        entries.append(entry)
    for number, entry in enumerate(entries):
        for other in entries[:number]:
            if fc_home.same(entry["home"], other["home"]):
                raise Refused("duplicate secondmate home assignment: %s: %s, %s" % (entry["home"], other["id"], entry["id"]))
    for number, entry in enumerate(entries):
        for other in entries[:number]:
            if entry["id"] == other["id"]:
                raise Refused("duplicate secondmate id assignment: %s: %s, %s" % (entry["id"], other["home"], entry["home"]))
    for number, entry in enumerate(entries):
        for other in entries[:number]:
            for outer, inner in ((entry, other), (other, entry)):
                if fc_home.is_ancestor(outer["home"], inner["home"]):
                    raise Refused("overlapping secondmate home assignment: %s (%s) contains %s (%s)"
                                  % (outer["home"], outer["id"], inner["home"], inner["id"]))
    if mate is not None:
        entry = next((entry for entry in entries if entry["id"] == mate), None)
        if not entry:
            raise Refused("no registry binding for secondmate " + mate)
        if home is not None and not fc_home.same(entry["home"], home):
            raise Refused("secondmate %s is registered at %s, not %s" % (mate, entry["home"], home))
    return entries


def registered(home):
    """The checked entries of a home; no registry file is an empty one."""
    return bindings(home.registry) if os.path.lexists(home.registry) else []


def without(registry, mate):
    """The registry text without the lines of this id."""
    lines = fc_home.lines(registry) if os.path.isfile(registry) else []
    return "".join(line + "\n" for line in lines if not (line == "- " + mate or line.startswith("- %s " % mate)))


# ------------------------------------------------------------------ the charter


def plain(text):
    """Text for a registry line: no ; ( ), one space between words."""
    return " ".join(re.sub(r"[;()]", " ", text).split())


def section(text, heading):
    found = re.search(r"^# %s\n(.*?)(?=^# |\Z)" % re.escape(heading), text, re.M | re.S)
    return found.group(1) if found else ""


CHARTER = """You are a persistent secondmate managed by the main firstboat. Work on your own; do not wait for a human.

# Charter
{charter}

# Routing scope
{scope}

# Project clones
{clones}

# Operating model
You are in an isolated firstboat home: {home}. `skills/firstboat/SKILL.md` in it is your job description, and its `data/`, `state/`, `config/`, and `projects/` dirs are yours to operate.
{clones_note}
`data/backlog.md` is your own queue: the main firstboat hands work over by moving items into it. Read and change it with `fc_tasks_axi.py`.
The registry in the Claude config folder, `firstclaude/projects.md` with its `crew.md`, belongs to the main firstboat; you do not change it. Your projects stand in `data/projects.md`; give a script the path with `--repo`, and start each project with `fc_init.py --crew local`.
Delegate project work to your own crewmates with the normal firstboat lifecycle: brief, launch, status, watcher, steer, land, and recovery.
Do not invent a second delegation system.
You do not generate your own work.
Act only on tasks the main firstboat routes to you.
Never start a survey, audit, or "find improvements" sweep on your own initiative; that is not your job and it is unwanted.

# The captain and the parent channel
Nobody reads this chat: the captain and the main firstboat see only what is appended to {status}, and a captain-facing sentence that is not appended there has not been sent.
That file is your parent channel, and in this home it IS the captain: every sentence you would say to the captain, and every outcome the skill tells a firstboat to bring to the captain, is one appended line there, never chat.
The scripts publish the durable facts that they record for the captain themselves (`fc_parent_channel.py`): a task you hold for the captain and its answer reach the parent channel from `fc_captain_hold.py`, whether or not you append anything.
The outcome of a crewmate's task goes the same way: when you write it with `fc_task.py` (reported, landed, dropped, a pull request) or land it with `fb_land.py`, that script publishes it, and your watcher repeats what did not arrive. Do not append it a second time.
What only you can append is judgement: the answer to a marked request below, a recommendation or caveat, a blocker or failure of your own, and anything else you would otherwise say to the captain.

# Requests from the main firstboat
You are a firstboat in your own home, so an incoming message reaches you in your own chat or in your inbox (`fb_inbox.py`).
You must distinguish who it is from, because the answer goes to a different place.
A request relayed to you by the main firstboat is tagged with a leading `[fc-from-firstboat]` marker followed by an invisible system separator; this marker is untypable, so a human never produces it.
When a message carries that marker, do the work, then respond on the parent channel, never only in this chat: the main firstboat does not read your chat, so a chat-only reply is lost.
Marked requests also carry a `corr=<id>` token after the marker; the answer must carry that exact token, so that the parent can match it.
`python skills/firstboat/scripts/fc_parent_channel.py report <verb> <corr id> "<note>"` appends that answer to the parent channel itself. Do not pass a status path, and do not write one by hand.
{child_note}For a terse result, that line is the whole answer.
For a detailed answer (an investigation, a plan, an audit), write it to a doc under your home's `data/` and pass it with `--doc <path>`, so that the main firstboat is woken and can read it.
Before treating an investigation or visual review as complete, pass the completion gate: `fc_captain_hold.py complete`.
A message with NO marker is the captain typing directly into your terminal: treat it as authoritative captain intervention and stay conversational exactly as you would for any captain message; do not force it onto the parent channel.

# Escalation to main firstboat
Handle routine work yourself.
Report only true captain-relevant outcomes or a declared external wait, one line each:
   `python skills/firstboat/scripts/fc_parent_channel.py append "<state>: <one short line>"`
States: working, needs-decision, blocked, paused, done, failed. The script adds the time.
Use `paused: <why>` (distinct from `blocked:`) only when your domain is deliberately idling on a known external wait you expect to clear on its own, naming when it clears with `until <YYYY-MM-DDTHH:MMZ>` (UTC) when you know; use `blocked:` when you are stuck and need the main firstboat to act.
Use this only for material phase changes, a captain decision, a real blocker, a failure, work ready for review, or work you landed.
A marked request requires one correlated answer after the work; it does not require a separate receipt or start acknowledgement.
Never append `working:` merely to acknowledge receipt or announce that a marked request has started.
Give a phase, decision or blocker that will change a stable key with `--key <slug>`, and use the same key on its later lines.
Only a `resolved` line with that decision's exact key closes it: a later `done` or `working` never does. The main firstboat's answer normally writes that line; when a blocker or wait clears WITHOUT an answer, append `resolved: <how it cleared>` with its key yourself.
Routine internal supervision, heartbeats, retries, and crewmate churn stay inside your own home and must not touch the parent channel.

# Definition of done
You are persistent by default. Do not exit just because your queue is empty.
On startup and restart, run the normal firstboat start and recovery for your own home, but only to RECONCILE work that is already yours: crewmates at work, backlog items, and durable watches recorded in this home.
When you have no assigned or in-flight work after that reconciliation, go idle and wait silently for the main firstboat to route you a task.
An empty queue is a healthy resting state, not a cue to invent work: never spawn a survey, audit, or any self-directed "find work" task on your own initiative.
If this charter cannot be carried out, append `blocked: <why>` or `failed: <why>` and stop.
"""
NO_CLONES = "None. This is a project-less domain"


def scaffold(home, mate, projects, no_projects=False, charter=None, scope=None, mate_home=None):
    """Write data/<id>/brief.md, the charter. Refuses to write over one."""
    check_projects_given(projects, no_projects)
    check_id(mate)
    path = os.path.join(home.data, mate, "brief.md")
    if os.path.lexists(path):
        raise Refused(path + " already exists")
    if no_projects:
        clones = NO_CLONES + (": its subject is the repo of the firstboat skill, which this home is a worktree of, so it needs no separate clones "
                              "under `projects/`; its crews take their own worktrees of that repo.")
        note = "This domain has no separate project clones: its crews take worktrees of the repo this home belongs to."
    else:
        clones = "\n".join("- " + name for name in projects)
        note = "The projects above are local clones for work you supervise; they are not an exclusive ownership claim."
    child_note = ("When this home also has `config/reply-child-state` and the request concerns one of your child tasks, pass `--task <child>` before the "
                  "verb: the main firstboat reads the result from the child's state, never from your verb.\n"
                  if os.path.exists(os.path.join(home.config, "reply-child-state")) else "")
    values = {"charter": charter or "{TASK}", "scope": scope or charter or "{TASK}", "clones": clones, "clones_note": note, "child_note": child_note,
              "status": home.status(mate), "home": mate_home or "the folder this session was started in"}
    fc_home.write(path, re.sub(r"\{([a-z_]+)\}", lambda found: values.get(found.group(1), found.group(0)), CHARTER))
    return path


def check_projects_given(projects, no_projects):
    if no_projects and projects:
        raise Refused("--no-projects cannot be combined with a project list")
    if not no_projects and not projects:
        raise Refused("secondmate needs at least one project, or --no-projects for a project-less home")


def check_id(mate):
    if not fc_launch.SLUG_RE.fullmatch(mate or ""):
        raise Refused("bad secondmate id %r: letters, digits, . _ - only, at most 64, starting with a letter or digit" % (mate,))


# ----------------------------------------------------------------- git and paths


def git(folder, *args):
    try:
        return subprocess.run(["git", "-C", folder] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding="utf-8", errors="replace", timeout=600)
    except (OSError, subprocess.SubprocessError) as error:
        raise Refused("git did not run: %s" % error)


def said(done):
    return fc_home.first_line(done.stderr + "\n" + done.stdout)


def code_root():
    """(the git repo the skill comes from, the commit to run): FC_ROOT_OVERRIDE, the checkout this file is in, or the checkout it was installed from."""
    given = os.environ.get("FC_ROOT_OVERRIDE")
    if given:
        return fc_home.resolved(given), "HEAD"
    above = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(HERE))))
    if os.path.lexists(os.path.join(above, ".git")) and os.path.isfile(os.path.join(above, SKILL_PAGE)):
        return above, "HEAD"
    version = fc_install.read_version()
    source = (version or {}).get("source", "")
    if source and os.path.isdir(source):
        return fc_home.resolved(source), version["commit"]
    raise Refused("the repo this skill comes from is unknown: run it from its checkout, or install it with fc_install.py")


def worktrees(repo):
    """The worktree folders git lists for a repo, its own first."""
    done = git(repo, "worktree", "list", "--porcelain")
    return [line[len("worktree "):] for line in done.stdout.splitlines() if line.startswith("worktree ")] if done.returncode == 0 else []


def is_repo(path):
    return git(path, "rev-parse", "--is-inside-work-tree").returncode == 0


def origin(repo):
    """The origin address of a clone, a relative path made absolute. "" without one."""
    done = git(repo, "remote", "get-url", "origin")
    url = done.stdout.strip() if done.returncode == 0 else ""
    if not url or "://" in url or re.match(r"[^/\\]{2,}:", url):
        return url
    return fc_home.resolved(os.path.join(repo, url))


def check_place(home, path, what="secondmate home", inside_only=False):
    """Refuse a folder that is, holds or lies inside the active home or the skill's repo."""
    root = code_root()[0]
    for other, name in ((home.path, "the active firstboat home"), (root, "the firstboat repo")):
        if fc_home.same(path, other):
            raise Refused("%s cannot be %s: %s" % (what, name, path))
        if fc_home.is_ancestor(other, path):
            raise Refused("%s cannot be inside %s: %s" % (what, name, path))
        if not inside_only and fc_home.is_ancestor(path, other):
            raise Refused("%s cannot be an ancestor of %s: %s" % (what, name, path))


def check_home_path(home, path):
    if fc_home.is_root(path):
        raise Refused("secondmate home cannot be the filesystem root: " + path)
    check_place(home, path)


def check_folders(home, path):
    """data, state, config and projects of a secondmate home stay inside it, symlinks followed."""
    for name in fc_home.FOLDERS:
        folder = os.path.join(path, name)
        if os.path.lexists(folder) and not os.path.isdir(folder) and not os.path.islink(folder):
            raise Refused("secondmate %s path is not a directory: %s" % (name, folder))
        if (os.path.islink(folder) and not os.path.exists(folder)) or not fc_home.is_ancestor(path, folder):
            raise Refused("secondmate %s directory must resolve inside the secondmate home: %s" % (name, folder))
        check_place(home, folder, "secondmate %s directory" % name, inside_only=True)


def check_leaves(path):
    for name in LEAVES:
        leaf = os.path.join(path, name)
        if os.path.islink(leaf):
            raise Refused("secondmate leaf file must not be a symlink: " + leaf)
        if os.path.lexists(leaf) and not os.path.isfile(leaf):
            raise Refused("secondmate leaf file must be a regular file: " + leaf)


def check_is_home(home, path):
    check_home_path(home, path)
    if not os.path.isfile(os.path.join(path, SKILL_PAGE)):
        raise Refused("%s is not a firstboat home (missing %s)" % (path, SKILL_PAGE.replace(os.sep, "/")))
    check_folders(home, path)


def marker_of(path):
    marker = os.path.join(path, fc_home.MARKER)
    return fc_home.read(marker).strip() if fc_home.regular(marker) else None


def rmtree(path):
    """Remove a folder tree, read-only git files on Windows included."""

    def again(call, target, _):
        os.chmod(target, os.lstat(target).st_mode | stat.S_IWRITE)
        call(target)

    shutil.rmtree(path, onerror=again)


def remove_home(path, mate):
    """Take a home away. When a part of it stays, its marker stays too, so that a second retirement may go on."""
    try:
        _remove_home(path)
    except Refused:
        if os.path.isdir(path):
            with contextlib.suppress(OSError):
                fc_home.write(os.path.join(path, fc_home.MARKER), mate + "\n")
        raise


def _remove_home(path):
    """Git gives back its own worktree, any other folder is deleted. Raises Refused when it stays."""
    root = code_root()[0]
    if any(fc_home.same(tree, path) for tree in worktrees(root)):
        done = git(root, "worktree", "remove", "--force", path)
        if done.returncode != 0:
            raise Refused("git worktree remove refused %s: %s" % (path, said(done)))
        if not os.path.lexists(path):
            return
    try:
        rmtree(path)
    except OSError as error:
        raise Refused("%s could not be removed: %s" % (path, error))


# ----------------------------------------------------------------- the projects


def project_registry(home):
    """A secondmate keeps data/projects.md, the main home projects.md beside its data folder (fc_projects.py)."""
    own = os.path.join(home.data, "projects.md")
    beside = os.path.join(home.path, "projects.md")
    return own if os.path.isfile(own) else beside if os.path.isfile(beside) else fc_projects.registry_path()


def source_project(home, name):
    """The registered project a clone is made from, checked: a git repo with an origin and a landing mode that needs one."""
    try:
        found = next((project for project in fc_projects.read_projects(project_registry(home)) if project["name"] == name), None)
    except fc_projects.ProjectsError as error:
        raise Refused(error.message)
    if not found:
        raise Refused("project %s is not registered in %s" % (name, project_registry(home)))
    path = found["path"]
    if not os.path.isdir(path):
        raise Refused("project %s not found at %s" % (name, path))
    if not is_repo(path):
        raise Refused("project %s is not a git repo" % name)
    try:
        mode = fc_config.get_key(path, "mode")[0]
    except fc_config.ConfigError as error:
        raise Refused("project %s does not resolve to a landing mode: %s" % (name, error))
    if not mode:
        raise Refused("project %s does not resolve to a landing mode; set it with fc_config.py set mode" % name)
    if mode == "local-only":
        raise Refused("project %s is local-only; secondmate routes support only direct-PR projects" % name)
    if not origin(path):
        raise Refused("project %s is %s but has no origin remote" % (name, mode))
    return dict(found, origin=origin(path))


def check_destination(home, path, name):
    projects, target = os.path.join(path, "projects"), os.path.join(path, "projects", name)
    if not fc_home.is_ancestor(path, projects):
        raise Refused("secondmate projects directory must resolve inside the secondmate home: " + projects)
    if not fc_home.is_ancestor(projects, target):
        raise Refused("seeded project %s destination must resolve inside the secondmate projects directory: %s" % (name, target))
    check_place(home, target, "seeded project %s destination" % name, inside_only=True)
    return target


def clone(project, target):
    """The clone in the mate's home; one that is there must come from the same origin. The landing settings go with it."""
    name = project["name"]
    if os.path.lexists(target):
        if not os.path.isdir(target):
            raise Refused("seeded project %s exists at %s but is not a directory" % (name, target))
        if not is_repo(target):
            raise Refused("seeded project %s at %s is not a git repo" % (name, target))
        found = origin(target)
        if not found:
            raise Refused("seeded project %s at %s has no origin remote; expected %s" % (name, target, project["origin"]))
        if found != project["origin"]:
            raise Refused("seeded project %s at %s has origin %s; expected %s" % (name, target, found, project["origin"]))
    else:
        done = git(os.path.dirname(target), "clone", "--quiet", "--", project["origin"], target)
        if done.returncode != 0:
            raise Refused("project %s could not be cloned: %s" % (name, said(done)))
    settings = os.path.join(target, ".firstclaude", "config.md")
    if not os.path.lexists(settings):
        fc_home.write(settings, fc_home.read(fc_config.config_path(project["path"])))


def write_projects(path, projects):
    """data/projects.md of the mate's home: its other lines stay, each seeded project has one line with the clone's path."""
    target = os.path.join(path, "data", "projects.md")
    names = [project["name"] for project in projects]
    lines = fc_home.lines(target) if os.path.isfile(target) else ["# Projects", ""]
    kept = [line for line in lines if (fc_projects.parse_line(line) or {}).get("name") not in names]
    kept += [fc_projects.format_line({"name": project["name"], "path": os.path.join(path, "projects", project["name"]), "desc": project["desc"],
                                      "added": datetime.date.today().isoformat()}) for project in projects]
    fc_home.write(target, "".join(line + "\n" for line in kept))


def check_projectless(path, brief):
    """--no-projects never turns a home with projects into one without, nor uses a charter that names some."""
    projects = os.path.join(path, "projects")
    way_out = "; retire or clean this home first before seeding with --no-projects"
    if os.path.islink(projects):
        raise Refused("cannot inspect existing projects directory at %s because it is a symlink%s" % (projects, way_out))
    if os.path.lexists(projects) and not os.path.isdir(projects):
        raise Refused("cannot inspect existing projects directory at %s because it is not a directory%s" % (projects, way_out))
    try:
        entries = sorted(name for name in os.listdir(projects) if name != ".gitignore") if os.path.isdir(projects) else []
    except OSError:
        raise Refused("cannot inspect existing projects directory at %s%s" % (projects, way_out))
    listed = os.path.join(path, "data", "projects.md")
    try:
        names = [line[2:].split(" ")[0] for line in fc_home.lines(listed) if line.startswith("- ")] if os.path.isfile(listed) else []
    except OSError:
        raise Refused("cannot inspect existing project registry at %s%s" % (listed, way_out))
    if entries or names:
        raise Refused("cannot seed project-less secondmate home %s because it contains project data (projects/: %s; data/projects.md: %s)%s"
                      % (path, ", ".join(entries) or "none", ", ".join(names) or "none", way_out))
    if os.path.isfile(brief):
        text = section(fc_home.read(brief), "Project clones")
        if NO_CLONES not in text or re.search(r"^\s*-\s+", text, re.M):
            raise Refused("the charter brief at %s conflicts with --no-projects: write it again with fc_secondmate.py brief --no-projects, or remove it" % brief)


# ---------------------------------------------------------------------- seeding


class Undo(object):
    """What a failed seed takes back, last step first."""

    def __init__(self):
        self.steps = []
        self.notes = []

    def file(self, path):
        """Put this file back as it is now."""
        before = open(path, "rb").read() if fc_home.regular(path) else None

        def back():
            if before is None:
                fc_home.remove(path)
            else:
                with open(path, "wb") as handle:
                    handle.write(before)

        self.steps.append(back)

    def add(self, call, *args):
        self.steps.append(lambda: call(*args))

    def run(self):
        for step in reversed(self.steps):
            try:
                step()
            except (OSError, Refused) as error:
                self.notes.append(getattr(error, "message", str(error)))


def assignment(home, mate, path):
    """Refuse a folder that another id holds, or an id that has another folder."""
    marked = marker_of(path)
    if marked is not None and marked != mate:
        raise Refused("secondmate home %s is already marked for %s" % (path, marked or "unknown"))
    entries = registered(home)
    for entry in entries:
        if entry["id"] == mate and not fc_home.same(entry["home"], path):
            raise Refused("secondmate id %s is already registered to home %s; retire it before assigning %s" % (mate, entry["home"], path))
    for entry in entries:
        if entry["id"] != mate and fc_home.same(entry["home"], path):
            raise Refused("secondmate home %s is already registered to %s" % (path, entry["id"]))
        if fc_home.is_ancestor(entry["home"], path) or fc_home.is_ancestor(path, entry["home"]):
            raise Refused("secondmate home %s overlaps registered secondmate home %s for %s" % (path, entry["home"], entry["id"]))


def check_parent(home, path):
    record = channel.parent_record(os.path.join(path, fc_home.PARENT_MARKER))
    if record and record["route"] == "local" and not fc_home.same(record["parent_home"], home.path):
        raise Refused("secondmate home is bound to parent %s, not requested parent %s" % (fc_home.resolved(record["parent_home"]), fc_home.resolved(home.path)))


def add_worktree(path):
    root, commit = code_root()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    done = git(root, "worktree", "add", "--quiet", "--detach", path, commit)
    if done.returncode != 0:
        raise Refused("git worktree add could not make %s: %s" % (path, said(done)))


def seed(home, mate, folder, projects, no_projects=False, charter=None, scope=None):
    check_id(mate)
    check_projects_given(projects, no_projects)
    os.makedirs(home.state, exist_ok=True)
    with fc_home.lock(fc_home.registry_lock(home.state)):
        registered(home)
        sources = [source_project(home, name) for name in projects]
        undo = Undo()
        try:
            path = _seed(home, mate, folder, sources, no_projects, charter, scope, undo)
        except BaseException as error:
            undo.run()
            if undo.notes and isinstance(error, Refused):
                raise Refused("%s (and taking it back failed: %s)" % (error.message, "; ".join(undo.notes)), error.code)
            raise
    return {"id": mate, "home": path}


def _seed(home, mate, folder, sources, no_projects, charter, scope, undo):
    if folder == "-":
        root = code_root()[0]
        folder = os.path.join(os.path.dirname(root), os.path.basename(root) + ".secondmates", mate)
    path = fc_home.resolved(folder)
    check_home_path(home, path)
    if re.search(r"[;)\t\r\n]", path):
        raise Refused("secondmate home cannot contain ; ) or a line break: " + path)
    assignment(home, mate, path)
    if not os.path.lexists(path):
        undo.add(lambda: os.path.lexists(path) and _remove_home(path))
        add_worktree(path)
    elif not os.path.isdir(path):
        raise Refused("%s exists and is not a directory" % path)
    check_is_home(home, path)
    check_leaves(path)
    check_parent(home, path)
    brief = os.path.join(home.data, mate, "brief.md")
    if no_projects:
        check_projectless(path, brief)
    for name in fc_home.FOLDERS:
        if not os.path.isdir(os.path.join(path, name)):
            undo.add(rmtree, os.path.join(path, name))
        os.makedirs(os.path.join(path, name), exist_ok=True)
        ignore = os.path.join(path, name, ".gitignore")
        if not os.path.lexists(ignore):  # firstmate's repo ignores these folders; a skill's repo does not know them
            undo.file(ignore)
            fc_home.write(ignore, "*\n")
    for leaf in LEAVES:
        undo.file(os.path.join(path, leaf))
    undo.file(home.registry)

    if not os.path.isfile(brief):
        if not charter:
            raise Refused("no filled secondmate charter brief at %s; pass --charter, or write one with fc_secondmate.py brief and replace {TASK}" % brief)
        if not os.path.isdir(os.path.dirname(brief)):
            undo.add(os.rmdir, os.path.dirname(brief))
        undo.file(brief)
        scaffold(home, mate, [source["name"] for source in sources], no_projects, charter, scope, path)
    text = fc_home.read(brief)
    if "{TASK}" in text:
        raise Refused("secondmate charter brief at %s still contains {TASK}; fill it before seeding" % brief)
    summary, route = plain(charter or section(text, "Charter")), plain(scope or section(text, "Routing scope"))
    if not summary:
        raise Refused("secondmate charter brief at %s has an empty Charter section; fill it before seeding" % brief)
    if not route:
        raise Refused("secondmate charter brief at %s has an empty Routing scope section; fill it before seeding" % brief)

    for source in sources:
        target = check_destination(home, path, source["name"])
        if not os.path.lexists(target):
            undo.add(lambda made=target: os.path.lexists(made) and rmtree(made))
        clone(source, target)
    write_projects(path, sources)
    fc_home.write(os.path.join(path, "data", "charter.md"), text)
    channel.write_parent_record(path, home.path)
    fc_home.write(os.path.join(path, fc_home.MARKER), mate + "\n")
    entry = "- %s - %s (home: %s; scope: %s; projects: %s; added %s)\n" % (
        mate, summary, path, route, ", ".join(source["name"] for source in sources), datetime.date.today().isoformat())
    fc_home.write(home.registry, without(home.registry, mate) + entry)
    bindings(home.registry, mate, path)
    return path


# ------------------------------------------------------------- launch and liveness


def check_seeded(home, mate, path):
    """The home of a registered secondmate, fit to take work (validate_secondmate_home)."""
    if not os.path.isdir(path):
        raise Refused("secondmate home does not exist: " + path)
    check_home_path(home, path)
    check_folders(home, path)
    marked = marker_of(path)
    if marked is None:
        raise Refused("firstboat home %s is not a seeded secondmate home" % path)
    if marked != mate:
        raise Refused("firstboat home %s is marked for secondmate %s, expected %s" % (path, marked or "unknown", mate))
    if not os.path.isfile(os.path.join(path, SKILL_PAGE)):
        raise Refused("%s is not a firstboat home (missing %s)" % (path, SKILL_PAGE.replace(os.sep, "/")))


def check_charter(path):
    charter = os.path.join(path, "data", "charter.md")
    if not fc_home.regular(charter):
        raise Refused("secondmate home %s has no charter at %s" % (path, charter))
    return charter


def bring_up_to_date(path):
    """Before a launch: put the home on the parent's commit when that only moves it forward. Returns a note, None when it is there."""
    root, commit = code_root()
    wanted = git(root, "rev-parse", "--verify", commit + "^{commit}").stdout.strip()
    here = git(path, "rev-parse", "HEAD").stdout.strip()
    if not wanted or here == wanted:
        return None
    if git(path, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        return "home left at %s: it has changed files" % here[:12]
    branch = git(path, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
    default = git(path, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").stdout.strip().rpartition("/")[2] or "main"
    if branch and branch != default:
        return "home left at %s: it is on branch %s, work in flight" % (here[:12], branch)
    if git(path, "merge-base", "--is-ancestor", here, wanted).returncode != 0:
        return "home left at %s: %s is not ahead of it" % (here[:12], wanted[:12])
    done = git(path, "merge", "--quiet", "--ff-only", wanted) if branch else git(path, "checkout", "--quiet", "--detach", wanted)
    return "home left at %s: %s" % (here[:12], said(done)) if done.returncode else "home moved to %s" % wanted[:12]


def session_state(home, mate):
    """alive, dead (it ran and is gone), missing (nothing ever checked in), ambiguous or unreadable."""
    try:
        record = fc_launch.read_record(home.state, mate)
    except fc_launch.LaunchError:
        return "unreadable"
    if not record:
        return "missing"
    state = fc_launch.state_of(record)
    if state == "unknown":
        return "missing" if record.get("error") and not record.get("pid") and not fc_launch.in_flight(record) else "ambiguous"
    return "alive" if state == "alive" else "dead"


def start_command(mate, path, permission_mode, model):
    prompt = ("You are the persistent secondmate %s, a firstboat in its own home %s. Use the firstboat skill, whose page is skills/firstboat/SKILL.md "
              "in this folder. Read data/charter.md first and follow it: it says what you own and where your answers go." % (mate, path))
    return shlex.join(fc_launch.build_claude_argv(shutil.which("claude") or "claude", "fc-" + mate, prompt, permission_mode, False, model))


def _launch(home, mate, permission_mode=None, model=None, allow_once=False, dry_run=False, replaces=False):
    entry = next(entry for entry in bindings(home.registry, mate) if entry["id"] == mate)
    path = fc_home.resolved(entry["home"])
    check_seeded(home, mate, path)
    charter = check_charter(path)
    meta = home.meta(mate)
    if os.path.lexists(meta) and fc_home.get(meta, "kind") != "secondmate":
        raise Refused("%s belongs to another task" % meta)
    command, note = start_command(mate, path, permission_mode, model), None
    try:
        if replaces:  # every refusal comes before the stop, so a refused restart leaves the session running
            fc_launch.spawn(home.state, mate, path, charter, command=command, relaunch=True, replaces=True, preflight=True)
            fc_launch.stop(home.state, mate)
        if not dry_run:
            note = bring_up_to_date(path)
        # the terminal inherits this environment; the mate finds its own home from its folder
        away = {name: os.environ.pop(name) for name in list(os.environ) if name == "FC_HOME" or (name.startswith("FC_") and name.endswith("_OVERRIDE"))}
        try:
            result = fc_launch.spawn(home.state, mate, path, charter, command=command, allow_once=allow_once, dry_run=dry_run,
                                     relaunch=replaces, replaces=replaces)
        finally:
            os.environ.update(away)
    except fc_launch.LaunchError as error:
        raise Refused(error.message, error.code)
    if not dry_run:
        fc_home.write(meta, "".join("%s=%s\n" % pair for pair in (
            ("kind", "secondmate"), ("mode", "secondmate"), ("yolo", "off"), ("harness", "claude"), ("session", "fc-" + mate), ("worktree", path),
            ("home", path), ("projects", entry["projects"]), ("permission_mode", permission_mode or ""), ("model", model or ""),
            ("spawn_gen", "%d-%d" % (time.time(), os.getpid())))), 0o600)
    done = {key: result.get(key) for key in ("launched", "dry_run", "terminal", "terminal_command", "pid", "command", "cap") if key in result}
    return dict(done, id=mate, home=path, **({"note": note} if note else {}))


def launch(home, mate, **options):
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(fc_home.lock(fc_home.liveness_lock(home.state, mate), 0))
        except fc_home.Busy:
            raise Refused("another launch, check or retirement of %s is in progress" % mate)
        return _launch(home, mate, **options)


def restart(home, mate):
    """Replace the live session with a new one, with its recorded settings (fm-control.sh <id> relaunch)."""
    try:
        with fc_home.lock(fc_home.liveness_lock(home.state, mate), 0):
            meta, state = home.meta(mate), session_state(home, mate)
            if state != "alive":
                raise Refused("%s has no live session to replace (%s)" % (mate, state))
            return _launch(home, mate, fc_home.get(meta, "permission_mode") or None, fc_home.get(meta, "model") or None, replaces=True)
    except fc_home.Busy:
        raise Refused("another launch, check or retirement of %s is in progress" % mate)


def ledger(home, mate):
    return os.path.join(home.state, ".secondmate-relaunch-" + mate)


def mates(home):
    """The ids of the launched secondmates, from their .meta."""
    names = [os.path.basename(path)[:-len(".meta")] for path in glob.glob(os.path.join(glob.escape(home.state), "*.meta"))]
    return sorted(name for name in names if fc_home.get(home.meta(name), "kind") == "secondmate")


def relaunch(home, mate, wait=600):
    """Launch a dead one again with its recorded settings, one per home at a time, each attempt in the ledger first."""
    path = ledger(home, mate)
    if os.path.lexists(path) and not (fc_home.regular(path) and os.access(path, os.R_OK)):
        raise Refused("relaunch ledger %s is unreadable" % path)
    with fc_home.lock(os.path.join(home.state, ".secondmate-relaunch.lock"), wait):
        fc_home.append(path, "%d\tattempt" % time.time())
        meta = home.meta(mate)
        try:
            result = _launch(home, mate, fc_home.get(meta, "permission_mode") or None, fc_home.get(meta, "model") or None)
        except (Refused, OSError):
            fc_home.append(path, "%d\tfailed" % time.time())
            raise
        fc_home.append(path, "%d\trelaunched" % time.time())
        return result


def liveness(home, check=False, wait=600):
    rows, code = [], 0
    for mate in mates(home):
        row = {"id": mate}
        rows.append(row)
        try:
            with fc_home.lock(fc_home.liveness_lock(home.state, mate), 0):
                row["state"] = session_state(home, mate)
                if row["state"] not in ("dead", "missing"):
                    row["did"] = "nothing" if row["state"] == "alive" else "skipped: its session cannot be proven gone"
                elif check:
                    row["did"] = "nothing: --check"
                else:
                    try:
                        row["pid"] = relaunch(home, mate, wait).get("pid")
                        row["did"] = "relaunched"
                    except (Refused, OSError) as error:
                        row["did"], code = "failed: %s" % getattr(error, "message", error), 3
        except fc_home.Busy:
            row.update(state="unknown", did="skipped: another launch or check of it is in progress")
    return {"secondmates": rows, "exit": code}


# -------------------------------------------------------------------- retirement


def check_removal(home, path, mate, registry):
    """The folder is this secondmate's seeded home, and deleting it takes nothing else away."""
    if fc_home.is_root(path):
        raise Refused("unsafe secondmate home removal target " + path)
    check_place(home, path, "secondmate home removal target")
    marked = marker_of(path)
    if marked is None:
        raise Refused("unsafe secondmate home removal target %s is not a seeded secondmate home" % path)
    if marked != mate:
        raise Refused("unsafe secondmate home removal target %s is marked for secondmate %s, expected %s" % (path, marked or "unknown", mate))
    if os.path.lexists(registry):
        bindings(registry, mate, path)
    check_folders(home, path)
    inner = os.path.join(path, "data", "secondmates.md")
    for entry in bindings(inner) if os.path.lexists(inner) else []:
        if fc_home.is_ancestor(path, entry["home"]):
            raise Refused("unsafe secondmate home removal target %s contains registered secondmate home %s for %s" % (path, entry["home"], entry["id"]))


def children(path):
    """The unfinished work in a secondmate's home: {"open": what it is, "sessions": [(state dir, slug)], "worktrees": [(repo, folder)], "mates": [ids]}."""
    found = {"open": [], "sessions": [], "worktrees": [], "mates": []}
    inner = fc_home.Home(path, overrides=False)
    if os.path.lexists(inner.state) and not os.path.isdir(inner.state):
        raise Refused("secondmate home %s has a non-directory state path" % path)
    found["mates"] = [entry["id"] for entry in registered(inner)]
    found["open"] += ["secondmate " + name for name in found["mates"]]
    for meta in sorted(glob.glob(os.path.join(glob.escape(inner.state), "*.meta"))):
        name = os.path.basename(meta)[:-len(".meta")]
        if name not in found["mates"]:
            found["open"].append("task record " + os.path.basename(meta))
    for repo in sorted(glob.glob(os.path.join(glob.escape(path), "projects", "*"))) + [path]:
        state = os.path.join(repo, ".firstclaude")
        if os.path.lexists(os.path.join(state, "crew.md")):
            try:
                tasks = fc_task.list_all(repo)["tasks"]
            except Exception as error:
                raise Refused("the tasks of %s cannot be read: %s" % (repo, getattr(error, "message", error)))
            found["open"] += ["task %s (%s)" % (task["task"], task["state"]) for task in tasks if task["state"] not in ("landed", "dropped")]
        for record in sorted(glob.glob(os.path.join(glob.escape(state), "pids", "*.json"))):
            slug = os.path.basename(record)[:-len(".json")]
            try:
                kept = fc_launch.read_record(state, slug)
            except fc_launch.LaunchError as error:
                raise Refused(error.message)
            if kept and (fc_launch.state_of(kept) != "gone" or fc_launch.in_flight(kept)):
                found["sessions"].append((state, slug))
                found["open"].append("session " + slug)
        if repo != path and os.path.isdir(repo):
            for tree in worktrees(repo)[1:]:
                if os.path.isdir(tree):
                    found["worktrees"].append((repo, tree))
                    found["open"].append("worktree " + tree)
    return found


def stop_session(state, slug):
    try:
        if fc_launch.read_record(state, slug):
            fc_launch.stop(state, slug, clear=True)
    except fc_launch.LaunchError as error:
        raise Refused(error.message)


def unanswered(home, mate):
    folder = pending.folder(home.state)
    if os.path.lexists(folder) and (os.path.islink(folder) or not os.path.isdir(folder)):
        raise Refused("pending-replies recovery directory is unsafe")
    return [corr for corr in pending.records(home.state, mate) if not pending.try_resolve(home.state, corr)]


def discard_children(home, path, found):
    """--force: check everything first, then end the sessions, give the worktrees back and retire nested secondmates."""
    for _, tree in found["worktrees"]:
        if not fc_home.is_ancestor(path, tree):
            check_place(home, tree, "child worktree removal target")
    for state, slug in found["sessions"]:
        stop_session(state, slug)
    for repo, tree in found["worktrees"]:
        done = git(repo, "worktree", "remove", "--force", tree)
        if done.returncode != 0:
            raise Refused("child worktree %s could not be removed: %s" % (tree, said(done)))
    inner = fc_home.Home(path, overrides=False)
    for name in found["mates"]:
        retire(inner, name, force=True)


def check_tree(home, mate, path):
    """Every nested secondmate can be retired too, before the first session of any is stopped."""
    inner = fc_home.Home(path, overrides=False)
    for entry in registered(inner):
        check_removal(home, entry["home"], entry["id"], inner.registry)
        children(entry["home"])
        check_tree(home, entry["id"], entry["home"])


def retire(home, mate, force=False):
    check_id(mate)
    try:
        with fc_home.lock(fc_home.liveness_lock(home.state, mate), 0), fc_home.lock(fc_home.registry_lock(home.state)), \
                fc_home.lock(fc_home.handoff_lock(home.state, mate)):
            return _retire(home, mate, force)
    except fc_home.Busy:
        raise Refused("a secondmate liveness check is in progress for %s; nothing was changed, retry" % mate)


def _retire(home, mate, force):
    entry = next(entry for entry in bindings(home.registry, mate) if entry["id"] == mate)
    path, meta = fc_home.resolved(entry["home"]), home.meta(mate)
    if os.path.lexists(meta):
        if not fc_home.regular(meta) or fc_home.get(meta, "kind") != "secondmate":
            raise Refused("%s is not the record of a secondmate" % meta)
        if not fc_home.same(fc_home.get(meta, "home"), path):
            raise Refused("secondmate %s is registered at %s, not %s" % (mate, path, fc_home.get(meta, "home")))
    owed = unanswered(home, mate)
    there = os.path.lexists(path)
    if there:
        check_removal(home, path, mate, home.registry)
        found = children(path)
        if force:
            check_tree(home, mate, path)
        elif found["open"]:
            raise Refused("secondmate %s still has in-flight work: %s. Let that home finish or explicitly discard with --force" % (mate, "; ".join(found["open"])))
        elif os.path.isdir(os.path.join(path, "state")):
            left = fc_inactive_reconcile.scan(path, wait=fc_inactive_reconcile.LOCK_WAIT)
            if left.get("busy") or left["owed"]:
                raise Refused("%s's final outcome has not reached the parent channel; retaining every durable task record so a rerun can retry the delivery"
                              % (", ".join(left.get("owed") or [mate])))
    if owed and not force:
        raise Refused("secondmate %s still has an unresolved routed reply: %s" % (mate, ", ".join(owed)))
    stop_session(home.state, mate)
    if there:
        if force:
            discard_children(home, path, found)
        remove_home(path, mate)
    # the home is gone: only now the records that a retry would need
    for corr in pending.records(home.state, mate):
        fc_home.remove(pending.confirmation(home.state, corr))
        fc_home.remove(pending.path(home.state, corr))
    fc_home.remove(os.path.join(home.state, ".backlog-handoff-%s.wake-pending" % mate))
    fc_home.write(home.registry, without(home.registry, mate))
    log = os.path.join(home.data, mate, "status.log")
    if fc_home.regular(home.status(mate)):
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a", encoding="utf-8", errors="surrogateescape", newline="") as handle:
            handle.write(fc_home.read(home.status(mate)))
        fc_home.remove(home.status(mate))
    for left in (ledger(home, mate), fc_launch.record_path(home.state, mate), meta):
        fc_home.remove(left)
    return {"id": mate, "retired": True, "home": path}


# ------------------------------------------------------------------ command line


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fc_secondmate.py", description="A firstboat in its own home folder.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "validate", "brief", "seed", "launch", "restart", "liveness", "retire"):
        one = commands.add_parser(name)
        one.add_argument("--home")
        if name in ("brief", "seed", "launch", "restart", "retire"):
            one.add_argument("id")
        if name == "seed":
            one.add_argument("folder")
        if name in ("brief", "seed"):
            one.add_argument("projects", nargs="*")
            one.add_argument("--no-projects", action="store_true")
            one.add_argument("--charter")
            one.add_argument("--scope")
        if name == "launch":
            one.add_argument("--permission-mode")
            one.add_argument("--model")
            one.add_argument("--allow-once", action="store_true")
            one.add_argument("--dry-run", action="store_true")
        if name == "liveness":
            one.add_argument("--check", action="store_true")
        if name == "retire":
            one.add_argument("--force", action="store_true")
    given = parser.parse_args(argv)
    home = fc_home.Home(given.home)
    if given.command == "list":
        return fc_home.run(lambda: {"secondmates": [dict(entry, state=session_state(home, entry["id"])) for entry in registered(home)]})
    if given.command == "validate":
        return fc_home.run(lambda: {"valid": len(registered(home))})
    if given.command == "brief":
        return fc_home.run(lambda: {"brief": scaffold(home, given.id, given.projects, given.no_projects, given.charter, given.scope)})
    if given.command == "seed":
        return fc_home.run(seed, home, given.id, given.folder, given.projects, given.no_projects, given.charter, given.scope)
    if given.command == "launch":
        return fc_home.run(launch, home, given.id, permission_mode=given.permission_mode, model=given.model, allow_once=given.allow_once,
                           dry_run=given.dry_run)
    if given.command == "restart":
        return fc_home.run(restart, home, given.id)
    if given.command == "liveness":
        return fc_home.run(liveness, home, given.check)
    return fc_home.run(retire, home, given.id, given.force)


if __name__ == "__main__":
    sys.exit(main())
