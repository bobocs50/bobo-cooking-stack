"""Free offline self-test for statusline.py: a temp home with fake session files, JSON on stdin.

Cost: free. Run: python test_statusline.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "statusline.py")

checks = 0


def expect(cond, label):
    global checks
    checks += 1
    if not cond:
        print("FAIL: " + label)
        sys.exit(1)
    print("ok: " + label)


def run(stdin, home, config=None):
    env = dict(os.environ, HOME=home, USERPROFILE=home)
    env.pop("CLAUDE_CONFIG_DIR", None)
    if config:
        env["CLAUDE_CONFIG_DIR"] = config
    return subprocess.run(
        [sys.executable, SCRIPT], input=stdin, env=env, capture_output=True, text=True
    )


def status(home, config=None, **fields):
    data = {"model": {"display_name": "Model X"}, "context_window": {"used_percentage": 12}}
    data.update(fields)
    return run(json.dumps(data), home, config)


def write(folder, name, content):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
        handle.write(content)


def main():
    tmp = tempfile.mkdtemp(prefix="slt")
    try:
        home = os.path.join(tmp, "home")
        sessions = os.path.join(home, ".claude", "sessions")
        os.makedirs(sessions)
        nogit = os.path.join(tmp, "plain", "shop")
        os.makedirs(nogit)
        write(sessions, "100.json", json.dumps({"sessionId": "id-other", "name": "web"}))
        write(sessions, "900.json", json.dumps({"sessionId": "id-api", "name": "api", "pid": 1}))
        write(sessions, "300.json", "{ not json")
        write(sessions, "350.json", json.dumps(["a", "list"]))
        write(sessions, "400.key", json.dumps({"sessionId": "id-key", "name": "from-key-file"}))
        write(sessions, "500.json", json.dumps({"sessionId": "id-noname"}))
        os.makedirs(os.path.join(sessions, "600.json"))

        res = status(home, session_id="id-api", cwd=nogit)
        expect(res.returncode == 0 and res.stderr == "", "exits 0 with nothing on stderr")
        expect(res.stdout == "api | Model X | shop | ctx 12%", "name from the session file leads the line (got %r)" % res.stdout)
        expect("\n" not in res.stdout, "one line, with a broken file, a non-object file and a folder read before the match")

        res = status(home, session_id="id-api", session_name="custom", cwd=nogit)
        expect(res.stdout.startswith("api | "), "the session file wins over session_name")

        res = status(home, session_id="id-unknown", session_name="custom", cwd=nogit)
        expect(res.stdout.startswith("custom | Model X"), "falls back to session_name when no file matches")

        res = status(home, session_id="id-noname", session_name="custom", cwd=nogit)
        expect(res.stdout.startswith("custom | "), "a matching file without a name falls back too")

        res = status(home, session_name="custom", cwd=nogit)
        expect(res.stdout.startswith("custom | "), "no session_id: session_name is used")

        res = status(home, session_id="id-unknown", cwd=nogit)
        expect(res.stdout == "Model X | shop | ctx 12%", "no name anywhere: the line starts with the model")

        res = status(home, session_id="id-key", cwd=nogit)
        expect("from-key-file" not in res.stdout, "a file that is not *.json is never read")

        res = status(home, session_id="id-api", workspace={"current_dir": nogit}, cwd="/elsewhere/x")
        expect(" | shop | " in res.stdout, "workspace.current_dir wins over cwd")

        empty_home = os.path.join(tmp, "empty")
        os.makedirs(empty_home)
        res = status(empty_home, session_id="id-api", session_name="custom", cwd=nogit)
        expect(res.returncode == 0 and res.stdout.startswith("custom | "), "no sessions folder: fallback, no error")

        res = status(empty_home, config=os.path.join(home, ".claude"), session_id="id-api", cwd=nogit)
        expect(res.stdout.startswith("api | "), "CLAUDE_CONFIG_DIR is where the sessions folder is looked for")

        for stdin, label in (("", "empty input"), ("{ broken", "broken JSON"), ("[1, 2]", "JSON that is a list")):
            res = run(stdin, home)
            expect(res.returncode == 0 and res.stderr == "", label + ": exits 0, nothing on stderr")
            expect(res.stdout == "? | ? | ctx ?", label + ": prints the bare line (got %r)" % res.stdout)

        res = run(json.dumps({"model": "x", "workspace": 3, "context_window": "full", "session_id": 7}), home)
        expect(res.returncode == 0 and res.stdout == "? | ? | ctx ?", "wrong types in every field: bare line")

        for used, want in (
            (0, "ctx 0%"),
            (39.4, "ctx 39%"),
            (40, "ctx 40% compact soon"),
            (59, "ctx 59% compact soon"),
            (60, "ctx 60% COMPACT NOW"),
            (100, "ctx 100% COMPACT NOW"),
            (None, "ctx ?"),
        ):
            res = status(home, cwd=nogit, context_window={"used_percentage": used})
            expect(res.stdout.endswith("| " + want), "context %r prints %r" % (used, want))

        if shutil.which("git"):
            repo = os.path.join(tmp, "repo")
            os.makedirs(repo)
            subprocess.run(["git", "init", "-q", "-b", "trunk", repo], capture_output=True)
            subprocess.run(
                ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                capture_output=True,
            )
            res = status(home, session_id="id-api", cwd=repo)
            expect(res.stdout == "api | Model X | repo | trunk | ctx 12%", "branch shown inside a git repo (got %r)" % res.stdout)
        else:
            print("skipped: git not found, branch case not run")

        res = status(home, session_id="id-api", cwd=os.path.join(tmp, "gone", "away"))
        expect(res.returncode == 0 and res.stdout == "api | Model X | away | ctx 12%", "a folder that does not exist: no branch, no error")

        print("all %d checks passed" % checks)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
