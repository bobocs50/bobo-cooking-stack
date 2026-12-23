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

fb_afk_contract.py - the one owner of the away-posture record (firstmate: bin/fm-afk-contract.sh): its schema, the owner's away
words recorded verbatim, the read-back, the entry announcement, the spend cap, and the archive at return.

POSTURE. Away mode is a posture of the one firstboat session, recorded in .afk-contract in firstboat's folder and never inferred
from chat. While an away record exists the owner is away; their first real message archives it. Being away changes how the owner is
informed and what happens at a decision that is theirs, never the authority set.

AWAY OR QUIET. A quiet entry (FB_AFK_MODE=quiet) marks the record with `mode: quiet`: the owner is present there, so it holds
nothing and its spend cap binds nothing. Any record without a valid quiet mode reads as away. An away entry over a quiet record
rewrites it as away; a quiet entry never turns a standing away record quiet.

THE RECORD IS THE WORDS. They are recorded verbatim and no parser reads them. HARD RULE: destructive, irreversible, and
security-sensitive actions are never pre-authorizable whatever the words say.

RECORD (written only by this script, parsed only here):
  version: 2
  entered: <UTC ISO 8601>
  entered_epoch: <seconds>
  expected_return: <UTC ISO 8601> | -
  reach_channels: none
  reach_announced: <the one-sentence reach announcement>
  spend_max_concurrent_workers: <n>
  spend_limit_dollars: <dollars>  firstboat's own addition, only with --limit
  confirmed: <UTC ISO 8601>       when this mandate was recorded
  confirmed_epoch: <seconds>
  mode: quiet                     only on a quiet entry
  words: | or |-                  the words, verbatim, each line behind two spaces (or `words: -` without words);
    <line>                        `|` keeps a final newline and `|-` records that there was none
A version 1 record still reads; its clauses:, refused: and merge_grants: sections are ignored. Archived records lie in afk-contracts/
as <entered_epoch>.afk-contract, replaced ones as <entered_epoch>-superseded-<confirmed_epoch>.afk-contract.

SPEND CAP. It bounds how many ordinary workers run at once while an away record stands; fb_boat.py refuses a new boat, and the waking
of a stopped one, once that many run. An ordinary worker is a crew boat that may cost money now (fb_task.COUNTS_AS_RUNNING); the
template boat and the night boat's own boat are not. Without --spend, entry records the count standing at that moment, never less
than FB_AFK_CONTRACT_SPEND_DEFAULT. With --limit the record also holds dollars for the time since entry: the worst case, as
`fb_boat.py order --limit` counts it.

Usage:
  fb_afk_contract.py enter [--words-file <path> | --words <text>]
      [--expected-return <UTC ISO 8601>] [--spend <n>] [--limit <dollars>]
    Write the record now, then print the entry announcement and the read-back. With no words while a record stands, this is a
    refresh that leaves the standing record untouched; new words replace the mandate, carry the session entry forward, and
    archive the superseded record.
  fb_afk_contract.py readback
  fb_afk_contract.py mode [--path <record>]        away or quiet; exit 1 with no record
  fb_afk_contract.py field <name> [--path <record>]
  fb_afk_contract.py words [--path <record>]
  fb_afk_contract.py validate [--path <record>]    exit 0 when the record is readable and complete
  fb_afk_contract.py live-workers                  the ordinary worker count right now
  fb_afk_contract.py archive                       move the record aside; print its path
  fb_afk_contract.py archived <entered_epoch>      print that archived record's path
Exit codes: 0 done, 1 refused or failed (nothing was changed), 2 a usage error.
"""

import calendar
import contextlib
import os
import re
import shutil
import sys
import time

import fb_common
import fb_task

FB_AFK_CONTRACT_VERSION = 2
FB_AFK_CONTRACT_READABLE_VERSIONS = ("1", "2")   # older record versions are read, never written
FB_AFK_CONTRACT_REACH_ANNOUNCED = "No phone channel is configured; anything that needs you waits for your return."
FB_AFK_CONTRACT_SPEND_DEFAULT = 4
FB_AFK_CONTRACT_QUIET_HOLDS_NOTHING = (
    "you are present, so nothing waits for your return: every action you ask for, a local landing or a merge included, proceeds now "
    "under ordinary attended authority, and quiet mode changes only which updates reach this conversation.")
LOCK_TIMEOUT = 120.0
LEGACY_SECTIONS = ("clauses:", "refused:", "merge_grants:")
RETIRED_FLAGS = ("--action", "--object", "--when", "--stop", "--grant")


class ContractError(Exception):
    """A refusal: its text goes to stderr, code is the exit code."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def usage_error(message):
    return ContractError(message, 2)


