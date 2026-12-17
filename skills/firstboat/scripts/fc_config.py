#!/usr/bin/env python3
"""fc_config.py - read and change one key of a repo's .firstclaude/config.md.

  python fc_config.py list   [--repo <root>]
  python fc_config.py get    <key> [--repo <root>]
  python fc_config.py set    <key> <value> [--repo <root>]
  python fc_config.py add    validate|keep <value> [--repo <root>]
  python fc_config.py remove validate|keep <value> [--repo <root>]
  python fc_config.py unset  <key> [--repo <root>]

--repo defaults to the current folder. The file is the Config table of
landing.md step 2; fc_init.py writes it, this script changes one row at a time,
so the first mate never edits it by hand ("the user names another value").

The keys, what a value must be, and the default a missing row stands for:

  mode           local-only | direct-PR              (no default: landing.md step 2 asks)
  yolo           on | off                            off
  branch-prefix  letters, digits, . _ - /, ends in / or -   fc/
  base           a branch name                       (no default: the repo's own)
  merge-method   squash | merge | rebase             squash
  launch-mode    default | manual | plan | acceptEdits | auto   default
  fresh-at       a whole number 1..100, below fresh-hard        60
  fresh-hard     a whole number 1..100, above fresh-at          85
  wait-cap       minutes, a whole number 1..1440     60
  long-running   minutes, a whole number 1..1440     20
                 (minutes a working task may run with no commit before the
                 watcher's long-running event)
  low-memory     GB of free memory, a whole number 0..1024      4
                 (below it the watcher's low-memory event; 0 = off)
  validate       a command line that runs without a shell (validate.md); one row
                 per command, kept in order: add and remove, never set
  ship-command   a command line that runs without a shell; optional
  keep           what fc_clean.py never stops: "port <n>", a folder, a text found in
                 the program's command line, or "none"; one row each: add and
                 remove, never set. A local address (localhost:5180) is stored as
                 its port, a leading ~ as the home folder. Without a row fc_clean.py stop refuses to run

A command line may hold none of & | < > ^ % ; ` $ anywhere, inside a word or
inside quotes, since a .bat or .cmd program would hand it to cmd.exe; whitespace
inside it is kept as written. No value may hold a line break.

set replaces the key's row, or adds it at the end of the table. unset takes the
row out (every row of validate or keep). An unknown key, a value of
the wrong kind, or a | in a value is refused and nothing is written. Every line
the command does not change stays byte for byte, line endings included.

get prints the bare value (validate: one command per line) and exits 0; a key
with no row prints its default with exit 0 when it has one, else nothing with
exit 1. list and the changing commands print one JSON line.

Exit codes:
  0  done
  1  get: the key has no row and no default
  2  bad input: unknown key, a value of the wrong kind, a | in a value, set on
     validate, remove of a command that is not there
  4  config.md is missing, cannot be read or written, or has no table under
     a "# Config" heading

Python 3, standard library only.
"""

import argparse
import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fc_text  # type: ignore[import-not-found]  # noqa: E402

EXIT_OK = 0
EXIT_UNSET = 1
EXIT_BAD_INPUT = 2
EXIT_NO_FILE = 4

PREFIX_RE = re.compile(r"^[A-Za-z0-9._/-]{1,40}$")
BRANCH_RE = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/-]{1,200}(?<![./])$")
KEEP_PORT = re.compile(r"(?i)port\s+([0-9]{1,5})")
# A program of the user's own machine named by its address: localhost:5180, http://127.0.0.1:5180/x
KEEP_ADDRESS = re.compile(r"(?i)(?:https?://)?(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):([0-9]{1,5})(?:[/?#]\S*)?")
SHELL_MARKS = ("&", "|", "<", ">", "^", "%", ";", "`", "$")
LINE_BREAKS = ("\n", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " ")
KEYS = {
    "mode": {"choices": ("local-only", "direct-PR"), "default": None},
    "yolo": {"choices": ("on", "off"), "default": "off"},
    "branch-prefix": {"kind": "prefix", "default": "fc/"},
    "base": {"kind": "branch", "default": None},
    "merge-method": {"choices": ("squash", "merge", "rebase"), "default": "squash"},
    "launch-mode": {"choices": ("default", "manual", "plan", "acceptEdits", "auto"), "default": "default"},
    "fresh-at": {"kind": "number", "low": 1, "high": 100, "default": "60"},
    "fresh-hard": {"kind": "number", "low": 1, "high": 100, "default": "85"},
    "wait-cap": {"kind": "number", "low": 1, "high": 1440, "default": "60"},
    "long-running": {"kind": "number", "low": 1, "high": 1440, "default": "20"},
    "low-memory": {"kind": "number", "low": 0, "high": 1024, "default": "4"},
    "validate": {"kind": "command", "default": None, "many": True},
    "ship-command": {"kind": "command", "default": None},
    "keep": {"kind": "keep", "default": None, "many": True},
}
ORDER = ("mode", "yolo", "branch-prefix", "base", "merge-method", "launch-mode", "fresh-at", "fresh-hard", "wait-cap", "long-running", "low-memory", "validate", "ship-command", "keep")


