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

fb_dispatch_resolve.py - resolve one concrete profile (harness, model, effort) from a task's brief with a model provider the user
chose, opt-in (from bin/fm-dispatch-resolve.sh).

  python fb_dispatch_resolve.py <brief-file> [--project <name>] [--repo <root>]
  python fb_dispatch_resolve.py --supports-credential-source <source>

fb_task.py add and fc_brief.py new call it by themselves when --model is not given and the rules file has rules.

Off unless the user set it up: it runs only when a provider key is in the environment or in <home>/.env, or its place is
declared (home: ~/.claude/firstboat). FM_DISPATCH_PROVIDER picks typesafe (the default, needs TYPESAFE_API_KEY), openrouter
(OPENROUTER_API_KEY), openai (OPENAI_API_KEY) or systemone (FM_DISPATCH_BASE_URL, FM_DISPATCH_API_KEY optional); all but
typesafe also need FM_DISPATCH_MODEL. TYPESAFE_BASE changes the address of typesafe. The environment wins over .env.
<home>/config/dispatch-credential-sources.json may say where a typesafe or openrouter key lives ({"typesafe": {"source":
"macos-keychain", "service": "<name>", "account": "<name>"}}); it never holds a key.

WHAT LEAVES THIS COMPUTER when it is on: one POST with the project's name, the brief's "The ask" and "Steps" (the whole brief when
it has neither), whether it is a scout, and every rule's `when`. Never the rest of the brief, the quota, `why`, `use` or an approval.
A line of <home>/config/dispatch-never-send or <repo>/.firstclaude/dispatch-never-send is a value that never leaves: when the
request holds it (any case, any whitespace), nothing is sent and the resolver is off for that task. So is a list that cannot be read.

After the answer, code alone decides: the confidence floor (0.6, or the rule's min_confidence on its own probability, falling to
the most probable other option that clears its floor), the rule's approval and floor, each profile's provider, quota_scope and
floor, preferred_provider, and the highest spendPriority in one `quota-axi --json` snapshot. "shared_quota": true in the rules
file makes no quota call and takes the first profile in the file's order.

Output (stdout): the block "dispatch-resolve:" with status clear, ambiguous, escalate or error, the evidence for every candidate,
and on clear "profile: --harness <h> [--model <m>] [--effort <e>]". Off is one line on stderr. All of these exit 0; every one but
clear means: choose by judgment. Exit 2: a usage or configuration error, to be corrected, never selected around. The probe
--supports-credential-source exits 1 for a source this computer cannot run; it reads no declaration and no key.

A key lives in this process only: never on a command line, in a file, a log, an error or the environment of a program it starts.

Python 3, standard library only.
"""

import argparse
import ipaddress
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import fb_common
import fb_crew_dispatch
import fb_dispatch_lib as lib
from fb_common import BAD_INPUT, FirstboatError
from fb_crew_dispatch import profiles

CONFIDENCE_FLOOR = 0.6
TS_MODEL = "jev-latest"
TS_BASE = "https://api.typesafe.ai"
OR_BASE = "https://openrouter.ai/api"
OA_BASE = "https://api.openai.com"
TIMEOUTS = {"typesafe": 5, "openrouter": 10, "systemone": 10, "openai": 10}
KEYS = {"typesafe": "TYPESAFE_API_KEY", "openrouter": "OPENROUTER_API_KEY", "openai": "OPENAI_API_KEY", "systemone": "FM_DISPATCH_API_KEY"}
DEFAULT_WHEN = "No listed rule applies to this task."
INSTRUCTIONS = ("Which ONE dispatch rule best fits `task` (read `task.brief` and `task.project`)? Each option is the rule's own matching "
                "condition; pick `default` when no rule's condition is met, including when a rule's own exemption text excludes this task.")
NOT_A_CHOICE = "response is not a rule Choice answer"


class Off(Exception):
    """The resolver is off for this task: nothing was sent."""


class Failed(Exception):
    """An API, network, response, quota-axi or credential source failure: decide without it."""


def die(message):
    raise FirstboatError(BAD_INPUT, message)


def setting(name):
    return os.environ.get(name) or lib.fmx_env_get(name, os.path.join(fb_common.home(), ".env"))


def clean_env():
    """The environment for a program this one starts: without any provider key."""
    return {key: value for key, value in os.environ.items() if key.upper() not in KEYS.values()}


# ---------------------------------------------------------------- opt-in gate

def cred_path():
    return os.path.join(fb_crew_dispatch.config_dir(), "dispatch-credential-sources.json")


def declared_sources():
    """The declaration of where keys live, checked; {} for none."""
    path = cred_path()
    if not os.path.lexists(path):
        return {}
    try:
        doc = json.loads(fb_common.read_text(path))
    except ValueError:
        die("malformed credential source declaration: %s - not JSON" % path)
    except OSError:
        die("credential source declaration not readable: " + path)
    problem = lib.fm_credsrc_check(doc, ("typesafe", "openrouter"))
    if problem:
        die("malformed credential source declaration: %s - %s" % (path, problem))
    return doc


def typed_active():
    """Whether the fields that only the resolver applies are checked too: a typesafe key, or a valid declaration of one. It
    never reads the key's source."""
    if setting("TYPESAFE_API_KEY"):
        return True
    try:
        return "typesafe" in declared_sources()
    except FirstboatError:
        return False


