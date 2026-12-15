#!/usr/bin/env python3
"""fb_crew.py - the crewmate on a boat: send it the work, start Claude, talk to it, bring the work back.

  python fb_crew.py dispatch --task S          start (or reuse) the task's boat, send, start Claude; safe to run again
  python fb_crew.py send --task S              the project's committed base branch and the brief, nothing else
  python fb_crew.py work --task S              start Claude in tmux and pass the folder-trust question
  python fb_crew.py restart --boat B [--note T]  start Claude again after a resume or a crash, in the same conversation
  python fb_crew.py tell --boat B --text T     clear the input line, type one line, send it, see that it arrived
  python fb_crew.py question --task S          the question it wrote, plain text, logins hidden
  python fb_crew.py answer --task S --text T   answer the crewmate's question (resumes the boat when it is stopped)
  python fb_crew.py read --boat B              the last lines of its screen, plain text, logins hidden
  python fb_crew.py look --boat B              what is true on the boat now (fb_boat.probe)
  python fb_crew.py fetch --task S             bring the report and the commits back, checked, as branch fb/S
  python fb_crew.py base --task S              send the project's newest base to the boat and ask for the merge

Every command but read and question prints one JSON line. Exit codes are in fb_common.py: 3 refused by a rule, 5 the boat did
not answer or Claude did not start ("pane" shows its screen, "dialog": true when it waits at an unknown question).
Only the two start questions are ever answered (trust this folder, accept bypass mode), and Enter is pressed only
while the mark stands on the Yes line. Nothing that comes from a boat is run or checked out on the laptop.
Python 3, standard library only.
"""

import argparse
import contextlib
import hashlib
import os
import re
import shlex
import sys
import time
import unicodedata

import fb_boat
import fb_common
import fb_task
from fb_common import BAD_INPUT, BAD_STATE, REFUSED, UNREACHABLE, FirstboatError, git

REMOTE = "/home/user/firstboat"
WORK = "/home/user/work"
PROJECT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
MODES = ("auto", "bypassPermissions")
START_WAIT = 90.0    # seconds until Claude must show its screen
POLL = 0.7
TEXT_MAX = 400       # a longer message goes as a file: Claude folds a long paste, so it could not be checked on the screen
CLEAR_TRIES = 8
SEEN_TRIES = 8       # looks for the message after Enter, each about a second
BRIEF_PROMPT = "Read and follow %s/brief.md. It is your whole task. Start now." % REMOTE
RESTART_PROMPT = ("The boat was restarted. Read %s/brief.md again, look at git status and git log, and continue." % REMOTE)
ANSWER_PROMPT = "The answer is in ~/firstboat/answer.md. Read it and continue."
quote = shlex.quote


# ---------------------------------------------------------------- shared steps

def run(client, boat, script, what, timeout=60):
    """One shell script on the boat; its output. A failure there is an error here."""
    code, out, err = client.exec(boat["id"], script, timeout=timeout)
    if code != 0:
        raise FirstboatError(UNREACHABLE, "%s failed on %s (exit %s): %s"
                             % (what, boat["name"], code, fb_common.scrub((err or out).strip()[-600:])))
    return out


def running(boat):
    """The boat when a command can reach it; else the refusal says what to do."""
    if boat["state"] != "running" or not boat.get("id"):
        hint = {"stopped": "run fb_boat.py resume --boat %s first" % boat["name"]}.get(boat["state"], "run fb_boat.py sync first")
        raise FirstboatError(REFUSED, "%s is %s; %s" % (boat["name"], boat["state"], hint))
    return boat


def boat_of(state, slug):
    boat = fb_common.task_boat(state, slug)
    if boat is None:
        raise FirstboatError(REFUSED, "%s has no boat; run fb_crew.py dispatch --task %s" % (slug, slug))
    return boat


def reachable(client, slug):
    """The task's boat, running: the live list is read first, because a boat stops by itself and an answer can be lost."""
    fb_boat.sync(client)
    boat = boat_of(fb_common.load(), slug)
    if boat["state"] == "stopped":
        fb_boat.resume_boat(boat["name"], client)
    elif boat["state"] == "running" and not boat.get("checked", True):
        fb_boat.check_boat(boat["name"], client)    # nothing is sent to a copy that was not checked for logins
    return running(boat_of(fb_common.load(), slug))


def sent_work(boat):
    if not boat.get("work"):
        raise FirstboatError(REFUSED, "no project was sent to %s yet; run fb_crew.py dispatch" % boat["name"])
    return boat["work"]


def checked_project(state, name):
    """The project's path, only when the owner allowed it and its name is a plain folder name."""
    fb_boat.allowed_project(state, name)
    if not PROJECT.fullmatch(name):
        raise FirstboatError(REFUSED, "not a plain project name: %r" % name)
    return project_path(state, name)


def project_path(state, name):
    path = state["projects"].get(name, {}).get("path", "")
    if not os.path.isdir(path):
        raise FirstboatError(REFUSED, "the folder of project %s is not there: %s" % (name, path))
    return path


