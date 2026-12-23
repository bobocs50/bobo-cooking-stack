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

fb_usage_warner.py - opt-in local threshold warner for Claude usage windows (firstmate: bin/fm-usage-warner.sh).

  python fb_usage_warner.py [check]    read Claude usage once and warn only on a new threshold crossing (silent when unconfigured,
                                       unchanged, or nothing crossed)
  python fb_usage_warner.py board      the lines the board shows: each threshold that is passed now, and a read that fails
  python fb_usage_warner.py --help     print this help

A THRESHOLD WARNER, NOT A USAGE VIEWER. quota-axi (npm) is the one Claude-quota reader; this script never re-implements that read and
never renders a live percentage report. All it adds is: run that read, and speak once when a configured window reaches a configured
percentage of itself consumed.

`check` is the one read with two callers: the watchers every FB_CHECK_INTERVAL seconds (fb_watch_ticks.py), which turn its line into a
`check:` wake, and a person or script running it directly. No daemon, and no schedule of its own.

Thresholds: config/usage-warner in firstboat's folder. Without a valid one, `check` returns silently before any read. One
<window-id>:<percent> per line, split on the last colon so that model:fable:90 still parses; # starts a comment. <window-id> is the id
quota-axi itself uses (five_hour, seven_day, model:<name>); <percent> is how much of the window has been CONSUMED, a whole number from 1
to 100: seven_day:90 warns once the weekly window is 90% used. A line sound:off is accepted and changes nothing: banners are silent.

The read: quota-axi --provider claude --json --full --no-credential-refresh, for at most 10 seconds, or FB_CHECK_TIMEOUT (30) minus 3
when that is lower. It is strictly read-only: no flag that refreshes a login or asks for one is ever passed. The snapshot is checked and
the provider's row picked by the same functions the model rules use (fb_dispatch_lib.py). A read that yields no usable window is
reported, never assumed ok.

