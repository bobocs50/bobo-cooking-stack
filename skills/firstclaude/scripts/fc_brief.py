#!/usr/bin/env python3
"""Shim of firstclaude 2.x: this script moved into firstboat. It runs the moved script of the same name with the same arguments,
the same stdin and the same exit code, so an old path in a brief, a loaded skill or settings.json keeps working.
firstboat missing: a hook (fc_after_compact, fc_digest, fc_dialog, fc_watch_guard) exits 0 and says nothing, because a hook never blocks;
any other script prints one JSON line with the install line and exits 2."""

import json
import os
import runpy
import sys

HOOKS = ("fc_after_compact.py", "fc_digest.py", "fc_dialog.py", "fc_watch_guard.py")


def main():
    name = os.path.basename(os.path.abspath(__file__))
    moved = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "firstboat", "scripts", name)
    moved = os.path.normpath(moved)
    if not os.path.isfile(moved):
        if name in HOOKS:
            return 0
        print(json.dumps({"error": "firstclaude is now part of firstboat, and firstboat is not installed here",
                          "install": "npx skills@latest add bobocs50/bobo-cooking-stack --skill firstboat"}))
        return 2
    sys.argv[0] = moved
    sys.path.insert(0, os.path.dirname(moved))
    try:
        runpy.run_path(moved, run_name="__main__")
    except SystemExit as stop:
        code = stop.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        print(code, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
