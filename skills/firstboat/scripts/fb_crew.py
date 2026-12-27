#!/usr/bin/env python3
"""fb_crew.py - the crewmate on a boat: send it the work, start Claude, talk to it, bring the work back.

  python fb_crew.py dispatch --task S          start (or reuse) the task's boat, send, start Claude; safe to run again
  python fb_crew.py send --task S              the project's committed base branch and the brief, nothing else
  python fb_crew.py work --task S              start Claude in tmux and pass the folder-trust question
  python fb_crew.py restart --boat B [--note T]  start Claude again after a resume or a crash, in the same conversation
  python fb_crew.py tell --boat B --text T     put the text as a file into the crewmate's inbox, ~/firstboat/inbox/<task>/ on the boat, and ring:
                                               clear the input line, type one fixed line that names the inbox, see that it arrived.
                                               The file is the delivery; a doorbell that fails is rung again by fb_watch.py (fb_send.py)
  (the live view calls from_owner: what the owner types into a boat's pane goes the same way, and is kept for firstboat)
  python fb_crew.py question --task S          the question it wrote, plain text, logins hidden
  python fb_crew.py answer --task S --text T   answer the crewmate's question (resumes the boat when it is stopped)
  python fb_crew.py read --boat B              the last lines of its screen, plain text, logins hidden
  python fb_crew.py look --boat B              what is true on the boat now (fb_boat.probe)
  python fb_crew.py fetch --task S             bring the report and the commits back, checked, as branch fb/S
  python fb_crew.py base --task S              send the project's newest base to the boat and ask for the merge
  python fb_crew.py style --set short|normal   how a crewmate writes on its screen from its next new conversation on (short unless set)

Every command but read and question prints one JSON line. Exit codes are in fb_common.py: 3 refused by a rule, 5 the boat did
not answer or Claude did not start ("pane" shows its screen, "dialog": true when it waits at an unknown question).
Only the two start questions (KNOWN: trust this folder, accept bypass mode) and the dialogs of the table ACCEPTED (the watcher, accept)
are ever answered, and a key is pressed only while the mark stands on that option. Nothing that comes from a boat is run or checked out on the laptop.
Python 3, standard library only.
"""

import argparse
import base64
import contextlib
import hashlib
import os
import re
import shlex
import sys
import tempfile
import time
import unicodedata

import fb_boat
import fb_common
import fb_inbox_watch
import fb_send
import fb_task
import fc_lease_lib
from fb_common import BAD_INPUT, BAD_STATE, REFUSED, UNREACHABLE, FirstboatError, git

REMOTE = "/home/user/firstboat"
WORK = "/home/user/work"
PROJECT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
MODES = ("auto", "bypassPermissions")
# In auto mode Claude asks once before the first dynamic workflow, and "Yes, run it" writes this key into its user settings. Given at every
# start, the question does not come. The key is in no documentation: found in Claude Code 2.1.358 and tried there on 2026-12-27.
SETTINGS = '{"skipWorkflowUsageWarning":true}'
START_WAIT = 90.0    # seconds until Claude must show its screen
POLL = 0.7
CLEAR_TRIES = 8
KEY_TRIES = 5        # looks until the input box holds still between a look and the key press
SEEN_TRIES = 8       # looks for the message after Enter, each about a second
BRIEF_PROMPT = "Read and follow %s/brief.md. It is your whole task. Start now." % REMOTE
BRIEF_END = "new sections there are part of the work. Write the report only when they are done."
RESTART_PROMPT = ("The boat was restarted. Read %s/brief.md again, look at git status and git log, and continue." % REMOTE)
ANSWERED = "The answer to your question (it is also in ~/firstboat/answer.md). Read it and continue.\n\n"
STYLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "crew_style.md")
STYLES = ("short", "normal")
# Claude's tmux window. Claude Code 2.1.351 opens its diff panel by itself from 144 columns on (at 200 it stood at column 110 and the
# live view read it into the text); /diff opens it from 110. 140 stays below both and keeps long rows whole. "manual": a person who
# attaches with a wide terminal does not widen it again. Measured 2026-12-17.
SIZE = (140, 50)
quote = shlex.quote


# ---------------------------------------------------------------- shared steps

def cut(text, size=600):
    """The end of a text from a boat or from git. Logins are hidden before the cut: half a login is not recognised."""
    return fb_common.scrub(fb_common.plain(text)).strip()[-size:]


def run(client, boat, script, what, timeout=60):
    """One shell script on the boat; its output. A failure there is an error here."""
    code, out, err = client.exec(boat["id"], script, timeout=timeout)
    if code != 0:
        raise FirstboatError(UNREACHABLE, "%s failed on %s (exit %s): %s"
                             % (what, boat["name"], code, cut(err or out)))
    return out


def running(boat):
    """The boat when a command can reach it; else the refusal says what to do."""
    if boat["state"] != "running" or not boat.get("id"):
        hint = {"stopped": "run fb_boat.py resume --boat %s first" % boat["name"],
                "starting": "its start is under way, or was cut off: then fb_boat.py sync settles it, but not before 10 minutes after the start"
                }.get(boat["state"], "run fb_boat.py sync first")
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
        with contextlib.suppress(OSError):    # a virus scanner can hold it; finished work stays finished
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


def message_line(text):
    """One line for Claude that is a message and not a command."""
    line = one_line(text)
    if line[0] in "/!#":
        raise FirstboatError(BAD_INPUT, "a message that starts with %s would be a command of Claude Code, not a message" % line[0])
    return line


# ---------------------------------------------------------------- Claude's screen

RULE = "\u2500" * 20    # a line that starts with it, at column 0, is one of Claude's own long rules
# A draft with more rows than the box may show (measured on 2.1.355: 5 rows in a window of 46x20, 3 in one of 40x12): the rows that do
# not fit are left out, the "❯" of the first row too, and the rule on that side reads "─── ↑ 6 more ─────" or "─── ↓ 6 more ─────".
EDGE = re.compile("%s|\u2500{3} ([↑↓]) [0-9]+ more \u2500" % RULE)
DIM = re.compile(r"\x1b\[(?:[0-9;]*;)?2m.*?(?=\x1b\[(?:0|22)?m|\n|\Z)")
# Claude's own cursor stands on the first letter of a grey hint: that letter is shown inverted, not dim
HINT_CURSOR = re.compile(r"\x1b\[(?:[0-9;]*;)?7m(?:\x1b\[[0-9;]*m)*[^\x1b\n](?=(?:\x1b\[[0-9;]*m)*?\x1b\[(?:[0-9;]*;)?2m)")
FOOTER, MARKED = fb_common.DIALOG, fb_common.DIALOG_MARK    # a question's own footer, its marked line: as fb_common.claude_now reads them
OPTION = re.compile(r"^[\s│]*(❯)?\s*(?:\d+[.)]\s*)?((?:Yes|No)\b.*?)[\s│]*$")
# The only two questions that are answered: name -> (words on the screen, its yes line)
# (the older wording of the trust question says "Accessing workspace", the newer one "Trust this folder?")
KNOWN = {"trust": (("accessing workspace", "trust this folder?"), "Yes, I trust this folder"),
         "bypass": (("bypass permissions",), "Yes, I accept")}
# The dialogs of a Claude at work that the watcher answers by itself, on the owner's words "always auto accept" (2026-12-27). Every other
# one goes to the owner. One row for each: name -> says, the words its last paragraph starts with; option, the line the mark has to stand
# on; last, its last option; key, what is pressed.
ACCEPTED = {"workflow": {"says": "Dynamic workflows can use a lot of tokens", "option": "1. Yes, run it", "last": "No", "key": "Enter"}}
SAYS_ROWS = 12       # rows between the first word of says and the option, at most (7 in a window of 46 columns)
FOOTER_ROWS = 3      # rows below the last option, at most
GONE_TRIES = 8       # looks, half a second apart, for the end of a dialog after its key
NUMBERED = re.compile(r"([0-9]+)[.)] +(.*)")
MORE_ROWS = re.compile(r"[↑↓] [0-9]+ more ")


def cut_at(rule):
    """"↑" or "↓" when this rule of the input box says that rows are left out there, else ""."""
    found = EDGE.match(fb_common.plain(rule))
    return found.group(1) or "" if found else ""


def split_box(styled):
    """(the lines above, in, and below Claude's input box), or None when the screen does not end with one. The box
    stands between the last two rules and starts with the mark at column 0, unless its first rows are cut off (EDGE); a
    dialog has no such box."""
    lines = [line for line in styled.splitlines() if fb_common.plain(line).strip()]
    rules = [index for index, line in enumerate(lines) if EDGE.match(fb_common.plain(line))]
    if len(rules) < 2 or (cut_at(lines[rules[-2]]) != "↑" and fb_common.plain(lines[rules[-2] + 1])[:1] not in ("❯", ">")):
        return None
    return lines[:rules[-2]], lines[rules[-2] + 1:rules[-1]], lines[rules[-1] + 1:]


def screen(pane):
    """("trust"|"bypass", True when the mark is on Yes) | ("other", False) | ("ready", False) | ("", False)"""
    parts = split_box(pane)
    lines = [line.rstrip() for line in fb_common.plain(pane).splitlines() if line.strip()]
    # what stands in the box is only typed text; a dialog can stand below it
    looked_at = [fb_common.plain(line) for line in parts[2]] if parts else lines[-15:]
    if not any(FOOTER.search(line) or MARKED.match(line) for line in looked_at):
        return ("ready" if parts else ""), False
    shown = "\n".join(lines[-30:]).lower()
    options = [match.groups() for match in map(OPTION.match, lines[-15:]) if match]
    for name, (words, yes) in KNOWN.items():
        if any(word in shown for word in words) and yes in [text for _, text in options]:
            return name, [text for mark, text in options if mark] == [yes]
    return "other", False


