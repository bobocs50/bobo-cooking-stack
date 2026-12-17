#!/usr/bin/env python3
"""fb_pull.py - land a task as a pull request on GitHub instead of a merge on the laptop. Off by default.

The option, switched on and off only by the owner's words:
  for one project   fb_boat.py pull-requests --name P --to on|off --words "<the owner's words>"   (kept in the project's row, as allow)
  for one order     fb_task.py add ... --pull-request on|off   (each task of the order; it wins over the project's setting)
Off, or never set: today's way, the merge on the laptop and the push by the owner, exactly as before.

With it on, fb_land.py land needs what it always needs (the fetched commit, a passed proof of exactly it on the same base, the owner's
yes), but instead of the merge it pushes only fb/<task> to the project's origin and opens one pull request there with gh, both from
the laptop with the owner's own git and gh login. A boat never gets a GitHub login and never pushes. Never a push to the base branch,
never a force push, never a merge of the pull request: the owner merges it on GitHub. An open pull request of the branch is renewed
by the push and never opened twice. fb_land.py look asks gh what became of it. Python 3, standard library only.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile

import fb_common
from fb_common import BAD_INPUT, REFUSED, FirstboatError

GH_TIMEOUT, PUSH_TIMEOUT = 45, 180   # under the land lock: three gh calls and the push stay below its 330 s
GITHUB = re.compile(r"^(?:(?:https?|git)://(?:[^@/\s]+@)?github\.com/|(?:ssh://)?git@github\.com[:/])"
                    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
SWITCH = ("on", "off")


def refuse(message, **extra):
    raise FirstboatError(REFUSED, message, **extra)


# ---------------------------------------------------------------- the option

def wanted(state, task):
    """True when this task lands as a pull request: its order said so, else its project does. Off by default."""
    if task.get("as_pull_request") is not None:
        return bool(task["as_pull_request"])
    row = state["projects"].get(task.get("project")) or {}
    return bool((row.get("pull_requests") or {}).get("on"))


def switch(name, to, words):
    """Switch the option for one allowed project, with the owner's words, kept as with allow."""
    if to not in SWITCH:
        raise FirstboatError(BAD_INPUT, "--to is on or off, not %r" % to)
    words = fb_common.own_words("--words", words or " ")
    with fb_common.change() as state:
        row = state["projects"].get(name)
        if not isinstance(row, dict):
            raise FirstboatError(BAD_INPUT, "no allowed project named %s (fb_boat.py projects lists them)" % name)
        row["pull_requests"] = {"on": to == "on", "since": fb_common.stamp(), "words": fb_common.scrub(words.strip())}
    said = ("A task of %s that the owner says yes to is now pushed as fb/<task> to its origin on GitHub and opened as a pull request "
            "from this laptop; the owner merges it there." % name if to == "on" else
            "A task of %s that the owner says yes to is now merged on the laptop again, and the owner pushes." % name)
    return {"project": name, "pull_requests": row["pull_requests"], "said": said}


def order_value(text):
    """--pull-request of fb_task.py add: True, False, or None when it was not given."""
    if text is None:
        return None
    if text not in SWITCH:
        raise FirstboatError(BAD_INPUT, "--pull-request is on or off, not %r" % text)
    return text == "on"


# ---------------------------------------------------------------- gh and the origin

