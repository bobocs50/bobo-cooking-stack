#!/usr/bin/env python3
"""fb_boat.py - start, stop, renew and delete the rented boats. The only script that runs the `boat` program.

  order --max N [--limit D] [--hours H]   the most boats at once (1 to 30), dollars in any 24 hours, hours until a
                                     boat stops by itself; not named: 5 dollars and 1 hour, whatever the last order said.
                                     Takes the session lock first (fc_session_lock.py); refused, exit 3, for a second session
  ready                              can boats be ordered: {"ready", "boat", "template", "why"}, and the next step of the setup:
                                     {"step": install | sign-in | adopt | template | null, "say": that step for the user}; reads
                                     only: it lists the boats (with ready false, firstboat orders no boat)
  set <key> <value> | settings       one setting (boat max limit ttl size template from mode view) | show them
  allow --repo P --words W [--name N] | disallow --name N | projects
  pull-requests --name P --to on|off --words W   land this project's tasks as pull requests on GitHub (fb_pull.py); off by default
  start --task S [--wait SECONDS]    one new boat for one waiting task, copied from the template
  list [--all] | sync                the ledger | compare the ledger with the real boats
  stop|resume|extend --boat B        resume takes --wait too
  delete --boat B [--discard W]      only when the work was fetched, or with the owner's words
  clean [--look]                     delete what is left over and holds nothing, and show every boat of the account in plain words
  keep --boat B [--off]              name a boat (also one of the owner's) as kept: it is never offered or deleted | end that
  view --boat B                      open the boat's desktop in the browser, with its terminal in front (Claude or the night's
                                     page, read only; also while the night boat is on duty)
  spend                              dollars spent, and the worst case
  cost                               plain text for /firstboat cost: the last 24 hours, what runs, this order per task, 30 days,
                                     the night (fb_money.py); reads only
  template-make | template-save      make the template every boat is copied from: a saved snapshot ($100 plan), or the stopped
                                     template boat itself (boat fork, any plan); template-make also renews it, and takes over one
                                     that another computer made on this account
  template-adopt                     take over the template boat that is on the account already: switch it on, check its logins, stop it;
                                     then boats are copied from it, without a new login

While the owner is away (fb_afk_contract.py) start and resume also refuse over the caps of the away record: exit 8 for its number of
boats, exit 9 for its dollars.

Money and work are guarded here: a place and the worst-case cost are reserved under the state's lock before
anything is paid for; a lost answer never leads to a second paid boat; only a boat that is in the ledger AND
carries its label in the live list is ever touched; unfetched work is never deleted without the owner's words.

Extra keys in a boat's row: since (epoch of the last change of state), call (the call that is under way, or whose
answer was lost), deleting (epoch of the last delete call; it counts while call is "delete"), checked (the copy has its
Claude login and no GitHub login), lost_work (text, when it vanished).
The state's key kept is {id: name} of the boats that were named as kept.
FIRSTBOAT_PAUSE is a factor for all waiting times (the tests set it near 0).
"""

import argparse
import base64
import calendar
import contextlib
import fnmatch
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import time
import webbrowser

import fb_common
import fb_task
import fc_lease_lib
from fb_common import (BAD_INPUT, LIMIT_REACHED, MAX_REACHED, RATE_LIMITED, REFUSED, UNREACHABLE,
                       FirstboatError, find_boat, find_task)

REMOTE_HOME = "/home/user"
REMOTE = "/home/user/firstboat"

PRICES = {"small": 0.018, "default": 0.036, "large": 0.072, "xlarge": 0.20}   # dollars an hour
OVER = ("deleted", "gone")
COUNTED = ("starting", "running", "stopping", "unknown", "error")
WINDOW = 24 * 3600
LABEL = "firstboat"
TEMPLATE_BOAT = "firstboat-template"
CAPTAIN_BOAT = "firstboat-night"
MAX_BOATS, MAX_LIMIT, MIN_TTL, MAX_TTL = 30, 100.0, 600, 86400
TEMPLATE_DAYS = 10          # a stopped template boat is switched on and off again when it was not on for so long (Boat keeps a stopped boat"s data at least 14 days)
WAYS = ("auto", "snapshot", "boat")

NEW_TIMEOUT, LIST_TIMEOUT, SNAPSHOT_TIMEOUT, CALL_TIMEOUT = 300, 30, 1800, 120
ASK_TIMEOUT = 15             # Boat's own numbers for /firstboat cost: a short wait, ours are shown anyway
SECONDS_PER_DOLLAR = 100000  # weighted seconds of Boat's billing per dollar, as `boat usage` said on 2026-12-17
SETTLE_AGE = 600             # seconds before a reservation without an answer may be closed
DEFAULT_WAIT = 180           # seconds to wait in total when the start limit is full
RETRY_DEFAULT, RETRY_CAP = 15, 60
SETTLE_PAUSES = (1, 3, 5, 8)                       # looking for a boat whose answer was lost
RETRY_PAUSES = (0, 1, 3)                           # reading the list before another try
ANSWER_PAUSES = (0, 2, 3, 5, 5, 10, 10, 10, 10)    # a new boat that does not answer yet
STOP_PAUSES = (0, 1, 2, 3, 4, 5, 5, 5)
DELETE_PAUSES = (0, 1, 2, 4, 8)

LIVE_STATES = {"stopping": "stopping", "archiving": "stopping", "stopped": "stopped", "archived": "stopped", "error": "error"}
LIVE_STATES.update(dict.fromkeys(("ready", "idle", "running", "cloning", "init", "provisioning", "provisioned"), "running"))
BOAT_ID = re.compile(r"bx_[A-Za-z0-9_-]{1,80}")
PLAIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")
LOGIN_FILES = (".env*", "*.env", "*.pem", "id_rsa*", "id_ed25519*", "id_ecdsa*", "*.key", "credentials*.json", "service-account*.json",
               "*.pfx", "*.p12", ".npmrc", ".netrc", ".git-credentials")


def pause(seconds):
    time.sleep(seconds * float(os.environ.get("FIRSTBOAT_PAUSE") or 1))


def now_epoch():
    return int(time.time())


# ---------------------------------------------------------------- the boat program

class BoatError(FirstboatError):
    """The boat program said no, or said nothing. status and reason come from its error line."""

    def __init__(self, message, status=None, reason="", retry_after=None, records=()):
        super().__init__(self.exit_code, message)
        self.status, self.reason, self.retry_after, self.records = status, reason, retry_after, records


class Unreachable(BoatError):
    """No usable answer: the call may or may not have been carried out."""
    exit_code = UNREACHABLE


class Declined(BoatError):
    """A clear no (4xx): nothing was done, and trying again does not help."""
    exit_code = REFUSED


class RateLimited(BoatError):
    """The start limit is full: nothing was done, and trying later helps."""
    exit_code = RATE_LIMITED


def find_program(wanted=None):
    """The path of the boat program. A place that was named and is empty is an error, never skipped."""
    for source, path in (("the caller", wanted), ("the setting boat", None if wanted else fb_common.load()["settings"]["boat"]),
                         ("BOAT_BIN", os.environ.get("BOAT_BIN"))):
        if path:
            path = os.path.expanduser(path)
            if os.path.isfile(path):
                return os.path.abspath(path)
            raise FirstboatError(BAD_INPUT, "the boat program is not at %s (named by %s)" % (path, source))
    found = shutil.which("boat")
    if found:
        return found
    folder = os.path.join(os.path.expanduser("~"), ".ascii")
    names = ("boat.exe", "boat") if os.name == "nt" else ("boat", "boat.exe")
    places = [os.path.join(folder, *parts) for parts in (("bin", names[0]), ("bin", names[1]), (names[0],), (names[1],))]
    for path in places:
        if os.path.isfile(path):
            return path
    raise FirstboatError(BAD_INPUT, "the boat program was not found. Where to get it and how to sign in: https://docs.boat.dev/quickstart . Looked in: the setting boat, BOAT_BIN, PATH, %s" % ", ".join(places))


def read_records(text):
    """Every JSON object that starts a line of text, in order. Other output between them is skipped."""
    records, decoder, at = [], json.JSONDecoder(), 0
    while at < len(text):
        end = text.find("\n", at)
        end = len(text) if end < 0 else end
        start = at + len(text[at:end]) - len(text[at:end].lstrip())
        if text[start:start + 1] == "{":
            with contextlib.suppress(ValueError):
                value, stop = decoder.raw_decode(text, start)
                records.append(value)
                at = stop
                continue
        at = end + 1
    return records


def short(text, size=300):
    return fb_common.scrub(" ".join(text.split()))[:size]


def check_id(ident):
    """Only a real id reaches the boat program: never a name, `current` or `self`."""
    if not isinstance(ident, str) or not BOAT_ID.fullmatch(ident):
        raise FirstboatError(REFUSED, "this is not the id of a boat: %r" % (ident,))
    return ident


def kill_tree(child):
    """Stop the boat program and what it started; never wait for a pipe that somebody else holds."""
    with contextlib.suppress(OSError):
        if os.name == "posix":
            os.killpg(child.pid, signal.SIGKILL)
        else:
            child.kill()
    try:
        return child.communicate(timeout=5)
    except (subprocess.TimeoutExpired, ValueError):
        return b"", b""


