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

fb_dispatch_lib.py - what fb_dispatch_resolve.py and fb_crew_dispatch.py read with. The parts, by their firstmate files:

  bin/fm-env-lib.sh                 fmx_env_get
  bin/fm-brief-heading-lib.sh       fm_brief_heading_parse, fm_brief_heading_body, fm_brief_heading_present
  bin/fm-control-lib.sh             fm_control_harnesses
  bin/fm-credential-source-lib.sh   fm_credsrc_*
  bin/fm-quota-axi-lib.sh           quota_lane, quota_row, fm_quota_json_valid, fm_quota_single_provider_for_harness

Python 3, standard library only.
"""

import re
import shutil
import subprocess
import sys

# ---------------------------------------------------------------- bin/fm-env-lib.sh


def fmx_env_get(key, path):
    """The value of KEY in a .env-style file: the last assignment wins; a leading "export ", surrounding whitespace and one
    layer of matching quotes are tolerated. "" when the file or the key is absent."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as handle:
            lines = handle.read().split("\n")
    except OSError:
        return ""
    found = [line for line in lines if re.match(r"\s*(export\s+)?%s=" % re.escape(key), line)]
    if not found:
        return ""
    value = found[-1].split("=", 1)[1].strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


# ---------------------------------------------------------------- bin/fm-brief-heading-lib.sh


def fm_brief_heading_parse(text, heading):
    """The body under an exact ATX heading outside fenced blocks, through the next unfenced heading at the same or a higher
    level; None when the heading is not there."""
    target_level = len(heading) - len(heading.lstrip("#"))
    fenced, fence_marker, fence_len, body = False, "", 0, None
    for line in text.replace("\r\n", "\n").split("\n"):
        scan = re.sub(r"^ {0,3}", "", line)
        marker = re.match(r"`{3,}|~{3,}", scan)
        was_fenced = fenced
        if marker:
            length = len(marker.group())
            if not fenced:
                fenced, fence_marker, fence_len = True, scan[0], length
            elif scan[0] == fence_marker and length >= fence_len and not scan[length:].strip():
                fenced = False
        if body is None:
            if not was_fenced and line == heading:
                body = []
            continue
        if not (marker or was_fenced):
            level = len(line) - len(line.lstrip("#"))
            if 0 < level <= target_level and not line[level:level + 1].strip():
                break
        body.append(line)
    return None if body is None else "\n".join(body).rstrip("\n")


def fm_brief_heading_body(text, heading):
    return fm_brief_heading_parse(text, heading) or ""


def fm_brief_heading_present(text, heading):
    return fm_brief_heading_parse(text, heading) is not None


# ---------------------------------------------------------------- bin/fm-control-lib.sh


def fm_control_harnesses():
    return ("claude codex opencode pi pi-signed grok kimi cursor gemini muse rovo omp agy devin commandcode polytoken cortex kiro "
            "hermes abacusai").split()


# ---------------------------------------------------------------- bin/fm-credential-source-lib.sh

# Adapter name -> the fields it takes. A declaration holds "source" plus exactly these fields, so no field exists for a
# credential value to sit in.
FM_CREDSRC_SCHEMA = {"macos-keychain": {"required": ["service"], "optional": ["account"]}}
FM_CREDSRC_TIMEOUT = 5    # seconds one adapter read may take, so an access prompt nobody answers cannot hold the caller


def fm_credsrc_supported(source):
    """Whether this computer can run the adapter. It runs nothing."""
    return source == "macos-keychain" and sys.platform == "darwin" and shutil.which("security") is not None


def plain_string(value):
    return isinstance(value, str) and value != "" and all(ord(char) >= 32 and ord(char) != 127 for char in value)


def flat_name(value):
    return "".join("?" if ord(char) < 32 or ord(char) == 127 else char for char in value)


