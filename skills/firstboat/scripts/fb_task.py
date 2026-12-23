#!/usr/bin/env python3
"""fb_task.py - the tasks, their briefs, the owner's decisions and the board. It never talks to a boat.

  python fb_task.py add --task S --project P --kind ship|scout (--ask T | --ask-file PATH) --step T [--step T ...]
                        [--out-of-scope T ...] --done-when T --proof T [--waits-on S ...] [--model sonnet|opus|fable]
                        [--effort low|medium|high|xhigh|max] [--rule N|default] [--pull-request on|off]
      a new task in state waiting, and its brief, <home>/briefs/<slug>.md, from fb_brief_template.md
      its last section is the owner's standing text, when there is one (fb_brief_include.py)
      a ship in a project with the glendonize harness (fb_harness.py) may leave --proof out: its own free gate is the proof, and the
      brief names it with the rule for the targeted drills; a --proof that is not one of its own test commands is refused
      --model and --effort are the crewmate's own Claude, kept with the task. Without --model the owner's rules file picks both
      (fb_crew_dispatch.py; --rule names the rule that fits; refused, with the rules, when neither says); no file: sonnet for a
      ship, opus for a scout, and Claude's own effort
      --pull-request on|off: this task of the order ('as pull requests') lands as a pull request, or not, whatever its project says (fb_pull.py)
  python fb_task.py append --task S --heading H --text T    a dated section at the end of the brief (fb_crew.py send delivers it)
  python fb_task.py state --task S --to X [--note T]        move a task, only along NEXT; "order_cost" when a drop ends the order
  python fb_task.py model --task S --to sonnet|opus|fable   the model of the next start of its Claude
  python fb_task.py note --task S --text T                  one line in the task's history
  python fb_task.py next                                    the waiting tasks that may start now
  python fb_task.py ask --question T [--task S] [--recommendation T]
  python fb_task.py answer --id D1 --text T                 store the owner's words (fb_crew.py answer tells the boat)
  python fb_task.py list                                    every task and decision; "laptop": the .firstclaude tasks (laptop_rows)
  python fb_task.py board                                   plain text for the first mate: the boat tasks and, where a project
                                                            holds a .firstclaude/, the laptop's tasks and open decisions, each
                                                            line with its place (boat-2, laptop: <crewmate>); then, under
                                                            Worktrees, it removes the finished worktrees of each such project
                                                            (fc_sweep.py) and says in one line what went and what stays
  python fb_task.py told                                    what the owner typed to a boat in the live view and firstboat
                                                            has not read yet; afterwards it counts as read (the board shows it until then)
  python fb_task.py help   (or no command at all)          the short page of /firstboat help: the commands, right now, the next step

Every command but board and help prints one JSON line. help reads only: it works with no firstboat folder at all and while
the night boat is on duty, starts and changes nothing and never asks Boat. Exit codes are in fb_common.py: 2 bad input, 3 refused by a rule,
4 a file or the state is damaged, 6 the lock is busy.

For the other scripts: brief_path, set_state (inside their own change() block), NEXT, is_over, free_places.
The shape of the brief and the crew rules follow fc_brief.py. Python 3, standard library only.
"""

import argparse
import os
import re
import sys
import textwrap
import time

import fb_brief_include
import fb_common
import fb_crew_dispatch
import fb_harness
import fb_usage_warner
import fc_lease_lib
from fb_common import BAD_INPUT, BAD_STATE, REFUSED, FirstboatError

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fb_brief_template.md")

# The allowed moves. landed is for a ship only. Back to waiting means: the task's boat is lost.
NEXT = {
    "waiting": ("sent", "dropped"),
    "sent": ("working", "question", "reported", "waiting", "dropped"),
    "working": ("question", "reported", "waiting", "dropped"),
    "question": ("working", "reported", "waiting", "dropped"),   # waiting: the boat vanished while the question was open
    "reported": ("checked", "working", "dropped"),
    "checked": ("landed", "reported", "working", "dropped"),   # reported: a new check failed, the base had moved
    "landed": (),
    "dropped": (),
}
COUNTS_AS_RUNNING = ("starting", "running", "stopping", "unknown", "error")


# ---------------------------------------------------------------- for the other scripts

def brief_path(slug):
    return os.path.join(fb_common.home(), "briefs", fb_common.check_slug(slug) + ".md")


MODELS, EFFORTS = fb_crew_dispatch.MODELS, fb_crew_dispatch.EFFORTS    # what `claude --model` and `--effort` take (claude --help)


def model_of(task):
    """The model of the task's crewmate: the one named at add, else sonnet for a ship and opus for a scout."""
    return task.get("model") or ("opus" if task["kind"] == "scout" else "sonnet")


def succeeded(task):
    return task["state"] == "landed" or (task["kind"] == "scout" and task["state"] == "checked")


def pr_open(task):
    """The task's pull request is open on GitHub (fb_pull.py): it lands when the owner merges it there."""
    return (task.get("pull_request") or {}).get("state") == "open"


def is_over(task):
    return task["state"] == "dropped" or succeeded(task)


def satisfied(task, state=None):
    """A task that others may build on: over, or (at night) merged into the night branch with its proof passed. A pull request merged on
    GitHub counts once the owner's local base holds it (fb_pull.waits_for_pull): a new task starts from that base."""
    if (task.get("pull_request") or {}).get("state") == "merged" and task["state"] == "landed":
        import fb_pull
        return fb_pull.waits_for_pull(state if state is not None else fb_common.load(), task) is None
    return is_over(task) or bool(task.get("night_merged"))