class ConfigError(Exception):
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def check_value(key, value):
    """The value as it is stored, or ConfigError when it does not fit the key."""
    spec = KEYS.get(key)
    if spec is None:
        raise ConfigError(EXIT_BAD_INPUT, "unknown key %r; known: %s" % (key, ", ".join(ORDER)))
    value = str(value)
    if any(mark in value for mark in LINE_BREAKS):
        raise ConfigError(EXIT_BAD_INPUT, "a value is one line; %s holds a line break: %r" % (key, value))
    value = value.strip() if spec.get("kind") == "command" else " ".join(value.split())
    if "|" in value:
        raise ConfigError(EXIT_BAD_INPUT, "a value cannot hold a |, which would end the table cell: %r" % value)
    if not value:
        raise ConfigError(EXIT_BAD_INPUT, "%s needs a value; to take the row out use unset" % key)
    if "choices" in spec:
        if value not in spec["choices"]:
            raise ConfigError(EXIT_BAD_INPUT, "%s is one of %s, not %r" % (key, ", ".join(spec["choices"]), value))
        return value
    kind = spec["kind"]
    if kind == "number":
        if fc_text.number(value) is None or not spec["low"] <= fc_text.number(value) <= spec["high"]:
            raise ConfigError(EXIT_BAD_INPUT, "%s is a whole number from %d to %d, not %r" % (key, spec["low"], spec["high"], value))
        return str(fc_text.number(value))
    if kind == "prefix":
        if not fc_text.whole(PREFIX_RE, value) or value[-1] not in "/-" or value.startswith(("-", "/")) or ".." in value:
            raise ConfigError(EXIT_BAD_INPUT, "branch-prefix is letters, digits, . _ - /, ending in / or -, like fc/: not %r" % value)
        return value
    if kind == "branch":
        if not fc_text.whole(BRANCH_RE, value) or value.endswith(".lock"):
            raise ConfigError(EXIT_BAD_INPUT, "base is a branch name like main: not %r" % value)
        return value
    if kind == "keep":
        if value.lower() == "none":
            return "none"
        port = KEEP_PORT.fullmatch(value) or KEEP_ADDRESS.fullmatch(value)
        if port and 1 <= int(port.group(1)) <= 65535:
            return "port %d" % int(port.group(1))
        if port or re.match(r"(?i)ports?\b", value) or re.fullmatch(r"[\d\s,:]+", value):
            raise ConfigError(EXIT_BAD_INPUT, "a kept port is one row like: port 5180; not %r" % value)
        # fc_clean.py compares with full paths and command lines, which hold no ~
        return os.path.expanduser(value) if value.startswith("~") else value
    try:
        argv = shlex.split(value, posix=True)
    except ValueError as error:
        raise ConfigError(EXIT_BAD_INPUT, "%s cannot be split into words: %s" % (key, error))
    if not argv:
        raise ConfigError(EXIT_BAD_INPUT, "%s is empty" % key)
    for mark in SHELL_MARKS:
        if mark in value:
            raise ConfigError(EXIT_BAD_INPUT, "%s %r holds %r, which a shell or cmd.exe would read as an operator; validate.md: commands run without one" % (key, value, mark))
    return value


def config_path(repo):
    return os.path.join(os.path.abspath(repo or "."), ".firstclaude", "config.md")