def bare(row):
    """A row of a dialog without its border and the mark."""
    return re.sub(r"^❯\s*", "", row.strip(" │\t\xa0"))


def options_end(rows, at, row):
    """The index after the last option when the options of this row of ACCEPTED start at `at` and nothing but a footer follows, else 0."""
    numbers = [(index, NUMBERED.fullmatch(bare(rows[index]))) for index in range(at, len(rows))]
    numbers = [(index, found.group(1), found.group(2)) for index, found in numbers if found]
    if [int(number) for _, number, _ in numbers] != list(range(1, len(numbers) + 1)) or len(numbers) < 2 or numbers[-1][2] != row["last"]:
        return 0
    end = numbers[-1][0] + 1
    return end if len(rows) - end <= FOOTER_ROWS and any(FOOTER.search(line) for line in rows[end:]) else 0


def open_dialog(pane):
    """The dialog that a screen shows, or None: {"name": its row in ACCEPTED or "other", "ready": the mark stands on the option to take,
    "text": its words, to tell one dialog from the next}. A text that only quotes such a dialog has other rows after its options."""
    lines = [line.rstrip() for line in fb_common.plain(pane).splitlines() if line.strip()]
    if fb_common.claude_now(lines) != fb_common.ASKS:
        return None
    rules = [index for index, line in enumerate(lines) if fb_common.SCREEN_RULE.match(line)]
    rows = lines[rules[-1] + 1:] if rules else lines
    marked = [index for index, line in enumerate(rows) if line.strip(" │\t").startswith("❯")]
    for name, row in ACCEPTED.items():
        at = max([index for index, line in enumerate(rows) if bare(line) == row["option"]], default=None)
        end = options_end(rows, at, row) if at is not None else 0
        above = [squeezed("".join(rows[index:at])) for index in range(max(0, at - SAYS_ROWS), at)] if end else []
        if any(words.startswith(squeezed(row["says"])) for words in above):
            return {"name": name, "ready": bool(marked) and marked[-1] == at, "text": words_of(rows[:end])}
    return {"name": "other", "ready": False, "text": words_of([line for line in rows if not FOOTER.search(line)])}


def words_of(rows):
    return squeezed("".join(bare(line) for line in rows if not MORE_ROWS.match(line.strip())))


def same_dialog(one, other):
    """The words of two looks are of the same dialog. A low window cuts rows off its top, so one may be the end of the other."""
    return bool(one and other) and (one.endswith(other) or other.endswith(one))


# The screen, and a mark of its rows from the dialog's own words on. With a mark given, the key is pressed only while they are still the same.
DIALOG_SHOT = r"""sleep @PAUSE@; screen=$(tmux capture-pane -p -t @PANE@) || exit 1; pressed=no
mark=$(printf '%s\n' "$screen" | awk -v says=@SAYS@ '{ row[NR] = $0; if (index($0, says)) at = NR }
END { for (i = at ? at : 1; i <= NR; i++) print row[i] }' | cksum | tr ' ' -)
if [ -n @MARK@ ] && [ "$mark" = @MARK@ ]; then tmux send-keys -t @PANE@ @KEY@ && pressed=yes; fi
printf '%s %s\n%s\n' "$pressed" "$mark" "$screen"
"""


def dialog_shot(client, boat, name, mark="", pause=0.0):
    """(pressed, mark, the screen). The look and the key are one script on the boat, so what changes between two calls gets no key."""
    row, script = ACCEPTED[name], DIALOG_SHOT
    for key, value in (("@PAUSE@", str(pause)), ("@PANE@", quote("=%s:" % boat["name"])), ("@SAYS@", quote(" ".join(row["says"].split()[:2]))),
                       ("@MARK@", quote(mark)), ("@KEY@", row["key"])):
        script = script.replace(key, value)
    first, _, pane = run(client, boat, script, "answering a dialog").partition("\n")
    pressed, _, mark = first.partition(" ")
    return pressed == "yes", mark, pane


def accept(client, boat, note):
    """Answer the dialog of ACCEPTED that stands on the boat's screen with its key, once, and look whether it is gone. note(words) is called
    before the key, so that the caller can keep them and never answers the same dialog twice; note("") takes that back when no key was
    pressed. Returns {"name", "pressed", "gone", "pane"}. An error after note() leaves open whether the key arrived."""
    for name in ACCEPTED:
        _, mark, pane = dialog_shot(client, boat, name)
        for _ in range(KEY_TRIES):
            dialog = open_dialog(pane)
            if not dialog or dialog["name"] != name or not dialog["ready"]:
                break
            note(dialog["text"])
            pressed, mark, pane = dialog_shot(client, boat, name, mark)
            if not pressed:
                note("")
                continue
            for _ in range(GONE_TRIES):
                pane = dialog_shot(client, boat, name, pause=0.5)[2]
                now = open_dialog(pane)
                if not now or not same_dialog(now["text"], dialog["text"]):
                    return {"name": name, "pressed": True, "gone": True, "pane": pane}
            return {"name": name, "pressed": True, "gone": False, "pane": pane}
    return {"name": "", "pressed": False, "gone": False, "pane": pane}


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
    return fb_common.scrub("\n".join(line.rstrip() for line in fb_common.plain(pane).splitlines()).strip())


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


# Read by ~/.bashrc on a crew boat. Only a new shell a person types in is taken to Claude: not a script or a command (no
# prompt, or bash -c), not one without a terminal, not one inside tmux, and none that Claude or such a shell started.
# No exec: after Ctrl-B D, or when tmux cannot attach, the person has a normal shell, and shells started there stay normal.
LOOK_IN = r"""case $- in *i*)
  if [ -z "${BASH_EXECUTION_STRING+x}${TMUX:-}${CLAUDECODE:-}${FIRSTBOAT_SEEN:-}" ] && [ -t 0 ] && [ -t 1 ]; then
    export FIRSTBOAT_SEEN=1
    if tmux has-session -t @NAME@ 2>/dev/null; then
      tmux attach-session -t @NAME@
      echo "This is a normal shell on the boat. Back to Claude: tmux attach -t @NAME@"
    else echo "Claude does not run on this boat now."; fi
  fi;; esac
"""


def look_in_script(name):
    """Shell lines that make a new terminal on the boat show its Claude. Their failure never stops the start of Claude."""
    line = '[ ! -f "$HOME/firstboat/shell.sh" ] || . "$HOME/firstboat/shell.sh"'
    return ("{{ printf %s {text} > {remote}/shell.sh; grep -qxF {line} ~/.bashrc 2>/dev/null || printf '\\n%s\\n' {line} >> ~/.bashrc; }} "
            "2>/dev/null || true; ").format(text=quote(LOOK_IN.replace("@NAME@", quote("=" + name))), remote=REMOTE, line=quote(line))


# ---------------------------------------------------------------- the boat's desktop: what the livestream shows