# ---------------------------------------------------------------- the laptop's tasks (firstclaude's .firstclaude/crew.md)

LAPTOP = "laptop:"    # --waits-on laptop:<slug>: a row of the Tasks table in <project>/.firstclaude/crew.md
LAPTOP_LIVE = ("sent", "working")    # a crewmate on the laptop works: it stops when the laptop goes off


def laptop_slug(dep):
    """The laptop slug of a dependency, or None for a boat task."""
    return dep[len(LAPTOP):] if dep.startswith(LAPTOP) else None


def laptop_done(row):
    """A laptop row others may build on: landed for a ship, reported for a scout (a scout is never landed)."""
    return row["state"] == ("reported" if row.get("kind") == "scout" else "landed")


def read_crew(path):
    """The Tasks rows of <path>/.firstclaude/crew.md through fc_task's reader. Raises fc_task.TaskError when it cannot be read."""
    import fc_task
    return [dict(row, state=row.get("state", "").strip().lower()) for row in fc_task.list_all(path)["tasks"]]


def laptop_projects(state):
    """[{name, path}] of every project that holds a .firstclaude/: the cwd, the allowed projects and firstclaude's registry.
    Reads only: a missing or unreadable registry is no project, and <cfg>/firstclaude is never created."""
    # one folder, one name: the allowed name first (boat tasks use it), then the registry's, then the cwd's folder name
    found = [(name, row.get("path") or "") for name, row in state["projects"].items()]
    try:
        import fc_projects
        found += [(row["name"], row["path"]) for row in fc_projects.read_projects()]
    except Exception:   # noqa: BLE001 - the registry is the laptop crew's; a damaged one does not stop the board
        pass
    found.append((os.path.basename(os.path.abspath(os.getcwd())), os.getcwd()))
    projects, seen = [], set()
    for name, path in found:
        if not path or not os.path.isdir(os.path.join(path, ".firstclaude")):
            continue
        real = os.path.normcase(os.path.realpath(path))
        if real not in seen:
            seen.add(real)
            projects.append({"name": name, "path": path})
    return projects


def laptop_rows(state):
    """The .firstclaude tasks of every project that holds one, each with its project and place ("laptop: <crewmate>").
    A crew.md that cannot be read is one row {"project", "path", "error": "cannot read <project>: ..."}."""
    rows = []
    for project in laptop_projects(state):
        try:
            tasks = read_crew(project["path"])
        except Exception as error:   # noqa: BLE001 - a damaged table names its project; the rest of the board stands
            rows.append({"project": project["name"], "path": project["path"],
                         "error": "cannot read %s: %s" % (project["name"], short(getattr(error, "message", str(error)), 120))})
            continue
        for row in tasks:
            rows.append({"project": project["name"], "path": project["path"], "slug": row.get("task", ""), "kind": row.get("kind", ""),
                         "crewmate": row.get("crewmate", ""), "state": row["state"], "place": "laptop: %s" % (row.get("crewmate") or "-")})
            name = copilot_name(row.get("crewmate"))
            if name and row["state"] not in ("landed", "dropped"):
                import fb_copilot
                rows[-1]["copilot"] = fb_copilot.crew_word(name)    # "Copilot working, opus": its own state and model
    return rows


def copilot_name(crewmate):
    """A GitHub Copilot crewmate on the laptop (fb_copilot.py task): its name, else None."""
    import fb_copilot
    return fb_copilot.copilot_of(crewmate)


def laptop_decisions(state):
    """The open rows of each laptop project's decisions.md: [{project, id, task, question, recommendation}]."""
    found = []
    for project in laptop_projects(state):
        try:
            import fc_decisions
            rows = fc_decisions.load(fc_decisions.path_of(project["path"]))[2]
        except Exception:   # noqa: BLE001 - no decisions.md yet, or a damaged one: the crew.md line names a damaged project
            continue
        found += [{"project": project["name"], "id": row["id"], "task": row.get("task", ""), "question": row.get("question", ""),
                   "recommendation": row.get("recommendation", "")} for row in rows if row.get("state", "").lower() == "open"]
    return found


def laptop_dep(state, task, slug, cache=None):
    """The row of `slug` in the crew.md of the task's project, or None when it is not there or cannot be read."""
    path = (state["projects"].get(task.get("project")) or {}).get("path")
    if not path:
        return None
    cache = {} if cache is None else cache
    if path not in cache:
        try:
            cache[path] = {row.get("task"): row for row in read_crew(path)}
        except Exception:   # noqa: BLE001 - unreadable: the task waits, it never starts on a guess
            cache[path] = {}
    return cache[path].get(slug)


def dep_status(state, task, dep, cache=None):
    """"done", "dropped" or "pending" for one thing a task waits on: a boat task, or laptop:<slug>."""
    slug = laptop_slug(dep)
    if slug is not None:
        row = laptop_dep(state, task, slug, cache)
        if row is None:
            return "pending"
        return "done" if laptop_done(row) else "dropped" if row["state"] == "dropped" else "pending"
    other = next((row for row in state["tasks"] if row["slug"] == dep), None)
    if other is None:
        return "pending"
    return "dropped" if other["state"] == "dropped" else "done" if satisfied(other, state) else "pending"


def free_places(state):
    """The night boat's boat stands on top of the maximum. While the owner is away, the cap of the away record holds too."""
    import fb_afk_contract
    running = sum(1 for boat in state["boats"] if boat["state"] in COUNTS_AS_RUNNING and boat.get("kind") != "captain")
    free, caps = state["settings"]["max"] - running, fb_afk_contract.away_caps()
    if caps:
        free = min(free, caps["workers"] - fb_afk_contract.live_ordinary_workers(state))
    return max(0, free)


