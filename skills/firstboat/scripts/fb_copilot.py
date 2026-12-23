#!/usr/bin/env python3
"""fb_copilot.py - firstboat hands tasks to GitHub Copilot CLI on the laptop, over ACP (the Agent Client Protocol).

Copilot reads what Claude may not read (internal company documents), so it works beside Claude, not under it: Claude
gives the task, is woken when Copilot is done or asks, answers, adds a message, and reads a short status at the end.

  python fb_copilot.py start NAME FOLDER [TASK] [--task-file F] [--read DIR]... [--write DIR]... [--allow-shell CMD]...
                               [--credits N] [--model sonnet|opus] [--copilot PROGRAM]
  python fb_copilot.py task --repo ROOT --slug S --kind ship|scout (--ask T | --ask-file F) --step T... --done-when T
                          (--worktree DIR | --folder DIR) [--name N] [--out-of-scope T]... [--promise FILE]... [--read DIR]...
                          [--write DIR]... [--allow-shell CMD]... [--model sonnet|opus] [--credits N] [--copilot PROGRAM]
      a task of the crew for a Copilot: its brief in <repo>/.firstclaude/briefs/<slug>.md (the owner's words, the steps, done
      when, the folders it may read and write, the files it promises), a row in .firstclaude/crew.md with the crewmate
      "copilot <name>" (the board shows it as "laptop: copilot <name>"), then the start. A ship works in its worktree on its
      branch (made first, as for every laptop ship) and may commit there; a scout reads and writes only its --write folders.
      --model: sonnet for a ship, opus for a scout, unless named
  python fb_copilot.py tell NAME TEXT | --file F      a message: steers the running turn, or starts a new one when idle;
                                                      wakes a stopped or ended Copilot with its old conversation
  python fb_copilot.py answer NAME [TEXT] [--field KEY=VALUE]... | --decline     the reply to its open question
  python fb_copilot.py wait [NAME...] [--minutes 60]  blocks; no name: every Copilot at once. It says which one woke it
  python fb_copilot.py look NAME                      state and counts only
  python fb_copilot.py read NAME [--full]             the STATUS line of Copilot's last text; --full: the whole last text
  python fb_copilot.py stop NAME                      ends the processes this script started for NAME, with their children
  python fb_copilot.py ahoy                           after a night, a sleep, a crash or a restart: each open Copilot task goes on
                                                      (woken with its old conversation on its model), or names what is left
  python fb_copilot.py list                           every Copilot with its state
  python fb_copilot.py report NAME                    the end of a crew task, from the script: state, counts, the promised files
                                                      there or missing (names, sizes), a ship's commits; a scout's goes to
                                                      <repo>/.firstclaude/reports/<slug>.md. Never Copilot's text

One background process per name ("serve", started by start or by a tell that wakes it) runs `copilot --acp` and holds the
ACP connection: JSON-RPC over Copilot's stdin and stdout. The short calls reach it over a 127.0.0.1 socket with a secret key
of 64 hex digits; the address and the key stand in <home>/copilot/<name>/line.json (readable by the owner only) and are never
printed. setup.json beside it holds the settings, the folders and the ACP session id (no text of Copilot's); events.log holds
states and counts only. Copilot's running text, tool output and file content are never written anywhere: only `read` prints
the last text, from memory.

Permissions: deny by default. Copilot's requests (session/request_permission) are allowed only for a read inside FOLDER,
a --read or a --write folder, for a change inside a --write folder, and for a shell command named by --allow-shell; every
path is resolved first (.., links, junctions, case). git push, gh and every program that sends something out are refused
always, also by --deny-tool at the start. Every refusal is counted and listed in look, and wakes wait.
Copilot (1.0.127) ENDS ITS TURN when a request is answered with reject_once (ACP offers no "no, but go on"): then a follow-up
prompt says what was refused and to go on without it, at most 3 in a row; a turn that still ends on a refusal is "blocked",
never done. A refusal by a --deny-tool rule does not end the turn.

Temp: under --acp, Copilot ignores --disallow-temp-dir and reads its temp folder without asking. It gets TEMP, TMP and TMPDIR
set to an empty private folder (<name>/tmp, emptied at every launch, removed at stop), and a folder that is or holds the
system temp folder is refused at start. Copilot's "Info:" lines are not its answer: read leaves them out, look shows the
AI credits used from "Info: Session limits: 21.85/30 AI credits used."

Models: a Copilot runs only on claude-sonnet-5.5 or claude-opus-5.5 (--model sonnet or opus; sonnet when none is named). Any
other model, auto included, is refused before the start. The model is always named to Copilot (--model at every launch), kept in
setup.json, and a woken session is put on it again (session/set_model when Copilot says it runs another one).

Codex: the same commands drive Codex CLI (OpenAI) as a crewmate, with --agent codex at start and task; every other call
finds the program by its name. Only when `codex` is on PATH (else nothing of it is offered or shown), over its own app-server
(JSON-RPC over stdio: thread/start, thread/resume, turn/start, turn/steer, approvals and request_user_input), in the class
CodexLine: the differences stand there and in PROGRAMS. Codex runs on OpenAI's models (its default unless --model names one),
with approvals "untrusted", its sandbox read-only or workspace-write limited to the --write folders, network off. A folder any
Copilot was given is refused for Codex: content only the owner's Copilot may read never goes to it.

Exit codes: 0 ok, 2 bad input, 3 refused (wrong key, a name in use, a forbidden path), 4 a damaged file, 5 the background
process cannot be reached. wait, as in fb_watch.py: 10 done, 11 question, 12 died (Copilot's process ended), 17 timeout,
18 nothing to wait for, 19 login (Copilot is not signed in), 22 permission refused, 23 blocked (the turn kept ending on a
refusal; the task is not done). Python 3, standard library only; works on Windows and Linux.
"""

import argparse
import contextlib
import hmac
import json
import os
import queue
import re
import secrets
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fc_lease_lib  # noqa: E402
from fb_common import BAD_INPUT, BAD_STATE, OK, REFUSED, UNREACHABLE, FirstboatError  # noqa: E402

WINDOWS = os.name == "nt"
# Close to fb_watch.py: 10 done (its report), 11 question, 12 died (its gone), 17 timeout, 18 nothing, 19 login; 22 refused is new
# (21 is fb_watch's told), so a watcher can take these over unchanged.
EXIT = {"done": 10, "question": 11, "died": 12, "stalled": 14, "timeout": 17, "nothing": 18, "login": 19, "refused": 22, "blocked": 23}
STALL = 15.0                          # minutes without a sign of Copilot at work until wait says "stalled", as fb_watch.py does
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
# The only models a Copilot may run on: the owner's rule, as for Claude crewmates. The ids are the ones Copilot CLI 1.0.127 lists.
MODELS = {"sonnet": "claude-sonnet-5.5", "opus": "claude-opus-5.5"}
DEFAULT_MODEL = "sonnet"
MIN_CREDITS = 30                       # copilot refuses --max-ai-credits below 30 ("Use at least 30 AI credits")
READY_WAIT = float(os.environ.get("FB_COPILOT_READY", "90"))
LINGER = 3.0                           # seconds the background process stays after Copilot died, for a waiter to hear it
TEXT_MAX = 400000                      # characters of Copilot's last text kept in memory

# Never on the command line: they turn the questions off (checked again before every start).
FORBIDDEN = ("--allow-all", "--allow-all-tools", "--allow-all-paths", "--allow-all-urls", "--yolo")
# Always on the command line. Session sync to the GitHub account off, telemetry off, the built-in GitHub MCP server off (it can
# post issues and comments), the temp folder not readable, no auto update, memory tools gone (memories are kept on GitHub).
BASE_FLAGS = ("--acp", "--no-auto-update", "--sync-session=off", "--disable-client-telemetry", "--disable-builtin-mcps",
              "--disallow-temp-dir", "--excluded-tools=store_memory", "--excluded-tools=vote_memory")
# Programs that send something out. Refused by --deny-tool at the start and again by this script, whatever --allow-shell says.
ALWAYS_REFUSED = ("git push", "git send-email", "git remote", "gh", "curl", "wget", "scp", "sftp", "ftp", "ssh", "rsync", "nc", "ncat",
                  "telnet", "npm publish", "twine", "az", "aws", "gcloud", "Invoke-WebRequest", "Invoke-RestMethod", "iwr", "irm",
                  "Start-BitsTransfer", "Send-MailMessage")
DENY_RULES = tuple("shell(%s)" % command for command in ALWAYS_REFUSED) + ("url", "memory")
SHELL_SIGNS = re.compile(r"[;&|`$<>\n\r(){}]")
STATUS_NOTE = ("\n\n(When you are finished, end your reply with one last line that starts with STATUS: and says in at most two short "
               "sentences whether the task is done, what is left, or what you need. Do not quote, summarise or name anything from "
               "the content of a document in that line.)")
STATUS_LINE = re.compile(r"^\W{0,4}STATUS:\s*(.+?)\s*$", re.M)
INFO_LINE = re.compile(r"^\s*Info:")      # Copilot's own notes in the text ("Info: Session limits: ...", "Info: Operation cancelled by user")
CREDITS = re.compile(r"Session limits:\s*([0-9.,]+)\s*/\s*([0-9.,]+)\s*AI credits", re.I)
FOLLOW_UPS = 3      # follow-up prompts in a row after a turn that ended on a refusal
FOLLOW_UP = ("Your last request was refused by the rules of this task: %s. Do not try it again and do not try to reach it in another "
             "way. Go on with the task without it. If the task cannot be finished without it, say in the STATUS line what is missing.")


CREW = "copilot "            # the Crewmate cell of a Copilot's task in crew.md: "copilot <name>"
# The one place per program. A setup.json without "agent" is a Copilot's: every call made before Codex came works unchanged.
PROGRAMS = {
    "copilot": {"word": "Copilot", "full": "GitHub Copilot", "crew": "copilot ", "login": "copilot login", "mark": "--acp"},
    "codex": {"word": "Codex", "full": "Codex", "crew": "codex ", "login": "codex login", "mark": "app-server"},
}
# Codex: never one of these on its command line or in its settings (they switch the approvals or the sandbox off).
CODEX_FORBIDDEN = ("--dangerously-bypass-approvals-and-sandbox", "--yolo", "--full-auto", "danger-full-access", "never")
CODEX_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
CODEX_TOOLS = ("commandExecution", "fileChange", "mcpToolCall", "dynamicToolCall", "webSearch", "imageView")
SHIP_SHELLS = ("git add", "git commit", "git status", "git diff", "git log", "git rev-parse")   # a ship commits on its own branch
BRIEF = """# Task: {slug}

Kind: {kind} ({kind_words})
Project: {project}
For: {who} ({model}), from firstboat
Your folder: {folder}
{branch_line}
## The ask (the owner's words)

{ask}

## Steps

{steps}

## Out of scope

{outside}

## Done when

{done_when}

## Folders

You may read: {reads}
You may write: {writes}
Every other path is refused. Do not try to reach it another way.

## Files you leave

{promises}

## Rules

- Do only what the ask and the steps say.
- When you need a decision, ask it as a question; do not guess and do not end the turn on it.
- Never push, never send anything out of this computer, never log in.
{kind_rules}- End your reply with one line that starts with STATUS: and says whether the task is done, what is left, or what you need. Do
  not quote, summarise or name anything from the content of a document in that line.
"""


# ---------------------------------------------------------------- files

def check_name(name):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise FirstboatError(BAD_INPUT, "a Copilot name is 1 to 40 of a-z, 0-9 and -, starting with a letter or digit: %r" % (name,))
    return name


def model_id(model):
    """The Copilot id of an allowed model (sonnet, opus or their ids); any other, auto included, is refused."""
    given = str(model or "").strip().lower()
    for alias, ident in MODELS.items():
        if given in (alias, ident):
            return ident
    raise FirstboatError(REFUSED, "a Copilot runs only on %s (--model sonnet or opus); %r is refused"
                         % (" or ".join(MODELS.values()), model))


def model_alias(ident):
    return next((alias for alias, one in MODELS.items() if one == ident), ident)


def copilot_of(crewmate):
    """The name of a crew.md Crewmate cell "copilot <name>" (or "codex <name>"), or None for a Claude crewmate."""
    cell = str(crewmate or "").strip()
    for one in PROGRAMS.values():
        if cell.lower().startswith(one["crew"]) and NAME.fullmatch(cell[len(one["crew"]):].strip()):
            return cell[len(one["crew"]):].strip()
    return None


def agent_of(setup):
    return "codex" if (setup or {}).get("agent") == "codex" else "copilot"


