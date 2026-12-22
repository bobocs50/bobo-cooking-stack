"""Drill: the command guard_paid_run.py lets through without the marker, the paid script with
--estimate, makes no network call, starts no program and reads no credential. The script is started
as a program in a child process, once per spelling of FREE_ESTIMATE and with --estimate first and
last. Before any line of it runs, the child records every read of a credential or of the paid marker
from the environment, every opening of an .env file, and every socket, request and process event
Python reports; a network event is also stopped. A control in the same child then reaches for all of
them, so a recorder that sees nothing fails here. Not seen: a connection opened by a C library
without Python's socket module. Free and offline.

Adapt per repo: ESTIMATE_ARGS, invented values for a run of the estimate, with every option of
ESTIMATE_OPTIONS_WITH_VALUE once. While FREE_ESTIMATE is empty no script of the repo is run, and the
drill checks itself on two invented scripts: one whose estimate is free and one whose is not.

    python tests/drill_estimate_is_free.py
"""

import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MARKER = "PROJECT_PAID_OK"
ESTIMATE_ARGS = ()
CONTROL = "INVENTED_CONTROL_KEY"
NETWORK_EVENTS = ("socket.", "urllib.", "http.client.")
PROCESS_EVENTS = ("subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.startfile")
INVENTED = """
import argparse, os, urllib.request
parser = argparse.ArgumentParser()
parser.add_argument("--job")
parser.add_argument("--estimate", action="store_true")
args = parser.parse_args()
def ask():
    return urllib.request.urlopen("http://127.0.0.1:9/" + os.environ.get("INVENTED_CONTROL_KEY", ""))
if args.estimate:
    print("about 3 calls for " + args.job)
    CALL
else:
    ask()
"""


class RecordingEnvironment(type(os.environ)):
    """os.environ that writes down each watched name it is asked for."""

    seen: list
    watched: list

    def __getitem__(self, key):
        if key in self.watched:
            self.seen.append("environ " + key)
        return super().__getitem__(key)


def install_recorder(watched):
    events = []

    def hook(event, args):
        if event.startswith(NETWORK_EVENTS):
            events.append(event)
            raise RuntimeError("stopped by the drill: " + event)
        if event.startswith(PROCESS_EVENTS):
            events.append(event)
        if event == "open" and os.path.basename(str(args[0])) == ".env":
            events.append("open .env")

    os.environ.__class__ = RecordingEnvironment
    RecordingEnvironment.seen = events
    RecordingEnvironment.watched = watched
    sys.addaudithook(hook)
    return events


def start(spelling, argv):
    """Runs one spelling of FREE_ESTIMATE ("src/x.py" or "-m src.x") as python would start it."""
    module = spelling.removeprefix("-m ").strip()
    try:
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            if spelling.startswith("-m "):
                sys.argv = [module, *argv]
                sys.path.insert(0, os.getcwd())
                runpy.run_module(module, run_name="__main__", alter_sys=True)
            else:
                sys.argv = [spelling, *argv]
                sys.path.insert(0, os.path.dirname(os.path.abspath(spelling)))
                runpy.run_path(spelling, run_name="__main__")
    except SystemExit as stop:
        return stop.code, printed.getvalue()
    except RuntimeError as stopped:
        return str(stopped), printed.getvalue()
    return None, printed.getvalue()


def attempt(action):
    try:
        action()
    except (OSError, RuntimeError):
        return


def probe(spelling, watched, argv):
    """Runs in the child: the estimate first, then the control that reaches for everything."""
    events = install_recorder(watched)
    code, printed = start(spelling, argv)
    during = list(events)
    del events[:]
    import socket
    import urllib.request

    for name in watched:
        os.environ.get(name)
    attempt(lambda: open(".env", encoding="utf-8"))
    attempt(lambda: urllib.request.urlopen("http://127.0.0.1:9/", timeout=1))
    attempt(lambda: socket.create_connection(("127.0.0.1", 9), timeout=1))
    subprocess.run([sys.executable, "-c", ""], check=True)
    print(json.dumps({"code": code, "printed": printed, "during": during, "control": events}))


def child(folder, spelling, watched, argv):
    env = dict(os.environ)
    for name in watched:
        env.pop(name, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "probe", spelling, json.dumps(watched), *argv],
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    if done.returncode != 0:
        print(done.stderr)
        return {"code": "the probe failed", "printed": "", "during": ["?"], "control": []}
    return json.loads(done.stdout.splitlines()[-1])


def drill_repo(watched):
    print("1. the estimate the guard lets through reaches nothing that costs money")
    if not guard_paid_run.FREE_ESTIMATE:
        return expect("FREE_ESTIMATE is empty: the guard lets no estimate through", True)
    given = [word for word in ESTIMATE_ARGS if word.startswith("--")]
    ok = expect(
        "ESTIMATE_ARGS runs every option the guard lets stand beside --estimate",
        sorted(given) == sorted(guard_paid_run.ESTIMATE_OPTIONS_WITH_VALUE),
    )
    argv = list(ESTIMATE_ARGS)
    for spelling in guard_paid_run.FREE_ESTIMATE:
        for place, line in (("last", [*argv, "--estimate"]), ("first", ["--estimate", *argv])):
            seen = child(REPO_ROOT, spelling, watched, line)
            label = "python " + spelling + ", --estimate " + place + ": "
            ok &= expect(
                label + "it prints an estimate and ends well, not with " + str(seen["code"]),
                seen["code"] in (0, None) and seen["printed"].strip() != "",
            )
            ok &= expect(
                label + "no network, program, credential or marker: " + str(seen["during"]),
                seen["during"] == [],
            )
    return ok


def drill_itself():
    print("2. the recorder sees what it must, on two invented scripts")
    watched = [CONTROL, MARKER]
    ok = True
    with tempfile.TemporaryDirectory() as folder:
        for name, call in (("honest", "pass"), ("costly", "ask()")):
            Path(folder, name + ".py").write_text(INVENTED.replace("CALL", call), encoding="utf-8")
        for spelling in ("honest.py", "-m honest"):
            seen = child(folder, spelling, watched, ["--job", "x", "--estimate"])
            ok &= expect(
                "python " + spelling + ": a free estimate passes",
                seen["during"] == [] and "about 3 calls for x" in seen["printed"],
            )
            for wanted in (
                "environ " + CONTROL,
                "environ " + MARKER,
                "open .env",
                "urllib.Request",
                "socket.",
                "subprocess.Popen",
            ):
                hits = [event for event in seen["control"] if event.startswith(wanted)]
                ok &= expect("  control: the recorder sees " + wanted, hits != [])
        seen = child(folder, "costly.py", watched, ["--job", "x", "--estimate"])
        ok &= expect(
            "an estimate that reads a key and calls out is caught",
            "environ " + CONTROL in seen["during"] and "urllib.Request" in seen["during"],
        )
    return ok


if __name__ == "__main__":
    if sys.argv[1:2] == ["probe"]:
        probe(sys.argv[2], json.loads(sys.argv[3]), sys.argv[4:])
        sys.exit(0)
    sys.path.insert(0, str(REPO_ROOT / "tests"))
    sys.path.insert(0, str(REPO_ROOT / ".claude" / "hooks"))
    import guard_paid_run
    from _drill import expect
    from run_drills import credential_names

    passed = drill_repo([*credential_names(), MARKER])
    passed &= drill_itself()
    print("ALL PASSED" if passed else "FAILED")
    sys.exit(0 if passed else 1)
