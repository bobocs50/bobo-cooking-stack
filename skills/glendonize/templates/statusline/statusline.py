"""Claude Code status line: session name, terminal label, model, folder, branch and context fill.

Reads the status-line JSON on stdin and prints one line, for example
"api | shop-1 | Opus | shop | main | ctx 73% to compact · 219k of 1M". No advice and no
capitals, because nobody has to act on it.

What the percentage means (code.claude.com/docs/en/statusline, context_window):
used_percentage is total_input_tokens as a percentage of the auto-compact window,
or of context_window_size when auto-compact is off; before Claude Code v2.1.336 it
was a percentage of context_window_size. The auto-compact window itself (the
autoCompactWindow setting) is not in the input. So the line adds the tokens from the
input, when total_input_tokens and context_window_size are both numbers and some
tokens were counted:
- the percentage matches tokens over window size (within one point; an older Claude
  Code, or auto-compact off): "ctx 22% · 219k of 1M", the window from the input;
- it does not, so it counts toward compaction: "ctx 73% · 219k of ~300k", the
  compaction point derived from the input's two numbers, tokens * 100 / percentage,
  rounded to the nearest 10k; the "~" marks it derived;
- under 5%, where that division is too coarse: the tokens only, "ctx 2% · 6k".
Without both fields, or before the first answer (0 tokens), it is the plain
"ctx N%". Claude Code compacts a session by itself at 100%; from 90% the line says
"compacts by itself soon" right after the percentage. The name is the one other sessions
see; it is found by matching session_id against the "sessionId" field of the *.json
files in <config dir>/sessions, an undocumented location: if it moves, the line is
printed without the name. The documented field session_name is the fallback.
Before the model comes the terminal's own label, "shop-1": the last word of the folder
it started in and the lowest free number. One file per label in <config dir>/terminals
holds the owning process, so the label survives /clear and a new title, and is free
again once that process has no file in <config dir>/sessions (never while one of those
files is unreadable: it may be the owner's). It is for the user's
eyes: ListAgents does not know it. A terminal the user named with /rename shows that
name alone and holds no label, and a label never repeats the name of a live session.

After printing, it records the fill for firstclaude's first mate in
<config dir>/firstclaude/fill/<name>.json (name, session_id, used_percentage, time,
total_input_tokens and context_window_size when the input carries them, and
compact_at when the compaction point was derived),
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
SAFE_NAME = re.compile(r"[A-Za-z0-9._-]{1,80}")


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


def terminal_label(data):
    """This terminal's label, such as "shop-1", claimed on first use; "" when unknown."""
    session_id = text(data.get("session_id"))
    if not session_id:
        return ""
    try:
        sessions = os.path.join(config_dir(), "sessions")
        live, names, mine, cwd, named, all_read = set(), set(), "", "", False, True
        for file_name in os.listdir(sessions):
            if not file_name.endswith(".json"):
                continue
            try:
                with open(os.path.join(sessions, file_name), encoding="utf-8") as handle:
                    record = json.load(handle)
            except Exception:
                all_read = False
                continue
            if not isinstance(record, dict) or not record.get("pid") or not record.get("procStart"):
                continue
            owner = "%s:%s" % (record["pid"], record["procStart"])
            live.add(owner)
            names.add(text(record.get("name")))
            if record.get("sessionId") == session_id:
                mine, cwd = owner, text(record.get("cwd"))
                named = record.get("nameSource") == "user" and bool(text(record.get("name")))
        if not mine:
            return ""
        folder = os.path.join(config_dir(), "terminals")
        os.makedirs(folder, exist_ok=True)
        for label in os.listdir(folder):
            path = os.path.join(folder, label)
            with open(path, encoding="utf-8") as handle:
                owner = handle.read().strip()
            if owner == mine and not named and label not in names:
                return label
            if owner == mine or (all_read and owner and owner not in live):
                os.remove(path)
        if named:
            return ""
        base = re.split(r"[\\/]", cwd.rstrip("/\\"))[-1]
        prefix = re.sub(r"[^A-Za-z0-9._]", "", base.split("-")[-1]) or "terminal"
        for number in range(1, 100):
            label = "%s-%d" % (prefix, number)
            if label in names:
                continue
            try:
                with open(os.path.join(folder, label), "x", encoding="utf-8") as handle:
                    handle.write(mine)
                return label
            except FileExistsError:
                continue
    except Exception:
        pass
    return ""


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