def gh(project, *args, environment=None, timeout=GH_TIMEOUT):
    """Run the owner's gh in the project. Missing or no answer: refused, nothing changed. Returns the CompletedProcess."""
    program = shutil.which("gh", path=(environment or os.environ).get("PATH"))
    if not program:
        refuse("gh is not installed on this laptop, so no pull request can be opened; nothing was changed. Install GitHub's gh, log in "
               "with gh auth login, and run land again; or switch pull requests off (fb_boat.py pull-requests --to off)")
    env = dict(environment or os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1", GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.run([program] + list(args), cwd=project, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                              env=env, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as error:
        refuse("gh did not answer (%s); nothing more was changed, run it again" % fb_common.scrub(str(error))[:200])


def said(done):
    """The last line gh or git printed, scrubbed: what went wrong."""
    lines = [line.strip() for line in ((done.stderr or "") + "\n" + (done.stdout or "")).splitlines() if line.strip()]
    return fb_common.scrub(lines[-1])[:300] if lines else "exit %d" % done.returncode


def github_repo(project):
    """owner/name of the project's origin, which must be on GitHub. The configured address, as written: what git push uses as well."""
    url = fb_common.git(project, "config", "--get", "remote.origin.url", check=False).stdout.strip()
    if not url:
        refuse("the project has no remote named origin, so there is nowhere to open a pull request; nothing was changed. Add the "
               "project's GitHub repository as origin, or switch pull requests off (fb_boat.py pull-requests --to off)")
    found = GITHUB.match(url)
    if not found:
        refuse("the origin of the project is not on GitHub (%s), and pull requests are opened only there; nothing was changed. "
               "Switch pull requests off for it (fb_boat.py pull-requests --to off)" % fb_common.scrub(url))
    return "%s/%s" % found.groups()


def ready(job, environment=None):
    """Everything that can be known before anything changes: no night boat, an origin on GitHub, gh with a login, the branch's name.
    Returns owner/name of the repository."""
    night = fb_common.night_row()
    if night:
        refuse("the night boat is on duty, and it never opens a pull request; nothing was changed. Take the work back first (/ahoy)")
    branch = "fb/" + job["task"]
    if branch == job["base"]:
        refuse("the base branch is %s itself, and a push to the base branch is never made; nothing was changed" % branch)
    repo = github_repo(job["project"])
    done = gh(job["project"], "auth", "status", "--hostname", "github.com", environment=environment)
    if done.returncode != 0:   # its output is not shown: it may name the account
        refuse("gh is not logged in to GitHub on this laptop, so no pull request can be opened; nothing was changed. The owner logs in "
               "with gh auth login, then run land again")
    return repo


def open_one(job, repo, environment=None):
    """The open pull request of fb/<task>, as {"number", "url"}, or None. gh that cannot say is refused: never a second one."""
    done = gh(job["project"], "pr", "list", "--repo", repo, "--head", "fb/" + job["task"], "--state", "open", "--json", "number,url",
              environment=environment)
    try:
        rows = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        rows = None
    if not isinstance(rows, list):
        refuse("gh could not say whether a pull request of fb/%s is open (%s); nothing was changed, run land again" % (job["task"], said(done)))
    rows = [row for row in rows if isinstance(row, dict) and isinstance(row.get("number"), int) and isinstance(row.get("url"), str)]
    return {"number": rows[0]["number"], "url": rows[0]["url"]} if rows else None


def push(job, commit, environment=None):
    """Only fb/<task>, to exactly the commit, never with force: git refuses a branch there that is not below it."""
    branch = "fb/" + job["task"]
    env = dict(environment or os.environ)
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)   # fb_common.git takes this process's environment: the owner's own, with the login git uses for a push
    try:
        done = fb_common.git(job["project"], "push", "--porcelain", "--no-follow-tags", "origin", "%s:refs/heads/%s" % (commit, branch),
                             check=False, timeout=PUSH_TIMEOUT)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    if done.returncode != 0:
        refuse("the push of %s to origin was refused, so no pull request was opened (%s); nothing was changed here" % (branch, said(done)))
    return branch


# ---------------------------------------------------------------- the text

