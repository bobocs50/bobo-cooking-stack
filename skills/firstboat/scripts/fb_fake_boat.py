#!/usr/bin/env python3
"""fb_fake_boat.py - a stand-in for the `boat` program, for the tests. It starts nothing real and costs nothing.

Usage: the setting "boat" (or BOAT_BIN) names this file; FAKE_BOAT_DIR names its folder:

  boats.json     every fake boat: id, name, state, labels, size, from, deadline
  calls.jsonl    one line per call: the argv, in order
  faults.json    a list of faults, used up in order: {"on": "<command>", "kind": "<kind>", "times": 1}
  clock          seconds added to the real clock (for the automatic stop)
  snapshots.json saved names -> the folder copied into a new boat
  keys.json      the limited API keys made by `keys create` (a sha256 of each key, never the key)
  usage.json     {id: weighted seconds} that `usage <id>` answers (also for a deleted boat; 0 when not named) and
                 `billing status` sums up as limits.last24hUsageSeconds, with "others": the seconds of boats that are not firstboat's
  plan           a file holding 20: the $20 plan, which refuses `snapshot` (403 plan_required) and the sizes large and xlarge
                 (403 machine_class_plan_required); without it the $100 plan
  signed-out     nobody is signed in: every command but `status` fails. It holds 401 (the API's documented no: status 401, code
                 unauthorized) or anything else (an error of the program itself, without status and code). How the real program
                 words it was never seen here; `status --json` says account.signedIn, as documented
  boxes/<id>/    the boat's disk: /home/user on the boat is boxes/<id>/home

Faults: 429 (rate_limited, nothing created), limit (429 limit_reached), lost (the command is done, its answer
is lost: a connection error), cut (a connection error, nothing done), garbage (done, unreadable output),
hang (done, then sleeps 60 s), plan (403), error (500, nothing done).

`exec` runs the command with bash here, with HOME and /home/user pointing into the box, TMUX_TMPDIR inside it,
and ~/bin (a fake `claude` can sit there) first on PATH. Its desktop: a display only when a test puts a file X0 into ~/.fake-x11. On Windows that is the bash that came with Git. `stop` kills the box's tmux server, as a real stop does.
Keys: with BOAT_API_KEY set the command is checked (401 key_invalid / key_revoked / key_expired; 403 key_scope for a command
or right the key lacks; 404 sandbox_not_found for a boat it does not name). Without it the login is the laptop's own: all rights.
Shapes follow docs.boat.dev and what was measured on 2026-12-15: JSON Lines for `new`, a last line with
stdout/stderr/exitCode for `exec`, {"event":"error",...} and exit 1 for a failure.
"""

import contextlib
import hashlib
import json
import os
import secrets
import re
import shutil
import subprocess
import sys
import tempfile
import time

from fb_common import retry_permission

ROOT = os.environ.get("FAKE_BOAT_DIR", "")


def path(*parts):
    return os.path.join(ROOT, *parts)


def read(name, default):
    try:
        with retry_permission(lambda: open(path(name), encoding="utf-8")) as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def write(name, value):
    tmp = path("%s.%d" % (name, os.getpid()))
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=1)
    retry_permission(lambda: os.replace(tmp, path(name)))