def split_cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def load(path):
    """(lines, doc, rows, last): rows are (line index, key, value) of the table under "# Config"."""
    try:
        doc = fc_text.read(path)
    except FileNotFoundError:
        raise ConfigError(EXIT_NO_FILE, "no %s: set the repo up first with fc_init.py" % path)
    except fc_text.NotUtf8 as error:
        raise ConfigError(EXIT_NO_FILE, str(error))
    except OSError as error:
        raise ConfigError(EXIT_NO_FILE, "cannot read %s: %s" % (path, error))
    lines = list(doc.lines)
    rows = []
    inside = False
    header = None
    last = -1
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#"):
            if header is not None:
                break
            inside = stripped.lstrip("#").strip().lower() == "config"
            continue
        if not inside:
            continue
        if not stripped.startswith("|"):
            if header is not None and stripped:
                break
            continue
        cells = split_cells(stripped)
        if header is None:
            header = index
            last = index
            continue
        last = index
        if all(set(c) <= set("-: ") for c in cells):
            continue
        # the value is everything after the key's cell, as fc_validate.py reads it
        key, _, rest = stripped[1:].partition("|")
        value = rest.strip()
        if value.endswith("|"):
            value = value[:-1].strip()
        if len(value) > 1 and value.startswith("`") and value.endswith("`"):
            value = value[1:-1].strip()
        rows.append((index, key.strip().strip("`").strip().lower(), value))
    if header is None:
        raise ConfigError(EXIT_NO_FILE, "%s has no table under a `# Config` heading" % path)
    return lines, doc, rows, last


def save(path, lines, doc):
    """Write lines back through fc_text.py: the lines not changed keep their bytes and endings."""
    try:
        fc_text.write(path, doc, lines)
    except OSError as error:
        raise ConfigError(EXIT_NO_FILE, "cannot write %s: %s" % (path, error))


def values(rows):
    found = {}
    for _, key, value in rows:
        if KEYS.get(key, {}).get("many"):
            found.setdefault(key, []).append(value)
        elif key not in found:
            found[key] = value
    return found


def snapshot(path, rows):
    found = values(rows)
    shown = {}
    for key in ORDER:
        if key in found:
            shown[key] = found[key]
        elif KEYS[key].get("many"):
            shown[key] = []
        else:
            shown[key] = KEYS[key]["default"]
    unknown = sorted(k for k in found if k not in KEYS)
    record = {"file": path, "config": shown, "unset": [k for k in ORDER if k not in found]}
    if unknown:
        record["unknown_keys"] = unknown
    return record


def cross_check(found, key, value):
    """fresh-at stays below fresh-hard. A stored row that is no number is a damaged file, exit 4."""
    if key not in ("fresh-at", "fresh-hard"):
        return
    numbers = {}
    for name in ("fresh-at", "fresh-hard"):
        stored = value if name == key else (found.get(name) or KEYS[name]["default"])
        if fc_text.number(str(stored)) is None or fc_text.number(str(stored)) < 0:
            raise ConfigError(EXIT_NO_FILE, "config.md has a damaged %s row, %r, not a whole number; fix it with fc_config.py set %s <n> first" % (name, stored, name))
        numbers[name] = fc_text.number(str(stored))
    at, hard = numbers["fresh-at"], numbers["fresh-hard"]
    if at >= hard:
        raise ConfigError(EXIT_BAD_INPUT, "fresh-at (%d) must stay below fresh-hard (%d)" % (at, hard))


def set_key(repo, key, value):
    if KEYS.get(key, {}).get("many"):
        raise ConfigError(EXIT_BAD_INPUT, "%s holds one row per value: use add and remove" % key)
    value = check_value(key, value)
    path = config_path(repo)
    lines, doc, rows, last = load(path)
    cross_check(values(rows), key, value)
    old = None
    for index, name, current in rows:
        if name == key:
            old = current
            lines[index] = "| %s | %s |" % (key, value)
            break
    else:
        lines.insert(last + 1, "| %s | %s |" % (key, value))
    if old != value:
        save(path, lines, doc)
    _, _, rows, _ = load(path)
    return dict(snapshot(path, rows), command="set", key=key, value=value, was=old, changed=old != value)


def words(command):
    """The one form add and remove compare: the command's words as shlex splits them.

    Spacing between words does not count, spacing inside quotes does; a row that
    cannot be split compares by its stripped text."""
    try:
        return tuple(shlex.split(command, posix=True))
    except ValueError:
        return (command.strip(),)


