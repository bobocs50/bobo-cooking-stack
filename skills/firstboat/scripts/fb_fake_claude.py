#!/usr/bin/env python3
"""fb_fake_claude.py - a stand-in for `claude` on a fake boat, for the tests. It calls nobody.

A test copies it to <box or template home>/bin/claude and makes it executable (install() below does that).
It needs a terminal (tmux). Its memory is $HOME/.fake_claude/:

  trust-new-wording  the trust question in its newer words
  trusted.json    folders that were trusted       sessions.json  folders with an earlier run (for --continue)
  accepted        the bypassPermissions warning was accepted
  start-dialog    when present: an unknown dialog is shown at the start
  start-exit      when present: it exits at once with the number in it
  start-servers   when present: the dialog for two new MCP servers is shown at the start
  left-text       "/login" stands in the input line at the start
  stuck           Ctrl-U does nothing          lost-enter   Enter does nothing
  swallow         Enter empties the input line and the message is lost
  busy, shell     the footer of a Claude that works, or that has a program in the background
  hint            the empty input line shows a grey hint, with the cursor on its first letter
  expired         every message is refused ("Login expired"), until /login is typed
  no-setting      a Claude that does not know the setting skipWorkflowUsageWarning: its workflow dialog always comes
  no-ack          a doorbell is seen and its messages stay unread
  logged-out      `claude -p` answers "Not logged in · Please run /login" (exit 1), also with a login there

`claude -p` (the night boat's calls) needs no terminal: it reads the prompt on stdin and gives one JSON result, "ok" with a few
tokens, or "Not logged in · Please run /login" (is_error, exit 1) when it sees no login: neither
${CLAUDE_CONFIG_DIR:-$HOME/.claude}/.credentials.json nor CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY in its environment.

$HOME/claude.log gets one JSON line per event: {"event": "start", "argv": [...], "cwd": ..., "pid": n},
{"event": "print", "argv": [...], "env": {name: value}, "logged_in": bool} for `claude -p`,
{"event": "dialog", "dialog": "trust"|"bypass"|"workflow"|"other", "answer": ...}, {"event": "line", "text": ...},
{"event": "done", "text": ...} once that line was handled.

The prompt in argv and every line typed (Enter ends a line) may be one of these commands:
  write-report [text]   write ~/firstboat/report.md    ask <question>        write ~/firstboat/question.md
  commit [file]         change the file and commit it  dirty [file]          leave an untracked file
  sh <command>          run it in the work folder      say <text>            print it
  dialog                show an unknown dialog         die [code]            exit
  workflow              start a workflow: its dialog comes first, unless Claude was started with skipWorkflowUsageWarning
Any other line is only logged and shown.
A doorbell (": Firstboat instruction waiting: ...") is logged as {"event": "doorbell", "text": ...}; then each message in that
inbox is moved to handled/ and run like a typed line, in numeric order, with its own "line" and "done".
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
MEMORY = os.path.join(HOME, ".fake_claude")
LEFT_TEXT = "/login"
SETTINGS = {}    # what --settings gave at the start
EXPIRED = "∷ Login expired · Please run /login"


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
            elif char == "\x1b" and text[index:index + 2] == "\x1b\r":
                index += 1
                yield "newline"
            elif char in "\r\n":
                yield "enter"
            elif char == "\x1b":
                yield "escape"
            elif char == "\x7f":
                yield "backspace"
            else:
                yield char
            index += 1


def size():
    """(columns, rows) of the terminal now."""
    return os.get_terminal_size(0)


def rule(arrow="", hidden=0):
    """A rule of Claude's own, as wide as the window; it says how many rows the input box leaves out there."""
    return ("─── %s %d more " % (arrow, hidden) if hidden else "").ljust(size()[0], "─")


def choose(typed, name, lines, options, footer=" enter to confirm · esc to cancel"):
    """A dialog: the first option is marked at the start. Returns the option that Enter took, or None for Escape."""
    marked = 0
    while True:
        write("\x1b[2J\x1b[H" + rule() + "\n" + "\n".join(lines) + "\n\n")
        for index, option in enumerate(options):
            write(" %s %s\n" % ("❯" if index == marked else " ", option))
        write("\n" + footer + "\n")
        key = next(typed, "escape")
        if key == "enter" and has("lost-enter"):
            continue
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