@contextlib.contextmanager
def boat_row(boat):
    """(state, row) of the same boat inside a change() block."""
    with fb_common.change() as state:
        row = fb_common.find_boat(state, boat["name"])
        if row.get("id") != boat["id"]:
            raise FirstboatError(BAD_STATE, "%s became another boat meanwhile; nothing was saved" % boat["name"])
        yield state, row


@contextlib.contextmanager
def transit(name):
    """A path in <home>/bundles that is gone afterwards."""
    path = os.path.join(fb_common.folder("bundles"), "%s.%d.part" % (name, os.getpid()))
    try:
        yield path
    finally:
        with contextlib.suppress(FileNotFoundError):
            fb_common.retry_permission(lambda: os.remove(path))


def one_line(text):
    """text as one line that a terminal reads as plain characters only."""
    text = re.sub(r"\r\n|[\r\n\u2028\u2029]", " ", text)
    text = "".join(" " if unicodedata.category(char) == "Cc" else char for char in text).strip()
    if not text:
        raise FirstboatError(BAD_INPUT, "the text is empty")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise FirstboatError(BAD_INPUT, "the text holds characters that are not valid text")
    return text


# ---------------------------------------------------------------- Claude's screen

LINE = re.compile("─{20,}")
STYLE = re.compile(r"\x1b\[[0-9;:?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\\\)|\x1b[()][A-Z0-9]|[\x0e\x0f]")
DIM = re.compile(r"\x1b\[(?:[0-9;]*;)?2m.*?(?=\x1b\[(?:0|22)?m|\n|\Z)")
FOOTER = re.compile(r"(?i)\b(enter to (confirm|select)|esc to (cancel|exit))\b")
MARKED = re.compile(r"^[\s│]*❯\s*(?:\d+[.)]\s|(?:Yes|No)\b)")
OPTION = re.compile(r"^[\s│]*(❯)?\s*(?:\d+[.)]\s*)?((?:Yes|No)\b.*?)[\s│]*$")
# The only two questions that are answered: name -> (words on the screen, its yes line)
KNOWN = {"trust": ("accessing workspace", "Yes, I trust this folder"),
         "bypass": ("bypass permissions", "Yes, I accept")}


def has_input_box(lines):
    """Claude's own input line: a rule, then the prompt mark, then a rule below."""
    for index in range(max(0, len(lines) - 14), len(lines) - 2):
        if (LINE.search(lines[index]) and lines[index + 1].lstrip(" │")[:1] in ("❯", ">")
                and any(LINE.search(line) for line in lines[index + 2:])):
            return True
    return False


def screen(pane):
    """("trust"|"bypass", True when the mark is on Yes) | ("other", False) | ("ready", False) | ("", False)"""
    lines = [line.rstrip() for line in pane.splitlines() if line.strip()]
    box = has_input_box(lines)
    dialog = any(FOOTER.search(line) for line in lines[-3:]) or (
        not box and any(FOOTER.search(line) or MARKED.match(line) for line in lines[-15:]))
    if not dialog:
        return ("ready" if box else ""), False
    shown = "\n".join(lines[-30:]).lower()
    options = [match.groups() for match in map(OPTION.match, lines[-15:]) if match]
    for name, (words, yes) in KNOWN.items():
        if words in shown and yes in [text for _, text in options]:
            return name, [text for mark, text in options if mark] == [yes]
    return "other", False


def pane_of(client, boat):
    """("none"|"dead"|"alive", the screen as it is)"""
    target = quote("=%s:" % boat["name"])
    # a dead pane is scrolled up by one line for tmux's own message, so its history is read too
    out = run(client, boat, "if tmux has-session -t {name} 2>/dev/null; then dead=$(tmux display-message -p -t {target} '#{{pane_dead}}'); "
              "echo \"$dead\"; if [ \"$dead\" = 1 ]; then tmux capture-pane -p -S -100 -t {target}; "
              "else tmux capture-pane -p -t {target}; fi; else echo none; fi".format(name=quote("=" + boat["name"]), target=target),
              "reading the screen")
    first, _, pane = out.partition("\n")
    return {"0": "alive", "1": "dead"}.get(first.strip(), "none"), pane


def shown(pane):
    return fb_common.scrub("\n".join(line.rstrip() for line in pane.splitlines()).strip())


def not_started(boat, why, pane, **extra):
    return FirstboatError(UNREACHABLE, "Claude did not start on %s: %s" % (boat["name"], why), pane=shown(pane), **extra)


def press(client, boat, key):
    run(client, boat, "tmux send-keys -t %s %s" % (quote("=%s:" % boat["name"]), key), "pressing " + key)


