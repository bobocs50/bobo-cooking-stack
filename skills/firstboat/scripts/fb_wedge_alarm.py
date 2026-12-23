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

fb_wedge_alarm.py - the alarm when a held message cannot be delivered for too long.
From bin/fm-supervise-daemon.sh (inject_wedge_alarm and the wedge_alarm_* functions) and docs/wedge-alarm.md.

A held message is a steer whose doorbell could not be rung: the worker is busy, its input line holds a draft, its Claude has
ended, or typing failed. fb_inbox_watch.py keeps since when; past FM_MAX_DEFER_SECS (300) this alarm is raised, at most once
per that time: an ERROR line in the watcher's log, the durable marker <state>/.steer-wedged, and an active alert outside every
terminal. Nothing is lost: the record and the wake queue both stay.

Channels: <firstboat home>/config/wedge-alarm (FM_CONFIG_OVERRIDE names another folder), one per line, # is a comment; every
listed one fires, best-effort. FM_WEDGE_ALARM_CHANNEL overrides the file.
  off              no active alert at all, wherever it stands; the marker stays
  auto | default   macOS: osascript; other systems have no built-in channel, use command:
  osascript        a macOS Notification Center banner
  sound:off        the banner without its sound
  command:<cmd>    run <cmd> with sh -c, the summary as $1 and on stdin (Windows without sh: with cmd, on stdin only)
Without the file: auto. A channel that fails or hangs (FM_WEDGE_ALARM_TIMEOUT_SECS, 10) is logged and the next one runs.
FM_WEDGE_ALARM_EXEC replaces every notifier by that program (channel, summary); "discard" fires nothing: the tests' seam.

Not ported: the channels herdr and rex and the tmux status line flash (terminals firstboat has not).

Python 3, standard library only.
"""

import os
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_task_inbox  # type: ignore[import-not-found]  # noqa: E402

MAX_DEFER_SECS_DEFAULT = 300
TIMEOUT_SECS_DEFAULT = 10
MARKER = ".steer-wedged"
TITLE = "firstboat: messages to the crew WEDGED"
LAST_EPOCH = [0.0]    # of this process: a marker that cannot be written must not make the alert repeat


def max_defer_secs():
    return fb_task_inbox.number("FM_MAX_DEFER_SECS", MAX_DEFER_SECS_DEFAULT)


def configured_channels():
    """The channel directives in order; auto follows when only sound:off, or nothing, was set."""
    named = os.environ.get("FM_WEDGE_ALARM_CHANNEL")
    if named:
        lines = named.split("\n")
    else:
        try:
            with open(os.path.join(fb_task_inbox.config_dir(), "wedge-alarm"), encoding="utf-8", errors="replace") as handle:
                lines = handle.read().split("\n")
        except OSError:
            lines = []
    found = [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]
    return found if [line for line in found if line != "sound:off"] else found + ["auto"]


def platform_default():
    return "osascript" if sys.platform == "darwin" and shutil.which("osascript") else ""


def stop_group(process):
    """End the notifier and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        for sent in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, sent)
            except OSError:
                break
            time.sleep(0.2)
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        pass


def group_lives(process):
    """Whether the notifier, or a program it left in the background, still runs."""
    if process.poll() is None:
        return True
    if os.name == "nt":
        return False
    try:
        os.killpg(process.pid, 0)
    except OSError:
        return False
    return True


def run_bounded(channel, argv, log, text=""):
    """The exit code of a notifier in a process group of its own; 124 when it was ended after the time limit, 127 when it cannot start."""
    limit = fb_task_inbox.number("FM_WEDGE_ALARM_TIMEOUT_SECS", TIMEOUT_SECS_DEFAULT) or TIMEOUT_SECS_DEFAULT
    own = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    try:
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **own)
    except OSError:
        return 127
    try:
        try:
            process.stdin.write(text.encode("utf-8"))
            process.stdin.close()
        except OSError:
            pass    # it does not read
        start = time.monotonic()
        while group_lives(process):
            if time.monotonic() - start >= limit:
                stop_group(process)
                log("wedge alarm: %s notifier timed out after %ds (limit %ds)" % (channel, time.monotonic() - start, limit))
                return 124
            time.sleep(0.05)
    except BaseException:    # the watcher is being ended: its notifier goes with it
        stop_group(process)
        raise
    return process.returncode