# ~/firstboat/desktop.sh on the boat: one terminal, maximised and in front, that shows a tmux session and only looks (read only, and
# ignore-size with a fixed window size, so its window never changes the session's width; through a session desktop-<S> of the same
# group, without a status row and with a blank fill; ghostty's font is as large as the session's size lets it fill the screen). Opened again when it was closed, never
# two (a lock, and a window of that title counts as open); it ends with the session. Arguments: session, terminal program, title.
DESKTOP_LOOP = r"""#!/bin/bash
S=$1; T=$2; NAME=$3; G="desktop-$1"
exec 9>>"$HOME/firstboat/desktop.lock"
flock -n 9 || exit 0
export XAUTHORITY="${XAUTHORITY:-$HOME/.Xauthority}"
STILL=${FIRSTBOAT_DESKTOP_STILL:-5}; EVERY=${FIRSTBOAT_DESKTOP_EVERY:-15}   # seconds; the tests make them short
CAP="$HOME/firstboat/desktop.cap"   # columns x font and rows x font that ghostty showed last; at first those of a 1920x1080 desktop
titles() { wmctrl -l 2>/dev/null | sed 's/^[^ ]* *[^ ]* *[^ ]* //'; }
open() { command -v wmctrl >/dev/null 2>&1 && titles | grep -qxF "$NAME"; }
front() {
  command -v wmctrl >/dev/null 2>&1 || return 0
  for i in $(seq 1 40); do
    if open; then wmctrl -F -r "$NAME" -b add,maximized_vert,maximized_horz; wmctrl -F -a "$NAME"; return 0; fi
    sleep 0.25
  done
}
size() { tmux display-message -p -t "=$S:" '#{window_width} #{window_height}' 2>/dev/null; }
# the largest whole font size at which a window of $1 x $2 fits the screen, 8 to 30, and below $3 (a size that cut it off)
font_for() {
  read cw ch < "$CAP" 2>/dev/null
  case "$cw.$ch" in *[!0-9.]*|.*|*.) cw=2300; ch=500;; esac
  awk -v cw="$cw" -v ch="$ch" -v w="$1" -v h="$2" -v cut="$3" 'BEGIN { f = cw / w; if (ch / h < f) f = ch / h; f = int(f);
    if (f >= cut) f = cut - 1; if (f > 30) f = 30; if (f < 8) f = 8; print f }'
}
cut=99; cutsize=
while tmux has-session -t "=$S" 2>/dev/null; do
  if open; then sleep 3; continue; fi
  # its own session in the group of S: the same window, without the status row there; other viewers keep theirs. A blank fill
  # beside and below a window smaller than the terminal (the window's size is the live view's or launch's; this never sets it).
  id=$(tmux display-message -p -t "=$S:" '#{session_id}'); [ -n "$id" ] || { sleep 1; continue; }
  tmux set-option -w -t "=$S:" window-size manual \; set-option -w -t "=$S:" fill-character ' ' >/dev/null 2>&1
  # tmux 3.4 does not find a session of a group by its =name: it is named by its id
  ! tmux list-sessions -F '#{session_name}' 2>/dev/null | grep -qxF "$G" || tmux kill-session -t "$G" 2>/dev/null
  mine=$(tmux new-session -d -P -F '#{session_id}' -t "$id" -s "$G" 2>/dev/null) && tmux set-option -t "$mine" status off >/dev/null 2>&1 \
    || { sleep 8; continue; }
  look="tmux attach-session -r -f ignore-size -t $mine"
  opened=$(size); read w h <<< "$opened"
  [ "$opened" = "$cutsize" ] || cut=99
  font=
  case $T in
    ghostty) font=$(font_for "$w" "$h" "$cut")
             ghostty --gtk-single-instance=false --title="$NAME" --font-size="$font" --window-padding-x=0 --window-padding-y=0 \
               --confirm-close-surface=false --keybind=clear -e $look 9>&- & ;;
    gnome-terminal) gnome-terminal --wait --maximize --title="$NAME" -- $look 9>&- & ;;
    *) "$T" -maximized -T "$NAME" -e $look 9>&- & ;;
  esac
  pid=$!; began=$SECONDS
  front
  up=$SECONDS; seen=$opened; since=$SECONDS; measured=; again=
  # S ended (also a kill-session for the next task): its group must not keep the window, and with it the old Claude, alive.
  # With a font of its own: a session that is cut off gets a smaller one at once; a size that changed and then stood still
  # STILL seconds gets the right one, at most every EVERY seconds, so that dragging a window makes no flicker.
  while kill -0 $pid 2>/dev/null && tmux has-session -t "$id" 2>/dev/null; do
    sleep 0.5
    [ -n "$font" ] || continue
    now=$(size); [ -n "$now" ] || continue
    [ "$now" = "$seen" ] || { seen=$now; since=$SECONDS; }
    read w h <<< "$seen"
    read cols rows <<< "$(tmux list-clients -t "$mine" -F '#{client_width} #{client_height}' 2>/dev/null | head -n 1)"
    if [ -n "$rows" ] && [ $((SECONDS - up)) -ge 2 ]; then
      [ -n "$measured" ] || { echo "$((cols * font)) $((rows * font))" > "$CAP"; measured=1; }
      if [ "$seen" = "$opened" ] && [ "$font" -gt 8 ] && { [ "$cols" -lt "$w" ] || [ "$rows" -lt "$h" ]; }; then
        cut=$font; cutsize=$seen; again=1; break
      fi
    fi
    if [ $((SECONDS - since)) -ge "$STILL" ] && [ $((SECONDS - began)) -ge "$EVERY" ]; then
      [ "$seen" = "$cutsize" ] || cut=99
      [ "$(font_for "$w" "$h" "$cut")" = "$font" ] || { again=1; break; }
    fi
  done
  tmux kill-session -t "$mine" 2>/dev/null
  wait $pid
  if [ -n "$again" ]; then for i in $(seq 1 12); do open || break; sleep 0.25; done
  elif [ $((SECONDS - began)) -lt 3 ]; then sleep 8; else sleep 1; fi    # a terminal that cannot start is not tried in a hurry
done
"""

# Finds the display and a terminal program, writes desktop.sh and starts it apart from this call. Prints one line "fb-desktop: ...".
# FIRSTBOAT_X11_DIR and FIRSTBOAT_TERMINALS are for the tests (the fake boat sets the first): a real boat has neither.
DESKTOP_START = r"""S=@SESSION@; NAME=@TITLE@
X="${FIRSTBOAT_X11_DIR:-/tmp/.X11-unix}"
n=$(ls "$X" 2>/dev/null | sed -n 's/^X\([0-9][0-9]*\)$/\1/p' | sort -n | head -n 1)
if [ -z "$n" ]; then echo "fb-desktop: no desktop"; exit 0; fi
term=
for one in ${FIRSTBOAT_TERMINALS:-ghostty gnome-terminal xterm}; do
  if command -v "$one" >/dev/null 2>&1; then term=$one; break; fi
done
if [ -z "$term" ]; then echo "fb-desktop: no terminal program"; exit 0; fi
for need in flock setsid; do command -v $need >/dev/null 2>&1 || { echo "fb-desktop: error: no $need"; exit 0; }; done
mkdir -p "$HOME/firstboat" && printf '%s' @LOOP@ > "$HOME/firstboat/desktop.sh" || { echo "fb-desktop: error: desktop.sh cannot be written"; exit 0; }
DISPLAY=":$n" setsid nohup bash "$HOME/firstboat/desktop.sh" "$S" "$term" "$NAME" >/dev/null 2>&1 </dev/null &
echo "fb-desktop: $term on :$n"
"""
DESKTOP_WAIT = 20    # seconds for that call at most


def desktop_title(session):
    return "firstboat " + session


def show_on_desktop(client, boat, session=None):
    """Put the boat's tmux session (its Claude, or the night boat's page) on its desktop, read only. Never raises and never stops a
    start: returns the text for the result's field "desktop": "<terminal> on :<display>", "no desktop", "no terminal program" or
    "error: ..."."""
    session = session or boat["name"]
    script = (DESKTOP_START.replace("@SESSION@", quote(session)).replace("@TITLE@", quote(desktop_title(session)))
              .replace("@LOOP@", quote(DESKTOP_LOOP)))
    try:
        code, out, err = client.exec(boat["id"], script, timeout=DESKTOP_WAIT)
    except Exception as error:    # noqa: BLE001 - whatever goes wrong here, the boat starts as without a desktop
        return "error: " + cut(str(error), 200)
    said = [line[len("fb-desktop: "):].strip() for line in (out or "").splitlines() if line.startswith("fb-desktop: ")]
    if code != 0 or not said:
        return "error: " + (cut(err or out or "", 200) or "exit %s" % code)
    return said[-1]


def style_option(client, boat):
    """Put crew_style.md on the boat; the option that makes it part of Claude's system prompt. "" when the owner set normal."""
    if fb_common.load()["settings"].get("style", STYLES[0]) == "normal":
        return ""
    client.put(boat["id"], STYLE, REMOTE + "/crew_style.md")
    return "--append-system-prompt-file %s/crew_style.md " % REMOTE


def set_style(value):
    with fb_common.change() as state:
        state["settings"]["style"] = value
    return {"style": value}


# Projects' hooks start "python ..."; a boat has python3 only, so every hook fails with "python: not found" and the guards silently do not run.
# A link ~/.local/bin/python -> python3 fixes it where Claude's shell looks (a login shell has that folder on its PATH). Never fails.
PYTHON_STEP = r'''p=$(command -v python3) || { echo "fb-python: not provided: this boat has no python3"; exit 0; }
seen() { env -i HOME="$HOME" bash -lc 'sh -c "python -c \"import sys; print(sys.version_info[0])\""' 2>/dev/null; }
[ "$(seen)" = 3 ] || { mkdir -p "$HOME/.local/bin" && ln -sfn "$p" "$HOME/.local/bin/python"; }
if [ "$(seen)" = 3 ]; then echo "fb-python: python is python3 ($(python3 -V 2>&1))"
else echo "fb-python: not provided: a shell as Claude's hooks use it does not find python 3"; fi
exit 0'''


def python_step(client, boat):
    """Make `python` run python3 for Claude's hooks, at every start and restart. Never raises: returns the text for the result's field
    "python": "python is python3 (...)" or "not provided: ...". """
    try:
        code, out, err = client.exec(boat["id"], PYTHON_STEP, timeout=60)
    except Exception as error:    # noqa: BLE001 - the boat starts anyway, and says so
        return "not provided: " + cut(str(error), 200)
    said = [line[len("fb-python: "):].strip() for line in (out or "").splitlines() if line.startswith("fb-python: ")]
    return said[-1] if said else "not provided: " + (cut(err or out or "", 200) or "exit %s" % code)


def launch(client, boat, mode, prompt, resume, model="sonnet", effort=None):
    """Start tmux with Claude in the work folder; a dead session of that name is used again, a living one is left alone."""
    if mode not in MODES:
        raise FirstboatError(BAD_INPUT, "the setting mode is %r; it must be one of %s" % (mode, ", ".join(MODES)))
    if prompt.startswith("-") or " " not in prompt:
        prompt = " " + prompt    # never an option or a subcommand of claude
    if model not in fb_task.MODELS:
        raise FirstboatError(BAD_INPUT, "the model is %r; it must be one of %s" % (model, ", ".join(fb_task.MODELS)))
    if effort is not None and effort not in fb_task.EFFORTS:
        raise FirstboatError(BAD_INPUT, "the effort is %r; it must be one of %s" % (effort, ", ".join(fb_task.EFFORTS)))
    claude = "exec claude %s--permission-mode %s --name %s --model %s %s--settings %s %s%s" % (
        "--continue " if resume else "", quote(mode), quote(boat["name"]), quote(model), "--effort %s " % quote(effort) if effort else "",
        quote(SETTINGS), style_option(client, boat), quote(prompt))
    name, folder = quote("=" + boat["name"]), quote(sent_work(boat)["dir"])
    # A dead session is filled again, never killed: the server ends with its last session, and a new one can hit the ending server.
    script = ("test -d {folder} || {{ echo 'the work folder is gone' >&2; exit 1; }}; "
              "if tmux has-session -t {name} 2>/dev/null; then "
              "[ \"$(tmux display-message -p -t {pane} '#{{pane_dead}}')\" = 1 ] || exit 0; "
              "tmux set-option -w -t {pane} window-size manual \\; resize-window -t {pane} -x {width} -y {height}; "   # a session of an older start
              "tmux respawn-pane -k -t {pane} -c {folder} bash -lc {claude}; exit; fi; "
              "new() {{ tmux start-server \\; set-option -g remain-on-exit on \\; "
              "new-session -d -s {plain} -x {width} -y {height} -c {folder} bash -lc {claude} \\; set-option -w window-size manual; }}; "
              "new || {{ sleep 1; tmux has-session -t {name} 2>/dev/null || new; }}").format(
                  folder=folder, name=name, pane=quote("=%s:" % boat["name"]), plain=quote(boat["name"]), claude=quote(claude),
                  width=SIZE[0], height=SIZE[1])
    run(client, boat, look_in_script(boat["name"]) + script, "starting Claude")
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


