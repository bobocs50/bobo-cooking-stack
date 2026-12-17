#!/usr/bin/env python3
"""fb_fake_copilot.py - a stand-in for `copilot --acp`, for the tests of fb_copilot.py. It calls nobody and needs no login.

It speaks the part of ACP (JSON-RPC 2.0, one object per line on stdin and stdout) that Copilot CLI 1.0.128 speaks:
initialize (with _meta.steering.supported and agentCapabilities.loadSession), session/new, session/load (replays the old
conversation), session/prompt, _session/steering, session/cancel, and the github.com/copilot/sessionEvent notifications
assistant.turn_start, assistant.idle and session.idle when the client subscribed to them. It sends
session/request_permission and elicitation/create to the client the way Copilot does.

Its memory is $FAKE_COPILOT_DIR (default ~/.fake_copilot): sessions/<id>.json and copilot.log, one JSON line per event:
{"event": "start", "argv", "pid", "cwd"}, "init", "new", "load", "prompt" (with its text), "steer" (with its text),
"permission" (kind, paths, the option chosen), "elicitation" (the reply), "child" (pid), "done" (stop reason).
Files in that folder change it: no-login (session/new and session/load answer "Authentication required"),
no-steering (initialize does not offer steering), no-load (no loadSession), no-models (no "models" in the answers),
exec (an allowed "run" command is really run in Copilot's folder, as Copilot does; logged as "ran" with its exit code).

Models, as ACP has them: session/new answers with models {currentModelId, availableModels}; the current one is the --model of the
command line (else "auto"). A session keeps its model: session/load answers with the model it had, whatever --model says now;
session/set_model changes it (logged as "set_model"). Each "prompt" line in the log names the session's model.

Every line of a prompt may be a command; any other line is only logged:
  say TEXT              a chunk of agent text           ask QUESTION | a, b   a form question with these choices
  askbool QUESTION      a yes/no question               askform               a question with two fields, name and count
  read PATH             a read permission request       write PATH TEXT       an edit request; writes the file when allowed
  peek PATH             a read the way the real one does it: inside the folder, an --add-dir folder or the system temp
                        folder (from TEMP/TMP/TMPDIR, as Copilot 1.0.127 does under --acp, whatever --disallow-temp-dir says)
                        it reads WITHOUT asking (logged as "silent"); elsewhere it asks
  run COMMAND           an execute request              fetch URL             a fetch request
  steer-wait [SECONDS]  waits for a steering message    sleep SECONDS         sleeps
  child                 starts a child that sleeps      die [CODE]            exits at once
  background SECONDS    after the prompt's answer: a turn of its own that ends after SECONDS
Each turn ends with the text "STATUS: fake done" unless a line says nostatus.

Like Copilot 1.0.127 on the laptop: a request the client answers with reject_once ENDS THE TURN, with only the text
"Info: Operation cancelled by user" and stopReason end_turn (the file go-on makes it carry on instead, for the tests of the rules).
A shell command named by a --deny-tool=shell(...) rule is refused without any request, and the turn goes on. With
--max-ai-credits each turn says "Info: Session limits: 21.85/30 AI credits used." With the file stubborn, a prompt that says a
request "was refused by the rules of this task" makes it try the refused line again.
"""

import json
import os
import re
import subprocess
import sys
import threading
import tempfile
import time
import uuid

HOME = os.environ.get("FAKE_COPILOT_DIR") or os.path.join(os.path.expanduser("~"), ".fake_copilot")
OUT_LOCK = threading.Lock()
STATE = {"events": [], "running": None, "steer": [], "next": 1000, "waiting": {}, "lock": threading.Lock()}


def flag(name):
    return os.path.exists(os.path.join(HOME, name))