def press_enter_on_yes(client, boat, yes):
    """Enter, only if the mark is on this yes line at this very moment."""
    target = quote("=%s:" % boat["name"])
    script = "if tmux capture-pane -p -t %s | grep -qE %s; then tmux send-keys -t %s Enter; echo pressed; fi" % (
        target, quote("❯ *([0-9]+[.)] *)?" + yes), target)
    return run(client, boat, script, "confirming").strip() == "pressed"


def wait_for_claude(client, boat):
    """Pass the two start questions and wait for Claude's input line, seen twice. Returns the questions it answered.
    Enter is pressed once per question, so a slow screen never gives a second Enter to the next question."""
    deadline = time.time() + START_WAIT
    confirmed, before, moved = [], "", 0.0
    while True:
        session, pane = pane_of(client, boat)
        if session != "alive":
            raise not_started(boat, "it ended", pane, ended=True)
        kind, on_yes = screen(pane)
        if kind == "ready" and before == "ready":
            return confirmed
        if kind == "other" and before == "other":
            raise not_started(boat, "it waits at a question that is not answered for you", pane, dialog=True)
        if kind in KNOWN and kind not in confirmed:
            if on_yes:
                if press_enter_on_yes(client, boat, KNOWN[kind][1]):
                    confirmed.append(kind)
            elif kind != before or time.time() - moved > 3:
                press(client, boat, "Down")
                moved = time.time()
        if time.time() > deadline:
            raise not_started(boat, "its screen is not there after %d s" % START_WAIT, pane, dialog=kind in KNOWN)
        before = kind
        time.sleep(POLL)


def launch(client, boat, mode, prompt, resume):
    """Start tmux with Claude in the work folder; a dead session of that name is replaced, a living one never."""
    if mode not in MODES:
        raise FirstboatError(BAD_INPUT, "the setting mode is %r; it must be one of %s" % (mode, ", ".join(MODES)))
    if prompt.startswith("-") or " " not in prompt:
        prompt = " " + prompt    # never an option or a subcommand of claude
    claude = "exec claude %s--permission-mode %s --name %s %s" % (
        "--continue " if resume else "", quote(mode), quote(boat["name"]), quote(prompt))
    name, folder = quote("=" + boat["name"]), quote(sent_work(boat)["dir"])
    script = ("test -d {folder} || {{ echo 'the work folder is gone' >&2; exit 1; }}; "
              "if tmux has-session -t {name} 2>/dev/null; then "
              "[ \"$(tmux display-message -p -t {pane} '#{{pane_dead}}')\" = 1 ] || exit 0; tmux kill-session -t {name}; fi; "
              "tmux start-server \\; set-option -g remain-on-exit on \\; "
              "new-session -d -s {plain} -x 200 -y 50 -c {folder} bash -lc {claude}").format(
                  folder=folder, name=name, pane=quote("=%s:" % boat["name"]), plain=quote(boat["name"]), claude=quote(claude))
    run(client, boat, script, "starting Claude")
    return wait_for_claude(client, boat)


def save_claude(boat, mode, restarted):
    """Note the start; a waiting task becomes sent."""
    with boat_row(boat) as (state, row):
        old = row.get("claude") or {"restarts": 0}
        row["claude"] = {"mode": mode, "started": int(time.time()), "restarts": old["restarts"] + (1 if restarted else 0)}
        task = fb_common.find_task(state, row["task"])
        task["boat"] = row["name"]
        if task["state"] == "waiting":
            fb_task.set_state(state, task, "sent", "on " + row["name"])
        elif restarted:
            fb_common.add_history(task, "Claude restarted on " + row["name"])
        return row["claude"]["restarts"]


# ---------------------------------------------------------------- send

def remove_quietly(client, boat, name):
    with contextlib.suppress(FirstboatError):
        client.exec(boat["id"], "rm -f " + quote("%s/%s" % (REMOTE, name)), timeout=30)


def bundle_base(repo, slug, path):
    """Write the main checkout's branch, and only that, into path. Returns (branch, commit)."""
    done = git(repo, "symbolic-ref", "-q", "--short", "HEAD", check=False)
    base = done.stdout.strip()
    if done.returncode != 0 or not base:
        raise FirstboatError(REFUSED, "%s is on no branch (detached HEAD); check out its base branch first" % repo)
    if base == "fb/" + slug:
        raise FirstboatError(REFUSED, "%s has the task's own branch %s checked out; check out its base branch first" % (repo, base))
    if git(repo, "rev-parse", "--is-shallow-repository") == "true":
        raise FirstboatError(REFUSED, "%s is a shallow clone; run git fetch --unshallow there first" % repo)
    if git(repo, "rev-parse", "-q", "--verify", "refs/heads/" + base, check=False).returncode != 0:
        raise FirstboatError(REFUSED, "%s has no commit on %s yet" % (repo, base))
    git(repo, "bundle", "create", path, "refs/heads/" + base, timeout=1800)
    return base, only_head(repo, path, "refs/heads/" + base)


