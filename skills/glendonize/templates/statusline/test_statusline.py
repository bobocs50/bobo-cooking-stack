"""Free offline self-test for statusline.py: a temp home with fake session files, JSON on stdin.

Cost: free. Run: python test_statusline.py
"""

import datetime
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
        [sys.executable, SCRIPT], input=stdin, env=env, capture_output=True, text=True, encoding="utf-8"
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
            (40, "ctx 40%"),
            (60, "ctx 60%"),
            (89, "ctx 89%"),
            (90, "ctx 90% compacts by itself soon"),
            (100, "ctx 100% compacts by itself soon"),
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


        # the tokens beside the percentage, from the input only (docs: used_percentage is of the auto-compact window)
        dot = "\u00b7"
        for window, want, label in (
            ({"used_percentage": 73, "total_input_tokens": 219000, "context_window_size": 1000000},
             "ctx 73% " + dot + " 219k of ~300k", "percentage toward compaction: the compaction point derived from tokens / percentage, marked ~"),
            ({"used_percentage": 60, "total_input_tokens": 182000, "context_window_size": 1000000},
             "ctx 60% " + dot + " 182k of ~300k", "the owner's question, 60% of 300k: rounded to the nearest 10k"),
            ({"used_percentage": 3, "total_input_tokens": 9000, "context_window_size": 1000000},
             "ctx 3% " + dot + " 9k", "under 5%: tokens only, no division"),
            ({"used_percentage": 0, "total_input_tokens": 2000, "context_window_size": 1000000},
             "ctx 0% " + dot + " 2k", "0% with tokens: tokens only, no division by zero"),
            ({"used_percentage": 22, "total_input_tokens": 219000, "context_window_size": 1000000},
             "ctx 22% " + dot + " 219k of 1M", "both fields, percentage of the full window: the tokens, no 'to compact'"),
            ({"used_percentage": 8, "total_input_tokens": 15500, "context_window_size": 200000},
             "ctx 8% " + dot + " 16k of 200k", "the docs' own example, percentage of the full window"),
            ({"used_percentage": 73, "total_input_tokens": 219000}, "ctx 73%", "no window size: plain"),
            ({"used_percentage": 73, "context_window_size": 1000000}, "ctx 73%", "no token count: plain"),
            ({"used_percentage": 0, "total_input_tokens": 0, "context_window_size": 1000000}, "ctx 0%", "0 tokens before the first answer: plain"),
            ({"used_percentage": 73, "total_input_tokens": -5, "context_window_size": 1000000}, "ctx 73%", "negative tokens: plain"),
            ({"used_percentage": 73, "total_input_tokens": "219000", "context_window_size": 1000000}, "ctx 73%", "tokens as a string: plain"),
            ({"used_percentage": 73, "total_input_tokens": True, "context_window_size": 1000000}, "ctx 73%", "tokens as a bool: plain"),
            ({"used_percentage": 73, "total_input_tokens": 219000, "context_window_size": 0}, "ctx 73%", "window size 0: plain"),
            ({"used_percentage": 73, "total_input_tokens": 219000.5, "context_window_size": 1000000}, "ctx 73%", "a fraction of a token: plain"),
            ({"used_percentage": None, "total_input_tokens": 219000, "context_window_size": 1000000}, "ctx ?", "no percentage: ctx ? as before"),
            ({"used_percentage": 92, "total_input_tokens": 276000, "context_window_size": 1000000},
             "ctx 92% compacts by itself soon " + dot + " 276k of ~300k", "90% and above: the suffix unchanged, right after the percentage"),
            ({"used_percentage": 92, "total_input_tokens": 920000, "context_window_size": 1000000},
             "ctx 92% compacts by itself soon " + dot + " 920k of 1M", "90%, percentage of the full window: the window size"),
            ({"used_percentage": 95}, "ctx 95% compacts by itself soon", "90% without tokens: exactly as before"),
        ):
            res = status(home, cwd=nogit, context_window=window)
            expect(res.returncode == 0 and res.stdout.endswith("| " + want), "%s (got %r)" % (label, res.stdout))
        res = run(json.dumps({"context_window": {"used_percentage": 73, "total_input_tokens": float("nan"), "context_window_size": 1000000}}).replace("NaN", "NaN"), home)
        expect(res.returncode == 0 and res.stdout.endswith("| ctx 73%"), "NaN tokens: plain (got %r)" % res.stdout)


        # stdin is UTF-8 whatever the console code page (fixes-review #7): name, folder and branch present
        if shutil.which("git"):
            for folder in ("Jürgen repo", "Łukasz repo"):
                path = os.path.join(tmp, folder)
                os.makedirs(path)
                subprocess.run(["git", "init", "-q", "-b", "topic", path], capture_output=True)
                subprocess.run(["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], capture_output=True)
                plain = dict(os.environ, HOME=home, USERPROFILE=home)
                for key in ("PYTHONUTF8", "PYTHONIOENCODING", "CLAUDE_CONFIG_DIR"):
                    plain.pop(key, None)
                data = json.dumps({"session_id": "id-api", "cwd": path, "model": {"display_name": "Model X"},
                                   "context_window": {"used_percentage": 73, "total_input_tokens": 219000, "context_window_size": 1000000}}, ensure_ascii=False)
                res = subprocess.run([sys.executable, SCRIPT], input=data.encode("utf-8"), env=plain, capture_output=True)
                out = res.stdout.decode("utf-8", "replace")
                expect(out == "api | Model X | %s | topic | ctx 73%% · 219k of ~300k" % folder, "a folder %s: name, folder and branch in UTF-8 (got %s)" % (ascii(folder), ascii(out)))

        res = status(home, session_id="id-api", cwd=os.path.join(tmp, "gone", "away"))
        expect(res.returncode == 0 and res.stdout == "api | Model X | away | ctx 12%", "a folder that does not exist: no branch, no error")

        fill_home = os.path.join(tmp, "fillhome")
        fill_sessions = os.path.join(fill_home, ".claude", "sessions")
        os.makedirs(fill_sessions)
        write(fill_sessions, "1.json", json.dumps({"sessionId": "id-crew", "name": "crew-a"}))
        write(fill_sessions, "2.json", json.dumps({"sessionId": "id-bad", "name": "bad/name"}))
        fill_dir = os.path.join(fill_home, ".claude", "firstclaude", "fill")
        fill_file = os.path.join(fill_dir, "crew-a.json")

        res = status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": 73.5})
        expect(res.returncode == 0 and res.stdout == "crew-a | Model X | shop | ctx 74%", "fill: the line is unchanged (got %r)" % res.stdout)
        record = json.load(open(fill_file, encoding="utf-8")) if os.path.isfile(fill_file) else {}
        expect(
            record.get("name") == "crew-a" and record.get("session_id") == "id-crew" and record.get("used_percentage") == 73.5
            and len(str(record.get("time", ""))) == 19,
            "fill: <config>/firstclaude/fill/<name>.json holds name, session_id, used_percentage and time (got %r)" % record,
        )
        expect(not [n for n in os.listdir(fill_dir) if n.endswith(".tmp")], "fill: no temp file left behind")

        for _ in range(2):
            minute = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M")
            write(fill_dir, "crew-a.json", json.dumps(dict(record, time=minute + ":00", marker="first write")))
            status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": 73.5})
            if datetime.datetime.now().strftime("%Y-%m-%dT%H:%M") == minute:
                break
        again = json.load(open(fill_file, encoding="utf-8"))
        expect(again.get("marker") == "first write", "fill: same value in the same minute is not rewritten")
        write(fill_dir, "crew-a.json", json.dumps(dict(record, time="2000-01-01T00:00:00", marker="old")))
        status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": 73.5})
        again = json.load(open(fill_file, encoding="utf-8"))
        expect("marker" not in again and again.get("time", "")[:4] != "2000", "fill: same value in a later minute is written again, so its age stays true")

        status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": 80})
        again = json.load(open(fill_file, encoding="utf-8"))
        expect(again.get("used_percentage") == 80 and "marker" not in again, "fill: a new value is written")

        status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": 81, "total_input_tokens": 243000, "context_window_size": 1000000})
        again = json.load(open(fill_file, encoding="utf-8"))
        expect(again.get("total_input_tokens") == 243000 and again.get("context_window_size") == 1000000 and again.get("compact_at") == 300000,
               "fill: the token count, window size and derived compact_at are recorded when present (got %r)" % again)
        status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": 24, "total_input_tokens": 243000, "context_window_size": 1000000})
        again = json.load(open(fill_file, encoding="utf-8"))
        expect(again.get("total_input_tokens") == 243000 and "compact_at" not in again, "fill: no compact_at when the percentage is of the full window (got %r)" % again)
        status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": 82})
        again = json.load(open(fill_file, encoding="utf-8"))
        expect(again.get("used_percentage") == 82 and "total_input_tokens" not in again and "context_window_size" not in again and "compact_at" not in again,
               "fill: without them, none are recorded (got %r)" % again)

        os.remove(fill_file)
        status(fill_home, session_id="id-unknown", cwd=nogit)
        expect(not os.listdir(fill_dir), "fill: no name, no file")
        status(fill_home, session_id="id-bad", cwd=nogit)
        expect(not os.listdir(fill_dir), "fill: a name that is not [A-Za-z0-9._-] writes nothing")
        status(fill_home, session_id="id-unknown", session_name="../evil", cwd=nogit)
        expect(not os.listdir(fill_dir) and not os.path.exists(os.path.join(fill_home, ".claude", "firstclaude", "evil.json")), "fill: a path-like session_name writes nothing")
        for used in (None, "50", True):
            status(fill_home, session_id="id-crew", cwd=nogit, context_window={"used_percentage": used})
        expect(not os.listdir(fill_dir), "fill: no number (None, a string, a bool), no file")

        shutil.rmtree(os.path.join(fill_home, ".claude", "firstclaude"))
        write(os.path.join(fill_home, ".claude"), "firstclaude", "a file where the folder should be")
        res = status(fill_home, session_id="id-crew", cwd=nogit)
        expect(res.returncode == 0 and res.stderr == "" and res.stdout == "crew-a | Model X | shop | ctx 12%", "fill: an unwritable folder leaves the line and exit code unchanged")
        os.remove(os.path.join(fill_home, ".claude", "firstclaude"))

        # the terminal's own label, before the model
        label_home = os.path.join(tmp, "labelhome")
        label_sessions = os.path.join(label_home, ".claude", "sessions")
        os.makedirs(label_sessions)

        def terminal(pid, session_id, cwd="C:\\x\\my-shop", **more):
            record = {"pid": pid, "procStart": "9", "sessionId": session_id, "cwd": cwd, "name": "t%d" % pid, "nameSource": "auto"}
            write(label_sessions, "%d.json" % pid, json.dumps(dict(record, **more)))

        def line_starts(session_id, want, label):
            res = status(label_home, session_id=session_id, cwd=nogit)
            good = res.returncode == 0 and res.stderr == "" and res.stdout.startswith(want + " | Model X | ")
            expect(good, "%s (got %r)" % (label, res.stdout))

        terminal(1, "s1")
        terminal(2, "s2")
        line_starts("s1", "t1 | shop-1", "label: the last word of the start folder and the number 1, before the model")
        line_starts("s2", "t2 | shop-2", "label: the second terminal gets the next number")
        line_starts("s1", "t1 | shop-1", "label: the same on the next refresh")
        terminal(2, "s2-cleared", name="new title")
        line_starts("s2-cleared", "new title | shop-2", "label: /clear and a new automatic title keep it")
        os.remove(os.path.join(label_sessions, "1.json"))
        write(label_sessions, "8.json", "{ half")
        terminal(3, "s3")
        line_starts("s3", "t3 | shop-3", "label: an unreadable session file frees no number and hides no label")
        os.remove(os.path.join(label_sessions, "8.json"))
        line_starts("s3", "t3 | shop-3", "label: a terminal keeps its number when a lower one is free")
        terminal(4, "s4")
        line_starts("s4", "t4 | shop-1", "label: a closed terminal's number goes to the next new one")
        terminal(5, "s5", "/home/x/api")
        line_starts("s5", "t5 | api-1", "label: another folder counts from 1")
        terminal(4, "s4", name="captain", nameSource="user")
        line_starts("s4", "captain", "label: a name given with /rename stands alone")
        terminal(5, "s5", "/home/x/api", name="shop-1", nameSource="user")
        terminal(6, "s6")
        line_starts("s6", "t6 | shop-4", "label: never the name of a live session")

        print("all %d checks passed" % checks)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