def _epoch(text):
    """Seconds since 1970 of a time as Boat writes it (2026-12-17T03:00:00.000Z), or None."""
    if not isinstance(text, str):
        return None
    try:
        return calendar.timegm(time.strptime(re.sub(r"\.[0-9]+Z$", "Z", text), "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None


def true_ends(client):
    """The automatic stop of every boat that runs, as Boat says it, into the ledger. Returns {name: deadline} of the rows it changed."""
    ends = {live["id"]: live["ends"] for live in client.list() if live.get("ends") and live["state"] in ("running", "error")}
    changed = {}
    with fb_common.change() as state:
        for row in state["boats"]:
            run = row["runs"][-1] if row["runs"] else None
            if row["state"] not in OVER and run and run["until"] is None and ends.get(row["id"]) and ends[row["id"]] != run["deadline"]:
                run["deadline"] = ends[row["id"]]
                changed[row["name"]] = run["deadline"]
    return changed


def program_found():
    """(path of the boat program, None) or (None, why it was not found). Reads only: never starts it and builds no Client."""
    try:
        return find_program(), None
    except FirstboatError as error:
        return None, str(error)


def template_known(state):
    """Is there a template to copy boats from? Its row says so; a state from before that row (it came later) knows it by a crew
    boat that was really started (one with an id, also a deleted one): that boat was copied from it. A template boat that was
    never saved proves nothing."""
    if (state.get("template") or {}).get("way"):
        return True
    return any(row.get("kind") == "crew" and row.get("id") for row in state.get("boats", []))


def install_command(system=os.name):
    return "irm https://boat.dev/install.ps1 | iex" if system == "nt" else "curl -fsSL https://boat.dev/install | sh"


MAKE_IT = ("firstboat runs `fb_boat.py template-make`, which opens the desktop of a boat. In the terminal there you type `claude`, log in with `/login` and install "
           "what your projects need. Do not log in to GitHub there. Say when you are done, then firstboat runs `fb_boat.py template-save`.")
SAY = {
    "install": "Install the boat program: run `%s` in a terminal of your own, not through Claude. It also signs you in, in your browser, and an agent has no "
               "terminal for that. Boat needs a plan of $20 a month or more, and its free trial is not enough. If the program is there already, "
               "name its place: `fb_boat.py set boat <path>`. Say when you are done.",
    "sign-in": "Sign in to Boat: run `boat onboard` in a terminal of your own, not through Claude (it opens your browser). If you used Boat before, sign in the same "
               "way as then: another way can open a second, empty account. Boat needs a plan of $20 a month or more. Say when you are done.",
    "adopt": "Your template is on the Boat account already. You do nothing: firstboat runs `fb_boat.py template-adopt`, which switches it on, looks for its Claude "
             "login and stops it again (about a cent).",
    "template": "There is no template yet, the boat that every other boat is copied from. " + MAKE_IT,
    "begun": "The template boat is there, but it is not checked and saved yet. " + MAKE_IT,
    "in the way": "A boat named %s is on the account, but without firstboat's label, so firstboat does not touch it. Give it another name first: "
                  "`boat rename %s <name>`. Then: " + MAKE_IT,
}


def _signed_out(client, error):
    """Is this failed call the want of a sign-in? 401 is the API's documented no. How the program words it without a session is not in the
    docs, so for any other failure it is asked: `boat status --json` says account.signedIn."""
    return getattr(error, "status", None) == 401 or client.signed_in() is False


def ready():
    """Can firstboat order a boat on this laptop, and if not, which step of the setup is next: step is install, sign-in, adopt, template or
    None, say is that step in words for the user. Reads only: it lists the boats, and starts and changes nothing. When Boat does not answer,
    the ledger alone decides and there is no step."""
    state, (program, why) = fb_common.load(), program_found()
    template = template_known(state)

    def answer(step, why, say, good=False):
        return {"ready": good, "boat": program, "template": template, "why": why, "step": step, "say": say}

    if not program:
        return answer("install", why, SAY["install"] % install_command())
    client = Client(program)
    try:
        lives = client.list()
    except FirstboatError as error:
        if _signed_out(client, error):
            return answer("sign-in", "nobody is signed in to Boat on this computer: %s" % error, SAY["sign-in"])
        if not template:
            return answer(None, "Boat did not answer, so it is not known whether there is a template: %s" % error,
                          "Boat did not answer. Look at your connection, then firstboat runs `fb_boat.py ready` again.")
        lives = []
    if template:
        return answer(None, "the boat program and a template are there", "Boats are ready.", good=True)
    ours, others = old_templates(state, lives)
    if ours:
        return answer("adopt", "the template %s is on the Boat account already, and this laptop does not know it" % TEMPLATE_BOAT, SAY["adopt"])
    say = SAY["begun"] if _template_row(state) else SAY["in the way"] % (TEMPLATE_BOAT, others[0]["id"]) if others else SAY["template"]
    return answer("template", "there is no template yet: /firstboat make the template, once, before the first order", say)


class Client:
    def __init__(self, program=None):
        self.program = find_program(program)
        self.command = [sys.executable, self.program] if self.program.lower().endswith(".py") else [self.program]

    def _call(self, argv, timeout=CALL_TIMEOUT, secret=False):
        """Run one command and return its JSON records; the last one is the result. secret: never quote the output."""
        what = "boat " + " ".join(argv[:2] if argv[0] == "files" else argv[:1])
        env = dict(os.environ, BOAT_NO_UPDATE="1", MSYS_NO_PATHCONV="1")
        try:
            child = subprocess.Popen(self.command + argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env, start_new_session=os.name == "posix")
        except OSError as error:
            raise FirstboatError(BAD_INPUT, "%s cannot be started: %s" % (self.program, error.strerror or type(error).__name__))
        late = False
        try:
            out, err = child.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            late = True
            out, err = kill_tree(child)
        except BaseException:
            kill_tree(child)
            raise
        out, err = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
        records = read_records(out)
        if late:
            raise Unreachable("%s did not answer within %d s" % (what, timeout), records=records)
        last = records[-1] if records else {}
        if last.get("event") == "error" or (last.get("ok") is False and "exitCode" not in last):
            raise self._error(what, last, records, secret)
        if not records or (child.returncode != 0 and "exitCode" not in last):
            said = "" if secret else ": " + short(err.strip() or out.strip() or "nothing")
            raise Unreachable("%s gave no readable answer (exit code %s)%s" % (what, child.returncode, said), records=records)
        return records

    @staticmethod
    def _error(what, last, records, secret):
        inner = last["error"] if isinstance(last.get("error"), dict) else {}
        status, reason = last.get("status", inner.get("status")), str(last.get("code") or inner.get("code") or "")
        text = last.get("message") or (last["error"] if isinstance(last.get("error"), str) else inner.get("message")) or ""
        said = " ".join(str(part) for part in (status, reason) if part)
        message = "%s failed%s%s" % (what, " (%s)" % short(said, 80) if said else "", "" if secret else ": " + short(str(text)))
        kind = Unreachable
        # a refusal after an id was given is no proof that nothing was made
        named = any(record.get("id") for record in records[:-1])
        if isinstance(status, int) and 400 <= status < 500 and status != 408 and not named:
            kind = RateLimited if status == 429 and reason in ("rate_limited", "IP_RATE_LIMIT_EXCEEDED") else Declined
        after = last.get("retryAfterSeconds", last.get("retryAfter"))
        return kind(message, status, reason, after if isinstance(after, (int, float)) and not isinstance(after, bool) else None, records)

    def signed_in(self):
        """account.signedIn of `boat status`, True or False, or None when it does not say. The rest is account data: never kept or printed."""
        try:
            records = self._call(["status", "--json"], ASK_TIMEOUT, secret=True)
        except FirstboatError as error:
            records = getattr(error, "records", ())
        account = records[-1].get("account") if records else None
        said = account.get("signedIn") if isinstance(account, dict) else None
        return said if isinstance(said, bool) else None

    def exec(self, ident, command, timeout=60):
        """(exit code, stdout, stderr) of one shell line on the boat. A bad exit code is a result, not an error."""
        timeout = max(1, min(int(timeout), 600))   # above 600 the program streams and gives no single answer
        argv = ["exec", check_id(ident), "--json", "--timeout", str(timeout), "--", "bash -lc " + shlex.quote(command)]
        try:
            last = self._call(argv, timeout + 90)[-1]   # a boat that is still starting may take 60 s more
        except (Declined, RateLimited) as error:
            raise Unreachable(str(error), error.status, error.reason, error.retry_after)
        if not isinstance(last.get("exitCode"), int):
            raise Unreachable("boat exec answered without an exit code")
        return last["exitCode"], str(last.get("stdout") or ""), str(last.get("stderr") or "")

    def put(self, ident, local, remote):
        self._call(["files", "put", check_id(ident), os.path.abspath(local), remote, "--json"], 600)

    def get(self, ident, remote, local):
        self._call(["files", "get", check_id(ident), remote, os.path.abspath(local), "--json"], 600)

    def list(self, token=None):
        """[{id, name, state, labels, ends, size}] of all boats of the account, or of those with our label (ends, size: None when not said). state is one of
        running, stopping, stopped, error, unknown. An answer that is not understood is an error, never "no boats"."""
        which = ["--label", "%s=%s" % (LABEL, token)] if token else ["--all"]
        try:
            last = self._call(["list"] + which + ["--json"], LIST_TIMEOUT)[-1]
        except (Declined, RateLimited) as error:
            raise Unreachable(str(error), error.status, error.reason, error.retry_after)
        rows, page = last.get("sandboxes"), last.get("pageInfo")
        good = isinstance(rows, list) and not (isinstance(page, dict) and page.get("hasMore")) and not last.get("hasMore")
        found = []
        for row in rows if good else ():
            labels = row.get("labels") if isinstance(row, dict) else None
            if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("state"), str)
                    or not isinstance(labels, dict if token else (dict, type(None)))):
                good = False
                break
            if not token or labels.get(LABEL) == token:
                found.append({"id": row["id"], "name": str(row.get("name") or ""), "labels": labels or {},
                              "state": LIVE_STATES.get(row["state"], "unknown"), "ends": _epoch(row.get("archiveAfter")),
                              "size": row.get("type")})
        if not good:
            raise Unreachable("the answer of boat list was not understood or not complete; it does not count as \"no boats\"")
        return found

    def new(self, name, token, size, ttl, template=None):
        """Create one boat and return its id."""
        argv = ["new", "--type", size, "--name", name]
        # Never --no-env together with --from: boat then deletes the login files of the copy, Claude's too
        # (docs: environments/access, "Protect an existing sandbox"). It is not needed either: the template is saved
        # from a --no-env boat, and a snapshot of such a boat stays no-env by itself (docs: cli-reference, boat new).
        argv += ["--from", template] if template else ["--no-env"]
        records = self._call(argv + ["--ttl", str(ttl), "--label", "%s=%s" % (LABEL, token), "--json"], NEW_TIMEOUT)
        last = records[-1]
        if last.get("event") != "ready" or not BOAT_ID.fullmatch(str(last.get("id"))):
            raise Unreachable("boat new ended without saying that the boat is ready", records=records)
        return last["id"]

    def fork(self, source, size, ttl, token):
        """Create one boat as a copy of the stopped boat `source` (its newest snapshot) and return its id. No --name: the docs
        list none for fork. No --no-env: a fork of a no-env boat is no-env by itself, and --no-env would delete login files."""
        argv = ["fork", check_id(source), "--type", size, "--ttl", str(ttl), "--label", "%s=%s" % (LABEL, token), "--wait", "--json"]
        last = self._call(argv, NEW_TIMEOUT)[-1]
        if last.get("event") != "ready" or not BOAT_ID.fullmatch(str(last.get("id"))):
            raise Unreachable("boat fork ended without saying that the boat is ready")
        return last["id"]

    def resume(self, ident, ttl):
        last = self._call(["resume", check_id(ident), "--ttl", str(ttl), "--json"], NEW_TIMEOUT)[-1]
        if last.get("event") != "ready":
            raise Unreachable("boat resume ended without saying that the boat is ready")

    def stop(self, ident):
        self._call(["stop", check_id(ident), "--json"])

    def extend(self, ident, ttl):
        self._call(["extend", check_id(ident), "--ttl", str(ttl), "--json"])

    def delete(self, ident):
        self._call(["delete", check_id(ident), "--yes", "--json"])

    def snapshot(self, ident, name):
        """Save the boat's disk under a name; returns only when the answer says it is ready."""
        last = self._call(["snapshot", check_id(ident), name, "--json"], SNAPSHOT_TIMEOUT)[-1]
        parts = [last] + [value for value in last.values() if isinstance(value, dict)]
        if not any(part.get("status") == "ready" or part.get("state") == "ready" for part in parts):
            raise Unreachable("boat snapshot did not say that the snapshot is ready")

    # The limited key of a night: `boat api-key create <NAME> --sandbox <ID> (once per boat) --actions <a,b> --ttl <1h> --json`; the secret is
    # in the field "secret", shown once; `boat api-key revoke <ID> --json`. BOAT_API_KEY holds the secret when a key is used.
    # Without --sandbox a key reaches EVERY boat, so an empty list of boats is refused here, before any call.
    def make_key(self, name, boat_ids, actions, seconds):
        """(id, secret). --ttl is whole hours, rounded up (the docs show 1h and 7d, at most 365d)."""
        if not boat_ids:
            raise FirstboatError(BAD_INPUT, "a key without a boat reaches every boat; no key is made")
        if not PLAIN_NAME.fullmatch(name):
            raise FirstboatError(BAD_INPUT, "the name of a key is letters, digits and -: %r" % name)
        hours = max(1, -(-int(seconds) // 3600))
        if hours > 365 * 24:
            raise FirstboatError(BAD_INPUT, "a key lasts 365 days at most")
        argv = ["api-key", "create", name]
        for ident in boat_ids:
            argv += ["--sandbox", check_id(ident)]
        argv += ["--actions", ",".join(actions), "--ttl", "%dh" % hours, "--json"]
        lost = "the key named %s may exist: look at `boat api-key list` and revoke it by hand (`boat api-key revoke <ID>`)" % name
        try:
            last = self._call(argv, secret=True)[-1]
        except Declined:
            raise    # refused: nothing was made
        except FirstboatError as error:
            raise Unreachable("%s (%s)" % (lost, short(str(error), 120)))
        secret, ident = last.get("secret"), last.get("id")
        if not isinstance(ident, str) or not ident:
            ident = self._key_id(name, lost)
        if not isinstance(secret, str) or not secret:
            raise Unreachable("boat api-key create answered without a secret; " + lost)
        return ident, secret

    def _key_id(self, name, lost):
        """The id of the key with this unique name, when the answer of create did not hold it."""
        try:
            last = self._call(["api-key", "list", "--json"], secret=True)[-1]
        except FirstboatError:
            raise Unreachable("the id of the new key is not known; " + lost)
        rows = next((value for value in last.values() if isinstance(value, list)), []) if isinstance(last, dict) else []
        found = [row["id"] for row in rows if isinstance(row, dict) and row.get("name") == name and isinstance(row.get("id"), str)]
        if len(found) != 1:
            raise Unreachable("the id of the new key is not known; " + lost)
        return found[0]

    def revoke_key(self, key_id):
        self._call(["api-key", "revoke", str(key_id), "--json"])

    @staticmethod
    def _number(record, key):
        value = record.get(key) if isinstance(record, dict) else None
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise Unreachable("Boat answered without %s" % key)
        return float(value)

    def usage(self, ident, since=None):
        """{dollars, seconds, per_dollar} that Boat counts for one boat, also a deleted one; since: an ISO time."""
        last = self._call(["usage", check_id(ident), "--json"] + (["--since", since] if since else []), ASK_TIMEOUT)[-1]
        return {"dollars": self._number(last, "dollars"), "seconds": self._number(last, "seconds"),
                "per_dollar": self._number(last, "secondsPerDollar")}

    def account(self):
        """Only two numbers of `boat billing status`: the weighted seconds of ALL boats of the account in 24 hours, and the hours
        left in the plan. The rest of the answer is account data: it is never read, kept or printed."""
        last = self._call(["billing", "status", "--json"], ASK_TIMEOUT, secret=True)[-1]
        limits = last.get("limits") if isinstance(last.get("limits"), dict) else {}
        return {"last24h_seconds": self._number(limits, "last24hUsageSeconds"), "credit_hours": self._number(limits, "creditBalanceHours")}

    def desktop(self, ident):
        """The desktop's address. It is a login: never print, log or store it."""
        url = self._call(["desktop", check_id(ident), "--json"], secret=True)[-1].get("viewerUrl")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise Unreachable("boat desktop answered without an address")
        return url


# ---------------------------------------------------------------- what is on a boat

# Login files are only tested for being there; nothing here reads or prints one.
PROBE = r"""
S=@NAME@; D=@DIR@; R=@REMOTE@/
say() { printf 'fb:%s %s\n' "$1" "$2"; }
sum() { if [ -e "$R$1" ]; then s=$(sha256sum < "$R$1") && say "$1" "${s%% *}" || say "$1" unreadable; fi; }
if ! tmux has-session -t "=$S" 2>/dev/null; then say session none
else
  case "$(tmux list-panes -t "=$S:" -F '#{pane_dead}' 2>/dev/null)" in *0*) say session alive;; *) say session dead;; esac
  say pane "$(tmux -u capture-pane -p -J -S -200 -t "=$S:" 2>/dev/null | base64 | tr -d '\n')"
fi
if [ -n "$D" ]; then
  say head "$(git -C "$D" rev-parse --verify -q HEAD 2>/dev/null)"
  if changes=$(git --no-optional-locks -C "$D" status --porcelain 2>/dev/null); then
    say dirty "$(printf '%s' "$changes" | grep -c '')"
  else say dirty -1; fi
  # commits that HEAD does not hold (other branches, stashes, other worktrees) and open files in other worktrees
  o=$(git -C "$D" rev-list --count --exclude='refs/remotes/*' --all --not HEAD 2>/dev/null) || o=-1
  if [ "$o" != -1 ]; then
    o=$((o + $(git -C "$D" worktree list --porcelain 2>/dev/null | sed -n 's/^worktree //p' | tail -n +2 | while IFS= read -r w; do
      if [ -d "$w" ]; then git --no-optional-locks -C "$w" status --porcelain 2>/dev/null; fi; done | grep -c '')))
  fi
  say elsewhere "$o"
else say dirty 0; say elsewhere 0; fi
sum report.md; sum question.md
say inbox "$(ls "$R"inbox/@TASK@/*.msg 2>/dev/null | grep -c '')"
g=0
for f in "$HOME/.config/gh/hosts.yml" "$HOME/.git-credentials" "$HOME"/.ssh/id_*; do if [ -e "$f" ]; then g=1; fi; done
if [ -n "${GH_TOKEN:-}${GITHUB_TOKEN:-}" ]; then g=1; fi
c=0
if [ -e "$HOME/.claude/.credentials.json" ] || [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}${ANTHROPIC_API_KEY:-}" ]; then c=1; fi
say github $g; say claude $c; say end ok
"""


def probe(client, boat):
    """What one boat looks like now, in one call. dirty counts files that are not committed, elsewhere the commits and
    files that only other branches, stashes and worktrees hold; -1 when git could not say. session: alive, dead (the
    program in the pane has ended and tmux kept the pane) or none. Raises Unreachable."""
    work = boat.get("work") or {}
    script = PROBE
    for key, value in (("@NAME@", boat["name"]), ("@DIR@", work.get("dir") or ""), ("@REMOTE@", REMOTE), ("@TASK@", boat.get("task") or "-")):
        script = script.replace(key, shlex.quote(value))
    _, out, _ = client.exec(boat["id"], script)
    seen = dict(line[3:].partition(" ")[::2] for line in out.splitlines() if line.startswith("fb:"))
    if seen.get("end") != "ok":
        raise Unreachable("%s did not answer the probe completely" % boat["name"])
    try:
        pane = base64.b64decode(seen.get("pane", "")).decode("utf-8", "replace")
        dirty, elsewhere = int(seen["dirty"]), int(seen["elsewhere"])
    except (KeyError, ValueError):
        raise Unreachable("%s gave a probe answer that cannot be read" % boat["name"])
    # scrub before the cut, so that a key that starts above the last 60 lines is still recognised
    pane = "\n".join(line.rstrip() for line in fb_common.scrub(fb_common.plain(pane)).rstrip().splitlines()[-60:])
    return {"session": seen["session"], "head": seen.get("head") or None, "dirty": dirty, "elsewhere": elsewhere,
            "report": seen.get("report.md"), "question": seen.get("question.md"), "pane": pane,
            "inbox": int(seen["inbox"]) if seen.get("inbox", "").isdigit() else 0,    # messages the crewmate has not handled (fb_send.py)
            "pane_hash": hashlib.sha256(pane.encode("utf-8")).hexdigest(),
            "github": seen["github"] != "0", "claude_login": seen["claude"] == "1"}


# ---------------------------------------------------------------- money and places

def price(size):
    if size not in PRICES:
        raise FirstboatError(REFUSED, "the price of the size %r is not known, so it is not used (known: %s)" % (size, ", ".join(PRICES)))
    return PRICES[size]


def _cost(state, start, end_of_open):
    """Dollars of all runs after `start`; end_of_open(run) says when an open run ends."""
    total = 0.0
    for boat in state["boats"]:
        for run in boat["runs"]:
            until = run["until"] if run["until"] is not None else end_of_open(run)
            total += max(0, until - max(run["from"], start)) / 3600.0 * price(boat["size"])
    return total


def _worst(state, now):
    """Every run of the last 24 hours plus every open run to its deadline. Each 24 hour window that is not over yet
    lies inside this span, so this is never less than what any of them can cost."""
    return _cost(state, now - WINDOW, lambda run: max(run["deadline"], now))


def spend(state, now=None):
    now = time.time() if now is None else now
    return {"spent": round(_cost(state, now - WINDOW, lambda run: max(now, run["from"])), 4), "committed": round(_worst(state, now), 4),
            "limit": state["settings"]["limit"], "window_hours": 24}


def limit_line(state):
    """The limit in plain words, with the number that is set."""
    return ("The limit: at most $%.2f of rented boat time in any 24 hours. It is a safety stop, not a bill, and has nothing to do with "
            "your Claude plan. For another limit, name it in the order: /firstboat max 3, limit 10 dollars: <order>." % state["settings"]["limit"])


def _check_money(state, now):
    """Refuse when the state, with the new time already in it, can pass the limit."""
    if _worst(state, now) > state["settings"]["limit"] + 1e-9:
        raise FirstboatError(LIMIT_REACHED, "the spending limit of $%.2f in 24 hours would be passed (worst case $%.2f); nothing was started or "
                             "renewed. After a sleep of the laptop run `fb_boat.py sync` first: boats that stopped meanwhile still count until "
                             "then. Otherwise stop a boat, or the owner raises the limit (set limit)" % (state["settings"]["limit"], _worst(state, now)))


def _check_place(state):
    running = [boat["name"] for boat in state["boats"] if boat["state"] in COUNTED]
    if len(running) >= state["settings"]["max"]:
        raise FirstboatError(MAX_REACHED, "the maximum of %d boats is reached (%s); nothing was started. After a sleep of the laptop run "
                             "`fb_boat.py sync` first: boats that stopped meanwhile still count until then" % (state["settings"]["max"], ", ".join(running)))


def _check_away(state, now, slug):
    """The caps of the away period (fb_afk_contract.py), before a crew boat is started or woken; now is None before the reservation
    (workers), else the state holds the new time already (dollars). Boats that run already are still renewed."""
    import fb_afk_contract
    caps = fb_afk_contract.away_caps()
    if not caps:
        return
    if now is None:
        live = fb_afk_contract.live_ordinary_workers(state)
        if live >= caps["workers"]:
            raise FirstboatError(MAX_REACHED, "spawn refused - the away-posture record caps concurrent workers at %d and %d ordinary task(s) are live; "
                                 "task %s stays queued for the owner's return or for a worker to finish (spend cap: fb_afk_contract.py)"
                                 % (caps["workers"], live, slug))
    elif caps["dollars"] is not None:
        worst = _cost(state, caps["since"], lambda run: max(run["deadline"], now))
        if worst > caps["dollars"] + 1e-9:
            raise FirstboatError(LIMIT_REACHED, "spawn refused - the away-posture record caps the boat time of this away period at $%.2f and it would be "
                                 "passed (worst case $%.2f); task %s stays queued for the owner's return (spend cap: fb_afk_contract.py)"
                                 % (caps["dollars"], worst, slug))


# ---------------------------------------------------------------- the ledger

def _row(state, token):
    for row in state["boats"]:
        if row["token"] == token:
            return row
    raise FirstboatError(fb_common.BAD_STATE, "a boat's row is gone from the ledger")


def _update(token, clean=None, **fields):
    """Set fields of one row under the lock (a new state also sets since); clean sets work.clean_at_stop."""
    with fb_common.change() as state:
        row = _row(state, token)
        _put(row, clean, **fields)
    return row


def _put(row, clean=None, **fields):
    if "state" in fields and fields["state"] != row["state"]:
        row["since"] = now_epoch()
    row.update(fields)
    if clean is not None and row.get("work"):
        row["work"]["clean_at_stop"] = clean


def _new_run(now, ttl):
    return {"from": now, "until": None, "deadline": now + ttl}


def _close(row, now):
    run = row["runs"][-1]
    if run["until"] is None:
        run["until"] = max(run["from"], min(now, run["deadline"]))


def _ran_on(row, live, now):
    """It runs past the stop in the ledger (resumed by hand, or its stop was moved at Boat): those hours cost money too."""
    run = row["runs"][-1]
    if live["state"] in ("running", "error") and run["until"] is None and run["deadline"] < now:
        run["deadline"] = now


def _settle(row, live, now, ttl):
    """Bring a row to the state that the live list shows, with its run open exactly when it can cost money."""
    if live["state"] == "stopped":
        _close(row, now)
    elif row["runs"][-1]["until"] is not None:
        row["runs"].append(_new_run(now, ttl))   # somebody started it outside this skill
        _put(row, clean=False)
    on_purpose = row.get("call") == "stop" and live["state"] == "stopping"   # its answer was lost, and it is under way
    _put(row, state=live["state"], id=live["id"], call="stop" if on_purpose else None)


def _finish(state, row, how, note):
    """The boat does not exist any more."""
    _close(row, now_epoch())
    _put(row, state=how, call=None, note=note)
    _history(state, row, "%s %s: %s" % (row["name"], how, note))


def _history(state, row, line):
    for task in state["tasks"]:
        if task["slug"] == row.get("task"):
            fb_common.add_history(task, line)


def shown(row):
    """A row for the output: without its token, which nobody needs to see."""
    return {key: value for key, value in row.items() if key != "token"}


# ---------------------------------------------------------------- starting

def _is_over(task):
    return (task["state"] in ("landed", "dropped") or (task["kind"] == "scout" and task["state"] == "checked")
            or bool(task.get("night_merged")))


def _check_task(state, slug):
    task = find_task(state, slug)
    if task["state"] != "waiting":
        raise FirstboatError(REFUSED, "the task %s is %s, not waiting; no boat is started for it" % (slug, task["state"]))
    by_slug = {other["slug"]: other for other in state["tasks"]}
    open_ones = [name for name in task.get("waits_on") or [] if name not in by_slug or not _is_over(by_slug[name])
                 or not fb_task.satisfied(by_slug[name], state)]   # merged on GitHub, not pulled yet
    if open_ones:
        raise FirstboatError(REFUSED, "the task %s waits for %s" % (slug, ", ".join(open_ones)))
    boat = fb_common.task_boat(state, slug)
    if boat:
        raise FirstboatError(REFUSED, "the task %s has a boat already: %s (%s)" % (slug, boat["name"], boat["state"]))
    if task.get("project") is not None:
        allowed_project(state, task["project"])
    return task


def _look(client, token, pauses, pick, settle):
    """(read, found): the boats with this token that pick() accepts. With settle, "none" counts only after the last look."""
    read = False
    for seconds in pauses:
        pause(seconds)
        try:
            found = pick(client.list(token))
        except BoatError:
            read = False
            continue
        read = True
        if found or not settle:
            return True, found
    return read, []


def _launch(client, token, send, pick, wait):
    """Make one paid call and return the live rows it led to. A second call is made only after a clear "nothing was
    done" AND a look that shows no such boat. Raises Unreachable when it is not known what happened."""
    waited = 0
    while True:
        with fb_common.change() as state:   # the reservation moves with the try, so its worst case stays true
            row = _row(state, token)
            if row["state"] != "starting":
                raise FirstboatError(REFUSED, "%s is %s now: this call waited too long and another one settled it; nothing more was started"
                                     % (row["name"], row["state"]))
            run, now = row["runs"][-1], now_epoch()
            run["from"], run["deadline"], row["since"] = now, now + run["deadline"] - run["from"], now
        try:
            return [{"id": send(), "state": "running"}]
        except RateLimited as error:
            rest = max(1, min(error.retry_after or RETRY_DEFAULT, RETRY_CAP))
            over = waited + rest > wait
            if not over:
                pause(rest)
                waited += rest
            read, found = _look(client, token, RETRY_PAUSES, pick, settle=False)
            if found:
                return found
            if not read:
                raise Unreachable("the start limit was full and the list of boats cannot be read")
            if over:
                raise RateLimited("the start limit is full and the wait of %d s ran out; nothing was started: %s" % (wait, error))
        except Declined:
            read, found = _look(client, token, (0,), pick, settle=False)
            if found:
                return found
            if not read:
                raise Unreachable("the call was declined and the list of boats cannot be read")
            raise
        except Unreachable as error:
            found = _look(client, token, SETTLE_PAUSES, pick, settle=True)[1]
            if found:
                return found
            raise Unreachable("the answer was lost and no such boat is to be seen: %s" % error)


def _landed(token, found):
    """Write down the boat that a launch led to."""
    found = sorted(found, key=lambda live: live["state"] != "running")
    with fb_common.change() as state:
        row = _row(state, token)
        # a crew boat copied from the saved snapshot proves the template: a state from before its row heals here; a row is never overwritten
        if row["kind"] == "crew" and row.get("call") == "new" and not state.get("template"):
            state["template"] = {"way": "snapshot", "saved": None, "known_from": row["name"]}
        _settle(row, found[0], now_epoch(), state["settings"]["ttl"])
        run = row["runs"][-1]
        run["deadline"] += max(0, now_epoch() - run["from"])   # the boat's own clock began somewhere during the call
        row["checked"] = row["kind"] in ("template", "captain")
        if len(found) > 1:
            row["note"] = "MORE THAN ONE boat carries this label; not touched, look at: " + ", ".join(live["id"] for live in found[1:])
    if row["state"] != "running":
        raise FirstboatError(UNREACHABLE, "%s was found, but it is %s" % (row["name"], row["state"]), boat=shown(row))
    return row


def _lost(token, name, error):
    _update(token, state="unknown", note=short(str(error)))
    return FirstboatError(UNREACHABLE, "it is not known whether %s runs: %s. No second one was started; it counts as running until "
                          "`fb_boat.py sync` settles it (10 minutes after the start at the earliest)" % (name, error), boat_name=name)


def _template_row(state):
    """The ledger's row of the template boat, or None."""
    return next((row for row in reversed(state["boats"]) if row["kind"] == "template" and row["state"] not in OVER), None)


def _last_on(row, now):
    """When the boat last ran (now while it runs). Boat keeps a stopped boat's data from its stop on."""
    run = row["runs"][-1] if row["runs"] else None
    return now if run is None or run["until"] is None else run["until"]


def _choose_way(state):
    """snapshot or boat: where a new boat is copied from. auto takes the template boat only where the template was saved as that
    (no snapshot could be saved); anything else, also a laptop from before this setting, keeps the saved snapshot."""
    setting = state["settings"]["from"]
    if setting == "auto":
        return "boat" if (state.get("template") or {}).get("way") == "boat" else "snapshot"
    return setting


def _fork_source(client, said):
    """The template boat, checked: in the ledger, there at Boat, stopped. Not switched on for TEMPLATE_DAYS: switched on and off again."""
    state = fb_common.load()
    row = _template_row(state)
    if row is None:
        raise FirstboatError(REFUSED, "there is no template boat to copy from (it was deleted, or never made): `fb_boat.py template-make`, "
                             "log Claude in there, `fb_boat.py template-save`")
    live = next((live for live in client.list() if live["id"] == row["id"]), None)
    if live is None or live["labels"].get(LABEL) != row["token"]:
        raise FirstboatError(REFUSED, "the template boat %s is not at Boat any more (deleted there?): run `fb_boat.py sync`, then "
                             "`fb_boat.py template-make` and `template-save` again" % row["name"])
    if row["state"] != "stopped" or live["state"] != "stopped":
        raise FirstboatError(REFUSED, "the template boat %s is %s, not stopped; a copy is made from a stopped boat. Finish with "
                             "`fb_boat.py template-save` (it stops it), or run `fb_boat.py sync`" % (row["name"], live["state"] if row["state"] == "stopped" else row["state"]))
    days = (now_epoch() - _last_on(row, now_epoch())) / 86400.0
    if days >= TEMPLATE_DAYS:
        said.append("The template boat %s was not switched on for %d days, and Boat may delete the data of a stopped boat after 14 days. "
                    "It was switched on and off again now." % (row["name"], days))
        fb_common.log_event({"event": "template renewed", "boat": row["name"], "days": int(days)})
        resume_boat(row["name"], client)
        stop_boat(row["name"], client)
    return row


def _plan_size(error, size):
    """A refusal of the size: large and xlarge need a bigger plan."""
    return size in ("large", "xlarge") and ("plan" in error.reason or "machine_class" in error.reason)


def _start(kind, slug, client, wait, pick, said):
    """pick: {"size", "way"} of this try (filled in from the settings when missing); said: plain sentences for the output."""
    template = kind in ("template", "captain")   # both are boats for no task
    copied = kind != "template"    # a crew boat, and the night boat's boat for the Claude login of the template, are copies of it

    def check(state):
        return None if template else _check_task(state, slug)

    check(fb_common.load())
    client = client or Client()
    pick.setdefault("size", fb_common.load()["settings"]["size"])
    if copied:
        pick.setdefault("way", _choose_way(fb_common.load()))
    source = _fork_source(client, said) if pick.get("way") == "boat" and copied else None
    taken = {live["name"] for live in client.list()}
    token = secrets.token_hex(16)
    with fb_common.change() as state:
        task, settings = check(state), state["settings"]
        if kind != "captain":
            _check_place(state)   # the night boat's boat stands on top of the maximum; the money check below still counts it
        if kind == "crew":
            _check_away(state, None, slug)
        held = taken | {boat["name"] for boat in state["boats"] if boat["state"] not in OVER}
        if template:
            number, name = None, CAPTAIN_BOAT if kind == "captain" else TEMPLATE_BOAT
            if name in held:
                raise FirstboatError(REFUSED, "a boat named %s is there already; save or delete it first" % name)
        else:
            number = next(n for n in range(1, len(held) + 2) if "boat-%d" % n not in held)
            name = "boat-%d" % number
        price(pick["size"])
        now, size, ttl = now_epoch(), pick["size"], settings["ttl"]
        origin = None if not copied else ("the template boat %s (boat fork)" % source["name"] if source else "the saved snapshot %s" % settings["template"])
        state["boats"].append({
            "name": name, "number": number, "id": None, "token": token, "kind": kind, "state": "starting", "size": size,
            "task": slug, "project": task.get("project") if task else None, "runs": [_new_run(now, ttl)],
            "created": fb_common.stamp(now), "note": "", "work": None, "claude": None, "since": now, "call": "fork" if source else "new",
            "checked": template, "copied_from": origin})
        _check_money(state, now)
        if kind == "crew":
            _check_away(state, now, slug)
    if source:
        send = lambda: client.fork(source["id"], size, ttl, token)
    else:
        send = lambda: client.new(name, token, size, ttl, settings["template"] if copied else None)
    try:
        found = _launch(client, token, send, lambda rows: rows, wait)
    except (RateLimited, Declined) as error:
        with fb_common.change() as state:
            row = _row(state, token)
            row["runs"][-1]["until"] = row["runs"][-1]["from"]
            _put(row, state="gone", call=None, note="nothing was created: %s" % short(str(error)))
        raise
    except Unreachable as error:
        raise _lost(token, name, error)
    row = _landed(token, found)
    fb_common.log_event({"event": "boat started", "boat": name, "id": row["id"], "task": slug,
                         "from": "template boat" if source else "snapshot", "size": size})
    return row


def _begin(kind, slug, client, wait, size=None):
    """_start with the two ways out of a refusal that cost nothing: a size that needs a bigger plan becomes default, and a
    saved snapshot that cannot be used (auto only) becomes the template boat. Every sentence goes into the boat's row."""
    pick, said, tries = ({"size": size} if size else {}), [], 0
    while True:
        tries += 1
        try:
            row = _start(kind, slug, client, wait, pick, said)
            break
        except Declined as error:
            if tries < 4 and _plan_size(error, pick.get("size")):
                said.append("Boat refused the size %s (it needs the $100 plan or higher): this boat is size default instead, at $%.3f an hour."
                            % (pick["size"], PRICES["default"]))
                pick["size"] = "default"
            elif (tries < 4 and kind in ("crew", "captain") and pick.get("way") == "snapshot" and fb_common.load()["settings"]["from"] == "auto"
                  and _template_row(fb_common.load())):
                said.append("The saved snapshot %s cannot be used (%s). This boat is copied from the template boat instead (boat fork)."
                            % (fb_common.load()["settings"]["template"], short(str(error), 150)))
                pick["way"] = "boat"
            elif kind == "crew" and pick.get("way") == "snapshot" and error.status == 404 and not _template_row(fb_common.load()):
                raise FirstboatError(REFUSED, "%s. There is no template yet: `fb_boat.py template-make`, log Claude in there, then "
                                     "`fb_boat.py template-save` (it works on the $20 plan too)" % error)
            else:
                raise
    if said:
        row = _update(row["token"], said=said)
    return row


def start_captain(client=None, wait=DEFAULT_WAIT):
    """The night boat's boat: size small, a copy of the template like a crew boat (so it has the template's Claude login, for the
    night boat's Claude; fb_night.py refuses it with a GitHub login), on top of the maximum. Its row has no task. The money check
    counts it."""
    client = client or Client()
    return _begin("captain", None, client, wait, size="small")


def start_boat(slug, client=None, wait=DEFAULT_WAIT):
    """Reserve a place and the money, create one boat for a waiting task, check the copy. Returns its row."""
    client = client or Client()
    return _check_copy(client, _begin("crew", slug, client, wait))


def _check_copy(client, row, pauses=ANSWER_PAUSES):
    """The check of the template, on a boat that just started: no GitHub login, and Claude is logged in."""
    for number, seconds in enumerate(pauses, 1):
        pause(seconds)
        try:
            seen = probe(client, row)
            break
        except Unreachable as error:
            if number == len(pauses):
                raise FirstboatError(UNREACHABLE, "%s runs and counts, but it does not answer yet: %s. `fb_boat.py sync` checks it again"
                                     % (row["name"], error), boat=shown(row))
    advice = "Make a good template with `fb_boat.py template-make`, log Claude in there, then `fb_boat.py template-save`"
    if seen["github"]:
        if row["work"] is None and len(row["runs"]) == 1:
            reason = "the template holds a GitHub login"
            _delete_now(client, row, reason)
            raise FirstboatError(REFUSED, "%s; %s was deleted again. %s" % (reason, row["name"], advice))
        row = _update(row["token"], note="a GitHub login is on this boat; it did not come from this skill")
    if row["kind"] == "crew" and not seen["claude_login"]:
        stopped = _stop_now(client, row, clean=False)
        raise FirstboatError(REFUSED, "%s lost its Claude login, so it is %s. %s. Then delete %s and start again"
                             % (row["name"], stopped["state"], advice, row["name"]), boat=shown(stopped))
    return _update(row["token"], checked=True)


def check_boat(name, client=None):
    """The check of the copy for a boat whose start could not finish it (row.checked is false). Returns the row."""
    row = find_boat(fb_common.load(), name)
    return row if row.get("checked", True) else _check_copy(client or Client(), row)


def resume_boat(name, client=None, wait=DEFAULT_WAIT):
    """Start a stopped boat again with its files. Its programs are gone; Claude has to be started again."""
    row = find_boat(fb_common.load(), name)
    if row["state"] != "stopped":
        raise FirstboatError(REFUSED, "%s is %s, not stopped; nothing was resumed" % (name, row["state"]))
    client = client or Client()
    live = _owned(client, row)
    if live["state"] != "stopped":
        raise FirstboatError(REFUSED, "the ledger says %s is stopped, but it is %s; run `fb_boat.py sync`" % (name, live["state"]))
    token, ident = row["token"], row["id"]
    with fb_common.change() as state:
        row = _row(state, token)
        if row["state"] != "stopped":
            raise FirstboatError(REFUSED, "%s is %s now; nothing was resumed" % (name, row["state"]))
        _check_place(state)
        crew = row["kind"] == "crew"
        if crew:
            _check_away(state, None, row["task"])
        now, ttl = now_epoch(), state["settings"]["ttl"]
        was_clean = (row["work"] or {}).get("clean_at_stop")
        row["runs"].append(_new_run(now, ttl))
        _put(row, clean=False, state="starting", call="resume")
        _check_money(state, now)
        if crew:
            _check_away(state, now, row["task"])

    def send():
        client.resume(ident, ttl)   # never with --no-env: that would delete the Claude login on the boat
        return ident

    try:
        found = _launch(client, token, send, lambda rows: [r for r in rows if r["id"] == ident and r["state"] not in ("stopped", "stopping")], wait)
    except (RateLimited, Declined) as error:
        with fb_common.change() as state:
            row = _row(state, token)
            row["runs"][-1]["until"] = row["runs"][-1]["from"]
            _put(row, clean=bool(was_clean), state="stopped", call=None, note="not resumed: %s" % short(str(error)))
        raise
    except Unreachable as error:
        raise _lost(token, name, error)
    return _check_copy(client, _landed(token, found))


# ---------------------------------------------------------------- stopping, renewing, deleting

def _owned(client, row):
    """The live row of this boat, after the live list showed its id with our label."""
    if row["id"] is None or (row["state"] == "starting" and now_epoch() - row.get("since", 0) < SETTLE_AGE):
        raise FirstboatError(REFUSED, "%s is %s and cannot be touched yet; run `fb_boat.py sync`" % (row["name"], row["state"]))
    live = next((live for live in client.list() if live["id"] == row["id"]), None)
    if live is None:
        raise FirstboatError(REFUSED, "%s is not in the list of real boats any more; run `fb_boat.py sync`" % row["name"])
    if live["labels"].get(LABEL) != row["token"]:
        raise FirstboatError(REFUSED, "the boat with the id of %s does not carry this skill's label; it is left alone" % row["name"])
    return live


def _unchanged(client, row):
    """True when everything on the running boat is what was fetched. It ends the tmux session and looks again, so
    that nothing can be written between the look and what follows. Raises Unreachable."""
    work = row["work"]

    def same():
        seen = probe(client, row)
        return (bool(seen["head"]) and seen["head"] == work.get("fetched_head") and seen["dirty"] == 0 and seen["elsewhere"] == 0
                and seen["report"] == work.get("fetched_report"))

    if not work or not work.get("fetched_at") or not same():
        return False
    client.exec(row["id"], "tmux kill-session -t %s 2>/dev/null; true" % shlex.quote("=" + row["name"]))
    return same()


def _same_run(state, before):
    """The row as it is now; refused when it was resumed, deleted or given up since `before` was read."""
    row = _row(state, before["token"])
    if row.get("call") == "delete" and row["state"] not in OVER:
        raise FirstboatError(REFUSED, "a delete of %s was begun and its end is not known; repeat the delete, or keep the boat: from 10 minutes "
                             "after it `fb_boat.py sync` takes the mark away" % row["name"])
    if len(row["runs"]) != len(before["runs"]) or row["state"] in OVER:
        raise FirstboatError(REFUSED, "%s changed while this call ran (it is %s now); run `fb_boat.py sync`" % (row["name"], row["state"]))
    return row


def stop_boat(name, client=None):
    """Save what was unchanged since the fetch, stop the boat and wait a moment. Its files stay."""
    row = find_boat(fb_common.load(), name)
    if row["state"] == "stopped":
        return row
    client = client or Client()
    live = _owned(client, row)
    if live["state"] == "stopped":
        return _stopped(row)
    with fb_common.change() as state:
        _ran_on(_same_run(state, row), live, now_epoch())
    clean = None if live["state"] == "stopping" else False   # a stop under way keeps the proof it began with
    if live["state"] == "running":
        with contextlib.suppress(Unreachable):
            clean = _unchanged(client, row)
    return _stop_now(client, row, clean)


def _stopped(before):
    with fb_common.change() as state:
        row = _same_run(state, before)
        _close(row, now_epoch())
        _put(row, state="stopped", call=None)
    return row


def _stop_now(client, row, clean):
    token, ident = row["token"], row["id"]
    with fb_common.change() as state:
        _put(_same_run(state, row), clean, state="stopping", call="stop")
    error = None
    try:
        client.stop(ident)
    except BoatError as failure:
        error = failure
    state, read = None, False
    for seconds in STOP_PAUSES:
        pause(seconds)
        try:
            live = next((live for live in client.list(token) if live["id"] == ident), None)
        except BoatError:
            read = False
            continue
        read, state = True, live["state"] if live else None
        if state == "stopped":
            return _stopped(row)
        if state in ("running", "error") and isinstance(error, Declined):
            break
    still = error is not None and read and state in ("running", "error")
    if still or error and not read:
        with fb_common.change() as ledger:
            now = _same_run(ledger, row)
            if read:
                _put(now, False, state=state, call=None, note="the stop failed: %s" % short(str(error)))
            else:
                _put(now, False, state="unknown")
    if still:
        raise FirstboatError(error.code, "%s was not stopped, it %s and still costs money: %s" % (
            row["name"], "still runs" if state == "running" else "is broken (error)", error))
    if error and not read:
        raise FirstboatError(UNREACHABLE, "it is not known whether %s stopped: %s; run `fb_boat.py sync`" % (row["name"], error))
    return _update(token)   # still stopping: the run stays open until sync sees it stopped


def extend_boat(name, client=None):
    """Set the automatic stop to ttl seconds from now."""
    row = find_boat(fb_common.load(), name)
    if row["state"] != "running":
        raise FirstboatError(REFUSED, "%s is %s, not running; nothing was renewed" % (name, row["state"]))
    client = client or Client()
    if _owned(client, row)["state"] != "running":
        raise FirstboatError(REFUSED, "%s does not run any more; run `fb_boat.py sync`" % name)
    token = row["token"]
    with fb_common.change() as state:
        row = _row(state, token)
        if row["state"] != "running":
            raise FirstboatError(REFUSED, "%s is %s now; nothing was renewed" % (name, row["state"]))
        run, ttl, now = row["runs"][-1], state["settings"]["ttl"], now_epoch()
        old, new = run["deadline"], now + ttl
        run["deadline"] = new
        if new > old:   # an earlier stop only saves money
            _check_money(state, now)
        run["deadline"] = max(old, new)   # until the answer is there, the later one counts
        mine = run["renewals"] = run.get("renewals", 0) + 1

    def deadline(value):
        with fb_common.change() as state:
            row = _row(state, token)
            if row["runs"][-1]["until"] is None and row["runs"][-1].get("renewals") == mine:   # else another renewal ran beside this one
                row["runs"][-1]["deadline"] = value
        return row

    try:
        client.extend(row["id"], ttl)
    except (Declined, RateLimited):
        deadline(old)
        raise
    return deadline(new)


def delete_boat(name, discard=None, client=None):
    """Delete a boat for good. Without the owner's words only when nothing on it is missing here."""
    if discard is not None and not discard.strip():
        raise FirstboatError(BAD_INPUT, "--discard needs the owner's words")
    row = find_boat(fb_common.load(), name)
    client = client or Client()
    live = _owned(client, row)
    with fb_common.change() as state:
        row = _row(state, row["token"])   # work may have been sent since
        _refuse_kept(state, row)
        if _copied_from(state, row) and discard is None:
            raise FirstboatError(REFUSED, "boats are copied from %s (boat fork), so it is not deleted. Only on the owner's word: --discard with their "
                                 "words; after that a new template needs `template-make` and `template-save`" % name)
        _ran_on(row, live, now_epoch())
    if row["kind"] == "template":
        reason = "the template's boat"
    elif row["work"] is None:
        reason = "nothing was sent to it"
    elif discard is not None:
        reason = "unfetched work discarded, the owner's words: %s" % fb_common.scrub(discard.strip())
    else:
        task = next((task for task in fb_common.load()["tasks"] if task["slug"] == row["task"]), None)
        if task and task["state"] in ("sent", "working", "question"):
            raise FirstboatError(REFUSED, "the task %s on %s is %s, perhaps with a fix that was just sent; it is not deleted. Fetch its result or "
                                 "drop the task first, or pass --discard with the owner's words" % (task["slug"], name, task["state"]))
        _check_fetched(client, row, live)
        reason = "its commits and its report were fetched"
    done = _delete_now(client, row, reason)
    if row["kind"] == "template":
        with fb_common.change() as state:
            if (state.get("template") or {}).get("way") == "boat":
                del state["template"]
    return done


def _check_fetched(client, row, live):
    name, work = row["name"], row["work"]
    ways = "Fetch it first (fb_crew.py fetch), or pass --discard with the owner's words"
    if not work.get("fetched_at"):
        raise FirstboatError(REFUSED, "the work on %s was never fetched; it is not deleted. %s" % (name, ways))
    if live["state"] == "running":
        try:
            same = _unchanged(client, row)
        except Unreachable as error:
            raise FirstboatError(REFUSED, "%s does not answer, so it is not sure that its work is here; it is not deleted: %s" % (name, error))
        if not same:
            raise FirstboatError(REFUSED, "%s has changes that were not fetched, perhaps on another branch, in a stash or in another worktree "
                                 "(`fb_crew.py look`: dirty, elsewhere); it is not deleted. %s" % (name, ways))
    elif live["state"] == "error":
        raise FirstboatError(REFUSED, "%s is broken (error), so nobody can look whether its work is here; it is not deleted. To give up what is "
                             "still on it, pass --discard with the owner's words" % name)
    elif live["state"] != "stopped":
        raise FirstboatError(REFUSED, "%s is %s; it is not deleted. Run `fb_boat.py sync` and try again" % (name, live["state"]))
    elif row["state"] != "stopped" or work.get("clean_at_stop") is not True:
        raise FirstboatError(REFUSED, "%s stopped without a proof that all its work was fetched; it is not deleted. Resume it, fetch, "
                             "then delete, or pass --discard with the owner's words" % name)


def _refuse_kept(state, row):
    if row["id"] in state.get("kept", {}):
        raise FirstboatError(REFUSED, "%s is named as kept, so it is not deleted; `fb_boat.py keep --boat %s --off` ends that, on the owner's word"
                             % (row["name"], row["name"]))


def _delete_now(client, row, reason, swept=False):
    """Delete, and write `deleted` only after a good list does not show the id any more. swept: nobody asked for it, so the
    ledger must still say under the lock that the boat is left over, and of two cleaners only one goes on."""
    token, name, ident = row["token"], row["name"], row["id"]
    with fb_common.change() as state:
        now = _row(state, token)
        if now["work"] != row["work"] or len(now["runs"]) != len(row["runs"]) or now["state"] in OVER:
            raise FirstboatError(REFUSED, "%s changed while this call ran (it is %s now); it is not deleted" % (name, now["state"]))
        _refuse_kept(state, now)
        if swept and (now["state"] != row["state"] or sort_boat(state, now) != (LEFT_OVER, "")
                      or now.get("call") == "delete" and now_epoch() - now.get("deleting", 0) < SETTLE_AGE):
            raise FirstboatError(REFUSED, "%s is not left over any more, or another call deletes it right now" % name)
        _put(now, call="delete", deleting=now_epoch(), note=reason)
    if not swept:   # a cleaner tries again by itself, so it writes its line when the boat is gone
        fb_common.log_event({"event": "delete", "boat": name, "id": ident, "task": row.get("task"), "why": reason})
    error, there = None, None
    try:
        client.delete(ident)
    except BoatError as failure:
        error = failure
    for seconds in DELETE_PAUSES:
        pause(seconds)
        try:
            there = any(live["id"] == ident for live in client.list())
        except BoatError:
            there = None
            continue
        if not there or isinstance(error, Declined):
            break
    if there is False:
        with fb_common.change() as state:
            row = _row(state, token)
            settled = row["state"] in OVER   # a sync beside this call saw it first
            if not settled:
                _finish(state, row, "deleted", reason)
        if swept and not settled:
            _log_swept(row)
        return row
    if there and isinstance(error, Declined):
        _update(token, call=None, note="not deleted: %s" % short(str(error)))
        raise FirstboatError(REFUSED, "%s was not deleted: %s" % (name, error))
    _update(token, state="unknown")
    raise FirstboatError(UNREACHABLE, "it is not known whether %s is deleted%s; it counts until `fb_boat.py sync` settles it"
                         % (name, ": %s" % error if error else ""), boat_name=name)


# ---------------------------------------------------------------- comparing with the real boats

def sync(client=None):
    """Compare the ledger with one good live list. Returns the rows that changed; a vanished boat with work that
    was not fetched has the key lost_work."""
    before = {boat["token"]: boat for boat in fb_common.load()["boats"]}
    if not before:
        return []
    client = client or Client()
    lives = client.list()
    changed, unchecked, swept = [], [], []
    with fb_common.change() as state:
        now = now_epoch()
        for row in state["boats"]:
            # a row that another process changed since the list was asked for is judged by the next sync
            if before.get(row["token"]) != row:
                continue
            if row["state"] in OVER and not _back(state, row, lives, now):
                continue
            old = json.dumps(before[row["token"]], sort_keys=True)
            adopted = _compare(state, row, lives, now)
            if json.dumps(row, sort_keys=True) != old:
                changed.append(row["token"])
                if row["state"] == "deleted" and row["note"].startswith(SWEPT):
                    swept.append(dict(row))   # the cleaner's answer was lost, and the boat is gone
            if row["state"] == "running" and row.get("checked") is False and (adopted or now - row.get("since", 0) >= SETTLE_AGE):
                unchecked.append(dict(row))
    for row in swept:
        _log_swept(row)
    for row in unchecked:
        try:
            _check_copy(client, row, pauses=(0,))   # one try: a watcher's look must not wait for a boat that does not answer
        except FirstboatError as error:
            _update(row["token"], note=short(str(error)))
        changed.append(row["token"])
    return [row for row in fb_common.load()["boats"] if row["token"] in changed]


def _back(state, row, lives, now):
    """A boat that was given up, but is in the list again with our label: it costs money, so its row is opened again."""
    live = next((live for live in lives if live["labels"].get(LABEL) == row["token"] and row["id"] in (None, live["id"])), None)
    if live is None:
        return False
    others = [boat for boat in state["boats"] if boat is not row and boat["state"] not in OVER]
    note = "it was given up as %s and is there again" % row["state"]
    if row["name"] in [boat["name"] for boat in others]:
        old, held = row["name"], {boat["name"] for boat in others} | {live["name"] for live in lives}
        row["number"] = next(n for n in range(1, len(held) + 2) if "boat-%d" % n not in held)
        row["name"] = "boat-%d" % row["number"]
        note += "; it was %s, and Claude's tmux session on it still has that name" % old
    if row["task"] and any(boat["task"] == row["task"] for boat in others):
        note += "; its task %s has another boat now" % row["task"]
        row["task"] = None
    row.pop("lost_work", None)
    if live["state"] != "stopped":
        row["runs"][-1]["until"] = None   # it ran on all the time
    _put(row, clean=False, state="unknown", id=live["id"], call=None, note=note)
    if row["runs"][-1]["until"] is None and row["runs"][-1]["deadline"] <= now:
        row["runs"][-1]["deadline"] = now + state["settings"]["ttl"]
    _history(state, row, "%s is there again" % row["name"])
    return True


def strangers(client=None):
    """Real boats with this skill's label that the ledger does not know: of another laptop, or lost with a damaged or
    restored state file, or a second one with the label of a known boat. They are named, never counted or touched."""
    lives = (client or Client()).list()   # before the ledger: a boat started meanwhile is in the ledger first
    boats = fb_common.load()["boats"]
    known, waiting = {boat["id"] for boat in boats}, {boat["token"] for boat in boats if boat["id"] is None}
    return [{"id": live["id"], "name": live["name"], "state": live["state"]} for live in lives
            if live["labels"].get(LABEL) and live["id"] not in known and live["labels"][LABEL] not in waiting]


def _compare(state, row, lives, now):
    """Settle one row against the live list. True when a lost boat was found again."""
    age, was, call = now - row.get("since", 0), row["state"], row.get("call")
    if was == "starting" and age < SETTLE_AGE:
        return False   # its start is still under way
    mine = [live for live in lives if live["id"] == row["id"]] if row["id"] else [live for live in lives if live["labels"].get(LABEL) == row["token"]]
    if not mine:
        if row["id"] is None:
            # the reservation's time, not the state's: the boat may show up late
            if now - row["runs"][-1]["from"] >= SETTLE_AGE:
                row["runs"][-1]["until"] = row["runs"][-1]["from"]   # there was no boat, so it cost nothing
                _finish(state, row, "gone", "the lost start made no boat that can be seen")
        elif call == "delete":
            _finish(state, row, "deleted", row["note"])
        else:
            _vanished(state, row)
        return False
    live = mine[0]
    if live["labels"].get(LABEL) != row["token"]:
        row["note"] = "its label is gone or changed; it is counted but not touched"
        return False
    if len(mine) > 1:
        row["note"] = "MORE THAN ONE boat carries this label; not touched, look at: " + ", ".join(other["id"] for other in mine[1:])
    _ran_on(row, live, now)
    if call == "delete" and now - row.get("deleting", 0) >= SETTLE_AGE:
        _put(row, call=None, note="a delete was begun and did not happen; the boat is still there")
    if live["state"] == "stopped" and call == "resume" and now - row["runs"][-1]["from"] < SETTLE_AGE:
        return False   # the lost resume may still take effect
    if was == "stopping" and live["state"] == "running":
        if age < SETTLE_AGE:
            return False
        _put(row, clean=False, note="the stop did not happen; it still runs")
    if live["state"] != was or row["id"] is None:
        _settle(row, live, now, state["settings"]["ttl"])
    return was in ("starting", "unknown") and row["state"] == "running" and call in ("new", "resume")


def _vanished(state, row):
    work, note = row["work"], "it is not in the list of real boats any more"
    if work and not work.get("fetched_at"):
        row["lost_work"] = "%s: the work of %s was never fetched and is lost" % (row["name"], row["task"])
    elif work and not (row["state"] == "stopped" and work.get("clean_at_stop")):
        row["lost_work"] = "%s: what %s changed after the fetch of %s, if anything, is lost" % (
            row["name"], row["task"], fb_common.stamp(work["fetched_at"]))
    _finish(state, row, "gone", row.get("lost_work") or note)


# ---------------------------------------------------------------- housekeeping

WORKING, KEPT, LEFT_OVER, TEMPLATE, NOT_OURS = "working", "kept on purpose", "left over", "template", "not ours"
GROUPS = (WORKING, KEPT, LEFT_OVER, TEMPLATE, NOT_OURS)
NOT_MINE = "not mine, I do not touch it"
FOR_NEW_BOATS = "needed for new boats"
SWEPT = "cleaned up: "


def _log_swept(row):
    fb_common.log_event({"event": "cleaned", "boat": row["name"], "id": row["id"], "task": row["task"], "why": row["note"]})


def _task_of(state, row):
    return next((task for task in state["tasks"] if task["slug"] == row["task"]), None)


def sort_boat(state, row):
    """(group, why) of one boat of the ledger, by the ledger alone. LEFT_OVER without a why: nothing speaks against
    deleting it; sweep() still looks at the boat itself before it does. For a boat that stays, why says in plain words why, and
    the one thing that ends it."""
    if row["id"] in state.get("kept", {}):
        return KEPT, "named as kept: it stays until you say `fb_boat.py keep --boat %s --off`" % row["name"]
    awake, task, work = row["state"] != "stopped", _task_of(state, row), row["work"] or {}
    if row["kind"] == "captain":
        return (WORKING, "the night boat runs on it") if awake else (KEPT, "the night boat's boat: /ahoy (fb_night.py take) brings its work back")
    if row["kind"] == "template":
        if awake:
            return WORKING, "the template is made on it"
        if _copied_from(state, row):
            return TEMPLATE, ("%s: boats are copied from it (boat fork); its data must not expire, so it is switched on and off at the next start "
                              "after %d days" % (FOR_NEW_BOATS, TEMPLATE_DAYS))
        return LEFT_OVER, "the template's boat, and no boat is copied from it: say keep (`fb_boat.py keep`) or delete, once the template is saved"
    if task is None:
        return LEFT_OVER, "no task belongs to it, so nobody can say what it holds: say keep or delete"
    slug, stage = task["slug"], task["state"]
    if (row.get("woken") or {}).get("why") and not awake and fb_common.unfetched(row):
        return (LEFT_OVER if stage in ("landed", "dropped") else KEPT), row["woken"]["why"]
    if stage == "question" or any(ask["task"] == slug and ask["state"] == "open" for ask in state["decisions"]):
        return KEPT, "a question of task %s waits for your answer" % slug
    fetched_scout = task["kind"] == "scout" and stage in ("reported", "checked") and work.get("fetched_at")
    if stage not in ("landed", "dropped") and not fetched_scout:
        if row["state"] in ("unknown", "error"):
            return KEPT, "it is %s, and task %s is not over" % (row["state"], slug)
        if stage == "waiting":
            return WORKING if awake else KEPT, "the start of task %s is not finished: dispatch it again" % slug
        if stage == "checked" and fb_task.pr_open(task):
            return KEPT, "task %s has pull request #%d open: it goes when the pull request is merged (fb_land.py look)" % (slug, task["pull_request"]["number"])
        if stage in ("reported", "checked") and task["kind"] == "ship":
            return KEPT, "task %s %s" % (slug, "waits for your yes to merge" if stage == "checked" else
                                         "is reported, its result is not landed yet: it waits for the check and your yes to merge")
        if stage in ("reported", "checked"):
            return KEPT, "the result of scout %s is not fetched: fetch it" % slug
        if awake:
            return WORKING, "task %s is %s" % (slug, stage)
        return KEPT, ("task %s is %s and its work is not fetched: it waits to be woken to go on (`fb_boat.py resume`, `fb_crew.py restart`), "
                      "or for you to drop the task" % (slug, stage))
    if row["state"] not in ("running", "stopped"):
        return LEFT_OVER, "it is %s, so nobody can look at what it holds" % row["state"]
    if work and not work.get("fetched_at") and awake:
        return LEFT_OVER, "task %s is %s, but the work was never fetched; only the owner's words delete it (delete --discard)" % (slug, stage)
    if work and not awake and fb_common.unfetched(row):
        return LEFT_OVER, ("task %s is %s, but it stopped without a proof that all its work was fetched; the next clean wakes it once, "
                           "fetches its branch and deletes it when nothing is left" % (slug, stage))
    return LEFT_OVER, ""


def _copied_from(state, row):
    """True for the template boat while new boats are copied from it."""
    return row["kind"] == "template" and (state.get("template") or {}).get("way") == "boat" and row["state"] not in OVER


def may_go(state):
    """The boats that the ledger calls left over with nothing to save."""
    return [row for row in state["boats"] if row["state"] not in OVER and sort_boat(state, row) == (LEFT_OVER, "")]


def sweep(client, only=None):
    """Delete the boats of may_go() (of these tokens only) that hold nothing when they are looked at. Needs a ledger that was just
    synced. Returns the deleted rows, and {token: (group, why)} for those that stay."""
    deleted, stay = [], {}
    for row in may_go(fb_common.load()):
        if only is None or row["token"] in only:
            try:
                deleted.append(_sweep_one(client, row))
            except FirstboatError as error:
                if error.code == fb_common.BAD_STATE:
                    raise
                stay[row["token"]] = error.extra.get("group", LEFT_OVER), short(str(error))
    _record_spend()
    return deleted, stay


def _record_spend():
    """What each task that is over cost goes into its record once (fb_pipeline_spend.py); this never raises."""
    import fb_pipeline_spend
    fb_pipeline_spend.record_over()


def _sweep_one(client, row):
    live, task = _owned(client, row), _task_of(fb_common.load(), row)
    if live["state"] != row["state"]:
        raise FirstboatError(REFUSED, "%s is %s now; the next clean looks again" % (row["name"], live["state"]))
    if row["work"] is not None:
        if live["state"] == "running":
            seen = probe(client, row)
            if seen["session"] == "alive" and fb_common.claude_now(seen["pane"].splitlines()) == fb_common.WORKS:
                raise FirstboatError(REFUSED, "Claude is at work on %s" % row["name"], group=WORKING)
            if seen["question"] and task and task["state"] not in ("landed", "dropped"):
                raise FirstboatError(REFUSED, "a question on %s waits for an answer" % row["name"], group=KEPT)
        _check_fetched(client, row, live)
    holds = "its commits and its report were fetched" if row["work"] else "nothing was sent to it"
    return _delete_now(client, row, "%stask %s is %s, %s" % (SWEPT, task["slug"], task["state"], holds), swept=True)


def _in_base(state, row):
    """The base branch the task's boat was sent from, when it holds the commit fetched from the boat on the laptop: the work reached the
    base by another way (merged by hand, a bundle). None when it does not, or when the fetch brought no commit of the task's own."""
    task, work = _task_of(state, row), row.get("work") or {}
    if (not task or task["kind"] != "ship" or task["state"] not in ("reported", "checked") or task.get("night_merged")
            or not work.get("fetched_at") or not work.get("fetched_head") or not work.get("base")):
        return None
    if work["fetched_head"] == work.get("base_commit"):   # no commit of its own: that is no proof of anything
        return None
    repo = (state["projects"].get(task.get("project")) or {}).get("path")
    if not repo or not os.path.isdir(repo):
        return None
    try:
        done = fb_common.git(repo, "merge-base", "--is-ancestor", work["fetched_head"], "refs/heads/" + work["base"], check=False)
    except FirstboatError:
        return None
    return work["base"] if done.returncode == 0 else None


def _nothing_new(client, row):
    """True when the boat holds nothing that was not fetched: a stopped one by its proof, a running one by a look (that ends nothing)."""
    if row["state"] == "stopped":
        return not fb_common.unfetched(row)
    if row["state"] != "running":
        return False
    work = row["work"]
    try:
        seen = probe(client, row)
    except Unreachable:
        return False
    return (seen["head"] == work["fetched_head"] and seen["dirty"] == 0 and seen["elsewhere"] == 0
            and seen["report"] == work.get("fetched_report"))


def land_from_base(client, only=None):
    """A ship task that is reported or checked, whose fetched commit is in its base branch on the laptop already, counts as landed, when
    its boat holds nothing that was not fetched. Its boat then goes as after a landing. Returns [{task, base, boat}]."""
    landed = []
    state = fb_common.load()
    for row in [row for row in state["boats"] if row["state"] not in OVER and row["kind"] == "crew"]:
        if only is not None and row["token"] not in only:
            continue
        base = _in_base(state, row)
        if not base or not _nothing_new(client, row):
            continue
        note = "its commits are in %s already" % base
        with fb_common.change() as now:
            again, task = _row(now, row["token"]), _task_of(now, row)
            if again["work"] != row["work"] or again["state"] != row["state"] or _in_base(now, again) != base:
                continue   # changed meanwhile: the next clean looks again
            if task["state"] == "reported":
                fb_task.set_state(now, task, "checked", note)
            fb_task.set_state(now, task, "landed", note)
        fb_common.log_event({"event": "landed", "task": task["slug"], "boat": row["name"], "why": note})
        landed.append({"task": task["slug"], "base": base, "boat": row["name"]})
    if only is None:
        landed += _land_without_boat()
    return landed


def _last_boat(state, slug):
    """The newest row of the task's boats, when every one of them is over (deleted or gone), else None."""
    rows = [row for row in state["boats"] if row.get("task") == slug and row["kind"] == "crew"]
    return rows[-1] if rows and all(row["state"] in OVER for row in rows) else None


def _land_without_boat():
    """A reported or checked ship task whose boat was deleted (on the owner's word), and whose fetched commit is in its base on the laptop,
    counts as landed too: there is no boat left to look at. Returns [{task, base, boat: None}]."""
    landed, state = [], fb_common.load()
    for task in state["tasks"]:
        last = _last_boat(state, task["slug"])
        base = last and _in_base(state, last)
        if not base:
            continue
        note = "its commits are in %s already" % base
        with fb_common.change() as now:
            again, row = fb_common.find_task(now, task["slug"]), _last_boat(now, task["slug"])
            if row is None or row["token"] != last["token"] or row["work"] != last["work"] or _in_base(now, row) != base:
                continue   # changed meanwhile: the next clean looks again
            if again["state"] == "reported":
                fb_task.set_state(now, again, "checked", note)
            fb_task.set_state(now, again, "landed", note + "; its boat %s was deleted before" % last["name"])
        fb_common.log_event({"event": "landed", "task": task["slug"], "boat": None, "why": note})
        landed.append({"task": task["slug"], "base": base, "boat": None})
    return landed


NOT_SAVED = "holds work that was not saved: say keep or delete"


def to_wake(state):
    """The stopped crew boats that the cleaner wakes once: their task is over (landed or dropped), or its commits are in its base
    already, and nothing proves that all of their work was fetched."""
    found = []
    for row in state["boats"]:
        task = _task_of(state, row)
        if (row["kind"] != "crew" or row["state"] != "stopped" or not row.get("work") or row.get("woken") or task is None
                or row["id"] in state.get("kept", {}) or not fb_common.unfetched(row)
                or any(ask["task"] == task["slug"] and ask["state"] == "open" for ask in state["decisions"])):
            continue
        if task["state"] in ("landed", "dropped") or _in_base(state, row):
            found.append(row)
    return found


def wake_left(client, landed=None):
    """Wake each boat of to_wake() once, one after another: resume it (with the maximum and the spending limit), fetch its branch to the
    laptop as fb/<task>, look again and delete it when nothing is left. A boat whose try failed stays, with the reason in row.woken.why;
    uncommitted files are never thrown away. Never while the night boat is on duty. Returns [{boat, task, done, why}]; a task that
    counts as landed after the fetch is added to landed."""
    landed = [] if landed is None else landed
    if fb_common.night_row():
        return []
    results = []
    for row in to_wake(fb_common.load()):
        done, why = _wake_one(client, row, landed)
        if done is not None:
            results.append({"boat": row["name"], "task": row["task"], "done": done, "why": why})
    return results


def _wake_one(client, row, landed):
    """(done, why): done is "deleted", "kept" (the try failed or found unsaved work) or "waits" (not tried: no place or no money).
    A task that counts as landed after the fetch is added to landed."""
    name, token = row["name"], row["token"]
    with fb_common.change() as state:   # the one try is claimed first: of two cleaners only one wakes it
        now = _row(state, token)
        if now.get("woken") or now["state"] != "stopped" or now["work"] != row["work"] or fb_common.night_row(state):
            return None, ""
        now["woken"] = {"at": now_epoch(), "why": None}
    try:
        resume_boat(name, client)
    except FirstboatError as error:
        if error.code in (MAX_REACHED, LIMIT_REACHED, RATE_LIMITED):   # nothing was done: the next clean tries again
            with fb_common.change() as state:
                _row(state, token).pop("woken", None)
            return "waits", "not woken now: %s" % short(str(error), 200)
        return "kept", _woken(client, token, "woken once to fetch it, and the wake failed: %s; say keep or delete" % short(str(error), 200),
                              stop=False)
    try:
        row = _row(fb_common.load(), token)
        seen = probe(client, row)
        if seen["dirty"] or seen["elsewhere"]:
            what = ("%d files that are not committed" % seen["dirty"] if seen["dirty"] > 0 else
                    "commits or files on another branch, in a stash or in another worktree")
            return "kept", _woken(client, token, "%s (%s)" % (NOT_SAVED, what))
        _fetch_rest(client, row, seen)
        landed.extend(land_from_base(client, only={token}))
        state = fb_common.load()
        row = _row(state, token)
        if sort_boat(state, row) != (LEFT_OVER, ""):
            return "kept", _woken(client, token, "its branch was fetched, but it does not go: %s" % (sort_boat(state, row)[1] or "?"))
        _sweep_one(client, row)
    except FirstboatError as error:
        if error.code == fb_common.BAD_STATE:
            raise
        return "kept", _woken(client, token, "woken once to fetch it, and that failed: %s; say keep or delete" % short(str(error), 200))
    return "deleted", "woken once, its branch fetched to the laptop, nothing was left on it"


def _woken(client, token, why, stop=True):
    """The one try is over and the boat stays: it is stopped again, and the reason stays in its row."""
    if stop:
        with contextlib.suppress(FirstboatError):
            stop_boat(_row(fb_common.load(), token)["name"], client)
    with fb_common.change() as state:
        row = _row(state, token)
        row["woken"] = {"at": (row.get("woken") or {}).get("at") or now_epoch(), "why": why}
    return why


def _fetch_rest(client, row, seen):
    """Bring the task branch of a woken boat to the laptop. A task that waits for its landing is fetched as always (fb_crew.py fetch); for
    one that is over, only the branch comes, to fb/<task>, and its newest report beside the old one."""
    import fb_crew   # it imports this file
    state = fb_common.load()
    task, work = _task_of(state, row), row["work"]
    if task["state"] in ("reported", "checked"):
        fb_crew.fetch(task["slug"], client, stop=False)    # the cleaner looks at it again and then deletes or stops it
        return
    repo = fb_crew.project_path(state, task["project"])
    script = ("mkdir -p {remote} && cd {folder} || exit 1; head=$(git rev-parse -q --verify {ref}) || {{ echo nobranch; exit 0; }}; "
              "count=$(git rev-list --count {base}..\"$head\") || exit 1; rm -f {remote}/result.bundle; "
              "if [ \"$count\" != 0 ]; then git bundle create -q {remote}/result.bundle {base}..{ref} || exit 1; fi; "
              "echo \"packed $head $count\"").format(folder=shlex.quote(work["dir"]), remote=REMOTE, ref=shlex.quote("refs/heads/" + work["branch"]),
                                                    base=shlex.quote(work["base_commit"]))
    last = (fb_crew.run(client, row, script, "packing the branch", 600).strip().splitlines() or [""])[-1]
    said = re.fullmatch(r"packed (%s) ([0-9]{1,9})" % fb_crew.SHA.pattern, last)
    if not said:
        raise FirstboatError(REFUSED, "%s has no branch %s, or its answer was not understood" % (row["name"], work["branch"]))
    head, count = said.group(1), int(said.group(2))
    if head != seen["head"]:
        raise FirstboatError(REFUSED, "the work folder on %s is not at the end of %s" % (row["name"], work["branch"]))
    earlier = {(other.get("work") or {}).get("fetched_head") for other in state["boats"]
               if other.get("task") == task["slug"] and other["token"] != row["token"]} - {None}
    if count:
        with fb_crew.transit(task["slug"] + ".rest") as path:
            client.get(row["id"], REMOTE + "/result.bundle", path)
            fb_crew.take_commits(repo, task["slug"], work, path, head, earlier)
    report = seen["report"]
    if report and report != work.get("fetched_report"):
        text = fb_crew.get_report(client, row, task["slug"], report)
        fb_common.write_text(os.path.join(fb_common.folder("reports"), "%s.%s.md" % (task["slug"], row["name"])), text)
    with fb_common.change() as state:
        now = _row(state, row["token"])
        if now["work"] != work:
            raise FirstboatError(REFUSED, "%s changed while its branch was fetched" % row["name"])
        now["work"].update(fetched_head=head, fetched_report=report, fetched_at=now_epoch())
        _history(state, now, "%s woken by the cleaner, %s fetched to %s" % (row["name"], work["branch"], head[:12]))


def clean(client=None, look=False):
    """Compare, count as landed what is in its base already, delete what is left over and holds nothing (not with look), and sort every
    boat of the account."""
    client = client or Client()
    lost = [row["lost_work"] for row in sync(client) if row.get("lost_work")]
    landed = [] if look else land_from_base(client)
    deleted, stay = ([], {}) if look else sweep(client)
    woken = [] if look else wake_left(client, landed)
    result = {"deleted": [{"boat": row["name"], "task": row["task"], "why": row["note"]} for row in deleted]
              + [{"boat": row["boat"], "task": row["task"], "why": row["why"]} for row in woken if row["done"] == "deleted"],
              "lost_work": lost, "landed": landed, "woken": woken}
    try:
        lives = client.list()
    except BoatError as error:
        raise FirstboatError(error.code, "the boats cannot be listed after the cleaning: %s" % error, **result)
    result["boats"] = survey(fb_common.load(), lives, stay, {row["boat"]: row["why"] for row in woken if row["done"] == "waits"})
    result["lines"] = [("landed: task %s, its commits are in %s already, " % (row["task"], row["base"]))
                       + ("so %s goes as after a landing" % row["boat"] if row["boat"] else "and its boat was deleted before")
                       for row in landed] + ["deleted: %s, %s" % (row["boat"], row["why"]) for row in result["deleted"]] + board_lines(result["boats"])
    return result


def board_lines(rows):
    """Plain lines of survey() rows: each boat with why it is there and the one thing that ends it; the template apart; the boats
    that firstboat did not start named once."""
    lines, strangers = [], []
    for row in rows:
        if row["group"] == NOT_OURS and row["why"] == NOT_MINE:
            strangers.append(row["boat"] or row["id"])
        elif row["group"] == TEMPLATE:
            lines.append("template: %s (%s), %s" % (row["boat"], row["state"], row["why"]))
        else:
            lines.append("%s: %s (%s, %s%s), holds %s, costs %s. %s" % (row["group"], row["boat"], row["state"], "task %s, " % row["task"] if row["task"] else "",
                                                                     row["age"], row["holds"], row["costs"], row["why"]))
    if strangers:
        lines.append("%s: %s" % (NOT_MINE, ", ".join(strangers)))
    return lines


def survey(state, lives, stay=None, waits=None):
    """One plain row for every boat in the ledger and in the live list, in the order of the groups. waits: {name: why} of the boats
    that the cleaner did not wake this time."""
    now, found, by_id = now_epoch(), [], {live["id"]: live for live in lives}
    rows = [row for row in state["boats"] if row["state"] not in OVER]
    for row in rows:
        group, why = sort_boat(state, row)
        if (group, why) == (LEFT_OVER, ""):
            group, why = (stay or {}).get(row["token"]) or (group, "nothing is left to do or to save; a clean deletes it")
        if row["name"] in (waits or {}):
            why = waits[row["name"]]
        if row["id"] in by_id and by_id[row["id"]]["labels"].get(LABEL) != row["token"]:
            group, why = NOT_OURS, "it was started here, but its label is gone or changed"
        spent = _cost({"boats": [row]}, 0, lambda run: max(now, run["from"]))
        rate = "nothing while it is stopped" if row["state"] == "stopped" else "$%.3f an hour" % price(row["size"])
        found.append({"group": group, "boat": row["name"], "id": row["id"], "task": row["task"], "state": row["state"],
                      "age": _age(now - row["runs"][0]["from"]) if row["runs"] else "age not known", "holds": _holds(row),
                      "costs": "%s, $%.2f so far" % (rate, spent),
                      "why": why})
    known, tokens = {row["id"] for row in rows}, {row["token"] for row in rows if row["id"] is None}
    for live in lives:
        mark = live["labels"].get(LABEL)
        if live["id"] in known or mark and mark in tokens:
            continue
        group, why = NOT_OURS, NOT_MINE
        if mark:
            why = ("an old template of firstboat, not known on this laptop: `fb_boat.py template-adopt` takes it over" if live["name"] == TEMPLATE_BOAT
                   else "started by firstboat, but not known on this laptop: you decide about it (stop or delete it with `boat`)")
        if live["id"] in state.get("kept", {}):
            group, why = KEPT, "named as kept: it stays until you say `fb_boat.py keep --boat %s --off`" % (live["name"] or live["id"])
        found.append({"group": group, "boat": live["name"], "id": live["id"], "task": None, "state": live["state"], "age": "age not known",
                      "holds": "something this skill does not know",
                      "costs": "nothing while it is stopped" if live["state"] == "stopped" else "the hourly price of its size", "why": why})
    return sorted(found, key=lambda row: GROUPS.index(row["group"]))


def _age(seconds):
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            return "%d %s%s old" % (seconds // size, word, "" if seconds // size == 1 else "s")
    return "just started"


def _holds(row):
    work = row["work"]
    if row["kind"] == "captain":
        return "tonight's tasks, boats and reports"
    if row["kind"] == "template":
        return "the template"
    if not work:
        return "no work"
    if not work.get("fetched_at"):
        return "work that was never fetched"
    return "work that was fetched, perhaps changed since" if fb_common.unfetched(row) else "nothing that is not here"


def housekeep(always=False):
    """clean() where nobody asked for it: whatever happens, the caller goes on. None when the ledger has nothing to delete."""
    try:
        state = fb_common.load()
        if always or may_go(state) or to_wake(state):
            return clean()
        _record_spend()   # a landing that keeps its boat, or has none
        return None
    except Exception as error:   # an order or a landing must not fail, or look failed, because of the cleaner
        return {"error": short("not cleaned: %s" % error), "deleted": getattr(error, "extra", {}).get("deleted", [])}


def keep_boat(name, off=False, client=None):
    """Name one real boat as kept, by its name or id, or end that."""
    if off:
        with fb_common.change() as state:
            kept = state.setdefault("kept", {})
            found = [ident for ident, known in kept.items() if name in (ident, known)]
            if len(found) != 1:
                raise FirstboatError(BAD_INPUT, "%d kept boats are called %s%s" % (len(found), name, "; name the id" if found else ""), kept=kept)
            del kept[found[0]]
        return kept
    found = [live for live in (client or Client()).list() if name in (live["id"], live["name"])]
    if len(found) != 1:
        raise FirstboatError(BAD_INPUT, "%d boats of the account are called %s%s" % (len(found), name, "; name the id" if found else ""),
                             ids=[live["id"] for live in found])
    with fb_common.change() as state:
        kept = state.setdefault("kept", {})
        kept[found[0]["id"]] = found[0]["name"]
    return kept


# ---------------------------------------------------------------- projects

def _same_path(one, two):
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(two))


def main_checkout(repo):
    """The real path of the main checkout of the git repo at `repo` (the top folder of a checkout or worktree)."""
    if not os.path.isdir(repo):
        raise FirstboatError(BAD_INPUT, "no such folder: %s" % repo)
    top = fb_common.git(repo, "rev-parse", "--show-toplevel")
    if not top or not _same_path(top, repo):
        raise FirstboatError(BAD_INPUT, "%s is not the top folder of a git checkout (that is %s)" % (repo, top or "missing: a bare repo"))
    first = fb_common.git(repo, "worktree", "list", "--porcelain").splitlines()[0]
    path = os.path.realpath(first[len("worktree "):])
    if not os.path.isdir(path) or not _same_path(fb_common.git(path, "rev-parse", "--show-toplevel") or os.devnull, path):
        raise FirstboatError(BAD_INPUT, "%s has no main checkout that can be used" % repo)
    return path


def allowed_project(state, name):
    """The row of a project whose files may go to a boat. Everything else is refused."""
    row = state["projects"].get(name)
    if not isinstance(row, dict) or not row.get("path") or not str(row.get("words") or "").strip():
        raise FirstboatError(REFUSED, "the project %s is not allowed: none of its files go to a boat before the owner says so (fb_boat.py allow)" % name)
    if not os.path.isdir(row["path"]) or os.path.normcase(os.path.realpath(row["path"])) != os.path.normcase(row["path"]):
        raise FirstboatError(REFUSED, "the folder of the project %s is gone or leads somewhere else now; allow it again" % name)
    return row


def _branch(folder):
    """The branch a checkout is on, or None for a detached HEAD."""
    head = fb_common.git(folder, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    return head[len("refs/heads/"):] if head.startswith("refs/heads/") else None


def base_of(path):
    """What a boat would get from this main checkout: {"base", "commit"}, and a "warning" when that may not be what is
    wanted. Nothing is fetched here, so the remote branch is as old as the last git fetch."""
    base = _branch(path)
    found = {"base": base, "commit": fb_common.git(path, "rev-parse", "-q", "--verify", "HEAD", check=False).stdout.strip() or None}
    if base is None:
        found["warning"] = "%s is on no branch, so nothing can be sent: check out its base branch first" % path
    elif found["commit"] is None:
        found["warning"] = "%s has no commit on %s yet, so nothing can be sent" % (path, base)
    else:
        remote = fb_common.git(path, "for-each-ref", "--format=%(upstream)", "refs/heads/" + base)
        remote = remote if remote.startswith("refs/remotes/") else "refs/remotes/origin/" + base
        count = fb_common.git(path, "rev-list", "--count", "refs/heads/%s..%s" % (base, remote), check=False)
        behind = int(count.stdout) if count.returncode == 0 else 0   # no such remote branch: nothing to compare with
        if behind:
            found["warning"] = "%s is %d commit%s behind %s, and a boat gets the local %s: pull it in %s before you send a task" % (
                base, behind, "" if behind == 1 else "s", remote[len("refs/remotes/"):], base, path)
    return found


def check_worktree(repo, path, base):
    """Refuse a worktree on another branch: the boat would get the main checkout's branch, without the work in the worktree."""
    if _same_path(repo, path):
        return
    own = _branch(repo)
    if own != base["base"]:
        raise FirstboatError(REFUSED, "%s is a worktree of %s, and a boat would get %s at %s from there, not %s; to send that, pass --repo \"%s\", "
                             "and to send the worktree's work, first merge %s into %s there" % (
                                 repo, path, base["base"] or "a detached HEAD", (base["commit"] or "no commit")[:12], own or "a detached HEAD",
                                 path, own or "it", base["base"] or "its base branch"))


def tangles(state):
    """The warning of each main checkout left on a task branch: the projects of both crews, and the repo this command runs in
    (at a first order it is not allowed yet)."""
    here = []
    with contextlib.suppress(FirstboatError, OSError):   # no repo here: nothing more to look at
        here = [main_checkout(fb_common.git(os.getcwd(), "rev-parse", "--show-toplevel"))]
    return fb_task.tangle_lines(state, here)


def allow(repo, words, name=None):
    if not words.strip():
        raise FirstboatError(BAD_INPUT, "--words needs the owner's words that allow this project")
    path = main_checkout(repo)
    base = base_of(path)
    check_worktree(repo, path, base)
    if name is None:
        name = re.sub(r"[^a-z0-9]+", "-", os.path.basename(path).lower()).strip("-")[:40]
    fb_common.check_slug(name)
    with fb_common.change() as state:
        for other, row in state["projects"].items():
            if (other == name) != _same_path(row["path"], path):
                raise FirstboatError(REFUSED, "%s is already allowed as %s; pass another --name or disallow it first" % (row["path"], other))
        kept = (state["projects"].get(name) or {}).get("pull_requests")   # allowed again: the owner's switch for pull requests stays
        state["projects"][name] = dict({"path": path, "allowed": fb_common.stamp(), "words": fb_common.scrub(words.strip())},
                                       **({"pull_requests": kept} if kept else {}))
    tracked = [item for item in fb_common.git(path, "ls-files", "-z").split("\0") if item]
    look_at = [item for item in tracked if any(fnmatch.fnmatch(item.rsplit("/", 1)[-1].lower(), like) for like in LOGIN_FILES)]
    return dict({"name": name, "path": path, "look_at": look_at,
                 "said": "A boat gets your git name and address from this project, so its commits are signed as yours."}, **base)


# ---------------------------------------------------------------- settings

def _number(kind, text, good, rule):
    try:
        value = kind(text)
    except ValueError:
        value = None
    if value is None or not good(value):
        raise FirstboatError(BAD_INPUT, "%s, not %r" % (rule, text))
    return value


def _one_of(text, values, key):
    if text not in values:
        raise FirstboatError(BAD_INPUT, "%s is one of %s, not %r" % (key, ", ".join(values), text))
    return text


def check_setting(key, text):
    if key == "max":
        return _number(int, text, lambda n: 1 <= n <= MAX_BOATS, "max is a whole number from 1 to %d" % MAX_BOATS)
    if key == "limit":
        return _number(float, text, lambda n: 0 < n <= MAX_LIMIT, "limit is dollars in 24 hours, more than 0 and at most %d" % MAX_LIMIT)
    if key == "ttl":
        return _number(int, text, lambda n: MIN_TTL <= n <= MAX_TTL, "ttl is seconds from %d to %d" % (MIN_TTL, MAX_TTL))
    if key == "size":
        return _one_of(text, tuple(PRICES), key)
    if key == "mode":
        return _one_of(text, ("auto", "bypassPermissions"), key)
    if key == "from":
        return _one_of(text, WAYS, key)
    if key == "view":
        return _one_of(text, ("python", "wezterm"), key)
    if key == "template":
        if not PLAIN_NAME.fullmatch(text):
            raise FirstboatError(BAD_INPUT, "template is a plain name of letters, digits and -, not %r" % text)
        return text
    if key == "boat":
        if not os.path.isfile(text):
            raise FirstboatError(BAD_INPUT, "boat is the path of the boat program; no such file: %s" % text)
        return os.path.abspath(text)
    raise FirstboatError(BAD_INPUT, "no such setting: %s (one of %s)" % (key, ", ".join(fb_common.DEFAULT_SETTINGS)))


def hours_to_ttl(text):
    hours = _number(float, text, lambda n: 0.25 <= n <= MAX_TTL / 3600, "hours is a number from 0.25 to %d" % (MAX_TTL // 3600))
    return str(round(hours * 3600))


def save_settings(values):
    checked = {key: check_setting(key, text) for key, text in values.items()}
    with fb_common.change() as state:
        state["settings"].update(checked)
    return state


# ---------------------------------------------------------------- looking in, and the template

def view_boat(name, client=None):
    """Put a terminal on the boat's screen and open its desktop here."""
    row = find_boat(fb_common.load(), name)
    if row["state"] != "running":
        raise FirstboatError(REFUSED, "%s is %s; only a running boat can be looked into" % (name, row["state"]))
    client = client or Client()
    _owned(client, row)
    desktop = _view_terminal(client, row)
    _open_secret(client.desktop(row["id"]), name)
    return {"boat": name, "opened": True, "terminal": not desktop.startswith(("error", "no ")), "desktop": desktop}


def _view_terminal(client, row):
    """A crew boat shows its Claude, the night boat its page, both read only and never twice (fb_crew.show_on_desktop): looking in
    changes nothing, so it also works while the night boat is on duty. The template boat gets a terminal to log Claude in."""
    import fb_crew
    if row["kind"] == "crew":
        return fb_crew.show_on_desktop(client, row)
    if row["kind"] == "captain":
        return fb_crew.show_on_desktop(client, row, "page")
    code, out, _ = client.exec(row["id"], '[ -e "${FIRSTBOAT_X11_DIR:-/tmp/.X11-unix}/X0" ] || { echo none; exit 0; }; '
                               "DISPLAY=:0 setsid nohup gnome-terminal --maximize >/dev/null 2>&1 </dev/null &")
    return "error: exit %s" % code if code else "no desktop" if out.strip() == "none" else "gnome-terminal on :0"


def _open_secret(url, name):
    opened = False
    with contextlib.suppress(Exception):   # an error text could hold the address
        opened = webbrowser.open(url)
    if not opened:
        raise FirstboatError(UNREACHABLE, "no browser could be opened for the desktop of %s; the address is a login and is not shown" % name)


def old_templates(state, lives):
    """(with, without): the live boats named like the template that the ledger does not know, with this skill's label and without it.
    One with the label was made by firstboat on another computer, or its ledger was lost."""
    rows = [row for row in state["boats"] if row["state"] not in OVER]
    ids, tokens = {row["id"] for row in rows}, {row["token"] for row in rows}
    named = [live for live in lives if live["name"] == TEMPLATE_BOAT and live["id"] not in ids and live["labels"].get(LABEL) not in tokens]
    return [live for live in named if live["labels"].get(LABEL)], [live for live in named if not live["labels"].get(LABEL)]


def _take_over(client):
    """The template that is on the account and not in the ledger, written into the ledger as one made here, and named as kept: another
    computer may copy its boats from it. Switches nothing on. Returns its row, or None when the account has none. A boat of that name
    without the label is refused: firstboat did not make it."""
    lives = client.list()
    ours, others = old_templates(fb_common.load(), lives)
    if len(ours) > 1:
        raise FirstboatError(REFUSED, "%d old templates named %s are on the account: %s. Keep the one with your Claude login, give the others another "
                             "name (`boat rename <id> <name>`), then run the same command again"
                             % (len(ours), TEMPLATE_BOAT, ", ".join("%s (%s)" % (live["id"], live["state"]) for live in ours)))
    if not ours:
        if others:
            raise FirstboatError(REFUSED, "a boat named %s is on the account (%s), but it does not carry firstboat's label: firstboat did not make it, so it "
                                 "is not taken over. Give it another name yourself (`boat rename %s <name>`), then run the same command again"
                                 % (TEMPLATE_BOAT, others[0]["id"], others[0]["id"]))
        return None
    live = ours[0]
    if live["state"] not in ("stopped", "running"):
        raise FirstboatError(REFUSED, "the old template %s (%s) is %s now, so it is not taken over yet: %s" % (
            TEMPLATE_BOAT, live["id"], live["state"], "wait a minute, then run the same command again" if live["state"] == "stopping" else
            "look at it at Boat (`boat list --all`), then run the same command again when it is stopped"))
    if any(row["token"] == live["labels"][LABEL] and row["id"] in (None, live["id"]) for row in fb_common.load()["boats"]):
        sync(client)   # the ledger gave it up, and it is there again: its own row is opened again
        return _template_row(fb_common.load())
    now = now_epoch()
    with fb_common.change() as state:
        row = _template_row(state)
        if row is None:   # else another call took it over meanwhile
            stopped, ends = live["state"] == "stopped", live["ends"]
            run = _new_run(now, state["settings"]["ttl"])
            if stopped:   # it cost nothing here; the end counts for TEMPLATE_DAYS
                run["from"] = run["until"] = run["deadline"] = min(now, ends or now)
            else:
                run["deadline"] = ends or run["deadline"]
            row = {"name": TEMPLATE_BOAT, "number": None, "id": live["id"], "token": live["labels"][LABEL], "kind": "template", "state": live["state"],
                   "size": live["size"] if live["size"] in PRICES else "default", "task": None, "project": None, "runs": [run],
                   "created": fb_common.stamp(now), "note": "it was on the account already and was taken over", "work": None, "claude": None,
                   "since": now, "call": None, "checked": True, "copied_from": None}
            state["boats"].append(row)
            state.setdefault("kept", {})[row["id"]] = row["name"]
    fb_common.log_event({"event": "template taken over", "boat": row["name"], "id": row["id"], "state": row["state"]})
    return row


def template_make(client=None):
    """A new empty boat with its desktop. Where there is a template boat already, it is switched on instead: that renews Claude's login
    or the tools on it. One on the account that the ledger does not know is taken over first; a second one is never made."""
    client = client or Client()
    old = _template_row(fb_common.load()) or _take_over(client)
    if old is not None and old["state"] == "stopped":
        row = resume_boat(old["name"], client)
    elif old is not None and old["state"] == "running":
        row = old
    else:
        row = _begin("template", None, client, DEFAULT_WAIT)
    try:
        view_boat(row["name"], client)
    except FirstboatError as error:
        raise FirstboatError(error.code, "%s runs, but its desktop was not opened: %s. Try `fb_boat.py view --boat %s`"
                             % (row["name"], error, row["name"]), boat=shown(row))
    return row


def template_adopt(client=None):
    """Take over the template that is on the account already, and check it as template_save does: switch it on, look, stop it. Then boats
    are copied from it (boat fork) without a new login. A template that the ledger knows as good is left as it is."""
    client = client or Client()
    state = fb_common.load()
    row, way = _template_row(state), (state.get("template") or {}).get("way")
    if row and way:
        return {"template": row["name"] if way == "boat" else state["settings"]["template"], "way": way, "known": True, "boat": shown(row),
                "said": "This laptop knows its template already; nothing was changed."}
    row = row or _take_over(client)
    if row is None:
        raise FirstboatError(REFUSED, "there is no old template named %s on this Boat account. If you made one, look whether you are signed in the same way "
                             "as then (another way of signing in can be another account). Else make one: `fb_boat.py template-make`" % TEMPLATE_BOAT)
    if row["state"] != "stopped":
        raise FirstboatError(REFUSED, "%s is not stopped, it %s: somebody may be logging Claude in on it, so it is left alone. Finish it with "
                             "`fb_boat.py template-make` (it opens its desktop) and `fb_boat.py template-save`, or let it stop, run `fb_boat.py sync` and "
                             "then the same command again" % (row["name"], "runs now" if row["state"] == "running" else "is " + row["state"]), boat=shown(row))
    try:
        row = resume_boat(row["name"], client)
        seen = probe(client, row)
    except FirstboatError:
        with contextlib.suppress(FirstboatError):   # it must not run on for nothing; the first error is the one to tell
            now = _row(fb_common.load(), row["token"])
            if now["state"] == "running":
                _stop_now(client, now, clean=False)
        raise
    stopped = _stop_now(client, row, clean=False)
    again = "Run `fb_boat.py template-make` (it switches it on and opens its desktop), %s, then `fb_boat.py template-save`"
    if seen["github"]:
        raise FirstboatError(REFUSED, "the old template %s holds a GitHub login, so no boat is copied from it. %s" % (
            row["name"], again % "remove the GitHub login there (`gh auth logout`)"), boat=shown(stopped))
    if not seen["claude_login"]:
        raise FirstboatError(REFUSED, "Claude is not logged in on the old template %s, so no boat is copied from it yet. %s" % (
            row["name"], again % "log in there (`claude`, then `/login`)"), boat=shown(stopped))
    said = "The old template is taken over and boats are copied from it. Its Claude login is there; the first boat shows whether it still works."
    if state["settings"]["from"] == "snapshot":
        said += " The setting from is snapshot, so boats still come from the saved snapshot: `fb_boat.py set from auto` ends that."
    return {"template": row["name"], "way": "boat", "kept": True, "known": False, "said": said, "boat": shown(_boat_is_template(stopped))}


def _boat_is_template(row):
    """From now on boats are copied from this template boat, and nothing deletes it by itself."""
    _keep(row["id"], row["name"])
    with fb_common.change() as state:
        state["template"] = {"way": "boat", "saved": fb_common.stamp()}
    fb_common.log_event({"event": "template saved", "template": row["name"], "way": "boat"})
    return row


def _keep(ident, name):
    with fb_common.change() as state:
        state.setdefault("kept", {})[ident] = name


def template_save(client=None):
    """Check the login, then make the template: a saved snapshot ($100 plan; the boat is deleted, or stopped when it is kept), or,
    where no snapshot can be saved or the setting from says boat, keep the stopped template boat itself."""
    state = fb_common.load()
    row, name, way = find_boat(state, TEMPLATE_BOAT), state["settings"]["template"], state["settings"]["from"]
    client = client or Client()
    if _owned(client, row)["state"] != "running":
        raise FirstboatError(REFUSED, "%s does not run; resume it first" % TEMPLATE_BOAT)
    seen = probe(client, row)
    if seen["github"]:
        raise FirstboatError(REFUSED, "the template's boat holds a GitHub login; remove it there, then save again")
    if not seen["claude_login"]:
        raise FirstboatError(REFUSED, "Claude is not logged in on the template's boat yet; log in there (view --boat %s), then save again" % TEMPLATE_BOAT)
    said = None
    if way != "boat":
        try:
            client.snapshot(row["id"], name)
        except Declined as error:
            if way == "snapshot":
                raise FirstboatError(error.code, "the snapshot %s cannot be saved: %s (saving needs the $100 plan). The template's boat was kept; "
                                     "`fb_boat.py set from boat` copies new boats from it instead" % (name, error))
            said = "No snapshot can be saved (%s; saving one needs the $100 plan). The template boat is kept and boats are copied from it." % short(str(error), 150)
        except BoatError as error:
            raise FirstboatError(error.code, "the snapshot %s is not confirmed, so the template's boat was kept: %s. Run template-save again" % (name, error))
        else:
            fb_common.log_event({"event": "template saved", "template": name})
            with fb_common.change() as state:
                state["template"] = {"way": "snapshot", "saved": fb_common.stamp()}
            if row["id"] in fb_common.load().get("kept", {}):
                return {"template": name, "way": "snapshot", "boat": shown(_stop_now(client, row, clean=False)), "kept": True}
            return {"template": name, "way": "snapshot", "boat": shown(_delete_now(client, row, "saved as the template %s" % name))}
    _boat_is_template(row)
    return {"template": row["name"], "way": "boat", "kept": True, "said": said or "The template boat is kept and boats are copied from it.",
            "boat": shown(_stop_now(client, row, clean=False))}


# ---------------------------------------------------------------- command line

def build_parser():
    parser = argparse.ArgumentParser(prog="fb_boat.py", description="Start, stop, renew and delete the boats of firstboat.")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, *flags, optional=()):
        sub = commands.add_parser(name)
        for flag in flags:
            sub.add_argument(flag, required=True)
        for flag in optional:
            sub.add_argument(flag)
        return sub

    add("order", "--max", optional=("--limit", "--hours"))
    sub = add("set")
    sub.add_argument("key")
    sub.add_argument("value")
    for name in ("settings", "projects", "sync", "spend", "cost", "template-make", "template-save", "template-adopt", "ready"):
        add(name)
    add("allow", "--repo", "--words", optional=("--name",))
    add("disallow", "--name")
    add("pull-requests", "--name", "--to", "--words")
    add("start", "--task").add_argument("--wait", type=int, default=DEFAULT_WAIT)
    add("resume", "--boat").add_argument("--wait", type=int, default=DEFAULT_WAIT)
    add("list").add_argument("--all", action="store_true")
    for name in ("stop", "extend", "view"):
        add(name, "--boat")
    add("delete", "--boat", optional=("--discard",))
    add("clean").add_argument("--look", action="store_true", help="only show, delete nothing")
    add("keep", "--boat").add_argument("--off", action="store_true")
    return parser


READ_ONLY = ("settings", "projects", "list", "spend", "cost", "ready", "view")   # the commands that still work while the night boat is on duty


def run(args):
    """The record of one command."""
    command = args.command
    fc_lease_lib.guard_command("fb_boat.py", command, fb_common.home(), fc_lease_lib.task_of_boat(getattr(args, "boat", None)))
    if command not in READ_ONLY:
        fb_common.refuse_at_night("fb_boat.py " + command)
        if command != "order":   # an order takes the session lock itself
            fb_common.refuse_second_session("fb_boat.py " + command)
    if command == "order":
        fb_common.take_session_lock("fb_boat.py order")
        values = {"max": args.max, "limit": str(fb_common.DEFAULT_SETTINGS["limit"]) if args.limit is None else args.limit}
        values["ttl"] = str(fb_common.DEFAULT_SETTINGS["ttl"]) if args.hours is None else hours_to_ttl(args.hours)
        before = fb_common.load()
        was = {key: before["settings"][key] for key in ("max", "limit", "ttl")}
        running_before = sum(boat["state"] in COUNTED for boat in before["boats"])
        save_settings(values)
        with fb_common.change() as state:
            state["order"] = {"started": now_epoch()}   # what /firstboat cost counts as this order; an older state has none
        program, why = program_found()
        cleaned = housekeep(always=True) if program else None   # no boat program (a laptop-only order): nothing to clean, no error
        state = fb_common.load()
        running = sum(boat["state"] in COUNTED for boat in state["boats"])
        record = {"max": state["settings"]["max"], "limit": state["settings"]["limit"],
                  "hours": round(state["settings"]["ttl"] / 3600, 2), "running": running, "cleaned": cleaned}
        left_on_a_branch = tangles(state)
        if left_on_a_branch:
            record["tangles"] = left_on_a_branch
        import fb_money
        away = fb_money.away_line(state)
        if away:   # the caps of the away record hold beside --max and --limit until it is archived
            record["away"] = away + ". An order comes from the owner, so they are back: run `fb_afk_contract.py archive`, or its caps still hold."
        if not program:
            record["boat"] = None
            record["why"] = why
        if running_before and any(state["settings"][key] != was[key] for key in was):
            # another session's boats run under the old values: say so, so that a night's work does not stop early unseen
            record["previous"] = {"max": was["max"], "limit": was["limit"], "hours": round(was["ttl"] / 3600, 2)}
            record["warning"] = ("%d boat(s) were running under max %s, limit %s, %s hours; these values now apply to them too. "
                                 "Tell the user if another session's order was meant to keep them."
                                 % (running_before, was["max"], was["limit"], record["previous"]["hours"]))
        return record
    if command == "ready":
        return ready()
    if command == "set":
        return {"settings": save_settings({args.key: args.value})["settings"]}
    if command == "settings":
        return {"settings": fb_common.load()["settings"]}
    if command == "projects":
        return {"projects": fb_common.load()["projects"]}
    if command == "allow":
        return allow(args.repo, args.words, args.name)
    if command == "pull-requests":
        import fb_pull
        return fb_pull.switch(args.name, args.to, args.words)
    if command == "disallow":
        with fb_common.change() as state:
            if state["projects"].pop(args.name, None) is None:
                raise FirstboatError(BAD_INPUT, "no allowed project named %s" % args.name)
        return {"disallowed": args.name}
    if command == "start":
        row = start_boat(args.task, wait=args.wait)
        return {"boat": shown(row), "copied_from": row.get("copied_from"), "size": row["size"], "said": row.get("said", [])}
    if command == "resume":
        return {"boat": shown(resume_boat(args.boat, wait=args.wait))}
    if command == "list":
        state = fb_common.load()
        return {"max": state["settings"]["max"], "running": sum(boat["state"] in COUNTED for boat in state["boats"]),
                "boats": [shown(boat) for boat in state["boats"] if args.all or boat["state"] not in OVER]}
    if command == "sync":
        rows = sync()
        return {"changed": [shown(row) for row in rows], "lost_work": [row["lost_work"] for row in rows if row.get("lost_work")],
                "not_in_the_ledger": strangers()}
    if command == "clean":
        return clean(look=args.look)
    if command == "keep":
        return {"kept": keep_boat(args.boat, args.off)}
    if command == "spend":
        return spend(fb_common.load())
    if command == "view":
        return view_boat(args.boat)
    if command == "template-make":
        return {"boat": shown(template_make()), "next": "log Claude in on the desktop that opened (an old template may have the login already), then run template-save"}
    if command == "template-save":
        return template_save()
    if command == "template-adopt":
        return template_adopt()
    if command == "delete":
        return {"boat": shown(delete_boat(args.boat, args.discard))}
    return {"boat": shown({"stop": stop_boat, "extend": extend_boat}[command](args.boat))}


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "cost":
        import fb_money
        state = fb_common.load()
        print("\n".join(fb_money.page(state, boat=fb_money.boat_numbers(state))), flush=True)
        return 0
    fb_common.emit(dict({"ok": True}, **run(args)))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
