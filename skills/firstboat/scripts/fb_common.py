#!/usr/bin/env python3
"""fb_common.py - what every firstboat script shares: the state file, its lock, output, and the secret filter.

State lives on the laptop in one folder, <config dir>/firstboat (config dir: CLAUDE_CONFIG_DIR,
else ~/.claude; FIRSTBOAT_HOME names the folder itself), never in a project and never on a boat:

  state.json      settings, allowed projects, boats, tasks, decisions (one file, one lock)
  state.json.bak  the state before the last change
  briefs/         one brief per task          reports/   the reports fetched from the boats
  bundles/        git bundles in transit      events.log what the watcher saw

  with fb_common.change() as state:   # locked read, change, atomic write; an exception writes nothing
      state["boats"].append(...)
  state = fb_common.load()            # read only

A state file that cannot be read is refused (StateError), never read as empty: an empty list of boats
would let the maximum and the spending limit be broken. No network call belongs inside change().

The lock and the atomic write follow fc_text.py. Python 3, standard library only.
"""

import contextlib
import json
import os
import re
import subprocess
import sys
import time

OK, BAD_INPUT, REFUSED, BAD_STATE, UNREACHABLE, LOCK_BUSY, RATE_LIMITED, MAX_REACHED, LIMIT_REACHED = 0, 2, 3, 4, 5, 6, 7, 8, 9

DEFAULT_SETTINGS = {
    "boat": "",              # path of the boat program; empty: BOAT_BIN, PATH, ~/.ascii/bin/boat(.exe)
    "max": 3,                # boats that may run at once
    "limit": 5.0,            # dollars in any 24 hours, worst case counted before a start
    "ttl": 3600,             # seconds until a boat stops by itself; the watcher renews it while the boat works
    "size": "default",       # the size of the $20 plan; large needs the $100 plan, and a refused large falls back to default
    "template": "firstboat",  # the saved snapshot every boat is copied from (the $100 plan)
    "from": "auto",          # where boats are copied from: snapshot, boat (the stopped template boat, boat fork) or auto
    "mode": "auto",          # Claude's permission mode on a boat: auto or bypassPermissions
    "view": "python",        # the live view: python (needs nothing extra) or wezterm (the nicer one, when installed)
}
LISTS = ("boats", "tasks", "decisions")


class FirstboatError(Exception):
    """A refusal or failure with the exit code the script ends with; extra goes into the JSON line."""

    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code = code
        self.extra = extra


class StateError(FirstboatError):
    def __init__(self, message):
        super().__init__(BAD_STATE, message)


# ---------------------------------------------------------------- secrets