def only_head(repo, path, ref):
    """The commit of the one ref in a bundle; anything else in it is refused."""
    done = git(repo, "bundle", "list-heads", path, check=False)
    heads = [line.split(" ", 1) for line in done.stdout.splitlines()]
    if done.returncode != 0 or len(heads) != 1 or len(heads[0]) != 2 or heads[0][1] != ref or not SHA.fullmatch(heads[0][0]):
        raise FirstboatError(REFUSED, "the bundle does not hold exactly %s; it is not used" % ref)
    return heads[0][0]


def found_work(client, boat, folder, branch):
    """What is at the work folder: None, or (base branch, base commit) as the send noted them there."""
    script = ("mkdir -p {remote} {work} || exit 1; if [ ! -e {folder} ]; then echo none; "
              "elif git -C {folder} show-ref --verify -q {ref}; then echo have; "
              "git -C {folder} config firstboat.base; git -C {folder} config firstboat.commit; else echo other; fi").format(
                  remote=REMOTE, work=WORK, folder=quote(folder), ref=quote("refs/heads/" + branch))
    lines = run(client, boat, script + "; true", "looking for the work folder").split()
    if lines[:1] == ["none"]:
        return None
    if lines[:1] != ["have"]:
        raise FirstboatError(REFUSED, "%s is on %s without the branch %s; it is left as it is" % (folder, boat["name"], branch))
    return tuple(lines[1:3])


def clone_script(boat, folder, base, commit, branch):
    temp = "%s/.send.%s" % (WORK, os.path.basename(folder))
    values = dict(bundle=quote(REMOTE + "/project.bundle"), temp=quote(temp), folder=quote(folder), base=quote(base), commit=quote(commit),
                  branch=quote(branch), name=quote(boat["name"]), mail=quote(boat["name"] + "@firstboat.invalid"))
    return ("set -e; rm -rf {temp}; git clone -q --no-tags -b {base} {bundle} {temp}; cd {temp}; git remote remove origin; "
            "git checkout -q --no-track -b {branch} {commit}; "
            "git config user.name >/dev/null || git config user.name {name}; "
            "git config user.email >/dev/null || git config user.email {mail}; "
            "git config firstboat.base {base}; git config firstboat.commit {commit}; "
            "[ \"$(git rev-parse HEAD)\" = {commit} ]; [ -z \"$(git remote)\" ]; cd /; mv -T {temp} {folder}; "
            "git -C {folder} rev-parse HEAD").format(**values)