def set_state(state, task, to, note=""):
    """Move a task (its row or its slug) in a loaded state. Returns True when it moved, False when it was there already."""
    if isinstance(task, str):
        task = fb_common.find_task(state, task)
    old = task["state"]
    if to not in NEXT:
        raise FirstboatError(BAD_INPUT, "no such task state: %s (one of %s)" % (to, ", ".join(NEXT)))
    if to == old:
        return False
    if to not in NEXT[old]:
        raise FirstboatError(REFUSED, "%s cannot go from %s to %s; allowed: %s"
                             % (task["slug"], old, to, ", ".join(NEXT[old]) or "nothing, it is over"))
    if to == "landed" and task["kind"] != "ship":
        raise FirstboatError(REFUSED, "%s is a scout: it has nothing to land, checked is its end" % task["slug"])
    task["state"] = to
    fb_common.add_history(task, "%s -> %s%s" % (old, to, "; " + fb_common.scrub(note) if note else ""))
    return True


def extend_brief(task, heading, text):
    """A dated section at the end of the task's brief on the laptop (inside the caller's change() block). Returns its path."""
    path = brief_path(task["slug"])
    try:
        old = fb_common.read_text(path)
    except FileNotFoundError:
        raise FirstboatError(BAD_STATE, "the brief is gone: %s" % path)
    gap = "\n" if old.endswith("\n") else "\n\n"
    fb_common.write_text(path, "%s%s## %s (%s)\n\n%s\n" % (old, gap, heading, fb_common.stamp(), text))
    fb_common.add_history(task, "brief extended: " + heading)
    return path


# ---------------------------------------------------------------- what the owner typed to a boat in the live view

TOLD_HEADING = "The owner told the boat directly"


def told_by_owner(state, boat, slug, text):
    """Keep a message the owner typed to a boat (after it arrived there): in the state, unread, and in the task's brief under
    TOLD_HEADING, so that the check is made against it too. Inside the caller's change() block. Returns the row."""
    rows = state.setdefault("told", [])
    clean = fb_common.scrub(text).strip()
    row = {"id": "M%d" % (1 + max([int(old["id"][1:]) for old in rows] or [0])), "boat": boat, "task": slug, "time": fb_common.stamp(),
           "text": clean, "read": False}
    rows.append(row)
    task = next((task for task in state["tasks"] if task["slug"] == slug), None) if slug else None
    if task is not None:
        try:
            extend_brief(task, TOLD_HEADING, clean)
        except FirstboatError:
            row["brief"] = "the brief on the laptop is gone"
    return row


def unread(state):
    return [row for row in state.get("told", []) if not row.get("read")]


def cmd_told(args):
    """The owner's messages firstboat has not read yet; they count as read once printed."""
    with fb_common.change() as state:
        rows = unread(state)
        for row in rows:
            row["read"] = True
    fb_common.emit({"ok": True, "told": [{key: value for key, value in row.items() if key != "read"} for row in rows]})
    return 0


# ---------------------------------------------------------------- the brief

def render(template, kind, values):
    """The template filled in. A line starting with ?ship or ?scout stays only for that kind.
    One pass, so braces inside a value are never expanded."""
    lines = []
    for line in template.splitlines():
        match = re.match(r"\?(ship|scout) ", line)
        if match and match.group(1) != kind:
            continue
        lines.append(line[match.end():] if match else line)
    return re.sub(r"\{([a-z_]+)\}", lambda found: values[found.group(1)], "\n".join(lines) + "\n")


def standing_text(repo):
    """The owner's standing text for every brief (fb_brief_include.py)."""
    try:
        return fb_brief_include.read_brief_include(repo)
    except fb_brief_include.IncludeError as error:
        raise FirstboatError(BAD_INPUT, str(error))


def brief_text(task, include=""):
    steps = "\n".join("%d. %s" % (number, step) for number, step in enumerate(task["steps"], 1))
    # a boat has python3 and no python; on the laptop fb_land.py takes both names
    proof = re.sub(r"^python(?=\s)", "python3", task["proof"]) if task["kind"] == "ship" else task["proof"]
    outside = "\n".join("- " + item for item in task["out_of_scope"]) or "- Everything the ask does not name."
    if task.get("proof_rule"):
        proof += "\n\n" + task["proof_rule"]
    text = render(fb_common.read_text(TEMPLATE), task["kind"], {
        "slug": task["slug"], "kind": task["kind"], "project": task["project"], "ask": task["ask"], "steps": steps,
        "out_of_scope": outside, "done_when": task["done_when"], "proof": proof})
    return fb_brief_include.append_brief_include(text, include)


# ---------------------------------------------------------------- input

def ask_value(args):
    if args.ask_file is None:
        return fb_common.own_words("--ask", args.ask)
    try:
        return fb_common.own_words("--ask-file", fb_common.read_text(args.ask_file))
    except (OSError, UnicodeDecodeError) as error:
        raise FirstboatError(BAD_INPUT, "--ask-file cannot be read as UTF-8 text: %s" % error)


# ---------------------------------------------------------------- commands