def base_branch(repo, slug):
    """The branch the main checkout is on, when it can be sent and the work can come back as fb/<slug>."""
    head = git(repo, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    if not head.startswith("refs/heads/"):
        raise FirstboatError(REFUSED, "%s is on no branch (detached HEAD); check out its base branch first" % repo)
    if head == "refs/heads/fb/" + slug:
        raise FirstboatError(REFUSED, "%s has the task's own branch fb/%s checked out; check out its base branch first" % (repo, slug))
    if git(repo, "rev-parse", "--is-shallow-repository") == "true":
        raise FirstboatError(REFUSED, "%s is a shallow clone; run git fetch --unshallow there first" % repo)
    if git(repo, "rev-parse", "-q", "--verify", head, check=False).returncode != 0:
        raise FirstboatError(REFUSED, "%s has no commit on %s yet" % (repo, head))
    for ref in git(repo, "for-each-ref", "--format=%(refname)", "refs/heads/fb", "refs/heads/fb/" + slug).splitlines():
        if ref == "refs/heads/fb" or ref.startswith("refs/heads/fb/%s/" % slug):
            raise FirstboatError(REFUSED, "the project has a branch named %s, so git cannot make fb/%s beside it; rename that branch first"
                                 % (ref[len("refs/heads/"):], slug))
    return head[len("refs/heads/"):]


def bundle_base(repo, slug, path):
    """Write the main checkout's branch, and only that, into path. Returns (branch, commit)."""
    base = base_branch(repo, slug)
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


def laptop_identity(repo):
    """(name, email) of the owner's git in this project on the laptop; None when one of them is missing there (or holds a line break).
    Only these two values; nothing else of the laptop's git config goes to a boat."""
    values = [git(repo, "config", "--get", key, check=False).stdout.strip() for key in ("user.name", "user.email")]
    return tuple(values) if all(values) and not any(re.search(r"[\r\n\0]", one) for one in values) else None


NO_IDENTITY = ("git has no user.name and user.email in this project on the laptop, so the commits of the boat are signed with the boat's name "
               "and are not the owner's; set both with git config in the project and send again")


def set_identity(client, boat, folder, identity):
    """user.name and user.email in the work folder on the boat (that repository only). The values travel in a file, not in a command line,
    so quotes and umlauts need no quoting and the address is in no command, log or output."""
    with transit(boat["name"] + ".identity") as path:
        fb_common.write_text(path, "%s\n%s\n" % identity)
        client.put(boat["id"], path, REMOTE + "/identity")
    run(client, boat, "cd {folder} && git config user.name \"$(sed -n 1p {file})\" && git config user.email \"$(sed -n 2p {file})\"; "
        "code=$?; rm -f {file}; exit $code".format(folder=quote(folder), file=quote(REMOTE + "/identity")), "setting the name of the commits")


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
            with boat_row(boat) as (_, row):    # what is sent is known here, whatever the boat says later
                row["sending"] = {"base": base, "base_commit": commit, "branch": branch}
            client.put(boat["id"], path, REMOTE + "/project.bundle")
        head = run(client, boat, clone_script(boat, folder, base, commit, branch), "unpacking the project", 600).strip()
        if head != commit:
            raise FirstboatError(UNREACHABLE, "the work folder on %s is at %s, not at %s" % (boat["name"], cut(head, 60), commit))
        remove_quietly(client, boat, "project.bundle")
        result.update(project_sent=True, not_sent=len(left.splitlines()))
    else:
        result["project_sent"] = False
    identity = laptop_identity(repo)
    if identity:
        set_identity(client, boat, folder, identity)    # also on a folder that was sent before: the next send sets it
    else:
        result["warning"] = NO_IDENTITY
    client.put(boat["id"], brief, REMOTE + "/brief.md")
    result["brief_sent"] = True
    if there is not None and not boat.get("work"):
        # the send was done but its answer was lost: only what was noted here before it counts, never the boat's word
        sending = boat.get("sending") or {}
        base, commit = sending.get("base"), sending.get("base_commit")
        if there != (base, commit) or sending.get("branch") != branch:
            raise FirstboatError(REFUSED, "the work folder on %s is not what was sent there; it is left as it is" % boat["name"])
    if there is None or not boat.get("work"):
        with boat_row(boat) as (_, row):
            row["work"] = {"dir": folder, "base": base, "base_commit": commit, "branch": branch,
                           "fetched_head": None, "fetched_report": None, "fetched_at": None}
    return result


def is_ancestor(repo, old, new):
    return git(repo, "merge-base", "--is-ancestor", old, new, check=False).returncode == 0


# ---------------------------------------------------------------- Claude on the boat

def model_for(state, boat):
    """(model, effort) kept with the boat's task, at every start and restart of its Claude; effort None: Claude's own."""
    for task in state["tasks"]:
        if task["slug"] == boat.get("task"):
            return fb_task.model_of(task), task.get("effort")
    return fb_task.model_of({"kind": "ship"}), None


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
    python = python_step(client, boat)    # before Claude starts, so its first hook already finds python
    confirmed = wait_for_claude(client, boat) if alive else launch(client, boat, mode, BRIEF_PROMPT, False, *model_for(state, boat))
    if not boat.get("claude"):
        save_claude(boat, mode, False)
    return {"boat": boat["name"], "task": slug, "started": not alive, "confirmed": confirmed, "python": python,
            "desktop": show_on_desktop(client, boat)}


def restart(name, note="", client=None):
    state = fb_common.load()
    boat = running(fb_common.find_boat(state, name))
    sent_work(boat)
    text = fb_common.own_words("--note", note) if note else ""
    if note:
        message_line(text)
    client = client or fb_boat.Client()
    if pane_of(client, boat)[0] == "alive":
        return {"boat": name, "restarted": False, "why": "Claude still runs there; use tell", "desktop": show_on_desktop(client, boat)}
    inbox = fb_send.BoatInbox(client, boat, boat["task"])
    record = inbox.write(text) if note else None    # the new Claude starts with the doorbell as its prompt
    note = inbox.doorbell() if note else ""
    mode = state["settings"]["mode"]
    continued = True
    python = python_step(client, boat)
    try:
        confirmed = launch(client, boat, mode, note or RESTART_PROMPT, True, *model_for(state, boat))
    except FirstboatError as error:
        if not error.extra.get("ended"):
            raise
        continued = False    # no conversation to continue: a fresh one
        confirmed = launch(client, boat, mode, (BRIEF_PROMPT + " " + note).strip(), False, *model_for(state, boat))
    restarts = save_claude(boat, mode, True)
    return dict({"boat": name, "restarted": True, "continued": continued, "confirmed": confirmed, "restarts": restarts,
                 "python": python, "desktop": show_on_desktop(client, boat)}, **{"record": record} if record else {})


def input_box(styled):
    """What stands typed in Claude's input line, from a screen read with its colours (capture-pane -e); None when no
    input line is there. The grey suggestion of an empty line is dim on the screen and is not typed text. A "…" stands for
    the rows that the box leaves out, so a draft of which only empty rows are seen is not taken for an empty line."""
    parts = split_box(styled)
    if parts is None:
        return None
    inside = parts[1]
    rules = [line for line in styled.splitlines() if EDGE.match(fb_common.plain(line))][-2:]
    text = fb_common.plain(DIM.sub("", HINT_CURSOR.sub("", "\n".join(inside)))).replace("\xa0", " ")
    top, bottom = cut_at(rules[0]) == "↑", cut_at(rules[1]) == "↓"
    return (("… " + text.strip() if top else text[1:].strip()) + (" …" if bottom else "")).strip()


def squeezed(text):
    """Without spaces and line breaks: the screen wraps a long line where it wants."""
    return re.sub(r"\s+", "", text)


def holds(styled, text):
    """Exactly this text stands in the input box. Of one too tall for the box (its top rows are left out) the rows that are seen decide."""
    there, text = squeezed(input_box(styled) or ""), squeezed(text)
    return there == text or there[:1] == "…" and len(there) > 20 and text.endswith(there[1:])


# The screen with its colours, and a mark of what decides about a key: the input box, and whether a question stands below it.
SHOT = r"""shot() { screen=$(tmux capture-pane -e -p -t @PANE@) || exit 1; mark=$(printf '%s\n' "$screen" | awk '
{ bare = $0; gsub(/\033\[[0-9;:]*m/, "", bare); row[NR] = $0; text[NR] = tolower(bare) }
index(bare, "@RULE@") == 1 || bare ~ /^─── (↑|↓) [0-9]+ more ─/ { top = low; low = NR }
END { for (i = top; i <= (top ? low : NR); i++) print row[i]
      for (i = low + 1; i <= NR; i++) if (text[i] ~ /enter to (confirm|select)|space to select|esc to (cancel|exit|reject)|❯/) print "question" }' | cksum | tr ' ' -); }
shot; pressed=no
"""


def look_at(client, boat, pause=0.0, keys="", mark=""):
    """(pressed, mark, the screen with its colours). With keys: press them only if the mark is still the one given. The
    look and the press are one script on the boat, so a question that opens between two calls gets no key."""
    target = quote("=%s:" % boat["name"])
    script = SHOT.replace("@PANE@", target).replace("@RULE@", RULE)
    if keys:
        script = script + "if [ \"$mark\" = %s ]; then %s && pressed=yes; sleep %s; shot; fi\n" % (
            quote(mark), " && ".join("tmux send-keys -t %s %s" % (target, key) for key in keys), pause)
    elif pause:
        script = "sleep %s\n" % pause + script
    out = run(client, boat, script + "printf '%s %s\\n%s\\n' \"$pressed\" \"$mark\" \"$screen\"", "reading the input line")
    first, _, styled = out.partition("\n")
    pressed, _, mark = first.partition(" ")
    return pressed == "yes", mark, styled


def press_on(client, boat, look, text, keys, pause):
    """Press keys while exactly text stands in the input box and no question is open. Returns the last look."""
    for _ in range(KEY_TRIES):
        _, mark, styled = look
        if screen(styled)[0] != "ready" or not holds(styled, text):
            break
        look = look_at(client, boat, pause, keys, mark)
        if look[0]:
            return look
    return (False,) + look[1:]


def refuse_question(boat, styled):
    if screen(styled)[0] in ("other",) + tuple(KNOWN):
        raise FirstboatError(REFUSED, "%s shows a question; a key would answer it, so the message was not sent" % boat["name"],
                             told=False, dialog=True, pane=shown(styled))


def clear_input(client, boat):
    """Empty Claude's input line and see that it is empty: a text left there would be glued to the message.
    Returns what stood there (of a draft too tall for the box: the rows that were seen), and the last look."""
    look = look_at(client, boat)
    removed = input_box(look[2])
    for _ in range(CLEAR_TRIES):
        refuse_question(boat, look[2])
        typed = input_box(look[2])
        if typed == "":
            return removed, look
        look = (press_on(client, boat, look, typed, ["C-e", "-N 40 C-u", "-N 40 C-k"], 0.4) if typed
                else look_at(client, boat, 0.4))
    raise FirstboatError(UNREACHABLE, "the input line on %s could not be cleared; nothing was typed or sent" % boat["name"],
                         told=False, pane=shown(look[2]))


def said(styled, text):
    """For every place above the input box where this message starts, after Claude's mark: all that stands above it.
    Claude shows a message without the marks of its Markdown, so ` and * are left out on both sides."""
    def bare(words):
        return re.sub(r"[`*]", "", squeezed(words))
    text = re.sub(r"[\s\xa0]*\u2502\s*$", "", text)    # a message that itself ends with the border character is compared as the screen shows it
    # Claude's window has a border at the right edge (U+2502, blanks before it): at a line's end it is not part of the message
    lines = [re.sub(r"[\s\xa0]*\u2502\s*$", "", fb_common.plain(line)) for line in (split_box(styled) or ((), (), ()))[0]]
    return [squeezed("".join(lines[:index])) for index, line in enumerate(lines)
            if line.lstrip()[:1] == "❯" and bare("".join(lines[index:])).startswith("❯" + bare(text))]


def arrived(before, styled, text):
    """The input line is empty again and the message stands above it, at a place where it did not stand before Enter.
    An older equal message keeps what stands above it; scrolling only takes lines off the top of that."""
    old = said(before, text)
    return input_box(styled) == "" and any(not any(one.endswith(above) for one in old) for above in said(styled, text))


def refuse_open_question(client, boat):
    """Only answer puts question.md aside: a question settled in any other way would stay open for the watcher."""
    if run(client, boat, "[ ! -f %s/question.md ] || echo open" % REMOTE, "looking for a question").strip():
        raise FirstboatError(REFUSED, "%s has an open question, so nothing was sent; read it with fb_crew.py question --task %s and settle it with "
                             "fb_crew.py answer --task %s --text \"...\"" % (boat["name"], boat["task"], boat["task"]), told=False,
                             question=True)


TELL_WAIT = 90.0    # seconds a tell waits for another one to the same boat to end


def tell(name, text, client=None):
    """Record the message in the crewmate's inbox on the boat, then ring the doorbell. What is refused is refused before the record;
    once it is there the message is sent, and no doorbell changes that: the watcher rings again.
    One text at a time per boat, from firstboat and from the live view alike (fb_common.boat_lock)."""
    text = fb_common.own_words("--text", text)
    message_line(text)
    with fb_common.boat_lock(name, TELL_WAIT):
        boat = running(fb_common.find_boat(fb_common.load(), name))
        client = client or fb_boat.Client()
        refuse_open_question(client, boat)
        session, pane = pane_of(client, boat)
        if session != "alive":
            raise FirstboatError(REFUSED, "Claude does not run on %s; run fb_crew.py restart --boat %s" % (name, name), session=session)
        refuse_question(boat, pane)
        inbox = fb_send.BoatInbox(client, boat, boat["task"])
        record = inbox.write(text)
        return ring(client, boat, record, inbox.doorbell())


def ring(client, boat, record, line):
    """The first doorbell of a message that is recorded already: what became of it, never an error."""
    result = {"boat": boat["name"], "told": True, "record": record}
    try:
        return dict(result, doorbell="rung", **typed(client, boat, line))
    except FirstboatError as error:
        skipped = bool(error.extra.get("dialog"))
        why = cut(str(error), 300)
        fb_inbox_watch.hold(fb_common.home(), boat["task"], record, why)
        return dict(result, doorbell="skipped" if skipped else "failed", pane=error.extra.get("pane"),
                    note=fb_send.ring_note(fb_send.SKIPPED if skipped else fb_send.FAILED, boat["name"], record, why))


def ring_again(client, boat, line):
    """The watcher's doorbell: (a code of fb_send, why). A draft in the input line is a person's, so it is left alone and the ring is
    skipped; our own line that was never sent is sent now."""
    try:
        with fb_common.boat_lock(boat["name"], 0, "the doorbell"):
            session, pane = pane_of(client, boat)
            if session != "alive":
                return fb_send.ENDED, "Claude has ended"
            refuse_question(boat, pane)
            styled = look_at(client, boat)[2]
            if input_box(styled) != "" and not holds(styled, line):
                return fb_send.SKIPPED, "the input line holds other text"
            typed(client, boat, line)
            return fb_send.RUNG, ""
    except FirstboatError as error:
        skipped = error.extra.get("dialog") or error.code == fb_common.LOCK_BUSY
        return fb_send.SKIPPED if skipped else fb_send.FAILED, cut(str(error), 300)


def typed(client, boat, line):
    """Clear the input line, type, look that exactly this line stands there, press Enter, look that it arrived."""
    name = boat["name"]
    removed, look = clear_input(client, boat)
    # tmux takes a ; at the very end of a word as its own separator, also with -l
    keys = line[:-1] + "\\;" if line.endswith(";") else line
    look = press_on(client, boat, look, "", ["-l -- " + quote(keys)], 0.4)
    refuse_question(boat, look[2])
    if look[0] and not holds(look[2], line):
        look = look_at(client, boat, 1)
        refuse_question(boat, look[2])
    if not holds(look[2], line):
        with contextlib.suppress(FirstboatError):
            clear_input(client, boat)
        raise FirstboatError(UNREACHABLE, "the text does not stand in the input line on %s as it was typed; it was not sent" % name,
                             told=False, pane=shown(look[2]))
    before = look[2]
    try:
        look = press_on(client, boat, look, line, ["Enter"], 0.5)
        if not look[0]:
            refuse_question(boat, look[2])
            raise FirstboatError(UNREACHABLE, "the input line changed before Enter; nothing was sent", told=False)
        result = {"removed": fb_common.scrub(removed or "") or None}
        for _ in range(SEEN_TRIES):
            if arrived(before, look[2], line):
                return result
            # Enter was pressed on the box with exactly this text: a question or the end in its place means it was taken
            session, pane = pane_of(client, boat)
            # (not when the text still stands in the box, with a question below it)
            if session != "alive" or (screen(pane)[0] == "other" and squeezed(line) not in squeezed(input_box(pane) or "")):
                return dict(result, now="a question is on the screen" if session == "alive" else "Claude ended", pane=shown(pane))
            look = look_at(client, boat, 0.7)
    except FirstboatError as error:
        if error.extra.get("told") is False:
            raise
        raise FirstboatError(error.code, "it is not known whether the doorbell arrived on %s: %s" % (name, error))
    raise FirstboatError(UNREACHABLE, "the doorbell was not seen on the screen of %s after Enter" % name,
                         told=False, pane=shown(look[2]))


# ---------------------------------------------------------------- the owner writes to a boat from the live view

def owner_refusal(name, text, state):
    """Why a text the owner typed in the live view must not go to the boat, as a plain sentence; "" when it may go."""
    if not text.strip():
        return "nothing was typed"
    if any(unicodedata.category(char) == "Cc" and char != "\n" for char in text):
        return "the text holds a control character (a Ctrl key or Esc); only text goes to a boat, so nothing was sent"
    first = text.lstrip()[:1]
    if first in "/!#":
        return ("a text that starts with %s would be %s, not a message to Claude, so nothing was sent; begin it with a word"
                % (first, {"/": "a command of Claude Code", "!": "a command of the shell", "#": "a note for Claude's memory"}[first]))
    if fb_common.night_row(state):
        return "the night boat is on duty: nothing goes to a boat from the view until the work is taken back (/ahoy)"
    boat = next((boat for boat in reversed(state["boats"]) if boat["name"] == name and boat["state"] not in ("deleted", "gone")), None)
    if boat is None:
        return "%s is switched off, so nothing was sent" % name
    if boat.get("kind") != "crew":
        return "%s is no boat of the crew" % name
    if boat["state"] != "running" or not boat.get("id"):
        return "%s is %s, so nothing was sent; firstboat can wake it" % (name, "switched off" if boat["state"] in ("stopped", "deleted") else boat["state"])
    return ""


def from_owner(name, text, client=None):
    """What the owner typed into a boat's pane of the live view: sent with tell, and then kept for firstboat (the state,
    the board, the watcher's event told, and the task's brief under fb_task.TOLD_HEADING). A refusal or a failure is a
    FirstboatError with a plain sentence; told=False means it did not arrive."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    why = owner_refusal(name, text, fb_common.load())
    if why:
        raise FirstboatError(BAD_INPUT if "nothing was typed" in why or "starts with" in why or "control" in why else REFUSED, why, told=False)
    try:
        result = tell(name, text, client=client)
    except FirstboatError as error:
        extra = error.extra
        if extra.get("dialog"):
            message = ("Claude on %s shows a question on its screen; Enter would answer it, so nothing was sent. To answer it: "
                       "firstboat opens the boat's desktop, you open a new terminal there and press the key in it (the terminal that is "
                       "there already only looks)" % name)
        elif extra.get("question"):
            message = "%s has asked firstboat a question; firstboat answers it first, so nothing was sent" % name
        elif "session" in extra:
            message = "Claude does not run on %s now, so nothing was sent; firstboat can start it again" % name
        else:   # the words for firstboat's command line, said for the pane
            raise FirstboatError(error.code, str(error).replace("look with read before you tell it again", "look at the pane before you send it again"),
                                 **extra)
        raise FirstboatError(error.code, message, told=False)
    with fb_common.change() as state:
        boat = fb_common.find_boat(state, name)
        row = fb_task.told_by_owner(state, name, boat.get("task"), text)
    return dict(result, id=row["id"], task=row["task"])


def tell_or_restart(client, boat, text):
    if pane_of(client, boat)[0] == "alive":
        return tell(boat["name"], text, client=client)
    done = restart(boat["name"], text, client=client)
    if done["restarted"]:
        return done
    return tell(boat["name"], text, client=client)    # Claude runs after all: the restart gave it nothing


def rang(told):
    """What a caller hands on about the message: its record, and a doorbell that was not rung."""
    return {key: told[key] for key in ("record", "doorbell", "note") if told.get(key)}


def back_to_working(slug, note):
    with fb_common.change() as state:
        fb_task.set_state(state, slug, "working", note)


def answer(slug, text, client=None):
    """The question stays (or comes back) until the crewmate was told, so a failure in the middle can be repeated."""
    text = fb_common.own_words("--text", text)
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    boat = boat_of(state, slug)
    sent_work(boat)
    if task["state"] != "working" and "working" not in fb_task.NEXT[task["state"]]:
        raise FirstboatError(REFUSED, "%s is %s; there is nothing to answer" % (slug, task["state"]))
    client = client or fb_boat.Client()
    boat = reachable(client, slug)
    there, begun = question_digest(client, boat), boat.get("answering")
    if there and begun and there != begun:
        raise FirstboatError(REFUSED, "%s has asked another question since this answer was begun, so the first answer may have arrived; nothing was "
                             "sent. Read the new one with fb_crew.py question --task %s, then answer that" % (boat["name"], slug), told=False)
    with boat_row(boat) as (_, row):    # kept until the crewmate was told: the reply to that can be lost
        row["answering"] = there or begun
    with transit(slug + ".answer") as path:
        fb_common.write_text(path, text.rstrip() + "\n")
        client.put(boat["id"], path, REMOTE + "/answer.md")
    asked = move_question(client, boat)
    if asked and task["state"] in ("sent", "working"):
        with fb_common.change() as state:
            fb_task.set_state(state, slug, "question")
    try:
        told = tell_or_restart(client, boat, ANSWERED + text)
    except FirstboatError:
        if asked:
            with contextlib.suppress(FirstboatError):
                run(client, boat, "cd %s && { [ -e question.md ] || mv %s question.md; }" % (REMOTE, quote(asked)), "putting the question back")
        raise
    with boat_row(boat) as (state, row):
        row["answering"] = None
        fb_task.set_state(state, slug, "working", "answered")
    return {"task": slug, "boat": boat["name"], "question": asked or None, "restarted": bool(told.get("restarted")), **rang(told)}


def question(slug, client=None):
    """The crewmate's open question as text, scrubbed."""
    boat = running(boat_of(fb_common.load(), slug))
    client = client or fb_boat.Client()
    with transit(slug + ".question") as path:
        client.get(boat["id"], REMOTE + "/question.md", path)
        with open(path, "rb") as handle:
            raw = handle.read()
    if boat.get("answering") not in (None, hashlib.sha256(raw).hexdigest()):
        with boat_row(boat) as (_, row):
            row["answering"] = None    # the new question was read, so the next answer is meant for it
    return shown(raw.decode("utf-8", "replace"))


def question_digest(client, boat):
    """sha256 of question.md, "" when there is none."""
    return run(client, boat, "if [ -f {0} ]; then sha256sum < {0} | cut -d' ' -f1; fi".format(REMOTE + "/question.md"), "looking for the question").strip()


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
    seen = fb_boat.probe(client or fb_boat.Client(), running(fb_common.find_boat(fb_common.load(), name)))
    return dict(seen, pane=shown(seen["pane"]))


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
    last = (run(client, boat, script, "packing the work", 600).strip().splitlines() or [""])[-1]
    said = re.fullmatch(r"dirty ([0-9]{1,9})|(noreport)|packed (%s) ([0-9]{1,9})" % SHA.pattern, last)
    if not said:
        raise FirstboatError(UNREACHABLE, "the answer of %s was not understood" % boat["name"])
    dirty, noreport, head, count = said.groups()
    if dirty:
        raise FirstboatError(REFUSED, "%s files on %s are not committed (new files count too); tell the crewmate to commit what is "
                             "needed and remove the rest (an ignored file does not come home, it is deleted with the boat)" % (dirty, boat["name"]), dirty=int(dirty))
    if noreport:
        raise FirstboatError(REFUSED, "there is no report.md on %s yet; the work is not done" % boat["name"])
    if int(count) == 0 and kind == "ship":
        raise FirstboatError(REFUSED, "%s has no commit on %s; there is nothing to bring back" % (boat["name"], job["branch"]))
    return head, int(count)


def get_report(client, boat, slug, expected):
    """The report as text, only when it is the one the probe saw."""
    with transit(slug + ".report") as path:
        client.get(boat["id"], REMOTE + "/report.md", path)
        with open(path, "rb") as handle:
            raw = handle.read()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise FirstboatError(UNREACHABLE, "the report on %s changed during the fetch; run it again" % boat["name"])
    return fb_common.scrub(fb_common.plain(raw.decode("utf-8", "replace")))


# Old harmless kinds that honest projects carry in their history; every other complaint of git refuses the bundle
OLD_KINDS = ("zeroPaddedFilemode", "badTimezone", "missingSpaceBeforeDate", "missingNameBeforeEmail", "emptyName")


def check_objects(repo, path, head):
    """Git's own check of every object in the bundle, before any of them reaches the project: it is unpacked into an
    empty repo beside it that only reads the project's objects. (fsckObjects does nothing for a bundle.)"""
    with tempfile.TemporaryDirectory(prefix="check", dir=fb_common.folder("bundles")) as box:
        git(box, "init", "-q", "--bare", "--template=", "--object-format=" + ("sha256" if len(head) == 64 else "sha1"), ".")
        objects = os.path.realpath(os.path.join(repo, git(repo, "rev-parse", "--git-path", "objects")))
        fb_common.write_text(os.path.join(box, "objects", "info", "alternates"), objects.replace(os.sep, "/") + "\n")
        done = git(box, "bundle", "unbundle", path, timeout=1800, check=False)
        folder = os.path.join(box, "objects", "pack")
        packs = [name for name in os.listdir(folder) if name.endswith(".pack")]
        if done.returncode == 0 and packs:
            done = git(box, "index-pack", "--strict=" + ",".join(kind + "=warn" for kind in OLD_KINDS), "-o", os.path.join(box, "checked.idx"),
                       os.path.join(folder, packs[0]), timeout=1800, check=False)
        if done.returncode != 0 or len(packs) != 1:
            raise FirstboatError(REFUSED, "git finds broken or unsafe objects in the bundle; it is not used: %s" % cut(done.stderr, 300))


def take_commits(repo, slug, job, path, head, earlier=()):
    """Check the bundle, bring its commits into refs/firstboat/<slug>, then move the branch fb/<slug>. earlier: the commits
    that were fetched from earlier boats of this task."""
    branch = "refs/heads/" + job["branch"]
    done = git(repo, "bundle", "verify", path, check=False)
    if done.returncode != 0:
        raise FirstboatError(REFUSED, "the bundle is damaged or does not fit this project: %s" % cut(done.stderr, 300))
    if only_head(repo, path, branch) != head:
        raise FirstboatError(REFUSED, "the bundle holds another commit than the boat shows; it is not used, run fetch again")
    check_objects(repo, path, head)
    private = "refs/firstboat/" + slug
    done = git(repo, "-c", "fetch.prune=false", "-c", "fetch.pruneTags=false",
               "-c", "gc.auto=0", "-c", "maintenance.auto=false", "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
               path, "+%s:%s" % (branch, private), timeout=1800, check=False)
    if done.returncode != 0:
        raise FirstboatError(REFUSED, "git refused the bundle: %s" % cut(done.stderr, 300))
    if git(repo, "rev-parse", "--verify", private) != head:
        raise FirstboatError(REFUSED, "the fetched commit is not the one the boat shows; it is not used")
    if not is_ancestor(repo, job["base_commit"], head):
        raise FirstboatError(REFUSED, "the work does not stand on the commit it was sent from; it stays in %s and is not used" % private,
                             hint="fb_crew.py tell --boat <boat> --text \"Your branch does not hold the commit it was sent from. In the work folder run git "
                                  "merge %s, solve the conflicts, run the proof again, commit, and write a new full report as the last step.\""
                                  % job["base_commit"])
    old = git(repo, "rev-parse", "-q", "--verify", branch, check=False).stdout.strip()
    if old in earlier and old != job["fetched_head"]:    # the work of a boat that is gone: kept under its own name
        git(repo, "update-ref", "-m", "firstboat: an earlier boat's work", "%s.%s" % (private, old[:12]), old)
        move_branch(repo, branch, head, old)
    else:
        move_branch(repo, branch, head, job["fetched_head"])


def move_branch(repo, branch, head, fetched_before):
    old = git(repo, "rev-parse", "-q", "--verify", branch, check=False).stdout.strip()
    if old == head:
        return
    if old and old != fetched_before and not (fetched_before and is_ancestor(repo, old, head)):
        raise FirstboatError(REFUSED, "the branch %s in the project was made or changed by someone else; it is left as it is" % branch)
    if "branch " + branch in git(repo, "worktree", "list", "--porcelain").splitlines():
        raise FirstboatError(REFUSED, "the branch %s is checked out in a worktree of the project; it is left as it is" % branch)
    git(repo, "update-ref", "-m", "firstboat: fetched", branch, head, old or "0" * len(head))


def why_not_done(boat, state_of_task, seen):
    """Why the fetched boat is not done and has to run on, else "". state_of_task and boat: as they were before this fetch."""
    if seen["question"]:
        return "a question of the crewmate is open"
    if seen["elsewhere"]:
        return "another branch, a stash or another worktree holds commits or files that were not fetched"
    if seen["session"] == "alive" and fb_common.claude_now(seen["pane"].splitlines()) == fb_common.WORKS:
        return "Claude is still at work; fetch again when it is done"
    if state_of_task in ("sent", "working", "question") and seen["report"] == boat["work"].get("fetched_report"):
        return "the report was fetched before and the task went on since: this was a look at unfinished work"
    return ""


def stop_done(client, boat):
    """Stop a boat that has nothing left to do. A failure never undoes what was done before it: it is said in why_running."""
    try:
        fb_boat.stop_boat(boat["name"], client)
    except FirstboatError as error:
        return {"stopped": False, "why_running": "the stop failed: %s" % cut(str(error), 300)}
    return {"stopped": True}


def fetch(slug, client=None, stop=True):
    """stop: a boat whose work is done is stopped in the same call. The night boat and the cleaner go on using the boat: they pass False."""
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    if task["state"] in ("waiting", "landed", "dropped"):
        raise FirstboatError(REFUSED, "%s is %s; there is nothing to fetch" % (slug, task["state"]))
    repo = project_path(state, task["project"])
    boat = running(boat_of(state, slug))
    job = sent_work(boat)
    state_of_task = task["state"]
    client = client or fb_boat.Client()
    earlier = {(row.get("work") or {}).get("fetched_head") for row in state["boats"]
               if row.get("task") == slug and row["token"] != boat["token"]} - {None}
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
            take_commits(repo, slug, job, path, head, earlier)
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
    result = {"task": slug, "boat": boat["name"], "commits": count, "commit": head if count else None,
              "branch": job["branch"] if count else None, "report": report_path}
    if stop:
        why = why_not_done(boat, state_of_task, seen)
        result.update({"stopped": False, "why_running": why} if why else stop_done(client, boat))
    return result


# ---------------------------------------------------------------- a proof on the boat

PROOF_POLL = 5.0       # seconds between two looks at a running proof
PROOF_LOOK_FAILS = 3   # looks in a row that get no answer: then there is no verdict
PROOF_NO_PID = 60.0    # seconds a proof may take to write its first note before it counts as never started
PROOF_TAIL = 20        # lines of output that come back


def proof_runner(commit, commands, timeout, unset=()):
    """The shell script that runs on the boat, in the background (its argument is the work folder): a clean clone of exactly commit, the commands one after
    another (the first failure stops), then what they changed. It writes `result` last, in one move."""
    rows = " ".join(quote(line) for line in commands)
    # the markers that let a paid run through (fb_harness.py) never reach the proof
    clear = "".join("unset %s; " % name for name in unset if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name))
    clear += "for v in $(compgen -e | grep -i '_PAID_OK$'); do unset \"$v\"; done; " if unset else ""
    return """#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo $$ > pid.tmp && mv pid.tmp pid
folder=$1
finish() {{ printf '%s\\n' "$@" > result.tmp && mv result.tmp result; exit 0; }}
{{ git clone -q --no-checkout --no-hardlinks "$folder" copy && git -C copy checkout -q --detach {commit} \
  && [ "$(git -C copy rev-parse HEAD)" = {commit} ]; }} > out.log 2>&1 || finish "setup 1"
rows=()
for line in {rows}; do
  echo "\\$ $line" >> out.log
  ( cd copy && {clear}exec timeout --kill-after=10 {timeout} bash -c "$line" ) >> out.log 2>&1 < /dev/null
  code=$?
  rows+=("exit $code")
  [ "$code" -eq 0 ] || break
done
head=$(git -C copy rev-parse HEAD)
git -C copy status --porcelain --untracked-files=no > changed.txt 2>&1
git -C copy ls-files --others --exclude-standard > left.txt 2>&1
finish "setup 0" "${{rows[@]}}" "head $head"
""".format(commit=quote(commit), rows=rows, timeout=int(timeout), clear=clear)


