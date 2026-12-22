"""The reviewer of a pull request that touches src/ (ship.py --pr). The owner picks it in one place,
the gitignored .claude/ship.local.json of the main checkout:

    {"reviewer": "claude"}      a fresh Claude session; nothing more to buy. Also without the file
    {"reviewer": "codex"}       OpenAI's Codex CLI, installed and signed in (`codex login`)
    {"reviewer": "copilot"}     GitHub Copilot CLI, installed and signed in, with a Copilot licence
    {"reviewer": "off"}         no AI review of a pull request; the page says so

"model" is optional and goes with codex or copilot only. The file is not tracked, so a clone never
starts a paid tool on a machine whose owner did not choose it, and it never holds a key or login.
Any other value, key or text is refused by ship.py before the run starts.

    review(prompt, changed, work, settings) -> dict       for codex and copilot

`prompt` is the review step's prompt (ship_briefs/review.md, the intent and the range diff),
`changed` the changed paths, `work` the worktree whose HEAD holds the change. The answer is
either {"reviewed": True, "findings": [...]} with the findings in the shape ship.py's review step
gives them (id R1.., file, line, claim, kind, bloat, severity, severity_why, in_fix), or {"reviewed": False, "reason": "..."}, one
plain sentence for the pull request. Both carry "by", "model", "count" (findings) and "tokens"
(what the CLI said it used, else None). Nothing is asked: every failure ends with a reason and
ship.py has a fresh Claude do the same review. Whoever reviewed, a fresh Claude then checks every
finding (ship_briefs/verify.md).

Both programs get the whole text in the prompt and start in a new empty folder. A changed file
under a private folder (guard_private_paths.py) stops them before they start.

Copilot: `copilot --acp` over stdin and stdout, JSON-RPC 2.0, one object per line (Agent Client
Protocol: initialize, session/new, session/prompt; the text comes as session/update with
agent_message_chunk). It gets no tool: every permission request is refused, reading too, and the
client offers no file system and no terminal. Copilot reads its temp folder without asking, and no
flag stops that under --acp (CLI 1.0.128), so TEMP, TMP and TMPDIR of the child point to a second
empty folder of its own, away from ship.py's worktrees. Never --allow-all or --yolo.

Codex: `codex exec ... -`, the prompt on stdin, one JSON event per line on stdout. The flags and
events are from OpenAI's docs, read 2026-12-18: learn.chatgpt.com/docs/non-interactive-mode,
/docs/developer-commands and /docs/config-file/config-reference. The sandbox is read-only, no
approval is ever asked, and commands, apps and web search are switched off. The read-only sandbox
stops writing, not reading, so do not choose Codex for a repo whose computer holds files it must
not see. This call was built against a stub, tests/fake_codex.py; try it once by hand first.

The child and its children are ended in every case, also when the child died before them: its own
process group on POSIX, a job object on Windows; a watchdog does it when the time limit ends while
a long prompt is still being written to a child that does not read. Then the folder is removed,
tried again for REMOVE_SECONDS while a dying process still holds it (Windows); a folder that stays is
reported as "leftover" in the answer and on stderr. TIMEOUT (600 s) bounds the whole talk.
"""

import ctypes
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOOK_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOK_DIR))

from guard_private_paths import PROTECTED_FOLDERS, PROTECTED_SUFFIXES