def cmd_add(args):
    slug = fb_common.check_slug(args.task)
    task = {
        "slug": slug, "kind": args.kind, "project": args.project, "state": "waiting", "ask": ask_value(args),
        "steps": [fb_common.own_words("--step", step) for step in args.step],
        "out_of_scope": [fb_common.own_words("--out-of-scope", item) for item in args.out_of_scope],
        "done_when": fb_common.own_words("--done-when", args.done_when), "proof": None if args.proof is None else fb_common.own_words("--proof", args.proof),
        "waits_on": list(dict.fromkeys(args.waits_on)), "model": None, "effort": None, "boat": None, "commit": None, "history": [],
        "created": fb_common.stamp()}
    if args.pull_request is not None:
        import fb_pull
        task["as_pull_request"] = fb_pull.order_value(args.pull_request)
    before = fb_common.load()    # the choice may ask the owner's model provider, and no network call belongs inside change()
    if args.project in before["projects"] and all(row["slug"] != slug for row in before["tasks"]):
        chosen = fb_crew_dispatch.choose(args.kind, args.project, before["projects"][args.project].get("path"),
                                         lambda: brief_text(dict(task, proof=task["proof"] or "")), args.model, args.effort, args.rule)
        task.update(model=chosen["model"], effort=chosen["effort"])
    with fb_common.change() as state:
        if args.project not in state["projects"]:
            raise FirstboatError(REFUSED, "the project %s is not allowed: the owner allows it first (fb_boat.py allow)" % args.project)
        if task["kind"] == "ship":
            task["proof"], rule = fb_harness.for_add(state["projects"][args.project]["path"], "HEAD", task["proof"])
            task.update({"proof_rule": rule} if rule else {})
        elif task["proof"] is None:
            raise FirstboatError(BAD_INPUT, "--proof is needed: for a scout, the sentence that says how the report shows it is complete")
        known = {row["slug"] for row in state["tasks"]}
        if slug in known:
            raise FirstboatError(REFUSED, "there is already a task named %s; a name is used once, also after its task is over" % slug)
        # a new task can wait only on older ones, so a circle cannot arise
        for other in task["waits_on"]:
            laptop = laptop_slug(other)
            if laptop is not None:
                path = state["projects"][args.project].get("path") or ""
                try:
                    there = any(row.get("task") == laptop for row in read_crew(path))
                except Exception as error:   # noqa: BLE001 - fc_task.TaskError: no crew.md, or a damaged one
                    raise FirstboatError(BAD_INPUT, "--waits-on %s: %s" % (other, getattr(error, "message", error)))
                if not there:
                    raise FirstboatError(BAD_INPUT, "--waits-on %s: no task %s in %s" % (other, laptop, os.path.join(path, ".firstclaude", "crew.md")))
                continue
            if other == slug:
                raise FirstboatError(BAD_INPUT, "%s cannot wait on itself" % slug)
            if other not in known:
                raise FirstboatError(BAD_INPUT, "--waits-on: no task named %s" % other)
        fb_common.add_history(task, "added")
        brief = brief_text(task, standing_text(state["projects"][args.project].get("path")))
        fb_common.write_text(brief_path(slug), brief)   # if this fails, no row is written
        state["tasks"].append(task)
    record = {"ok": True, "task": slug, "state": "waiting", "brief": brief_path(slug), "model": task["model"], "effort": task["effort"],
              "picked_by": chosen["dispatch"]}
    fb_common.emit(dict(record, **login_warning(brief)))
    return 0


def login_warning(text):
    """The brief is the owner's text and stays as it is, so firstboat is told in time."""
    if fb_common.scrub(text) == text:
        return {}
    return {"warning": "the brief holds something that looks like a login, and it goes to a boat as it is: take it out before you dispatch"}


def cmd_append(args):
    heading = " ".join(fb_common.own_words("--heading", args.heading).split())
    text = fb_common.own_words("--text", args.text)
    with fb_common.change() as state:
        task = fb_common.find_task(state, args.task)
        if task["state"] in ("landed", "dropped"):
            raise FirstboatError(REFUSED, "%s is %s; a further wish is a new task" % (args.task, task["state"]))
        path = extend_brief(task, heading, text)
    fb_common.emit(dict({"ok": True, "task": args.task, "brief": path, "then": "fb_crew.py send --task " + args.task}, **login_warning(text)))
    return 0


def tell_parent(slugs):
    """In a secondmate's home: what became of these tasks goes to the parent channel now (fc_inactive_reconcile.py). None, or what did
    not arrive; the outcome itself is written, and the watcher tries again."""
    import fc_inactive_reconcile
    state, failed = fb_common.load(), []
    for slug in slugs:
        project = state["projects"].get(fb_common.find_task(state, slug)["project"]) or {}
        why = fc_inactive_reconcile.published(project["path"], slug) if project.get("path") else None
        failed += [why] if why else []
    return "; ".join(failed) or None


def cmd_state(args):
    with fb_common.change() as state:
        changed = set_state(state, args.task, args.to, args.note)
    record = {"ok": True, "task": args.task, "state": args.to, "changed": changed}
    parent = tell_parent([args.task])
    if parent:
        record["parent"] = parent
    if changed and args.to in ("dropped", "landed"):
        import fb_pipeline_spend
        fb_pipeline_spend.record_over()   # never raises
        try:
            import fb_money
            ended = fb_money.end_of_order(fb_common.load(), args.task)
        except Exception:   # noqa: BLE001 - the move is written; the cost line is extra
            ended = None
        if ended:
            record["order_cost"] = ended   # the last task of the order: firstboat says it in one line
    fb_common.emit(record)
    return 0


def cmd_model(args):
    """The model for the next start or restart of the task's Claude (a used-up limit: the next one)."""
    with fb_common.change() as state:
        task = fb_common.find_task(state, args.task)
        old = model_of(task)
        task["model"] = args.to
        fb_common.add_history(task, "model %s -> %s" % (old, args.to))
    fb_common.emit({"ok": True, "task": args.task, "model": args.to})
    return 0


