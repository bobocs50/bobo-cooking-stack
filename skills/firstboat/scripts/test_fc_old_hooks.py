#!/usr/bin/env python3
"""test_fc_old_hooks.py - the rewrite of the hooks a user wrote by hand for skills/firstclaude. Run: python test_fc_old_hooks.py

That folder is gone since 3.0.0; a hook that still names it is pointed at firstboat by the install (fc_install.rewrite_old_hooks,
sync_settings). Tried with / paths and with \\ paths, as on Windows, in temp folders: the real ~/.claude is never read or written.
"""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail and not condition else ""))
    if not condition:
        FAILED.append(label)


def main():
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