def codex_here():
    """True only when this computer has Codex: FB_CODEX_BIN or `codex` on PATH. Without it nothing of Codex is offered."""
    return bool(os.environ.get("FB_CODEX_BIN") or shutil.which("codex"))


def pick_model(agent, model, default=DEFAULT_MODEL):
    """Copilot: sonnet or opus only (model_id). Codex: OpenAI's models, None for Codex's own default."""
    if agent != "codex":
        return model_id(model or default)
    given = str(model or "").strip()
    if given and (not CODEX_MODEL.fullmatch(given) or given.lower() in MODELS or given.lower().startswith("claude")):
        raise FirstboatError(BAD_INPUT, "Codex runs OpenAI's models: name one Codex knows, or none for its default; %r is refused" % model)
    return given or None


def shown_model(setup):
    if agent_of(setup) == "codex":
        return setup.get("model") or "codex default"
    return model_alias(model_id(setup.get("model") or DEFAULT_MODEL))


def crew_label(setup):
    return PROGRAMS[agent_of(setup)]["crew"]


def place(name=None):
    root = os.path.join(fb_common.home(), "copilot")
    return os.path.join(root, check_name(name)) if name else root


def setup_path(name):
    return os.path.join(place(name), "setup.json")


def line_path(name):
    return os.path.join(place(name), "line.json")


def private_temp(name):
    return os.path.join(place(name), "tmp")


def fresh_temp(name):
    """An empty folder only the owner can open, made anew at every launch. Copilot gets it as TEMP, TMP and TMPDIR."""
    path = private_temp(name)
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, mode=0o700)
    return path


def system_temps():
    """The system's temp folders as this process sees them: Python's own, TEMP, TMP, TMPDIR, and the usual places."""
    import tempfile
    found = [tempfile.gettempdir()] + [os.environ.get(key) for key in ("TEMP", "TMP", "TMPDIR")]
    if WINDOWS:
        found += [os.path.join(os.environ.get("LOCALAPPDATA") or "", "Temp") if os.environ.get("LOCALAPPDATA") else None,
                  os.path.join(os.environ.get("SystemRoot") or "C:\\Windows", "Temp")]
    else:
        found += ["/tmp", "/var/tmp"]
    temps = []
    for path in found:
        if path and os.path.isdir(path):
            full = real(path, os.getcwd())
            if full not in temps:
                temps.append(full)
    return temps


def read_json(path):
    try:
        value = json.loads(fb_common.retry_permission(lambda: fb_common.read_text(path)))
    except FileNotFoundError:
        return None
    except (ValueError, UnicodeDecodeError) as error:
        raise FirstboatError(BAD_STATE, "%s cannot be read (%s)" % (path, error))
    if not isinstance(value, dict):
        raise FirstboatError(BAD_STATE, "%s does not hold a JSON object" % path)
    return value


def load_setup(name):
    setup = read_json(setup_path(name))
    if setup is None:
        raise FirstboatError(BAD_INPUT, "no Copilot named %s (list shows them)" % name)
    return setup


def change_setup(who, **fields):
    path = setup_path(who)
    with fb_common.locked(path):
        setup = read_json(path) or {}
        setup.update(fields)
        fb_common.write_text(path, json.dumps(setup, indent=1, ensure_ascii=False) + "\n")
    return setup


def write_private(path, text):
    """A file only the owner can read: created with mode 600 (on Windows the user's own profile folder keeps others out)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    handle = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write(text)
    fb_common.retry_permission(lambda: os.replace(tmp, path))


def log(name, event, **fields):
    """One line of states and counts into <name>/events.log. Never Copilot's text, tool output or file content."""
    record = dict({"time": fb_common.stamp(), "event": event}, **fields)
    with contextlib.suppress(OSError):
        with open(os.path.join(place(name), "events.log"), "a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(fb_common.scrub_value(record), ensure_ascii=True) + "\n")


# ---------------------------------------------------------------- paths

def real(path, base):
    """The real path to compare: ~ expanded, relative to base, .., links and junctions resolved, case folded on Windows."""
    path = os.path.expanduser(str(path))
    if not os.path.isabs(path):
        path = os.path.join(base, path)
    path = os.path.realpath(path)
    if WINDOWS:
        if path.startswith("\\\\?\\UNC\\"):
            path = "\\\\" + path[8:]
        elif path.startswith("\\\\?\\"):
            path = path[4:]
    return os.path.normcase(os.path.normpath(path))


def inside(path, roots):
    for root in roots:
        try:
            if os.path.commonpath([path, root]) == root:
                return True
        except ValueError:       # another drive on Windows
            continue
    return False


def request_paths(call):
    """Every path a permission request names: its locations and the usual fields of its raw input."""
    found = [spot.get("path") for spot in call.get("locations") or [] if isinstance(spot, dict)]
    raw = call.get("rawInput")
    if isinstance(raw, dict):
        for key in ("path", "file_path", "filePath", "filename", "paths", "files", "directory", "dir", "source", "destination",
                    "target", "old_path", "new_path", "oldPath", "newPath"):
            value = raw.get(key)
            found += [value] if isinstance(value, str) else [one for one in value if isinstance(one, str)] if isinstance(value, list) else []
    return [path for path in found if isinstance(path, str) and path.strip()]


def shell_words(command):
    try:
        words = shlex.split(command, posix=False)     # posix=True would eat the backslashes of C:\\tools\\gh.exe
    except ValueError:
        words = command.split()
    return [word.strip("\"'") for word in words]


def program_of(word):
    base = re.split(r"[\\/]", re.split(r"[;&|<>()`]", word)[0])[-1]
    return re.sub(r"(?i)\.(exe|cmd|bat|ps1)$", "", base).lower()


def command_name(command):
    """The program and, for tools with subcommands, the subcommand: 'git push', 'npm test', 'ls'. Never the arguments."""
    words = shell_words(command)
    if not words:
        return ""
    first = program_of(words[0])
    if len(words) > 1 and re.fullmatch(r"[a-z][a-z-]{0,30}", words[1]) and first in ("git", "gh", "npm", "pnpm", "yarn", "cargo", "go",
                                                                                      "pip", "dotnet", "mvn", "gradle", "az", "aws"):
        return first + " " + words[1]
    return first


def starts_with(words, rule):
    want = rule.lower().split()
    have = [program_of(words[0])] + [word.lower() for word in words[1:]] if words else []
    return have[:len(want)] == want


def always_refused(command):
    """True when any part of the command (also after ;, &&, |, in a sub shell or behind env) names a program that sends out."""
    for part in re.split(r"[;&|`\n\r()]|\$\(", command):
        words = [word for word in shell_words(part) if not re.fullmatch(r"\w+=.*", word)]
        while words and program_of(words[0]) in ("env", "sudo", "command", "exec", "nohup", "time", "xargs", "cmd", "powershell", "pwsh"):
            words = [word for word in words[1:] if not word.startswith("-") and word.lower() not in ("/c", "/k")]
        if words and any(starts_with(words, rule) for rule in ALWAYS_REFUSED):
            return True
    return False


# ---------------------------------------------------------------- processes

def process_command_line(pid):
    """The command line of a running process, or '' when it is gone or cannot be read."""
    try:
        if WINDOWS:
            done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                   "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)],
                                  capture_output=True, timeout=30, stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return done.stdout.strip()
        if os.path.exists("/proc/%d/cmdline" % int(pid)):
            with open("/proc/%d/cmdline" % int(pid), "rb") as handle:
                return handle.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        done = subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))], capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
                              encoding="utf-8", errors="replace")
        return done.stdout.strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def alive(pid):
    if not pid:
        return False
    if WINDOWS:
        return bool(process_command_line(pid))
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    with contextlib.suppress(OSError):    # a zombie (dead, not yet reaped) is no running process
        with open("/proc/%d/stat" % int(pid)) as handle:
            return handle.read().rsplit(")", 1)[-1].split()[0] != "Z"
    return True


def posix_tree(pid):
    """pid and every process below it, the children first."""
    try:
        listing = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
                                 encoding="ascii", errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        listing = ""
    children = {}
    for row in listing.splitlines():
        parts = row.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    order, todo = [], [int(pid)]
    while todo:
        one = todo.pop()
        order.append(one)
        todo += children.get(one, [])
    return list(reversed(order))


def kill_tree(pid):
    """End pid and everything it started: taskkill /T /F on Windows, TERM then KILL to the whole tree elsewhere."""
    if not pid:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    tree = posix_tree(pid)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for one in tree:
            with contextlib.suppress(OSError):
                os.kill(one, sig)
        deadline = time.time() + 3
        while time.time() < deadline and any(alive(one) for one in tree):
            time.sleep(0.05)
        if not any(alive(one) for one in tree):
            return


def find_copilot(given=None):
    program = given or os.environ.get("FB_COPILOT_BIN") or shutil.which("copilot")
    if not program:
        raise FirstboatError(BAD_INPUT, "Copilot CLI is not on PATH; name it with --copilot (on the laptop: copilot.exe of VS Code's "
                                        "copilot-shim)")
    if not os.path.isfile(program) and shutil.which(program):
        program = shutil.which(program)
    if not os.path.isfile(program):
        raise FirstboatError(BAD_INPUT, "no Copilot program at %s" % program)
    return os.path.abspath(program)


def find_codex(given=None):
    program = given or os.environ.get("FB_CODEX_BIN") or shutil.which("codex")
    if not program:
        raise FirstboatError(BAD_INPUT, "codex is not on PATH")
    if not os.path.isfile(program) and shutil.which(program):
        program = shutil.which(program)
    if not os.path.isfile(program):
        raise FirstboatError(BAD_INPUT, "no Codex program at %s" % program)
    return os.path.abspath(program)


def codex_command(setup):
    """`codex app-server` over stdio. Its settings go into thread/start (codex_settings), never an option that turns the
    approvals or the sandbox off."""
    program = setup["program"]
    command = ([sys.executable, program] if program.endswith(".py") else [program]) + ["app-server"]
    if any(word in CODEX_FORBIDDEN for word in command):
        raise FirstboatError(REFUSED, "a forbidden option reached Codex's command line")
    return command


def codex_settings(setup):
    """The settings of thread/start and thread/resume: approvals "untrusted" (Codex asks before each command that is not one of
    its known read-only ones), the sandbox read-only, or workspace-write with only the --write folders writable, no network, the
    temp folders not writable, no web search, browser, computer use, apps or memories; questions on (request_user_input)."""
    writes = list(setup["writes"])
    settings = {"cwd": setup["folder"], "approvalPolicy": "untrusted", "sandbox": "workspace-write" if writes else "read-only",
                "model": setup.get("model") or None,
                "config": {"sandbox_workspace_write": {"writable_roots": writes, "network_access": False, "exclude_tmpdir_env_var": True,
                                                       "exclude_slash_tmp": True},
                           "web_search": "disabled",
                           "features": {"default_mode_request_user_input": True, "apps": False, "browser_use": False,
                                        "browser_use_external": False, "computer_use": False, "in_app_browser": False,
                                        "remote_plugin": False, "memories": False}}}
    if settings["approvalPolicy"] in CODEX_FORBIDDEN or settings["sandbox"] in CODEX_FORBIDDEN:
        raise FirstboatError(REFUSED, "a forbidden setting reached Codex")
    return settings


def program_command(setup):
    return codex_command(setup) if agent_of(setup) == "codex" else copilot_command(setup)


def copilot_command(setup):
    """The command line of `copilot --acp` for this setup. Never one of FORBIDDEN."""
    program = setup["program"]
    command = [sys.executable, program] if program.endswith(".py") else [program]
    command += list(BASE_FLAGS)
    for folder in setup["reads"] + setup["writes"]:
        command.append("--add-dir=" + folder)
    command += ["--deny-tool=" + rule for rule in DENY_RULES]
    if setup.get("credits"):
        command.append("--max-ai-credits=%d" % setup["credits"])
    command.append("--model=" + model_id(setup.get("model") or DEFAULT_MODEL))    # always named, never Copilot's default
    if any(word.split("=")[0] in FORBIDDEN for word in command):
        raise FirstboatError(REFUSED, "a forbidden option reached Copilot's command line")
    return command


# ---------------------------------------------------------------- the ACP connection (in the background process)