def proof_look(folder_here, lines):
    """The shell text that looks at a proof on the boat: one status line (DONE, RUNNING, NOPID or DEAD), ---, and when it is DONE
    the result, the changed files and the new files, then the tail of the output. The status is decided once and used for both.
    The runner writes `result` (and a pid file) in one move and `result` last, before it exits: so a pid that is not alive, or a
    pid file that is not there yet, is looked at once more before the answer is DEAD or NOPID; a dead pid and still no result
    is then final."""
    return ("cd {dir} || exit 1; "
            "st() {{ if [ -f result ]; then echo DONE; elif [ ! -f pid ]; then echo NOPID; "
            "elif kill -0 \"$(cat pid)\" 2>/dev/null; then echo RUNNING; else echo DEAD; fi; }}; "
            "S=$(st); case $S in DEAD|NOPID) S=$(st);; esac; echo $S; echo ---; "
            "if [ \"$S\" = DONE ]; then cat result; echo ---; cat changed.txt; echo ==left==; cat left.txt; echo ---; fi; "
            "tail -n {lines} out.log").format(dir=quote(folder_here), lines=lines)


def prove_in_clean_copy(client, boat, folder, commit, commands, timeout=900.0, poll=None, unset=()):
    """Run the commands on the boat, in a clean clone of exactly commit made from the work folder, in the background, and look
    until they are done: a proof may take longer than the 600 s that one exec call allows. Nothing is written in the work folder.
    Returns {"commit", "command", "proof": [{"command", "exit"}], "exit", "passed", "why", "last_lines", "changed", "left_behind",
    "time"}; passed only when every command ended with 0, the copy is still at commit and no committed file changed.
    The boat's own word is the output of this run and nothing else; no answer is an error (exit 5), never a pass.
    The caller keeps the record (the state file); a later change may share this function."""
    if not SHA.fullmatch(commit):
        raise FirstboatError(BAD_INPUT, "not a full commit: %r" % commit)
    poll = PROOF_POLL if poll is None else poll
    folder_here = "%s/proofs/%s" % (REMOTE, hashlib.sha256(("%s %s %s" % (commit, time.time(), os.getpid())).encode()).hexdigest()[:16])
    script = proof_runner(commit, commands, timeout, unset)
    start = ("set -e; mkdir -p {dir}; echo {blob} | base64 -d > {dir}/run.sh; cd {dir}; "
             "setsid nohup bash run.sh {folder} > /dev/null 2>&1 < /dev/null & echo started").format(
                 dir=quote(folder_here), folder=quote(folder), blob=base64.b64encode(script.encode()).decode())
    if "started" not in run(client, boat, start, "starting the proof", 60):
        raise FirstboatError(UNREACHABLE, "the proof did not start on %s; no verdict" % boat["name"])
    looks = proof_look(folder_here, PROOF_TAIL + 30)
    begun, fails, until = time.time(), 0, time.time() + (timeout + 40) * len(commands) + 600
    while True:
        try:
            code, out, err = client.exec(boat["id"], looks, timeout=60)
            if code != 0:
                raise FirstboatError(UNREACHABLE, "looking at the proof failed (exit %s)" % code)
            fails = 0
        except FirstboatError as error:
            fails += 1
            if fails >= PROOF_LOOK_FAILS:
                raise FirstboatError(UNREACHABLE, "%s did not answer while the proof ran: %s. There is no verdict, and no pass. The proof may "
                                     "still run there; run check again when the boat answers" % (boat["name"], cut(str(error), 200)))
            time.sleep(poll)
            continue
        status = out.split("\n", 1)[0].strip()
        if status == "DONE":
            break
        if status == "DEAD" or (status == "NOPID" and time.time() - begun > PROOF_NO_PID):
            raise FirstboatError(UNREACHABLE, "the proof on %s ended without a result (the boat was restarted?); there is no verdict" % boat["name"])
        if time.time() > until:
            raise FirstboatError(UNREACHABLE, "the proof on %s did not end in time; there is no verdict" % boat["name"])
        time.sleep(poll)
    parts = out.split("\n---\n")
    if len(parts) != 4:
        raise FirstboatError(UNREACHABLE, "the answer of %s about the proof was not understood; there is no verdict" % boat["name"])
    result, changes, tail = [part.splitlines() for part in parts[1:4]]
    exits = [int(line[5:]) for line in result if re.fullmatch(r"exit -?[0-9]{1,9}", line)]
    head = next((line[5:] for line in result if re.fullmatch(r"head %s" % SHA.pattern, line)), "")
    if "setup 0" not in result or not head:
        raise FirstboatError(REFUSED, "the clean copy of %s could not be made on %s; there is no verdict: %s"
                             % (commit[:12], boat["name"], cut("\n".join(tail), 300)))
    cut_at = changes.index("==left==") if "==left==" in changes else len(changes)
    changed, left = [row[3:] for row in changes[:cut_at]][:50], changes[cut_at + 1:][:50]   # git status rows, then the new files
    ran = [{"command": line, "exit": code} for line, code in zip(commands, exits)]
    why = ""
    if len(exits) != len(commands) and (not exits or exits[-1] == 0):
        why = "not every command ran"
    elif exits and exits[-1] == 124:
        why = "ran longer than %g s and was stopped" % timeout
    elif exits and exits[-1] != 0:
        why = "ended with exit code %d" % exits[-1]
    elif head != commit:
        why = "the proof moved the copy to another commit, so it did not prove this one"
    elif changed:
        why = "the proof changed committed files, so it did not prove what would land"
    lines = [cut(line, 300) for line in tail if line.strip()][-PROOF_TAIL:]
    return {"commit": commit, "command": list(commands), "proof": ran, "exit": exits[-1] if exits else None, "passed": not why, "why": why,
            "last_lines": lines, "changed": changed, "left_behind": left, "time": fb_common.stamp()}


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
    refuse_open_question(client, boat)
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
    identity = laptop_identity(repo)
    if identity:
        set_identity(client, boat, job["dir"], identity)    # a boat that runs already gets it with the base
    merge = "git merge " + quote("laptop/" + job["base"])
    told = tell_or_restart(client, boat, ("The base moved on. In the work folder run `%s`. No conflict: commit, run no test. Conflicts: solve them, "
                            "run only the tests of the files the merge touched, commit; firstboat runs the full proof. "
                            "Then read the brief again from its end: %s Write a new full report as the last step.") % (merge, BRIEF_END))
    sent = bool(told.get("told") or told.get("restarted"))    # recorded in its inbox, or given to a new Claude
    if not sent:
        raise FirstboatError(UNREACHABLE, "%s has the new base, but its crewmate was not told; run base again" % boat["name"], sent=False)
    back_to_working(slug, "got the newest base " + newest[:12])
    return {"task": slug, "boat": boat["name"], "sent": sent, "base": newest, "restarted": bool(told.get("restarted")), **rang(told)}