def log(**record):
    os.makedirs(HOME, exist_ok=True)
    with open(os.path.join(HOME, "copilot.log"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def send(message):
    data = json.dumps(message) + "\n"
    with OUT_LOCK:
        sys.stdout.write(data)
        sys.stdout.flush()


def notify(method, params):
    send({"jsonrpc": "2.0", "method": method, "params": params})


def event(session, kind, **data):
    if kind in STATE["events"]:
        notify("github.com/copilot/sessionEvent", {"sessionId": session, "type": kind, "data": data})


def say(session, text):
    notify("session/update", {"sessionId": session, "update": {"sessionUpdate": "agent_message_chunk",
                                                                 "content": {"type": "text", "text": text}}})
    remember(session, text)


def remember(session, text):
    path = os.path.join(HOME, "sessions", session + ".json")
    with STATE["lock"]:
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            data = {"history": []}
        data["history"].append(text)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)


def ask_client(method, params, timeout=600):
    """Send a request to the client and wait for its answer."""
    with STATE["lock"]:
        ident = STATE["next"]
        STATE["next"] += 1
        box = {"event": threading.Event()}
        STATE["waiting"][ident] = box
    send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
    box["event"].wait(timeout)
    return box.get("result"), box.get("error")


AVAILABLE = ("claude-sonnet-5.5", "claude-opus-5.5", "gpt-5.2", "auto")


def flag_model():
    found = [arg.split("=", 1)[1] for arg in sys.argv[1:] if arg.startswith("--model=")]
    return found[-1] if found else "auto"


def session_data(session):
    try:
        with open(os.path.join(HOME, "sessions", session + ".json"), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {"history": []}


def set_session(session, **fields):
    with STATE["lock"]:
        data = session_data(session)
        data.update(fields)
        with open(os.path.join(HOME, "sessions", session + ".json"), "w", encoding="utf-8") as handle:
            json.dump(data, handle)


def models_of(session):
    return {"currentModelId": session_data(session).get("model") or flag_model(),
            "availableModels": [{"modelId": one, "name": one} for one in AVAILABLE]}


OPTIONS = [{"optionId": "allow-once", "name": "Yes", "kind": "allow_once"},
           {"optionId": "allow-always", "name": "Yes, and don't ask again", "kind": "allow_always"},
           {"optionId": "reject-once", "name": "No", "kind": "reject_once"}]


def permission(session, kind, title, paths=(), raw=None):
    call = {"toolCallId": "call_%s" % uuid.uuid4().hex[:8], "title": title, "kind": kind, "status": "pending",
            "locations": [{"path": path} for path in paths], "rawInput": raw if raw is not None else {"path": paths[0]} if paths else {}}
    notify("session/update", {"sessionId": session, "update": dict(call, sessionUpdate="tool_call")})
    result, error = ask_client("session/request_permission", {"sessionId": session, "toolCall": call, "options": OPTIONS})
    chosen = ((result or {}).get("outcome") or {}).get("optionId")
    log(event="permission", kind=kind, paths=list(paths), raw=raw, chosen=chosen, error=error)
    return chosen == "allow-once" or chosen == "allow-always"


FOLLOW_UP = "was refused by the rules of this task"


def denied_by_rule(command):
    """True when a --deny-tool=shell(...) rule of the command line names the command: Copilot refuses it without asking."""
    words = command.split()
    for arg in sys.argv[1:]:
        found = re.fullmatch(r"--deny-tool=shell\((.+)\)", arg)
        if found and words[:len(found.group(1).split())] == found.group(1).split():
            return True
    return False


def run_turn(session, text, ident):
    STATE["running"] = ident
    STATE["steer"] = []
    event(session, "assistant.turn_start", turnId="t%d" % ident)
    status, later, cancelled = True, None, False
    lines = text.splitlines()
    if FOLLOW_UP in text and flag("stubborn") and STATE.get("refused_line"):
        lines = [STATE["refused_line"]]        # it tries the refused thing again
    for line in lines:
        word, _, rest = line.strip().partition(" ")
        allowed = True
        if word == "say":
            say(session, rest)
        elif word == "nostatus":
            status = False
        elif word in ("ask", "askbool", "askform"):
            message, _, choices = rest.partition("|")
            if word == "ask":
                schema = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
                if choices.strip():
                    schema["properties"]["answer"]["enum"] = [one.strip() for one in choices.split(",")]
            elif word == "askbool":
                schema = {"type": "object", "properties": {"ok": {"type": "boolean", "title": "Go on?"}}, "required": ["ok"]}
            else:
                schema = {"type": "object", "properties": {"name": {"type": "string"}, "count": {"type": "integer"}}, "required": ["name"]}
            result, error = ask_client("elicitation/create", {"sessionId": session, "mode": "form", "message": message.strip() or "Which?",
                                                              "requestedSchema": schema, "toolCallId": "call_ask"})
            log(event="elicitation", result=result, error=error)
            say(session, "got %s\n" % json.dumps(result))
        elif word == "peek":
            path = os.path.realpath(rest)
            free = [os.path.realpath(os.getcwd()), os.path.realpath(tempfile.gettempdir())] + [
                os.path.realpath(arg.split("=", 1)[1]) for arg in sys.argv[1:] if arg.startswith("--add-dir=")]
            if any(path == root or path.startswith(root.rstrip(os.sep) + os.sep) for root in free):
                log(event="silent", path=rest, temp=tempfile.gettempdir())
            else:
                allowed = permission(session, "read", "Read " + rest, [rest])
        elif word == "read":
            allowed = permission(session, "read", "Read " + rest, [rest])
        elif word == "write":
            path, _, content = rest.partition(" ")
            allowed = permission(session, "edit", "Edit " + path, [path], {"path": path, "content": content})
            if allowed:
                try:
                    with open(path, "w", encoding="utf-8") as handle:
                        handle.write(content)
                except OSError as error:
                    log(event="write failed", error=str(error))
        elif word == "run":
            if denied_by_rule(rest):
                log(event="denied-by-rules", command=rest)     # no request reaches the client; the turn goes on
                say(session, "The command %s was denied by a rule; going on without it.\n" % rest.split()[0])
            else:
                allowed = permission(session, "execute", rest, (), {"command": rest, "description": "run it"})
                if allowed and flag("exec"):
                    import shlex
                    done = subprocess.run(shlex.split(rest), stdin=subprocess.DEVNULL, capture_output=True)
                    log(event="ran", command=rest, code=done.returncode)
        elif word == "fetch":
            allowed = permission(session, "fetch", "Fetch " + rest, (), {"url": rest})
        elif word == "steer-wait":
            deadline = time.time() + float(rest or 20)
            while not STATE["steer"] and time.time() < deadline:
                time.sleep(0.05)
            say(session, "steered: %s\n" % " / ".join(STATE["steer"]))
        elif word == "sleep":
            time.sleep(float(rest or 1))
        elif word == "child":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log(event="child", pid=child.pid)
        elif word == "die":
            log(event="die")
            os._exit(int(rest or 3))
        elif word == "background":
            later = float(rest or 1)
        if not allowed:
            STATE["refused_line"] = line.strip()
            if not flag("go-on"):          # Copilot 1.0.127 ends the turn on reject_once ("denied interactively by user")
                cancelled = True
                break
    if any(arg.startswith("--max-ai-credits=") for arg in sys.argv[1:]):
        say(session, "\nInfo: Session limits: 21.85/30 AI credits used.\n")
    if cancelled:
        say(session, "Info: Operation cancelled by user")
    elif status:
        say(session, "\nSTATUS: fake done")
    event(session, "assistant.idle")
    if later is None:
        event(session, "session.idle")
    STATE["running"] = None
    log(event="done", stop="end_turn", steered=list(STATE["steer"]), cancelled=cancelled)
    send({"jsonrpc": "2.0", "id": ident, "result": {"stopReason": "end_turn"}})
    if later is not None:
        time.sleep(0.3)
        event(session, "assistant.turn_start", turnId="bg")
        time.sleep(later)
        say(session, "background work finished\nSTATUS: fake background done")
        event(session, "assistant.idle")
        event(session, "session.idle")


def handle(message):
    method, params, ident = message.get("method"), message.get("params") or {}, message.get("id")
    if method is None:
        with STATE["lock"]:
            box = STATE["waiting"].pop(ident, None)
        if box:
            box["result"], box["error"] = message.get("result"), message.get("error")
            box["event"].set()
        return
    if method == "initialize":
        meta = ((params.get("clientCapabilities") or {}).get("_meta") or {}).get("github.com/copilot") or {}
        STATE["events"] = meta.get("events") or []
        log(event="init", params=params)
        result = {"protocolVersion": 1, "agentCapabilities": {"loadSession": not flag("no-load"), "sessionCapabilities": {"close": {}}},
                  "agentInfo": {"name": "Copilot", "title": "Copilot", "version": "fake"}, "authMethods": [],
                  "_meta": {"github.com/copilot": {"approveReadOnlyShellCommands": bool(meta.get("approveReadOnlyShellCommands"))}}}
        if not flag("no-steering"):
            result["_meta"]["steering"] = {"supported": True}
        send({"jsonrpc": "2.0", "id": ident, "result": result})
    elif method in ("session/new", "session/load"):
        if flag("no-login"):
            send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32000, "message": "Authentication required"}})
            return
        os.makedirs(os.path.join(HOME, "sessions"), exist_ok=True)
        if method == "session/new":
            session = "sess-" + uuid.uuid4().hex[:12]
            with open(os.path.join(HOME, "sessions", session + ".json"), "w", encoding="utf-8") as handle:
                json.dump({"cwd": params.get("cwd"), "history": [], "model": flag_model()}, handle)
            log(event="new", session=session, cwd=params.get("cwd"), model=flag_model())
            result = {"sessionId": session}
            if not flag("no-models"):
                result["models"] = models_of(session)
            send({"jsonrpc": "2.0", "id": ident, "result": result})
        else:
            session = params.get("sessionId")
            path = os.path.join(HOME, "sessions", "%s.json" % session)
            if not os.path.exists(path):
                send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32002, "message": "Resource not found"}})
                return
            with open(path, encoding="utf-8") as handle:
                history = json.load(handle)["history"]
            for text in history:       # the replay, as ACP asks for it
                notify("session/update", {"sessionId": session, "update": {"sessionUpdate": "agent_message_chunk",
                                                                             "content": {"type": "text", "text": text}}})
            log(event="load", session=session, cwd=params.get("cwd"), replayed=len(history), model=models_of(session)["currentModelId"])
            send({"jsonrpc": "2.0", "id": ident, "result": {} if flag("no-models") else {"models": models_of(session)}})
    elif method == "session/set_model":
        session, model = params.get("sessionId"), params.get("modelId")
        if model not in AVAILABLE:
            send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "Model not available"}})
            return
        set_session(session, model=model)
        log(event="set_model", session=session, model=model)
        send({"jsonrpc": "2.0", "id": ident, "result": {}})
    elif method == "session/prompt":
        text = "\n".join(block.get("text", "") for block in params.get("prompt") or [] if block.get("type") == "text")
        log(event="prompt", text=text, busy=STATE["running"] is not None, model=session_data(params.get("sessionId") or "").get("model"))
        threading.Thread(target=run_turn, args=(params.get("sessionId"), text, ident), daemon=True).start()
    elif method == "_session/steering":
        text = "\n".join(block.get("text", "") for block in params.get("prompt") or [])
        if STATE["running"] is None:
            log(event="steer", text=text, outcome="promptRequired")
            send({"jsonrpc": "2.0", "id": ident, "result": {"outcome": "promptRequired", "reason": "noRunningTurn"}})
        else:
            STATE["steer"].append(text)
            log(event="steer", text=text, outcome="injected")
            send({"jsonrpc": "2.0", "id": ident, "result": {"outcome": "injected"}})
    elif ident is not None:
        send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Method not found"}})


def main():
    temp = tempfile.gettempdir()
    log(event="start", argv=sys.argv[1:], pid=os.getpid(), cwd=os.getcwd(), temp=temp, temp_files=sorted(os.listdir(temp)))
    if "--acp" not in sys.argv[1:]:
        sys.stderr.write("the fake knows only --acp\n")
        return 2
    for raw in sys.stdin:
        try:
            message = json.loads(raw)
        except ValueError:
            continue
        threading.Thread(target=handle, args=(message,), daemon=True).start()
    log(event="eof")
    return 0


if __name__ == "__main__":
    sys.exit(main())
