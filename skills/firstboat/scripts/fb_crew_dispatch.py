#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fb_crew_dispatch.py - the rules file that picks model and effort per task (from bin/fm-bootstrap.sh crew_dispatch_validate and
the --harness, --model, --effort intake of bin/fm-spawn.sh).

  python fb_crew_dispatch.py check [--repo ROOT]    the rules that count for this project, one JSON line; exit 2 when invalid

The file is crew-dispatch.json: <repo>/.firstclaude/crew-dispatch.json when it is there, else <home>/config/crew-dispatch.json
(home: ~/.claude/firstboat, FIRSTBOAT_HOME). Its fields are those of firstmate's docs/configuration.md "Crew dispatch profiles";
the page is dispatch.md. A rule is a sentence, so no script matches it: firstboat does, by judgment, or the typed resolver does
when the user set it up (fb_dispatch_resolve.py).

choose() is what fb_task.py add and fc_brief.py new ask when --model is not given. The order, as in firstmate: the model named for
this task, then the best-fit rule, then the file's default, then firstboat's own default (sonnet for a ship, opus for a scout).
  no file, or a file with no rules and no default    firstboat's own default
  no rules, a default                                the default
  --rule N, --rule default                           that rule's profile, that firstboat judged to fit
  rules, and the resolver says clear                 its profile
  rules, anything else                               refused, with the rules: name --rule or --model (the consultation backstop,
                                                     so the rules are never silently skipped)
A crewmate is a Claude, started by the alias sonnet, opus or fable: of a list of profiles, the first with the harness claude counts.

