"""A fake `copilot --acp` for tests/drill_second_review.py: it speaks the Agent Client Protocol
(JSON-RPC 2.0, one object per line on stdin and stdout) and acts out one case, chosen by
FAKE_COPILOT_MODE: ok, permission, auth, credits, model, hang, noread
(stops reading stdin after session/new), badjson, badshape, die. It writes
what it saw (its arguments, its folder and what was in it, the prompt, the answers to its
requests, the pid of a child it starts) to FAKE_COPILOT_LOG, so the drill can check them. It
calls no model and reads no file. FAKE_COPILOT_FINDINGS (JSON) replaces its two findings.
"""

import json
import os
import subprocess
import sys
import time

MODE = os.environ.get("FAKE_COPILOT_MODE", "ok")
LOG = os.environ.get("FAKE_COPILOT_LOG", "")
FINDINGS = {
    "findings": [
        {
            "file": "src/prices.py",
            "line": 3,
            "claim": "a plausible value where a null belonged",
            "kind": "defect",
        },
        {"file": "./src/prices.py", "line": 1, "claim": "is this needed?", "kind": "question"},
    ]
}
if os.environ.get("FAKE_COPILOT_FINDINGS"):
    FINDINGS = {"findings": json.loads(os.environ["FAKE_COPILOT_FINDINGS"])}
seen = {"argv": sys.argv[1:], "cwd": os.getcwd(), "cwd_files": os.listdir(os.getcwd())}
seen["temp"] = [os.environ.get("TEMP"), os.environ.get("TMP"), os.environ.get("TMPDIR")]
seen["temp_files"] = os.listdir(os.environ["TMPDIR"]) if os.environ.get("TMPDIR") else None


def note(key, value):
    seen[key] = value
    if LOG:
        with open(LOG, "w", encoding="utf-8") as handle:
            json.dump(seen, handle)


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def receive():
    line = sys.stdin.readline()
    if not line:
        sys.exit(0)
    return json.loads(line)


def ask(number, method, params):
    send({"jsonrpc": "2.0", "id": "c" + str(number), "method": method, "params": params})
    while True:
        message = receive()
        if message.get("id") == "c" + str(number) and "method" not in message:
            return message


def chunk(session, text):
    update = {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}
    send(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": session, "update": update},
        }
    )


def main():
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    note("grandchild", grandchild.pid)
    note("pid", os.getpid())
    while True:
        message = receive()
        method = message.get("method")
        number = message.get("id")
        if method == "initialize":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": number,
                    "result": {"protocolVersion": 1, "authMethods": []},
                }
            )
        elif method == "session/new":
            note("session_cwd", message["params"]["cwd"])
            if MODE == "auth":
                error = {"code": -32000, "message": "Authentication required"}
                send({"jsonrpc": "2.0", "id": number, "error": error})
            elif MODE == "model":
                error = {"code": -32602, "message": "Model gpt-6.2-sol is not available"}
                send({"jsonrpc": "2.0", "id": number, "error": error})
            else:
                send({"jsonrpc": "2.0", "id": number, "result": {"sessionId": "s1"}})
            if MODE == "noread":
                time.sleep(120)
        elif method == "session/prompt":
            note("prompt", message["params"]["prompt"][0]["text"])
            answer_prompt(number)


def answer_prompt(number):
    if MODE == "credits":
        error = {"code": -32000, "message": "You have exceeded your premium request quota"}
        send({"jsonrpc": "2.0", "id": number, "error": error})
        return
    if MODE == "die":
        chunk("s1", '{"findings": [')
        os._exit(3)
    if MODE == "hang":
        time.sleep(120)
        return
    if MODE == "permission":
        options = [
            {"optionId": "yes", "name": "Allow", "kind": "allow_once"},
            {"optionId": "always", "name": "Always", "kind": "allow_always"},
            {"optionId": "no", "name": "Reject", "kind": "reject_once"},
        ]
        call = {"toolCallId": "t1", "title": "Read private_data/a.txt", "kind": "read"}
        params = {"sessionId": "s1", "toolCall": call, "options": options}
        note("permission_answer", ask(1, "session/request_permission", params))
        read = {"sessionId": "s1", "path": "/tmp/secret.txt"}
        note("read_answer", ask(2, "fs/read_text_file", read))
    if MODE == "badjson":
        chunk("s1", "Looks fine to me.")
    elif MODE == "badshape":
        chunk("s1", '{"findings": [{"file": "src/prices.py"}]}')
    else:
        text = json.dumps(FINDINGS)
        chunk("s1", text[:20])
        chunk("s1", text[20:])
    usage = {"inputTokens": 1100, "outputTokens": 134, "totalTokens": 1234}
    result = {"stopReason": "end_turn", "usage": usage}
    send({"jsonrpc": "2.0", "id": number, "result": result})


main()