def workflow_dialog(typed):
    """As the real one showed it on 2026-12-27 (Claude Code 2.1.358, screens/workflow_*.ans)."""
    choose(typed, "workflow", [
        " Run a dynamic workflow?", "", "  One agent says ok", "", "  Phases:", "    1. Say", "       · \"Answer with the word ok.\"", "",
        "  Dynamic workflows can use a lot of tokens quickly by running many subagents in parallel \u2014 which counts against your usage limit. Stop a",
        "  running workflow at any time with /workflows, or disable dynamic workflows in /config."],
        ["1. Yes, run it", "2. View raw script", "3. No"], "  tab to amend · esc to cancel\n  ctrl+g to edit script in $EDITOR")


def servers_dialog(typed):
    """As the real one showed it on 2026-12-16 (Claude Code 2.1.348)."""
    write("\x1b[2J\x1b[H" + rule() + "\n  2 new MCP servers found in this project\n  Select any you wish to enable.\n\n  ❯ [✔] one\n    [✔] two\n"
          "       Enable selected\n\n  space to select · esc to reject all\n")
    log(event="dialog", dialog="servers", answer=next(typed, "escape"))


def save(name, text):
    folder = os.path.join(HOME, "firstboat")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
        handle.write(text + "\n")


DOORBELL = re.compile(r": Firstboat instruction waiting: list ~/firstboat/inbox/([^/ ]+)/")


def messages(line):
    """The texts that a line stands for: those of the inbox when it is a doorbell, else the line itself."""
    found = DOORBELL.search(line)
    if not found:
        return [line]
    log(event="doorbell", text=line)
    folder, texts = os.path.join(HOME, "firstboat", "inbox", found.group(1)), []
    for name in sorted(os.listdir(folder)) if not has("no-ack") else ():
        if name.endswith(".msg"):
            with open(os.path.join(folder, name), encoding="utf-8", newline="") as handle:
                head, _, body = handle.read().partition("\n--\n")
            texts.append(body[:-1] if "body-terminator=1" in head.split("\n") else body)
            os.replace(os.path.join(folder, name), os.path.join(folder, "handled", name))
    return texts


