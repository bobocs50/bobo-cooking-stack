#!/usr/bin/env python3
"""fb_fake_claude.py - a stand-in for `claude` on a fake boat, for the tests. It calls nobody.

A test copies it to <box or template home>/bin/claude and makes it executable (install() below does that).
It needs a terminal (tmux). Its memory is $HOME/.fake_claude/:

  trusted.json    folders that were trusted       sessions.json  folders with an earlier run (for --continue)
  accepted        the bypassPermissions warning was accepted
  start-dialog    when present: an unknown dialog is shown at the start
  start-exit      when present: it exits at once with the number in it

$HOME/claude.log gets one JSON line per event: {"event": "start", "argv": [...], "cwd": ..., "pid": n},
{"event": "dialog", "dialog": "trust"|"bypass"|"other", "answer": ...}, {"event": "line", "text": ...},
{"event": "done", "text": ...} once that line was handled.

The prompt in argv and every line typed (Enter ends a line) may be one of these commands:
  write-report [text]   write ~/firstboat/report.md    ask <question>        write ~/firstboat/question.md
  commit [file]         change the file and commit it  dirty [file]          leave an untracked file
  sh <command>          run it in the work folder      say <text>            print it
  dialog                show an unknown dialog         die [code]            exit
Any other line is only logged and shown.
"""

import json
import os
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
MEMORY = os.path.join(HOME, ".fake_claude")
RULE = "─" * 60


def install(home):
    """Put this file as bin/claude into a boat's home folder."""
    target = os.path.join(home, "bin", "claude")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(os.path.abspath(__file__), target)
    os.chmod(target, 0o755)
    return target


def log(**record):
    with open(os.path.join(HOME, "claude.log"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def remembered(name):
    try:
        with open(os.path.join(MEMORY, name), encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return []


def remember(name, folder):
    folders = remembered(name)
    if folder not in folders:
        with open(os.path.join(MEMORY, name), "w", encoding="utf-8") as handle:
            json.dump(folders + [folder], handle)


def write(text):
    os.write(1, text.replace("\n", "\r\n").encode("utf-8"))


def keys():
    """Every key as text: "down", "up", "enter", "escape", or the characters typed."""
    pending = b""
    while True:
        data = os.read(0, 4096)
        if not data:
            return
        pending += data
        try:
            text = pending.decode("utf-8")
        except UnicodeDecodeError:
            continue   # half of a character: wait for the rest
        pending = b""
        for old, new in (("\x1b[B", "\0d"), ("\x1bOB", "\0d"), ("\x1b[A", "\0u"), ("\x1bOA", "\0u")):
            text = text.replace(old, new)
        index = 0
        while index < len(text):
            char = text[index]
            if char == "\0":
                index += 1
                yield {"d": "down", "u": "up"}.get(text[index:index + 1], "")
            elif char in "\r\n":
                yield "enter"
            elif char == "\x1b":
                yield "escape"
            elif char == "\x7f":
                yield "backspace"
            else:
                yield char
            index += 1


def choose(typed, name, lines, options):
    """A dialog: the first option is marked at the start. Returns the option that Enter took, or None for Escape."""
    marked = 0
    while True:
        write("\x1b[2J\x1b[H" + RULE + "\n" + "\n".join(lines) + "\n\n")
        for index, option in enumerate(options):
            write(" %s %s\n" % ("❯" if index == marked else " ", option))
        write("\n enter to confirm · esc to cancel\n")
        key = next(typed, "escape")
        if key == "down":
            marked = min(marked + 1, len(options) - 1)
        elif key == "up":
            marked = max(marked - 1, 0)
        elif key in ("enter", "escape"):
            answer = options[marked] if key == "enter" else None
            log(event="dialog", dialog=name, answer=answer)
            return answer


def unknown_dialog(typed):
    choose(typed, "other", [" Bash command", "   rm -rf build", " Do you want to proceed?"], ["1. Yes", "2. No"])


def save(name, text):
    folder = os.path.join(HOME, "firstboat")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
        handle.write(text + "\n")


def obey(line, typed):
    """Run one line. Returns what is shown."""
    word, _, rest = line.partition(" ")
    if word == "write-report":
        save("report.md", rest or "Outcome: done")
    elif word == "ask":
        save("question.md", rest or "Which colour?")
    elif word in ("commit", "dirty"):
        name = rest or word + ".txt"
        with open(name, "a", encoding="utf-8") as handle:
            handle.write("%s %d\n" % (word, time.time_ns()))
        if word == "commit":
            subprocess.run(["git", "add", "--", name], check=False, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", "crew: " + name], check=False, capture_output=True)
    elif word == "sh":
        done = subprocess.run(["bash", "-c", rest], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.stdout.decode("utf-8", "replace").rstrip("\n")
    elif word == "say":
        return rest
    elif word == "dialog":
        unknown_dialog(typed)
    elif word == "die":
        log(event="exit", code=int(rest or 1))
        sys.exit(int(rest or 1))
    return "ok: " + line


def prompt(text=""):
    write("%s\n❯ %s\n%s\n  ? for shortcuts\n" % (RULE, text, RULE))


def run(argv):
    folder = os.path.realpath(os.getcwd())
    os.makedirs(MEMORY, exist_ok=True)
    log(event="start", argv=argv, cwd=folder, pid=os.getpid())
    if os.path.exists(os.path.join(MEMORY, "start-exit")):
        with open(os.path.join(MEMORY, "start-exit"), encoding="utf-8") as handle:
            write("claude: cannot start\n")
            return int(handle.read().strip() or 1)
    typed = keys()
    if folder not in remembered("trusted.json"):
        lines = [" Accessing workspace:", "", " " + folder, "", " Quick safety check: Is this a project you created or one you trust?"]
        if choose(typed, "trust", lines, ["No, exit", "Yes, I trust this folder"]) != "Yes, I trust this folder":
            return 1
        remember("trusted.json", folder)
    if "bypassPermissions" in argv and not os.path.exists(os.path.join(MEMORY, "accepted")):
        lines = [" WARNING: Claude Code running in Bypass Permissions mode", "", " You accept all responsibility."]
        if choose(typed, "bypass", lines, ["1. No, exit", "2. Yes, I accept"]) != "2. Yes, I accept":
            return 1
        open(os.path.join(MEMORY, "accepted"), "w").close()
    if "--continue" in argv and folder not in remembered("sessions.json"):
        write("No conversation found to continue\n")
        return 1
    remember("sessions.json", folder)
    if os.path.exists(os.path.join(MEMORY, "start-dialog")):
        unknown_dialog(typed)
    write("\x1b[2J\x1b[HClaude Code (fake)\n")
    with_value = ("--permission-mode", "--name", "--model")
    words = [word for index, word in enumerate(argv)
             if not word.startswith("--") and (index == 0 or argv[index - 1] not in with_value)]
    if words:
        write("❯ %s\n%s\n" % (words[-1], obey(words[-1], typed)))
    line = ""
    prompt()
    for key in typed:
        if key == "enter":
            if line:
                log(event="line", text=line)
                write("%s\n" % obey(line, typed))
                log(event="done", text=line)
            line = ""
            prompt()
        elif key == "backspace":
            line = line[:-1]
        elif len(key) == 1:
            line += key
            write(key)
    return 0


def main(argv):
    if not os.isatty(0):
        print("the fake claude needs a terminal", file=sys.stderr)
        return 1
    import termios
    import tty
    before = termios.tcgetattr(0)
    tty.setraw(0)
    try:
        return run(argv)
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, before)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