@contextlib.contextmanager
def lock():
    name = path("lock")
    while True:
        try:
            os.close(os.open(name, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):
            time.sleep(0.01)
    try:
        yield
    finally:
        retry_permission(lambda: os.remove(name))


def now():
    try:
        with open(path("clock"), encoding="utf-8") as handle:
            return time.time() + float(handle.read().strip() or 0)
    except FileNotFoundError:
        return time.time()


def say(record):
    print(json.dumps(record), flush=True)


def fail(status, code, message, **extra):
    say(dict({"event": "error", "error": message, "code": code, "status": status}, **extra))
    sys.exit(1)


def lost():
    say({"event": "error", "error": "error sending request: connection reset by peer"})
    sys.exit(1)


def take_fault(command):
    with lock():
        faults = read("faults.json", [])
        for fault in faults:
            if fault["on"] == command and fault.get("times", 1) > 0:
                fault["times"] = fault.get("times", 1) - 1
                write("faults.json", faults)
                return fault
    return {}


def bash():
    """The bash that stands in for the boat's shell, or None. On Windows `bash` alone can be WSL, another system."""
    if os.name != "nt":
        return shutil.which("bash")
    import fb_land
    try:
        return fb_land.git_bash(os.environ.get("PATH", "").split(os.pathsep))
    except fb_land.FirstboatError:
        return None


NO_TMUX = ("the fake Claude needs tmux and Python's termios, which Windows does not have" if os.name == "nt"
           else "" if shutil.which("tmux") else "tmux is not installed")   # why the tests with a screen cannot run here, or empty


def link_folder(source, target):
    """For the tests: a link to a folder. On Windows a junction, because a symlink needs a right there."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(source, target)
    else:
        os.symlink(source, target)


def shell(box, text):
    """The argv that runs text on the box. On Windows through a file: there an argument is changed on its way into bash."""
    text = text.replace("/home/user", box_home(box).replace("\\", "/"))
    if os.name != "nt":
        return ["bash", "-c", text]
    script = path("exec-%d.sh" % os.getpid())
    with open(script, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return [bash(), script.replace("\\", "/")]


def kill_programs(box):
    if shutil.which("tmux"):
        for server in (["tmux"], ["tmux", "-L", "desk"]):
            subprocess.run(server + ["kill-server"], env=box_env(box), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if shutil.which("pkill"):    # the desktop's loop, as a real stop ends every program
        subprocess.run(["pkill", "-f", os.path.join(box_home(box), "firstboat", "desktop.sh")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# A fake desktop for a boat's home: the display X0, a terminal program `ghostty` whose window is the tmux session "term" on the
# server -L desk (120 x 40, or with --font-size=F a grid of FAKE_DESK_CAP / F, by default 2380/F x 520/F as ghostty on a 1920x1080
# desktop, measured 2026-12-17; closing the window = killing that session; a key typed there = send-keys to it), and `wmctrl`, which lists
# that window while it is open. Each call of either is one line in ~/desktop.log.
FAKE_TERMINAL = r"""#!/bin/bash
printf 'ghostty %s\n' "$*" >> "$HOME/desktop.log"
title=; cols=120; rows=40
read capw caph <<< "${FAKE_DESK_CAP:-2380 520}"
while [ $# -gt 0 ]; do case $1 in
  --title=*) title=${1#--title=};;
  --font-size=*) f=${1#--font-size=}; cols=$((capw / f)); rows=$((caph / f));;
  -e|--) shift; break;; esac; shift; done
printf '%s' "$title" > "$HOME/.fake-x11/title"
tmux -L desk new-session -d -s term -x $cols -y $rows "$(printf '%q ' env -u TMUX "$@")" || exit 1
while tmux -L desk has-session -t =term 2>/dev/null; do sleep 0.2; done
"""
FAKE_WMCTRL = r"""#!/bin/bash
printf 'wmctrl %s\n' "$*" >> "$HOME/desktop.log"
if [ "$1" = -l ] && tmux -L desk has-session -t =term 2>/dev/null; then printf '0x01800004  0 N/A %s\n' "$(cat "$HOME/.fake-x11/title")"; fi
exit 0
"""


def install_desktop(home):
    os.makedirs(os.path.join(home, ".fake-x11"), exist_ok=True)
    with open(os.path.join(home, ".fake-x11", "X0"), "w"):
        pass
    for name, text in (("ghostty", FAKE_TERMINAL), ("gnome-terminal", FAKE_TERMINAL.replace("ghostty %s", "gnome-terminal %s")),
                       ("wmctrl", FAKE_WMCTRL)):
        target = os.path.join(home, "bin", name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.chmod(target, 0o755)


def settle(boats):
    """The automatic stop: a boat past its deadline is stopped."""
    for box in boats.values():
        if box["state"] == "ready" and box["deadline"] <= now():
            kill_programs(box)
            box["state"] = "stopped"


def get_box(boats, ident):
    if ident not in boats:
        fail(404, "sandbox_not_found", "no such sandbox")
    return boats[ident]


def box_home(box):
    return path("boxes", box["id"], "home")


def socket_dir(box):
    return os.path.join(tempfile.gettempdir(), "fb-%s-%s" % (hashlib.sha1(ROOT.encode("utf-8")).hexdigest()[:8], box["id"]))


def box_env(box):
    home = box_home(box)
    env = {key: value for key, value in os.environ.items()
           if key not in ("TMUX", "TMUX_PANE", "GH_TOKEN", "GITHUB_TOKEN", "CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY",
                          "CLAUDE_CODE_OAUTH_TOKEN", "FIRSTBOAT_HOME") and not key.startswith("GIT_")}
    # a unix socket path may hold about 100 characters, so tmux's folder sits in the short system temp folder
    sockets = socket_dir(box)
    os.makedirs(sockets, mode=0o700, exist_ok=True)
    if os.name == "nt":
        env.update(USERPROFILE=home, GIT_CONFIG_NOSYSTEM="1")   # a boat is a Linux machine: no line ends changed by Git for Windows
    env.update(HOME=home, TMUX_TMPDIR=sockets, PATH=os.path.join(home, "bin") + os.pathsep + env.get("PATH", ""))
    # the boat's desktop: an X display only when a test puts X<n> into ~/.fake-x11 (never the real one of the machine the tests run on)
    env.pop("DISPLAY", None)
    env["FIRSTBOAT_X11_DIR"] = os.path.join(home, ".fake-x11")
    return env


def remote(box, name):
    if not name.startswith("/home/user/"):
        fail(400, "bad_path", "not an absolute path under /home/user: %s" % name)
    return os.path.join(box_home(box), *name[len("/home/user/"):].split("/"))


def options(argv, with_value):
    """(positional, {flag: value or True or list}) of argv; everything after -- is positional."""
    rest, found, index = [], {}, 0
    while index < len(argv):
        word = argv[index]
        if word == "--":
            rest += argv[index + 1:]
            break
        if word in with_value:
            found.setdefault(word, []).append(argv[index + 1])
            index += 1
        elif word.startswith("--"):
            found[word] = True
        else:
            rest.append(word)
        index += 1
    return rest, found


def shown(box):
    return {"id": box["id"], "name": box["name"], "state": box["state"], "labels": box["labels"], "type": box["size"],
            "archiveAfter": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(box["deadline"]))}


def create(opts):
    with lock():
        boats = read("boats.json", {})
        ident = "bx_%08d" % (len(boats) + 1)
        source = opts.get("--from", [None])[0]
        snapshots = read("snapshots.json", {})
        if source is not None and source not in snapshots:
            fail(404, "snapshot_not_found", "no saved snapshot named %s" % source)
        box = {"id": ident, "name": opts.get("--name", ["Box"])[0], "state": "ready", "size": opts.get("--type", ["default"])[0],
               "from": source, "no_env": "--no-env" in opts, "labels": dict(item.split("=", 1) for item in opts.get("--label", [])),
               "deadline": now() + int(opts.get("--ttl", ["3600"])[0])}
        if source is not None and snapshots[source]:
            shutil.copytree(snapshots[source], box_home(box), symlinks=True)
        else:
            os.makedirs(os.path.join(box_home(box), "bin"), exist_ok=True)
        boats[ident] = box
        write("boats.json", boats)
    return box


def plan():
    try:
        with open(path("plan"), encoding="utf-8") as handle:
            return int(handle.read().strip() or 100)
    except FileNotFoundError:
        return 100


def check_size(opts):
    if plan() < 100 and opts.get("--type", ["default"])[0] in ("large", "xlarge"):
        fail(403, "machine_class_plan_required", "this size needs the $100 plan or higher", requiredPlanDollars=100)


def fork(boats, opts, rest):
    """boat fork ID: a copy of the stopped boat's disk. No --name; the name is made up. Only the labels given."""
    source = get_box(boats, rest[0] if rest else "")
    if source["state"] != "stopped":
        fail(409, "sandbox_not_stopped", "the sandbox runs; a fork then gets its last background snapshot")
    check_size(opts)
    with lock():
        boats = read("boats.json", {})
        box = {"id": "bx_%08d" % (len(boats) + 1), "name": source["name"] + "-fork", "state": "ready",
               "size": opts.get("--type", [source["size"]])[0], "from": None, "no_env": source.get("no_env", False),
               "forked_from": source["id"], "labels": dict(item.split("=", 1) for item in opts.get("--label", [])),
               "deadline": now() + int(opts.get("--ttl", ["3600"])[0])}
        shutil.copytree(box_home(source), box_home(box), symlinks=True)
        boats[box["id"]] = box
        write("boats.json", boats)
    return box


ACTIONS = ("sandbox.read", "exec", "file.read", "file.write", "sandbox.stop")
NEEDS = {"list": "sandbox.read", "info": "sandbox.read", "exec": "exec", "files get": "file.read", "files put": "file.write",
         "stop": "sandbox.stop"}
TTL = re.compile(r"([0-9]{1,6})([mhd])")


def digest(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def iso(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(seconds))


def check_key(command, rest):
    """The limited key of BOAT_API_KEY (or None for the laptop's own login): refuses what it may not do."""
    text = os.environ.get("BOAT_API_KEY")
    if not text:
        return None
    mine = next((row for row in read("keys.json", []) if row["hash"] == digest(text)), None)
    if mine is None:
        fail(401, "api_key_invalid", "the API key is not known")
    if mine.get("revoked"):
        fail(401, "api_key_revoked", "the API key was revoked")
    if mine["expires"] <= now():
        fail(403, "api_key_expired", "the API key has expired")
    need = NEEDS.get(command)
    if need is None or need not in mine["actions"]:
        fail(403, "api_key_action_forbidden", "this API key may not do: %s" % command)
    if mine["boats"] and command != "list" and (rest[0] if rest else "") not in mine["boats"]:
        fail(403, "api_key_sandbox_forbidden", "this API key does not reach that sandbox")
    return mine


def api_key(rest, opts):
    """boat api-key create NAME --sandbox ID (once per boat) --actions a,b --ttl 1h | revoke ID | list: the laptop's own login only.
    Without --sandbox the key reaches every boat. The secret is shown once, in the field secret. A file `noid` in the folder
    leaves the id out of the answer of create (`all`: out of the list too)."""
    what = rest[0] if rest else ""
    with lock():
        rows = read("keys.json", [])
        if what == "list":
            say({"apiKeys": [{k: v for k, v in dict(row, expiresAt=iso(row["expires"])).items() if k not in ("hash", "expires")
                              and not (k == "id" and os.path.exists(path("noid")) and open(path("noid")).read().strip() == "all")} for row in rows]})
        elif what == "revoke":
            row = next((row for row in rows if row["id"] == (rest[1] if len(rest) > 1 else "")), None)
            if row is None:
                fail(404, "api_key_not_found", "no such key")
            row["revoked"] = True
            write("keys.json", rows)
            say({"ok": True})
        elif what == "create":
            name = rest[1] if len(rest) > 1 else ""
            if not name or "--yes" in opts:
                fail(400, "bad_request", "create takes a NAME")
            if "--actions" in opts and "--preset" in opts:
                fail(400, "bad_request", "--actions and --preset exclude each other")
            wanted = [one for one in opts.get("--actions", [""])[0].split(",") if one]
            if not wanted:
                fail(400, "bad_request", "--actions is necessary here")
            for one in wanted:
                if one not in ACTIONS:
                    fail(400, "unknown_action", "unknown action: %s" % one)
            given, boats = opts.get("--sandbox", []), read("boats.json", {})
            for ident in given:
                if ident not in boats or boats[ident]["state"] == "deleted":
                    fail(404, "sandbox_not_found", "no such sandbox: %s" % ident)
            found = TTL.fullmatch(opts.get("--ttl", ["1h"])[0])
            if not found:
                fail(400, "bad_ttl", "--ttl is a number and m, h or d")
            secret = "boat_" + "".join(secrets.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") for _ in range(32))
            ident = "key_%07d" % (len(rows) + 1)
            expires = now() + int(found.group(1)) * {"m": 60, "h": 3600, "d": 86400}[found.group(2)]
            rows.append({"id": ident, "name": name, "hash": digest(secret), "boats": given, "actions": wanted, "expires": expires, "revoked": False})
            write("keys.json", rows)
            answer = {"name": name, "secret": secret, "actions": wanted, "expiresAt": iso(expires)}
            if not os.path.exists(path("noid")):
                answer["id"] = ident
            say(answer)
        else:
            fail(400, "unknown_command", "the fake boat does not know: api-key %s" % what)
    sys.exit(0)


def main(argv):
    value_flags = ("--since", "--type", "--ttl", "--name", "--from", "--label", "--timeout", "--filter", "--hours", "--cwd", "--org", "-e", "--env",
                   "--sandbox", "--actions", "--preset")
    with lock():
        with open(path("calls.jsonl"), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(argv) + "\n")
    command = next((word for word in argv if not word.startswith("-")), "")
    rest, opts = options(argv, value_flags)
    rest = rest[1:]
    if command == "files":
        command, rest = "files " + rest[0], rest[1:]
    signed_out = os.path.exists(path("signed-out"))
    if command == "status":
        say({"account": {"signedIn": not signed_out}})
        sys.exit(0)
    if signed_out:
        with open(path("signed-out"), encoding="utf-8") as handle:
            if handle.read().strip() == "401":
                fail(401, "unauthorized", "Send a valid bearer token.")
        say({"event": "error", "error": "no session on this computer"})
        sys.exit(1)
    key = check_key(command, rest)
    if command == "api-key":
        if os.environ.get("BOAT_API_KEY"):
            fail(403, "api_key_action_forbidden", "this API key may not do: api-key")
        api_key(rest, opts)
    fault = take_fault(command).get("kind")
    if fault == "429":
        fail(429, "rate_limited", "start limit is full", window="minute", retryAfterSeconds=1)
    if fault == "limit":
        fail(429, "limit_reached", "the plan's limit of sandboxes at once is full")
    if fault == "plan":
        fail(403, "machine_class_plan_required", "needs a bigger plan", requiredPlanDollars=100)
    if fault == "error":
        fail(500, "internal", "server error")
    if fault == "cut":
        lost()

    with lock():
        boats = read("boats.json", {})
        settle(boats)
        write("boats.json", boats)

    def done(record, code=0):
        if fault == "lost":
            lost()
        if fault == "hang":
            time.sleep(60)
        if fault == "garbage":
            print("<html>502 Bad Gateway</html>")
            sys.exit(1)
        if record is not None:
            say(record)
        sys.exit(code)

    if command == "fork":
        box = fork(boats, opts, rest)
        if not fault:
            say({"event": "created", "id": box["id"], "state": "provisioning"})
        done({"event": "ready", "id": box["id"], "name": box["name"], "state": "ready", "ip": "203.0.113.7"})
    if command == "new":
        check_size(opts)
        box = create(opts)
        if not fault:
            say({"event": "created", "id": box["id"], "state": "provisioning"})
        done({"event": "ready", "id": box["id"], "name": box["name"], "state": "ready", "ip": "203.0.113.7"})
    if command == "list":
        want = dict(item.split("=", 1) for item in opts.get("--label", []))
        rows = [shown(box) for box in boats.values()
                if box["state"] != "deleted" and all(box["labels"].get(key) == value for key, value in want.items())
                and (want or "--all" in opts or box["state"] == "ready")
                and (key is None or not key["boats"] or box["id"] in key["boats"])]
        done({"sandboxes": rows})
    if command == "billing" and rest[:1] == ["status"]:
        counted = read("usage.json", {})
        done({"account": {"email": "owner@mail.example.invalid", "id": "acct_fake"}, "plan": {"dollars": 20},
              "limits": {"last24hUsageSeconds": sum(counted.values()), "creditBalanceHours": 512.5, "maxSandboxes": 5}})
    if command in ("limits", "billing"):
        done({"plan": {"dollars": 100}, "wallet": {"balanceDollars": 0}})
    if command == "usage":
        ident = rest[0] if rest else ""
        if ident not in boats and "deleted-" + ident not in boats:
            fail(404, "sandbox_not_found", "no such sandbox")
        box = boats.get(ident) or boats["deleted-" + ident]
        seconds = read("usage.json", {}).get(ident, 0)
        done({"billingMultiplier": {"small": 0.5, "large": 2}.get(box["size"], 1), "dollars": round(seconds / 100000.0, 6), "running": box["state"] == "ready",
              "sandboxId": ident, "sandboxType": box["size"], "seconds": seconds, "secondsPerDollar": 100000,
              "since": opts.get("--since", [None])[0], "until": iso(now())})

    box = get_box(boats, rest[0] if rest else "")

    def update(**changes):
        with lock():
            fresh = read("boats.json", {})
            fresh[box["id"]].update(changes)
            write("boats.json", fresh)

    if command in ("exec", "files put", "files get", "desktop", "extend", "snapshot") and box["state"] != "ready":
        fail(409, "sandbox_not_ready", "the sandbox is %s" % box["state"])
    if command == "info":
        done({"sandbox": shown(box)})
    if command == "exec":
        text = rest[1] if len(rest) == 2 else " ".join(rest[1:])
        limit = int(opts.get("--timeout", ["30"])[0])
        try:
            ran = subprocess.run(shell(box, text), cwd=box_home(box), env=box_env(box),
                                 stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
            out, err, code = ran.stdout, ran.stderr, ran.returncode
        except subprocess.TimeoutExpired as late:
            out, err, code = late.stdout or b"", late.stderr or b"", 124
        done({"stdout": out.decode("utf-8", "replace"), "stderr": err.decode("utf-8", "replace"), "exitCode": code}, code)
    if command == "files put":
        target = remote(box, rest[2])
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(rest[1], target)
        done({"ok": True, "path": rest[2]})
    if command == "files get":
        source = remote(box, rest[1])
        if not os.path.isfile(source):
            fail(404, "file_not_found", "no such file")
        shutil.copyfile(source, rest[2])
        done({"ok": True, "path": rest[2]})
    if command == "desktop":
        done({"viewerUrl": "https://desktop.example.invalid/view#token=FAKE-DESKTOP-SECRET-123456"})
    if command == "extend":
        update(deadline=now() + int(opts["--ttl"][0]))
        done({"ok": True})
    if command == "stop":
        if box["state"] == "ready":
            kill_programs(box)
            update(state="stopped")
        done({"id": box["id"], "state": "stopping", "operation": {"id": "stop_1"}})
    if command == "resume":
        if box["state"] == "ready":
            fail(409, "sandbox_running", "the sandbox runs already")
        update(state="ready", deadline=now() + int(opts.get("--ttl", ["3600"])[0]))
        done({"event": "ready", "id": box["id"], "state": "ready"})
    if command == "delete":
        if "--yes" not in opts:
            fail(400, "confirmation_required", "--yes is necessary")
        kill_programs(box)
        with lock():
            fresh = read("boats.json", {})
            fresh.pop(box["id"], None)
            # the id stays used, so that a later boat never gets the same one
            fresh["deleted-" + box["id"]] = dict(box, state="deleted", labels={}, name="(deleted)")
            write("boats.json", fresh)
        shutil.rmtree(path("boxes", box["id"]), ignore_errors=True)
        shutil.rmtree(socket_dir(box), ignore_errors=True)
        done({"operation": {"id": "bdop_1"}, "status": "completed"})
    if command == "snapshot":
        if plan() < 100:
            fail(403, "plan_required", "saving a snapshot needs the $100 plan or higher", requiredPlanDollars=100)
        target = path("snapshots", rest[1])
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(box_home(box), target, symlinks=True)
        with lock():
            saved = read("snapshots.json", {})
            saved[rest[1]] = target
            write("snapshots.json", saved)
        done({"name": rest[1], "status": "ready"})
    fail(400, "unknown_command", "the fake boat does not know: %s" % command)


if __name__ == "__main__":
    main(sys.argv[1:])
