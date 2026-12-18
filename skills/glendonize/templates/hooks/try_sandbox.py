"""The sandbox of ship.py's try step: runs ONE snippet of invented input against the changed src/
code and prints what came back as the last line of stdout, one JSON object.

    python -I -B .claude/hooks/try_sandbox.py < {"code": "...", "work": "<worktree>", "code_dir": "src", "temp": "<dir>"}

The snippet runs with the product code (TRUNK of ship.py) first on sys.path, after a Python audit hook is installed that refuses
(PermissionError, and the refusal is reported even when the snippet catches it):
- the network: any socket, name lookup or connection;
- every new process (subprocess, os.system, exec, spawn, fork), so no paid script can start;
- the import of a module guard_paid_run.PAID_SCRIPTS names, whatever its package;
- a read or listing of a private folder guard_private_paths.PROTECTED_FOLDERS names, and of any
  file that ends in one of its PROTECTED_SUFFIXES;
- every write, delete, rename or new folder outside the temp folder ship.py gives, so no file of
  the worktree changes;
- ctypes and a second audit hook, which could undo the above.

Output: {"raised": <exception name> | null, "bases": [<names of its base classes>], "message": str, "printed": <last line the snippet
printed>, "checked": <how many asserts that can fail ran>, "refused": <the first refusal, or why the snippet did not compile> | null}.
"checked" is counted here, not taken from the snippet's word: each assert whose condition is not a
constant is preceded by a call that counts it, so an assert never reached or `assert True` counts 0.
An audit hook is no wall against hostile code;
the snippets come from ship.py's own read-only child, and the hook stops the slips of honest code.
"""

import ast
import contextlib
import io
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from guard_paid_run import PAID_SCRIPTS
from guard_private_paths import PROTECTED_FOLDERS, PROTECTED_SUFFIXES

NETWORK = ("socket.", "urllib.", "http.client.", "ftplib.", "smtplib.", "poplib.", "imaplib.")
PROCESS = (
    "subprocess.Popen",
    "os.system",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.fork",
    "os.forkpty",
    "os.startfile",
    "pty.spawn",
    "_winapi.CreateProcess",
)
CHANGES = (
    "os.remove",
    "os.rename",
    "os.rmdir",
    "os.mkdir",
    "os.chmod",
    "os.chown",
    "os.truncate",
    "os.link",
    "os.symlink",
    "os.utime",
    "shutil.rmtree",
    "shutil.move",
)
COPIES = ("shutil.copyfile", "shutil.copytree")
LISTINGS = ("os.listdir", "os.scandir", "glob.glob", "os.walk")
CLOSED = ("ctypes.dlopen", "ctypes.dlsym", "sys.addaudithook", "ctypes.cdata")
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
REFUSED: list[str] = []
COUNTER = "__try_checked__"
CHECKED = [0]


def plain(path):
    if isinstance(path, bytes):
        path = path.decode("utf-8", "replace")
    if not isinstance(path, (str, os.PathLike)):
        return None
    try:
        return Path(os.path.abspath(os.fspath(path)))
    except (TypeError, ValueError):
        return None


def inside(path, folder):
    try:
        path.relative_to(folder)
    except ValueError:
        return False
    return True


def private(path, work):
    if path is None:
        return False
    if PROTECTED_SUFFIXES and path.name.lower().endswith(PROTECTED_SUFFIXES):
        return True
    for parts in PROTECTED_FOLDERS:
        if inside(path, work.joinpath(*parts)):
            return True
    return False


def refuse(what):
    REFUSED.append(what)
    raise PermissionError("try sandbox refused: " + what)


def opened(args, work, temp):
    path = plain(args[0]) if args else None
    mode = args[1] if len(args) > 1 else None
    flags = args[2] if len(args) > 2 else 0
    writes = False
    if isinstance(mode, str):
        writes = any(letter in mode for letter in "wax+")
    elif isinstance(flags, int):
        writes = bool(flags & WRITE_FLAGS)
    if private(path, work):
        refuse("open " + str(path))
    if writes and (path is None or not inside(path, temp)):
        refuse("write " + str(path))


def guard(work, temp):
    def hook(event, args):
        if event == "open":
            opened(args, work, temp)
        elif event.startswith(NETWORK) or event.startswith(PROCESS) or event in CLOSED:
            refuse(event)
        elif event == "import":
            name = str(args[0] or "")
            if name.rsplit(".", 1)[-1] in PAID_SCRIPTS:
                refuse("import " + name)
        elif event in LISTINGS:
            path = plain(args[0]) if args else None
            if private(path, work):
                refuse(event + " " + str(path))
        elif event in CHANGES or event in COPIES:
            for arg in args[1:] if event in COPIES else args:
                path = plain(arg)
                if path is not None and not inside(path, temp):
                    refuse(event + " " + str(path))

    return hook


def count_check():
    CHECKED[0] += 1


class CountAsserts(ast.NodeTransformer):
    def visit_Assert(self, node):
        if isinstance(node.test, ast.Constant):
            return node
        call = ast.Call(func=ast.Name(id=COUNTER, ctx=ast.Load()), args=[], keywords=[])
        return [ast.copy_location(ast.Expr(value=call), node), node]


def counted(source):
    tree = CountAsserts().visit(ast.parse(source, "<try case>", "exec"))
    return compile(ast.fix_missing_locations(tree), "<try case>", "exec")


def main():
    request = json.loads(sys.stdin.read())
    work = Path(os.path.abspath(request["work"]))
    temp = Path(os.path.abspath(request["temp"]))
    sys.path.insert(0, str(work / request["code_dir"]))
    shown = io.StringIO()
    said = {"raised": None, "bases": [], "message": "", "printed": "", "checked": 0}
    said["refused"] = None
    try:
        code = counted(request["code"])
    except (SyntaxError, ValueError) as error:
        said["refused"] = (
            "not run, the case does not compile: " + " ".join(str(error).split())[:200]
        )
        sys.stdout.write("\n" + json.dumps(said) + "\n")
        sys.stdout.flush()
        os._exit(0)
    sys.addaudithook(guard(work, temp))
    try:
        with contextlib.redirect_stdout(shown):
            exec(code, {"__name__": "__try__", COUNTER: count_check})
    except BaseException as error:
        said["raised"] = type(error).__name__
        for kind in type(error).__mro__[1:]:
            said["bases"].append(kind.__name__)
        said["message"] = " ".join(str(error).split())[:300]
    printed = shown.getvalue().strip().splitlines()
    said["printed"] = printed[-1][:300] if printed else ""
    said["checked"] = CHECKED[0]
    said["refused"] = REFUSED[0] if REFUSED else None
    sys.stdout.write("\n" + json.dumps(said) + "\n")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