def take(line, typed):
    """Handle a typed line, and log what it says. Returns what is shown."""
    shown = []
    for text in messages(line):
        log(event="line", text=text)
        shown.append(obey(text, typed))
        log(event="done", text=text)
    return "\n".join(text[:120] for text in shown) or "ok"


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
        bash = "bash"
        if os.name == "nt":   # no boat, but test_fb_crew.py calling obey() beside this file
            import fb_fake_boat
            bash = fb_fake_boat.bash()
        done = subprocess.run([bash, "-c", rest], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.stdout.decode("utf-8", "replace").rstrip("\n")
    elif word == "say":
        return rest
    elif word == "dialog":
        unknown_dialog(typed)
    elif word == "workflow":
        if has("no-setting") or not SETTINGS.get("skipWorkflowUsageWarning"):
            workflow_dialog(typed)
        return "workflow runs"
    elif word == "die":
        log(event="exit", code=int(rest or 1))
        sys.exit(int(rest or 1))
    return "ok: " + line


class Screen:
    """Draws what the real one shows (seen on 2026-12-15): the talk, the input line between two rules, the footer. A draft with
    too many rows for the window shows its last ones only, without the mark, under "─── ↑ 6 more ───" (seen on 2026-12-22, 2.1.355)."""

    def __init__(self):
        self.talk, self.line = ["Claude Code (fake)"], ""

    def draw(self):
        empty = "\x1b[7mP\x1b[0;2mress up to edit queued messages\x1b[0m" if has("hint") or has("expired") else "\x1b[2mTry \"create a util logging.py that...\"\x1b[0m"
        columns, height = size()
        wide = max(columns - 4, 1)
        rows = [line[at:at + wide] for line in self.line.split("\n") for at in range(0, len(line) or 1, wide)]
        room = max(3, height // 2 - 5)    # 3 rows at 12 and at 16, 5 at 20, as measured
        hidden = max(0, len(rows) - room)
        typed = ("  " if hidden else "❯\xa0") + ("\n  ".join(rows[hidden:]) if self.line else empty)
        busy = has("busy")
        footer = "  auto mode on" + (" · 1 shell" if has("shell") else "") + (" · esc to interrupt" if busy else " (shift+tab to cycle) · ← for agents")
        write("\x1b[2J\x1b[H" + "\n".join(self.talk[-25:]) + "\n%s\n%s\n%s\n%s" % (rule("↑", hidden), typed, rule(), footer))


def has(name):
    """A switch of the tests: a file in the fake's memory."""
    return os.path.exists(os.path.join(MEMORY, name))


def run(argv):
    folder = os.path.realpath(os.getcwd())
    os.makedirs(MEMORY, exist_ok=True)
    log(event="start", argv=argv, cwd=folder, pid=os.getpid())
    if "--settings" in argv:
        SETTINGS.update(json.loads(argv[argv.index("--settings") + 1]))
    if os.path.exists(os.path.join(MEMORY, "start-exit")):
        with open(os.path.join(MEMORY, "start-exit"), encoding="utf-8") as handle:
            write("claude: cannot start\n")
            return int(handle.read().strip() or 1)
    typed = keys()
    if folder not in remembered("trusted.json"):
        if has("trust-new-wording"):   # seen on 2026-12-21: "Trust this folder?", the path, then the warning
            lines = [" Trust this folder?", "", " " + folder, "", " Files here can run code without asking. Learn more"]
        else:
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
    if has("start-servers"):
        servers_dialog(typed)
    view = Screen()
    view.draw()
    signal.signal(signal.SIGWINCH, lambda *_: view.draw())
    with_value = ("--permission-mode", "--name", "--model", "--effort", "--append-system-prompt-file", "--settings")
    words = [word for index, word in enumerate(argv)
             if not word.startswith("--") and (index == 0 or argv[index - 1] not in with_value)]
    if words:
        view.talk += ["❯ " + words[-1], EXPIRED if has("expired") else take(words[-1], typed) if DOORBELL.search(words[-1]) else obey(words[-1], typed)]
    view.line = LEFT_TEXT if has("left-text") else ""
    view.draw()
    for key in typed:
        if key == "enter" and has("lost-enter"):
            continue
        if key == "enter" and has("swallow"):
            view.line = ""
        elif key == "enter":
            line, view.line = view.line, ""
            if line == "/login" and has("expired"):
                os.remove(os.path.join(MEMORY, "expired"))
                view.talk += ["❯ /login", "  ⎿  Login successful"]
            elif line.startswith("/"):
                view.talk.append("Unknown command: " + line.split()[0])
            elif line and has("expired"):
                view.talk += ["❯ " + line, EXPIRED]
            elif line:
                view.talk += ["❯ " + line.replace("`", "").replace("*", ""), take(line, typed)]   # the real one shows Markdown without its marks
        elif key == "newline":
            view.line += "\n"
        elif key == "\x15" and not has("stuck"):     # Ctrl-U: to the start of this line, then the line break
            head, mark, last = view.line.rpartition("\n")
            view.line = head + mark if last else head
        elif key == "backspace":
            view.line = view.line[:-1]
        elif len(key) == 1 and key >= " ":
            view.line += key
        view.draw()
    return 0


NOT_LOGGED_IN = "Not logged in · Please run /login"


def print_mode(argv):
    """`claude -p --output-format json`: the prompt on stdin, one JSON result on stdout."""
    sys.stdin.read()
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
    logged_in = not has("logged-out") and bool(os.path.exists(os.path.join(config, ".credentials.json"))
                                                or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY"))
    log(event="print", argv=argv, env=dict(os.environ), logged_in=logged_in)
    if not logged_in:
        sys.stdout.write(json.dumps({"type": "result", "is_error": True, "result": NOT_LOGGED_IN, "usage": {}, "total_cost_usd": 0}))
        return 1
    sys.stdout.write(json.dumps({"type": "result", "is_error": False, "result": "ok", "total_cost_usd": 0.0001,
                                 "usage": {"input_tokens": 9, "output_tokens": 1, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}))
    return 0


def main(argv):
    if "-p" in argv:
        os.makedirs(MEMORY, exist_ok=True)
        return print_mode(argv)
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