def cmd_note(args):
    text = fb_common.scrub(fb_common.own_words("--text", args.text))
    with fb_common.change() as state:
        fb_common.add_history(fb_common.find_task(state, args.task), text)
    fb_common.emit({"ok": True, "task": args.task})
    return 0


def to_wake(state, task):
    """The task was begun, its boat is stopped, and no decision of the owner is open for it."""
    if task["state"] not in ("sent", "working", "question"):
        return False
    boat = fb_common.task_boat(state, task["slug"])
    asked = any(row["task"] == task["slug"] and row["state"] == "open" for row in state["decisions"])
    return bool(boat) and boat["state"] == "stopped" and not asked


def plan(state):
    """Which waiting tasks may start now. "continue": the start of these broke off, they hold a running boat already.
    "wake": begun tasks on a stopped boat that wait for nobody but a free place; they get theirs before a new task."""
    places = free_places(state)
    ready, going_on, blocked, waiting, undecided = [], [], [], [], []
    cache = {}    # one read of each crew.md per plan
    for task in state["tasks"]:
        if task["state"] != "waiting":
            continue
        if any(row["task"] == task["slug"] and row["state"] == "open" for row in state["decisions"]):
            undecided.append(task["slug"])   # the owner has not answered: no paid boat for it yet
            continue
        found = {dep: dep_status(state, task, dep, cache) for dep in task["waits_on"]}
        dropped = [dep for dep in task["waits_on"] if found[dep] == "dropped"]
        pending = [dep for dep in task["waits_on"] if found[dep] == "pending"]
        boat = fb_common.task_boat(state, task["slug"])
        if dropped:
            blocked.append({"task": task["slug"], "dropped": dropped})
        elif pending:
            pulls = pull_waits(state, [row for row in state["tasks"] if row["slug"] in pending])
            waiting.append(dict({"task": task["slug"], "on": pending}, **({"why": pulls} if pulls else {})))
        elif boat and boat["state"] in COUNTS_AS_RUNNING:
            going_on.append(task["slug"])
        else:
            ready.append(task["slug"])
    wake = [task["slug"] for task in state["tasks"] if to_wake(state, task)]
    left = max(0, places - len(wake))
    return {"free_places": places, "wake": wake, "next": ready[:left], "continue": going_on,
            "waiting_for_place": len(ready[left:]), "waiting": waiting, "blocked": blocked, "undecided": undecided}


def pull_waits(state, tasks):
    """"waits for your pull of <project>: <the pull line>" for the tasks merged on GitHub that the local base does not hold yet, else ""."""
    import fb_pull
    lines = []
    for task in tasks:
        line = fb_pull.waits_for_pull(state, task)
        if line and "waits for your pull of %s: %s" % (task["project"], line) not in lines:
            lines.append("waits for your pull of %s: %s" % (task["project"], line))
    return "; ".join(lines)


def cmd_next(args):
    fb_common.emit(dict({"ok": True}, **plan(fb_common.load())))
    return 0


def cmd_list(args):
    state = fb_common.load()
    tasks = [dict(task, over=is_over(task), brief=brief_path(task["slug"])) for task in state["tasks"]]
    fb_common.emit({"ok": True, "tasks": tasks, "laptop": laptop_rows(state), "decisions": state["decisions"]})
    return 0


def cmd_ask(args):
    # a question often comes from a boat, so it is scrubbed before it is stored
    question = fb_common.scrub(fb_common.own_words("--question", args.question))
    recommendation = fb_common.scrub(args.recommendation)
    with fb_common.change() as state:
        if args.task is not None:
            fb_common.find_task(state, args.task)
        for row in state["decisions"]:
            if row["state"] == "open" and row["task"] == args.task and same_words(row["question"], question):
                raise FirstboatError(REFUSED, "this question is already open as %s" % row["id"], id=row["id"])
        number = 1 + max([int(row["id"][1:]) for row in state["decisions"]], default=0)
        row = {"id": "D%d" % number, "task": args.task, "question": question, "recommendation": recommendation,
               "state": "open", "asked": fb_common.stamp(), "answer": "", "answered": ""}
        state["decisions"].append(row)
    import fb_afk_start
    fb_afk_start.escalate_while_away("%s: needs-decision [%s]: %s" % (args.task or "-", row["id"], question))
    fb_common.emit({"ok": True, "id": row["id"], "task": args.task})
    return 0


def same_words(one, other):
    return one.casefold().split() == other.casefold().split()


def cmd_answer(args):
    text = fb_common.scrub(fb_common.own_words("--text", args.text))
    with fb_common.change() as state:
        row = next((row for row in state["decisions"] if row["id"] == args.id), None)
        if row is None:
            raise FirstboatError(BAD_INPUT, "no decision %s" % args.id)
        if row["state"] != "open":
            raise FirstboatError(REFUSED, "%s is already answered; a new question gets a new number" % args.id)
        row.update(state="answered", answer=text, answered=fb_common.stamp())
    fb_common.emit({"ok": True, "id": args.id, "task": row["task"]})
    return 0


# ---------------------------------------------------------------- the board

def short(text, width=72):
    """One printable line, scrubbed before it is cut, so that no half of a login is left."""
    line = "".join(char if char.isprintable() else " " for char in fb_common.scrub(text))
    line = " ".join(line.split())
    return line if len(line) <= width else line[:width - 3].rstrip() + "..."


def table(rows):
    """Aligned lines; the last column is free."""
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]) - 1)] if rows else []
    return ["  " + "  ".join([cell.ljust(width) for cell, width in zip(row, widths)] + [row[-1]]).rstrip() for row in rows]