def send(slug, client=None):
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    repo = checked_project(state, task["project"])
    boat = running(boat_of(state, slug))
    brief = fb_task.brief_path(slug)
    if not os.path.isfile(brief):
        raise FirstboatError(BAD_STATE, "the brief is gone: %s" % brief)
    client = client or fb_boat.Client()
    folder, branch = "%s/%s" % (WORK, task["project"]), "fb/" + slug
    there = found_work(client, boat, folder, branch)
    result = {"task": slug, "boat": boat["name"], "branch": branch}
    if there is None:
        left = git(repo, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all")
        with transit(slug + ".project") as path:
            base, commit = bundle_base(repo, slug, path)
            client.put(boat["id"], path, REMOTE + "/project.bundle")
        head = run(client, boat, clone_script(boat, folder, base, commit, branch), "unpacking the project", 600).strip()
        if head != commit:
            raise FirstboatError(UNREACHABLE, "the work folder on %s is at %s, not at %s" % (boat["name"], head[:60], commit))
        remove_quietly(client, boat, "project.bundle")
        result.update(sent=True, not_sent=len(left.splitlines()))
    else:
        result["sent"] = False
    client.put(boat["id"], brief, REMOTE + "/brief.md")
    if there is not None and not boat.get("work"):
        # the send was done but its answer was lost: what it noted on the boat is checked against the project
        base, commit = there if len(there) == 2 else ("", "")
        if not SHA.fullmatch(commit) or not is_ancestor(repo, commit, "refs/heads/" + base):
            raise FirstboatError(REFUSED, "the work folder on %s does not come from this project's base; it is left as it is" % boat["name"])
    if there is None or not boat.get("work"):
        with boat_row(boat) as (_, row):
            row["work"] = {"dir": folder, "base": base, "base_commit": commit, "branch": branch,
                           "fetched_head": None, "fetched_report": None, "fetched_at": None}
    return result


def is_ancestor(repo, old, new):
    return git(repo, "merge-base", "--is-ancestor", old, new, check=False).returncode == 0


# ---------------------------------------------------------------- Claude on the boat

def work(slug, client=None):
    state = fb_common.load()
    fb_common.find_task(state, slug)
    boat = running(boat_of(state, slug))
    sent_work(boat)
    client = client or fb_boat.Client()
    alive = pane_of(client, boat)[0] == "alive"
    if boat.get("claude") and not alive:
        return restart(boat["name"], client=client)
    mode = state["settings"]["mode"]
    confirmed = wait_for_claude(client, boat) if alive else launch(client, boat, mode, BRIEF_PROMPT, False)
    if not boat.get("claude"):
        save_claude(boat, mode, False)
    return {"boat": boat["name"], "task": slug, "started": not alive, "confirmed": confirmed}


def restart(name, note="", client=None):
    state = fb_common.load()
    boat = running(fb_common.find_boat(state, name))
    sent_work(boat)
    note = one_line(note) if note else ""
    client = client or fb_boat.Client()
    if pane_of(client, boat)[0] == "alive":
        return {"boat": name, "restarted": False, "why": "Claude still runs there; use tell"}
    mode = state["settings"]["mode"]
    continued = True
    try:
        confirmed = launch(client, boat, mode, note or RESTART_PROMPT, True)
    except FirstboatError as error:
        if not error.extra.get("ended"):
            raise
        continued = False    # no conversation to continue: a fresh one
        confirmed = launch(client, boat, mode, (BRIEF_PROMPT + " " + note).strip(), False)
    return {"boat": name, "restarted": True, "continued": continued, "confirmed": confirmed, "restarts": save_claude(boat, mode, True)}


def input_box(styled):
    """What stands typed in Claude's input line, from a screen read with its colours (capture-pane -e); None when no
    input line is there. The grey suggestion of an empty line is dim on the screen and is not typed text."""
    lines = [line for line in styled.splitlines() if plain(line).strip()]
    rules = [index for index, line in enumerate(lines) if LINE.search(plain(line))]
    if len(rules) < 2 or plain(lines[rules[-2] + 1]).lstrip(" │")[:1] not in ("❯", ">"):
        return None
    inside = "\n".join(lines[rules[-2] + 1:rules[-1]])
    return plain(DIM.sub("", inside)).lstrip(" │")[1:].replace("\xa0", " ").strip(" │\n")


def plain(styled):
    return STYLE.sub("", styled)


def squeezed(text):
    """Without spaces and line breaks: the screen wraps a long line where it wants."""
    return re.sub(r"[\s│]+", "", text)


def styled_screen(client, boat, first=""):
    target = quote("=%s:" % boat["name"])
    return run(client, boat, "%stmux capture-pane -e -p -t %s" % (first, target), "reading the input line")


def clear_input(client, boat):
    """Empty Claude's input line and see that it is empty: a text left there would be glued to the message."""
    keys = "tmux send-keys -t %s C-e; tmux send-keys -t %s -N 12 C-u; tmux send-keys -t %s -N 12 C-k; sleep 0.4; " % (
        (quote("=%s:" % boat["name"]),) * 3)
    styled = styled_screen(client, boat)
    removed = input_box(styled)
    for _ in range(CLEAR_TRIES):
        typed = input_box(styled)
        if typed == "":
            return removed
        if typed is None and screen(plain(styled))[0] in ("other",) + tuple(KNOWN):
            break
        styled = styled_screen(client, boat, keys if typed else "sleep 0.4; ")
    raise FirstboatError(UNREACHABLE, "the input line on %s could not be cleared; nothing was typed or sent" % boat["name"], pane=shown(plain(styled)))


def arrived(styled, text):
    """The input line is empty again and the message stands above it, after Claude's mark for what the user said."""
    if input_box(styled) != "":
        return False
    above = plain(styled)
    above = above[:above.rindex("❯")]
    return any(squeezed(part).startswith(squeezed(text)) for part in above.split("❯")[1:])


def as_file(client, boat, text):
    """Put a long message on the boat as a file. Returns the short line that points to it."""
    name = "message-%s.md" % hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]
    with transit(boat["name"] + ".message") as path:
        fb_common.write_text(path, text.rstrip() + "\n")
        client.put(boat["id"], path, "%s/%s" % (REMOTE, name))
    return "A message from the first mate is in ~/firstboat/%s. Read it and follow it." % name