ESCAPES = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[PX^_][^\x1b]*(?:\x1b\\)?|[\x1b\x9b]\[?[0-9;:<=>?]*[ -/]*[@-~]"
                     r"|[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def plain(text):
    """text from a boat without terminal escapes and control characters (line breaks and tabs stay)."""
    return ESCAPES.sub("", text.replace("\r\n", "\n"))


# ---------------------------------------------------------------- what Claude does now, from its screen

WORKS, ASKS, IDLE = "works", "asks", "idle"
SCREEN_RULE = re.compile("^─{20,}")    # Claude's own rules start at column 0, around the input box
TURN_WORDS = "esc to interrupt"
# The status line above the input box, at column 0: "✢ Cooking… (2m 19s · ↓ 1.2k tokens)" while a turn runs (at 46 columns
# also "✽ Sock-hopping… " without the parenthesis), "✻ Cooked for 42m · done" or "✻ Waiting for 2 background agents" after it.
STATUS = re.compile(r"^[·✢✳✶✻✽*]\s+(?=\S)")
RUNNING = re.compile(r"^[·✢✳✶✻✽*]\s+\S[^…\n]*…\s*(?:\(.*)?$")
DIALOG = re.compile(r"(?i)\b(enter to (confirm|select)|space to select|esc to (cancel|exit|reject))\b")
DIALOG_MARK = re.compile(r"^[\s│]*❯\s*(?:\d+[.)]\s|(?:Yes|No)\b)")


def claude_now(lines):
    """WORKS, ASKS or IDLE: what Claude does now, from the rows of its screen (with or without colours). Measured on Claude Code
    2.1.351 from 46 to 140 columns (scripts/screens/): Claude cuts its footer with … when the window is narrow, so
    "esc to interrupt" can be gone ("esc to interr…", "/tasks to se…"). Then the status line above the input box decides:
    "Verb… (" runs, "Verb for 1m 2s" is over. In doubt WORKS: a wrong "finished" can stop or delete a boat, a wrong "works" only waits."""
    rows = [plain(line).rstrip() for line in lines]
    rows = [line for line in rows if line.strip()]
    rules = [at for at, line in enumerate(rows) if SCREEN_RULE.match(line)]
    boxed = len(rules) >= 2 and rows[rules[-2] + 1][:1] in ("❯", ">") and rules[-1] - rules[-2] <= 12
    if not boxed:   # no input box: a question stands in its place, or the screen is not Claude's (yet)
        below = rows[rules[-1] + 1:] if rules else rows[-15:]
        if any(DIALOG.search(line) or DIALOG_MARK.match(line) for line in below):
            return ASKS
    footer = rows[rules[-1] + 1] if boxed and rules[-1] + 1 < len(rows) else ""
    if TURN_WORDS in footer.lower():
        return WORKS
    status = [line for line in (rows[max(0, rules[-2] - 8):rules[-2]] if boxed else rows[-12:]) if STATUS.match(line)]
    if status and RUNNING.match(status[-1]):
        return WORKS
    cut = footer.endswith("…")
    if cut:
        last = footer[:-1].rsplit("·", 1)[-1].strip().lower()
        if last and TURN_WORDS.startswith(last):    # "esc to interr…", "es…"
            return WORKS
    if boxed and footer and (not cut or footer[:-1].rsplit("·", 1)[-1].strip()[:1] in ("←", "↓")):
        return IDLE    # the whole footer, or cut only after the place where "esc to interrupt" would stand
    # "Cooked for 42m" says the turn is over; a screen without Claude's input box is no turn; a box with nothing to tell: in doubt
    return IDLE if status or not boxed else WORKS


# Logins that can be told by their form alone. Every repetition is bounded: a long line must not take long.
KNOWN_KEY = re.compile(
    r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{12,}|[sr]k_(?:live|test)_[A-Za-z0-9]{10,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}"
    r"|glpat-[A-Za-z0-9_-]{12,}|npm_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|xox[a-z]-[A-Za-z0-9-]{10,}|AIza[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}"
    r"|boat_(?=[A-Za-z_-]{0,40}[0-9])[A-Za-z0-9_-]{12,}|bsh_[A-Za-z0-9]{8,}|eyJ[A-Za-z0-9_-]{8,4000}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?)")
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,40}PRIVATE KEY-----|\Z)", re.S),
    KNOWN_KEY,
    re.compile(r"(?i)\b(?:bearer|basic)\s+(?=[A-Za-z._~+/=-]{0,60}[0-9=])[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?<=://)[^\s/@\"'<>]{1,300}(?=@)"),                                   # user:password@ or key@ in an address
    re.compile(r"(?i)(?<=[?&#])(?:[a-z_]{0,20}(?:token|key|auth|sig|secret|password)|code)=[^\s\"'<>&]{6,}"),
    re.compile(r"(?i)(?<=\s)(?:-u|--user)\s+[^\s:]{1,80}:[^\s]{3,}"),
    re.compile(r"(?i)(?<=\s)--?(?:password|passwd|token|secret|api-?key)[ =][^\s]{6,}"),
]
# name = value, also in JSON, also in JSON inside JSON
SECRET_PAIR = re.compile(
    r"(?i)(?<![A-Za-z0-9])((?:[A-Za-z0-9]{1,30}[_.-]){0,6}"
    r"(?:viewerUrl|[a-z]{0,20}(?:token|secret|password|passwd|passphrase)|api[-_]?key|[a-z]{0,20}credentials?|authorization|mysql_pwd|private[-_]?key|access[-_]?key)"
    r"(?:[_-][A-Za-z0-9]{1,30}){0,2}\\{0,3}[\"']?\s{0,5}[:=]\s{0,5})((?:basic|bearer|token|digest)\s+)?"
    r"(\\{0,3}\"[^\"\n]{6,}\"|'[^'\n]{6,}'|[^\s\"',;}{()\[\]]{6,})")
PLAIN_VALUE = re.compile(r"(?i)\\{0,3}[\"']?(?:[0-9][0-9_.,]*|[a-z]+[.:]?|\[hidden\])\\{0,3}[\"']?")


def _hide_pair(found):
    """A value after a word such as token: hidden, unless it is a plain word or number (max_tokens: 1000000)."""
    name, value = found.group(1).lower(), found.group(3)
    strict = any(word in name for word in ("passw", "passphrase", "pwd", "viewerurl")) or found.group(2)
    if PLAIN_VALUE.fullmatch(value) and not strict and len(value) < 20:
        return found.group(0)
    return found.group(1) + "[hidden]"