The boats (firstboat's own addition): a boat whose Claude prints "You've hit your Fable limit" is a window at 100%. The watcher keeps
that line in watch.json (its usedup event), and it stands in for a window quota-axi does not return, or for all of them when the read
fails. A window quota-axi does return is believed over a boat's old screen.

Edge-triggered with a de-dupe record (.usage-warner in firstboat's folder): a window that crosses a threshold warns once, stays quiet
while it remains at or above it, and re-arms the moment it next reads back below. A window missing from an otherwise good read is not a
below reading, so its entry is kept. The record is keyed on "<window-id>:<percent>", so tiered thresholds on one window each warn on
their own crossing. It also remembers the last reported line, so a standing read failure is reported once until it changes.

A crossing also posts one silent banner on macOS (osascript display notification), as firstmate does. On Windows and Linux there is
none: there the wake row and the board carry the warning.

Not ported: arm and disarm (firstmate writes a trusted check script that its watcher runs; here the config file is the switch), and the
v1 record, which firstboat never wrote. It stops or paces nothing: a crossing is a warning and no more.
Exit codes: 0 done, 2 bad usage. Python 3, standard library only.
"""

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_dispatch_lib as lib  # noqa: E402

RECORD_SCHEMA = "fb-usage-warner-v2"
PROVIDER = "claude"
MAX_LINE = 1000
USED_UP = re.compile(r"(?i)hit your (\w+) limit")
WINDOWS = {"session": "five_hour", "weekly": "seven_day"}      # the words of Claude's screen for the account's own windows


def config_path():
    return os.path.join(fb_common.home(), "config", "usage-warner")


def record_path():
    return os.path.join(fb_common.home(), ".usage-warner")


# ---------------------------------------------------------------- bin/fm-timeout-lib.sh: fm_run_timed

def fm_run_timed(seconds, argv):
    """(exit code, stdout, stderr) of a command; the code is 124 when it was ended at the bound, its children with it."""
    options = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {"start_new_session": True}
    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                             errors="replace", **options)
    try:
        out, err = child.communicate(timeout=seconds)
        return child.returncode, out, err
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            if os.name == "nt":      # the children hold the pipe: the whole tree goes
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(child.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            else:
                os.killpg(child.pid, signal.SIGKILL)
        with contextlib.suppress(OSError):
            child.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.communicate(timeout=2)
        return 124, "", ""


def check_timeout():
    text = os.environ.get("FB_CHECK_TIMEOUT", "30")
    return int(text) if re.fullmatch(r"0*[1-9][0-9]{0,8}", text) else 30


# ---------------------------------------------------------------- config

def config_thresholds():
    """[(window id, percent)], each valid directive once; [] is the opt-in gate every other action checks."""
    try:
        lines = fb_common.read_text(config_path()).splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    found = []
    for line in lines:
        line = line.strip()
        ident, colon, percent = line.rpartition(":")
        if not line or line.startswith("#") or not colon or not ident or not re.fullmatch(r"[0-9]{1,9}", percent):
            continue
        if 1 <= int(percent) <= 100 and (ident, int(percent)) not in found:
            found.append((ident, int(percent)))
    return found


def name_of(threshold):
    return "%s:%d" % threshold


# ---------------------------------------------------------------- the one read

class NotRead(Exception):
    """No usable window; the text says why."""


def usage_warner_read():
    """{window id: percent used} of the provider's default account."""
    program = shutil.which("quota-axi")
    if not program:
        raise NotRead("quota-axi is not installed")
    bound = check_timeout()
    seconds = min(bound - 3, 10)
    if seconds < 1:
        raise NotRead("quota-axi read not measured: FB_CHECK_TIMEOUT of %ds leaves no room for a read" % bound)
    try:
        code, out, _ = fm_run_timed(seconds, [program, "--provider", PROVIDER, "--json", "--full", "--no-credential-refresh"])
    except OSError:
        code, out = 1, ""
    if code == 124:
        raise NotRead("quota-axi read did not finish within the %ds budget" % seconds)
    if code != 0 or not out.strip():
        raise NotRead("quota-axi read failed")
    try:
        snapshot = json.loads(out)
    except ValueError:
        snapshot = None
    if not lib.fm_quota_json_valid(snapshot):
        raise NotRead("quota-axi returned an unexpected response shape")
    windows = (lib.quota_row(snapshot, PROVIDER, "") or {}).get("windows")
    found = {}
    for one in windows if isinstance(windows, list) else []:
        if isinstance(one, dict) and lib.number(one.get("percentUsed")) and isinstance(one.get("id"), str):
            found.setdefault(one["id"], one["percentUsed"])
    if not found:
        raise NotRead("quota-axi returned no usable %s windows" % PROVIDER)
    return found


def boats_used_up():
    """{window id: 100} for each limit that a boat's own Claude says is used up, from the watcher's memory (watch.json)."""
    try:
        boats = json.loads(fb_common.read_text(os.path.join(fb_common.home(), "watch.json")))["boats"].values()
        lines = [entry["reported"].get("usedup") for entry in boats]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    names = [USED_UP.search(line).group(1).lower() for line in lines if isinstance(line, str) and USED_UP.search(line)]
    return {WINDOWS.get(name, "model:" + name): 100 for name in names}


# ---------------------------------------------------------------- notification

def usage_warner_notify(summary):
    """One silent macOS banner. The summary is an argument, never part of the script's text, and there is no `sound name` clause:
    macOS takes any such clause, even an empty one, for a sounding banner."""
    if sys.platform != "darwin" or not shutil.which("osascript"):
        return False
    try:
        code, _, _ = fm_run_timed(10, [shutil.which("osascript"), "-e", "on run argv", "-e",
                                       'display notification (item 1 of argv) with title "Firstboat: Claude usage"', "-e", "end run", summary])
    except OSError:
        return False
    return code == 0


# ---------------------------------------------------------------- de-dupe record

def record_read():
    """(the last reported line, [the directives already warned about])."""
    reported, notified, inside = "", [], False
    try:
        lines = fb_common.read_text(record_path()).splitlines()
    except (OSError, UnicodeDecodeError):
        return "", []
    for line in lines:
        if line.startswith("reported="):
            reported = line[len("reported="):]
        elif line in ("notified-begin", "notified-end"):
            inside = line == "notified-begin"
        elif inside:
            notified.append(line)
    return reported, notified


def record_write(reported, notified):
    fb_common.write_text(record_path(), "\n".join([RECORD_SCHEMA, "reported=" + reported, "notified-begin"] + notified + ["notified-end"]) + "\n")


# ---------------------------------------------------------------- check

def action_check():
    """The lines to say, [] for nothing. Overlapping checks are serialized: one that finds the lock held is quiet, the holder is
    already doing this read."""
    thresholds = config_thresholds()
    if not thresholds:
        return []
    try:
        with fb_common.locked(record_path(), wait=0):
            return check_locked(thresholds)
    except fb_common.FirstboatError as error:
        if error.code != fb_common.LOCK_BUSY:
            raise
        return []


def check_locked(thresholds):
    said = []
    reported, already = record_read()
    windows, status_line = boats_used_up(), ""
    try:
        windows.update(usage_warner_read())
    except NotRead as error:
        status_line = ("usage-warner: %s" % error)[:MAX_LINE]
        if status_line != reported:
            said.append(status_line)
    notified, crossed = [], []
    for ident, percent in thresholds:
        name = name_of((ident, percent))
        used = windows.get(ident)
        if used is None:
            if name in already:
                notified.append(name)
        elif used >= percent:
            notified.append(name)
            if name not in already:
                crossed.append("%s at %s%% (>=%d%%)" % (ident, used, percent))
    if crossed:
        line = ("usage-warner: " + "; ".join(crossed))[:MAX_LINE]
        said.append(line)
        usage_warner_notify("; ".join(crossed))
        status_line = status_line or line
    record_write(status_line, notified)
    return said


# ---------------------------------------------------------------- the board

def board_lines():
    """What the board says: every threshold passed at the last check, and a read that fails. Reads the record only."""
    thresholds = config_thresholds()
    if not thresholds:
        return []
    reported, notified = record_read()
    over = {}
    for threshold in thresholds:
        if name_of(threshold) in notified:
            over[threshold[0]] = max(threshold[1], over.get(threshold[0], 0))
    lines = ["Claude usage: %s" % ", ".join("%s is at %d%% or more" % pair for pair in over.items())] if over else []
    if reported.startswith("usage-warner: quota-axi "):
        lines.append("Claude usage is not read: %s" % reported[len("usage-warner: "):])
    return lines


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    fb_common.utf8_output()
    if args in (["-h"], ["--help"]):
        sys.stdout.write(__doc__ or "")
        return 0
    if args not in ([], ["check"], ["board"]):
        sys.stderr.write("fb-usage-warner: unknown action: %s\nusage: fb_usage_warner.py [check|board|--help]\n" % " ".join(args))
        return 2
    for line in board_lines() if args == ["board"] else action_check():
        sys.stdout.write(fb_common.scrub(line) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