def tell(name, text, client=None):
    """Clear the input line, type, look that exactly this text stands there, press Enter, look that it arrived."""
    line = one_line(text)
    if line[0] in "/!#":
        raise FirstboatError(BAD_INPUT, "a message that starts with %s would be a command of Claude Code, not a message" % line[0])
    boat = running(fb_common.find_boat(fb_common.load(), name))
    client = client or fb_boat.Client()
    session, pane = pane_of(client, boat)
    if session != "alive":
        raise FirstboatError(REFUSED, "Claude does not run on %s; run fb_crew.py restart --boat %s" % (name, name), session=session)
    if screen(pane)[0] in ("other",) + tuple(KNOWN):
        raise FirstboatError(REFUSED, "%s shows a question; the text would answer it, so it was not typed" % name, dialog=True, pane=shown(pane))
    if len(line) > TEXT_MAX:
        line = as_file(client, boat, text)
    removed = clear_input(client, boat)
    target = quote("=%s:" % name)
    # tmux takes a ; at the very end of a word as its own separator, also with -l
    keys = line[:-1] + "\\;" if line.endswith(";") else line
    styled = styled_screen(client, boat, "tmux send-keys -t %s -l -- %s; sleep 0.4; " % (target, quote(keys)))
    if squeezed(input_box(styled) or "") != squeezed(line):
        styled = styled_screen(client, boat, "sleep 1; ")
    if squeezed(input_box(styled) or "") != squeezed(line):
        with contextlib.suppress(FirstboatError):
            clear_input(client, boat)
        raise FirstboatError(UNREACHABLE, "the text does not stand in the input line on %s as it was typed; it was not sent" % name,
                             told=False, pane=shown(plain(styled)))
    try:
        styled = styled_screen(client, boat, "tmux send-keys -t %s Enter; sleep 0.5; " % target)
        result = {"boat": name, "told": True, "removed": fb_common.scrub(removed) or None}
        for _ in range(SEEN_TRIES):
            if arrived(styled, line):
                return result
            # the input line held exactly this text and Enter was pressed: a question or the end in its place means it was taken
            session, pane = pane_of(client, boat)
            if session != "alive" or screen(pane)[0] == "other":
                return dict(result, now="a question is on the screen" if session == "alive" else "Claude ended", pane=shown(pane))
            styled = styled_screen(client, boat, "sleep 0.7; ")
    except FirstboatError as error:
        raise FirstboatError(error.code, "it is not known whether the message arrived on %s; look with read before you tell it again: %s" % (name, error))
    raise FirstboatError(UNREACHABLE, "the message was not seen on the screen of %s after Enter; look with read before you tell it again" % name,
                         told=False, pane=shown(plain(styled)))


def tell_or_restart(client, boat, text):
    if pane_of(client, boat)[0] == "alive":
        return tell(boat["name"], text, client=client)
    return restart(boat["name"], text, client=client)


def back_to_working(slug, note):
    with fb_common.change() as state:
        fb_task.set_state(state, slug, "working", note)


def answer(slug, text, client=None):
    """The question stays (or comes back) until the crewmate was told, so a failure in the middle can be repeated."""
    if not text.strip():
        raise FirstboatError(BAD_INPUT, "the answer is empty")
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    boat = boat_of(state, slug)
    sent_work(boat)
    if task["state"] != "working" and "working" not in fb_task.NEXT[task["state"]]:
        raise FirstboatError(REFUSED, "%s is %s; there is nothing to answer" % (slug, task["state"]))
    client = client or fb_boat.Client()
    boat = reachable(client, slug)
    with transit(slug + ".answer") as path:
        fb_common.write_text(path, text.rstrip() + "\n")
        client.put(boat["id"], path, REMOTE + "/answer.md")
    asked = move_question(client, boat)
    if asked and task["state"] in ("sent", "working"):
        with fb_common.change() as state:
            fb_task.set_state(state, slug, "question")
    try:
        told = tell_or_restart(client, boat, ANSWER_PROMPT)
    except FirstboatError:
        if asked:
            with contextlib.suppress(FirstboatError):
                run(client, boat, "cd %s && { [ -e question.md ] || mv %s question.md; }" % (REMOTE, quote(asked)), "putting the question back")
        raise
    back_to_working(slug, "answered")
    return {"task": slug, "boat": boat["name"], "question": asked or None, "restarted": bool(told.get("restarted"))}


def question(slug, client=None):
    """The crewmate's open question as text, scrubbed."""
    boat = running(boat_of(fb_common.load(), slug))
    client = client or fb_boat.Client()
    with transit(slug + ".question") as path:
        client.get(boat["id"], REMOTE + "/question.md", path)
        with open(path, "rb") as handle:
            return fb_common.scrub(handle.read().decode("utf-8", "replace")).strip()


def move_question(client, boat):
    """question.md -> question-<n>.md with the next free number. Returns the new name, "" when there is none."""
    return run(client, boat, "cd %s && if [ -f question.md ]; then n=1; while [ -e question-$n.md ]; do n=$((n+1)); done; "
               "mv question.md question-$n.md && echo question-$n.md; fi" % REMOTE, "putting the question aside").strip()


def read(name, client=None, lines=200):
    boat = running(fb_common.find_boat(fb_common.load(), name))
    target = quote("=%s:" % name)
    out = run(client or fb_boat.Client(), boat, "if tmux has-session -t %s 2>/dev/null; then tmux capture-pane -p -J -S -%d -t %s; "
              "else echo '(no Claude session on this boat)'; fi" % (quote("=" + name), lines, target), "reading the screen")
    return "\n".join(shown(out).splitlines()[-lines:])


def look(name, client=None):
    return fb_boat.probe(client or fb_boat.Client(), running(fb_common.find_boat(fb_common.load(), name)))


# ---------------------------------------------------------------- fetch