def add_command(repo, key, value):
    if not KEYS.get(key, {}).get("many"):
        raise ConfigError(EXIT_BAD_INPUT, "add is for validate and keep; use set for %s" % key)
    value = check_value(key, value)
    path = config_path(repo)
    lines, doc, rows, last = load(path)
    if any(words(current) == words(value) for current in values(rows).get(key, [])):
        return dict(snapshot(path, rows), command="add", key=key, value=value, changed=False, note="already there")
    lines.insert(last + 1, "| %s | %s |" % (key, value))
    save(path, lines, doc)
    _, _, rows, _ = load(path)
    return dict(snapshot(path, rows), command="add", key=key, value=value, changed=True)


def remove_command(repo, key, value):
    if not KEYS.get(key, {}).get("many"):
        raise ConfigError(EXIT_BAD_INPUT, "remove is for validate and keep; use unset for %s" % key)
    value = str(value).strip()
    path = config_path(repo)
    lines, doc, rows, _ = load(path)
    hits = [index for index, name, current in rows if name == key and words(current) == words(value)]
    if not hits and key == "keep" and value:
        # localhost:5180 and ~/demo are stored in another spelling: find them by it
        hits = [index for index, name, current in rows if name == key and words(current) == words(check_value(key, value))]
    if not hits:
        raise ConfigError(EXIT_BAD_INPUT, "no %s row %r" % (key, value))
    del lines[hits[0]]
    save(path, lines, doc)
    _, _, rows, _ = load(path)
    return dict(snapshot(path, rows), command="remove", key=key, value=value, changed=True)


def unset_key(repo, key):
    if key not in KEYS:
        raise ConfigError(EXIT_BAD_INPUT, "unknown key %r; known: %s" % (key, ", ".join(ORDER)))
    path = config_path(repo)
    lines, doc, rows, _ = load(path)
    hits = [index for index, name, _ in rows if name == key]
    for index in reversed(hits):
        del lines[index]
    if hits:
        save(path, lines, doc)
    _, _, rows, _ = load(path)
    record = dict(snapshot(path, rows), command="unset", key=key, changed=bool(hits))
    if KEYS[key]["default"] is not None:
        record["note"] = "a missing %s row stands for its default, %s" % (key, KEYS[key]["default"])
    return record


def get_key(repo, key):
    if key not in KEYS:
        raise ConfigError(EXIT_BAD_INPUT, "unknown key %r; known: %s" % (key, ", ".join(ORDER)))
    _, _, rows, _ = load(config_path(repo))
    found = values(rows)
    if key in found:
        return found[key], EXIT_OK
    if KEYS[key].get("many"):
        return [], EXIT_OK
    if KEYS[key]["default"] is not None:
        return KEYS[key]["default"], EXIT_OK
    return None, EXIT_UNSET


def emit(record):
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description="firstclaude: read and change one key of .firstclaude/config.md.",
                                     epilog="The keys, their values and the exit codes: see the top of this file.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    part = sub.add_parser("get")
    part.add_argument("key")
    part = sub.add_parser("set")
    part.add_argument("key")
    part.add_argument("value")
    for name in ("add", "remove"):
        part = sub.add_parser(name, help="a validate or keep row")
        part.add_argument("key")
        part.add_argument("value")
    part = sub.add_parser("unset")
    part.add_argument("key")
    for part in sub.choices.values():
        part.add_argument("--repo", default=".", help="the repo root (default: the current folder)")
    args = parser.parse_args(argv)
    try:
        if args.command == "get":
            value, code = get_key(args.repo, args.key)
            if isinstance(value, list):
                for line in value:
                    sys.stdout.write(line + "\n")
            elif value is not None:
                sys.stdout.write(value + "\n")
            return code
        if args.command == "list":
            _, _, rows, _ = load(config_path(args.repo))
            emit(dict(snapshot(config_path(args.repo), rows), command="list"))
        elif args.command == "set":
            emit(set_key(args.repo, args.key, args.value))
        elif args.command == "add":
            emit(add_command(args.repo, args.key, args.value))
        elif args.command == "remove":
            emit(remove_command(args.repo, args.key, args.value))
        else:
            emit(unset_key(args.repo, args.key))
        return EXIT_OK
    except ConfigError as error:
        if args.command == "get":
            sys.stdout.write(error.message + "\n")
        else:
            emit({"command": args.command, "error": error.message, "exit": error.code})
        return error.code


if __name__ == "__main__":
    sys.exit(main())