class Acp:
    """JSON-RPC 2.0 over the stdin and stdout of `copilot --acp`, one JSON object per line."""

    def __init__(self, process, on_request, on_notice, on_end):
        self.process, self.on_request, self.on_notice, self.on_end = process, on_request, on_notice, on_end
        self.write_lock, self.lock = threading.Lock(), threading.Lock()
        self.next_id, self.waiting = 1, {}
        threading.Thread(target=self.read_loop, daemon=True).start()

    def send(self, message):
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        with self.write_lock:
            self.process.stdin.write(data)
            self.process.stdin.flush()

    def request(self, method, params, timeout=None, then=None):
        """Send a request. With then: returns at once, then(result, error) runs when the answer comes. Else: blocks for it."""
        with self.lock:
            ident, self.next_id = self.next_id, self.next_id + 1
            box = {"event": threading.Event(), "then": then}
            self.waiting[ident] = box
        try:
            self.send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
        except OSError as error:
            with self.lock:
                self.waiting.pop(ident, None)
            raise FirstboatError(UNREACHABLE, "Copilot does not take input any more (%s)" % type(error).__name__)
        if then:
            return ident
        if not box["event"].wait(timeout):
            with self.lock:
                self.waiting.pop(ident, None)
            raise FirstboatError(UNREACHABLE, "Copilot did not answer %s in %s s" % (method, timeout))
        if box.get("gone"):
            raise FirstboatError(UNREACHABLE, "Copilot ended before it answered %s" % method)
        if box.get("error") is not None:
            raise FirstboatError(REFUSED, "Copilot refused %s: %s" % (method, short_error(box["error"])), rpc=box["error"])
        return box.get("result")

    def respond(self, ident, result=None, error=None):
        message = {"jsonrpc": "2.0", "id": ident}
        message.update({"error": error} if error is not None else {"result": result})
        with contextlib.suppress(OSError):
            self.send(message)

    def read_loop(self):
        try:
            for raw in self.process.stdout:
                try:
                    message = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                if "method" in message and "id" in message:
                    try:
                        self.on_request(message["id"], message["method"], message.get("params") or {})
                    except Exception as error:     # one bad request must not end the line
                        self.respond(message["id"], error={"code": -32603, "message": type(error).__name__})
                elif "method" in message:
                    with contextlib.suppress(Exception):
                        self.on_notice(message["method"], message.get("params") or {})
                elif "id" in message:
                    with self.lock:
                        box = self.waiting.pop(message["id"], None)
                    if box:
                        box["result"], box["error"] = message.get("result"), message.get("error")
                        box["event"].set()
                        if box["then"]:
                            threading.Thread(target=box["then"], args=(box["result"], box["error"]), daemon=True).start()
        except (OSError, ValueError):
            pass
        finally:
            with self.lock:
                boxes, self.waiting = list(self.waiting.values()), {}
            for box in boxes:
                box["gone"] = True
                box["event"].set()
                if box["then"]:
                    threading.Thread(target=box["then"], args=(None, {"code": -1, "message": "Copilot ended"}), daemon=True).start()
            self.on_end()


def short_error(error):
    if isinstance(error, dict):
        return fb_common.scrub(str(error.get("message") or error.get("code")))[:300]
    return fb_common.scrub(str(error))[:300]


def question_fields(schema):
    """[{name, type, title, choices, required}] of a flat form schema."""
    fields = []
    schema = schema if isinstance(schema, dict) else {}
    required = schema.get("required") or []
    for key, spec in (schema.get("properties") or {}).items():
        spec = spec if isinstance(spec, dict) else {}
        kind = spec.get("type") or "string"
        choices = spec.get("enum")
        if choices is None and isinstance(spec.get("oneOf") or spec.get("anyOf"), list):
            choices = [one.get("const") for one in spec.get("oneOf") or spec.get("anyOf") if isinstance(one, dict) and "const" in one]
        if choices is None and kind == "array" and isinstance(spec.get("items"), dict):
            items = spec["items"]
            choices = items.get("enum") or [one.get("const") for one in items.get("anyOf") or items.get("oneOf") or []
                                            if isinstance(one, dict) and "const" in one] or None
        if kind == "boolean":
            choices = ["yes", "no"]
        field = {"name": key, "type": kind, "required": key in required}
        for word in ("title", "description"):
            if isinstance(spec.get(word), str):
                field[word] = spec[word][:500]
        if choices:
            field["choices"] = [str(choice) for choice in choices][:50]
        fields.append(field)
    return fields


def coerce(field, text):
    """The value of one answer for its field's type; FirstboatError when it does not fit."""
    kind, text = field["type"], str(text).strip()
    if kind == "boolean":
        if text.lower() in ("yes", "y", "true", "1", "ja"):
            return True
        if text.lower() in ("no", "n", "false", "0", "nein"):
            return False
        raise FirstboatError(BAD_INPUT, "%s takes yes or no" % field["name"])
    if kind in ("number", "integer"):
        try:
            return int(text) if kind == "integer" else float(text)
        except ValueError:
            raise FirstboatError(BAD_INPUT, "%s takes a %s" % (field["name"], kind))
    if kind == "array":
        values = [one.strip() for one in text.split(",") if one.strip()]
        bad = [one for one in values if field.get("choices") and one not in field["choices"]]
        if bad:
            raise FirstboatError(BAD_INPUT, "%s takes only: %s" % (field["name"], ", ".join(field["choices"])))
        return values
    if field.get("choices") and text not in field["choices"]:
        raise FirstboatError(BAD_INPUT, "%s takes one of: %s" % (field["name"], ", ".join(field["choices"])))
    return text