def until_stop(boat, now):
    """How long until the boat stops by itself; for a stopped one with work that is not here, since when, from day 7."""
    until = boat["runs"][-1]["until"] if boat["state"] == "stopped" and boat["runs"] else None
    if until is not None and now - until >= 7 * 86400 and fb_common.unfetched(boat):
        return "stopped %d days ago with work that was not fetched; Boat promises to keep it 14 days" % ((now - until) // 86400)
    if boat["state"] not in COUNTS_AS_RUNNING or not boat["runs"]:
        return "-"
    minutes = int((boat["runs"][-1]["deadline"] - now) // 60)
    if minutes < 0:
        return "stop was due %d min ago" % -minutes
    return "stops in %d h %02d min" % divmod(minutes, 60)


def stays_because(state, boat):
    """For a stopped boat: in plain words why it is kept and the one thing that ends it (the cleaner's words)."""
    try:
        from fb_boat import sort_boat
    except ImportError:
        return "-"
    return sort_boat(state, boat)[1] or "nothing is left on it: the next clean deletes it"


def last_column(state, boat, now):
    days = until_stop(boat, now)
    if boat["state"] != "stopped":
        return days
    return stays_because(state, boat) + ("" if days == "-" else "; " + days)


def money_line(state):
    try:
        import fb_boat
    except ImportError:
        return []
    import fb_money
    spend, away = fb_boat.spend(state), fb_money.away_line(state)
    return ([away] if away else []) + ["Money: $%.2f spent in the last %d hours, $%.2f with what is running, limit $%.2f"
            % (spend["spent"], spend["window_hours"], spend["committed"], spend["limit"])]


def recorded_costs():
    """{(task, when it was added): what it cost, in a few words} of every task that has its cost record."""
    try:
        import fb_money
        import fb_pipeline_spend
    except ImportError:
        return {}
    return {(row.get("task"), row.get("spawn_gen")): fb_money.recorded_cost(row) for row in fb_pipeline_spend.recorded()}


def waiting_reasons(state):
    """{slug: why it waits} for every waiting task."""
    found = plan(state)
    reasons = {item["task"]: "blocked: %s was dropped" % ", ".join(item["dropped"]) for item in found["blocked"]}
    reasons.update((item["task"], item.get("why") or "waits on " + ", ".join(item["on"])) for item in found["waiting"])
    reasons.update((slug, "waits for the owner's answer") for slug in found["undecided"])
    reasons.update((slug, "free to go") for slug in found["next"])
    reasons.update((slug, "start broke off or is under way") for slug in found["continue"])
    return reasons


def recommended(text):
    return " (recommended: %s)" % short(text, 50) if text else ""


def board_lines(state, now):
    boats = [boat for boat in state["boats"] if boat["state"] not in ("deleted", "gone")]
    questions = [row for row in state["decisions"] if row["state"] == "open"]
    laptop = laptop_projects(state) and laptop_rows(state)
    asks = laptop_decisions(state) if laptop else []
    if not (boats or state["tasks"] or questions or laptop or unread(state)):
        return ["No boat, no task and no open question."]

    def place(row, where, at=1):
        """With laptop tasks on the board, every line says where its task is: boat-2, boat (no boat yet) or laptop: <crewmate>.
        A task line has it after the task, a line of Needs the owner after the task its question is about (at=2)."""
        return row[:at] + [where] + row[at:] if laptop else row

    def boat_place(slug):
        found = fb_common.task_boat(state, slug) if slug else None
        return found["name"] if found else "boat"

    reasons = waiting_reasons(state)
    owner = [place([row["id"], row["task"] or "-", short(row["question"]) + recommended(row["recommendation"])], boat_place(row["task"]), 2)
             for row in questions]
    costs = recorded_costs()
    running, waiting, done = [], [], []
    for task in state["tasks"]:
        slug, ask = task["slug"], short(task["ask"])
        where = boat_place(slug)
        if is_over(task):
            cost = costs.get((slug, task.get("created")))
            done.append(place([slug, task["state"] + (", " + cost if cost else ""), ask], where))
        elif task["state"] == "waiting":
            waiting.append(place([slug, reasons.get(slug, "waits for a free place"), ask], where))
        elif task["state"] == "checked" and pr_open(task):
            owner.append(place(["PR #%d" % task["pull_request"]["number"], slug, "pull request open, the owner merges it on GitHub: %s"
                                % short(task["pull_request"]["url"], 100)], where, 2))
        elif task["state"] == "checked":
            owner.append(place(["land?", slug, "checked, waits for a yes to land: " + ask], where, 2))
        else:
            running.append(place([slug, task["state"] + (", stopped: wake it" if to_wake(state, task) else ""), ask], where))
    for row in asks:
        owner.append(place([row["id"], row["task"] or "-", short(row["question"]) + recommended(row["recommendation"])], "laptop: " + row["project"], 2))
    for row in laptop or []:
        if row.get("error"):
            owner.append(["!", "-", "laptop", short(row["error"])])
            continue
        what = "in " + row["project"] + (" (%s)" % row["copilot"] if row.get("copilot") else "")
        if row["state"] in ("landed", "dropped") or (row["kind"] == "scout" and laptop_done(row)):
            done.append([row["slug"], row["place"], row["state"], what])
        elif row["state"] == "reported":
            owner.append(["land?", row["slug"], row["place"], "reported, waits for firstboat's proof and a yes to land: " + what])
        else:
            running.append([row["slug"], row["place"], row["state"], what])
    hidden = len(done) - 5
    done_lines = table(done[-5:]) + (["  and %d older" % hidden] if hidden > 0 else [])
    templates = [boat for boat in boats if boat.get("kind") == "template"]
    boat_rows = [[boat["name"], boat["state"], boat["task"] or "-", last_column(state, boat, now)] for boat in boats if boat not in templates]
    lines = []
    told = [[row["id"], row["boat"], row.get("task") or "-", row["time"][11:16], short(row["text"], 60)] for row in unread(state)]
    if told:
        lines += ["The owner told a boat directly (read: fb_task.py told)"] + table(told)
    for title, body in (("Boats (%d of %d places free)" % (free_places(state), state["settings"]["max"]), table(boat_rows)),
                        ("Needs the owner", table(owner)), ("Running", table(running)),
                        ("Waiting", table(waiting)), ("Done", done_lines)):
        lines += [title] + (body or ["  none"])
        if title.startswith("Boats") and templates:
            lines += ["Template (needed for new boats)"] + table([[boat["name"], boat["state"], stays_because(state, boat) if boat["state"] == "stopped" else "-"]
                                                                  for boat in templates])
    return lines + money_line(state)


def cmd_board(args):
    state = fb_common.load()
    print("\n".join(catchup_lines() + tangle_lines(state) + fb_usage_warner.board_lines() + board_lines(state, time.time()) + sweep_lines(state)), flush=True)
    return 0


def catchup_lines():
    """The catch-up of the owner's return is not finished (fb_afk_return.py): it comes before everything else on the board."""
    import fb_afk_return
    found = fb_afk_return.catchup_summary()
    if not found:
        return []
    why = "%d blocker(s) to repair or to put to the owner" % found[0] if found[0] else found[1] or "it was not finished"
    return ["Return catch-up is pending: %s (fb_afk_return.py check)" % why, ""]


def tangle_lines(state, more=()):
    """The warning of each main checkout left on a task branch (fc_tangle_lib.py): the allowed projects, the laptop crew's, and
    the folders in more. Reads only; a folder that is gone or no git repo gives no line."""
    folders = [row["path"] for row in state["projects"].values() if row.get("path")]
    folders += [project["path"] for project in laptop_projects(state)] + list(more)
    once = {os.path.normcase(os.path.realpath(folder)): folder for folder in reversed(folders)}
    import fc_tangle_lib
    return [line for line in map(fc_tangle_lib.tangle_line, reversed(list(once.values()))) if line]


def sweep_lines(state):
    """With the board the finished worktrees of every laptop project go (fc_sweep.py): one line per project. A failure is that line.
    A second firstboat session only looks: nothing is swept, and the line says why."""
    second = fb_common.second_session()
    if second:
        return ["", "This session is read-only: " + second]
    lines = []
    for project in laptop_projects(state):
        try:
            import fc_sweep
            found = fc_sweep.safely(project["path"])
        except Exception as error:   # noqa: BLE001 - the board stands
            found = {"line": "Worktrees: not swept: %s." % error}
        lines.append("%s: %s" % (project["name"], short(found["line"], 300)))
    return ["", "Worktrees"] + ["  " + line for line in lines] if lines else []


# ---------------------------------------------------------------- help

COMMANDS = (
    ("/firstboat <order>", "firstboat picks laptop or boat per task"),
    ("/firstboat <order> on the laptop", "every task in your other terminals, no boat"),
    ("/firstboat <order> on boats", "every task on a rented boat"),
    ("/firstboat max 5 boats: <order>", "at most 5 boats at once (3 with no number)"),
    ("/ahoy", "where each task stands, then the questions"),
    ("/bearings", "the board: boats, questions, tasks, money"),
    ("/afk, /quiet, /stow", "away mode / fewer updates / save the chat"),
    ("/night-boat 8", "works on for 8 hours with the laptop off"),
    ("/night-boat help", "what goes on at night, what stops, the cost"),
    ("/firstboat-view", "live; Enter in a pane writes to that boat"),
    ("/firstboat cost", "the cost: 24 hours, this order, 30 days"),
    ("/firstboat make the template", "once: the boat every boat is copied from"),
    ("/firstboat max 3 as pull requests: <order>", "each task a pull request you merge on GitHub"),
    ("/firstboat help", "this page (/firstboat alone shows it too)"),
)
NAME_WIDTH = 32   # a longer name stands on its own line, its words below it


def command_lines():
    """The Commands rows in 80 columns: the name, then its words, wrapped under one another."""
    indent = " " * (2 + NAME_WIDTH + 2)
    lines = []
    for name, what in COMMANDS:
        if len(name) > NAME_WIDTH:
            lines.append("  " + name)
            lines += textwrap.wrap(what, 80, initial_indent=indent, subsequent_indent=indent)
        else:
            lines += textwrap.wrap(what, 80, initial_indent="  %s  " % name.ljust(NAME_WIDTH), subsequent_indent=indent)
    return lines


def plural(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


def right_now(state, now):
    """(the lines of Right now, what the next step is about)."""
    boats = [boat for boat in state["boats"] if boat["state"] in COUNTS_AS_RUNNING]
    crew = [boat for boat in boats if boat.get("kind") not in ("captain", "template")]
    named = ", ".join("%s (%s)" % (boat["name"], boat["task"] or boat.get("kind") or "-") for boat in boats)
    lines = ["  Boats running: %s" % ("%d: %s" % (len(boats), named) if boats else "none")]
    try:
        import fb_boat
        spend = fb_boat.spend(state, now)
        lines.append("  Money: $%.2f used of the $%.2f limit in the last 24 hours" % (spend["spent"], spend["limit"]))
        lines.append("  " + fb_boat.limit_line(state))
    except (ImportError, FirstboatError):
        lines.append("  Money: not known (a boat of a size without a known price)")
    questions = [row for row in state["decisions"] if row["state"] == "open"]
    yes = [task["slug"] for task in state["tasks"] if task["kind"] == "ship" and task["state"] == "checked" and not pr_open(task)]
    blocked = [item["task"] for item in plan(state)["blocked"]]
    wants = (["%s: %s" % (row["id"], short(row["question"], 60)) for row in questions]
             + ["%s waits for your yes to land" % slug for slug in yes]
             + ["%s: pull request #%d is open, merge it on GitHub" % (task["slug"], task["pull_request"]["number"])
                for task in state["tasks"] if task["state"] == "checked" and pr_open(task)]
             + ["%s waited on a task that was dropped: drop it or add it again" % slug for slug in blocked])
    lines.append("  Waits for you: %s" % ("nothing" if not wants else wants[0]))
    lines += ["                 " + item for item in wants[1:]]
    night = fb_common.night_row(state)
    open_tasks = [task for task in state["tasks"] if not is_over(task)]
    if night:
        lines.append("  The night boat has the crew since %s (night %s); the laptop is locked until /ahoy" % (night.get("since", "?"), night.get("number", "?")))
        about = "night"
    elif questions:
        about = "question"
    elif yes:
        about = "yes"
    elif blocked:
        about = "blocked"
    elif crew:
        about = "working"
    elif not template_known(state):
        about = "template"
    elif open_tasks:
        about = "open"
    else:
        about = "order"
    return lines, about, {"question": questions[0]["id"] if questions else "", "yes": yes[0] if yes else ""}


def template_known(state):
    """fb_boat.template_known (fb_boat imports this module, so it is imported here when asked)."""
    import fb_boat
    return fb_boat.template_known(state)


NEXT_STEP = {
    "night": "The night boat has the crew. Type /ahoy when you want the work back; until then the laptop starts nothing.",
    "question": "Answer the open question %(question)s: type /ahoy and it is asked again, with a recommendation.",
    "yes": "%(yes)s is checked and waits for your yes: type /ahoy to hear what it does, then say yes to land it.",
    "blocked": "A task waited on one that was dropped: type /ahoy and say whether to drop it or add it again.",
    "working": "Nothing to do: the crew works. /firstboat-view shows them live, /ahoy tells you where they stand.",
    "template": "There is no template yet: type /firstboat make the template, once, before the first order.",
    "open": "Tasks are open but no boat runs: type /ahoy and firstboat goes on with them.",
    "order": "Ready for work: type /firstboat max 3: <what should be done>.",
}


def help_lines(now=None):
    """The page of /firstboat help. Reads the state only; a missing folder is an empty start, a damaged file is named."""
    now = time.time() if now is None else now
    lines = ["firstboat: one crew, in the laptop's terminals and on rented boats.", "", "Commands"] + command_lines()
    lines += ["", "Right now"]
    try:
        state = fb_common.load()
    except FirstboatError as error:
        return lines + ["  firstboat's file of boats and tasks cannot be read: %s" % error, "", "Next step",
                        "  Copy the last good copy back (the file named above, .bak), then type /firstboat help again."]
    found, about, values = right_now(state, now)
    return lines + found + ["", "Next step", "  " + NEXT_STEP[about] % values]


def cmd_help(args):
    print("\n".join(help_lines()), flush=True)
    return 0


# ---------------------------------------------------------------- command line

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise FirstboatError(BAD_INPUT, "%s: %s" % (self.prog, message))


def build_parser():
    parser = Parser(prog="fb_task.py", description="Tasks, briefs, decisions and the board of firstboat.", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", metavar="command")

    def command(name, function, **options):
        sub = commands.add_parser(name, allow_abbrev=False)
        sub.set_defaults(function=function)
        for option, settings in options.items():
            sub.add_argument("--" + option.replace("_", "-"), **settings)
        return sub

    must, many = {"required": True}, {"nargs": "+", "action": "extend", "default": []}
    add = command("add", cmd_add, task=must, project=must, kind={"required": True, "choices": ("ship", "scout")},
                  step=dict(many, required=True), out_of_scope=many, done_when=must, proof={}, waits_on=many,
                  model={"choices": MODELS}, effort={"choices": EFFORTS}, rule={}, pull_request={"choices": ("on", "off")})
    ask = add.add_mutually_exclusive_group(required=True)
    ask.add_argument("--ask")
    ask.add_argument("--ask-file")
    command("append", cmd_append, task=must, heading=must, text=must)
    command("state", cmd_state, task=must, to=must, note={"default": ""})
    command("model", cmd_model, task=must, to={"required": True, "choices": MODELS})
    command("note", cmd_note, task=must, text=must)
    command("next", cmd_next)
    command("list", cmd_list)
    command("board", cmd_board)
    command("told", cmd_told)
    command("help", cmd_help)
    command("ask", cmd_ask, question=must, task={}, recommendation={"default": ""})
    command("answer", cmd_answer, id=must, text=must)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command in (None, "help"):   # /firstboat with nothing after it; help makes no file
        return cmd_help(args)
    fc_lease_lib.guard_command("fb_task.py", args.command)
    fb_common.claim_session()
    if args.command not in ("next", "list", "board"):
        fb_common.refuse_at_night("fb_task.py " + args.command)
        fb_common.refuse_second_session("fb_task.py " + args.command)
    return args.function(args)


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