PERSONAL = [re.compile(r"(?i)\b[a-z]:[\\/]users[\\/][^\\/\s\"'`]+"), re.compile(r"(?:/home|/Users|/root)(?:/[^/\s\"'`]+)?"),
            re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")]


def clean_text(text, project):
    """No login, no path of the laptop, no address: the text goes to GitHub."""
    text = fb_common.scrub(text)
    for path in sorted({project, os.path.realpath(project), fb_common.home(), os.path.expanduser("~")}, key=len, reverse=True):
        if path and len(path) > 3:
            text = text.replace(path, "<folder>").replace(path.replace("\\", "/"), "<folder>")
    for pattern in PERSONAL:
        text = pattern.sub("<folder>" if "@" not in pattern.pattern else "<address>", text)
    return text


def title_and_body(task, record, project):
    """What it does in plain words, and the checks that passed with their result. No person, no path of the laptop."""
    lines = [line.strip() for line in str(task.get("ask") or "").splitlines() if line.strip()] or [task["slug"]]
    title = " ".join(clean_text(lines[0], project).split())
    title = title if len(title) <= 72 else title[:69].rstrip() + "..."
    where = "on a clean copy of exactly this commit" + ("" if record.get("on") == "boat" else ", on the owner's computer")
    checks = ["- `%s`: passed, exit %s" % (clean_text(row["command"], project).replace("`", "'"), row["exit"]) for row in record["proof"]]
    body = ["## What it does", "", clean_text("\n".join(lines), project), "",
            "## Checks that passed", "", "Run %s (%s), on the base %s at %s:" % (where, record["commit"][:12], record["base"], record["base_commit"][:12]),
            ""] + checks
    return title, "\n".join(body) + "\n"


def open_pull_request(job, record, task, environment=None):
    """Push fb/<task> and open its pull request, or renew the open one by the push. Returns {"number", "url", "branch", "repo", "commit",
    "renewed"}. Refused before the push, nothing changed: night boat, gh missing or not logged in, no origin on GitHub, gh cannot say."""
    if record["commit"] != job["tip"]:
        refuse("the proof ran on a merge of %s with the base, not on the task's own commit, and a pull request carries only the task's "
               "commit; nothing was changed. Send the base (fb_crew.py base --task %s), fetch, check and ask again" % (job["task"], job["task"]))
    repo = ready(job, environment)
    found = open_one(job, repo, environment)
    branch = push(job, job["tip"], environment)
    renewed = found is not None
    if not renewed:
        title, body = title_and_body(task, record, job["project"])
        handle, path = tempfile.mkstemp(prefix="fb-pr-", suffix=".md")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
                out.write(body)
            done = gh(job["project"], "pr", "create", "--repo", repo, "--base", job["base"], "--head", branch, "--title", title,
                      "--body-file", path, environment=environment)
        finally:
            os.remove(path)
        url = next((word for word in reversed(done.stdout.split()) if re.match(r"https://\S+/pull/\d+$", word)), None)
        if done.returncode != 0 or not url:
            refuse("%s was pushed, but gh did not open the pull request (%s); run land again: the push is not made twice" % (branch, said(done)),
                   pushed=branch)
        found = {"number": int(url.rsplit("/", 1)[1]), "url": url}
    return dict(found, branch=branch, repo=repo, commit=job["tip"], base=job["base"], renewed=renewed)


# ---------------------------------------------------------------- what became of it

VIEW_FIELDS = "state,headRefOid,mergeCommit,mergeable,mergeStateStatus,statusCheckRollup,reviewDecision,comments"


def ask_owner(state, slug, question):
    """An open decision for the owner, once: the same question is not asked twice. Returns its id."""
    for row in state["decisions"]:
        if row["state"] == "open" and row["task"] == slug and row["question"] == question:
            return row["id"]
    number = 1 + max([int(row["id"][1:]) for row in state["decisions"]], default=0)
    state["decisions"].append({"id": "D%d" % number, "task": slug, "question": question, "recommendation": "", "state": "open",
                               "asked": fb_common.stamp(), "answer": "", "answered": ""})
    return "D%d" % number


def view(task, environment=None):
    """gh's fields of the task's pull request, or (None, why)."""
    pr, project = task["pull_request"], None
    try:
        project = fb_common.load()["projects"][task["project"]]["path"]
        done = gh(project, "pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json", VIEW_FIELDS, environment=environment)
        fields = json.loads(done.stdout) if done.returncode == 0 else None
        why = None if isinstance(fields, dict) and isinstance(fields.get("state"), str) else "gh gave no answer: %s" % said(done)
    except (FirstboatError, KeyError, ValueError) as error:
        fields, why = None, fb_common.scrub(str(error))[:300]
    return (fields, None) if why is None else (None, why)


def open_line(pr, fields):
    """One line for an open pull request: its checks, its comments, a review that wants changes."""
    import fc_watch   # the laptop side's reading of the checks
    health, failed = fc_watch.health(fields)
    comments = len(fields.get("comments") or [])
    parts = ["checks red: %s" % ", ".join(failed)] if health == "red" else []
    parts += ["conflicts with the base"] if health == "conflict" else []
    parts += ["changes requested"] if str(fields.get("reviewDecision") or "").upper() == "CHANGES_REQUESTED" else []
    parts += ["%d comment%s" % (comments, "" if comments == 1 else "s")] if comments else []
    line = "#%d open: %s" % (pr["number"], "; ".join(parts)) if parts else "#%d open, waits for the owner's merge on GitHub" % pr["number"]
    return line, bool(parts)


def pull_line(path, base):
    return "git -C \"%s\" pull --ff-only origin %s" % (path, base)


def waits_for_pull(state, task):
    """For a task landed by a merge on GitHub: the owner's pull line while the local base does not hold that merge yet, else None.
    Held: the proven commit is in the base (a merge commit or a fast-forward), or the commit GitHub merged it as is (squash, rebase).
    A task that waits on it starts from the local base, so it waits for that pull. Nothing is fetched or pulled here."""
    pr = task.get("pull_request") or {}
    if task.get("state") != "landed" or pr.get("state") != "merged":
        return None
    row = state["projects"].get(task.get("project")) or {}
    path = row.get("path") or "<project>"
    for commit in (pr.get("commit"), pr.get("merge_commit")):
        if not commit or not row.get("path"):
            continue
        try:
            done = fb_common.git(path, "merge-base", "--is-ancestor", commit, "refs/heads/" + pr["base"], check=False, timeout=30)
        except FirstboatError:
            break
        if done.returncode == 0:
            return None
    return pull_line(path, pr.get("base") or "<base>")


def look(slug=None, environment=None):
    """What became of the open pull requests (or the one of slug). Merged at the proven commit: the task is landed. Closed without a merge,
    or merged at another commit: the owner is asked. Open: one line on its checks and comments. Returns (rows, landed slugs)."""
    state = fb_common.load()
    tasks = [task for task in state["tasks"] if (task.get("pull_request") or {}).get("state") == "open" and (slug is None or task["slug"] == slug)]
    if slug is not None and not tasks:
        fb_common.find_task(state, slug)
        refuse("%s has no open pull request" % slug)
    rows, landed = [], []
    for task in tasks:
        pr = task["pull_request"]
        row = {"task": task["slug"], "number": pr["number"], "url": pr["url"]}
        fields, why = view(task, environment)
        if fields is None:
            rows.append(dict(row, seen="unknown", line="#%d: not known now (%s); look again later" % (pr["number"], why)))
            continue
        seen = fields["state"].upper()
        if seen == "OPEN":
            line, act = open_line(pr, fields)
            rows.append(dict(row, seen="open", line=line, **({"hint": "send the crewmate back to work: fb_crew.py tell --boat <boat> after "
                                                                       "fb_boat.py resume; the next check and land renews the same pull request"}
                                                                     if act else {})))
            continue
        with fb_common.change() as now:
            again = fb_common.find_task(now, task["slug"])
            if (again.get("pull_request") or {}).get("number") != pr["number"] or again["pull_request"].get("state") != "open":
                continue   # changed meanwhile: the next look sees it
            head = str(fields.get("headRefOid") or "")
            merged_as = (fields.get("mergeCommit") or {}).get("oid") if isinstance(fields.get("mergeCommit"), dict) else None
            if isinstance(merged_as, str) and re.fullmatch(r"[0-9a-f]{40,64}", merged_as):
                again["pull_request"]["merge_commit"] = merged_as   # a squash or rebase merge: the base holds this one, not the proven commit
            if seen == "MERGED" and head == pr["commit"] and again["state"] == "checked" and again.get("commit") == pr["commit"]:
                import fb_task
                again["pull_request"]["state"] = "merged"
                fb_task.set_state(now, again, "landed", "pull request #%d merged on GitHub at %s" % (pr["number"], head[:12]))
                landed.append(task["slug"])
                rows.append(dict(row, seen="merged", line="#%d merged on GitHub: %s is landed" % (pr["number"], task["slug"]),
                                 pull=pull_line(now["projects"][task["project"]]["path"], pr["base"])))
            elif seen == "MERGED":
                question = ("Pull request #%d of %s was merged on GitHub at %s, not at the proven commit %s (or the task moved on since). "
                            "Count it as landed, or look at it first?" % (pr["number"], task["slug"], head[:12] or "?", pr["commit"][:12]))
                again["pull_request"]["state"] = "merged"
                rows.append(dict(row, seen="merged", line="#%d merged at another commit than the proven one: the owner is asked" % pr["number"],
                                 decision=ask_owner(now, task["slug"], question)))
            else:
                question = ("Pull request #%d of %s was closed on GitHub without a merge. Open it again on GitHub, send the task back to work, "
                            "or drop the task?" % (pr["number"], task["slug"]))
                again["pull_request"]["state"] = "closed"
                rows.append(dict(row, seen="closed", line="#%d closed without a merge: the owner is asked" % pr["number"],
                                 decision=ask_owner(now, task["slug"], question)))
    return rows, landed