def select_key(provider):
    """The provider's key: the environment, else .env, else the source declared for it. With none of them the tool is off."""
    key = setting(KEYS[provider])
    entry = declared_sources().get(provider) if not key and provider in ("typesafe", "openrouter") else None
    if entry:
        source = "credential source %s declared for %s" % (entry["source"], provider)
        if not lib.fm_credsrc_supported(entry["source"]):
            raise Failed(source + " is not supported on this host; nothing sent")
        try:
            key = lib.fm_credsrc_read(entry, clean_env())
        except subprocess.TimeoutExpired:
            raise Failed(source + " did not answer in time; nothing sent")
        except OSError:
            key = ""
        if not key:
            raise Failed(source + " is unavailable; nothing sent")
    if not key and provider != "systemone":
        raise Off("%s absent from the environment and %s" % (KEYS[provider], os.path.join(fb_common.home(), ".env")))
    if re.search(r"[^\x21-\x7e]", key):
        raise Failed("the key for %s holds a character no key has; nothing sent" % provider)
    return key


def typesafe_base():
    """The address of typesafe. A rejected value is never shown: a misconfigured URL may hold a login."""
    base = setting("TYPESAFE_BASE")
    if not base:
        return TS_BASE
    found = re.fullmatch(r"https?://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::([0-9]+))?(/[^?#\s\\\[\]]*)?", base, re.I)
    good = found is not None and (found.group(2) is None or 1 <= int(found.group(2)) <= 65535)
    if good and found.group(1).startswith("["):
        try:
            ipaddress.IPv6Address(found.group(1)[1:-1])
        except ValueError:
            good = False
    if not good:
        die("TYPESAFE_BASE must be an http(s) URL with a host and no userinfo, query, fragment, whitespace, or brackets in its path")
    return base.rstrip("/")


def select_provider():
    """(provider, model, endpoint, key)"""
    provider, model = setting("FM_DISPATCH_PROVIDER"), setting("FM_DISPATCH_MODEL")
    if not provider:
        provider, model = "typesafe", TS_MODEL    # the implicit provider ignores FM_DISPATCH_MODEL
    if provider not in KEYS:
        die("unknown FM_DISPATCH_PROVIDER: %s (expected typesafe, openrouter, systemone, or openai)" % provider)
    if provider == "typesafe":
        model, endpoint = model or TS_MODEL, typesafe_base() + "/v1/systemone"
    elif not model:
        die("FM_DISPATCH_MODEL required when FM_DISPATCH_PROVIDER=" + provider)
    elif provider == "openrouter":
        endpoint = OR_BASE + "/alpha/decisions"
    elif provider == "openai":
        endpoint = OA_BASE + "/v1/decisions"
    else:
        base = setting("FM_DISPATCH_BASE_URL")
        if not base:
            die("FM_DISPATCH_BASE_URL required when FM_DISPATCH_PROVIDER=systemone")
        if not re.match(r"https?://.", base):
            die("FM_DISPATCH_BASE_URL must start with http:// or https://")
        endpoint = (base[:-1] if base.endswith("/") else base) + "/v1/systemone"
    return provider, model, endpoint, select_key(provider)


# ---------------------------------------------------------------- inputs