Python 3, standard library only.
"""

import argparse
import json
import os
import sys

import fb_common
from fb_common import BAD_INPUT, REFUSED, FirstboatError
from fb_dispatch_lib import fm_control_harnesses, number, provider_id

NAME = "crew-dispatch.json"
MODELS = ("sonnet", "opus", "fable")                     # the aliases `claude --model` takes (claude --help)
EFFORTS = ("low", "medium", "high", "xhigh", "max")      # the levels `claude --effort` takes (claude --help)
PROVIDER_WORDS = "provider must match ^[a-z0-9]+(-[a-z0-9]+)*\\z when present"
UNTYPED_HARNESSES = [name for name in fm_control_harnesses() if name != "gemini"]
EFFORTS_OF = {"claude": EFFORTS, "grok": EFFORTS[:3], "agy": EFFORTS[:3], "kiro": EFFORTS, "pi": EFFORTS, "pi-signed": EFFORTS,
              "omp": EFFORTS, "muse": EFFORTS, "rovo": ("low", "medium", "high", "max"), "opencode": (), "kimi": (), "cursor": ()}


# ---------------------------------------------------------------- crew_dispatch_validate

def effort_ok(harness, model, effort):
    if effort is None:
        return True
    if not isinstance(effort, str):
        return False
    if effort == "ultra":
        return harness in ("pi", "pi-signed") and isinstance(model, str) and model.startswith("codex-native/") and len(model) > 13
    if harness == "codex":
        return effort in EFFORTS[:4] or effort == "max" and model == "gpt-5.6-luna"
    return effort in EFFORTS_OF[harness] if harness in EFFORTS_OF else True


def profiles(value):
    return value if isinstance(value, list) else [value] if isinstance(value, dict) else []


def text_ok(value):
    return isinstance(value, str) and value != ""


def floor_bad(floor, need_provider):
    if not isinstance(floor, dict) or not text_ok(floor.get("scope")) or not number(floor.get("min_percent")):
        return True
    if not 0 <= floor["min_percent"] <= 100:
        return True
    return not provider_id(floor.get("provider")) if need_provider else "provider" in floor


def profiles_problem(items, label, typed):
    """What is wrong with the profiles of `use` or `default`, or ""."""
    if any(not isinstance(one, dict) for one in items):
        return "each %s profile must be an object" % label
    if any(not text_ok(one.get("harness")) for one in items):
        return "each %s profile needs harness" % label
    if any(key in one and not text_ok(one[key]) for one in items for key in ("model", "effort")) or (
            typed and any("provider" in one and not provider_id(one["provider"]) for one in items)):
        return "%s profile model and effort must be non-empty strings%s" % (label, ", and " + PROVIDER_WORDS if typed else " when present")
    if typed and any("quota_scope" in one and not text_ok(one["quota_scope"]) for one in items):
        return "%s profile quota_scope must be a non-empty string when present" % label
    if typed and any("floor" in one and floor_bad(one["floor"], False) for one in items):
        return "%s profile floor needs scope and min_percent 0..100" % label
    return ""


def crew_dispatch_problem(cfg, typed=False):
    """What is wrong with a rules file, or "". typed: the fields that only the typed resolver applies are checked too."""
    if not isinstance(cfg, dict):
        return "top-level value must be an object"
    if "preferred_provider" in cfg and not provider_id(cfg["preferred_provider"]):
        return "preferred_provider must be a lowercase provider ID (for example codex)"
    rules = cfg.get("rules", [])
    if not isinstance(rules, list):
        return "rules must be an array"
    if any(not isinstance(rule, dict) for rule in rules):
        return "each rule must be an object"
    if any(not text_ok(rule.get("when")) for rule in rules):
        return "each rule needs non-empty when"
    if any(not isinstance(rule.get("use"), (dict, list)) for rule in rules):
        return "each rule needs use"
    if any(rule["use"] == [] for rule in rules):
        return "each rule needs at least one use profile"
    use = [one for rule in rules for one in profiles(rule["use"])]
    problem = profiles_problem(use, "use", typed)
    if problem:
        return problem
    if typed:
        if any("approval" in rule and rule["approval"] != "captain" for rule in rules):
            return 'approval must be "captain" when present'
        if any("floor" in rule and floor_bad(rule["floor"], True) for rule in rules):
            return "rule floor needs scope, min_percent 0..100, and provider matching ^[a-z0-9]+(-[a-z0-9]+)*\\z"
        if any("min_confidence" in rule and not (number(rule["min_confidence"]) and 0 <= rule["min_confidence"] <= 1) for rule in rules):
            return "min_confidence must be a number from 0 through 1 when present"
    if any("select" in rule and not text_ok(rule["select"]) for rule in rules):
        return "select must be a non-empty string"
    unknown = sorted({rule["select"] for rule in rules if rule.get("select", "quota-balanced") != "quota-balanced"})
    if unknown:
        return "unknown select: " + ", ".join(unknown)
    if "shared_quota" in cfg and not isinstance(cfg["shared_quota"], bool):
        return "shared_quota must be true or false when present"
    if "default" in cfg:
        if not isinstance(cfg["default"], (dict, list)):
            return "default must be a profile object or non-empty profile array"
        if cfg["default"] == []:
            return "default needs at least one profile"
        problem = profiles_problem(profiles(cfg["default"]), "default", typed)
        if problem:
            return problem
    every = use + profiles(cfg.get("default"))
    verified = fm_control_harnesses() if typed else UNTYPED_HARNESSES
    bad = sorted({one["harness"] for one in every} - set(verified))
    if bad:
        return "unverified harness: " + ", ".join(bad)
    bad = sorted({"%s:%s" % (one["harness"], one["effort"]) for one in every
                  if not effort_ok(one["harness"], one.get("model"), one.get("effort"))})
    return "invalid effort: " + ", ".join(bad) if bad else ""


# ---------------------------------------------------------------- the file

def config_dir():
    return os.path.join(fb_common.home(), "config")


def rules_path(repo=None):
    """The rules file that counts: the project's own, else the home's. None for none."""
    for path in ([os.path.join(repo, ".firstclaude", NAME)] if repo else []) + [os.path.join(config_dir(), NAME)]:
        if os.path.lexists(path):
            return path
    return None


def load_rules(path, typed=False):
    """The rules file, checked. A malformed one is an error to be corrected, never selected around."""
    try:
        cfg = json.loads(fb_common.read_text(path))
    except ValueError:
        raise FirstboatError(BAD_INPUT, "CREW_DISPATCH: invalid %s - malformed JSON" % path)
    except OSError as error:
        raise FirstboatError(BAD_INPUT, "CREW_DISPATCH: cannot read %s: %s" % (path, error.strerror or error))
    problem = crew_dispatch_problem(cfg, typed)
    if problem:
        raise FirstboatError(BAD_INPUT, "CREW_DISPATCH: invalid %s - %s" % (path, problem))
    return cfg


def profile_words(profile):
    words = profile["harness"]
    if profile.get("model") or profile.get("effort"):
        words += "/" + (profile.get("model") or "default")
    return words + ("/" + profile["effort"] if profile.get("effort") else "")


def rule_rows(cfg):
    """The rules for firstboat's judgment: the number --rule takes, the condition, the profiles and what else the rule says."""
    rows = [dict({"rule": str(at), "when": rule["when"], "use": [profile_words(one) for one in profiles(rule["use"])]},
                 **{key: rule[key] for key in ("why", "approval") if key in rule}) for at, rule in enumerate(cfg.get("rules", []), 1)]
    if "default" in cfg:
        rows.append({"rule": "default", "when": "No listed rule applies to this task.", "use": [profile_words(one) for one in profiles(cfg["default"])]})
    return rows