def via_osascript(summary, sound, log):
    """The summary is an argument and never part of the script; without sound the clause is left out (an empty name still sounds)."""
    if not shutil.which("osascript"):
        log("wedge alarm: osascript not found; cannot post a macOS notification")
        return False
    script = 'display notification (item 1 of argv) with title "%s"%s' % (TITLE, " sound name (item 2 of argv)" if sound else "")
    done = run_bounded("osascript", ["osascript", "-e", "on run argv", "-e", script, "-e", "end run", summary] + ([sound] if sound else []), log)
    if done != 0:
        log("wedge alarm: osascript notification failed")
    return done == 0


def via_command(command, summary, log):
    """The owner's own command. It is never written to the log: it can hold a token."""
    if not command.strip():
        log("wedge alarm: empty command: channel; nothing to run")
        return False
    shell = shutil.which("sh")
    argv = [shell, "-c", command, "fm-wedge-alarm", summary] if shell else ["cmd", "/c", command]
    done = run_bounded("command", argv, log, summary + "\n")
    if done != 0:
        log("wedge alarm: command channel exited %s (command redacted)" % done)
    return done == 0


def emit(channel, summary, log, command="", sound="Basso"):
    """The single place where a notifier is run; FM_WEDGE_ALARM_EXEC replaces it."""
    override = os.environ.get("FM_WEDGE_ALARM_EXEC", "")
    if override == "discard":
        return True
    if override:
        done = run_bounded(channel, [override, channel, summary], log)
        if done != 0:
            log("wedge alarm: notifier override exited %s for channel '%s'" % (done, channel))
        return done == 0
    return via_osascript(summary, sound, log) if channel == "osascript" else via_command(command, summary, log)


def notify(summary, marker, log):
    """Fire every configured channel, best-effort: no failure ever reaches the watcher."""
    channels = configured_channels()
    if "off" in channels:
        return
    sound = "" if "sound:off" in channels else "Basso"
    for channel in channels:
        if channel in ("auto", "default"):
            channel = platform_default()
        if channel == "sound:off":
            continue
        if not channel:
            log("wedge alarm: no OS-level alert channel on %s; durable marker %s is the only signal - set config/wedge-alarm "
                "(e.g. a command: directive)" % (sys.platform, marker))
        elif channel == "osascript":
            emit("osascript", summary, log, sound=sound)
        elif channel.startswith("command:"):
            emit("command", summary, log, channel[len("command:"):])
        else:
            log("wedge alarm: unrecognized active-alert channel directive (redacted); marker still written")


def inject_wedge_alarm(state, age, why, items, log, now=None):
    """Raise the alarm for the oldest held message, `age` seconds old. True when it was raised now, False within the time of the last."""
    now = time.time() if now is None else now
    marker, limit = os.path.join(state, MARKER), max_defer_secs()
    if fb_task_inbox.path_age(marker, now) < limit:
        return False
    alert = not (LAST_EPOCH[0] and now - LAST_EPOCH[0] < limit)
    if alert:
        LAST_EPOCH[0] = now
        log("ERROR: message to the crew undelivered %ds; last delivery failure: %s. Record + wake-queue preserved; alarm marker written." % (age, why))
    try:
        with open(marker, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("firstboat messages WEDGED: %ds undelivered as of %s\nLast delivery failure: %s\nHeld messages:\n%s\n" % (
                age, time.strftime("%Y-%m-%dT%H:%M:%S%z"), why, "\n".join(items)))
        os.utime(marker, (now, now))
    except OSError:
        pass
    if alert:
        notify("messages to the crew WEDGED %ds undelivered - see %s" % (age, marker), marker, log)
    return alert


def clear(state):
    """Every held message was delivered: the marker goes."""
    fb_task_inbox.drop(os.path.join(state, MARKER))