def dispatch(slug, client=None):
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    repo = checked_project(state, task["project"])
    if fb_task.is_over(task):
        raise FirstboatError(REFUSED, "%s is over (%s)" % (slug, task["state"]))
    client = client or fb_boat.Client()
    started = None
    if fb_common.task_boat(state, slug) is None:
        base_branch(repo, slug)    # a project that cannot be sent is refused before a boat is paid for
        started = fb_boat.start_boat(slug, client)
    reachable(client, slug)
    result = send(slug, client)
    if started:   # which way the boat was copied, the size, and any plain sentence about a fallback
        result.update({key: started[key] for key in ("copied_from", "said") if started.get(key)}, size=started["size"])
    result.update(work(slug, client))
    return result


# ---------------------------------------------------------------- the next task on a used boat

def reuse(boat_name, slug, client=None):
    """A boat whose work is fetched and merged takes the next task: the old report and question are put aside, Claude starts
    afresh in the same work folder, on a new branch fb/<slug> cut from the newest tip of the base branch (at night: night/<date>).
    The old job stays in the ledger as a row of its own that costs nothing (state gone). Safe to run again."""
    state = fb_common.load()
    task = fb_common.find_task(state, slug)
    repo = checked_project(state, task["project"])
    boat = running(fb_common.find_boat(state, boat_name))
    old = sent_work(boat)
    if task["state"] != "waiting":
        raise FirstboatError(REFUSED, "%s is %s, not waiting; it takes no boat" % (slug, task["state"]))
    if boat["task"] != slug:
        if not old.get("fetched_at") or not old.get("fetched_head"):
            raise FirstboatError(REFUSED, "the work of %s on %s is not fetched; the boat is not used again" % (boat["task"], boat["name"]))
        if task["project"] != boat.get("project") or old["dir"] != "%s/%s" % (WORK, task["project"]):
            raise FirstboatError(REFUSED, "%s is another project's boat" % boat["name"])
    client = client or fb_boat.Client()
    ref = "refs/heads/" + old["base"]
    tip = git(repo, "rev-parse", "--verify", ref)
    branch, folder = "fb/" + slug, old["dir"]
    if boat["task"] != slug:
        if tip != old["base_commit"]:
            with transit(slug + ".base") as path:
                git(repo, "bundle", "create", path, "^" + old["base_commit"], ref, timeout=1800)
                client.put(boat["id"], path, REMOTE + "/base.bundle")
        script = ("set -e; cd {folder}; [ -z \"$(git status --porcelain --untracked-files=all)\" ]; "
                  "[ \"$(git rev-parse refs/heads/{oldbranch})\" = {fetched} ]; "
                  "{fetch}cd {remote}; for f in report question; do if [ -f $f.md ]; then n=1; while [ -e $f-{old}-$n.md ]; do n=$((n+1)); done; "
                  "mv $f.md $f-{old}-$n.md; fi; done; cd {folder}; git checkout -q --no-track -B {branch} {tip}; "
                  "git config firstboat.base {base}; git config firstboat.commit {tip}; "
                  "tmux kill-session -t {name} 2>/dev/null || true; git rev-parse HEAD").format(
                      folder=quote(folder), remote=REMOTE, old=boat["task"], oldbranch=quote(old["branch"]), fetched=quote(old["fetched_head"]), branch=quote(branch), tip=quote(tip), base=quote(old["base"]),
                      name=quote("=" + boat["name"]), fetch=("git fetch -q --no-tags %s/base.bundle %s; " % (
                          REMOTE, quote("+%s:refs/remotes/laptop/%s" % (ref, old["base"]))) if tip != old["base_commit"] else ""))
        head = run(client, boat, script, "taking the next task", 600).strip().splitlines()[-1:]
        if head != [tip]:
            raise FirstboatError(UNREACHABLE, "the work folder on %s is not at the base %s" % (boat["name"], tip))
        remove_quietly(client, boat, "base.bundle")
        with boat_row(boat) as (state, row):
            ghost = dict(row, token=row["token"] + "-" + row["task"], state="gone", runs=[], call=None, kind="crew")
            state["boats"].insert(state["boats"].index(row), ghost)
            row.setdefault("held", []).append({"task": row["task"], "until": fb_boat.now_epoch()})   # its cost is split by time
            row.update(task=slug, claude=None, work={"dir": folder, "base": old["base"], "base_commit": tip, "branch": branch,
                                                      "fetched_head": None, "fetched_report": None, "fetched_at": None})
            row.pop("sending", None)
            row.pop("answering", None)
    client.put(boat["id"], fb_task.brief_path(slug), REMOTE + "/brief.md")
    result = work(slug, client)
    result.update(reused=True, base=tip)
    return result


