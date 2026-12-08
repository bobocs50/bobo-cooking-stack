#!/usr/bin/env python3
"""fc_fill.py - how full a crewmate's session is, as its status line last recorded it.

  python fc_fill.py --name <crewmate> [--max-age 30]
      prints "<name> <percent>% <age> min" and exits 0;
      exits 3 with a one-line reason when there is no record, it cannot be read,
      or it is older than --max-age minutes, so a stale number is never used.
  python fc_fill.py [--repo <repo root>] [--max-age 30]
      prints a table of every crewmate in <repo>/.firstclaude/crew.md; exits 0,
      or 4 when crew.md or its Crew table is missing.

The records are <config dir>/firstclaude/fill/<name>.json, written by glendonize's
status line script (CLAUDE_CONFIG_DIR, else ~/.claude). A session without that
status line has none. Exit 2 is a usage error. Python 3, standard library only.
"""

import argparse
import datetime
import json
import os
import re
import sys

SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def read_fill(name, max_age):
    """Return (percent, age_minutes, None) for a fresh record, else (None, None, reason)."""
    if not SAFE_NAME.match(name or ""):
        return None, None, "not a crewmate name: %r" % name
    path = os.path.join(config_dir(), "firstclaude", "fill", name + ".json")
    if not os.path.isfile(path):
        return None, None, "no fill recorded for %s (its status line may not record it)" % name
    try:
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        used = record["used_percentage"]
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            raise ValueError("used_percentage is not a number")
        when = datetime.datetime.strptime(str(record["time"])[:19], "%Y-%m-%dT%H:%M:%S")
    except Exception as error:
        return None, None, "fill record for %s cannot be read: %s" % (name, str(error)[:80])
    age = max(0.0, (datetime.datetime.now() - when).total_seconds() / 60.0)
    if age > max_age:
        return None, None, "fill for %s is %d min old (max %d), too old to use" % (name, int(age), max_age)
    return used, age, None


def crew_names(repo):
    """Names in the Crew table of <repo>/.firstclaude/crew.md, or None when there is none."""
    try:
        with open(os.path.join(repo, ".firstclaude", "crew.md"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return None
    names = []
    in_crew = False
    found = False
    header = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if found:
                break
            in_crew = stripped.lstrip("#").strip().lower() == "crew"
            continue
        if not in_crew or not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            found = True
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        row = dict(zip(header, cells))
        if row.get("crewmate"):
            names.append(row["crewmate"])
    return names if found else None


def main():
    parser = argparse.ArgumentParser(description="A crewmate's context fill, from its status line record.")
    parser.add_argument("--name", help="the crewmate's session name")
    parser.add_argument("--repo", default=".", help="repo root holding .firstclaude/ (table mode)")
    parser.add_argument("--max-age", type=int, default=30, help="minutes after which a record is too old (default 30)")
    args = parser.parse_args()
    if args.max_age < 0:
        parser.error("--max-age must be 0 or more")
    if args.name is not None:
        used, age, reason = read_fill(args.name, args.max_age)
        if reason or used is None or age is None:
            print(reason)
            return 3
        print("%s %d%% %d min" % (args.name, int(round(used)), int(age)))
        return 0
    names = crew_names(args.repo)
    if names is None:
        print("no Crew table in %s" % os.path.join(args.repo, ".firstclaude", "crew.md"))
        return 4
    print("| Crewmate | Fill | Age |")
    print("|---|---|---|")
    for name in names:
        used, age, reason = read_fill(name, args.max_age)
        if reason or used is None or age is None:
            print("| %s | - | %s |" % (name, reason))
        else:
            print("| %s | %d%% | %d min |" % (name, int(round(used)), int(age)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