def check_rules(cfg, path):
    """What the resolver needs beyond fb_crew_dispatch's own check: no duplicate profiles, and a provider family for each."""
    lists = [("each rule must not contain duplicate harness, model, and effort profiles", profiles(rule["use"])) for rule in cfg.get("rules", [])]
    lists.append(("default must not contain duplicate harness, model, and effort profiles", profiles(cfg.get("default"))))
    for words, items in lists:
        keys = [(one["harness"], one.get("model"), one.get("effort")) for one in items]
        if len(keys) != len(set(keys)):
            die("malformed rules file: %s - %s" % (path, words))
    missing = []
    for where, items in [("use", profiles(rule["use"])) for rule in cfg.get("rules", [])] + [("default", profiles(cfg.get("default")))]:
        missing += ["%s profiles whose harness lacks one authoritative provider family require provider: %s" % (where, one["harness"])
                    for one in items if "provider" not in one and not lib.fm_quota_single_provider_for_harness(one["harness"])]
    if missing:
        die("malformed rules file: %s - %s" % (path, "; ".join(missing)))


def task_text(brief):
    """Only the task's own sections and a scout tag: the rest of a brief is the same for every task, and its safety language
    reads as high stakes. A brief with neither section goes whole."""
    sections = []
    for heading in ("## The ask (the owner's words)", "## The ask", "## Steps"):
        if lib.fm_brief_heading_present(brief, heading):
            sections.append("%s\n%s\n" % (heading, lib.fm_brief_heading_body(brief, heading)))
    if not sections:
        return brief
    kind = "Brief kind: scout (report only)\n\n" if re.search(r"^Kind: scout$", brief, re.M) else ""
    return kind + "\n".join(sections)


def build_body(provider, model, project, brief, rules):
    criteria = {"rule_%d" % at: rule["when"] for at, rule in enumerate(rules, 1)}
    criteria["default"] = DEFAULT_WHEN
    state = {"task": {"project": project, "brief": task_text(brief)}}
    if provider == "openai":    # its Decisions API takes text input and a named choices array
        return {"model": model, "input": json.dumps(state, ensure_ascii=False),
                "questions": [{"type": "choice", "name": "rule", "instructions": INSTRUCTIONS,
                               "choices": [{"value": key, "description": value} for key, value in criteria.items()]}]}
    return {"model": model, "state": state, "questions": {"rule": {"type": "choice", "instructions": INSTRUCTIONS, "criteria": criteria}}}


def strings_of(value):
    """Every string in the request, also those inside JSON text a string carries."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for one in value:
            yield from strings_of(one)
    elif isinstance(value, str):
        yield value
        try:
            inner = json.loads(value)
        except ValueError:
            return
        if inner != value:
            yield from strings_of(inner)


def squeeze(text):
    return re.sub(r"\s+", " ", text).casefold()


def never_send_check(endpoint, body, repo):
    texts = [squeeze(text) for text in [endpoint] + list(strings_of(body))]
    name = "dispatch-never-send"
    for path in [os.path.join(fb_crew_dispatch.config_dir(), name)] + ([os.path.join(repo, ".firstclaude", name)] if repo else []):
        if not os.path.lexists(path):
            continue
        try:
            if not os.path.isfile(path):
                raise OSError("no regular file")
            lines = fb_common.read_text(path).split("\n")
        except (OSError, UnicodeDecodeError):
            raise Off("%s is not a readable regular file; nothing sent" % path)
        for at, line in enumerate(lines, 1):
            value = squeeze(line).strip()
            if value and not value.startswith("#") and any(value in text for text in texts):
                raise Off("brief text matches %s line %d; nothing sent" % (path, at))


# ---------------------------------------------------------------- the one request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer like any other: the key and the task text go to the one address the user chose."""

    def redirect_request(self, *args, **kwargs):
        return None


def post(endpoint, body, key, timeout):
    """(HTTP status, answer) within timeout seconds in all; (0, b"") when nothing came."""
    headers = {"Content-Type": "application/json", "User-Agent": "dispatch-resolve"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8", "replace"), headers=headers, method="POST")
    got = []

    def call():
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=timeout) as answer:
                got.append((answer.status, answer.read()))
        except urllib.error.HTTPError as error:
            try:
                got.append((error.code, error.read()))
            except Exception:    # noqa: BLE001 - the status says enough
                got.append((error.code, b""))
        except Exception:    # noqa: BLE001 - no route, no TLS, a bad address: nothing came; the error's text could name the address
            got.append((0, b""))

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    worker.join(timeout)
    return got[0] if got else (0, b"")


