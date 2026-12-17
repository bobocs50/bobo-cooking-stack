#!/usr/bin/env python3
"""fb_fake_gh.py - a stand-in for GitHub's gh, for the tests of fb_pull.py. It never talks to GitHub.

The tests put a program named gh in front of PATH that runs this file. It keeps its pull requests in $FAKE_GH_DIR/prs.json and
writes every call to $FAKE_GH_DIR/calls.jsonl. $FAKE_GH_ORIGIN is the bare repository that stands for the repository on GitHub:
a pull request can only be opened for a branch that is there, and headRefOid is the branch's commit there.
A file $FAKE_GH_DIR/logged-out makes `gh auth status` fail. A test changes prs.json itself to merge, close, comment or fail a check.

  auth status [--hostname H]
  pr list --repo R --head B --state open --json number,url
  pr create --repo R --base X --head B --title T --body-file F      prints the new URL
  pr view <url or number> [--repo R] --json <fields>
"""

import json
import os
import subprocess
import sys


def folder(*name):
    return os.path.join(os.environ["FAKE_GH_DIR"], *name)


def load():
    try:
        with open(folder("prs.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return []


def save(rows):
    with open(folder("prs.json"), "w", encoding="utf-8") as handle:
        json.dump(rows, handle, indent=1)


def option(args, name):
    return args[args.index(name) + 1] if name in args else None


def head_of(branch):
    done = subprocess.run(["git", "--git-dir", os.environ["FAKE_GH_ORIGIN"], "rev-parse", "-q", "--verify", "refs/heads/" + branch],
                          capture_output=True, encoding="utf-8")
    return done.stdout.strip() or None


def main(args):
    os.makedirs(folder(), exist_ok=True)
    with open(folder("calls.jsonl"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(args) + "\n")
    rows = load()
    if args[:2] == ["auth", "status"]:
        if os.path.exists(folder("logged-out")):
            sys.stderr.write("You are not logged into any GitHub hosts. To log in, run: gh auth login\n")
            return 1
        print("github.com\n  Logged in to github.com account someone (keyring)")
        return 0
    if args[:2] == ["pr", "list"]:
        head, state = option(args, "--head"), option(args, "--state")
        found = [{"number": row["number"], "url": row["url"]} for row in rows
                 if row["head"] == head and row["repo"] == option(args, "--repo") and (state != "open" or row["state"] == "OPEN")]
        print(json.dumps(found))
        return 0
    if args[:2] == ["pr", "create"]:
        head, repo = option(args, "--head"), option(args, "--repo")
        if not head_of(head):
            sys.stderr.write("pull request create failed: GraphQL: Head sha can't be blank, No commits between (createPullRequest)\n")
            return 1
        if any(row["head"] == head and row["state"] == "OPEN" for row in rows):
            sys.stderr.write("a pull request for branch \"%s\" already exists\n" % head)
            return 1
        with open(option(args, "--body-file"), encoding="utf-8") as handle:
            body = handle.read()
        number = 1 + max([row["number"] for row in rows], default=0)
        row = {"number": number, "url": "https://github.com/%s/pull/%d" % (repo, number), "repo": repo, "head": head,
               "base": option(args, "--base"), "title": option(args, "--title"), "body": body, "state": "OPEN", "extra": {}}
        save(rows + [row])
        print("Creating pull request for %s into %s in %s\n\n%s" % (head, row["base"], repo, row["url"]))
        return 0
    if args[:2] == ["pr", "view"]:
        which = args[2]
        row = next((row for row in rows if which in (row["url"], str(row["number"]))), None)
        if row is None:
            sys.stderr.write("GraphQL: Could not resolve to a PullRequest with the number of %s.\n" % which)
            return 1
        fields = dict({"number": row["number"], "url": row["url"], "state": row["state"], "headRefOid": head_of(row["head"]) or "",
                       "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "statusCheckRollup": [], "reviewDecision": "",
                       "comments": []}, **row["extra"])
        print(json.dumps({key: fields.get(key) for key in option(args, "--json").split(",")}))
        return 0
    sys.stderr.write("fb_fake_gh.py does not know: %s\n" % " ".join(args))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