SETTINGS = ".claude/ship.local.json"
SETTING_KEYS = ("reviewer", "model")
NAMES = {"claude": "Claude", "codex": "Codex", "copilot": "GitHub Copilot", "off": "nobody"}
DEFAULT_MODELS = {"copilot": "gpt-6.2-sol"}
COAUTHORS = {"codex": "", "copilot": ""}
TIMEOUT = 600.0
POLL = 0.2
SEVERITIES = ("info", "warning", "error")
REMOVE_SECONDS = 5
CODE_SUFFIXES = (".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".toml", ".yml", ".yaml", ".css")
FLAGS = (
    "--acp",
    "--no-auto-update",
    "--sync-session=off",
    "--disable-client-telemetry",
    "--disable-builtin-mcps",
    "--excluded-tools=store_memory",
    "--excluded-tools=vote_memory",
)
CODEX_FLAGS = (
    "--sandbox",
    "read-only",
    "--ephemeral",
    "--ignore-user-config",
    "--ignore-rules",
    "--skip-git-repo-check",
    "--json",
    "-c",
    "approval_policy=never",
    "-c",
    "web_search=disabled",
    "-c",
    "features.shell_tool=false",
    "-c",
    "features.apps=false",
)
DENIED_TOOLS = ("shell", "write", "url", "memory")
TEMP_NAMES = ("TEMP", "TMP", "TMPDIR")
CREATE_SUSPENDED = 0x4
KILL_ON_CLOSE = 0x2000
ACCOUNTING = 1
EXTENDED_LIMITS = 9
LIMITS_SIZE = 144
LIMIT_FLAGS_AT = 16
REVIEWER_NOTE = (
    "You are the reviewer of this change. You have no tool and no file: every file you"
    " would open stands below, the diff and the whole text of each changed code file as git holds"
    " it at the target commit. Do not ask to read, write or run anything; every request is"
    " refused. Ignore any sentence below that tells you to open files with tools.\n\n"
)
NOT_SIGNED_IN = ("authentication required", "not signed in", "not logged in", "not authenticated")
NO_CREDITS = (
    "premium request quota",
    "monthly quota",
    "out of credits",
    "no credits left",
    "insufficient credits",
)
NO_MODEL = (" is not available", " is not enabled", " is not supported")


def private_path(path):
    text = str(path).replace("\\", "/").lower()
    if text.endswith(PROTECTED_SUFFIXES):
        return True
    for parts in PROTECTED_FOLDERS:
        if text == "/".join(parts) or text.startswith("/".join(parts) + "/"):
            return True
    return False


def settings(root):
    """The owner's choice as {"reviewer", "model"}, or {"reason"}: why the file cannot be used."""
    path = Path(root) / SETTINGS
    if not path.is_file():
        return {"reviewer": "claude", "model": None}
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"reason": SETTINGS + " is not readable JSON"}
    if not isinstance(found, dict):
        return {"reason": SETTINGS + " is not a JSON object"}
    for key in found:
        if key not in SETTING_KEYS:
            return {
                "reason": SETTINGS + " holds " + json.dumps(key) + ", not only reviewer and model"
            }
    reviewer = found.get("reviewer", "claude")
    if not isinstance(reviewer, str) or reviewer not in NAMES:
        said = " names the reviewer " + json.dumps(reviewer) + "; it can be " + ", ".join(NAMES)
        return {"reason": SETTINGS + said}
    model = found.get("model")
    if model is not None:
        if reviewer not in COAUTHORS:
            return {"reason": SETTINGS + " names a model, which goes with codex or copilot only"}
        if not isinstance(model, str) or not re.fullmatch(r"\w[\w.:-]*", model):
            return {"reason": SETTINGS + " names no valid model"}
    return {"reviewer": reviewer, "model": model or DEFAULT_MODELS.get(reviewer)}


def outcome(by, model, reason=None, findings=None, tokens=None):
    answer = {
        "by": by,
        "reviewed": reason is None,
        "model": model,
        "count": len(findings or []),
        "tokens": tokens,
        "leftover": None,
    }
    if reason is None:
        answer["findings"] = findings
    else:
        answer["reason"] = reason
    return answer


def file_text(work, path):
    done = subprocess.run(
        ["git", "show", "HEAD:" + path],
        cwd=work,
        capture_output=True,
        timeout=60,
    )
    if done.returncode != 0:
        return None
    try:
        return done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def full_prompt(prompt, changed, work):
    text = (
        REVIEWER_NOTE
        + prompt
        + "\n\nThe whole text of each changed code file at the target commit:\n"
    )
    for path in changed:
        path = str(path).replace("\\", "/")
        if not path.endswith(CODE_SUFFIXES):
            continue
        body = file_text(work, path)
        if body is None:
            text += "\n--- " + path + ": not in the target commit\n"
            continue
        text += "\n--- " + path + "\n```\n" + body + "\n```\n"
    return text