# ---------------------------------------------------------------- command line

class Parser(argparse.ArgumentParser):
    def error(self, message):
        """Never repeat a value: it can be a part of a message or a login."""
        if not message.startswith("the following arguments are required"):
            message = message.split(":")[0]
        raise FirstboatError(BAD_INPUT, "%s: %s; see --help" % (self.prog, message))


def main(argv=None):
    parser = Parser(description=__doc__.splitlines()[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("dispatch", "send", "work", "question", "answer", "fetch", "base"):
        commands.add_parser(name).add_argument("--task", required=True)
    for name in ("restart", "tell", "read", "look"):
        commands.add_parser(name).add_argument("--boat", required=True)
    commands.choices["restart"].add_argument("--note", default="")
    for name in ("tell", "answer"):
        commands.choices[name].add_argument("--text", required=True)
    commands.add_parser("style").add_argument("--set", required=True, choices=STYLES)
    args = parser.parse_args(argv)
    task = getattr(args, "task", None) or fc_lease_lib.task_of_boat(getattr(args, "boat", None))
    fc_lease_lib.guard_command("fb_crew.py", args.command, fb_common.home(), task)
    fb_common.claim_session()
    if args.command not in ("read", "question", "look", "style"):
        fb_common.refuse_at_night("fb_crew.py " + args.command)
    if args.command not in ("read", "question", "look"):
        fb_common.refuse_second_session("fb_crew.py " + args.command)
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
    elif args.command == "style":
        result = set_style(args.set)
    else:
        result = globals()[args.command](args.boat if args.command == "look" else args.task)
    fb_common.emit(dict({"ok": True}, **result))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
