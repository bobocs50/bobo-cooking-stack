#!/usr/bin/env python3
"""test_fc_shims.py - the firstclaude 2.x shims and the rewrite of the old hand-written hooks. Run: python test_fc_shims.py

A shim (skills/firstclaude/scripts/fc_*.py) runs the script of the same name in skills/firstboat/scripts with the same arguments,
stdin and exit code. Temp skills folders hold a shim and a made-up moved script; the real ~/.claude is never read or written.
The rewrite of the hooks (fc_install.rewrite_old_hooks, sync_settings) is tried with / paths and with \\ paths, as on Windows.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SHIMS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "firstclaude", "scripts")
HOOKS = ("fc_after_compact.py", "fc_digest.py", "fc_dialog.py", "fc_watch_guard.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def run(script, *args, stdin=""):
    done = subprocess.run([sys.executable, script] + list(args), input=stdin.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def main():
    names = sorted(n for n in os.listdir(HERE) if n.startswith("fc_") and n.endswith(".py") and n not in ("fc_text.py", "fc_crew_fixture.py"))
    check("21 runnable fc scripts, and a shim of the same name for each", len(names) == 21 and sorted(os.listdir(SHIMS)) == names, str(sorted(set(names) ^ set(os.listdir(SHIMS)))))
    bodies = {open(os.path.join(SHIMS, n), "rb").read() for n in names}
    check("the 21 shims have one and the same body", len(bodies) == 1)
    with tempfile.TemporaryDirectory() as tmp:
        skills = os.path.join(tmp, "skills")
        old, new = os.path.join(skills, "firstclaude", "scripts"), os.path.join(skills, "firstboat", "scripts")
        os.makedirs(old)
        os.makedirs(new)
        probe = "import sys, json\nprint(json.dumps([sys.argv[1:], sys.stdin.read(), __name__]))\nsys.exit(7)\n"
        for name in ("fc_wait.py", "fc_digest.py"):
            shutil.copyfile(os.path.join(SHIMS, name), os.path.join(old, name))
        for name in ("fc_wait.py", "fc_digest.py"):
            with open(os.path.join(new, name), "w", encoding="utf-8") as fh:
                fh.write(probe)
        code, out, err = run(os.path.join(old, "fc_wait.py"), "declare", "--minutes", "5", stdin="some stdin\n")
        got = json.loads(out) if out.strip().startswith("[") else None
        check("a shim hands argv, stdin and __main__ to the moved script, and returns its exit code 7", code == 7 and got == [["declare", "--minutes", "5"], "some stdin\n", "__main__"], (code, out, err))
        with open(os.path.join(new, "fc_wait.py"), "w", encoding="utf-8") as fh:
            fh.write("print('no exit call')\n")
        code, out, _ = run(os.path.join(old, "fc_wait.py"))
        check("a moved script that ends without sys.exit gives exit 0", code == 0 and out.strip() == "no exit call", (code, out))
        with open(os.path.join(new, "fc_wait.py"), "w", encoding="utf-8") as fh:
            fh.write("raise SystemExit('said this')\n")
        code, out, err = run(os.path.join(old, "fc_wait.py"))
        check("sys.exit with a text gives exit 1 and the text on stderr", code == 1 and "said this" in err, (code, err))

        shutil.rmtree(os.path.join(skills, "firstboat"))
        code, out, err = run(os.path.join(old, "fc_digest.py"), stdin='{"hook_event_name": "SessionStart"}')
        check("a hook shim with no firstboat: exit 0, nothing on stdout or stderr", code == 0 and out == "" and err == "", (code, out, err))
        code, out, err = run(os.path.join(old, "fc_wait.py"), "--help")
        said = json.loads(out.strip().splitlines()[0]) if out.strip() else {}
        check("another shim with no firstboat: exit 2 and one JSON line with the install line", code == 2 and len(out.strip().splitlines()) == 1 and "skill firstboat" in said.get("install", "") and "part of firstboat" in said.get("error", ""), (code, out))

    for name in names:   # each of the 21 against its moved script: the same exit code and the same text
        a, b = run(os.path.join(SHIMS, name), "--help"), run(os.path.join(HERE, name), "--help")
        check("%s --help through the shim equals the moved script" % name, a == b and a[0] in (0, 2), "%r %r" % (a[:2], b[:2]))
    hook_names = {n for n in names if n in HOOKS}
    check("the four hook names are the ones that exit 0 without firstboat", len(hook_names) == 4)

    sys.path.insert(0, HERE)
    import fc_install  # type: ignore[import-not-found]

    print("-- the old hand-written hooks: / paths, \\ paths and paths of other places")
    posix = '/home/me/.claude/skills/firstclaude/scripts/fc_%s.py'
    windows = 'C:\\Users\\me\\.claude\\skills\\firstclaude\\scripts\\fc_%s.py'
    doubled = 'C:\\\\Users\\\\me\\\\.claude\\\\skills\\\\firstclaude\\\\scripts\\\\fc_%s.py'
    mixed = 'C:/Users/me/.claude/skills/firstclaude/scripts/fc_%s.py'
    for label, path in (("/ paths", posix), ("\\ paths", windows), ("doubled \\ paths", doubled), ("mixed paths", mixed)):
        for word in ("python", "python3"):
            hooks = {"SessionStart": [{"matcher": "compact", "hooks": [{"type": "command", "command": word + ' "' + path % "after_compact" + '"'}]},
                                      {"hooks": [{"type": "command", "command": word + ' "' + path % "digest" + '"'}]}],
                     "Notification": [{"hooks": [{"type": "command", "command": word + ' "' + path % "dialog" + '"'}]}]}
            count = fc_install.rewrite_old_hooks(hooks)
            commands = [h["command"] for items in hooks.values() for item in items for h in item["hooks"]]
            want = [word + ' "' + (path % n).replace("firstclaude", "firstboat") + '"' for n in ("after_compact", "digest", "dialog")]
            check("%s with %s: three hooks now name firstboat, nothing else changed" % (label, word), count == 3 and commands == want, str(commands))
    keep = {"SessionStart": [{"hooks": [{"type": "command", "command": 'python "/x/skills/firstclaude/scripts/fc_digest.py" --extra'},
                                         {"type": "command", "command": 'python "/x/skills/other/scripts/fc_digest.py"'},
                                         {"type": "command", "command": 'python "/x/skills/firstclaude/scripts/fc_wait.py"'},
                                         {"type": "command", "command": "echo skills/firstclaude/scripts/fc_digest.py"},
                                         {"type": "command", "command": 'python "/x/myskills/firstclaude/scripts/fc_digest.py"'}, {"type": "command"}]}], "Stop": "odd"}
    before = json.dumps(keep, sort_keys=True)
    check("an entry that is not exactly such a path is left alone", fc_install.rewrite_old_hooks(keep) == 0 and json.dumps(keep, sort_keys=True) == before)

    print("-- sync_settings in a temp config dir")
    real = os.environ.get("CLAUDE_CONFIG_DIR")
    try:
        for label, path in (("/", posix), ("\\", windows)):
            with tempfile.TemporaryDirectory() as cfg:
                os.environ["CLAUDE_CONFIG_DIR"] = cfg
                os.makedirs(os.path.join(cfg, "skills"))
                guard_old = 'python "' + path % "watch_guard" + '"'
                stranger = {"type": "command", "command": 'python "/elsewhere/skills/firstclaude/scripts/fc_digest.py" --mine'}
                settings = {"model": "opus", "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": 'python "' + path % "digest" + '"'}, stranger]}],
                                                      "Stop": [{"hooks": [{"type": "command", "command": guard_old, "timeout": 10}]}]}}
                file = os.path.join(cfg, "settings.json")
                with open(file, "w", encoding="utf-8") as fh:
                    json.dump(settings, fh)
                state, reason, count = fc_install.sync_settings(os.path.join(cfg, "skills"), True)
                after = json.load(open(file, encoding="utf-8"))
                stops = [h["command"] for item in after["hooks"]["Stop"] for h in item["hooks"]]
                backups = [n for n in os.listdir(cfg) if n.startswith("settings.json.fc-backup-")]
                check("(%s) install: the guard is updated in place (one Stop entry, firstboat path), the hand hook rewritten, the stranger and model kept" % label,
                      state == "updated" and count == 1 and len(stops) == 1 and "firstboat" in stops[0] and "fc_watch_guard.py" in stops[0] and after["model"] == "opus"
                      and after["hooks"]["SessionStart"][0]["hooks"][0]["command"].count("firstboat") == 1 and after["hooks"]["SessionStart"][0]["hooks"][1] == stranger, str(after))
                check("(%s) the backup holds the file as it was" % label, len(backups) == 1 and json.load(open(os.path.join(cfg, backups[0]), encoding="utf-8")) == settings)
                state2 = fc_install.sync_settings(os.path.join(cfg, "skills"), True)
                check("(%s) a second install changes nothing and writes no second backup" % label, state2 == ("present", "", 0) and len([n for n in os.listdir(cfg) if "backup" in n]) == 1, str(state2))
        with tempfile.TemporaryDirectory() as cfg:   # --no-guard still rewrites the hand hooks, and adds no guard
            os.environ["CLAUDE_CONFIG_DIR"] = cfg
            os.makedirs(os.path.join(cfg, "skills"))
            with open(os.path.join(cfg, "settings.json"), "w", encoding="utf-8") as fh:
                json.dump({"hooks": {"Notification": [{"hooks": [{"type": "command", "command": 'python "' + posix % "dialog" + '"'}]}]}}, fh)
            state, _, count = fc_install.sync_settings(os.path.join(cfg, "skills"), False)
            after = json.load(open(os.path.join(cfg, "settings.json"), encoding="utf-8"))
            check("no guard asked: state off, the dialog hook rewritten, no Stop entry added", state == "off" and count == 1 and "Stop" not in after["hooks"] and "firstboat" in after["hooks"]["Notification"][0]["hooks"][0]["command"], str(after))
    finally:
        if real is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = real

    print("\n%s" % ("all checks passed" if not FAILED else "FAILED: %d" % len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        import traceback

        traceback.print_exc(file=sys.stdout)
        print("FAIL  the test stopped on an uncaught exception (traceback above): %s: %s" % (type(error).__name__, error))
        print("\nFAILED: the test did not finish")
        sys.exit(1)