def openai_answer(answer, model):
    """OpenAI's answer in the shape of the others. A refusal, a missing or duplicated rule answer or duplicated options is none."""
    answers = answer.get("answers") if isinstance(answer, dict) else None
    found = [one for one in answers if isinstance(one, dict) and one.get("name") == "rule"] if isinstance(answers, list) else []
    if len(found) != 1 or found[0].get("type") != "choice" or not isinstance(found[0].get("probabilities"), list):
        raise Failed(NOT_A_CHOICE)
    rows = found[0]["probabilities"]
    if not all(isinstance(row, dict) and isinstance(row.get("value"), str) for row in rows) or len({row["value"] for row in rows}) != len(rows):
        raise Failed(NOT_A_CHOICE)
    mapped = {"model": answer["model"] if isinstance(answer.get("model"), str) else model,
              "answers": {"rule": {"choice": found[0].get("choice"), "confidence": found[0].get("confidence"),
                                   "probabilities": {row["value"]: row.get("probability") for row in rows}}}}
    usage = answer.get("usage")
    if isinstance(usage, dict) and lib.number(usage.get("input_tokens")) and lib.number(usage.get("output_tokens")):
        mapped["usage"] = usage
    return mapped


def check_answer(answer, count):
    def share(value):
        return lib.number(value) and 0 <= value <= 1

    try:
        rule = answer["answers"]["rule"]
        chances = rule["probabilities"]
        good = (isinstance(rule["choice"], str) and share(rule["confidence"]) and isinstance(chances, dict)
                and set(chances) == {"rule_%d" % at for at in range(1, count + 1)} | {"default"}
                and all(map(share, chances.values())) and 0.99 <= sum(chances.values()) <= 1.01)
        if good and "usage" in answer:
            good = lib.number(answer["usage"]["input_tokens"]) and lib.number(answer["usage"]["output_tokens"])
    except (KeyError, TypeError):
        good = False
    if not good:
        raise Failed(NOT_A_CHOICE)
    return rule


def ask(provider, model, endpoint, key, body, count):
    """The provider's checked answer, with latency_ms."""
    start = time.monotonic()
    status, raw = post(endpoint, body, key, TIMEOUTS[provider])
    took = int((time.monotonic() - start) * 1000)
    if status != 200:
        words = "http %03d after %d ms" % (status, took)
        if provider == "typesafe":
            words += ": " + fb_common.scrub(" ".join(raw[:200].decode("utf-8", "replace").replace(key, "[key]").split()))
        raise Failed(words)
    try:
        answer = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise Failed(NOT_A_CHOICE)
    if provider == "openai":
        answer = openai_answer(answer, model)
    check_answer(answer, count)
    return dict(answer, latency_ms=took)


# ---------------------------------------------------------------- quota evidence

