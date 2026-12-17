#!/usr/bin/env python3
"""test_fc_sweep.py - offline checks for fc_sweep.py. Run: python test_fc_sweep.py

Builds throwaway git repositories with worktrees in a temp folder: what is landed, clean and ours goes;
everything else stays with its reason, and a second sweep changes nothing.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_sweep  # noqa: E402
from test_fc_land import FAILED, branch_with_worktree, check, commit, exists_branch, g, new_repo, setup_state, snapshot, write  # noqa: E402

SCRIPT = os.path.join(HERE, "fc_sweep.py")


def task(slug, state, worktree=None):
    return [slug, "ship", "one", worktree or "../repo-fc-" + slug, "fc/" + slug, state, "2026-01-01 10:00", ""]


def merge(repo, branch):
    g(repo, "merge", "-q", "--no-edit", "--no-ff", branch)


def squash(repo, branch):
    g(repo, "merge", "-q", "--squash", branch)
    g(repo, "commit", "-q", "-m", "squash " + branch)


def stays(record, path):
    for one in record["stays"]:
        if os.path.realpath(one["path"]) == os.path.realpath(path):
            return one["why"]
    return None


def removed(record, path):
    return any(os.path.realpath(one["path"]) == os.path.realpath(path) for one in record["removed"])


def test_sweep(tmp):
    print("-- a repo with finished and unfinished worktrees")
    repo = os.path.join(tmp, "a", "repo")
    os.makedirs(os.path.dirname(repo))
    new_repo(repo)
    other = os.path.join(tmp, "elsewhere")
    os.makedirs(other)
    held_folder = os.path.join(tmp, "held")
    os.makedirs(held_folder)
    temp_copy = os.path.join(tmp, "fb-land-abc123", "tree")
    os.makedirs(os.path.dirname(temp_copy))
    setup_state(repo, "local-only", [
        task("done", "landed"), task("sq", "landed"), task("dirty", "landed"), task("ahead", "landed"), task("open", "reported"),
        task("locked", "landed"), task("env", "landed"), task("cache", "landed"), task("here", "landed"),
        task("busy", "dropped", os.path.join(held_folder, "w"))])
    work = {}
    for slug in ("done", "sq", "dirty", "ahead", "open", "locked", "env", "cache", "here"):
        work[slug] = branch_with_worktree(repo, slug, [(slug + ".txt", slug + "\n")])
    work["fresh"] = branch_with_worktree(repo, "fresh", [])
    g(repo, "worktree", "add", "-q", os.path.join(held_folder, "w"), "-b", "fc/busy")
    work["busy"] = os.path.join(held_folder, "w")
    commit(work["busy"], "busy.txt", "busy\n", "busy")
    g(repo, "worktree", "add", "-q", os.path.join(other, "mine"), "-b", "user/mine")
    commit(os.path.join(other, "mine"), "mine.txt", "mine\n", "mine")
    for slug in ("done", "dirty", "ahead", "open", "locked", "env", "cache", "here", "busy"):
        merge(repo, "fc/" + slug)
    merge(repo, "user/mine")
    squash(repo, "fc/sq")
    commit(work["ahead"], "more.txt", "more\n", "not on the base")
    write(os.path.join(work["dirty"], "dirty.txt"), "changed\n")
    g(repo, "worktree", "lock", work["locked"])
    write(os.path.join(work["env"], ".gitignore"), ".env\n__pycache__/\n")
    g(work["env"], "add", ".gitignore")
    g(work["env"], "commit", "-q", "-m", "ignore")
    merge(repo, "fc/env")
    write(os.path.join(work["env"], ".env"), "SECRET=1\n")
    write(os.path.join(work["cache"], "__pycache__", "x.cpython-312.pyc"), "")
    write(os.path.join(work["cache"], ".pytest_cache", ".gitignore"), "*\n")
    detached_out = os.path.join(tmp, "a", "repo-fc-det")
    g(repo, "worktree", "add", "-q", "--detach", detached_out, "main")
    commit(detached_out, "det.txt", "det\n", "a commit only this detached worktree holds")
    detached_in = os.path.join(tmp, "a", "repo-fc-det2")
    g(repo, "worktree", "add", "-q", "--detach", detached_in, "main")
    g(repo, "worktree", "add", "-q", "--detach", temp_copy, "main")
    before = snapshot(repo)

    print("-- a dry run")
    record = fc_sweep.sweep(repo, dry_run=True, here=work["here"])
    check("a dry run changes nothing", snapshot(repo) == before and os.path.isdir(work["done"]), record["line"])
    check("a dry run names what would go", removed(record, work["done"]) and "would go" in record["line"], record["line"])

    print("-- held folder: read-only parent, as a program standing in it on Windows")
    os.chmod(held_folder, stat.S_IRUSR | stat.S_IXUSR)
    try:
        record = fc_sweep.sweep(repo, here=work["here"])
    finally:
        os.chmod(held_folder, stat.S_IRWXU)
    print("   " + record["line"])

    check("landed by a merge and clean: the worktree goes", removed(record, work["done"]) and not os.path.exists(work["done"]))
    check("and its branch goes with -d", not exists_branch(repo, "fc/done"))
    check("landed by a squash and clean: the worktree goes", removed(record, work["sq"]) and not os.path.exists(work["sq"]))
    check("but its branch stays (not fully in the base)", exists_branch(repo, "fc/sq") and "fc/sq" in record["line"], record["line"])
    check("only byte code and caches ignored or untracked: it goes", removed(record, work["cache"]) and not os.path.exists(work["cache"]))
    check("a detached worktree at a commit in the base goes", removed(record, detached_in))
    check("fb_land.py's left-over temporary tree goes", removed(record, temp_copy))
    check("changed files: it stays, unsaved files", (stays(record, work["dirty"]) or "").startswith("unsaved files"), str(stays(record, work["dirty"])))
    check("commits not in the base: it stays", stays(record, work["ahead"]) == "commits not in the base", str(stays(record, work["ahead"])))
    check("an open task: it stays", stays(record, work["open"]) == "open task open", str(stays(record, work["open"])))
    check("locked: it stays", stays(record, work["locked"]) == "locked", str(stays(record, work["locked"])))
    check("an ignored .env: it stays, named", ".env" in (stays(record, work["env"]) or "") and os.path.exists(os.path.join(work["env"], ".env")),
          str(stays(record, work["env"])))
    check("the caller's current folder: it stays", stays(record, work["here"]) == "the current folder", str(stays(record, work["here"])))
    check("a branch with no commit of its own: it stays", stays(record, work["fresh"]) == "nothing committed yet", str(stays(record, work["fresh"])))
    check("not ours, though landed and clean: it stays", stays(record, os.path.join(other, "mine")) == "not ours" and exists_branch(repo, "user/mine"))
    check("a detached commit outside the base: it stays", stays(record, detached_out) == "commits not in the base", str(stays(record, detached_out)))
    check("a folder a program holds: it stays, the next sweep tries again",
          "a program holds the folder" in (stays(record, work["busy"]) or "") and os.path.isfile(os.path.join(work["busy"], "busy.txt")),
          str(stays(record, work["busy"])))
    check("the line counts what went and says why the rest stays",
          record["line"].startswith("Worktrees: 5 removed") and "10 stay" in record["line"] and "1 open task" in record["line"] and "2 unsaved files" in record["line"] and "2 commits not in the base" in record["line"]
          and "1 a program holds the folder" in record["line"] and record["line"].endswith("1 not ours."), record["line"])
    for slug in ("dirty", "ahead", "open", "locked", "env", "here", "fresh"):
        check("fc/%s is still there" % slug, exists_branch(repo, "fc/" + slug))

    print("-- the next sweep")
    record = fc_sweep.sweep(repo, here=work["here"])
    check("the folder that was held goes now", removed(record, work["busy"]) and not os.path.exists(work["busy"]), record["line"])
    after = snapshot(repo)
    record = fc_sweep.sweep(repo, here=work["here"])
    check("a third sweep changes nothing", snapshot(repo) == after and record["removed"] == [], record["line"])
    check("and says so", record["line"].startswith("Worktrees: none to remove"), record["line"])

    print("-- the command line")
    proc = subprocess.run([sys.executable, SCRIPT, "--repo", repo], cwd=work["here"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = json.loads(proc.stdout.decode("utf-8"))
    check("exit 0 and one JSON line with the line", proc.returncode == 0 and out["line"].startswith("Worktrees:"), proc.stderr.decode()[-200:])
    proc = subprocess.run([sys.executable, SCRIPT, "--repo", os.path.join(tmp, "nothing")], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    check("no such folder: exit 2", proc.returncode == 2 and "error" in json.loads(proc.stdout.decode("utf-8")))
    failed = fc_sweep.safely(os.path.join(tmp, "nothing"))
    check("safely() turns a failure into a record with error and line", "error" in failed and failed["line"].startswith("Worktrees: not swept"), str(failed))


def test_no_crew(tmp):
    print("-- a project with no .firstclaude (boats only): --base, and fc/ worktrees beside the repo")
    repo = os.path.join(tmp, "b", "repo")
    os.makedirs(os.path.dirname(repo))
    new_repo(repo)
    work = branch_with_worktree(repo, "x", [("x.txt", "x\n")])
    merge(repo, "fc/x")
    try:
        fc_sweep.sweep(repo)
        check("without config.md and --base: refused", False)
    except fc_sweep.fc_land.LandError as error:
        check("without config.md and --base: refused, exit 4", error.code == 4, error.message)
    record = fc_sweep.sweep(repo, base="main", here=repo)
    check("with --base the landed fc/ worktree beside the repo goes", removed(record, work) and not exists_branch(repo, "fc/x"), record["line"])


def test_after_landing(tmp):
    print("-- fc_land.py check and cleanup sweep by themselves")
    import fc_land
    repo = os.path.join(tmp, "c", "repo")
    os.makedirs(os.path.dirname(repo))
    new_repo(repo)
    setup_state(repo, "local-only", [task("old", "landed"), task("new", "reported"), task("wip", "working")])
    old = branch_with_worktree(repo, "old", [("old.txt", "old\n")])
    new = branch_with_worktree(repo, "new", [("new.txt", "new\n")])
    wip = branch_with_worktree(repo, "wip", [("wip.txt", "wip\n")])
    merge(repo, "fc/old")
    merge(repo, "fc/new")
    proc = subprocess.run([sys.executable, os.path.join(HERE, "fc_land.py"), "check", "--repo", repo, "--slug", "new", "--no-gh"],
                          cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = json.loads(proc.stdout.decode("utf-8"))
    check("check: landed, exit 0, and the landed worktree of an earlier task is gone without a cleanup call",
          proc.returncode == 0 and removed(out.get("sweep", {"removed": []}), old) and not os.path.exists(old), str(out.get("sweep")))
    check("the task just checked is still an open task: its worktree stays until its row is landed",
          os.path.isdir(new) and stays(out.get("sweep", {"stays": []}), new) == "open task new", str(out.get("sweep")))
    check("the one line is in the record", out.get("sweep", {}).get("line", "").startswith("Worktrees: 1 removed"), str(out.get("sweep")))
    proc = subprocess.run([sys.executable, os.path.join(HERE, "fc_land.py"), "check", "--repo", repo, "--slug", "wip", "--no-gh"],
                          cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    check("a check that is not landed sweeps nothing", proc.returncode == 1 and "sweep" not in json.loads(proc.stdout.decode("utf-8")) and os.path.isdir(wip))

    print("-- a sweep that fails never fails the landing")
    original = fc_sweep.sweep

    def broken(*_args, **_options):
        raise RuntimeError("the disk is gone")
    fc_sweep.sweep = broken
    try:
        import io
        import contextlib
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = fc_land.main(["check", "--repo", repo, "--slug", "new", "--no-gh"])
        out = json.loads(printed.getvalue())
    finally:
        fc_sweep.sweep = original
    check("check stays landed, exit 0", code == 0 and out["landed"] is True, str(out))
    check("and its JSON line says the sweep failed", "the disk is gone" in out.get("sweep", {}).get("error", "") and out["sweep"]["line"].startswith("Worktrees: not swept"), str(out.get("sweep")))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        test_sweep(tmp)
        test_no_crew(tmp)
        test_after_landing(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
