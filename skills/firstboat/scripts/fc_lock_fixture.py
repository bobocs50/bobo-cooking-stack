#!/usr/bin/env python3
"""fc_lock_fixture.py - for the tests of commands that take the session lock (fc_session_lock.py): a ps under which every process
runs in a Claude session, so that the tests also pass in a plain terminal. No test; needs a POSIX shell."""

import os
import shutil

PS = """#!/bin/sh
case "$1 $2 $3 $4" in
  "-o comm= -p "*|"-o args= -p "*) echo claude ;;
  "-o ppid= -p 1") echo 0 ;;
  "-o ppid= -p "*) echo 1 ;;
  *) exec "%s" "$@" ;;
esac
"""


def path_with_claude(folder):
    """PATH with that ps in front, written into folder (left as it is on Windows)."""
    if os.name == "nt":
        return os.environ.get("PATH", "")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, "ps")
    with open(name, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(PS % (shutil.which("ps") or "/bin/ps"))
    os.chmod(name, 0o755)
    return folder + os.pathsep + os.environ.get("PATH", "")