def read_quota():
    program = shutil.which("quota-axi")
    if not program:
        raise Failed("quota-axi not installed")
    try:
        done = subprocess.run([program, "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=60, env=clean_env())
    except (OSError, subprocess.TimeoutExpired):
        raise Failed("quota-axi --json failed")
    if done.returncode != 0:
        raise Failed("quota-axi --json failed")
    try:
        snapshot = json.loads(done.stdout.decode("utf-8"))
    except ValueError:
        snapshot = None
    if not lib.fm_quota_json_valid(snapshot):
        raise Failed("quota-axi --json returned an invalid snapshot")
    return snapshot


def runway(row):
    return (row.get("runway") or {}).get("status")


def left(row):
    return row.get("effectivePercentRemaining")


def priority(row):
    selection = row.get("selection")
    return selection.get("spendPriority") if isinstance(selection, dict) else None


def rows_of(row):
    return row["quotaSemantics"]["effectiveAvailability"] if row else []


def floor_state(floor, row):
    if floor is None:
        return "none"
    if row is None or row["quotaSemantics"]["status"] not in ("known", "partial"):
        return "unknown"
    matches = [one for one in rows_of(row) if one["scope"] == floor["scope"]]
    if not matches or any(one["status"] != "known" for one in matches):
        return "unknown"
    return "below" if any(left(one) < floor["min_percent"] for one in matches) else "ok"


def evaluate(profile, quota):
    """One candidate with its evidence: eligible or not, ranked by spendPriority or unranked, and why."""
    provider = profile.get("provider") or lib.fm_quota_single_provider_for_harness(profile["harness"])
    found = {"profile": profile, "provider": provider}
    if quota is None:
        return dict(found, eligible=True, shared=True)
    lane = lib.quota_lane(profile["harness"], profile.get("model"))
    row = lib.quota_row(quota, provider, lane)
    if row is None:
        there = any(one["provider"] == provider for one in quota["providers"])
        return dict(found, eligible=True, unranked=True, reason="provider %s has no quota row for account %s" % (provider, lane or "default")
                    if there else "provider %s not in the quota snapshot" % provider)
    model, scope = (profile.get("model") or "").rsplit("/", 1)[-1], profile.get("quota_scope")
    wanted = {"all_models", "all_products"} | ({"model:" + model, "product:" + model} if model else set()) | ({scope} if scope else set())
    rows = [one for one in rows_of(row) if one["scope"] in wanted]
    floor = profile.get("floor")
    state = floor_state(floor, row)
    floor_row = next((one for one in rows_of(row) if floor and one["scope"] == floor["scope"]), {})
    found["bounds"] = rows

    def verdict(at, reason=None, **more):
        return dict(found, scope=at.get("scope"), pct=left(at), runway=runway(at), reason=reason, **more)

    def unranked(at, reason):
        return verdict(at, reason, eligible=True, unranked=True)

    for one in rows:
        if runway(one) == "exhausted_now":
            return verdict(one, "runway exhausted_now at " + one["scope"], eligible=False)
    for one in rows:
        if one["status"] == "known" and left(one) <= 0:
            return verdict(one, "0% remaining at " + one["scope"], eligible=False)
    if state == "below":
        low = next(one for one in rows_of(row) if one["scope"] == floor["scope"] and left(one) < floor["min_percent"])
        return verdict(low, "profile floor %s below %s%%" % (floor["scope"], floor["min_percent"]), eligible=False)
    if row["quotaSemantics"]["status"] == "unknown":
        return unranked(rows[0] if rows else {}, "provider %s unmeasured (unknown)" % provider)
    if scope and all(one["scope"] != scope for one in rows):
        return unranked({"scope": scope}, "declared quota_scope %s has no quota row for provider %s: not rankable" % (scope, provider))
    if not rows:
        return unranked({}, "no applicable quota row for provider " + provider)
    if state == "unknown":
        return unranked(dict(floor_row, scope=floor["scope"]), "profile floor %s is unverifiable: not rankable" % floor["scope"])
    for one in rows:
        if one["status"] != "known":
            return unranked({"scope": one["scope"]}, "quota row %s unknown: not rankable" % one["scope"])
    for one in rows:
        if not lib.number(priority(one)):
            return unranked(one, "spendPriority missing or non-numeric at %s: not rankable" % one["scope"])
    limiting = min(rows, key=priority)
    return verdict(limiting, eligible=True, priority=priority(limiting))


# ---------------------------------------------------------------- resolution: declared gates, quota evidence, argmax

def rule_at(cfg, choice):
    found = re.fullmatch(r"rule_([1-9][0-9]*)", choice)
    rules = cfg.get("rules", [])
    return rules[int(found.group(1)) - 1] if found and int(found.group(1)) <= len(rules) else None


def pick_option(cfg, answer):
    """(the option that counts, a fallback line, a reason for ambiguous). Only a rule with its own min_confidence falls through to
    a runner-up, and a runner-up needs the support it would need as the pick."""
    picked, chances = answer["choice"], answer["probabilities"]

    def own_floor(choice):
        return (rule_at(cfg, choice) or {}).get("min_confidence")

    def floor(choice):
        return CONFIDENCE_FLOOR if own_floor(choice) is None else own_floor(choice)

    if own_floor(picked) is None:
        low = answer["confidence"] < CONFIDENCE_FLOOR
        return picked, None, "confidence %s below floor %s" % (answer["confidence"], CONFIDENCE_FLOOR) if low else None
    if chances[picked] >= floor(picked):
        return picked, None, None
    clear = sorted((key for key in chances if key != picked and chances[key] >= floor(key)), key=lambda key: -chances[key])
    below = "%s probability %s below its floor %s; " % (picked, chances[picked], floor(picked))
    if not clear:
        return picked, None, below + "no other option clears its own floor"
    if len(clear) > 1 and chances[clear[0]] == chances[clear[1]]:
        return picked, None, below + "runner-up tie"
    return clear[0], "%s (%s) probability %s clears its floor %s; %s probability %s is below its floor %s" % (
        clear[0], when_of(cfg, clear[0]), chances[clear[0]], floor(clear[0]), picked, chances[picked], floor(picked)), None


def when_of(cfg, choice):
    return (rule_at(cfg, choice) or {"when": DEFAULT_WHEN})["when"][:60]


def resolve_answer(cfg, response, quota):
    """The result: status, the evidence and, on clear, the chosen candidate. quota None: the shared-quota opt-out."""
    answer = response["answers"]["rule"]
    picked = answer["choice"]
    result = {"model": response.get("model"), "latency_ms": response["latency_ms"], "usage": response.get("usage") or {}, "rule": picked,
              "rule_when": when_of(cfg, picked), "confidence": answer["confidence"], "probabilities": answer["probabilities"], "candidates": []}
    if picked != "default" and rule_at(cfg, picked) is None:
        return dict(result, status="error", reason="rule %s is not in the rules file" % picked)
    choice, fallback, ambiguous = pick_option(cfg, answer)
    if fallback:
        result["fallback"] = fallback
    rule, default = rule_at(cfg, choice), profiles(cfg.get("default"))
    source, use, note, escalate = choice, profiles(rule["use"]) if rule else default, "rule matched" if rule else "no rule matched", None
    result["source"] = source
    if ambiguous:
        return dict(result, status="ambiguous", reason=ambiguous, candidates=[evaluate(one, quota) for one in use])
    if rule:
        floor = rule.get("floor")
        state = "none" if quota is None or floor is None else floor_state(floor, lib.quota_row(quota, floor["provider"], ""))
        if rule.get("approval") == "captain":
            escalate = "rule requires the captain's explicit approval before dispatch"
        elif state == "unknown":
            escalate = "rule %s floor %s/%s is unverifiable" % (choice, floor["provider"], floor["scope"])
        elif state == "below":
            source, use = "default", default
            note = "rule %s floor %s below %s%%: fall through to default" % (choice, floor["scope"], floor["min_percent"])
    if escalate:
        return dict(result, status="escalate", reason=escalate, candidates=[evaluate(one, quota) for one in use])
    result.update(source=source, note=note)
    if not use:
        return dict(result, status="escalate", reason="no profiles configured for " + source)
    candidates = [evaluate(one, quota) for one in use]
    result["candidates"] = candidates
    prefer, preferred = cfg.get("preferred_provider"), []
    if prefer is not None:
        family = [one for one in candidates if one["provider"] == prefer]
        preferred = [one for one in family if one["eligible"]]
        result["preferred_provider"] = "%s: %s" % (prefer, "not in matched profiles; preserve the selected rule" if not family else
                                                   "prefer eligible family candidates" if preferred else
                                                   "fall back; every matched family candidate is ineligible")
    eligible = [one for one in preferred or candidates if one["eligible"] and not one.get("unranked")]
    if not eligible:
        return dict(result, status="escalate", reason="no rankable eligible candidate" + (
            " in preferred provider %s; uncertainty does not authorize fallback" % prefer if preferred else ""))
    best = eligible[0] if quota is None else max(eligible, key=lambda one: one["priority"])
    if quota is not None and sum(one["priority"] == best["priority"] for one in eligible) > 1:
        return dict(result, status="escalate", reason="genuine spendPriority tie")
    unranked = [one for one in candidates if one.get("unranked")]
    if unranked:
        result["unranked_note"] = "%d eligible candidate(s) unranked (%s)" % (len(unranked), ", ".join(sorted({one["provider"] for one in unranked})))
    return dict(result, status="clear", chosen=best)


def flat(value):
    return "-" if value is None else re.sub(r"[\t\r\n]", " ", str(value))


def candidate_line(one):
    line = "  candidate: %s:%s  provider=%s" % (flat(one["profile"]["harness"]), flat(one["profile"].get("model")), flat(one["provider"]))
    if one.get("scope"):
        line += "  scope=%s  remaining=%s%%  spendPriority=%s  runway=%s" % tuple(map(flat, (one["scope"], one["pct"], one.get("priority"), one["runway"])))
    if len(one.get("bounds") or []) > 1:
        line += "  bounds=" + ",".join("%s:%s%%/%s" % (flat(row["scope"]), flat(left(row)), flat(runway(row) or row["status"])) for row in one["bounds"])
    if one.get("unranked"):
        return line + "  -> eligible, unranked: %s: disclosed uncertainty" % flat(one["reason"])
    if one.get("shared"):
        return line + "  -> eligible (quota ranking off: home declares a single shared quota)"
    return line + ("  -> eligible" if one["eligible"] else "  -> not eligible: " + flat(one["reason"]))


def render(result):
    """The block firstboat reads."""
    lines = ["dispatch-resolve:", "  status: " + result["status"]]
    if "rule" in result:
        usage = result["usage"]
        lines += ["  model: %s   latency_ms: %s   tokens: %s/%s" % tuple(map(flat, (
                      result["model"], result["latency_ms"], usage.get("input_tokens"), usage.get("output_tokens")))),
                  "  rule: %s (%s)   confidence: %s" % (flat(result["rule"]), flat(result["rule_when"]), flat(result["confidence"])),
                  "  probabilities: " + " ".join("%s=%s" % (flat(key), flat(value)) for key, value in result["probabilities"].items())]
    for key, word in (("fallback", "fallback"), ("reason", "reason"), ("note", "note"), ("preferred_provider", "preferred_provider"), ("unranked_note", "note")):
        if result.get(key):
            lines.append("  %s: %s" % (word, flat(result[key])))
    lines += [candidate_line(one) for one in result.get("candidates", [])]
    if result.get("chosen"):
        chosen = result["chosen"]["profile"]
        lines.append("  profile: " + " ".join("--%s %s" % (key, shlex.quote(flat(chosen[key]))) for key in ("harness", "model", "effort") if chosen.get(key)))
    return "\n".join(lines)


def resolve(brief, project, repo=None, rules=None):
    """The whole tool: {"status": clear, ambiguous, escalate, error or off, ...}. A configuration error is a FirstboatError.
    rules: (cfg, path) when the caller has read the file already."""
    try:
        provider, model, endpoint, key = select_provider()
        path = rules[1] if rules else fb_crew_dispatch.rules_path(repo)
        if path is None:
            return {"status": "escalate", "reason": "no rules to match"}
        cfg = rules[0] if rules else fb_crew_dispatch.load_rules(path)
        problem = fb_crew_dispatch.crew_dispatch_problem(cfg, typed=True)
        if problem:
            die("malformed rules file: %s - %s" % (path, problem))
        check_rules(cfg, path)
        if not cfg.get("rules"):
            return {"status": "escalate", "reason": "no rules to match"}
        body = build_body(provider, model, project, brief, cfg["rules"])
        never_send_check(endpoint, body, repo)
        response = ask(provider, model, endpoint, key, body, len(cfg["rules"]))
        return resolve_answer(cfg, response, None if cfg.get("shared_quota") else read_quota())
    except Off as error:
        return {"status": "off", "reason": str(error)}
    except Failed as error:
        return {"status": "error", "reason": str(error)}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fb_dispatch_resolve.py", description="Resolve one dispatch profile from a brief, opt-in.")
    parser.add_argument("brief", nargs="?")
    parser.add_argument("--project", default="")
    parser.add_argument("--repo", help="the project's root: its own rules file and never-send list count")
    parser.add_argument("--supports-credential-source", metavar="SOURCE")
    args = parser.parse_args(argv)
    if args.supports_credential_source is not None:
        there = lib.fm_credsrc_supported(args.supports_credential_source)
        print("supported" if there else "unsupported")
        return 0 if there else 1
    if not args.brief:
        die("brief file required (see --help)")
    try:
        brief = fb_common.read_text(args.brief)
    except (OSError, UnicodeDecodeError):
        die("brief file not readable: " + args.brief)
    result = resolve(brief, args.project, args.repo)
    if result["status"] == "off":
        sys.stderr.write("dispatch-resolve: off (%s)\n" % result["reason"])
        return 0
    if result["status"] == "error":
        sys.stderr.write("dispatch-resolve: error (%s)\n" % result["reason"])
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(fb_common.run_main(main))