def fm_credsrc_check(doc, providers):
    """"" when doc is a well-formed declaration, else the first problem. It names the provider, the field or the allowed
    values, never a declared value."""
    if not isinstance(doc, dict):
        return "top-level value must be an object keyed by provider"
    unknown = [name for name in doc if name not in providers]
    if unknown:
        return "unknown provider %s (expected %s)" % (flat_name(unknown[0]), " or ".join(providers))
    for name, entry in doc.items():
        if not isinstance(entry, dict):
            return "%s must be an object with a source" % name
        if "source" not in entry:
            return "%s needs a source" % name
        source = entry["source"]
        if not isinstance(source, str) or source not in FM_CREDSRC_SCHEMA:
            return "%s source must be one of %s" % (name, ", ".join(sorted(FM_CREDSRC_SCHEMA)))
        fields = FM_CREDSRC_SCHEMA[source]
        allowed = ["source"] + fields["required"] + fields["optional"]
        extra = [field for field in entry if field not in allowed]
        if extra:
            return ("%s has unknown field %s (allowed: %s); credential values do not belong in this file"
                    % (name, flat_name(extra[0]), ", ".join(allowed)))
        for field in fields["required"]:
            if not plain_string(entry.get(field)):
                return "%s %s must be a non-empty string without control characters" % (name, field)
        for field in fields["optional"]:
            if field in entry and not plain_string(entry[field]):
                return "%s %s must be a non-empty string without control characters when present" % (name, field)
    return ""


def fm_credsrc_read(entry, env):
    """The key the declared source yields, "" when it holds no readable one; subprocess.TimeoutExpired when it does not
    answer in time. Only the service and the account reach argv."""
    argv = ["security", "find-generic-password", "-s", entry["service"]]
    if entry.get("account"):
        argv += ["-a", entry["account"]]
    done = subprocess.run(argv + ["-w"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=FM_CREDSRC_TIMEOUT, env=env)
    return done.stdout.decode("utf-8", "replace").rstrip("\n") if done.returncode == 0 else ""


# ---------------------------------------------------------------- bin/fm-quota-axi-lib.sh

FM_QUOTA_PROVIDER_ID_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
SINGLE_PROVIDER = {"claude": "claude", "codex": "codex", "grok": "grok", "kimi": "kimi", "cursor": "cursor", "agy": "agy", "muse": "meta"}


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def provider_id(value):
    return isinstance(value, str) and FM_QUOTA_PROVIDER_ID_RE.fullmatch(value) is not None


def fm_quota_single_provider_for_harness(harness):
    return SINGLE_PROVIDER.get(harness)


def quota_lane(harness, model):
    """The candidate's account key, or "" when none is identified."""
    if harness == "codex":
        return "codex-home"
    if harness in ("pi", "pi-signed") and "/" in (model or ""):
        lane = model.split("/", 1)[0]
        return "codex-home" if lane == "codex-native" else lane
    return ""


def quota_row(snapshot, provider, lane):
    """The one provider row the candidate binds to, or None; schema 5 ignores the lane."""
    rows = [row for row in snapshot.get("providers") or [] if row.get("provider") == provider]
    if snapshot.get("schemaVersion") == 6:
        for key in (lane, "default"):
            for row in rows:
                if row.get("accountKey") == key:
                    return row
        return None
    return rows[0] if rows else None


def availability_valid(row):
    if not isinstance(row, dict):
        return False
    scope, runway = row.get("scope"), row.get("runway")
    if not isinstance(scope, str) or not scope or scope != scope.strip():
        return False
    if row.get("status") == "known":
        left = row.get("effectivePercentRemaining")
        return (number(left) and 0 <= left <= 100 and isinstance(runway, dict)
                and runway.get("status") in ("through_reset", "projected_exhaustion", "exhausted_now", "unknown"))
    if row.get("status") == "unknown":
        return ("effectivePercentRemaining" not in row
                and ("runway" not in row or isinstance(runway, dict) and runway.get("status") in ("unknown", "exhausted_now")))
    return False


def fm_quota_json_valid(snapshot):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("providers"), list):
        return False
    rows, schema = snapshot["providers"], snapshot.get("schemaVersion")
    if schema not in (5, 6) or not all(isinstance(row, dict) and provider_id(row.get("provider")) for row in rows):
        return False
    if schema == 6:
        keys = [row.get("accountKey") for row in rows]
        if not all(isinstance(key, str) and key and not re.search(r"\s", key) for key in keys):
            return False
        names = [(row["provider"], row["accountKey"]) for row in rows]
    else:
        names = [row["provider"] for row in rows]
    if len(names) != len(set(names)):
        return False
    for row in rows:
        semantics = row.get("quotaSemantics")
        if not isinstance(semantics, dict) or semantics.get("status") not in ("known", "partial", "unknown"):
            return False
        found = semantics.get("effectiveAvailability")
        if not isinstance(found, list) or not all(map(availability_valid, found)):
            return False
        if semantics["status"] == "known" and not found:
            return False
        if semantics["status"] == "unknown" and any(one["status"] != "unknown" for one in found):
            return False
    return True
