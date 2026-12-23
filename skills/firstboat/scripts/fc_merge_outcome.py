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

fc_merge_outcome.py - the one durable outcome of a confirmed merge. From bin/fm-merge-outcome-lib.sh.

A merge this home performed and a merge its watcher detected both use this, so neither depends on an agent
remembering it. The destination is the home's role, never the caller's choice:
  - a secondmate home reports upward on its parent channel (fc_parent_channel.py);
  - a main home reports to the captain through its wake queue.
A poll in a secondmate home also gets a local wake after the upward write, unless the caller says that its own event
is that wake (wake=False: fc_watch.py queues its `pr` event itself).

The task's latest pull request is remembered in <state>/<task>.pr-poll-merge-notified. The outcome is published before
that mark is written, so a failed mark may rarely repeat a line but never leaves a merge silent.

Left out: the fleet ledger. Different: firstmate's parser of review addresses is one pattern here (GitHub, Forgejo,
GitLab, Gerrit), and the lock is the lock file of fc_home.py.

Python 3, standard library only. A library: it has no command line.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_wake  # type: ignore[import-not-found]  # noqa: E402
import fc_home  # type: ignore[import-not-found]  # noqa: E402
import fc_parent_channel as channel  # type: ignore[import-not-found]  # noqa: E402

OK, FAILED, INVALID, NO_DESTINATION = 0, 1, 2, 3
URL = re.compile(r"https?://[^\s/()\"|]+/[^\s()\"|]+/(?:pulls?/[0-9]+|-/merge_requests/[0-9]+|\+/[0-9]+)")
LOCK_WAIT = 10


def pr_url(text):
    """The address of one pull request, or "" when the text is not exactly that."""
    text = (text or "").strip().rstrip("/")
    return text if URL.fullmatch(text) else ""


def mark_path(state, task):
    return os.path.join(state, task + ".pr-poll-merge-notified")


def notified(state, task, url):
    path = mark_path(state, task)
    return fc_home.regular(path) and fc_home.read(path).strip() == url


def report(home, state, task, url, origin, authority="", queue=None, wake=True):
    """Publish "merged <task> <url>" once. origin: self (this home merged) or poll (its watcher saw it).

    authority: away or external go onto the line, attended does not. Returns 0 recorded (or it already was), 2 an
    invalid request, 3 this home's role or parent binding cannot be read, 1 any other failure: the merge landed and
    the record did not, so a caller never treats that as success."""
    if origin not in ("self", "poll") or authority not in ("", "attended", "away", "external"):
        return INVALID
    url = pr_url(url)
    if not fc_home.valid_id(task) or not url:
        return INVALID
    suffix = " " + authority if authority in ("away", "external") else ""
    code, _ = channel.home_id(home)
    upward = code == 0
    if upward:
        code = channel.destination(home)[0]
    if code not in (0, channel.MAIN_HOME):
        return NO_DESTINATION
    if not os.path.isdir(state) or os.path.islink(state):
        return FAILED
    try:
        with fc_home.lock(mark_path(state, task) + ".lock", LOCK_WAIT):
            if notified(state, task, url):
                return OK
            if upward and channel.report(home, "done [key=merged-%s]: merged %s %s%s" % (task, task, url, suffix)):
                return FAILED
            if wake and (origin == "poll" or not upward):
                fb_wake.append(queue or fc_home.queue_dir(home), "check", "merged-%s-%s" % (task, url),
                               "check: merge landed: %s %s%s" % (task, url, suffix))
            fc_home.write(mark_path(state, task), url + "\n", 0o600)
    except (OSError, fc_home.Refused, fb_wake.FirstboatError):
        return FAILED
    return OK