def count(value):
    """value when it is a whole, finite token count of 0 or more, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")) or value < 0 or value != int(value):
        return None
    return int(value)


def tokens_of(data):
    """(total_input_tokens, context_window_size) from the input, or (None, None)."""
    window = data.get("context_window") if isinstance(data, dict) else None
    if not isinstance(window, dict):
        return None, None
    tokens = count(window.get("total_input_tokens"))
    size = count(window.get("context_window_size"))
    if tokens is None or not size:
        return None, None
    return tokens, size


def short(number):
    if number >= 1000000:
        return "%gM" % round(number / 1000000.0, 1)
    if number >= 1000:
        return "%dk" % int(round(number / 1000.0))
    return str(number)


MIN_DERIVE = 5


def percent_of(data):
    """used_percentage as a finite float, or None."""
    window = data.get("context_window") if isinstance(data, dict) else None
    value = window.get("used_percentage") if isinstance(window, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if value == value and value not in (float("inf"), float("-inf")) else None


def compact_at(data):
    """The compaction point derived from the input, tokens * 100 / used_percentage rounded
    to the nearest 10k, when the percentage counts toward compaction; else None."""
    tokens, size = tokens_of(data)
    exact = percent_of(data)
    if not tokens or exact is None or exact < MIN_DERIVE:
        return None
    if abs(tokens * 100.0 / size - exact) <= 1:
        return None
    return int(round(tokens * 100.0 / exact / 10000.0)) * 10000


def context_text(data):
    try:
        exact = float(data["context_window"]["used_percentage"])
        used = int(round(exact))
    except Exception:
        return "ctx ?"
    tokens, size = tokens_of(data)
    text_ = "ctx %d%%" % used
    if used >= NEAR_FULL:
        text_ += " compacts by itself soon"
    if tokens:
        point = compact_at(data)
        if exact < MIN_DERIVE:
            text_ += " \u00b7 %s" % short(tokens)
        elif point:
            text_ += " \u00b7 %s of ~%s" % (short(tokens), short(point))
        else:
            text_ += " \u00b7 %s of %s" % (short(tokens), short(size))
    return text_


def used_percentage(data):
    window = data.get("context_window") if isinstance(data, dict) else None
    value = window.get("used_percentage") if isinstance(window, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def record_fill(data, name):
    """Write <config dir>/firstclaude/fill/<name>.json for the first mate; silent on any failure."""
    used = used_percentage(data)
    if used is None or not SAFE_NAME.fullmatch(name or ""):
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
    tokens, size = tokens_of(data)
    if tokens is not None:
        record["total_input_tokens"] = tokens
        record["context_window_size"] = size
        point = compact_at(data)
        if point:
            record["compact_at"] = point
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
    parts = [session_name(data) if name is None else name, terminal_label(data), model or "?", folder or "?"]
    if cwd:
        parts.append(branch_of(cwd))
    parts.append(context_text(data))
    return " | ".join(part for part in parts if part)


def main():
    try:
        # Bytes, not the console code page: a folder such as Jürgen otherwise arrives
        # garbled and its branch is lost (fixes-review #7).
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    except Exception:
        data = {}
    name = ""
    try:
        name = session_name(data) if isinstance(data, dict) else ""
        out = line(data, name)
    except Exception:
        out = "?"
    try:
        sys.stdout.buffer.write(out.encode("utf-8"))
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
