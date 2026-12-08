"""Claude Code status line: session name, model, folder, branch and context fill.

Reads the status-line JSON on stdin and prints one line, for example
"api | Opus | shop | main | ctx 50%". The fill is a plain "ctx N%" at every level:
no advice and no capitals, because nobody has to act on it. Claude Code compacts
a session by itself near the full window; from 90% the line adds "compacts by
itself soon". The name is the one other sessions
see; it is found by matching session_id against the "sessionId" field of the *.json
files in <config dir>/sessions, an undocumented location: if it moves, the line is
printed without the name. The documented field session_name is the fallback.
context_window.used_percentage is measured against the model's full window.

After printing, it records the fill for firstclaude's first mate in
<config dir>/firstclaude/fill/<name>.json (name, session_id, used_percentage, time),
only for a valid name and a numeric percentage, atomically, and not again while the
value and the minute are unchanged. Any failure there is silent; the line is unchanged.

Cost: free. Standard library only; never raises: a part that cannot be read is left out.
"""

import datetime
import json
import os
import re
import subprocess
import sys
import tempfile

NEAR_FULL = 90
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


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
    if used < NEAR_FULL:
        return "ctx %d%%" % used
    return "ctx %d%% compacts by itself soon" % used


def used_percentage(data):
    window = data.get("context_window") if isinstance(data, dict) else None
    value = window.get("used_percentage") if isinstance(window, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def record_fill(data, name):
    """Write <config dir>/firstclaude/fill/<name>.json for the first mate; silent on any failure."""
    used = used_percentage(data)
    if used is None or not SAFE_NAME.match(name or ""):
        return
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    folder = os.path.join(config_dir(), "firstclaude", "fill")
    path = os.path.join(folder, name + ".json")
    try:
        with open(path, encoding="utf-8") as handle:
            old = json.load(handle)
        if old.get("used_percentage") == used and str(old.get("time", ""))[:16] == now[:16]:
            return
    except Exception:
        pass
    record = {"name": name, "session_id": text(data.get("session_id")), "used_percentage": used, "time": now}
    os.makedirs(folder, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=".fill-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(record, out)
        os.replace(temp, path)
    except Exception:
        try:
            os.remove(temp)
        except Exception:
            pass


def line(data, name=None):
    if not isinstance(data, dict):
        data = {}
    model = data.get("model")
    model = text(model.get("display_name")) if isinstance(model, dict) else ""
    workspace = data.get("workspace")
    cwd = text(workspace.get("current_dir")) if isinstance(workspace, dict) else ""
    cwd = cwd or text(data.get("cwd"))
    folder = os.path.basename(cwd.rstrip("/\\")) if cwd else ""
    parts = [session_name(data) if name is None else name, model or "?", folder or "?"]
    if cwd:
        parts.append(branch_of(cwd))
    parts.append(context_text(data))
    return " | ".join(part for part in parts if part)


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    name = ""
    try:
        name = session_name(data) if isinstance(data, dict) else ""
        out = line(data, name)
    except Exception:
        out = "?"
    try:
        sys.stdout.write(out)
    except Exception:
        try:
            sys.stdout.write(out.encode("ascii", "replace").decode("ascii"))
        except Exception:
            pass
    try:
        sys.stdout.flush()
    except Exception:
        pass
    try:
        if isinstance(data, dict):
            record_fill(data, name)
    except Exception:
        pass


if __name__ == "__main__":
    main()