def log(message):
    sys.stderr.write("fb-afk-contract: %s\n" % message)


# ---------------------------------------------------------------- paths, posture, count

def contract_path():
    return os.path.join(fb_common.home(), ".afk-contract")


def legacy_proposal_path():
    return contract_path() + ".proposed"


def archive_dir():
    return os.path.join(fb_common.home(), "afk-contracts")


def live_ordinary_workers(state):
    """The one implementation of the count: the entry default and the refusal of fb_boat.py both read it."""
    return sum(1 for boat in state["boats"] if boat.get("kind") not in ("captain", "template") and boat["state"] in fb_task.COUNTS_AS_RUNNING)


def entry_spend_default():
    return max(live_ordinary_workers(fb_common.load()), FB_AFK_CONTRACT_SPEND_DEFAULT)


def record_mode(path):
    return "quiet" if read_field(path, "mode") == "quiet" else "away"


def away_present():
    """An away record stands: the owner is away. A quiet record is an owner who is there; a record that cannot be read counts as away."""
    path = contract_path()
    if not os.path.isfile(path):
        return False
    try:
        return record_mode(path) == "away"
    except ContractError:   # archived in between
        return False
    except (OSError, UnicodeDecodeError):
        return True


def away_caps():
    """{"workers", "dollars" or None, "since"} of a valid away record, else None: no record, a quiet one, or a damaged one caps nothing."""
    path = contract_path()
    if not os.path.isfile(path):
        return None
    try:
        validate(path)
        if record_mode(path) != "away":
            return None
        dollars = read_field(path, "spend_limit_dollars")
        return {"workers": int(read_field(path, "spend_max_concurrent_workers")), "dollars": float(dollars) if dollars else None,
                "since": int(read_field(path, "entered_epoch"))}
    except (ContractError, OSError, ValueError):   # archived meanwhile, or not readable
        return None


@contextlib.contextmanager
def contract_lock():
    """The mutating commands hold this lock across their change. Nobody goes on without it: the wait has an end, and then it refuses."""
    timeout = float(os.environ.get("FB_TEST_AFK_CONTRACT_LOCK_TIMEOUT") or LOCK_TIMEOUT)
    held = fb_common.locked(contract_path(), wait=timeout)
    try:
        held.__enter__()
    except fb_common.FirstboatError:
        try:
            pid = fb_common.read_text(contract_path() + ".lock").split()[0]
        except (OSError, IndexError):
            pid = ""
        if pid:
            raise ContractError("the away-posture record is locked by live process %s (another change to this record); nothing was changed" % pid)
        raise ContractError("could not take the away-posture record lock at %s.lock; nothing was changed" % contract_path())
    try:
        yield
    finally:
        held.__exit__(None, None, None)


# ---------------------------------------------------------------- record writing

def iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def valid_iso(text):
    match = re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2})(:[0-9]{2})?Z", text or "")
    if not match:
        return False
    try:
        calendar.timegm(time.strptime(match.group(1) + (match.group(2) or ":00"), "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return False
    return True


def render_record(given, entered, entered_epoch, confirmed_epoch, mode):
    lines = ["version: %d" % FB_AFK_CONTRACT_VERSION, "entered: " + entered, "entered_epoch: %s" % entered_epoch,
             "expected_return: " + given["expected_return"], "reach_channels: none", "reach_announced: " + FB_AFK_CONTRACT_REACH_ANNOUNCED,
             "spend_max_concurrent_workers: %s" % given["spend"]]
    if given["limit"] is not None:
        lines.append("spend_limit_dollars: %.2f" % given["limit"])
    lines += ["confirmed: " + iso(confirmed_epoch), "confirmed_epoch: %d" % confirmed_epoch]
    if mode == "quiet":
        lines.append("mode: quiet")
    words = given["words"]
    if words:
        keeps_final = words.endswith("\n")
        lines.append("words: |" if keeps_final else "words: |-")
        lines += ["  " + line for line in (words[:-1] if keeps_final else words).split("\n")]
    else:
        lines.append("words: -")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- record reading (the only parser)

def record_lines(path):
    lines = fb_common.retry_permission(lambda: fb_common.read_text(path)).split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def read_field(path, name):
    """The value of the first line `<name>: ...`, or "" when there is none."""
    if not os.path.isfile(path):
        raise ContractError("no record at %s" % path)
    return next((line[len(name) + 2:] for line in record_lines(path) if line.startswith(name + ": ")), "")


def read_words(path):
    """The words, byte for byte. Any line behind the words field that is not a stored line is damage: refused, never cut short."""
    if not os.path.isfile(path):
        raise ContractError("no record at %s" % path)

    def damaged(reason):
        return ContractError("record %s has an invalid words block: %s" % (path, reason))

    version, header, stored = read_field(path, "version"), None, []
    for line in record_lines(path):
        if header is None:
            if line in ("words: |", "words: |-", "words: -"):
                header = line
            continue
        if line and not line.startswith(" "):
            if version != "1" or line not in LEGACY_SECTIONS:
                raise damaged("the line after the stored words is neither a stored line nor a section this record version ends the block at: " + line)
            break
        if header != "words: -" and line.startswith("  "):
            stored.append(line[2:])
            continue
        raise damaged("a line after the words field is not a stored line with its two-space record prefix")
    if header is None:
        raise damaged("the words field is missing")
    if header != "words: -" and not stored:
        raise damaged("the block indicator has no stored lines")
    return "\n".join(stored) + ("\n" if header == "words: |" else "")


def validate(path):
    """Raises ContractError unless the version is one this script reads and every required field and the words block are there."""
    version = read_field(path, "version")
    if version not in FB_AFK_CONTRACT_READABLE_VERSIONS:
        raise ContractError("record %s carries version '%s', expected one of %s; refusing to read it"
                            % (path, version or "none", ", ".join(FB_AFK_CONTRACT_READABLE_VERSIONS)))

    def number(name):
        return re.fullmatch(r"[0-9]+", read_field(path, name))

    expected, limit = read_field(path, "expected_return"), read_field(path, "spend_limit_dollars")
    for good, what in (
            (valid_iso(read_field(path, "entered")), "no valid entered time"),
            (number("entered_epoch"), "no entered_epoch"),
            (expected == "-" or valid_iso(expected), "no valid expected_return"),
            (read_field(path, "reach_channels") == "none", "no valid reach_channels"),
            (read_field(path, "reach_announced"), "no reach announcement"),
            (number("spend_max_concurrent_workers") and int(read_field(path, "spend_max_concurrent_workers")), "no valid spend cap"),
            (not limit or re.fullmatch(r"[0-9]+\.[0-9]{2}", limit), "an invalid spend limit"),
            (read_field(path, "mode") in ("", "quiet"), "an invalid mode"),
            (next((line for line in record_lines(path) if line.startswith("words: ")), "") in ("words: -", "words: |", "words: |-"), "no valid words field")):
        if not good:
            raise ContractError("record %s has %s" % (path, what))
    read_words(path)
    if not valid_iso(read_field(path, "confirmed")):
        raise ContractError("record %s has no valid confirmed time" % path)
    if not number("confirmed_epoch"):
        raise ContractError("record %s has no confirmed_epoch" % path)


# ---------------------------------------------------------------- rendering

def given_or_not(expected):
    return "not given" if expected == "-" else expected


def render_readback(path):
    """The record's content and nothing else. It never asks for a go: the record already stands when it is printed."""
    words = read_words(path)
    if record_mode(path) == "quiet":
        out = ["Quiet mode (recorded):", "  entered: " + read_field(path, "entered"), "  holds: none - " + FB_AFK_CONTRACT_QUIET_HOLDS_NOTHING]
    else:
        limit = read_field(path, "spend_limit_dollars")
        out = ["Away posture (recorded):", "  entered: " + read_field(path, "entered"),
               "  expected return: " + given_or_not(read_field(path, "expected_return")),
               "  spend cap: %s concurrent workers" % read_field(path, "spend_max_concurrent_workers")]
        out += ["  spend limit: $%s of rented boat time while you are away" % limit] if limit else []
        out.append("  reach: hold-for-return only. " + read_field(path, "reach_announced"))
    if words:
        out.append("  your words (verbatim):")
        out += ["    " + line for line in (words[:-1] if words.endswith("\n") else words).split("\n")]
    else:
        out.append("  your words: (none)")
    return "\n".join(out) + "\n"


def render_announcement(path):
    if record_mode(path) == "quiet":
        return "Quiet mode recorded at %s: %s Only an explicit /quiet off ends it.\n" % (read_field(path, "confirmed"), FB_AFK_CONTRACT_QUIET_HOLDS_NOTHING)
    if read_words(path):
        mandate = ("Your away instructions are recorded verbatim; the away session will carry them out where it can, and anything it is unsure of, "
                   "or that needs you, waits for your return.")
    else:
        mandate = "No away instructions were recorded; the away session acts on standing authority only, and anything that needs you waits for your return."
    limit = read_field(path, "spend_limit_dollars")
    return ("Away posture recorded at %s: hold-for-return only. %s %s Destructive, irreversible, and security-sensitive actions are never "
            "pre-authorizable, whatever the words say. Expected return: %s. Spend cap: %s concurrent workers.%s\n"
            % (read_field(path, "confirmed"), read_field(path, "reach_announced"), mandate, given_or_not(read_field(path, "expected_return")),
               read_field(path, "spend_max_concurrent_workers"), " Spend limit: $%s of rented boat time." % limit if limit else ""))


# ---------------------------------------------------------------- subcommands

def parse_inputs(args):
    given = {"words": "", "expected_return": "-", "spend": None, "limit": None, "scalars": False}
    words_file, args = None, list(args)
    needs = {"--words-file": "a path", "--words": "text", "--expected-return": "a UTC ISO 8601 time", "--spend": "a positive integer",
             "--limit": "a number of dollars"}
    while args:
        flag = args.pop(0)
        if flag.split("=")[0] in RETIRED_FLAGS:
            raise usage_error("%s was retired: the captain's away words are the whole mandate, so pass them with --words or --words-file and nothing else" % flag)
        if flag not in needs:
            raise usage_error("unknown option '%s'" % flag)
        if not args:
            raise usage_error("%s requires %s" % (flag, needs[flag]))
        value = args.pop(0)
        if flag == "--words-file":
            words_file = value
        elif flag == "--words":
            given["words"] = value
        elif flag == "--expected-return":
            if not valid_iso(value):
                raise usage_error("--expected-return must be UTC ISO 8601 (YYYY-MM-DDTHH:MM[:SS]Z), got '%s'" % value)
            given.update(expected_return=value, scalars=True)
        elif flag == "--spend":
            if not re.fullmatch(r"[0-9]+", value) or not int(value):
                raise usage_error("--spend must be a positive integer, got '%s'" % value)
            given.update(spend=int(value), scalars=True)
        else:
            if not re.fullmatch(r"[0-9]+(\.[0-9]{1,2})?", value) or not float(value):
                raise usage_error("--limit must be dollars above 0, such as 2 or 2.50, got '%s'" % value)
            given.update(limit=float(value), scalars=True)
    if words_file is not None:
        if not os.path.isfile(words_file):
            raise usage_error("words file not found: %s" % words_file)
        with open(words_file, "rb") as handle:
            try:
                given["words"] = handle.read().decode("utf-8")
            except UnicodeDecodeError:
                raise usage_error("the words file is not UTF-8: %s" % words_file)
    if given["spend"] is None:
        given["spend"] = entry_spend_default()
    return given


def archive_target(record, stamp=None):
    os.makedirs(archive_dir(), exist_ok=True)
    epoch = read_field(record, "entered_epoch")
    epoch = epoch if re.fullmatch(r"[0-9]+", epoch) else "%d" % time.time()
    if stamp is None:
        return os.path.join(archive_dir(), epoch + ".afk-contract")
    target = os.path.join(archive_dir(), "%s-superseded-%d.afk-contract" % (epoch, stamp))
    return target if not os.path.exists(target) else os.path.join(archive_dir(), "%s-superseded-%d-%d.afk-contract" % (epoch, stamp, os.getpid()))


def remove(path):
    with contextlib.suppress(OSError):
        os.remove(path)


def cmd_enter(given):
    record, mode, standing = contract_path(), "quiet" if os.environ.get("FB_AFK_MODE") == "quiet" else "away", None
    if os.path.isfile(record):
        validate(record)
        standing = record_mode(record)
        mode = mode if standing == "quiet" else "away"
    if standing == mode and not given["words"]:
        log("%s already recorded at %s; a refresh leaves it untouched" % ("quiet mode" if standing == "quiet" else "away posture", read_field(record, "entered")))
        if given["scalars"]:
            log("the expected return and spend cap given with this refresh were not applied; enter new words to replace the mandate")
        remove(legacy_proposal_path())
        return render_announcement(record) + render_readback(record)
    now = int(time.time())
    entered, entered_epoch = iso(now), now
    if standing == mode:   # a replacement carries the session entry forward; quiet mode becoming away starts the away session now
        entered, entered_epoch = read_field(record, "entered"), read_field(record, "entered_epoch")
    staged, archived = "%s.entering.%d" % (record, os.getpid()), None
    try:
        fb_common.write_text(staged, render_record(given, entered, entered_epoch, now, mode))
        validate(staged)
        if standing:
            archived = archive_target(record, now)
            copying = "%s.archiving.%d" % (archived, os.getpid())
            try:   # copied under another name first, so a failed copy never leaves half an archive
                shutil.copy2(record, copying)
                os.replace(copying, archived)
            finally:
                remove(copying)
        try:
            fb_common.retry_permission(lambda: os.replace(staged, record))
        except OSError:
            if archived:
                remove(archived)
            raise
    finally:
        remove(staged)
    if archived and standing == mode:
        log("replaced the earlier %s; its record is archived at %s" % ("quiet mode" if standing == "quiet" else "away posture", archived))
    elif archived:
        log("quiet mode became the away posture; the quiet record is archived at %s" % archived)
    remove(legacy_proposal_path())
    return render_announcement(record) + render_readback(record)


def cmd_archive():
    record = contract_path()
    if not os.path.isfile(record):
        return ""
    try:
        validate(record)
    except ContractError as error:
        log(error)
        raise ContractError("away-posture record at %s is invalid; refusing to archive" % record)
    target = archive_target(record)
    fb_common.retry_permission(lambda: os.replace(record, target))
    return target + "\n"


def select_path(args):
    path, args = contract_path(), list(args)
    while args:
        flag = args.pop(0)
        if flag == "--proposal":
            raise usage_error("--proposal was retired with the wait-for-go gate: /afk writes the record directly, so read the record itself")
        if flag != "--path" or not args:
            raise usage_error("only --path <record> may follow (see --help)")
        path = args.pop(0)
    return path


def usage():
    return __doc__[__doc__.index("Usage:"):]


def command(name, args):
    """The text of one command; raises ContractError."""
    if name == "enter":
        given = parse_inputs(args)
        with contract_lock():
            return cmd_enter(given)
    if name in ("propose", "confirm"):
        raise usage_error("'%s' was retired with the wait-for-go gate: /afk is itself the go, so run 'enter' to write the record in the same turn" % name)
    if name in ("clauses", "flags", "refused", "grants"):
        raise usage_error("'%s' was retired with the clause and merge-grant apparatus: the record is the captain's words (read them with 'words' or 'readback')" % name)
    if name == "readback":
        if args:
            select_path(args)
            raise usage_error("readback takes no arguments")
        return render_readback(contract_path())
    if name == "field" and args:
        value = read_field(select_path(args[1:]), args[0])
        return value + "\n" if value else ""
    if name == "words":
        return read_words(select_path(args))
    if name == "mode":
        path = select_path(args)
        if not os.path.isfile(path):
            raise ContractError("no record at %s" % path)
        return record_mode(path) + "\n"
    if name == "validate":
        validate(select_path(args))
        return ""
    if name == "live-workers" and not args:
        return "%d\n" % live_ordinary_workers(fb_common.load())
    if name == "archive" and not args:
        with contract_lock():
            return cmd_archive()
    if name == "archived" and len(args) == 1:
        path = os.path.join(archive_dir(), os.path.basename(args[0]) + ".afk-contract")
        if not os.path.isfile(path):
            raise ContractError("no archived record for entered_epoch %s" % args[0])
        return path + "\n"
    raise usage_error("not a command, or wrong arguments: %s\n%s" % (" ".join([name] + args), usage()))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")   # the words come out byte for byte, on Windows too
    if argv and (argv[0] == "help" or "--help" in argv or "-h" in argv):
        sys.stdout.write(usage())
        return 0
    if not argv:
        sys.stderr.write(usage())
        return 2
    try:
        sys.stdout.write(command(argv[0], argv[1:]))
        return 0
    except ContractError as error:
        log(error)
        return error.code
    except (OSError, UnicodeDecodeError, fb_common.FirstboatError) as error:
        log(error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
