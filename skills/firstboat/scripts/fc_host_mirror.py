#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fc_host_mirror.py - the supervision host's dialog mirror: what the user and firstboat said in the user's chat, carried to the
host's session at the head of each wake while the user is present (firstmate: bin/fm-host-mirror.sh). One owner of the file, its
cursor, its lock and the feed.

WRITERS. Hooks append, never the model: UserPromptSubmit adds the user's text ("captain"), Stop adds the turn's last answer
("main"). Text as said, no tool traffic. Input that Claude Code or firstboat made itself (a rewake, a reminder, a message of
another session, firstboat's own lines) is no dialog and is dropped. A writer does nothing, silently, unless this home runs the
host and this session holds the home's session lock: another project's session, a crewmate and a subagent write nothing.
A session takes the lock with its first command, so the words before that would be missing. The first Stop of a session that has
no entry yet therefore reads the user's messages of this session from the transcript its payload names.

FILE. <home>/.host-mirror.jsonl, one object a line: {"seq", "epoch", "key", "id", "tag": "captain"|"main", "text", "text_sha256"}.
key is the main session (fc_supervision_engine_lib.fm_supervision_host_main_key). The same id and the same text of one session are
added once; another text under the same id is kept. A text is capped at 4000 characters, head and tail kept. A file of more than
300 entries is cut to its newest 200. Each append writes the whole file beside the old one, for its owner only, and renames it.

FEED. <state>/.host-mirror-cursor holds "<seq>\\t<engine session>", one for each crew's host. feed gives what the next wake
carries, oldest first, and stages the cursor; commit moves it once the turn is done, so a wake that failed leaves its entries
unread. A resumed conversation gets what is new; a new one gets this session's newest entries. At most 16000 characters, newest
kept, with one line that counts what was left out. A mirror that is missing or damaged fails: the host never judges without the
user's words. Mirrored text is context and authorizes nothing (fc_branch_prompt.py).

  python fc_host_mirror.py hook                                 a hook payload on stdin; always exit 0, no output
  python fc_host_mirror.py feed <session> new|resume [where]    exit 1: no usable mirror
  python fc_host_mirror.py commit [where]
  python fc_host_mirror.py check                                exit 1: no usable mirror
where: --dir <folder>, --boats or --repo <root>, as in fb_wake.py.
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fb_common  # noqa: E402
import fb_wake  # noqa: E402
import fc_supervision_engine_lib as engine_lib  # noqa: E402

MIRROR = ".host-mirror.jsonl"
CURSOR = ".host-mirror-cursor"
MIRROR_CAP, MIRROR_KEEP, FEED_CAP = 4000, 200, 16000
BACKFILL = 20
MACHINERY = re.compile(r"\s*(?:<(?:task-notification|system-reminder|teammate-message|cross-session-message|local-command|command-name|command-message)\b"
                       r"|New message from firstboat:|firstboat: the (?:watcher|hook|supervision)|supervision-host|Stop hook feedback:|\[Request interrupted)")


class MirrorError(fb_common.FirstboatError):
    def __init__(self, message):
        super().__init__(1, message)


def mirror_path():
    return os.path.join(fb_common.home(), MIRROR)


def lock():
    return fb_wake.Locked(fb_common.home(), MIRROR)


def entries():
    """Every entry, or MirrorError: a feed that skips one cannot vouch for the dialog it carries."""
    try:
        with open(mirror_path(), "rb") as handle:
            text = handle.read().decode("utf-8")
        if text and not text.endswith("\n"):
            raise ValueError("unterminated mirror record")
        rows = [json.loads(line) for line in text.split("\n")[:-1]]
    except (OSError, ValueError) as error:
        raise MirrorError("the dialog mirror cannot be read: %s" % error)
    last = 0
    for row in rows:
        seq = row.get("seq") if isinstance(row, dict) else None
        if not isinstance(seq, int) or isinstance(seq, bool) or seq <= last or row.get("tag") not in ("captain", "main") \
                or not isinstance(row.get("key"), str) or not isinstance(row.get("text"), str):
            raise MirrorError("invalid mirror entry")
        last = seq
    return rows


def capped(text):
    if len(text) <= MIRROR_CAP:
        return text

    def note(count):
        return "\n[mirror truncated: %d characters omitted]\n" % count
    keep = MIRROR_CAP - len(note(len(text) - MIRROR_CAP + len(note(len(text) - MIRROR_CAP))))
    return text[:math.ceil(keep / 2)] + note(len(text) - keep) + text[len(text) - keep // 2:]


def read_cursor(path):
    try:
        seq, _, session = fb_common.read_text(path).rstrip("\n").partition("\t")
    except (OSError, UnicodeDecodeError):
        return 0, ""
    return (int(seq) if seq.isdigit() else 0), session


def highest_cursor():
    """The highest seq any host's cursor holds: numbers go on above it when the mirror was removed."""
    found = [0]
    home = fb_common.home()
    try:
        import fc_watch_guard
        repos = [os.path.join(one, ".firstclaude") for one in fc_watch_guard.registered_repos()]
    except Exception:   # noqa: BLE001 - no registry: the boats' cursor alone
        repos = []
    for folder in [home] + repos:
        for name in (CURSOR, CURSOR + ".next"):
            found.append(read_cursor(os.path.join(folder, name))[0])
    return max(found)


def write_private(path, text):
    """Beside the old file and renamed over it; mkstemp makes it readable for its owner only."""
    handle, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".tmp.", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(text.encode("utf-8", "replace"))
        fb_common.retry_permission(lambda: os.replace(tmp, path))
    except BaseException:
        os.remove(tmp)
        raise


def append_entries(items):
    """Add [(tag, text, id)] of this session in one write. What was there already, and what is no dialog, is left out."""
    key = engine_lib.fm_supervision_host_main_key()
    if not key:
        return
    items = [(tag, text.rstrip(), ident) for tag, text, ident in items]
    items = [one for one in items if one[1] and not (one[0] == "captain" and MACHINERY.match(one[1]))]
    if not items:
        return
    with lock():
        try:
            rows = entries()
        except MirrorError:
            rows = []       # damaged or missing: begin again above every cursor
        last = max([highest_cursor()] + [row["seq"] for row in rows])
        for tag, text, ident in items:
            digest = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
            if ident and any((row.get("id"), row["tag"], row["key"], row.get("text_sha256")) == (ident, tag, key, digest) for row in rows):
                continue
            last += 1
            rows.append({"seq": last, "epoch": int(time.time()), "key": key, "id": ident, "tag": tag, "text": capped(fb_common.scrub(text)), "text_sha256": digest})
        if len(rows) > MIRROR_KEEP + 100:
            rows = rows[-MIRROR_KEEP:]
        write_private(mirror_path(), "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def transcript_words(path):
    """The user's typed messages in a transcript of Claude Code, the newest BACKFILL, as [("captain", text, id)]."""
    found = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary"):
                        continue
                    content = row["message"]["content"]
                    if isinstance(content, list):
                        content = "\n".join(part["text"] for part in content if part.get("type") == "text")
                    if content.strip():
                        found.append(("captain", content, str(row.get("promptId") or row.get("uuid") or "")))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
    except (OSError, TypeError):
        return []
    return found[-BACKFILL:]


def hook(payload):
    """One UserPromptSubmit or Stop payload."""
    if not engine_lib.fm_supervision_host_enabled() or os.environ.get("FM_SUPERVISION_ACTOR") or not isinstance(payload, dict) or payload.get("agent_id"):
        return
    ident = str(payload.get("prompt_id") or "")
    if payload.get("hook_event_name") == "UserPromptSubmit":
        items = [("captain", str(payload.get("prompt") or ""), ident)]
    elif payload.get("hook_event_name") == "Stop":
        items = [("main", str(payload.get("last_assistant_message") or ""), ident)]
    else:
        return
    if not os.path.isfile(os.path.join(fb_common.home(), ".lock")):
        return
    import fc_session_lock
    if not fc_session_lock.fm_session_lock_owned_by_self(fb_common.home()):
        return
    if items[0][0] == "main":
        key = engine_lib.fm_supervision_host_main_key()
        try:
            known = any(row["key"] == key for row in entries())
        except MirrorError:
            known = False
        if not known:
            items = transcript_words(payload.get("transcript_path")) + items
    append_entries(items)


def feed(state, session, mode):
    """The text for the next wake ("" when nothing is new); stages the cursor it reaches."""
    staged = os.path.join(state, CURSOR + ".next")
    if os.path.exists(staged):
        os.remove(staged)
    key = engine_lib.fm_supervision_host_main_key()
    if not key:
        raise MirrorError("the main session could not be identified")
    with lock():
        rows = entries()
    after, owner = read_cursor(os.path.join(state, CURSOR))
    if mode == "new" or owner != session:       # a cursor of another conversation proves nothing about this one
        after = 0
    texts = ["[%s] %s" % (row["tag"], row["text"]) for row in rows if row["key"] == key and row["seq"] > after]

    def omitted(count):
        return "(%d earlier mirrored entries are not shown)" % count
    kept, used = [], 0
    for text in reversed(texts):
        if used + len(text) + 1 > FEED_CAP:
            break
        kept.append(text)
        used += len(text) + 1
    while len(kept) < len(texts) and kept and used + len(omitted(len(texts) - len(kept))) + 1 > FEED_CAP:
        used -= len(kept.pop()) + 1
    left = len(texts) - len(kept)
    fb_common.write_text(staged, "%d\t%s\n" % (max([row["seq"] for row in rows] + [0]), session))
    return "\n".join(([omitted(left)] if left else []) + kept[::-1])


def commit(state):
    staged = os.path.join(state, CURSOR + ".next")
    if os.path.isfile(staged):
        fb_common.retry_permission(lambda: os.replace(staged, os.path.join(state, CURSOR)))


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["hook"]:
        try:
            raw = sys.stdin.buffer.read() if not sys.stdin.isatty() else b""
            hook(json.loads(raw.decode("utf-8-sig")) if raw.strip() else {})
        except BaseException:   # noqa: BLE001 - a hook that fails would disturb the user's chat; the entry is missing, nothing else
            pass
        return 0
    parser = argparse.ArgumentParser(prog="fc_host_mirror.py", description="The dialog mirror of the supervision host.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("hook", "feed", "commit", "check"):
        one = sub.add_parser(name)
        if name == "feed":
            one.add_argument("session")
            one.add_argument("mode", choices=("new", "resume"))
        if name in ("feed", "commit"):
            fb_wake.add_where(one)
    given = parser.parse_args(args)
    if given.command == "feed":
        text = feed(fb_wake.folder_of(given), given.session, given.mode)
        if text:
            print(text)
    elif given.command == "commit":
        commit(fb_wake.folder_of(given))
    else:
        entries()
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
