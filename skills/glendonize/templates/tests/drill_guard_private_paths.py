"""Drill for the protected-folder hook in .claude/hooks/guard_private_paths.py: which Read, Grep
and Glob calls it denies and which it lets through. Paths only - nothing is read, no network,
no credentials.

    python tests/drill_guard_private_paths.py
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK = REPO_ROOT / ".claude" / "hooks" / "guard_private_paths.py"
sys.path.insert(0, str(HOOK.parent))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import guard_private_paths
from _drill import expect

PROTECTED = guard_private_paths.PROTECTED_FOLDERS[0][0]


def denied(tool_input, tool_name="Read"):
    return guard_private_paths.decision(tool_input, tool_name) is not None


def drill_protected_folders_denied():
    print("1. a path inside a protected folder of this repo is denied")
    ok = True
    for tool_input in (
        {"file_path": PROTECTED + "/a.json"},
        {"file_path": "./" + PROTECTED + "/sub/b.txt"},
        {"file_path": str(REPO_ROOT / PROTECTED / "a.json")},
        {"file_path": str(REPO_ROOT / PROTECTED / "a.json").replace("\\", "/")},
        {"file_path": PROTECTED.upper() + "/A.JSON"},
        {"path": PROTECTED, "pattern": "token"},
        {"path": PROTECTED + "/sub", "glob": "*.json"},
        {"file_path": "src/../" + PROTECTED + "/a.json"},
    ):
        ok &= expect(f"denied: {tool_input}", denied(tool_input))
    ok &= expect(
        "denied: Glob pattern " + PROTECTED + "/**/*.json",
        denied({"pattern": PROTECTED + "/**/*.json"}, "Glob"),
    )
    return ok


def drill_outside_the_repo_passes():
    print("2. a path outside the repo is never denied, whatever its folders are called")
    ok = True
    outside = tempfile.gettempdir()
    for tool_input in (
        {"file_path": outside + "/" + PROTECTED + "/a.json"},
        {"path": "~/.claude/skills"},
        {"path": "~/.claude/skills/" + PROTECTED},
        {"file_path": str(Path.home() / ".claude" / "skills" / "x" / "SKILL.md")},
        {"path": outside, "pattern": "token"},
    ):
        ok &= expect(f"passes: {tool_input}", not denied(tool_input))
    return ok


def drill_code_and_other_folders_pass():
    print("3. the repo's own code and other folders stay readable")
    ok = True
    for tool_input in (
        {"file_path": str(REPO_ROOT / "AGENTS.md")},
        {"file_path": "src/app.py"},
        {"path": "tests", "pattern": "def main"},
        {"file_path": PROTECTED + "_notes.md"},
        {},
    ):
        ok &= expect(f"passes: {tool_input}", not denied(tool_input))
    ok &= expect(
        "passes: Grep regex naming the folder is a code search, not a path",
        not denied({"pattern": PROTECTED + "/", "path": "src"}, "Grep"),
    )
    return ok


def drill_reaches_protected():
    print("4. reaches_protected (the shell guard's test) also flags a folder above one")
    ok = True
    here = os.getcwd()
    os.chdir(REPO_ROOT)
    try:
        reaches = guard_private_paths.reaches_protected
        ok &= expect("the repo root reaches it", reaches("."))
        ok &= expect("the folder itself reaches it", reaches(PROTECTED))
        ok &= expect("a wildcard folder name reaches it", reaches("*/*.json"))
        ok &= expect("src does not", not reaches("src"))
        ok &= expect("a temp folder outside the repo does not", not reaches(tempfile.gettempdir()))
        ok &= expect("~/.claude/skills does not", not reaches("~/.claude/skills"))
    finally:
        os.chdir(here)
    return ok


def drill_suffix_rule():
    print("5. PROTECTED_SUFFIXES denies an untracked file of that type inside the repo only")
    ok = True
    original = guard_private_paths.PROTECTED_SUFFIXES
    guard_private_paths.PROTECTED_SUFFIXES = (".pdf",)
    try:
        ok &= expect("untracked PDF in the repo: denied", denied({"file_path": "x/new-report.pdf"}))
        ok &= expect(
            "PDF outside the repo: passes",
            not denied({"file_path": tempfile.gettempdir() + "/report.pdf"}),
        )
        ok &= expect("a non-PDF passes", not denied({"file_path": "x/new-report.txt"}))
    finally:
        guard_private_paths.PROTECTED_SUFFIXES = original
    return ok


def drill_allowed_env():
    print("6. ALLOWED_ENV set to 1 turns the hook off; empty ALLOWED_ENV has no switch")
    ok = True
    original = guard_private_paths.ALLOWED_ENV
    guard_private_paths.ALLOWED_ENV = "DRILL_PRIVATE_OK"
    os.environ["DRILL_PRIVATE_OK"] = "1"
    try:
        ok &= expect("switch on: passes", not denied({"file_path": PROTECTED + "/a.json"}))
    finally:
        os.environ.pop("DRILL_PRIVATE_OK", None)
        guard_private_paths.ALLOWED_ENV = original
    ok &= expect("switch off: denied again", denied({"file_path": PROTECTED + "/a.json"}))
    return ok


def drill_hook_protocol():
    print("7. as Claude Code calls it: JSON on stdin, deny JSON out, silence to allow")
    ok = True

    def run(payload):
        done = subprocess.run(
            [sys.executable, str(HOOK)],
            input=payload,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        return done.returncode, done.stdout.strip()

    code, out = run(
        json.dumps({"tool_name": "Read", "tool_input": {"file_path": PROTECTED + "/a.json"}})
    )
    verdict = json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None
    ok &= expect(
        "protected file: exit 0 and permissionDecision deny", code == 0 and verdict == "deny"
    )
    ok &= expect("the reason starts with 'Private:'", '"Private: ' in out)
    code, out = run(json.dumps({"tool_name": "Read", "tool_input": {"file_path": "AGENTS.md"}}))
    ok &= expect("own file: exit 0 and no output", code == 0 and out == "")
    code, out = run("not json")
    ok &= expect("unreadable input: exit 0 and no output", code == 0 and out == "")
    return ok


def drill_globs():
    print("8. a glob is judged below the call's path, with braces, `..` and classes in it")
    ok = True
    parent = str(REPO_ROOT.parent)
    for tool_name, path, glob in (
        ("Glob", "tests", "**/*"),
        ("Glob", "src", "*"),
        ("Glob", tempfile.gettempdir(), "**/*.json"),
        ("Grep", "tests", "*"),
        ("Grep", "tests", "drill_*"),
        ("Grep", ".claude/hooks", "guard_*"),
        ("Grep", ".", "**/*.json"),
        ("Grep", None, "**/*.{py,md}"),
        ("Grep", None, "src/*.py"),
        ("Grep", None, "!*.md"),
        ("Grep", parent, "*.py"),
    ):
        tool_input = call(tool_name, path, glob)
        ok &= expect(f"passes: {tool_name} {glob} in {path}", not denied(tool_input, tool_name))
    for tool_name, path, glob in (
        ("Glob", ".", "**/*.json"),
        ("Glob", None, PROTECTED + "/*"),
        ("Glob", None, "{tests," + PROTECTED + "}/*"),
        ("Glob", "tests", "../" + PROTECTED + "/*"),
        ("Glob", "tests", "**/../../" + PROTECTED + "/*"),
        ("Glob", "tests", str(REPO_ROOT / PROTECTED / "*")),
        ("Glob", tempfile.gettempdir(), str(REPO_ROOT / PROTECTED / "*")),
        ("Glob", None, "[^a]" + PROTECTED[1:] + "/*"),
        ("Glob", " " + PROTECTED, "*.json"),
        ("Glob", "tests", "{a,b}" * 12),
        ("Grep", None, "*"),
        ("Grep", None, "a*"),
        ("Grep", None, PROTECTED + "/*.json"),
        ("Grep", None, "/" + PROTECTED + " *.json"),
        ("Grep", None, PROTECTED + "/**"),
        ("Grep", None, "[^a]" + PROTECTED[1:] + " *.json"),
        ("Grep", "tests", "../" + PROTECTED + "/*.json"),
        ("Grep", "tests", "*.py ../" + PROTECTED + "/*.csv"),
        ("Grep", parent, REPO_ROOT.name + "/**"),
        ("Grep", parent, "*"),
        ("Grep", ".claude", "**"),
        ("Grep", ".claude/worktrees", "*"),
        ("Grep", "\ufeff" + PROTECTED, "*"),
    ):
        tool_input = call(tool_name, path, glob)
        ok &= expect(f"denied: {tool_name} {glob!a} in {path!a}", denied(tool_input, tool_name))
    original = guard_private_paths.PROTECTED_SUFFIXES
    guard_private_paths.PROTECTED_SUFFIXES = (".pdf",)
    try:
        for glob in ("*.pdf", "*.pd?", "*.{md,pdf}", "*.p*"):
            tool_input = call("Grep", "tests", glob)
            ok &= expect(f"a closed file type, denied: Grep {glob}", denied(tool_input, "Grep"))
        ok &= expect("  *.md passes", not denied(call("Grep", "tests", "*.md"), "Grep"))
    finally:
        guard_private_paths.PROTECTED_SUFFIXES = original
    return ok


def call(tool_name, path, glob):
    tool_input = {"pattern": glob} if tool_name == "Glob" else {"pattern": "x", "glob": glob}
    if path is not None:
        tool_input["path"] = path
    return tool_input


def drill_windows_spellings():
    print("9. other Windows spellings of a private path (checked on Windows only)")
    ok = True
    if os.name != "nt":
        print("  --   skipped: not Windows")
        return ok
    root = str(REPO_ROOT)
    for closed in (PROTECTED + "\\a.json",):
        for path in (
            "\\\\?\\" + root + "\\" + closed,
            "\\\\localhost\\" + root[0] + "$" + root[2:] + "\\" + closed,
            "/" + root[0].lower() + root[2:].replace("\\", "/") + "/" + closed.replace("\\", "/"),
            closed.replace("\\", " \\"),
            closed.replace("\\", ".\\"),
            closed + "::$DATA",
            "\ufeff" + root + "\\" + closed,
        ):
            ok &= expect(f"denied: {path!a}", denied({"file_path": path}))
    return ok


def drill_other_checkouts_and_links():
    print("10. the private folder of another worktree, and one that is a link to elsewhere")
    ok = True
    original = guard_private_paths.REPO_ROOT
    with tempfile.TemporaryDirectory() as folder:
        top = Path(os.path.realpath(folder))
        git = ["git", "-C", str(top / "one"), "-c", "user.name=x", "-c", "user.email=x@example.com"]
        subprocess.run(["git", "init", "-q", str(top / "one")], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run([*git, "worktree", "add", "-q", str(top / "two")], check=True)
        subprocess.run(["git", "init", "-q", str(top / "alien")], check=True)
        (top / "store").mkdir()
        link = top / "one" / PROTECTED
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(top / "store"), str(link))
        else:
            link.symlink_to(top / "store", target_is_directory=True)
        try:
            for here, there in (("one", "two"), ("two", "one")):
                guard_private_paths.REPO_ROOT = top / here
                ok &= expect(
                    f"denied from {here}: {there}/{PROTECTED}/a.json",
                    denied({"file_path": str(top / there / PROTECTED / "a.json")}),
                )
                ok &= expect(
                    f"passes from {here}: {there}/src/a.py",
                    not denied({"file_path": str(top / there / "src" / "a.py")}),
                )
                ok &= expect(
                    f"passes from {here}: another repo",
                    not denied({"file_path": str(top / "alien" / PROTECTED / "a.json")}),
                )
            guard_private_paths.REPO_ROOT = top / "one"
            ok &= expect("denied: a linked folder", denied({"file_path": str(link / "a.json")}))
            search = {"path": str(link), "pattern": "x"}
            ok &= expect("denied: Grep over it", denied(search, "Grep"))
        finally:
            guard_private_paths.REPO_ROOT = original
            if os.name == "nt":
                os.rmdir(link)
            else:
                link.unlink()
    return ok


def drill_advice_fits_the_tool():
    print("11. a deny gives advice that works for the tool that was denied, and only that")
    ok = True

    def reason(tool_input, tool_name):
        return guard_private_paths.decision(tool_input, tool_name)[1]

    said = reason({"pattern": "**/*.json"}, "Glob")
    ok &= expect("Glob: says to start in a folder", "start the pattern with a folder" in said)
    ok &= expect("Glob: does not promise a file type helps", "ends in a file type" not in said)
    for tool_input in ({"pattern": "tests/**/*.json"}, {"path": "tests", "pattern": "**/*.json"}):
        ok &= expect(f"Glob: the advice works: {tool_input}", not denied(tool_input, "Glob"))
    said = reason({"pattern": "x", "glob": "a*"}, "Grep")
    ok &= expect("Grep: says to end the glob in a file type", "ends in a file type" in said)
    ok &= expect("Grep: the advice works", not denied({"pattern": "x", "glob": "*.json"}, "Grep"))
    said = reason({"file_path": PROTECTED + "/a.json"}, "Read")
    ok &= expect("Read: no search advice", "glob" not in said and "pattern" not in said)
    return ok


def main():
    passed = drill_protected_folders_denied()
    passed &= drill_outside_the_repo_passes()
    passed &= drill_code_and_other_folders_pass()
    passed &= drill_reaches_protected()
    passed &= drill_suffix_rule()
    passed &= drill_allowed_env()
    passed &= drill_hook_protocol()
    passed &= drill_globs()
    passed &= drill_windows_spellings()
    passed &= drill_other_checkouts_and_links()
    passed &= drill_advice_fits_the_tool()
    print("ALL PASSED" if passed else "FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    os.chdir(REPO_ROOT)
    sys.exit(main())