def pack_result(client, boat, kind):
    """Build result.bundle on the boat. Returns (commit of the task's branch, number of commits)."""
    job = sent_work(boat)
    script = ("cd {folder} || exit 1; changed=$(git status --porcelain --untracked-files=all) || exit 1; "
              "if [ -n \"$changed\" ]; then echo \"dirty $(printf '%s\\n' \"$changed\" | wc -l)\"; exit 0; fi; "
              "[ -f {remote}/report.md ] || {{ echo noreport; exit 0; }}; head=$(git rev-parse --verify {ref}) || exit 1; "
              "count=$(git rev-list --count {base}..\"$head\") || exit 1; rm -f {remote}/result.bundle; "
              "if [ \"$count\" != 0 ]; then git bundle create {remote}/result.bundle {base}..{ref} || exit 1; fi; "
              "echo \"packed $head $count\"").format(
                  folder=quote(job["dir"]), remote=REMOTE, ref=quote("refs/heads/" + job["branch"]), base=quote(job["base_commit"]))
    words = (run(client, boat, script, "packing the work", 600).strip().splitlines() or [""])[-1].split()
    if words[:1] == ["dirty"]:
        raise FirstboatError(REFUSED, "%s files on %s are not committed (new files count too); tell the crewmate to commit, ignore or "
                             "remove them" % (words[1], boat["name"]), dirty=int(words[1]))
    if words == ["noreport"]:
        raise FirstboatError(REFUSED, "there is no report.md on %s yet; the work is not done" % boat["name"])
    if len(words) != 3 or words[0] != "packed" or not SHA.fullmatch(words[1]) or not words[2].isdigit():
        raise FirstboatError(UNREACHABLE, "the answer of %s was not understood" % boat["name"])
    if words[2] == "0" and kind == "ship":
        raise FirstboatError(REFUSED, "%s has no commit on %s; there is nothing to bring back" % (boat["name"], job["branch"]))
    return words[1], int(words[2])


def get_report(client, boat, slug, expected):
    """The report as text, only when it is the one the probe saw."""
    with transit(slug + ".report") as path:
        client.get(boat["id"], REMOTE + "/report.md", path)
        with open(path, "rb") as handle:
            raw = handle.read()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise FirstboatError(UNREACHABLE, "the report on %s changed during the fetch; run it again" % boat["name"])
    return fb_common.scrub(raw.decode("utf-8", "replace"))


def take_commits(repo, slug, job, path, head):
    """Check the bundle, bring its commits into refs/firstboat/<slug>, then move the branch fb/<slug>."""
    branch = "refs/heads/" + job["branch"]
    done = git(repo, "bundle", "verify", path, check=False)
    if done.returncode != 0:
        raise FirstboatError(REFUSED, "the bundle is damaged or does not fit this project: %s" % done.stderr.strip()[-300:])
    if only_head(repo, path, branch) != head:
        raise FirstboatError(REFUSED, "the bundle holds another commit than the boat shows; it is not used, run fetch again")
    private = "refs/firstboat/" + slug
    done = git(repo, "-c", "transfer.fsckObjects=true", "-c", "fetch.fsckObjects=true", "-c", "fetch.prune=false", "-c", "fetch.pruneTags=false",
               "-c", "gc.auto=0", "-c", "maintenance.auto=false", "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
               path, "+%s:%s" % (branch, private), timeout=1800, check=False)
    if done.returncode != 0:
        raise FirstboatError(REFUSED, "git refused the bundle: %s" % done.stderr.strip()[-300:])
    if git(repo, "rev-parse", "--verify", private) != head:
        raise FirstboatError(REFUSED, "the fetched commit is not the one the boat shows; it is not used")
    if not is_ancestor(repo, job["base_commit"], head):
        raise FirstboatError(REFUSED, "the work does not stand on the commit it was sent from; it stays in %s and is not used" % private)
    move_branch(repo, branch, head, job["fetched_head"])


def move_branch(repo, branch, head, fetched_before):
    old = git(repo, "rev-parse", "-q", "--verify", branch, check=False).stdout.strip()
    if old == head:
        return
    if old and old != fetched_before and not is_ancestor(repo, old, head):
        raise FirstboatError(REFUSED, "the branch %s in the project was changed by someone else; it is left as it is" % branch)
    if "branch " + branch in git(repo, "worktree", "list", "--porcelain").splitlines():
        raise FirstboatError(REFUSED, "the branch %s is checked out in a worktree of the project; it is left as it is" % branch)
    git(repo, "update-ref", "-m", "firstboat: fetched", branch, head, old or "0" * len(head))