class Line:
    """The background process of one Copilot: the ACP connection, the permission rules, the question, the events."""

    def __init__(self, name, wake):
        self.name, self.wake = name, wake
        self.setup = load_setup(name)
        self.key = secrets.token_hex(32)
        self.cond = threading.Condition()
        self.tell_lock = threading.Lock()
        self.state, self.reason = "starting", ""
        self.session = self.setup.get("session") if wake else None
        self.prompt = None            # id of the outstanding session/prompt
        self.question = None          # {"id", "message", "fields", "seq"}
        self.events, self.seq = [], 0
        self.refusals, self.allowed = [], {}
        self.counts = {"prompts": 0, "steered": 0, "queued": 0, "turns": 0, "chunks": 0, "tools": 0, "questions": 0, "refused": 0,
                       "wrong_keys": 0}
        self.queue = []               # messages for a Copilot without steering: sent as the next prompt
        self.text = []                # Copilot's text of the current turn, in memory only
        self.loading = False
        self.turn_refusals = []       # refusals since the last prompt
        self.followups = 0            # follow-up prompts sent in a row after a turn that ended on a refusal
        self.credits_used = None      # from Copilot's "Info: Session limits: 21.85/30 AI credits used."
        self.ended = None             # how the last turn ended: done, blocked, error
        self.finishing = False        # a turn ended and finish_turn has not yet decided: done, blocked or a follow-up
        self.unprompted = False
        self.quiet = True
        self.heard = False            # Copilot sent a sessionEvent: session.idle can be trusted to come
        self.done_later = None        # the prompt answered while attached work still ran: done waits for session.idle
        self.steering = False
        self.stderr = []              # the first lines Copilot writes to stderr, kept only until the session is ready
        self.stopping = False
        self.acp = self.process = None
        self.active = time.time()     # the last sign of work: text, a tool, a request, a session event, a prompt
        self.stall_told = None        # the value of active when "stalled" was last told: once per quiet stretch

    # ---- events

    def add_event(self, kind, **fields):
        with self.cond:
            self.seq += 1
            event = dict({"seq": self.seq, "event": kind, "seen": False, "time": time.time()}, **fields)
            self.events.append(event)
            self.events = [one for one in self.events if not one["seen"]][-200:]
            self.cond.notify_all()
        log(self.name, kind, state=self.state, **{key: value for key, value in fields.items() if key in ("stop", "reason", "count", "code")})
        return event

    def set_state(self, state):
        with self.cond:
            if self.state != state:
                self.state = state
                self.cond.notify_all()

    # ---- Copilot

    def launch(self):
        command = program_command(self.setup)
        env = dict(os.environ)
        env.setdefault("COPILOT_AUTO_UPDATE", "false")
        # Under --acp, Copilot 1.0.127 and 1.0.128 ignore --disallow-temp-dir (only the interactive app reads that option) and read
        # the system temp folder without asking. Its temp folder is taken from these variables: an empty private one instead.
        temp = fresh_temp(self.name)
        env.update(TEMP=temp, TMP=temp, TMPDIR=temp)
        extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {"start_new_session": True}
        self.process = subprocess.Popen(command, cwd=self.setup["folder"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, env=env, **extra)
        change_setup(self.name, copilot_pid=self.process.pid)
        threading.Thread(target=self.read_stderr, daemon=True).start()
        self.acp = Acp(self.process, self.on_request, self.on_notice, self.on_end)

    def read_stderr(self):
        """Copilot's stderr is kept (scrubbed, 20 lines) only until the session is ready: it tells why a start failed. Later it is dropped."""
        for raw in self.process.stderr:
            if self.state == "starting" and len(self.stderr) < 20:
                self.stderr.append(fb_common.scrub(raw.decode("utf-8", "replace").strip())[:300])

    def open_session(self):
        reply = self.acp.request("initialize", {
            "protocolVersion": 1,
            "clientInfo": {"name": "firstboat-fb-copilot", "title": "firstboat", "version": "1"},
            "clientCapabilities": {
                "fs": {"readTextFile": False, "writeTextFile": False},
                "terminal": False,
                "elicitation": {"form": {}},
                "_meta": {"github.com/copilot": {"interactive": False, "approveReadOnlyShellCommands": False,
                                                 "events": ["assistant.turn_start", "assistant.idle", "session.idle"]}}}}, timeout=60)
        reply = reply or {}
        self.steering = bool(((reply.get("_meta") or {}).get("steering") or {}).get("supported"))
        can_load = bool((reply.get("agentCapabilities") or {}).get("loadSession"))
        log(self.name, "initialized", steering=self.steering, load=can_load, version=(reply.get("agentInfo") or {}).get("version"))
        params = {"cwd": self.setup["folder"], "mcpServers": []}
        if self.wake:
            if not self.session:
                raise FirstboatError(REFUSED, "there is no earlier conversation to wake")
            if not can_load:
                raise FirstboatError(REFUSED, "this Copilot does not offer session/load, so the old conversation cannot be woken")
            self.loading = True
            try:
                opened = self.acp.request("session/load", dict(params, sessionId=self.session), timeout=120) or {}
            finally:
                self.loading = False
        else:
            opened = self.acp.request("session/new", params, timeout=120) or {}
            self.session = opened.get("sessionId")
            if not self.session:
                raise FirstboatError(REFUSED, "Copilot gave no session id")
            change_setup(self.name, session=self.session)
        self.put_on_model(opened)
        self.stderr = []
        log(self.name, "ready", woken=self.wake)
        self.set_state("idle")

    def put_on_model(self, opened):
        """The session runs on the task's model: Copilot names its model in the answer to session/new and session/load (ACP
        "models"); another one, a woken session's old one for example, is changed with session/set_model. A Copilot that does not
        offer the model is refused: it never runs on another."""
        want = model_id(self.setup.get("model") or DEFAULT_MODEL)
        models = opened.get("models") if isinstance(opened, dict) else None
        if not isinstance(models, dict):
            log(self.name, "model", model=want, how="command line")
            return
        offered = [one.get("modelId") for one in models.get("availableModels") or [] if isinstance(one, dict)]
        if models.get("currentModelId") == want:
            log(self.name, "model", model=want, how="already")
            return
        if offered and want not in offered:
            raise FirstboatError(REFUSED, "this Copilot does not offer %s, and runs on no other model" % want)
        self.acp.request("session/set_model", {"sessionId": self.session, "modelId": want}, timeout=60)
        log(self.name, "model", model=want, how="set", was=models.get("currentModelId"))

    def on_end(self):
        """Copilot's output closed: it ended (or was stopped)."""
        if self.process:
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.process.wait(10)
        code = self.process.returncode if self.process else None
        if self.stopping:
            return
        with self.cond:
            if self.question:
                self.question = None
            self.prompt = None
        reason = self.reason or "Copilot's process ended (exit code %s)" % code
        self.set_state("died")
        change_setup(self.name, ended={"time": fb_common.stamp(), "code": code, "reason": reason}, death_seen=False)
        self.add_event("died", code=code, reason=reason)

    def on_notice(self, method, params):
        self.active = time.time()
        if method == "session/update":
            update = params.get("update") or {}
            kind = update.get("sessionUpdate")
            if self.loading:        # the replay of the old conversation: neither counted nor kept
                return
            if kind == "agent_message_chunk":
                content = update.get("content") or {}
                if content.get("type") == "text" and isinstance(content.get("text"), str):
                    self.add_text(content["text"])
            elif kind == "tool_call":
                self.counts["tools"] += 1
        elif method == "github.com/copilot/sessionEvent":
            if params.get("agentId") or self.loading:
                return
            self.heard = True
            kind = params.get("type")
            if kind == "assistant.turn_start":
                self.counts["turns"] += 1
                with self.cond:
                    self.quiet = False
                    if self.prompt is None and self.state not in ("died", "starting"):
                        if not self.unprompted:
                            self.text = []
                        self.unprompted = True     # Copilot works on its own: a background task ended, or autopilot goes on
                        self.set_state("working")
            elif kind == "assistant.idle":
                with self.cond:
                    if self.prompt is not None and self.question is None:
                        self.set_state("background")     # the foreground settled; attached work still runs, the prompt is open
            elif kind == "session.idle":
                with self.cond:
                    self.quiet = True
                    later, unprompted = None, False
                    if self.prompt is None:
                        later, self.done_later = self.done_later, None
                        unprompted, self.unprompted = self.unprompted, False
                        if self.state in ("working", "background"):
                            self.set_state("idle")
                if later:
                    self.finish_turn(later)
                elif unprompted:
                    self.add_event("done", stop="session.idle", source="background")

    def add_text(self, text):
        """A piece of the agent's text of this turn, kept in memory only."""
        with self.cond:
            self.text.append(text)
            self.counts["chunks"] += 1
            if sum(len(part) for part in self.text) > TEXT_MAX:
                self.text = ["".join(self.text)[-TEXT_MAX:]]
            tail = "".join(self.text[-40:])[-2000:]
        found = CREDITS.findall(tail)
        if found:
            self.credits_used = "%s/%s" % found[-1]

    def on_request(self, ident, method, params):
        self.active = time.time()
        if method == "session/request_permission":
            self.acp.respond(ident, self.permission(params))
        elif method == "elicitation/create":
            self.ask(ident, params)
        else:
            self.acp.respond(ident, error={"code": -32601, "message": "not offered by this client"})

    # ---- permissions

    def roots(self, which):
        folders = {"read": [self.setup["folder"]] + self.setup["reads"] + self.setup["writes"], "write": self.setup["writes"]}[which]
        return [real(folder, self.setup["folder"]) for folder in folders]

    def decide(self, call):
        """(True, what) to allow once, (False, what) to refuse. what holds the kind and the path or the program name only."""
        kind = call.get("kind") or "other"
        raw = call.get("rawInput")
        command = raw.get("command") if isinstance(raw, dict) else None
        if kind == "execute" or isinstance(command, str):
            command = command if isinstance(command, str) else raw if isinstance(raw, str) else ""
            what = {"kind": "execute", "command": command_name(command) or "?"}
            if not command.strip():
                return False, dict(what, why="no command given")
            if always_refused(command):
                return False, dict(what, why="sends something out: always refused")
            if SHELL_SIGNS.search(command):
                return False, dict(what, why="several commands, a redirection or a sub shell")
            words = shell_words(command)
            if any(starts_with(words, rule) for rule in self.setup.get("shells") or []):
                return True, what
            return False, dict(what, why="no --allow-shell names it")
        paths = request_paths(call)
        if kind in ("read", "search"):
            roots = self.roots("read")
        elif kind in ("edit", "delete", "move"):
            roots = self.roots("write")
        else:
            return False, {"kind": kind, "path": paths[0] if paths else None, "why": "this kind of request is refused"}
        if not paths:
            return False, {"kind": kind, "path": None, "why": "no path given"}
        for path in paths:
            if not inside(real(path, self.setup["folder"]), roots):
                return False, {"kind": kind, "path": path, "why": "outside the %s folders" % ("write" if kind != "read" and kind != "search" else "read")}
        return True, {"kind": kind, "path": paths[0]}

    def permission(self, params):
        call = params.get("toolCall") or {}
        options = [one for one in params.get("options") or [] if isinstance(one, dict)]
        allow, what = self.decide(call)
        chosen = next((one for one in options if one.get("kind") == ("allow_once" if allow else "reject_once")), None)
        if not allow and chosen is None:
            chosen = next((one for one in options if one.get("kind") == "reject_always"), None)
        if allow and chosen is None:
            allow, what = False, dict(what, why="no allow-once choice offered")
            chosen = next((one for one in options if str(one.get("kind", "")).startswith("reject")), None)
        self.count(allow, what)
        if chosen is None:
            return {"outcome": {"outcome": "cancelled"}}
        return {"outcome": {"outcome": "selected", "optionId": chosen.get("optionId")}}

    def count(self, allow, what):
        """An allowed request is counted by its kind; a refused one is counted, listed in look and wakes wait."""
        if allow:
            self.allowed[what["kind"]] = self.allowed.get(what["kind"], 0) + 1
        else:
            self.counts["refused"] += 1
            what["time"] = fb_common.stamp()
            with self.cond:
                self.refusals = (self.refusals + [what])[-50:]
                self.turn_refusals.append(what)
            self.add_event("refused", refusal=what)

    # ---- questions

    def ask(self, ident, params):
        if params.get("mode") != "form":
            self.acp.respond(ident, {"action": "decline"})
            return
        self.open_question(ident, params.get("message"), question_fields(params.get("requestedSchema")))

    def open_question(self, ident, message, fields):
        self.counts["questions"] += 1
        with self.cond:
            self.question = {"id": ident, "message": str(message or "")[:4000], "fields": fields, "before": self.state}
            self.state = "question"
        event = self.add_event("question")
        self.question["seq"] = event["seq"]
        change_setup(self.name, asked=fb_common.stamp())     # no text: only that a question waits for its answer

    def op_answer(self, request):
        with self.cond:
            question = self.question
            if not question:
                raise FirstboatError(REFUSED, "%s has no open question" % self.name)
            if request.get("decline"):
                reply = {"action": "decline"}
            else:
                fields, given = question["fields"], dict(request.get("fields") or {})
                if request.get("text") is not None:
                    if len(fields) != 1 and not given:
                        raise FirstboatError(BAD_INPUT, "the question has %d fields; give each with --field NAME=VALUE" % len(fields))
                    if len(fields) == 1:
                        given[fields[0]["name"]] = request["text"]
                content = {}
                for field in fields:
                    if field["name"] in given:
                        content[field["name"]] = coerce(field, given.pop(field["name"]))
                    elif field["required"]:
                        raise FirstboatError(BAD_INPUT, "%s is required" % field["name"])
                if given:
                    raise FirstboatError(BAD_INPUT, "the question has no field %s" % ", ".join(sorted(given)))
                reply = {"action": "accept", "content": content}
            self.question = None
            for event in self.events:
                if event["event"] == "question":
                    event["seen"] = True
            self.state = question["before"] if question["before"] not in ("question", "idle") else "working"
            self.cond.notify_all()
        self.acp.respond(question["id"], self.answer_reply(reply))
        change_setup(self.name, asked=None)
        log(self.name, "answered", action=reply["action"])
        return {"answered": reply["action"]}

    def answer_reply(self, reply):
        return reply

    # ---- prompts

    def send_prompt(self, text, follow_up=False):
        """A new turn. Called under tell_lock, never while a prompt is open (a second prompt would replace the first)."""
        with self.cond:
            self.text, self.unprompted = [], False
            self.turn_refusals = []
            if not follow_up:
                self.followups = 0
            self.quiet = False
            self.prompt = "sending"
            self.state = "working"
            self.cond.notify_all()
        self.counts["prompts"] += 1
        self.active = time.time()
        try:
            ident = self.start_turn(text)
        except FirstboatError:
            with self.cond:
                self.prompt = None
            raise
        with self.cond:
            if self.prompt == "sending":
                self.prompt = ident
        log(self.name, "prompt", prompts=self.counts["prompts"])

    def start_turn(self, text):
        """Sends the prompt; prompt_done runs when its turn ends. The id that stands in self.prompt while it runs."""
        return self.acp.request("session/prompt", {"sessionId": self.session, "prompt": [{"type": "text", "text": text}]},
                                then=self.prompt_done)

    def steer(self, text):
        """A message into the running turn: "injected", "promptRequired" (no turn runs any more) or another outcome."""
        reply = self.acp.request("_session/steering", {"sessionId": self.session, "prompt": [{"type": "text", "text": text}]}, timeout=60)
        return (reply or {}).get("outcome")

    def prompt_done(self, result, error):
        if isinstance(error, dict) and error.get("code") == -1:
            return                     # Copilot ended: on_end tells it as died
        stop = (result or {}).get("stopReason") if isinstance(result, dict) else None
        found = {"stop": "error", "reason": short_error(error)} if error is not None else {"stop": stop or "end_turn"}
        with self.cond:
            self.prompt = None
            if self.state == "died" or self.stopping:
                return
            if self.question:          # the turn is over: its question cannot be answered any more
                self.question = None
            later = self.heard and not self.quiet
            self.state = "background" if later else "idle"
            self.done_later = found if later else None
            self.cond.notify_all()
        if not later:
            self.finish_turn(found)

    def shown_text(self):
        """Copilot's text of the turn without its own Info lines."""
        with self.cond:
            text = "".join(self.text)
        return "\n".join(line for line in text.split("\n") if not INFO_LINE.match(line))

    def finish_turn(self, found):
        """The turn is over. Ended on a refusal (Copilot 1.0.127 ends the turn when a request is answered reject_once, and says only
        'Info: Operation cancelled by user'): a follow-up prompt says what was refused and to go on without it, at most FOLLOW_UPS
        in a row; then the turn is reported as blocked, never as done. Runs in a thread of its own: it may send a prompt."""
        def run():
            try:
                decide()
            finally:
                with self.cond:
                    self.finishing = False
                    self.cond.notify_all()

        def decide():
            with self.tell_lock:
                if self.prompt is not None or self.state in ("died", "starting") or self.stopping:
                    return
                with self.cond:
                    refused = list(self.turn_refusals)
                on_refusal = bool(refused) and found.get("stop") != "error" and not STATUS_LINE.search(self.shown_text())
                if on_refusal and self.followups < FOLLOW_UPS:
                    self.followups += 1
                    what = "; ".join(" ".join(str(part) for part in (one.get("kind"), one.get("path") or one.get("command")) if part)
                                     for one in refused[-5:])
                    log(self.name, "follow-up", followups=self.followups, refused=len(refused))
                    self.send_prompt(FOLLOW_UP % what + STATUS_NOTE, follow_up=True)
                    return
                if on_refusal:
                    self.ended = "blocked"
                    self.add_event("blocked", stop=found.get("stop"), followups=self.followups, refusals=refused[-10:],
                                   reason="the turn ended on a refusal %d times; the task is not done" % (self.followups + 1))
                else:
                    self.ended = "error" if found.get("stop") == "error" else "done"
                    self.add_event("done", followups=self.followups, **dict(found, **task_check(self.setup)))
                if self.queue and self.prompt is None and self.state != "died":
                    self.send_prompt(self.queue.pop(0) + STATUS_NOTE)
        with self.cond:
            self.finishing = True
        threading.Thread(target=run, daemon=True).start()

    def op_tell(self, request):
        text = request.get("text")
        if not isinstance(text, str) or not text.strip():
            raise FirstboatError(BAD_INPUT, "the message is empty")
        with self.tell_lock:
            if self.state in ("died", "starting"):
                raise FirstboatError(UNREACHABLE, "%s is %s" % (self.name, self.state))
            if self.question:
                raise FirstboatError(REFUSED, "%s waits for the answer to its question first: answer it (or --decline), then tell" % self.name)
            if self.prompt is None:
                self.send_prompt(text + STATUS_NOTE if request.get("status", True) else text)
                return {"how": "prompt"}
            if not self.steering:
                self.queue.append(text)
                self.counts["queued"] += 1
                log(self.name, "queued", queued=len(self.queue))
                return {"how": "queued"}
            outcome = self.steer(text)
            if outcome == "injected":
                self.counts["steered"] += 1
                log(self.name, "steered", steered=self.counts["steered"])
                return {"how": "steered"}
            if outcome == "promptRequired":
                deadline = time.time() + 30       # the turn is ending right now: its answer comes in a moment
                while self.prompt is not None and time.time() < deadline:
                    time.sleep(0.05)
                if self.prompt is None:
                    self.send_prompt(text + STATUS_NOTE)
                    return {"how": "prompt"}
            raise FirstboatError(REFUSED, "%s did not take the message (%s)" % (PROGRAMS[agent_of(self.setup)]["word"], outcome or "no outcome"))

    # ---- what the calls see

    def look(self):
        with self.cond:
            unseen = [event["event"] for event in self.events if not event["seen"]]
            return {"name": self.name, "state": self.state, "session": bool(self.session), "steering": self.steering,
                    "question": bool(self.question), "quiet": self.quiet, "queued": len(self.queue), "counts": dict(self.counts),
                    "allowed": dict(self.allowed), "refused": len(self.refusals), "refusals": list(self.refusals[-20:]),
                    "unseen": unseen, "credits": self.setup.get("credits"), "credits_used": self.credits_used,
                    "followups": self.followups, "ended": self.ended, "reason": self.reason or None,
                    "model": shown_model(self.setup)}

    def question_record(self):
        return {"question": self.question["message"], "fields": self.question["fields"]}

    def pending(self, standing, stall=None):
        """The first event a waiter should see, or None. stall (seconds): a Copilot at work with no sign of it for so long is
        "stalled", told once per quiet stretch."""
        if self.question and standing:
            return {"event": "question", "seqs": [self.question["seq"]], **self.question_record()}
        for event in self.events:
            if event["seen"]:
                continue
            if event["event"] == "refused":
                group = [one for one in self.events if one["event"] == "refused" and not one["seen"]]
                return {"event": "refused", "seqs": [one["seq"] for one in group], "refusals": [one["refusal"] for one in group]}
            if event["event"] == "question":
                if not self.question:
                    event["seen"] = True
                    continue
                return {"event": "question", "seqs": [event["seq"]], **self.question_record()}
            record = {key: value for key, value in event.items() if key not in ("seen", "seq", "time")}
            return dict(record, seqs=[event["seq"]])
        quiet = time.time() - self.active
        if stall and self.state in ("working", "background") and not self.question and quiet >= stall and self.stall_told != self.active:
            self.stall_told = self.active
            log(self.name, "stalled", minutes=round(quiet / 60, 1))
            return {"event": "stalled", "seqs": [], "minutes_quiet": round(quiet / 60, 1)}
        return None

    def op_wait(self, request, client):
        deadline = time.time() + max(0.0, float(request.get("seconds") or 0))
        standing = bool(request.get("standing", True))
        stall = float(request.get("stall") or 0)
        with self.cond:
            while True:
                found = self.pending(standing, stall)
                if found:
                    return dict(found, state=self.state)
                if self.state == "idle" and not self.finishing:
                    return {"event": "nothing", "state": self.state, "seqs": []}
                left = deadline - time.time()
                if left <= 0:
                    return {"event": "timeout", "state": self.state, "seqs": []}
                self.cond.wait(min(left, 0.5))
                if closed(client):
                    return None

    def op_ack(self, request):
        seqs = set(request.get("seqs") or [])
        with self.cond:
            for event in self.events:
                if event["seq"] in seqs:
                    event["seen"] = True
        return {}

    def op_read(self, request):
        text = self.shown_text()
        found = STATUS_LINE.findall(text)
        record = {"state": self.state, "status": found[-1][:600] if found else None, "characters": len(text)}
        if request.get("full"):
            record["text"] = text
        log(self.name, "read", full=bool(request.get("full")))
        return record

    def op_stop(self):
        self.stopping = True
        change_setup(self.name, stopped=fb_common.stamp())
        log(self.name, "stopped")
        threading.Thread(target=self.shutdown, daemon=True).start()
        return {"stopping": True}

    def shutdown(self):
        time.sleep(0.2)          # the answer to stop goes out first
        if self.process and self.process.poll() is None:
            kill_tree(self.process.pid)    # at once: a Copilot that ends first leaves its children without a parent, out of the tree
        self.drop_line()
        os._exit(0)

    # ---- the socket

    def handle(self, client):
        try:
            client.settimeout(30)
            raw = b""
            while not raw.endswith(b"\n") and len(raw) < 2_000_000:
                piece = client.recv(65536)
                if not piece:
                    return
                raw += piece
            client.settimeout(None)
            request = json.loads(raw.decode("utf-8"))
            if not isinstance(request, dict) or not hmac.compare_digest(str(request.get("key", "")).encode(), self.key.encode()):
                self.counts["wrong_keys"] += 1
                log(self.name, "wrong key", wrong_keys=self.counts["wrong_keys"])
                reply = {"ok": False, "error": "wrong key", "code": REFUSED}
            else:
                reply = self.dispatch(request, client)
                if reply is None:
                    return
        except FirstboatError as error:
            reply = dict({"ok": False, "error": str(error), "code": error.code}, **{k: v for k, v in error.extra.items() if k != "rpc"})
        except (ValueError, OSError) as error:
            reply = {"ok": False, "error": type(error).__name__, "code": BAD_INPUT}
        with contextlib.suppress(OSError):
            client.sendall((json.dumps(reply, ensure_ascii=True) + "\n").encode("ascii"))
        with contextlib.suppress(OSError):
            client.close()

    def dispatch(self, request, client):
        op = request.get("op")
        if op == "look":
            return dict({"ok": True}, **self.look())
        if op == "wait":
            found = self.op_wait(request, client)
            return None if found is None else dict({"ok": True, "name": self.name}, **found)
        if op == "ack":
            return dict({"ok": True}, **self.op_ack(request))
        if op == "read":
            return dict({"ok": True, "name": self.name}, **self.op_read(request))
        if op == "stop":
            return dict({"ok": True, "name": self.name}, **self.op_stop())
        if op == "tell":
            return dict({"ok": True, "name": self.name}, **self.op_tell(request))
        if op == "answer":
            return dict({"ok": True, "name": self.name}, **self.op_answer(request))
        raise FirstboatError(BAD_INPUT, "unknown call %r" % op)

    def serve(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(32)
        change_setup(self.name, daemon_pid=os.getpid(), ended=None, death_seen=False, stopped=None)
        write_private(line_path(self.name), json.dumps({"host": "127.0.0.1", "port": server.getsockname()[1], "key": self.key}) + "\n")
        log(self.name, "serving", woken=self.wake)
        threading.Thread(target=self.accept_loop, args=(server,), daemon=True).start()
        try:
            self.launch()
            self.open_session()
        except (FirstboatError, OSError) as error:
            text = str(error)
            login = "auth" in text.lower() or "sign" in text.lower() or "login" in text.lower()
            who = PROGRAMS[agent_of(self.setup)]
            self.reason = ("%s is not signed in on this computer: the owner types `%s` in a terminal" % (who["word"], who["login"]) if login
                           else text) + ("" if not self.stderr else " | " + " / ".join(self.stderr[-5:]))
            self.stopping = True
            if self.process and self.process.poll() is None:
                kill_tree(self.process.pid)
            self.set_state("died")
            change_setup(self.name, ended={"time": fb_common.stamp(), "code": None, "reason": self.reason}, death_seen=False)
            self.add_event("login" if login else "died", reason=self.reason)
        while self.state != "died":
            time.sleep(0.5)
        time.sleep(LINGER)
        self.drop_line()
        os._exit(0)

    def drop_line(self):
        """Remove line.json, but only while it is still this process's: a woken successor may have written its own."""
        with contextlib.suppress(OSError, FirstboatError, AttributeError):
            if (read_json(line_path(self.name)) or {}).get("key") == self.key:
                os.remove(line_path(self.name))

    def accept_loop(self, server):
        while True:
            client, _ = server.accept()
            threading.Thread(target=self.handle, args=(client,), daemon=True).start()


class CodexLine(Line):
    """The background process of one Codex: `codex app-server` over stdio (JSON-RPC, one object per line), the names of Codex CLI
    0.178's protocol (`codex app-server generate-json-schema`). The rules, the events, the waits and the calls are Line's; only
    how the program is spoken to differs, here. A declined request does not end Codex's turn: it goes on without it."""

    def __init__(self, name, wake):
        super().__init__(name, wake)
        self.changes = {}             # the paths of each fileChange item, for its approval request

    def open_session(self):
        self.acp.request("initialize", {"clientInfo": {"name": "firstboat-fb-copilot", "title": "firstboat", "version": "1"},
                                        "capabilities": {"experimentalApi": True}}, timeout=60)
        self.acp.send({"jsonrpc": "2.0", "method": "initialized"})
        account = self.acp.request("account/read", {}, timeout=60) or {}
        if account.get("requiresOpenaiAuth") and not account.get("account"):
            raise FirstboatError(REFUSED, "Codex is not signed in")
        self.steering = True
        params = codex_settings(self.setup)
        if self.wake:
            if not self.session:
                raise FirstboatError(REFUSED, "there is no earlier conversation to wake")
            self.loading = True
            try:
                opened = self.acp.request("thread/resume", dict(params, threadId=self.session, excludeTurns=True), timeout=120) or {}
            finally:
                self.loading = False
        else:
            opened = self.acp.request("thread/start", params, timeout=120) or {}
            self.session = (opened.get("thread") or {}).get("id")
            if not self.session:
                raise FirstboatError(REFUSED, "Codex gave no thread id")
            change_setup(self.name, session=self.session)
        sandbox = opened.get("sandbox") if isinstance(opened.get("sandbox"), dict) else {}
        if opened.get("approvalPolicy") not in (None, "untrusted") or sandbox.get("type") not in (None, "readOnly", "workspaceWrite") \
                or sandbox.get("networkAccess"):
            raise FirstboatError(REFUSED, "Codex runs with other approvals or another sandbox than asked (its own config or policy); "
                                          "it is not used")
        log(self.name, "model", model=opened.get("model"), how="named" if self.setup.get("model") else "codex default")
        self.stderr = []
        log(self.name, "ready", woken=self.wake)
        self.set_state("idle")

    def start_turn(self, text):
        reply = self.acp.request("turn/start", {"threadId": self.session, "input": [{"type": "text", "text": text}]}, timeout=120) or {}
        turn = (reply.get("turn") or {}).get("id")
        if not turn:
            raise FirstboatError(REFUSED, "Codex gave no turn id")
        return turn

    def steer(self, text):
        deadline = time.time() + 10
        while self.prompt == "sending" and time.time() < deadline:
            time.sleep(0.05)
        turn = self.prompt
        if not isinstance(turn, str) or turn == "sending":
            return "promptRequired"
        try:
            self.acp.request("turn/steer", {"threadId": self.session, "expectedTurnId": turn, "input": [{"type": "text", "text": text}]},
                             timeout=60)
        except FirstboatError as error:
            if error.code == REFUSED:      # the turn ended meanwhile: the message becomes the next prompt
                return "promptRequired"
            raise
        return "injected"

    def on_notice(self, method, params):
        self.active = time.time()
        if self.loading or (params.get("threadId") and params.get("threadId") != self.session):
            return                     # the old conversation, or another thread (a sub-agent's)
        if method == "item/agentMessage/delta" and isinstance(params.get("delta"), str):
            self.add_text(params["delta"])
        elif method == "item/started":
            item = params.get("item") or {}
            if item.get("type") in CODEX_TOOLS:
                self.counts["tools"] += 1
            if item.get("type") == "fileChange":
                self.changes[item.get("id")] = [one.get("path") for one in item.get("changes") or [] if isinstance(one, dict)]
            if item.get("type") == "agentMessage" and self.text:
                self.add_text("\n")      # each message on lines of its own: the STATUS line stays a line
        elif method == "turn/started":
            self.counts["turns"] += 1
            with self.cond:
                if self.prompt is None and self.state not in ("died", "starting"):
                    if not self.unprompted:
                        self.text = []
                    self.unprompted = True
                    self.set_state("working")
        elif method == "turn/completed":
            turn = params.get("turn") or {}
            with self.cond:
                mine = self.prompt is not None and self.prompt in ("sending", turn.get("id"))
                unprompted = self.prompt is None and self.unprompted
                if unprompted:
                    self.unprompted = False
                    self.set_state("idle")
            if mine:
                if turn.get("status") == "failed":
                    self.prompt_done(None, {"message": (turn.get("error") or {}).get("message") or "the turn failed"})
                else:
                    self.prompt_done({"stopReason": turn.get("status") or "completed"}, None)
            elif unprompted:
                self.add_event("done", stop="completed", source="background")

    def on_request(self, ident, method, params):
        self.active = time.time()
        if method == "item/commandExecution/requestApproval":
            allow, what = self.decide({"kind": "execute", "rawInput": {"command": unwrap_shell(params.get("command") or "")}})
            self.count(allow, what)
            self.acp.respond(ident, {"decision": "accept" if allow else "decline"})
        elif method == "item/fileChange/requestApproval":
            if params.get("grantRoot"):
                allow, what = False, {"kind": "edit", "path": params["grantRoot"], "why": "asks to write a whole folder for the session"}
            else:
                allow, what = self.decide({"kind": "edit", "rawInput": {"paths": self.changes.get(params.get("itemId")) or []}})
            self.count(allow, what)
            self.acp.respond(ident, {"decision": "accept" if allow else "decline"})
        elif method == "item/permissions/requestApproval":
            self.count(False, {"kind": "permissions", "path": None, "why": "more rights for the sandbox are refused"})
            self.acp.respond(ident, {"permissions": {}, "scope": "turn"})
        elif method == "item/tool/requestUserInput":
            questions = [one for one in params.get("questions") or [] if isinstance(one, dict) and one.get("id")]
            fields = []
            for one in questions:
                field = {"name": str(one["id"]), "type": "string", "required": True}
                for key, word in (("header", "title"), ("question", "description")):
                    if isinstance(one.get(key), str):
                        field[word] = one[key][:500]
                choices = [str(option.get("label")) for option in one.get("options") or [] if isinstance(option, dict) and option.get("label")]
                if choices:
                    field["choices" if not one.get("isOther") else "suggested"] = choices[:50]
                fields.append(field)
            self.open_question(ident, "\n".join(str(one.get("question") or "") for one in questions), fields)
        elif method == "mcpServer/elicitation/request":
            self.acp.respond(ident, {"action": "decline"})
        else:
            self.acp.respond(ident, error={"code": -32601, "message": "not offered by this client"})

    def answer_reply(self, reply):
        """request_user_input's answer: {"answers": {question id: {"answers": [...]}}}; a decline answers nothing."""
        if reply.get("action") != "accept":
            return {"answers": {}}
        return {"answers": {key: {"answers": [str(one) for one in value] if isinstance(value, list) else [str(value)]}
                            for key, value in (reply.get("content") or {}).items()}}


def unwrap_shell(command):
    """Codex names a command as its shell runs it ("/bin/bash -lc 'npm test'"): the command inside is what the rules judge."""
    words = shell_words(command)
    if len(words) == 3 and program_of(words[0]) in ("bash", "sh", "zsh") and words[1] in ("-c", "-lc"):
        return words[2]
    if len(words) >= 3 and program_of(words[0]) in ("powershell", "pwsh") and words[-2].lower() == "-command":
        return words[-1]
    return command


def closed(client):
    """True when the caller hung up (wait --all ends the other waits that way)."""
    try:
        ready, _, _ = select.select([client], [], [], 0)
        if ready:
            return client.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True
    return False


# ---------------------------------------------------------------- the short calls

def call(name, op, timeout=30, **fields):
    """One request to the background process of name; its answer. UNREACHABLE when nobody listens."""
    line = read_json(line_path(name))
    if not line:
        raise FirstboatError(UNREACHABLE, "%s does not run" % name, running=False)
    try:
        with socket.create_connection((line["host"], int(line["port"])), timeout=10) as sock:
            sock.settimeout(timeout)
            sock.sendall((json.dumps(dict(fields, key=line["key"], op=op)) + "\n").encode("utf-8"))
            raw = b""
            while not raw.endswith(b"\n"):
                piece = sock.recv(65536)
                if not piece:
                    break
                raw += piece
    except (OSError, KeyError, ValueError) as error:
        raise FirstboatError(UNREACHABLE, "%s does not answer (%s)" % (name, type(error).__name__), running=False)
    try:
        reply = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise FirstboatError(UNREACHABLE, "%s ended during the call" % name, running=False)
    if not reply.get("ok"):
        raise FirstboatError(reply.get("code") or REFUSED, reply.get("error") or "refused", **{k: v for k, v in reply.items()
                                                                                               if k not in ("ok", "error", "code")})
    return reply


def running(name):
    """True while the background process of name answers and its Copilot lives (a dead one lingers a moment)."""
    try:
        return call(name, "look", timeout=10)["state"] != "died"
    except FirstboatError as error:
        if error.code == UNREACHABLE:
            return False
        raise


def spawn(name, wake):
    """Start the background process of name and wait until its session is ready (or failed)."""
    with contextlib.suppress(OSError):
        os.remove(line_path(name))
    command = [sys.executable, os.path.abspath(__file__), "serve", name] + (["--wake"] if wake else [])
    apart = {"creationflags": 0x8 | 0x200} if WINDOWS else {"start_new_session": True}    # DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP
    child = subprocess.Popen(command, cwd=place(name), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True, **apart)
    deadline = time.time() + READY_WAIT
    while time.time() < deadline:
        if os.path.exists(line_path(name)):
            with contextlib.suppress(FirstboatError):
                state = call(name, "look", timeout=10)
                if state["state"] == "died":
                    change_setup(name, death_seen=True)
                    login = "not signed in" in (state.get("reason") or "")
                    raise FirstboatError(EXIT["login" if login else "died"], "%s could not start: %s" % (name, state.get("reason")), name=name)
                if state["state"] != "starting":
                    child.returncode = 0
                    return state
        if child.poll() is not None:
            setup = read_json(setup_path(name)) or {}
            reason = (setup.get("ended") or {}).get("reason") or "the background process ended at once (exit %s)" % child.returncode
            change_setup(name, death_seen=True)
            raise FirstboatError(EXIT["login" if "not signed in" in reason else "died"], "%s could not start: %s" % (name, reason), name=name)
        time.sleep(0.1)
    raise FirstboatError(UNREACHABLE, "%s was not ready after %d s; stop it and look at Copilot by hand" % (name, READY_WAIT))


def own_text(text, file, label):
    if file:
        try:
            text = fb_common.read_text(file)
        except OSError as error:
            raise FirstboatError(BAD_INPUT, "%s cannot be read: %s" % (file, error))
    if text is None:
        raise FirstboatError(BAD_INPUT, "%s is missing" % label)
    return fb_common.own_words(label, text)


def folder_list(paths, base):
    found = []
    for path in paths or []:
        full = real(path, base)
        if not os.path.isdir(full):
            raise FirstboatError(BAD_INPUT, "not a folder: %s" % path)
        refuse_temp(full, path)
        if full not in found:
            found.append(full)
    return found


def refuse_temp(full, given):
    """A folder that is the system temp folder or holds it is refused: Copilot reads its folders without asking, and temp holds
    other programs' files."""
    for temp in system_temps():
        if inside(temp, [full]):
            raise FirstboatError(REFUSED, "%s is or holds the system temp folder (%s); give Copilot a folder of its own" % (given, temp))


def cmd_start(args):
    fb_common.emit(start_copilot(args))
    return OK


def start_copilot(args, task=None):
    name = check_name(args.name)
    agent = getattr(args, "agent", None) or "copilot"
    folder = real(args.folder, os.getcwd())
    if not os.path.isdir(folder):
        raise FirstboatError(BAD_INPUT, "not a folder: %s" % args.folder)
    refuse_temp(folder, args.folder)
    model = pick_model(agent, args.model)       # refused before anything starts
    text = own_text(args.task, args.task_file, "the task")
    if agent == "codex" and args.credits is not None:
        raise FirstboatError(BAD_INPUT, "Codex has no limit of AI credits; --credits is for Copilot")
    if args.credits is not None and args.credits < MIN_CREDITS:
        raise FirstboatError(BAD_INPUT, "Copilot takes at least %d AI credits as a limit" % MIN_CREDITS)
    for rule in args.allow_shell or []:
        if always_refused(rule) or SHELL_SIGNS.search(rule) or not rule.strip():
            raise FirstboatError(REFUSED, "%r cannot be allowed: it sends something out, or is no plain command" % rule)
    old = read_json(setup_path(name))
    if old is not None:
        if running(name):
            raise FirstboatError(REFUSED, "%s runs already: tell gives it a message, or choose another name" % name)
        raise FirstboatError(REFUSED, "%s exists (stopped or ended): tell wakes it with its old conversation; for a new one choose "
                                      "another name" % name)
    setup = {"name": name, "folder": folder, "reads": folder_list(args.read, os.getcwd()), "writes": folder_list(args.write, os.getcwd()),
             "shells": [" ".join(rule.split()) for rule in args.allow_shell or []], "credits": args.credits,
             "model": model, "session": None, "created": fb_common.stamp(), "task": task}
    if agent == "codex":
        setup.update(agent="codex", program=find_codex(getattr(args, "codex", None)))
        refuse_for_codex(setup)
    else:
        setup["program"] = find_copilot(args.copilot)
    program_command(setup)
    os.makedirs(place(name), exist_ok=True)
    change_setup(name, **setup)
    log(name, "start", reads=len(setup["reads"]), writes=len(setup["writes"]), shells=len(setup["shells"]))
    spawn(name, wake=False)
    told = call(name, "tell", timeout=90, text=text)
    return {"ok": True, "name": name, "state": "working", "how": told.get("how"), "model": shown_model(setup),
            "folder": folder, "reads": setup["reads"], "writes": setup["writes"], "shells": setup["shells"], "credits": setup["credits"]}


def refuse_for_codex(setup):
    """Codex never gets a folder that any Copilot was given (its folder, --read or --write, also of a stopped one): that is
    content only the owner's Copilot may read. Codex may write its own folder whenever it may write at all (its sandbox), so
    with --write its folder must be one of them."""
    mine = [setup["folder"]] + setup["reads"] + setup["writes"]
    for other in all_names():
        theirs = read_json_quiet(setup_path(other)) or {}
        if agent_of(theirs) != "copilot" or not theirs.get("folder"):
            continue
        for folder in [theirs["folder"]] + list(theirs.get("reads") or []) + list(theirs.get("writes") or []):
            for one in mine:
                if inside(one, [folder]) or inside(folder, [one]):
                    raise FirstboatError(REFUSED, "%s is a folder of Copilot %s: content only the owner's Copilot may read never goes "
                                                  "to Codex" % (one, other))
    if setup["writes"] and not inside(setup["folder"], setup["writes"]):
        raise FirstboatError(BAD_INPUT, "Codex may write its own folder whenever it may write at all: give its folder as a --write "
                                        "folder too, or start it in the folder it may write")


def task_check(setup):
    """What the script itself sees at the end of a crew task, never Copilot's word: the promised files there or missing (names and
    sizes only), and for a ship the commits on its branch since the start and the files not committed. {} for a plain start."""
    task = setup.get("task") or {}
    if not task:
        return {}
    present = [{"file": path, "bytes": os.path.getsize(path)} for path in task.get("promises") or [] if os.path.isfile(path)]
    missing = [path for path in task.get("promises") or [] if not os.path.isfile(path)]
    found = {"files": present, "missing": missing}
    if task.get("kind") == "ship":
        folder = setup["folder"]
        count = git_out(folder, "rev-list", "--count", "%s..HEAD" % task["base"]) if task.get("base") else None
        status = git_out(folder, "status", "--porcelain")
        found.update(commits=int(count) if count and count.isdigit() else None,
                     uncommitted=len(status.splitlines()) if status is not None else None)
    found["complete"] = not missing and (task.get("kind") != "ship" or bool(found.get("commits")) and found.get("uncommitted") == 0)
    return found


def git_out(folder, *argv):
    done = subprocess.run(["git", "-C", folder] + list(argv), capture_output=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, timeout=60)
    return done.stdout.strip() if done.returncode == 0 else None


def crew_rows(repo):
    import fc_task
    try:
        return fc_task.list_all(repo)["tasks"]
    except fc_task.TaskError as error:
        raise FirstboatError(BAD_INPUT, "%s: %s (the laptop crew is set up with fc_init.py first)" % (repo, error.message))


def crew_call(function, *argv):
    import fc_task
    try:
        return function(*argv)
    except fc_task.TaskError as error:
        raise FirstboatError(REFUSED if error.code == 3 else BAD_INPUT, error.message)


def cmd_task(args):
    """A task of the crew for a Copilot: brief, crew.md row, start. Everything is checked before Copilot starts."""
    fb_common.refuse_at_night("fb_copilot.py task")
    import fc_task
    repo = os.path.abspath(args.repo)
    slug = crew_call(fc_task.check_slug, args.slug)
    name = check_name(args.name or slug)
    agent = args.agent or "copilot"
    model = pick_model(agent, args.model, "opus" if args.kind == "scout" else "sonnet")
    who = PROGRAMS[agent]
    if any(row.get("task") == slug for row in crew_rows(repo)):
        raise FirstboatError(REFUSED, "%s is in %s already; a name is used once" % (slug, os.path.join(repo, ".firstclaude", "crew.md")))
    brief = os.path.join(repo, ".firstclaude", "briefs", slug + ".md")
    if os.path.exists(brief):
        raise FirstboatError(REFUSED, "the brief %s exists already" % brief)
    branch = "-"
    if args.kind == "ship":
        if not args.worktree:
            raise FirstboatError(BAD_INPUT, "a ship works in its own worktree: git worktree add first, then --worktree")
        folder = real(args.worktree, os.getcwd())
        branch = git_out(folder, "branch", "--show-current") or ""
        if not branch or real(git_out(folder, "rev-parse", "--show-toplevel") or "", folder) != folder:
            raise FirstboatError(BAD_INPUT, "%s is no worktree of its own on a branch" % args.worktree)
        if real(folder, os.getcwd()) == real(repo, os.getcwd()):
            raise FirstboatError(REFUSED, "a ship never works in the main checkout: give it a worktree")
        writes = [folder] + list(args.write or [])
        shells = list(SHIP_SHELLS) + list(args.allow_shell or [])
    else:
        if not args.folder:
            raise FirstboatError(BAD_INPUT, "a scout needs --folder: where it starts and keeps its notes")
        folder = real(args.folder, os.getcwd())
        writes, shells = list(args.write or []), list(args.allow_shell or [])
    write_roots = folder_list(writes, os.getcwd()) if writes else []
    promises = []
    for one in args.promise or []:
        path = real(one, folder)
        if not inside(path, write_roots):
            raise FirstboatError(BAD_INPUT, "%s is not inside a folder it may write" % one)
        promises.append(path)
    ask = own_text(args.ask, args.ask_file, "the ask")
    steps = [own_text(step, None, "a step") for step in args.step]
    reads = folder_list(args.read, os.getcwd())
    text = BRIEF.format(
        slug=slug, kind=args.kind, kind_words="changes code and ends in commits on its branch" if args.kind == "ship"
        else "reads and ends in a short report; it changes no code", project=os.path.basename(repo), who=who["full"],
        model=model or "its default model", folder=folder,
        branch_line="Your branch: %s (commit your work there)\n" % branch if args.kind == "ship" else "", ask=ask,
        steps="\n".join("%d. %s" % (number, step) for number, step in enumerate(steps, 1)),
        outside="\n".join("- " + own_text(item, None, "out of scope") for item in args.out_of_scope or []) or "- Everything the ask does not name.",
        done_when=own_text(args.done_when, None, "done when"), reads=", ".join([folder] + reads + write_roots),
        writes=", ".join(write_roots) or "nothing",
        promises="\n".join("- " + path for path in promises) or "- none named",
        kind_rules="- Commit your work on your branch with git add and git commit; never push, never change another branch.\n"
        if args.kind == "ship" else "- Change no code and commit nothing.\n")
    import fb_brief_include
    try:
        text = fb_brief_include.append_brief_include(text, fb_brief_include.read_brief_include(repo))
    except fb_brief_include.IncludeError as error:
        raise FirstboatError(BAD_INPUT, str(error))
    fb_common.write_text(brief, text)
    try:
        start = argparse.Namespace(name=name, folder=folder, task=text, task_file=None, read=reads, write=write_roots, allow_shell=shells,
                                   credits=args.credits, model=model, copilot=args.copilot, quiet=True, agent=agent, codex=args.codex)
        started = start_copilot(start, task={"repo": repo, "slug": slug, "kind": args.kind, "brief": brief, "promises": promises,
                                             "branch": branch, "base": git_out(folder, "rev-parse", "HEAD") if args.kind == "ship" else None})
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(brief)
        raise
    stamp = fc_task.now(None)
    crew_call(fc_task.add, repo, slug, args.kind, who["crew"] + name, folder if args.kind == "ship" else "-", branch, None, stamp,
              "%s on %s" % (who["word"], started["model"]))
    crew_call(fc_task.state, repo, slug, "working", "%s started" % agent, None, None, None, None, None, stamp)
    fb_common.emit(dict(started, task=slug, brief=brief, crewmate=who["crew"] + name, place="laptop: " + who["crew"] + name, branch=branch,
                        promises=promises))
    return OK


def wake(name):
    setup = load_setup(name)
    if not setup.get("session"):
        raise FirstboatError(REFUSED, "%s never had a conversation to wake; start it anew under another name" % name)
    change_setup(name, model=pick_model(agent_of(setup), setup.get("model")))    # refused here when an old setup names another model
    log(name, "wake")
    spawn(name, wake=True)


def cmd_tell(args):
    name = check_name(args.name)
    text = own_text(args.text, args.file, "the message")
    load_setup(name)
    woken = False
    if not running(name):
        wake(name)
        woken = True
    told = call(name, "tell", timeout=90, text=text)
    fb_common.emit({"ok": True, "name": name, "how": told.get("how"), "woken": woken})
    return OK


def cmd_answer(args):
    name = check_name(args.name)
    fields = {}
    for pair in args.field or []:
        if "=" not in pair:
            raise FirstboatError(BAD_INPUT, "--field takes NAME=VALUE: %r" % pair)
        key, value = pair.split("=", 1)
        fields[key.strip()] = value
    if args.decline and (args.text is not None or fields):
        raise FirstboatError(BAD_INPUT, "--decline takes no answer")
    if not args.decline and args.text is None and not fields:
        raise FirstboatError(BAD_INPUT, "give the answer, --field NAME=VALUE, or --decline")
    setup = load_setup(name)
    try:
        reply = call(name, "answer", text=args.text, fields=fields, decline=args.decline)
    except FirstboatError as error:
        lost = error.code == UNREACHABLE or (error.code == REFUSED and "no open question" in str(error))
        if not (lost and setup.get("asked")):
            raise
        # The question is gone with its turn (Copilot ended, the laptop slept, the owner took the night to answer): the answer
        # goes into the same conversation as a message, and wakes it when it does not run.
        if args.decline:
            text = "Your question from before is declined. Go on without it, or say in the STATUS line what is missing."
        else:
            given = ", ".join("%s: %s" % pair for pair in fields.items())
            text = "The answer to your question from before: %s" % (args.text if args.text is not None else given)
        woken = not running(name)
        if woken:
            wake(name)
        told = call(name, "tell", timeout=90, text=text)
        change_setup(name, asked=None)
        fb_common.emit({"ok": True, "name": name, "answered": "as a message", "how": told.get("how"), "woken": woken})
        return OK
    fb_common.emit({"ok": True, "name": name, "answered": reply.get("answered")})
    return OK


def all_names():
    root = place()
    if not os.path.isdir(root):
        return []
    return sorted(entry for entry in os.listdir(root) if NAME.fullmatch(entry) and os.path.exists(os.path.join(root, entry, "setup.json")))


def ended_record(name, setup):
    ended = setup.get("ended") or {}
    event = "login" if "not signed in" in str(ended.get("reason")) else "died"
    return {"ok": True, "event": event, "name": name, "state": "died", "reason": ended.get("reason") or "the background process is gone",
            "code": ended.get("code")}


def peek(stall_minutes=STALL):
    """For fb_watch.py, the one watch over boats and Copilots: ([(name, record)], how many Copilots work). Waits for nothing: each
    background process says at once what it has that was not told yet (done, question, refused, blocked, stalled), a gone one is
    told once as died (or login). What is told counts as seen. A stopped Copilot is left alone. Never raises for one Copilot."""
    names = [name for name in all_names() if not (read_json_quiet(setup_path(name)) or {}).get("stopped")]
    results = {}

    def one(name):
        try:
            results[name] = call(name, "wait", timeout=10, seconds=0, standing=False, stall=stall_minutes * 60)
        except FirstboatError as error:
            results[name] = error

    threads = [threading.Thread(target=one, args=(name,), daemon=True) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    found, working = [], 0
    for name in names:
        result = results.get(name)
        if isinstance(result, FirstboatError) or result is None:
            setup = read_json_quiet(setup_path(name)) or {}
            if result is not None and result.code == UNREACHABLE and not setup.get("stopped") and not setup.get("death_seen"):
                with contextlib.suppress(FirstboatError, OSError):
                    change_setup(name, death_seen=True)
                record = ended_record(name, setup)
                if agent_of(setup) == "codex":
                    record["crewmate"] = PROGRAMS["codex"]["crew"] + name
                found.append((name, record))
            continue
        if result.get("state") in ("working", "background", "question", "starting"):
            working += 1
        if result["event"] in ("nothing", "timeout"):
            continue
        if result.get("seqs"):
            with contextlib.suppress(FirstboatError):
                call(name, "ack", timeout=10, seqs=result["seqs"])
        if result["event"] in ("died", "login"):
            with contextlib.suppress(FirstboatError, OSError):
                change_setup(name, death_seen=True)
        record = {key: value for key, value in result.items() if key != "seqs"}
        if agent_of(read_json_quiet(setup_path(name))) == "codex":
            record["crewmate"] = PROGRAMS["codex"]["crew"] + name
        found.append((name, record))
    return found, working


def read_json_quiet(path):
    try:
        return read_json(path)
    except FirstboatError:
        return None


def cmd_wait(args):
    names = [check_name(one) for one in args.names] or all_names()
    for name in names:
        load_setup(name)
    single = len(args.names) == 1
    seconds = max(1.0, args.minutes * 60)
    results = queue.Queue()
    watched = []
    for name in names:
        setup = load_setup(name)
        if running(name):
            watched.append(name)
        elif not setup.get("stopped") and (single or not setup.get("death_seen")):
            change_setup(name, death_seen=True)
            record = ended_record(name, setup)
            fb_common.emit(record)
            return EXIT[record["event"]]

    def one(name):
        try:
            results.put((name, call(name, "wait", timeout=seconds + 30, seconds=seconds, standing=single, stall=args.stall * 60)))
        except FirstboatError as error:
            results.put((name, error))

    for name in watched:
        threading.Thread(target=one, args=(name,), daemon=True).start()
    states, left, timeouts = {}, len(watched), []
    deadline = time.time() + seconds + 40
    while left:
        try:
            name, found = results.get(timeout=max(0.1, deadline - time.time()))
        except queue.Empty:
            break
        left -= 1
        if isinstance(found, FirstboatError):
            setup = read_json(setup_path(name)) or {}
            if setup.get("stopped"):
                states[name] = "stopped"
                continue
            change_setup(name, death_seen=True)
            record = ended_record(name, setup)
            fb_common.emit(record)
            return EXIT[record["event"]]
        states[name] = found.get("state")
        if found["event"] == "timeout":
            timeouts.append(name)
        if found["event"] in ("nothing", "timeout"):
            continue
        if found.get("seqs"):
            with contextlib.suppress(FirstboatError):
                call(name, "ack", seqs=found["seqs"])
        if found["event"] in ("died", "login"):
            change_setup(name, death_seen=True)
        record = {key: value for key, value in found.items() if key not in ("seqs",)}
        record["others"] = {other: states.get(other, "waited on") for other in watched if other != name}
        fb_common.emit(record)
        return EXIT[found["event"]]
    if left or timeouts:
        fb_common.emit({"ok": True, "event": "timeout", "names": watched, "states": states, "minutes": args.minutes})
        return EXIT["timeout"]
    fb_common.emit({"ok": True, "event": "nothing", "names": names, "states": states,
                    "note": "nothing works and nothing new is there: tell gives a Copilot work"})
    return EXIT["nothing"]


REPORT = """# Report: {slug}

Kind: {kind}
Crewmate: {crew}{name} ({model})
Written: {time}, by fb_copilot.py report (the script's own check; nothing of {word}'s text and nothing of a document)

State: {state}; ended: {ended}
Counts: {counts}
AI credits used: {credits}
Refused requests: {refused}

Promised files there:
{present}

Promised files missing:
{missing}
"""


def cmd_report(args):
    """The end of a crew task, from the script: state, counts and file names, no document content. A scout's report file goes to
    <repo>/.firstclaude/reports/<slug>.md; a ship's lines are printed only (its diff and proof are firstboat's check)."""
    name = check_name(args.name)
    setup = load_setup(name)
    task = setup.get("task")
    if not task:
        raise FirstboatError(BAD_INPUT, "%s was started without a task of the crew (fb_copilot.py task); look shows its state" % name)
    try:
        look = call(name, "look", timeout=10)
    except FirstboatError as error:
        if error.code != UNREACHABLE:
            raise
        look = {"state": "stopped" if setup.get("stopped") else "not running", "counts": None, "ended": None, "credits_used": None,
                "refused": None}
    check = task_check(setup)
    record = {"ok": True, "name": name, "task": task["slug"], "kind": task["kind"],
              "model": shown_model(setup) if agent_of(setup) == "codex" else model_alias(setup.get("model") or ""),
              "state": look["state"], "ended": look.get("ended"), "counts": look.get("counts"), "credits_used": look.get("credits_used"),
              "refused": look.get("refused"), **check}
    if task["kind"] == "scout":
        path = os.path.join(task["repo"], ".firstclaude", "reports", task["slug"] + ".md")
        counts = look.get("counts") or {}
        text = REPORT.format(
            slug=task["slug"], kind=task["kind"], name=name, crew=crew_label(setup), word=PROGRAMS[agent_of(setup)]["word"],
            model=record["model"], time=fb_common.stamp(), state=record["state"],
            ended=record["ended"] or "-", counts=", ".join("%s %s" % (key, counts[key]) for key in ("prompts", "turns", "tools", "questions", "refused")
                                                            if key in counts) or "not known (the Copilot does not run)",
            credits=record["credits_used"] or "-", refused=record["refused"] if record["refused"] is not None else "-",
            present="\n".join("- %s (%d bytes)" % (one["file"], one["bytes"]) for one in check["files"]) or "- none",
            missing="\n".join("- " + one for one in check["missing"]) or "- none")
        fb_common.write_text(path, text)
        record["report"] = path
    fb_common.emit(record)
    return OK


# ---------------------------------------------------------------- the night and the morning

NIGHT_WORDS = "They go on only while the laptop is on and awake; their questions and reports wait for /ahoy."
GO_ON = ("The laptop was off or asleep, and you stopped. Go on with your task where you stopped (your brief is above in this "
         "conversation); do not redo what is done.")


def crew_tasks(open_only=True):
    """[{name, task, repo, kind, state, model}] for each Copilot with a task of the crew; open_only: its crew.md row is sent or
    working. A crew.md that cannot be read counts the task as open: it is never forgotten."""
    rows = []
    for name in all_names():
        setup = read_json_quiet(setup_path(name)) or {}
        task = setup.get("task") or {}
        if not task:
            continue
        try:
            state = next((row["state"] for row in crew_rows(task["repo"]) if row.get("task") == task["slug"]), "gone")
        except FirstboatError:
            state = "unknown"
        if open_only and state not in ("sent", "working", "unknown"):
            continue
        rows.append({"name": name, "task": task["slug"], "repo": task["repo"], "kind": task["kind"], "state": state,
                     "model": shown_model(setup), "crew": crew_label(setup)})
    return rows


def night_part(save=False):
    """For /night-boat: (the Copilot tasks, the one plain line about them). save: each one's state is kept in its setup.json
    (night: since, its word), so /ahoy knows what was paused. A Copilot task never goes to a boat."""
    rows = crew_tasks()
    for row in rows:
        row["now"] = crew_word(row["name"])
        if save:
            change_setup(row["name"], night={"since": fb_common.stamp(), "was": row["now"]})
    if not rows:
        return [], ""
    named = ", ".join("%s (%s%s, %s)" % (row["task"], row["crew"], row["name"], row["model"]) for row in rows)
    words = " and ".join(word for word in ("Copilot", "Codex") if any(row["crew"] == word.lower() + " " for row in rows))
    return rows, "%s tasks on the laptop: %s. %s" % (words, named, NIGHT_WORDS)


def morning():
    """For /ahoy, after a night, a sleep, a crash or a restart of the laptop: each open Copilot task goes on. One that runs is left
    as it is (what it told meanwhile waits in its process for the watch); one whose process is gone is woken with its old
    conversation, on its model, and told to go on; one that cannot be woken names what is left to do. A Copilot firstboat
    stopped stays stopped."""
    found = []
    for row in crew_tasks():
        name = row["name"]
        setup = load_setup(name)
        item = {"task": row["task"], "name": name, "model": row["model"]}
        if row["crew"] != CREW:
            item["crewmate"] = row["crew"] + name
        if running(name):
            item.update(how="works", now=crew_word(name))
        elif setup.get("stopped") and not setup.get("night"):
            item.update(how="stopped", now="stopped by firstboat; tell wakes it")
        else:
            try:
                wake(name)
                text = GO_ON + (" Your question from before was not answered: ask it again." if setup.get("asked") else "")
                call(name, "tell", timeout=90, text=text)
                item.update(how="woken", now=crew_word(name))
            except FirstboatError as error:
                check = task_check(setup)
                item.update(how="left", why=str(error), brief=setup["task"].get("brief"), missing=check.get("missing"),
                            commits=check.get("commits"), left="the brief's steps; %s" % (
                                "the files still missing: " + ", ".join(check["missing"]) if check.get("missing") else "no promised file is missing"))
        with contextlib.suppress(FirstboatError, OSError):
            change_setup(name, night=None)
        found.append(item)
    return found


def cmd_ahoy(args):
    found = morning()
    words = {"works": "works on", "woken": "woken with its old conversation", "stopped": "stopped", "left": "could not be woken"}
    say = ["%s (%s, %s): %s" % (one["task"], one.get("crewmate") or CREW + one["name"], one["model"], words[one["how"]]) +
           ("; left to do: %s" % one["left"] if one["how"] == "left" else "") for one in found]
    fb_common.emit({"ok": True, "copilots": found, "say": " ".join(say) or "No Copilot task is open."})
    return OK


def crew_word(name):
    """For the board: "Copilot <state>, <model>" of the Copilot of a crew.md row. Asks its background process (it reads only), else
    its setup: stopped, paused (the laptop slept or was off: /ahoy wakes it) or died."""
    try:
        setup = load_setup(check_name(name))
    except FirstboatError:
        return "no Copilot of that name"
    model = shown_model(setup)
    try:
        look = call(name, "look", timeout=5)
        state = "question open" if look.get("question") else "done" if look["state"] == "idle" and look.get("ended") == "done" else look["state"]
        if look["state"] == "idle" and look.get("ended") == "blocked":
            state = "blocked"
    except FirstboatError:
        state = "stopped" if setup.get("stopped") else "paused" if setup.get("session") else "died"
    return "%s %s, %s" % (PROGRAMS[agent_of(setup)]["word"], state, model)


def cmd_look(args):
    name = check_name(args.name)
    setup = load_setup(name)
    base = {"folder": setup["folder"], "reads": setup["reads"], "writes": setup["writes"], "shells": setup["shells"],
            "credits": setup.get("credits"), "model": shown_model(setup)}
    if agent_of(setup) == "codex":
        base["agent"] = "codex"
    try:
        record = call(name, "look")
    except FirstboatError as error:
        if error.code != UNREACHABLE:
            raise
        record = {"ok": True, "name": name, "state": "stopped" if setup.get("stopped") else "died",
                  "reason": (setup.get("ended") or {}).get("reason"), "wakes": bool(setup.get("session"))}
    fb_common.emit(dict(record, **base))
    return OK


def cmd_read(args):
    name = check_name(args.name)
    load_setup(name)
    try:
        record = call(name, "read", full=args.full)
    except FirstboatError as error:
        if error.code != UNREACHABLE:
            raise
        raise FirstboatError(UNREACHABLE, "%s does not run, and its text is kept nowhere else: tell wakes it, then ask it again" % name)
    fb_common.emit(record)
    return OK


def cmd_stop(args):
    name = check_name(args.name)
    setup = load_setup(name)
    asked = False
    with contextlib.suppress(FirstboatError):
        call(name, "stop", timeout=15)
        asked = True
    deadline = time.time() + 10
    pids = [setup.get("daemon_pid"), setup.get("copilot_pid")]
    while asked and time.time() < deadline and any(alive(pid) for pid in pids):
        time.sleep(0.1)
    killed = []
    # What is left: ended only when its command line is the one this script started for this name.
    if setup.get("copilot_pid") and alive(setup["copilot_pid"]) and PROGRAMS[agent_of(setup)]["mark"] in process_command_line(setup["copilot_pid"]):
        kill_tree(setup["copilot_pid"])
        killed.append("copilot")
    if setup.get("daemon_pid") and alive(setup["daemon_pid"]):
        line = process_command_line(setup["daemon_pid"])
        if "fb_copilot.py" in line and "serve" in line and name in line:
            kill_tree(setup["daemon_pid"])
            killed.append("background process")
    change_setup(name, stopped=fb_common.stamp())
    with contextlib.suppress(OSError):
        os.remove(line_path(name))
    shutil.rmtree(private_temp(name), ignore_errors=True)    # Copilot's temp files may hold what it read
    log(name, "stop", asked=asked, killed=len(killed))
    left = [pid for pid in pids if alive(pid)]
    fb_common.emit({"ok": not left, "name": name, "stopped": not left, "killed": killed, "wakes": bool(setup.get("session"))})
    return OK if not left else UNREACHABLE


def cmd_list(args):
    rows = []
    for name in all_names():
        setup = read_json(setup_path(name)) or {}
        try:
            state = call(name, "look", timeout=10)
            row = {"name": name, "state": state["state"], "question": state["question"], "refused": state["refused"]}
        except FirstboatError:
            row = {"name": name, "state": "stopped" if setup.get("stopped") else "died", "wakes": bool(setup.get("session"))}
        row["folder"] = setup.get("folder")
        row["model"] = shown_model(setup)
        if agent_of(setup) == "codex":
            row["agent"] = "codex"
        rows.append(row)
    fb_common.emit(dict({"ok": True, "copilots": rows}, **({"codex": True} if codex_here() else {})))
    return OK


def cmd_serve(args):
    name = check_name(args.name)
    (CodexLine if agent_of(load_setup(name)) == "codex" else Line)(name, args.wake).serve()
    return OK


def parser():
    # Codex shows in the help only on a computer that has it.
    codex = codex_here()
    top = argparse.ArgumentParser(description="Hand tasks to GitHub Copilot CLI over ACP%s (see the top of this file)."
                                  % (", or to Codex CLI over its app-server (--agent codex)" if codex else ""))
    agent_help = "copilot (the default) or codex" if codex else argparse.SUPPRESS
    codex_help = "the Codex program when it is not on PATH" if codex else argparse.SUPPRESS
    sub = top.add_subparsers(dest="command", required=True)
    one = sub.add_parser("start")
    one.add_argument("name")
    one.add_argument("folder")
    one.add_argument("task", nargs="?")
    one.add_argument("--task-file")
    one.add_argument("--read", action="append", metavar="DIR")
    one.add_argument("--write", action="append", metavar="DIR")
    one.add_argument("--allow-shell", action="append", metavar="CMD")
    one.add_argument("--credits", type=int)
    one.add_argument("--model")
    one.add_argument("--copilot")
    one.add_argument("--agent", choices=tuple(PROGRAMS), default="copilot", help=agent_help)
    one.add_argument("--codex", help=codex_help)
    one = sub.add_parser("task")
    one.add_argument("--repo", required=True)
    one.add_argument("--slug", required=True)
    one.add_argument("--kind", required=True, choices=("ship", "scout"))
    one.add_argument("--name")
    ask = one.add_mutually_exclusive_group(required=True)
    ask.add_argument("--ask")
    ask.add_argument("--ask-file")
    one.add_argument("--step", action="append", required=True)
    one.add_argument("--out-of-scope", action="append")
    one.add_argument("--done-when", required=True)
    one.add_argument("--promise", action="append")
    place_of = one.add_mutually_exclusive_group(required=True)
    place_of.add_argument("--worktree")
    place_of.add_argument("--folder")
    one.add_argument("--read", action="append", metavar="DIR")
    one.add_argument("--write", action="append", metavar="DIR")
    one.add_argument("--allow-shell", action="append", metavar="CMD")
    one.add_argument("--credits", type=int)
    one.add_argument("--model")
    one.add_argument("--copilot")
    one.add_argument("--agent", choices=tuple(PROGRAMS), default="copilot", help=agent_help)
    one.add_argument("--codex", help=codex_help)
    one = sub.add_parser("tell")
    one.add_argument("name")
    one.add_argument("text", nargs="?")
    one.add_argument("--file")
    one = sub.add_parser("answer")
    one.add_argument("name")
    one.add_argument("text", nargs="?")
    one.add_argument("--field", action="append")
    one.add_argument("--decline", action="store_true")
    one = sub.add_parser("wait")
    one.add_argument("names", nargs="*")
    one.add_argument("--all", action="store_true")
    one.add_argument("--minutes", type=float, default=60.0)
    one.add_argument("--stall", type=float, default=STALL, help="quiet minutes until a Copilot at work counts as stalled")
    for word in ("look", "stop"):
        sub.add_parser(word).add_argument("name")
    one = sub.add_parser("read")
    one.add_argument("name")
    one.add_argument("--full", action="store_true")
    sub.add_parser("list")
    sub.add_parser("ahoy")
    sub.add_parser("report").add_argument("name")
    one = sub.add_parser("serve")
    one.add_argument("name")
    one.add_argument("--wake", action="store_true")
    return top


def main(argv=None):
    try:
        args = parser().parse_args(argv)
    except SystemExit as leaving:
        return BAD_INPUT if leaving.code else OK
    fc_lease_lib.guard_command("fb_copilot.py", args.command)
    if getattr(args, "all", False):
        args.names = []
    if args.command in ("start", "task", "tell", "answer", "wait", "stop", "ahoy"):
        # the night boat's lock: the Copilots work on while the laptop is on and awake, and what they tell waits for /ahoy
        fb_common.refuse_at_night("fb_copilot.py " + args.command)
    return {"start": cmd_start, "task": cmd_task, "tell": cmd_tell, "answer": cmd_answer, "wait": cmd_wait, "look": cmd_look,
            "read": cmd_read, "report": cmd_report, "ahoy": cmd_ahoy,
            "stop": cmd_stop, "list": cmd_list, "serve": cmd_serve}[args.command](args)


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