# A login that a narrow screen broke over two lines: the rest stands at the start of the next line.
BROKEN = re.compile(r"(?<![A-Za-z0-9])((?:sk-|gh[pousr]_|github_pat_|glpat-|npm_|hf_|xox[a-z]-|AIza|AKIA|boat_|eyJ)[A-Za-z0-9_.-]{0,400})\n([ \t│]*)([A-Za-z0-9_.-]{4,})")


def _hide_broken(found):
    both = found.group(1) + found.group(3)
    return "[hidden]\n" + found.group(2) + "[hidden]" if KNOWN_KEY.match(both) and re.search("[0-9]", found.group(3)) else found.group(0)


def scrub(text):
    """text without anything that looks like a login. Applied to all output, logs and stored boat output. Scrub first,
    then cut: half a key is no longer recognised."""
    text = BROKEN.sub(_hide_broken, text)
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[hidden]", text)
    return SECRET_PAIR.sub(_hide_pair, text)


def mask(text):
    """text with every login that scrub() finds turned into stars of the same length: a screen copied cell by cell keeps its columns."""
    stars = lambda found: re.sub(r"[^\n \t│]", "*", found.group(0))
    text = BROKEN.sub(lambda found: stars(found) if _hide_broken(found) != found.group(0) else found.group(0), text)
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(stars, text)
    return SECRET_PAIR.sub(lambda found: found.group(0) if _hide_pair(found) == found.group(0)
                           else found.group(1) + "*" * (len(found.group(0)) - len(found.group(1))), text)


def scrub_value(value):
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {key: scrub_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub_value(item) for item in value]
    return value


# ---------------------------------------------------------------- output