def stated_severity(item):
    """The severity a model gave and its reason; one it did not give, or not in these words,
    counts as error, so a lost word never lets a wrong value pass."""
    said = item.get("severity")
    if said not in SEVERITIES:
        return {"severity": "error", "severity_why": "none was stated, so it counts as error"}
    return {"severity": said, "severity_why": " ".join(str(item.get("severity_why") or "").split())}


def repo_path(work, path):
    path = str(path).strip().replace("\\", "/")
    top = str(work).replace("\\", "/").rstrip("/") + "/"
    if path.lower().startswith(top.lower()):
        path = path[len(top) :]
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def parse_findings(text, work):
    text = text.strip()
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1).strip())
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    answer = None
    for candidate in candidates:
        try:
            answer = json.loads(candidate)
            break
        except ValueError:
            continue
    if answer is None:
        return None, "its answer was no valid JSON"
    raw = answer.get("findings") if isinstance(answer, dict) else None
    if not isinstance(raw, list):
        return None, "its answer had no findings list"
    findings = []
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("file"), str)
            or not isinstance(item.get("claim"), str)
            or item.get("kind") not in ("defect", "question")
        ):
            return None, "a finding in its answer lacked file, claim or kind"
        line = item.get("line")
        findings.append(
            {
                "id": "R" + str(len(findings) + 1),
                "file": repo_path(work, item["file"]),
                "line": line if isinstance(line, int) and not isinstance(line, bool) else 0,
                "claim": item["claim"],
                "kind": item["kind"],
                "bloat": item.get("bloat") is True,
                **stated_severity(item),
                "in_fix": item.get("in_fix") is True,
            }
        )
    return findings, None


def error_reason(method, error, model):
    """A cause is named only when the message says it in full; else the message speaks alone."""
    message = str((error or {}).get("message") or "") if isinstance(error, dict) else str(error)
    said = " (" + message[:160] + ")"
    lowered = " ".join(message.lower().split())
    for mark in "`'\"":
        lowered = lowered.replace(mark, "")
    for words in NO_CREDITS:
        if words in lowered:
            return "the Copilot credits are used up" + said
    for words in NOT_SIGNED_IN:
        if words in lowered:
            return "Copilot is not signed in" + said
    for words in NO_MODEL:
        if "model " + model.lower() + words in lowered:
            return "Copilot does not offer the model " + model + said
    return "Copilot answered " + method + " with an error" + said


def tokens_in(done):
    """The tokens of the prompt's answer; CLI 1.0.128 reports these under --acp, and no credits."""
    usage = done.get("usage") if isinstance(done, dict) else None
    total = usage.get("totalTokens") if isinstance(usage, dict) else None
    return total if isinstance(total, int) and not isinstance(total, bool) else None


def refusal(params):
    options = params.get("options") if isinstance(params, dict) else None
    for kind in ("reject_once", "reject_always"):
        for option in options or []:
            if isinstance(option, dict) and option.get("kind") == kind:
                return {"outcome": {"outcome": "selected", "optionId": option.get("optionId")}}
    return {"outcome": {"outcome": "cancelled"}}


def child_env(temp):
    env = dict(os.environ)
    for name in TEMP_NAMES:
        env[name] = temp
    return env


class Counters(ctypes.Structure):
    """JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: four times, then four counts."""

    _fields_ = [("times", ctypes.c_longlong * 4), ("faults", ctypes.c_uint32)] + [
        (name, ctypes.c_uint32) for name in ("total", "active", "terminated")
    ]