def fetch(slug, client=None):
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    if task["state"] in ("waiting", "landed", "dropped"):
        raise FirstboatError(REFUSED, "%s is %s; there is nothing to fetch" % (slug, task["state"]))
    repo = project_path(state, task["project"])
    boat = running(boat_of(state, slug))
    job = sent_work(boat)
    client = client or fb_boat.Client()
    head, count = pack_result(client, boat, task["kind"])
    seen = fb_boat.probe(client, boat)
    if seen["head"] != head:
        raise FirstboatError(REFUSED, "the work folder on %s is not at the end of %s; the crewmate must check that branch out" % (boat["name"], job["branch"]))
    if seen["dirty"] or not seen["report"]:
        raise FirstboatError(REFUSED, "%s changed during the fetch; run it again when the crewmate is done" % boat["name"])
    report = get_report(client, boat, slug, seen["report"])
    if count:
        with transit(slug + ".result") as path:
            client.get(boat["id"], REMOTE + "/result.bundle", path)
            take_commits(repo, slug, job, path, head)
            fb_common.retry_permission(lambda: os.replace(path, os.path.join(fb_common.folder("bundles"), slug + ".bundle")))
    elif not is_ancestor(repo, head, job["base_commit"]):
        raise FirstboatError(REFUSED, "the commit on %s is not known here" % boat["name"])
    report_path = os.path.join(fb_common.folder("reports"), slug + ".md")
    fb_common.write_text(report_path, report)
    with boat_row(boat) as (state, row):
        new = (row["work"]["fetched_head"], row["work"]["fetched_report"]) != (head, seen["report"])
        row["work"].update(fetched_head=head, fetched_report=seen["report"], fetched_at=int(time.time()))
        task = fb_common.find_task(state, slug)
        task["commit"] = head if count else None
        if new and task["state"] == "checked":
            fb_task.set_state(state, task, "working", "new work came after the check")
        if task["state"] != "checked":
            fb_task.set_state(state, task, "reported", "%d commits fetched" % count)
    return {"task": slug, "boat": boat["name"], "commits": count, "commit": head if count else None,
            "branch": job["branch"] if count else None, "report": report_path}


# ---------------------------------------------------------------- base, dispatch

def base(slug, client=None):
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    repo = checked_project(state, task["project"])
    boat = running(boat_of(state, slug))
    job = sent_work(boat)
    if task["state"] != "working" and "working" not in fb_task.NEXT[task["state"]]:
        raise FirstboatError(REFUSED, "%s is %s; it needs no newer base" % (slug, task["state"]))
    ref = "refs/heads/" + job["base"]
    newest = git(repo, "rev-parse", "--verify", ref)
    if is_ancestor(repo, newest, job["base_commit"]):
        return {"task": slug, "boat": boat["name"], "sent": False, "why": "%s has nothing new since the send" % job["base"]}
    client = client or fb_boat.Client()
    with transit(slug + ".base") as path:
        git(repo, "bundle", "create", path, "^" + job["base_commit"], ref, timeout=1800)
        newest = only_head(repo, path, ref)
        client.put(boat["id"], path, REMOTE + "/base.bundle")
    there = "refs/remotes/laptop/" + job["base"]
    out = run(client, boat, "cd %s && git fetch -q --no-tags %s/base.bundle %s && git rev-parse %s" % (
        quote(job["dir"]), REMOTE, quote("+%s:%s" % (ref, there)), quote(there)), "taking the new base", 600)
    if out.strip() != newest:
        raise FirstboatError(UNREACHABLE, "the new base on %s is not the one that was sent" % boat["name"])
    remove_quietly(client, boat, "base.bundle")
    merge = "git merge " + quote("laptop/" + job["base"])
    told = tell_or_restart(client, boat, "The project's base moved on. In the work folder run `%s`, solve the conflicts, run the proof "
                           "again, commit, and write a new full report as the last step." % merge)
    back_to_working(slug, "got the newest base " + newest[:12])
    return {"task": slug, "boat": boat["name"], "sent": True, "base": newest, "restarted": bool(told.get("restarted"))}


def dispatch(slug, client=None):
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    checked_project(state, task["project"])
    if fb_task.is_over(task):
        raise FirstboatError(REFUSED, "%s is over (%s)" % (slug, task["state"]))
    client = client or fb_boat.Client()
    if fb_common.task_boat(state, slug) is None:
        fb_boat.start_boat(slug, client)
    reachable(client, slug)
    result = send(slug, client)
    result.update(work(slug, client))
    return result


# ---------------------------------------------------------------- command line

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("dispatch", "send", "work", "question", "answer", "fetch", "base"):
        commands.add_parser(name).add_argument("--task", required=True)
    for name in ("restart", "tell", "read", "look"):
        commands.add_parser(name).add_argument("--boat", required=True)
    commands.choices["restart"].add_argument("--note", default="")
    for name in ("tell", "answer"):
        commands.choices[name].add_argument("--text", required=True)
    args = parser.parse_args(argv)
    if args.command == "read":
        sys.stdout.write(read(args.boat) + "\n")
        return 0
    if args.command == "question":
        sys.stdout.write(question(args.task) + "\n")
        return 0
    if args.command in ("tell", "answer"):
        result = tell(args.boat, args.text) if args.command == "tell" else answer(args.task, args.text)
    elif args.command == "restart":
        result = restart(args.boat, args.note)
    else:
        result = globals()[args.command](args.boat if args.command == "look" else args.task)
    fb_common.emit(dict({"ok": True}, **result))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
