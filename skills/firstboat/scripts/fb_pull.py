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

import re

import fb_common
from fb_common import BAD_INPUT, REFUSED, FirstboatError

GH_TIMEOUT, PUSH_TIMEOUT = 60, 300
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