# ---------------------------------------------------------------- the choice

def claude_profile(items, where):
    """{"model", "effort"} of the first profile a crewmate can start on."""
    mine = [one for one in items if one["harness"] == "claude"]
    if not mine:
        raise FirstboatError(REFUSED, "%s names no profile with the harness claude, and a crewmate is a Claude: name --model" % where)
    model = mine[0].get("model")
    if model is not None and model not in MODELS:
        raise FirstboatError(REFUSED, "%s names the model %s; a crewmate starts on %s: correct the file or name --model"
                             % (where, model, ", ".join(MODELS)))
    return {"model": model, "effort": mine[0].get("effort")}


def choose(kind, project, repo, brief, model=None, effort=None, rule=None):
    """{"model", "effort", "dispatch"} for a new task; dispatch says where they come from. brief() gives the brief's text, read only
    when the resolver needs it. Refusals are FirstboatError."""
    own = "opus" if kind == "scout" else "sonnet"
    if model is not None:
        if rule is not None:
            raise FirstboatError(BAD_INPUT, "--model and --rule: one of them; a named model wins over every rule")
        return {"model": model, "effort": effort, "dispatch": "named"}
    path = rules_path(repo)
    if path is None:
        if rule is not None:
            raise FirstboatError(BAD_INPUT, "--rule: there is no rules file (%s)" % os.path.join(config_dir(), NAME))
        return {"model": own, "effort": effort, "dispatch": "firstboat's default"}
    import fb_dispatch_resolve    # here, not above: it reads this module
    cfg = load_rules(path, fb_dispatch_resolve.typed_active())
    rules, default = cfg.get("rules", []), profiles(cfg.get("default"))
    if rule is None and rules:
        found, source = resolved(cfg, path, project, repo, brief())
    elif rule is None or rule == "default":
        source = "default"
        found = claude_profile(default, "the default of " + path) if default else {}
    elif rule.isascii() and rule.isdigit() and 1 <= int(rule) <= len(rules):
        source = "rule " + str(int(rule))
        found = claude_profile(profiles(rules[int(rule) - 1]["use"]), "%s of %s" % (source, path))
    else:
        raise FirstboatError(BAD_INPUT, "--rule %s: %s has the rules 1 to %d, and default" % (rule, path, len(rules)), rules=rule_rows(cfg))
    return {"model": found.get("model") or own, "effort": effort or found.get("effort"), "dispatch": "%s of %s" % (source, path)}


def resolved(cfg, path, project, repo, brief):
    """The resolver's clear answer; anything else is firstboat's to judge, with the rules in front of it."""
    import fb_dispatch_resolve
    result = fb_dispatch_resolve.resolve(brief, project, repo, (cfg, path))
    if result["status"] == "clear":
        source = "rule " + result["source"][len("rule_"):] if result["source"].startswith("rule_") else result["source"]
        return claude_profile([result["chosen"]["profile"]], "the resolver's choice, %s of %s," % (source, path)), source + ", by the resolver,"
    said = {"resolver": fb_dispatch_resolve.render(result)} if "rule" in result else {}
    raise FirstboatError(REFUSED, "%s is active: choose the rule that fits this task best and name it with --rule, or name --model "
                         "(so the rules are never silently skipped); the resolver: %s (%s)" % (path, result["status"], result["reason"]),
                         rules=rule_rows(cfg), **said)


def main(argv=None):
    import fb_dispatch_resolve
    parser = argparse.ArgumentParser(prog="fb_crew_dispatch.py", description="The rules file that picks model and effort per task.")
    part = parser.add_subparsers(dest="command", required=True).add_parser("check", help="the rules that count, or what is wrong with them")
    part.add_argument("--repo", help="the project's root (default: only the home's file)")
    args = parser.parse_args(argv)
    path = rules_path(args.repo)
    fb_common.emit({"ok": True, "file": path, "rules": rule_rows(load_rules(path, fb_dispatch_resolve.typed_active())) if path else []})
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
