#!/usr/bin/env python3
"""test_fc_land.py - offline checks for fc_land.py. Run: python test_fc_land.py

Builds throwaway git repositories in a temp folder, with and without a bare
repository as the remote. No network, no real gh: the pull request route is
tested with a small stand-in program and with gh missing.
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fc_land as fc  # noqa: E402

SCRIPT = os.path.join(HERE, "fc_land.py")
FAILED = []


def check(label, condition, detail=""):
    print("%s  %s%s" % ("ok  " if condition else "FAIL", label, ("  [%s]" % detail) if detail else ""))
    if not condition:
        FAILED.append(label)


def g(cwd, *args):
    out = subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(args),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if out.returncode != 0:
        raise RuntimeError("git %s failed in %s: %s" % (" ".join(args), cwd, out.stderr.decode("utf-8", "replace")))
    return out.stdout.decode("utf-8", "replace").strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def commit(cwd, name, text, message):
    write(os.path.join(cwd, name), text)
    g(cwd, "add", "--", name)
    g(cwd, "commit", "-q", "-m", message)
    return g(cwd, "rev-parse", "HEAD")


def setup_state(repo, mode, rows):
    """Write config.md and a crew.md in the full shape of SKILL.md step 1.7, and hide the folder."""
    write(os.path.join(repo, ".firstclaude", "config.md"),
          "# Config\n\n| Key | Value |\n|---|---|\n| mode | %s |\n| yolo | off |\n| branch-prefix | fc/ |\n| base | main |\n| merge-method | squash |\n" % mode)
    lines = ["# Crew", "", "First mate: mate [aa11]", "", "| Crewmate | Ref | Session ID | Opened | Chosen | Tasks done |", "|---|---|---|---|---|---|",
             "| one | bb22 | s-1 | user | 2026-01-01 10:00 | 0 |", "", "Launch up to 0", "", "# Tasks", "",
             "| Task | Kind | Crewmate | Worktree | Branch | State | Time | PR |", "|---|---|---|---|---|---|---|---|"]
    for row in rows:
        lines.append("| %s |" % " | ".join(row))
    lines += ["", "# Backlog", "", "| Item | Kind | From | Waits on |", "|---|---|---|---|", "| later thing | ship | user | - |", "",
              "# History", "", "## ff", "- 2026-01-01 10:01 sent to one", ""]
    write(os.path.join(repo, ".firstclaude", "crew.md"), "\n".join(lines))
    write(os.path.join(repo, ".git", "info", "exclude"), ".firstclaude/\n")


def new_repo(path):
    os.makedirs(path)
    g(path, "init", "-q", "-b", "main")
    g(path, "config", "core.autocrlf", "false")
    commit(path, "base.txt", "base\n", "base")


def branch_with_worktree(repo, slug, files):
    """Create fc/<slug> in its own worktree beside the repo, one commit per file."""
    work = repo + "-fc-" + slug
    g(repo, "worktree", "add", "-q", work, "-b", "fc/" + slug)
    for name, text in files:
        commit(work, name, text, "add " + name)
    return work


def row(slug, kind="ship", pr=""):
    if kind == "scout":
        return [slug, "scout", "one", "-", "-", "reported", "2026-01-01 10:00", ""]
    return [slug, "ship", "one", "../repo-fc-" + slug, "fc/" + slug, "reported", "2026-01-01 10:00", pr]


def exists_branch(repo, name):
    return subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", "refs/heads/" + name],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def snapshot(repo):
    return (g(repo, "for-each-ref", "--format=%(refname) %(objectname)"), g(repo, "worktree", "list", "--porcelain"), g(repo, "status", "--porcelain"))


def refused(label, code, call):
    try:
        call()
    except fc.LandError as error:
        check(label, error.code == code, "exit %d: %s" % (error.code, error.message[:70]))
        return
    check(label, False, "no refusal")


def step(out, name):
    for item in out["steps"]:
        if item["step"] == name:
            return item["result"]
    return None


def test_local(tmp):
    print("-- no remote, local-only")
    repo = os.path.join(tmp, "a", "repo")
    os.makedirs(os.path.dirname(repo))
    new_repo(repo)
    slugs = ["ff", "sq", "rb", "no", "dirty", "edit", "gone", "fresh"]
    setup_state(repo, "local-only", [row(s) for s in slugs if s != "gone"] + [row("gone"), row("look", kind="scout")])
    work = {}
    work["ff"] = branch_with_worktree(repo, "ff", [("ff.txt", "one\n")])
    work["sq"] = branch_with_worktree(repo, "sq", [("sq1.txt", "one\n"), ("sq2.txt", "two\n")])
    work["rb"] = branch_with_worktree(repo, "rb", [("rb1.txt", "one\n"), ("rb2.txt", "two\n")])
    work["no"] = branch_with_worktree(repo, "no", [("no.txt", "one\n")])
    work["dirty"] = branch_with_worktree(repo, "dirty", [("dirty.txt", "one\n")])
    work["edit"] = branch_with_worktree(repo, "edit", [("edit.txt", "one\n")])
    work["fresh"] = branch_with_worktree(repo, "fresh", [])

    print("-- crew.md and config.md")
    task = fc.load_task(repo, "ff")
    check("the row is found with Backlog and History after the Tasks table", task["branch"] == "fc/ff" and task["state"] == "reported" and fc.same_path(task["worktree"], work["ff"]), str(task))
    check("config gives base, mode and prefix", task["config"] == {"base": "main", "mode": "local-only", "prefix": "fc/"}, str(task["config"]))
    config_path = os.path.join(repo, ".firstclaude", "config.md")
    with open(config_path, encoding="utf-8") as fh:
        good_config = fh.read()
    write(config_path, good_config.replace("# Config\n\n", ""))
    try:
        fc.load_task(repo, "ff")
        check("a config.md without its # Config heading is refused", False, "no refusal")
    except fc.LandError as error:
        check("a config.md without its # Config heading: exit 4, and the message names the missing heading, not the base branch", error.code == fc.EXIT_NO_STATE and "# Config" in error.message and "names no base branch" not in error.message, error.message)
    write(config_path, good_config.replace("| base | main |\n", ""))
    try:
        fc.load_task(repo, "ff")
        check("a Config table without a base row is refused", False, "no refusal")
    except fc.LandError as error:
        check("a Config table that is there but has no base row still says so", error.code == fc.EXIT_NO_STATE and "names no base branch" in error.message, error.message)
    write(config_path, good_config)
    tables = fc.read_tables(os.path.join(repo, ".firstclaude", "crew.md"))
    check("the Crew, Tasks and Backlog tables are each read with their own rows", len(tables["tasks"]) == 9 and len(tables["crew"]) == 1 and len(tables["backlog"]) == 1, str(sorted(tables)))
    refused("a scout row is bad input (exit 2)", fc.EXIT_BAD_INPUT, lambda: fc.check(repo, "look"))
    refused("a slug with no row is exit 4", fc.EXIT_NO_STATE, lambda: fc.check(repo, "nobody"))
    refused("a bad slug is exit 2", fc.EXIT_BAD_INPUT, lambda: fc.check(repo, "../x"))
    refused("a slug ending in a line break is exit 2, not a lookup of that name", fc.EXIT_BAD_INPUT, lambda: fc.check(repo, "ff\n"))
    refused("a folder that is no repository is exit 2", fc.EXIT_BAD_INPUT, lambda: fc.check(tmp, "ff"))

    print("-- check")
    rec, _ = fc.check(repo, "no")
    check("a branch with its own commit is not landed", rec["landed"] is False and rec["rule"] is None, rec.get("why", ""))
    rec, _ = fc.check(repo, "gone")
    check("a branch that does not exist is not landed", rec["landed"] is False and "does not exist" in rec["why"], rec["why"])
    g(repo, "merge", "-q", "--ff-only", "fc/ff")
    rec, _ = fc.check(repo, "ff")
    check("fast-forward merge: landed by rule ancestor", rec["landed"] and rec["rule"] == "ancestor" and rec["on"] == "main", str(rec.get("rule")))
    commit(repo, "other.txt", "moved\n", "the base moves")
    g(repo, "merge", "-q", "--squash", "fc/sq")
    g(repo, "commit", "-q", "-m", "squash of sq")
    rec, _ = fc.check(repo, "sq")
    check("squash merge on a moved base: landed by rule patch-squash", rec["landed"] and rec["rule"] == "patch-squash", str(rec.get("why")))
    for sha in g(repo, "rev-list", "--reverse", "main..fc/rb").split():
        g(repo, "cherry-pick", sha)
    rec, _ = fc.check(repo, "rb")
    check("rebase merge: landed by rule patch-each", rec["landed"] and rec["rule"] == "patch-each", str(rec.get("why")))
    rec, _ = fc.check(repo, "no")
    check("the unlanded branch is still not landed after the base moved", rec["landed"] is False, rec.get("why", ""))
    commit(work["sq"], "sq3.txt", "late\n", "a commit after the squash")
    rec, _ = fc.check(repo, "sq")
    check("a commit added after the squash makes the branch not landed again", rec["landed"] is False, rec.get("why", ""))
    g(work["sq"], "reset", "-q", "--hard", "HEAD~1")
    rec, _ = fc.check(repo, "fresh")
    check("a branch with no commit of its own, behind a base that moved: not landed, no_commits, its own reason", rec["landed"] is False and rec.get("no_commits") is True and "no commit of its own" in rec.get("why", ""), str(rec))
    before = snapshot(repo)
    out, code = fc.cleanup(repo, "fresh")
    check("cleanup of it is refused (exit 3): nothing to land is not landed", code == fc.EXIT_REFUSED and out["steps"] == [] and out.get("refused", "").startswith("nothing to land"), str(out))
    check("its branch and worktree are still there", exists_branch(repo, "fc/fresh") and os.path.isdir(work["fresh"]) and snapshot(repo) == before)

    print("-- cleanup refusals")
    before = snapshot(repo)
    out, code = fc.cleanup(repo, "no")
    check("cleanup of an unlanded task is refused (exit 3) and names no step", code == fc.EXIT_REFUSED and out["steps"] == [] and "not landed" in out["refused"], out.get("refused", ""))
    check("the unmerged branch and its worktree are still there", exists_branch(repo, "fc/no") and os.path.isdir(work["no"]) and snapshot(repo) == before)

    for sha in g(repo, "rev-list", "--reverse", "main..fc/dirty").split():
        g(repo, "cherry-pick", sha)
    for sha in g(repo, "rev-list", "--reverse", "main..fc/edit").split():
        g(repo, "cherry-pick", sha)
    write(os.path.join(work["dirty"], "scratch.txt"), "not committed\n")
    write(os.path.join(work["edit"], "edit.txt"), "changed after the landing\n")
    before = snapshot(repo)
    out, code = fc.cleanup(repo, "dirty")
    check("landed, but an untracked file in the worktree: refused (exit 3)", code == fc.EXIT_REFUSED and step(out, "worktree") == "refused" and out["steps"][0].get("files") == ["scratch.txt"], str(out.get("steps")))
    check("the dirty worktree, its file and its branch are untouched", os.path.isfile(os.path.join(work["dirty"], "scratch.txt")) and exists_branch(repo, "fc/dirty") and snapshot(repo) == before)
    out, code = fc.cleanup(repo, "edit")
    check("landed, but a changed tracked file in the worktree: refused (exit 3)", code == fc.EXIT_REFUSED and step(out, "worktree") == "refused" and out["steps"][0].get("files") == ["edit.txt"] and exists_branch(repo, "fc/edit") and os.path.isdir(work["edit"]), str(out.get("steps")))

    print("-- cleanup never deletes the only copy of work")
    write(os.path.join(work["ff"], "new.txt"), "never committed\n")
    g(repo, "config", "status.showUntrackedFiles", "no")
    out, code = fc.cleanup(repo, "ff")
    g(repo, "config", "--unset", "status.showUntrackedFiles")
    check("a new file is seen although the git config hides untracked files: refused (exit 3), the file stays", code == fc.EXIT_REFUSED and step(out, "worktree") == "refused" and os.path.isfile(os.path.join(work["ff"], "new.txt")), str(out.get("steps")))
    if not os.path.isdir(work["ff"]):
        return
    os.remove(os.path.join(work["ff"], "new.txt"))
    g(work["ff"], "checkout", "-q", "--detach")
    stray = commit(work["ff"], "stray.txt", "on no branch\n", "a commit outside the task's branch")
    for dry in (True, False):
        out, code = fc.cleanup(repo, "ff", dry_run=dry)
        check("a commit outside the task's branch: refused (exit 3), worktree and branch stay, dry run %s" % dry, code == fc.EXIT_REFUSED and step(out, "worktree") == "refused" and stray[:12] in out["steps"][0]["detail"] and os.path.isdir(work["ff"]) and exists_branch(repo, "fc/ff"), str(out.get("steps")))
    if not os.path.isdir(work["ff"]):
        return
    g(work["ff"], "checkout", "-q", "fc/ff")

    print("-- cleanup")
    before = snapshot(repo)
    cache = os.path.join(work["ff"], "__pycache__")
    write(os.path.join(cache, "ff.cpython-312.pyc"), "byte code of the proof run")
    write(os.path.join(work["ff"], "stray.pyc"), "byte code")
    write(os.path.join(cache, "notes.txt"), "work\n")
    out, code = fc.cleanup(repo, "ff")
    check("a __pycache__ folder that also holds a file of another kind: refused, nothing deleted", code == fc.EXIT_REFUSED and out["steps"][0].get("files") == ["__pycache__/notes.txt"] and len(os.listdir(cache)) == 2, str(out.get("steps")))
    os.remove(os.path.join(cache, "notes.txt"))
    out, code = fc.cleanup(repo, "ff", dry_run=True)
    check("byte code alone does not stop it: the dry run names it and deletes nothing", code == fc.EXIT_OK and sorted(out.get("byte_code", [])) == ["__pycache__/", "stray.pyc"] and os.path.isdir(cache), str(out))
    check("dry run of a landed task: exit 0, would remove and would delete", code == fc.EXIT_OK and step(out, "worktree") == "would remove" and step(out, "branch") == "would delete" and step(out, "remote-branch") == "none", str(out["steps"]))
    check("dry run changed nothing", snapshot(repo) == before and os.path.isdir(work["ff"]))
    out, code = fc.cleanup(repo, "ff")
    check("cleanup of the fast-forwarded task: worktree removed, branch deleted, exit 0", code == fc.EXIT_OK and step(out, "worktree") == "removed" and step(out, "branch") == "deleted" and not os.path.isdir(work["ff"]) and not exists_branch(repo, "fc/ff"), str(out["steps"]))

    before_sq = g(repo, "rev-parse", "fc/sq")
    out, code = fc.cleanup(repo, "sq", dry_run=True)
    check("dry run of the squashed task says the branch would be kept (exit 6)", code == fc.EXIT_BRANCH_KEPT and step(out, "branch") == "would keep" and os.path.isdir(work["sq"]), str(out["steps"]))
    out, code = fc.cleanup(repo, "sq")
    check("cleanup of the squashed task: worktree removed, branch kept, exit 6", code == fc.EXIT_BRANCH_KEPT and step(out, "worktree") == "removed" and step(out, "branch") == "kept" and "not fully merged" in out["steps"][1]["detail"] and "needs_user" in out, str(out["steps"][1]))
    check("the squash-merged branch still exists at its commit", exists_branch(repo, "fc/sq") and g(repo, "rev-parse", "fc/sq") == before_sq)
    out, code = fc.cleanup(repo, "sq")
    check("a second cleanup finds the worktree gone and keeps the branch again", code == fc.EXIT_BRANCH_KEPT and step(out, "worktree") == "gone" and exists_branch(repo, "fc/sq"), str(out["steps"]))

    print("-- refresh without a remote")
    head = g(repo, "rev-parse", "main")
    out, code = fc.refresh(repo)
    check("no remote: nothing to do, exit 0", code == fc.EXIT_OK and out["refreshed"] is False and "no remote" in out["why"] and g(repo, "rev-parse", "main") == head, out.get("why", ""))

    print("-- command line")
    proc = subprocess.run([sys.executable, SCRIPT, "check", "--repo", repo, "--slug", "no", "--no-gh"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    lines = proc.stdout.decode("utf-8").strip().splitlines()
    check("check prints one JSON line and exits 1 for not landed", proc.returncode == 1 and len(lines) == 1 and json.loads(lines[0])["landed"] is False, str(proc.returncode))
    proc = subprocess.run([sys.executable, SCRIPT, "check", "--repo", repo, "--slug", "rb"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    check("check exits 0 for landed and names the rule", proc.returncode == 0 and json.loads(proc.stdout.decode("utf-8"))["rule"] == "patch-each")
    proc = subprocess.run([sys.executable, SCRIPT, "cleanup", "--repo", repo, "--slug", "nobody", "--dry-run"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    check("an unknown slug exits 4 with an error line", proc.returncode == 4 and "error" in json.loads(proc.stdout.decode("utf-8")))
    proc = subprocess.run([sys.executable, SCRIPT, "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    check("--help works", proc.returncode == 0 and b"cleanup" in proc.stdout)


def fake_gh(tmp, name, state, head):
    path = os.path.join(tmp, name + ".py")
    write(path, "import json\nprint(json.dumps({'state': %r, 'headRefOid': %r}))\n" % (state, head))
    return [sys.executable, path]


def test_remote(tmp):
    print("-- bare remote, direct-PR")
    root = os.path.join(tmp, "b")
    bare = os.path.join(root, "origin.git")
    os.makedirs(bare)
    g(bare, "init", "-q", "--bare", "-b", "main")
    seed = os.path.join(root, "seed")
    new_repo(seed)
    g(seed, "remote", "add", "origin", bare)
    g(seed, "push", "-q", "origin", "main")
    repo = os.path.join(root, "repo")
    g(root, "clone", "-q", bare, repo)
    g(repo, "config", "core.autocrlf", "false")
    url = "https://example.invalid/pull/1"
    setup_state(repo, "direct-PR", [row("pr", pr=url), row("mv"), row("un")])
    work = branch_with_worktree(repo, "pr", [("pr1.txt", "one\n"), ("pr2.txt", "two\n")])
    g(work, "push", "-q", "-u", "origin", "fc/pr")
    work_mv = branch_with_worktree(repo, "mv", [("mv.txt", "one\n")])
    g(work_mv, "push", "-q", "-u", "origin", "fc/mv")
    work_un = branch_with_worktree(repo, "un", [("un.txt", "one\n")])
    g(work_un, "push", "-q", "-u", "origin", "fc/un")
    tip = g(repo, "rev-parse", "fc/pr")

    # the "pull request" is squash-merged on the remote by someone else; fc/mv is merged
    # there too, and afterwards gets one more commit on the remote
    g(seed, "fetch", "-q", "origin")
    commit(seed, "elsewhere.txt", "x\n", "the base moves on the remote")
    g(seed, "merge", "-q", "--squash", "origin/fc/pr")
    g(seed, "commit", "-q", "-m", "squash of pr")
    g(seed, "merge", "-q", "--no-ff", "-m", "merge mv", "origin/fc/mv")
    g(seed, "push", "-q", "origin", "main")
    g(seed, "checkout", "-q", "-b", "fc/mv", "origin/fc/mv")
    commit(seed, "mv-late.txt", "late\n", "a late commit on the remote branch")
    g(seed, "push", "-q", "origin", "fc/mv")
    g(seed, "checkout", "-q", "main")

    print("-- the pull request route")
    real_which = fc.shutil.which
    fc.shutil.which = lambda name: None
    try:
        rec, _ = fc.check(repo, "pr")
    finally:
        fc.shutil.which = real_which
    check("no gh on PATH: the route is unknown and the task is not landed", rec["landed"] is False and rec["pr"] == "unknown" and "gh is not installed" in rec["why"], rec.get("why", ""))
    rec, _ = fc.check(repo, "pr", gh_override=[os.path.join(tmp, "no-such-program")])
    check("a gh that cannot run: unknown, not landed", rec["landed"] is False and rec["pr"] == "unknown", rec.get("why", ""))
    rec, _ = fc.check(repo, "pr", gh_override=fake_gh(tmp, "open", "OPEN", tip))
    check("an open pull request: not landed", rec["landed"] is False and rec["pr"] == "not-merged", rec.get("why", ""))
    rec, _ = fc.check(repo, "pr", gh_override=fake_gh(tmp, "other", "MERGED", "0" * 40))
    check("merged at another head than the local tip: not landed", rec["landed"] is False and rec["pr"] == "other-head", rec.get("why", ""))
    rec, _ = fc.check(repo, "pr", gh_override=fake_gh(tmp, "merged", "MERGED", tip))
    check("MERGED at the local tip: landed by rule pr-merged", rec["landed"] and rec["rule"] == "pr-merged", str(rec.get("rule")))
    rec, _ = fc.check(repo, "pr", use_gh=False)
    check("--no-gh: gh is not asked", rec["landed"] is False and rec["pr"] == "not asked", rec["pr"])

    print("-- refresh")
    old = g(repo, "rev-parse", "main")
    new = g(seed, "rev-parse", "main")
    write(os.path.join(repo, "base.txt"), "edited\n")
    out, code = fc.refresh(repo)
    check("a dirty main checkout: refused (exit 3), local base unchanged", code == fc.EXIT_REFUSED and out["refreshed"] is False and "changed or untracked" in out["refused"] and g(repo, "rev-parse", "main") == old, out.get("refused", ""))
    with open(os.path.join(repo, "base.txt"), encoding="utf-8") as fh:
        check("the edited file is still as it was left", fh.read() == "edited\n")
    g(repo, "checkout", "-q", "--", "base.txt")
    g(repo, "checkout", "-q", "-b", "side")
    out, code = fc.refresh(repo)
    check("the main checkout on another branch: refused (exit 3), local base unchanged", code == fc.EXIT_REFUSED and "not on main" in out["refused"] and g(repo, "rev-parse", "main") == old and g(repo, "branch", "--show-current") == "side", out.get("refused", ""))
    g(repo, "checkout", "-q", "main")
    rec, _ = fc.check(repo, "pr", use_gh=False)
    check("after the fetch the check sees the squash on origin/main, before any fast-forward", rec["landed"] and rec["rule"] == "patch-squash" and rec["on"] == "origin/main", str(rec.get("on")))
    out, code = fc.refresh(repo)
    check("clean and on the base: fast-forwarded to the remote tip", code == fc.EXIT_OK and out["refreshed"] is True and g(repo, "rev-parse", "main") == new and out["before"] == old and out["after"] == new, str(out))
    out, code = fc.refresh(repo)
    check("a second refresh has nothing to do", code == fc.EXIT_OK and out["refreshed"] is False and "already" in out["why"], out.get("why", ""))
    g(repo, "reset", "-q", "--hard", old)
    commit(repo, "local.txt", "local\n", "a local commit the remote does not have")
    diverged = g(repo, "rev-parse", "main")
    out, code = fc.refresh(repo)
    check("a base that diverged from the remote: refused, not merged or reset", code == fc.EXIT_REFUSED and "fast-forward" in out["refused"] and g(repo, "rev-parse", "main") == diverged, out.get("refused", ""))
    g(repo, "reset", "-q", "--hard", new)

    print("-- cleanup with a remote")
    out, code = fc.cleanup(repo, "un", use_gh=False)
    check("a pushed but unmerged branch: cleanup refused, nothing deleted here or on the remote", code == fc.EXIT_REFUSED and exists_branch(repo, "fc/un") and os.path.isdir(work_un) and "fc/un" in g(repo, "ls-remote", "--heads", "origin"), out.get("refused", ""))
    before = snapshot(repo)
    remote_before = g(repo, "ls-remote", "--heads", "origin")
    out, code = fc.cleanup(repo, "pr", dry_run=True, use_gh=False)
    check("dry run: would remove the worktree, would delete the remote branch, would keep the local one", step(out, "worktree") == "would remove" and step(out, "remote-branch") == "would delete" and step(out, "branch") == "would keep" and code == fc.EXIT_BRANCH_KEPT, str(out["steps"]))
    check("dry run changed nothing, here or on the remote", snapshot(repo) == before and g(repo, "ls-remote", "--heads", "origin") == remote_before and os.path.isdir(work))
    out, code = fc.cleanup(repo, "pr", use_gh=False)
    check("cleanup after a squash merge: worktree removed, remote branch deleted, local branch kept (exit 6)", code == fc.EXIT_BRANCH_KEPT and step(out, "worktree") == "removed" and step(out, "remote-branch") == "deleted" and step(out, "branch") == "kept", str(out["steps"]))
    check("the remote branch is gone, the local one is still at its commit", "fc/pr" not in g(repo, "ls-remote", "--heads", "origin") and g(repo, "rev-parse", "fc/pr") == tip and not os.path.isdir(work))

    out, code = fc.cleanup(repo, "mv", use_gh=False)
    check("a remote branch that moved past the checked commit is kept", step(out, "remote-branch") == "kept" and "fc/mv" in g(repo, "ls-remote", "--heads", "origin"), str(out["steps"]))
    check("its merged local branch and worktree are cleaned up (exit 0)", code == fc.EXIT_OK and step(out, "branch") == "deleted" and not exists_branch(repo, "fc/mv") and not os.path.isdir(work_mv), str(code))


def test_protected(tmp):
    print("-- cleanup never deletes the base, the checked-out branch or a branch outside the prefix")
    root = os.path.join(tmp, "c")
    bare = os.path.join(root, "origin.git")
    os.makedirs(bare)
    g(bare, "init", "-q", "--bare", "-b", "main")
    seed = os.path.join(root, "seed")
    new_repo(seed)
    g(seed, "remote", "add", "origin", bare)
    g(seed, "push", "-q", "origin", "main")
    repo = os.path.join(root, "repo")
    g(root, "clone", "-q", bare, repo)
    g(repo, "config", "core.autocrlf", "false")
    g(repo, "checkout", "-q", "-b", "feature/x")
    commit(repo, "odd.txt", "odd\n", "a branch outside the prefix")
    g(repo, "push", "-q", "-u", "origin", "feature/x")
    g(repo, "checkout", "-q", "main")
    g(repo, "merge", "-q", "--ff-only", "feature/x")
    g(repo, "checkout", "-q", "-b", "fc/cur")
    commit(repo, "cur.txt", "cur\n", "the branch the main checkout is on")
    g(repo, "push", "-q", "-u", "origin", "fc/cur")
    g(repo, "branch", "-f", "main", "fc/cur")
    g(repo, "push", "-q", "origin", "main")
    rows = [["oops", "ship", "one", "-", "main", "reported", "2026-01-01 10:00", ""],
            ["cur", "ship", "one", "-", "fc/cur", "reported", "2026-01-01 10:00", ""],
            ["odd", "ship", "one", "-", "feature/x", "reported", "2026-01-01 10:00", ""]]
    setup_state(repo, "direct-PR", rows)
    for slug, branch, what in (("oops", "main", "the base branch"), ("cur", "fc/cur", "the branch the main checkout is on"), ("odd", "feature/x", "a branch without the fc/ prefix")):
        before = snapshot(repo)
        remote_before = g(repo, "ls-remote", "--heads", "origin")
        out, code = fc.cleanup(repo, slug, dry_run=True, use_gh=False)
        check("dry run on %s: refused with exit 7, no step" % what, code == fc.EXIT_PROTECTED and out["steps"] == [] and "refused" in out, str(out))
        out, code = fc.cleanup(repo, slug, use_gh=False)
        check("cleanup on %s: refused with exit 7, no step" % what, code == fc.EXIT_PROTECTED and out["steps"] == [], str(out))
        check("%s is still there, here and on the remote" % branch, exists_branch(repo, branch) and snapshot(repo) == before and g(repo, "ls-remote", "--heads", "origin") == remote_before and "refs/heads/" + branch in remote_before)
    proc = subprocess.run([sys.executable, SCRIPT, "cleanup", "--repo", repo, "--slug", "oops", "--no-gh"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    check("the command line exits 7 for it", proc.returncode == 7 and "refused" in json.loads(proc.stdout.decode("utf-8")), str(proc.returncode))


def test_secondmate(tmp):
    print("-- a secondmate's home: nothing goes while the outcome has not reached the parent")
    import fc_mate_testing
    import fc_parent_channel
    bench = fc_mate_testing.Bench(os.path.join(tmp, "homes"))
    mate = bench.mate("ios")
    repo = os.path.join(mate, "projects", "app")
    os.environ["FIRSTBOAT_HOME"] = os.path.join(tmp, "no-boats")
    new_repo(repo)
    line = row("login")
    line[3], line[5] = "../app-fc-login", "landed"
    setup_state(repo, "local-only", [line])
    worktree = branch_with_worktree(repo, "login", [("login.txt", "x\n")])
    g(repo, "merge", "-q", "--no-edit", "--no-ff", "fc/login")
    status = os.path.join(bench.main, "state", "ios.status")
    os.makedirs(status)
    before = snapshot(repo)
    out, code = fc.cleanup(repo, "login")
    check("undelivered: cleanup refuses with firstmate's words", code == fc.EXIT_REFUSED and out["refused"].startswith(
        "login's final outcome has not reached the parent channel; retaining every durable task record"), out)
    check("nothing was removed", snapshot(repo) == before and os.path.isdir(worktree))
    import fc_clean
    import fc_sweep
    swept = fc_sweep.sweep(repo, here=tmp)
    check("the sweep leaves it too and says why", swept["removed"] == [] and "outcome not yet at the parent" in swept["line"], swept)
    g(repo, "update-ref", "refs/remotes/origin/main", "main")
    offered = fc_clean.old_worktrees(repo)[0]
    check("and fc_clean.py does not offer it", offered["suggested"] == [] and "parent channel" in offered["left"][0]["reason"], offered)
    out, code = fc.cleanup(repo, "login", dry_run=True)
    check("a dry run writes nothing and refuses nothing", code in (fc.EXIT_OK, fc.EXIT_BRANCH_KEPT) and os.listdir(status) == [], out)
    os.rmdir(status)
    out, code = fc.cleanup(repo, "login")
    check("the channel is back: cleanup delivers the line, then removes", code == fc.EXIT_OK and not os.path.isdir(worktree), out)
    lines = [fc_parent_channel.untimed(one) for one in fc_mate_testing.get(status).splitlines()]
    check("one line, once", len(lines) == 1 and "child login done: landed" in lines[0], lines)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        test_local(tmp)
        test_remote(tmp)
        test_protected(tmp)
        test_secondmate(tmp)
    print("\n%s" % ("FAILED: %d" % len(FAILED) if FAILED else "all checks passed"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