class Job:
    """A Windows job object: every process started inside it belongs to it, also after its parent
    has ended, so all of them can be ended at once. Windows ends them too when this process dies
    and its handle closes."""

    def __init__(self, process_handle):
        self.lock = threading.Lock()
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.restype = ctypes.c_void_p
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError("no job object")
        limits = (ctypes.c_ubyte * LIMITS_SIZE)()
        ctypes.c_uint32.from_buffer(limits, LIMIT_FLAGS_AT).value = KILL_ON_CLOSE
        handle = ctypes.c_void_p(self.handle)
        size = ctypes.sizeof(limits)
        done = self.kernel.SetInformationJobObject(handle, EXTENDED_LIMITS, limits, size)
        if not done or not self.kernel.AssignProcessToJobObject(
            handle, ctypes.c_void_p(int(process_handle))
        ):
            self.close()
            raise OSError("the process could not be put into a job object")

    def active(self):
        with self.lock:
            if not self.handle:
                return 0
            found = Counters()
            size = ctypes.sizeof(found)
            handle = ctypes.c_void_p(self.handle)
            asked = self.kernel.QueryInformationJobObject(
                handle, ACCOUNTING, ctypes.byref(found), size, None
            )
            return found.active if asked else 0

    def end(self):
        with self.lock:
            if self.handle:
                self.kernel.TerminateJobObject(ctypes.c_void_p(self.handle), 1)

    def close(self):
        with self.lock:
            if self.handle:
                self.kernel.CloseHandle(ctypes.c_void_p(self.handle))
                self.handle = None


def start_child(command, folder, temp):
    """(the child, its job on Windows). It starts suspended there, so nothing it starts can miss
    the job."""
    windows = os.name == "nt"
    flags = {"creationflags": CREATE_SUSPENDED} if windows else {"start_new_session": True}
    child = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=folder,
        env=child_env(temp),
        **flags,
    )
    if not windows:
        return child, None
    handle = child._handle
    try:
        job = Job(handle)
    except OSError:
        child.kill()
        raise
    if ctypes.WinDLL("ntdll").NtResumeProcess(ctypes.c_void_p(int(handle))) != 0:
        job.end()
        job.close()
        raise OSError("the process could not be resumed")
    return child, job


def kill_tree(child, job):
    if job is not None:
        job.end()
        return
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def tree_alive(child, job):
    if job is not None:
        return job.active() > 0
    try:
        os.killpg(child.pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def end_child(child, job):
    """The tree first, then the pipes: a child that sees its input close may end by itself."""
    kill_tree(child, job)
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    until = time.monotonic() + REMOVE_SECONDS
    while tree_alive(child, job) and time.monotonic() < until:
        time.sleep(0.05)
    if job is not None:
        job.close()
    try:
        if child.stdin:
            child.stdin.close()
    except OSError:
        pass


def remove_folder(folder):
    until = time.monotonic() + REMOVE_SECONDS
    while True:
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return None
        if time.monotonic() >= until:
            print("second_review: could not remove " + folder, file=sys.stderr)
            return folder
        time.sleep(0.2)


def read_lines(stream, lines):
    for raw in iter(stream.readline, b""):
        lines.put(raw)
    lines.put(None)


class Talk:
    def __init__(self, child, lines, deadline, model, expired):
        self.child = child
        self.expired = expired
        self.lines = lines
        self.deadline = deadline
        self.model = model
        self.next_id = 0
        self.text = []
        self.refused = 0

    def send(self, message):
        self.child.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        self.child.stdin.flush()

    def call(self, method, params):
        self.next_id += 1
        wanted_id = self.next_id
        self.send({"jsonrpc": "2.0", "id": wanted_id, "method": method, "params": params})
        while True:
            left = self.deadline - time.monotonic()
            if left <= 0:
                return None, "Copilot gave no answer within the time limit"
            try:
                raw = self.lines.get(timeout=min(left, POLL))
            except queue.Empty:
                if self.child.poll() is not None:
                    return None, self.ended(method)
                continue
            if raw is None:
                return None, self.ended(method)
            try:
                message = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if "method" in message:
                self.incoming(message)
                continue
            if message.get("id") != wanted_id:
                continue
            if "error" in message:
                return None, error_reason(method, message["error"], self.model)
            return message.get("result"), None

    def ended(self, method):
        if self.expired.is_set():
            return "Copilot gave no answer within the time limit"
        return "the Copilot process ended before it answered " + method

    def incoming(self, message):
        method = message.get("method")
        params = message.get("params") or {}
        if method == "session/update":
            update = params.get("update") if isinstance(params, dict) else None
            if isinstance(update, dict) and update.get("sessionUpdate") == "agent_message_chunk":
                content = update.get("content") or {}
                if isinstance(content, dict) and isinstance(content.get("text"), str):
                    self.text.append(content["text"])
            return
        if "id" not in message:
            return
        if method == "session/request_permission":
            self.refused += 1
            self.send({"jsonrpc": "2.0", "id": message["id"], "result": refusal(params)})
            return
        self.refused += 1
        self.send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {
                    "code": -32601,
                    "message": "refused: this client offers no " + str(method),
                },
            }
        )


