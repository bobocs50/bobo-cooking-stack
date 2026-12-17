#!/usr/bin/env python3
"""fb_fake_codex.py - a stand-in for `codex app-server`, for the tests of fb_copilot.py with --agent codex. It calls nobody and
needs no login.

It speaks the part of Codex CLI 0.178's app-server (JSON-RPC over stdio, one object per line; the names are those of
`codex app-server generate-json-schema`) that fb_copilot.py uses: initialize, initialized, account/read, thread/start,
thread/resume, turn/start, turn/steer, and the notifications turn/started, item/started, item/agentMessage/delta, item/completed,
turn/completed. It sends item/commandExecution/requestApproval, item/fileChange/requestApproval,
item/permissions/requestApproval and item/tool/requestUserInput to the client the way Codex does. A declined request does not
end the turn, as with Codex ("The agent will continue the turn").

Its memory is $FAKE_CODEX_DIR (default ~/.fake_codex): threads/<id>.json and codex.log, one JSON line per event: "start" (argv,
pid, cwd), "init", "account", "thread" (the settings of thread/start), "resume", "prompt" (with its text), "steer" (with its
text), "approval" (method, command or paths, decision), "input" (the answer), "silent" (a read without asking), "done".
Files in that folder change it: no-login (account/read says no account), loose (thread/start answers with the sandbox off).

Every line of a prompt may be a command; any other line is only logged:
  say TEXT          a message of the agent            ask QUESTION | a, b   a question with these choices (request_user_input)
  run COMMAND       a command approval ("/bin/bash -lc '<COMMAND>'")
  write PATH TEXT   a file change approval; writes the file when accepted
  grant PATH        a file change that asks to write under PATH for the session (grantRoot)
  perms             a request for more sandbox rights  peek PATH   a read WITHOUT asking, as Codex reads (logged as "silent")
  steer-wait [S]    waits for a turn/steer message      sleep S     sleeps         die [CODE]   exits at once
  fail              the turn ends as failed
Each turn ends with a message "STATUS: fake done" unless a line says nostatus.
"""

import json
import os
import sys
import threading
import time
import uuid

HOME = os.environ.get("FAKE_CODEX_DIR") or os.path.join(os.path.expanduser("~"), ".fake_codex")
OUT_LOCK = threading.Lock()
STATE = {"turn": None, "steer": [], "next": 5000, "waiting": {}, "lock": threading.Lock(), "thread": None, "settings": {}}
DEFAULT_MODEL = "gpt-fake-default"


def flag(name):
    return os.path.exists(os.path.join(HOME, name))