def utf8_output():
    """Never crash on a cp1252 console: write UTF-8, and a character that cannot be written as a ?."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")


def emit(record):
    """One JSON line, ASCII only, scrubbed."""
    sys.stdout.write(json.dumps(scrub_value(record), ensure_ascii=True, sort_keys=False) + "\n")
    sys.stdout.flush()


def run_main(function, argv=None):
    """The main of every script: function(argv) returns an exit code; an error becomes one JSON line."""
    utf8_output()
    try:
        return function(argv)
    except FirstboatError as error:
        record = {"ok": False, "error": str(error)}
        record.update(error.extra)
        emit(record)
        return error.code
    except OSError as error:
        emit({"ok": False, "error": "%s: %s" % (type(error).__name__, error)})
        return BAD_STATE


# ---------------------------------------------------------------- files

def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def home():
    return os.path.abspath(os.environ.get("FIRSTBOAT_HOME") or os.path.join(config_dir(), "firstboat"))


def folder(name):
    path = os.path.join(home(), name)
    os.makedirs(path, exist_ok=True)
    return path


def session_path():
    return os.path.join(home(), "session.json")


def claimed_session():
    """The id of the Claude session that ran fb_task.py or fb_crew.py last: firstboat. "" when none did."""
    try:
        found = json.loads(read_text(session_path()))["session"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return found if isinstance(found, str) else ""


def claim_session():
    """Keep the id of the Claude session this command runs in, so that the Stop hook (fc_autoarm.py) wakes that one and no other.
    Claude Code gives it to its Bash tool; a command typed in a plain terminal has none and changes nothing."""
    if os.environ.get("FM_SUPERVISION_ACTOR"):
        return      # the supervision host's session acts for firstboat and is not it
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if re.fullmatch(r"[A-Za-z0-9._-]{1,100}", session) and session != claimed_session():
        with contextlib.suppress(OSError):
            write_text(session_path(), json.dumps({"session": session, "time": stamp()}) + "\n")


def state_path():
    return os.path.join(home(), "state.json")


def retry_permission(action, seconds=2.0):
    """Windows refuses a rename or a remove while another process has the file open: try again for a moment."""
    deadline = time.time() + seconds
    while True:
        try:
            return action()
        except PermissionError:
            if time.time() >= deadline:
                raise
            time.sleep(0.02)


def write_text(path, text):
    """UTF-8, \\n endings, a temp file beside it and one rename."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), time.monotonic_ns())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        retry_permission(lambda: os.replace(tmp, path))
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def read_text(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        return handle.read()


LOCK_WAIT = 15.0
LOCK_STALE = 30.0


@contextlib.contextmanager
def locked(path, wait=LOCK_WAIT, stale=LOCK_STALE):
    """Hold <path>.lock (an exclusive create). A lock older than `stale` belongs to a dead process and is taken over."""
    lock = path + ".lock"
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    mine = "%d %d" % (os.getpid(), time.monotonic_ns())
    deadline = time.time() + wait
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            try:
                age = time.time() - os.path.getmtime(lock)
            except OSError:
                age = 0
            if age > stale:
                aside = "%s.stale.%s" % (lock, mine.replace(" ", "."))
                with contextlib.suppress(OSError):
                    os.rename(lock, aside)
                    if time.time() - os.path.getmtime(aside) <= stale:
                        os.rename(aside, lock)   # another process had just replaced it: give it back
                    else:
                        os.remove(aside)
                        continue
            if time.time() >= deadline:
                raise FirstboatError(LOCK_BUSY, "%s is held by another firstboat script; nothing was changed, run it again" % path)
            time.sleep(0.03)
            continue
        with os.fdopen(handle, "w") as out:
            out.write(mine)
        break

    def still_mine():
        """Raise when this process slept so long that another one took the lock: what it read before is old."""
        try:
            held = retry_permission(lambda: read_text(lock)) == mine
        except OSError:
            held = False
        if not held:
            raise FirstboatError(LOCK_BUSY, "this call lost its hold on %s, perhaps because the computer slept; nothing was changed, run it again" % path)

    try:
        yield still_mine
    finally:
        with contextlib.suppress(OSError):
            if retry_permission(lambda: read_text(lock)) == mine:
                retry_permission(lambda: os.remove(lock))


@contextlib.contextmanager
def boat_lock(name, wait=60.0, what="a message"):
    """Hold the lock of one boat's input line: two texts typed into one Claude at the same moment would be glued together.
    The system's own file lock, so it goes with a process that dies, also in the middle of a long tell; it holds between threads
    of one process too, because every call opens the file anew."""
    path = os.path.join(folder("locks"), "input-%s.lock" % name)
    handle = open(path, "a+b")
    try:
        deadline = time.time() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() >= deadline:
                    raise FirstboatError(LOCK_BUSY, "another message is being typed into %s right now, so %s was not sent; "
                                         "try again in a moment" % (name, what), told=False)
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def empty_state():
    return {"version": 1, "settings": dict(DEFAULT_SETTINGS), "projects": {}, "boats": [], "tasks": [], "decisions": []}


def load():
    """The state; a missing file is a fresh start, a damaged one is refused."""
    path = state_path()
    try:
        text = retry_permission(lambda: read_text(path))
    except FileNotFoundError:
        if os.path.exists(path + ".bak"):
            raise StateError("%s is gone but %s.bak is there: copy it back, or boats may run uncounted" % (path, path))
        return empty_state()
    except UnicodeDecodeError:
        raise StateError("%s is not UTF-8; the last good state is %s.bak" % (path, path))
    try:
        state = json.loads(text)
    except ValueError as error:
        raise StateError("%s cannot be read (%s); the last good state is %s.bak" % (path, error, path))
    if (not isinstance(state, dict) or state.get("version") != 1 or not isinstance(state.get("projects"), dict)
            or not isinstance(state.get("settings"), dict)
            or any(not isinstance(state.get(key), list) or any(not isinstance(row, dict) for row in state[key]) for key in LISTS)):
        raise StateError("%s does not have the shape of a firstboat state; the last good state is %s.bak" % (path, path))
    state["settings"] = dict(DEFAULT_SETTINGS, **state["settings"])
    return state


@contextlib.contextmanager
def change():
    """Read, change and write the state under its lock. An exception inside writes nothing."""
    path = state_path()
    with locked(path) as still_mine:
        state = load()
        yield state
        still_mine()
        if os.path.exists(path):
            write_text(path + ".bak", read_text(path))
        write_text(path, json.dumps(state, ensure_ascii=False, indent=1) + "\n")


NIGHT_ON = ("giving", "on", "taking")   # the states of state["night"] in which the night boat holds the crew


def night_row(state=None):
    """state["night"] while a night is given and not yet taken back, else None."""
    row = (state if state is not None else load()).get("night")
    return row if isinstance(row, dict) and row.get("status") in NIGHT_ON else None


def refuse_at_night(command):
    """The lock of the laptop: a command that acts on a boat, a project or a task refuses while the night boat is on duty.
    It reads the state file (and never writes it), so every acting script can call it first."""
    row = night_row()
    if row:
        raise FirstboatError(REFUSED, "%s is refused: the night boat is on duty since %s (night %s). Take the work back first: "
                             "python fb_night.py take (the user types /ahoy)" % (command, row.get("since", "?"), row.get("date", "?")),
                             night=row.get("status"))


def second_session():
    """firstmate's diagnostic when another live firstboat session holds this home's session lock, else None. Takes nothing.
    A window the owner opened, or any process that is under no Claude, is no second session."""
    import fc_lease_lib
    import fc_session_lock
    if fc_lease_lib.branch_of_this_home():
        return None     # the supervision host's session works for the session that holds the lock
    owner = fc_session_lock.fm_session_lock_foreign_owner_live(home())
    return fc_session_lock.live_owner_text(home(), owner) if owner else None


def refuse_second_session(command):
    """A second firstboat session on the same home is read-only: its acting commands refuse, the board, help and cost work."""
    text = second_session()
    if text:
        raise FirstboatError(REFUSED, "%s is refused: %s" % (command, text))


def take_session_lock(command):
    """This session becomes the one firstboat of this home (fc_session_lock.py), or the command refuses with the diagnostic."""
    import fc_session_lock
    done, text = fc_session_lock.fm_lock_acquire(home())
    if not done:
        raise FirstboatError(REFUSED, "%s is refused: %s" % (command, text))


def log_event(record):
    """Append one scrubbed JSON line to events.log."""
    path = os.path.join(folder(""), "events.log")
    line = json.dumps(scrub_value(dict({"time": stamp()}, **record)), ensure_ascii=True)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")


# ---------------------------------------------------------------- small helpers

CHANGED_BY_GIT_BASH = re.compile(r"(?i)[a-z]:[/\\](?:[^/\\:\n]{1,60}[/\\]){0,8}Git[/\\]")


def own_words(label, text):
    """A text given as an argument, with \\n line ends. Refused when it is empty, no valid text, or was changed on the way:
    Git Bash turns an argument that starts with / into a path below its own folder."""
    if not text.strip():
        raise FirstboatError(BAD_INPUT, "%s is empty" % label)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise FirstboatError(BAD_INPUT, "%s holds characters that are not valid text" % label)
    if CHANGED_BY_GIT_BASH.match(text):
        raise FirstboatError(BAD_INPUT, "%s starts with a folder of Git: Git Bash changed a text that began with /. Run the command again with "
                                        "MSYS_NO_PATHCONV=1 in front and every path as C:/..., or begin the text with a word" % label)
    return text.replace("\r\n", "\n")


SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def check_slug(slug):
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        raise FirstboatError(BAD_INPUT, "a task name is 1 to 40 of a-z, 0-9 and -, starting with a letter or digit: %r" % (slug,))
    return slug


def find_task(state, slug):
    for task in state["tasks"]:
        if task["slug"] == slug:
            return task
    raise FirstboatError(BAD_INPUT, "no task named %s" % slug)


def find_boat(state, name):
    """The newest boat of that name that is not over."""
    for boat in reversed(state["boats"]):
        if boat["name"] == name and boat["state"] not in ("deleted", "gone"):
            return boat
    raise FirstboatError(REFUSED, "%s is not a boat this skill started (or it is already deleted); it is left alone" % name)


def task_boat(state, slug):
    """The boat that holds this task and is not over, or None."""
    for boat in reversed(state["boats"]):
        if boat.get("task") == slug and boat["state"] not in ("deleted", "gone"):
            return boat
    return None


def unfetched(boat):
    """Work was sent to this boat, and nothing proves that all of it is here: never fetched, or changed perhaps since."""
    work = boat.get("work")
    return bool(work) and not (work.get("fetched_at") and work.get("clean_at_stop") is True)


def add_history(task, line):
    task.setdefault("history", []).append("%s %s" % (stamp(), scrub(" ".join(str(line).split()))))


def stamp(when=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when))


def git(repo, *args, timeout=300, check=True):
    """Run git in repo without prompts, hooks or replace refs (they show other files under a commit's name). Returns stripped stdout, or the CompletedProcess with check=False."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", LC_ALL="C")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    command = ["git", "-c", "core.hooksPath=" + os.devnull, "-C", repo] + list(args)
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, env=env,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise FirstboatError(BAD_INPUT, "git is not installed, or the folder is missing: %s" % repo)
    except subprocess.TimeoutExpired:
        raise FirstboatError(BAD_INPUT, "git %s took longer than %d s" % (args[0], timeout))
    if not check:
        return done
    if done.returncode != 0:
        raise FirstboatError(BAD_INPUT, "git %s failed in %s: %s" % (args[0], repo, scrub(done.stderr.strip())[-600:]))
    return done.stdout.strip()