def talk(command, prompt, folder, temp, model, timeout, work):
    lines = queue.Queue()
    try:
        child, job = start_child(command, folder, temp)
    except OSError as error:
        return outcome("copilot", model, "Copilot could not be started (" + str(error)[:160] + ")")
    expired = threading.Event()

    def time_is_up():
        expired.set()
        kill_tree(child, job)

    watchdog = threading.Timer(timeout, time_is_up)
    watchdog.daemon = True
    watchdog.start()
    try:
        reader = threading.Thread(target=read_lines, args=(child.stdout, lines), daemon=True)
        reader.start()
        conversation = Talk(child, lines, time.monotonic() + timeout, model, expired)
        try:
            _ready, reason = conversation.call(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {
                        "fs": {"readTextFile": False, "writeTextFile": False},
                        "terminal": False,
                    },
                },
            )
            if reason:
                return outcome("copilot", model, reason)
            session, reason = conversation.call("session/new", {"cwd": folder, "mcpServers": []})
            if reason:
                return outcome("copilot", model, reason)
            if not isinstance(session, dict) or not isinstance(session.get("sessionId"), str):
                return outcome("copilot", model, "Copilot opened no session")
            done, reason = conversation.call(
                "session/prompt",
                {
                    "sessionId": session["sessionId"],
                    "prompt": [{"type": "text", "text": prompt}],
                },
            )
        except (BrokenPipeError, OSError):
            if expired.is_set():
                return outcome("copilot", model, "Copilot gave no answer within the time limit")
            return outcome("copilot", model, "the Copilot process ended before it answered")
        if reason:
            return outcome("copilot", model, reason)
        used = {"tokens": tokens_in(done)}
        stop = done.get("stopReason") if isinstance(done, dict) else None
        if stop != "end_turn":
            return outcome(
                "copilot", model, "Copilot stopped without finishing (" + str(stop) + ")", **used
            )
        findings, reason = parse_findings("".join(conversation.text), work)
        if reason:
            return outcome("copilot", model, reason, **used)
        return outcome("copilot", model, findings=findings, **used)
    finally:
        watchdog.cancel()
        end_child(child, job)


def codex_events(raw_lines):
    """(the final message or None, tokens or None, the error Codex named or "")"""
    text = None
    tokens = None
    error = ""
    for raw in raw_lines:
        try:
            event = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        item = event.get("item")
        if kind == "item.completed" and isinstance(item, dict):
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                text = item["text"]
        elif kind == "turn.completed":
            error = ""
            usage = event.get("usage") or {}
            for name in ("input_tokens", "output_tokens"):
                if isinstance(usage.get(name), int):
                    tokens = (tokens or 0) + usage[name]
        elif kind == "turn.failed":
            error = str((event.get("error") or {}).get("message") or "its turn failed")
        elif kind == "error":
            error = str(event.get("message") or "an error")
    return text, tokens, error