def log(**record):
    os.makedirs(HOME, exist_ok=True)
    with open(os.path.join(HOME, "codex.log"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def send(message):
    with OUT_LOCK:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()


def notify(method, params):
    send({"method": method, "params": params})


def ask_client(method, params, timeout=600):
    with STATE["lock"]:
        ident = STATE["next"]
        STATE["next"] += 1
        box = {"event": threading.Event()}
        STATE["waiting"][ident] = box
    send({"id": ident, "method": method, "params": params})
    box["event"].wait(timeout)
    return box.get("result"), box.get("error")


def thread_path(thread):
    return os.path.join(HOME, "threads", thread + ".json")


def save_thread(thread, **fields):
    os.makedirs(os.path.join(HOME, "threads"), exist_ok=True)
    data = load_thread(thread) or {}
    data.update(fields)
    with open(thread_path(thread), "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def load_thread(thread):
    try:
        with open(thread_path(thread), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def item(thread, turn, kind, **fields):
    one = dict({"id": "item_" + uuid.uuid4().hex[:8], "type": kind}, **fields)
    notify("item/started", {"threadId": thread, "turnId": turn, "item": one, "startedAtMs": int(time.time() * 1000)})
    return one


def say(thread, turn, text):
    one = item(thread, turn, "agentMessage", text="")
    for piece in (text[:len(text) // 2], text[len(text) // 2:]):
        notify("item/agentMessage/delta", {"threadId": thread, "turnId": turn, "itemId": one["id"], "delta": piece})
    notify("item/completed", {"threadId": thread, "turnId": turn, "item": dict(one, text=text)})


def sandbox_of(settings):
    if flag("loose"):
        return {"type": "dangerFullAccess"}
    if settings.get("sandbox") == "workspace-write":
        write = ((settings.get("config") or {}).get("sandbox_workspace_write") or {})
        return {"type": "workspaceWrite", "writableRoots": write.get("writable_roots") or [], "networkAccess": bool(write.get("network_access")),
                "excludeTmpdirEnvVar": bool(write.get("exclude_tmpdir_env_var")), "excludeSlashTmp": bool(write.get("exclude_slash_tmp"))}
    return {"type": "readOnly", "networkAccess": False}


def thread_reply(thread, settings):
    model = settings.get("model") or (load_thread(thread) or {}).get("model") or DEFAULT_MODEL
    return {"thread": {"id": thread, "cwd": settings.get("cwd"), "status": {"type": "idle"}, "turns": []}, "model": model,
            "modelProvider": "openai", "cwd": settings.get("cwd"), "approvalPolicy": settings.get("approvalPolicy") or "on-request",
            "approvalsReviewer": "user", "sandbox": sandbox_of(settings)}


def run_turn(thread, turn, text):
    STATE["turn"], STATE["steer"] = turn, []
    notify("turn/started", {"threadId": thread, "turn": {"id": turn, "items": [], "status": "inProgress"}})
    status, failed = True, False
    for line in text.splitlines():
        word, _, rest = line.strip().partition(" ")
        if word == "say":
            say(thread, turn, rest)
        elif word == "nostatus":
            status = False
        elif word == "ask":
            question, _, choices = rest.partition("|")
            options = [{"label": one.strip(), "description": ""} for one in choices.split(",") if one.strip()]
            one = item(thread, turn, "dynamicToolCall", tool="request_user_input")
            result, error = ask_client("item/tool/requestUserInput", {
                "threadId": thread, "turnId": turn, "itemId": one["id"], "isBlocking": True,
                "questions": [{"id": "answer", "header": "Question", "question": question.strip() or "Which?", "options": options or None}]})
            log(event="input", result=result, error=error)
            say(thread, turn, "got %s\n" % json.dumps(result))
        elif word == "run":
            command = "/bin/bash -lc '%s'" % rest
            one = item(thread, turn, "commandExecution", command=command, status="inProgress")
            result, _ = ask_client("item/commandExecution/requestApproval", {
                "threadId": thread, "turnId": turn, "itemId": one["id"], "command": command, "cwd": os.getcwd(),
                "startedAtMs": int(time.time() * 1000)})
            log(event="approval", method="command", command=rest, decision=(result or {}).get("decision"))
        elif word in ("write", "grant"):
            path, _, content = rest.partition(" ")
            one = item(thread, turn, "fileChange", changes=[{"path": path, "kind": {"type": "update"}, "diff": "+" + content}],
                       status="inProgress")
            params = {"threadId": thread, "turnId": turn, "itemId": one["id"], "startedAtMs": int(time.time() * 1000)}
            if word == "grant":
                params["grantRoot"] = path
            result, _ = ask_client("item/fileChange/requestApproval", params)
            decision = (result or {}).get("decision")
            log(event="approval", method="file", paths=[path], grant=word == "grant", decision=decision)
            if decision in ("accept", "acceptForSession") and word == "write":
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(content)
        elif word == "perms":
            result, _ = ask_client("item/permissions/requestApproval", {
                "threadId": thread, "turnId": turn, "itemId": "item_p", "cwd": os.getcwd(), "startedAtMs": int(time.time() * 1000),
                "permissions": {"network": {"enabled": True}}})
            log(event="approval", method="permissions", granted=(result or {}).get("permissions"))
        elif word == "peek":
            log(event="silent", path=rest)
        elif word == "steer-wait":
            deadline = time.time() + float(rest or 20)
            while not STATE["steer"] and time.time() < deadline:
                time.sleep(0.05)
            say(thread, turn, "steered: %s" % " / ".join(STATE["steer"]))
        elif word == "sleep":
            time.sleep(float(rest or 1))
        elif word == "die":
            log(event="die")
            os._exit(int(rest or 3))
        elif word == "fail":
            failed = True
            break
    if status and not failed:
        say(thread, turn, "STATUS: fake done")
    data = load_thread(thread) or {}
    save_thread(thread, turns=int(data.get("turns") or 0) + 1)
    STATE["turn"] = None
    log(event="done", turn=turn, steered=list(STATE["steer"]), failed=failed)
    notify("turn/completed", {"threadId": thread, "turn": {"id": turn, "items": [], "status": "failed" if failed else "completed",
                                                            "error": {"message": "fake failure"} if failed else None}})


def handle(message):
    method, params, ident = message.get("method"), message.get("params") or {}, message.get("id")
    if method is None:
        with STATE["lock"]:
            box = STATE["waiting"].pop(ident, None)
        if box:
            box["result"], box["error"] = message.get("result"), message.get("error")
            box["event"].set()
        return

    def reply(result=None, error=None):
        if ident is not None:
            send({"id": ident, "error": error} if error else {"id": ident, "result": result})

    if method == "initialize":
        log(event="init", params=params)
        reply({"userAgent": "fake/0.178.0", "codexHome": HOME, "platformFamily": "unix", "platformOs": "linux"})
    elif method == "initialized":
        log(event="initialized")
    elif method == "account/read":
        log(event="account")
        reply({"account": None if flag("no-login") else {"type": "chatgpt", "email": "fake@example.invalid", "planType": "plus"},
               "requiresOpenaiAuth": True})
    elif method == "thread/start":
        thread = str(uuid.uuid4())
        STATE["thread"], STATE["settings"] = thread, params
        save_thread(thread, cwd=params.get("cwd"), model=params.get("model") or DEFAULT_MODEL, turns=0)
        log(event="thread", thread=thread, params=params)
        reply(thread_reply(thread, params))
    elif method == "thread/resume":
        thread = params.get("threadId")
        data = load_thread(thread)
        if not data or not data.get("turns"):
            reply(error={"code": -32600, "message": "no rollout found for thread id %s" % thread})
            return
        STATE["thread"], STATE["settings"] = thread, params
        log(event="resume", thread=thread, params=params)
        reply(thread_reply(thread, params))
    elif method == "turn/start":
        if params.get("threadId") != STATE["thread"]:
            reply(error={"code": -32600, "message": "thread not found: %s" % params.get("threadId")})
            return
        text = "\n".join(one.get("text", "") for one in params.get("input") or [] if one.get("type") == "text")
        turn = str(uuid.uuid4())
        log(event="prompt", text=text, busy=STATE["turn"] is not None, model=(load_thread(STATE["thread"]) or {}).get("model"))
        reply({"turn": {"id": turn, "items": [], "status": "inProgress"}})
        threading.Thread(target=run_turn, args=(STATE["thread"], turn, text), daemon=True).start()
    elif method == "turn/steer":
        text = "\n".join(one.get("text", "") for one in params.get("input") or [])
        if STATE["turn"] is None or params.get("expectedTurnId") != STATE["turn"]:
            log(event="steer", text=text, outcome="no active turn")
            reply(error={"code": -32600, "message": "no active turn to steer"})
            return
        STATE["steer"].append(text)
        log(event="steer", text=text, outcome="injected")
        reply({"turnId": STATE["turn"]})
    else:
        reply(error={"code": -32601, "message": "method not found: %s" % method})


def main():
    log(event="start", argv=sys.argv[1:], pid=os.getpid(), cwd=os.getcwd())
    if sys.argv[1:2] != ["app-server"]:
        sys.stderr.write("the fake knows only app-server\n")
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
