"""A fake `codex` for tests/drill_second_review.py and tests/drill_ship_second.py: `codex exec ... -`
reads the prompt from stdin and prints one JSON event per line, `codex login status` exits 0 when
signed in, as OpenAI's docs describe both (the source is named in .claude/hooks/second_review.py).
FAKE_CODEX_MODE chooses the case: ok, auth, credits, hang, noread (never reads stdin), badjson,
badshape, die. It writes what it saw (its arguments, its folder and what was in it, the prompt, the
pid of a child it starts) to FAKE_CODEX_LOG. It calls no model and reads no file.
FAKE_CODEX_FINDINGS (JSON) replaces its two findings.
"""

import json
import os
import subprocess
import sys
import time

MODE = os.environ.get("FAKE_CODEX_MODE", "ok")
LOG = os.environ.get("FAKE_CODEX_LOG", "")
FINDINGS = [
    {
        "file": "src/prices.py",
        "line": 3,
        "claim": "a plausible value where a null belonged",
        "kind": "defect",
    },
    {"file": "./src/prices.py", "line": 1, "claim": "is this needed?", "kind": "question"},
]
if os.environ.get("FAKE_CODEX_FINDINGS"):
    FINDINGS = json.loads(os.environ["FAKE_CODEX_FINDINGS"])


def send(event):
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def note(seen):
    if LOG:
        with open(LOG, "w", encoding="utf-8") as handle:
            json.dump(seen, handle)


def main():
    if sys.argv[1:] == ["login", "status"]:
        sys.exit(1 if MODE == "auth" else 0)
    seen = {"argv": sys.argv[1:], "cwd": os.getcwd(), "cwd_files": os.listdir(os.getcwd())}
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    seen.update(pid=os.getpid(), grandchild=grandchild.pid, session_cwd=os.getcwd())
    note(seen)
    if MODE == "noread":
        time.sleep(120)
    seen["prompt"] = sys.stdin.buffer.read().decode("utf-8")
    note(seen)
    send({"type": "thread.started", "thread_id": "t1"})
    send({"type": "turn.started"})
    if MODE == "hang":
        time.sleep(120)
    if MODE == "die":
        os._exit(3)
    if MODE in ("auth", "credits"):
        said = "401 Unauthorized" if MODE == "auth" else "You have hit your usage limit"
        send({"type": "error", "message": said})
        send({"type": "turn.failed", "error": {"message": said}})
        os._exit(1)
    text = json.dumps({"findings": FINDINGS})
    if MODE == "badjson":
        text = "Looks fine to me."
    elif MODE == "badshape":
        text = '{"findings": [{"file": "src/prices.py"}]}'
    item = {"id": "item_1", "type": "agent_message", "text": text}
    send({"type": "item.completed", "item": item})
    usage = {"input_tokens": 1100, "cached_input_tokens": 0, "output_tokens": 134}
    send({"type": "turn.completed", "usage": usage})
    os._exit(0)


main()