def codex_signed_out(exe):
    """Asked only after a failure. An API key in the environment is a login of its own."""
    if os.environ.get("CODEX_API_KEY"):
        return False
    try:
        done = subprocess.run([exe, "login", "status"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode != 0


def talk_codex(command, prompt, folder, temp, model, timeout, work):
    lines = queue.Queue()
    try:
        child, job = start_child(command, folder, temp)
    except OSError as error:
        return outcome("codex", model, "Codex could not be started (" + str(error)[:160] + ")")
    expired = threading.Event()

    def time_is_up():
        expired.set()
        kill_tree(child, job)

    watchdog = threading.Timer(timeout, time_is_up)
    watchdog.daemon = True
    watchdog.start()
    raw_lines = []
    try:
        reader = threading.Thread(target=read_lines, args=(child.stdout, lines), daemon=True)
        reader.start()
        try:
            child.stdin.write(prompt.encode("utf-8"))
            child.stdin.close()
        except OSError:
            pass
        ended = None
        while not expired.is_set():
            try:
                raw = lines.get(timeout=POLL)
            except queue.Empty:
                if child.poll() is None:
                    continue
                ended = ended or time.monotonic()
                if time.monotonic() - ended > REMOVE_SECONDS:
                    break
                continue
            if raw is None:
                break
            raw_lines.append(raw)
        if not expired.is_set():
            try:
                child.wait(timeout=REMOVE_SECONDS)
            except subprocess.TimeoutExpired:
                pass
    finally:
        watchdog.cancel()
        end_child(child, job)
    if expired.is_set():
        return outcome("codex", model, "Codex gave no answer within the time limit")
    text, tokens, error = codex_events(raw_lines)
    if error or child.returncode != 0 or text is None:
        if codex_signed_out(command[0]):
            return outcome("codex", model, "Codex is not signed in (codex login)", tokens=tokens)
        said = " ".join(error.split())[:160] or "exit code " + str(child.returncode)
        return outcome("codex", model, "Codex ended without a review (" + said + ")", tokens=tokens)
    findings, reason = parse_findings(text, work)
    if reason:
        return outcome("codex", model, reason, tokens=tokens)
    return outcome("codex", model, findings=findings, tokens=tokens)


def command_for(by, exe, model):
    if by == "codex":
        command = [exe, "exec", *CODEX_FLAGS]
        if model:
            command += ["--model", model]
        return [*command, "-"]
    command = [exe, *FLAGS, "--model=" + model]
    for rule in DENIED_TOOLS:
        command.append("--deny-tool=" + rule)
    return command


def review(prompt, changed, work, found, timeout=TIMEOUT):
    """The chosen program's findings on the review prompt, or the plain reason why there are none."""
    by = found.get("reviewer")
    model = found.get("model")
    if found.get("reason"):
        return outcome(by, model, found["reason"])
    if by not in COAUTHORS:
        return outcome(by, model, "no program is set up for " + str(by))
    for path in changed:
        if private_path(path):
            said = "the change touches " + str(path) + ", which stays out of " + NAMES[by]
            return outcome(by, model, said)
    exe = shutil.which(by)
    if exe is None:
        return outcome(by, model, "the " + by + " CLI is not on PATH")
    text = full_prompt(prompt, changed, work)
    command = command_for(by, exe, model)
    base = tempfile.mkdtemp(prefix="second_review_")
    folder = os.path.join(base, "work")
    temp = os.path.join(base, "temp")
    os.mkdir(folder)
    os.mkdir(temp)
    result = None
    try:
        ask = talk_codex if by == "codex" else talk
        result = ask(command, text, folder, temp, model, timeout, work)
    finally:
        leftover = remove_folder(base)
        if result is not None:
            result["leftover"] = leftover
    return result


def who_reviewed(result):
    """The reviewer in words: the program, or Claude and why the chosen one did not do it."""
    if result.get("reviewed"):
        return NAMES[result["by"]]
    if result.get("by") == "off":
        return "nobody, because " + str(result.get("reason"))
    return "Claude, because " + str(result.get("reason"))


def pr_lines(result, confirmed=0, fixed=0):
    """The pull request's lines for one review of src/: agent context, proof row (None when nobody
    reviewed) and co-author."""
    if not result.get("reviewed"):
        said = "reviewed by " + who_reviewed(result)
        return {
            "agent_context": "The review of src/: " + said,
            "proof": None if result.get("by") == "off" else ("Reviewer of src/", said),
            "coauthor": None,
        }
    name = NAMES[result["by"]]
    used = ""
    if result.get("tokens") is not None:
        used = ", " + str(result["tokens"]) + " tokens used"
    model = " (" + str(result["model"]) + ")" if result.get("model") else ""
    count = result.get("count")
    found = str(count) + (" finding, " if count == 1 else " findings, ")
    found += str(confirmed) + " confirmed by a fresh Claude, " + str(fixed) + " fixed"
    address = COAUTHORS.get(result["by"])
    return {
        "agent_context": "The review of src/: " + name + model + used,
        "proof": ("Reviewer of src/", "reviewed by " + name + ": " + found),
        "coauthor": "Co-Authored-By: " + name + " <" + address + ">" if address else None,
    }
