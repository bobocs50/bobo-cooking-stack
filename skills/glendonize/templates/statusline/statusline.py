"""Claude Code status line: session name, model, folder, branch and context fill.

Reads the status-line JSON on stdin and prints one line, for example
"api | Opus | shop | main | ctx 50% compact soon". The name is the one other sessions
see; it is found by matching session_id against the "sessionId" field of the *.json
files in <config dir>/sessions, an undocumented location: if it moves, the line is
printed without the name. The documented field session_name is the fallback.
context_window.used_percentage is measured against the model's full window.

Cost: free. Standard library only; never raises: a part that cannot be read is left out.
"""

import json
import os
import subprocess
import sys

SOON = 40
NOW = 60


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def text(value):
    return value.strip() if isinstance(value, str) else ""


def session_name(data):
    fallback = text(data.get("session_name"))
    session_id = text(data.get("session_id"))
    if not session_id:
        return fallback
    try:
        folder = os.path.join(config_dir(), "sessions")
        names = sorted(os.listdir(folder))
    except Exception:
        return fallback
    for file_name in names:
        if not file_name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, file_name), encoding="utf-8") as handle:
                record = json.load(handle)
            if record.get("sessionId") == session_id and text(record.get("name")):
                return text(record.get("name"))
        except Exception:
            continue
    return fallback


def branch_of(cwd):
    try:
        out = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def context_text(data):
    try:
        used = int(round(float(data["context_window"]["used_percentage"])))
    except Exception:
        return "ctx ?"
    if used < SOON:
        return "ctx %d%%" % used
    return "ctx %d%% %s" % (used, "compact soon" if used < NOW else "COMPACT NOW")


def line(data):
    if not isinstance(data, dict):
        data = {}
    model = data.get("model")
    model = text(model.get("display_name")) if isinstance(model, dict) else ""
    workspace = data.get("workspace")
    cwd = text(workspace.get("current_dir")) if isinstance(workspace, dict) else ""
    cwd = cwd or text(data.get("cwd"))
    folder = os.path.basename(cwd.rstrip("/\\")) if cwd else ""
    parts = [session_name(data), model or "?", folder or "?"]
    if cwd:
        parts.append(branch_of(cwd))
    parts.append(context_text(data))
    return " | ".join(part for part in parts if part)


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    try:
        out = line(data)
    except Exception:
        out = "?"
    try:
        sys.stdout.write(out)
    except Exception:
        try:
            sys.stdout.write(out.encode("ascii", "replace").decode("ascii"))
        except Exception:
            pass


if __name__ == "__main__":
    main()
