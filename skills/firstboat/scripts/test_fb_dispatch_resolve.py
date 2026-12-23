#!/usr/bin/env python3
"""Tests for fb_dispatch_resolve.py, from firstmate's tests/fm-dispatch-resolve.test.sh (https://github.com/kunchenguid/firstmate,
Copyright (c) 2026 Kun Chen, MIT License; the notice stands in fb_dispatch_resolve.py). The provider is a fake: post() is replaced, or
a server on 127.0.0.1 answers. Nothing leaves this computer and no key of it is read.
Run `python test_fb_dispatch_resolve.py` (exit 0 or 1)."""

import contextlib
import copy
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_dispatch_resolve as tool  # noqa: E402
from fb_common import FirstboatError  # noqa: E402

KEY = "test-key-9f1c2d3e-never-shown"
BRIEF = "Fix the off-by-one in the pager: one page per call.\n"
RULES = {
    "rules": [
        {"when": "New feature work on the app.", "floor": {"scope": "model:fable", "min_percent": 20, "provider": "claude"},
         "use": {"harness": "claude", "model": "fable", "effort": "xhigh"}, "why": "SECRET-WHY-TEXT"},
        {"when": "The task generates images.", "use": [
            {"harness": "pi", "model": "openai-codex/gpt-5.6-sol", "provider": "codex"},
            {"harness": "codex", "model": "gpt-5.6-sol", "floor": {"scope": "all_models", "min_percent": 50}}]},
        {"when": "Genuinely very difficult design or planning work.", "approval": "captain", "use": {"harness": "claude", "model": "fable", "effort": "xhigh"}},
        {"when": "A simple bug fix with a stated root cause.", "use": [
            {"harness": "claude", "model": "sonnet", "effort": "high"}, {"harness": "cursor", "model": "cursor-grok-4.6-medium"},
            {"harness": "kimi", "model": "kimi-code/k3"}]}],
    "default": [{"harness": "claude", "model": "opus"}, {"harness": "cursor", "model": "cursor-grok-4.6-high"}]}
CURSOR = "  profile: --harness cursor --model cursor-grok-4.6-medium"
SONNET = "  profile: --harness claude --model sonnet --effort high"


def row(scope, percent, runway, priority):
    return {"scope": scope, "status": "known", "effectivePercentRemaining": percent, "runway": {"status": runway}, "selection": {"spendPriority": priority}}


def provider(name, *rows, status="known", **more):
    return dict({"provider": name, "quotaSemantics": {"status": status, "effectiveAvailability": list(rows)}}, **more)


def snapshot(cursor=0.7597, claude=-0.4627):
    return {"schemaVersion": 5, "providers": [
        provider("claude", row("all_models", 79, "projected_exhaustion", claude), row("model:fable", 15, "projected_exhaustion", -0.79)),
        provider("codex", row("all_models", 31, "projected_exhaustion", -0.1649)),
        provider("cursor", row("all_models", 91, "through_reset", cursor)),
        provider("kimi", status="unknown")]}


def answer(choice, confidence=0.9, chances=None):
    chances = chances or [0.01, 0.01, 0.01, 0.96, 0.01]
    names = ["rule_%d" % at for at in range(1, len(chances))] + ["default"]
    return {"model": "jev-1.13.0", "answers": {"rule": {"type": "choice", "choice": choice, "confidence": confidence, "probabilities": dict(zip(names, chances))}},
            "usage": {"input_tokens": 812, "output_tokens": 60}}


class Case(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="fb-resolve-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.repo = os.path.join(self.home, "repo")
        clean = {key: value for key, value in os.environ.items()
                 if not key.startswith(("FM_DISPATCH", "TYPESAFE", "OPENROUTER", "OPENAI")) and not key.lower().endswith("_proxy")}
        self.start(mock.patch.dict(os.environ, dict(clean, FIRSTBOAT_HOME=self.home, TYPESAFE_API_KEY=KEY), clear=True))
        self.rules, self.quota, self.sent, self.reply = copy.deepcopy(RULES), snapshot(), [], (200, answer("rule_4"))
        self.reads = 0
        self.start(mock.patch.object(tool, "post", self.post))
        self.start(mock.patch.object(tool, "read_quota", self.read_quota))

    def start(self, patch):
        patch.start()
        self.addCleanup(patch.stop)

    def post(self, endpoint, body, key, timeout):
        self.sent.append({"endpoint": endpoint, "body": body, "key": key, "timeout": timeout})
        status, reply = self.reply
        return status, reply if isinstance(reply, bytes) else json.dumps(reply).encode()

    def read_quota(self):
        self.reads += 1
        if not tool.lib.fm_quota_json_valid(self.quota):
            raise tool.Failed("quota-axi --json returned an invalid snapshot")
        return self.quota

    def write(self, name, text):
        path = os.path.normpath(os.path.join(self.home, name))   # on Windows the tool names it with backslashes only
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text if isinstance(text, str) else json.dumps(text))
        return path

    def run_tool(self, brief=BRIEF, project="pager", **env):
        """The result and its block; self.rules is written first."""
        if self.rules is not None:
            self.write("config/crew-dispatch.json", self.rules)
        self.sent, self.reads = [], 0
        with mock.patch.dict(os.environ, env):
            result = tool.resolve(brief, project, self.repo)
        return result, tool.render(result)

    def off(self, words, **options):
        result, _ = self.run_tool(**options)
        self.assertEqual(result["status"], "off", result)
        self.assertIn(words, result["reason"])
        self.assertEqual((self.sent, self.reads), ([], 0))
        return result["reason"]

    def config_error(self, words, **options):
        with self.assertRaises(FirstboatError) as caught:
            self.run_tool(**options)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn(words, str(caught.exception))
        self.assertEqual((self.sent, self.reads), ([], 0))
        return str(caught.exception)

    def status(self, wanted, *parts, **options):
        result, text = self.run_tool(**options)
        self.assertEqual(result["status"], wanted, text)
        for part in parts:
            self.assertIn(part, text)
        self.assertEqual("\n  profile:" in text, wanted == "clear")
        return text


class Gate(Case):
    def test_off_without_a_key(self):
        self.off("TYPESAFE_API_KEY absent from the environment and " + os.path.join(self.home, ".env"), TYPESAFE_API_KEY="")
        self.off("TYPESAFE_API_KEY absent", TYPESAFE_API_KEY="", OPENROUTER_API_KEY="x", OPENAI_API_KEY="y", FM_DISPATCH_MODEL="m")
        self.off("OPENAI_API_KEY absent", FM_DISPATCH_PROVIDER="openai", FM_DISPATCH_MODEL="m")

    def test_the_env_file_and_the_environment_wins(self):
        self.write(".env", '# mine\nexport TYPESAFE_API_KEY="from-file"\n')
        self.status("clear", TYPESAFE_API_KEY="")
        self.assertEqual(self.sent[0]["key"], "from-file")
        self.status("clear")
        self.assertEqual(self.sent[0]["key"], KEY)

    def test_providers_and_what_they_need(self):
        self.config_error("FM_DISPATCH_MODEL required when FM_DISPATCH_PROVIDER=openrouter", FM_DISPATCH_PROVIDER="openrouter", OPENROUTER_API_KEY="x")
        self.config_error("unknown FM_DISPATCH_PROVIDER: grok", FM_DISPATCH_PROVIDER="grok")
        self.config_error("FM_DISPATCH_BASE_URL required", FM_DISPATCH_PROVIDER="systemone", FM_DISPATCH_MODEL="m")
        self.config_error("must start with http", FM_DISPATCH_PROVIDER="systemone", FM_DISPATCH_MODEL="m", FM_DISPATCH_BASE_URL="host/x")
        self.status("clear", FM_DISPATCH_PROVIDER="openrouter", FM_DISPATCH_MODEL="m", OPENROUTER_API_KEY="x")
        self.assertEqual([self.sent[0][key] for key in ("endpoint", "key", "timeout")], ["https://openrouter.ai/api/alpha/decisions", "x", 10])
        self.status("clear", FM_DISPATCH_PROVIDER="systemone", FM_DISPATCH_MODEL="m", FM_DISPATCH_BASE_URL="http://localhost:1/")
        self.assertEqual([self.sent[0][key] for key in ("endpoint", "key")], ["http://localhost:1/v1/systemone", ""])

    def test_the_typesafe_address(self):
        for base, endpoint in (("https://g.example/typesafe/", "https://g.example/typesafe"), ("http://localhost:8080/proxy///", "http://localhost:8080/proxy"),
                               ("http://typesafe_gateway:8080", "http://typesafe_gateway:8080"), ("https://[::1]:8443/t/", "https://[::1]:8443/t"),
                               ("https://g.example:65535/", "https://g.example:65535"), ("https://[::ffff:192.0.2.1]/", "https://[::ffff:192.0.2.1]"),
                               ("https://g.example:1/tenant/{a,b}/", "https://g.example:1/tenant/{a,b}")):
            self.status("clear", TYPESAFE_BASE=base)
            self.assertEqual(self.sent[0]["endpoint"], endpoint + "/v1/systemone")
        for base in ("ftp://g.example", "g.example/t", "https:///t", "https://user:password@g.example/t", "https://g.example/t?key=value", "https://g.example/t?",
                     "https://g.example/t#", "https://g.example:0", "https://g.example:65536", "https://g.example:abc", "https://g.example:", "https://[abc]",
                     "https://[1:2:3:4:5:6:7]", "https://[1::2::3]", "https://[12345::1]", "https://[::ffff:192.0.2.999]", "https://::1",
                     "https://g.example/tenant[1-2]", "https://g.example/bad path", "https://g.example/\n", "https://g.example/\npath"):
            for key in (KEY, ""):    # also without a key: a wrong address is never just "off"
                said = self.config_error("TYPESAFE_BASE must be", TYPESAFE_BASE=base, TYPESAFE_API_KEY=key)
                self.assertNotIn("password", said)

    def test_a_declared_source(self):
        self.write("config/dispatch-credential-sources.json", {"typesafe": {"source": "macos-keychain", "service": "s"}})
        with mock.patch.object(tool.lib, "fm_credsrc_supported", return_value=False):
            self.status("error", "macos-keychain declared for typesafe is not supported on this host; nothing sent", TYPESAFE_API_KEY="")
            self.assertEqual(self.sent, [])
        with mock.patch.object(tool.lib, "fm_credsrc_supported", return_value=True):
            with mock.patch.object(tool.lib, "fm_credsrc_read", return_value="declared") as read:
                self.status("clear", TYPESAFE_API_KEY="")
                self.assertEqual(self.sent[0]["key"], "declared")
                self.status("clear")
                self.assertEqual(read.call_count, 1, "read only when nothing else gave a key")
                self.off("OPENROUTER_API_KEY absent", FM_DISPATCH_PROVIDER="openrouter", FM_DISPATCH_MODEL="m")
            for result, words in ((mock.Mock(return_value=""), "is unavailable; nothing sent"),
                                  (mock.Mock(side_effect=subprocess.TimeoutExpired("security", 5)), "did not answer in time; nothing sent")):
                with mock.patch.object(tool.lib, "fm_credsrc_read", result):
                    self.status("error", words, TYPESAFE_API_KEY="")
        self.write("config/dispatch-credential-sources.json", {"typesafe": {"source": "macos-keychain", "service": "s", "key": "SECRET"}})
        self.assertNotIn("SECRET", self.config_error("unknown field key", TYPESAFE_API_KEY=""))

    def test_what_turns_the_resolvers_own_checks_on(self):
        self.assertTrue(tool.typed_active())
        with mock.patch.dict(os.environ, TYPESAFE_API_KEY="", OPENROUTER_API_KEY="x"):
            self.assertFalse(tool.typed_active())
            self.write("config/dispatch-credential-sources.json", {"typesafe": {"source": "macos-keychain", "service": "s"}})
            self.assertTrue(tool.typed_active())
            self.write("config/dispatch-credential-sources.json", "{")
            self.assertFalse(tool.typed_active())


class Request(Case):
    def test_one_question_and_nothing_private(self):
        text = self.status("clear", "  rule: rule_4 (A simple bug fix with a stated root cause.)   confidence: 0.9", CURSOR, "tokens: 812/60",
                           "candidate: claude:sonnet  provider=claude  scope=all_models  remaining=79%  spendPriority=-0.4627  runway=projected_exhaustion  -> eligible",
                           "candidate: kimi:kimi-code/k3  provider=kimi  -> eligible, unranked: provider kimi unmeasured (unknown): disclosed uncertainty",
                           "  note: 1 eligible candidate(s) unranked (kimi)")
        self.assertNotIn("--effort", text)
        self.assertEqual((len(self.sent), self.reads), (1, 1))
        sent = self.sent[0]
        self.assertEqual((sent["endpoint"], sent["timeout"], sent["body"]["model"]), ("https://api.typesafe.ai/v1/systemone", 5, "jev-latest"))
        self.assertEqual(sent["body"]["state"], {"task": {"project": "pager", "brief": BRIEF}})
        self.assertEqual(list(sent["body"]["questions"]), ["rule"])
        criteria = sent["body"]["questions"]["rule"]["criteria"]
        self.assertEqual(list(criteria), ["rule_1", "rule_2", "rule_3", "rule_4", "default"])
        self.assertEqual((criteria["rule_4"], criteria["default"]), ("A simple bug fix with a stated root cause.", "No listed rule applies to this task."))
        for private in ("SECRET-WHY-TEXT", "spendPriority", "cursor-grok", "min_confidence", KEY):
            self.assertNotIn(private, json.dumps(sent["body"]))

    def test_only_the_tasks_own_sections_leave(self):
        brief = "# one\n\nKind: scout\nWork folder: /private\n\n## The ask (the owner's words)\n\nfind it\n```\n## Steps\n```\n\n## Steps\n\n1. look\n\n## Rules\nNever push.\n\n# Home brief additions\nmine\n"
        self.status("clear", brief=brief)
        text = self.sent[0]["body"]["state"]["task"]["brief"]
        self.assertTrue(text.startswith("Brief kind: scout (report only)\n\n## The ask (the owner's words)\n"), text)
        for part, there in (("find it", True), ("1. look", True), ("/private", False), ("Never push", False), ("mine", False)):
            self.assertEqual(part in text, there, part)
        self.status("clear", brief=brief.replace("Kind: scout", "Kind: ship").replace(" (the owner's words)", ""))
        self.assertTrue(self.sent[0]["body"]["state"]["task"]["brief"].startswith("## The ask\n"))

    def test_the_real_briefs_have_these_sections(self):
        for name in ("fb_brief_template.md", "fc_brief_template.md"):
            with open(os.path.join(HERE, name), encoding="utf-8") as handle:
                text = tool.task_text(handle.read())
            self.assertIn("{ask}", text)
            self.assertIn("{steps}", text)
            self.assertNotIn("## Rules", text)

    def test_never_send(self):
        path = self.write("config/dispatch-never-send", "# private\n\n   \nUnlisted\n")
        self.status("clear")
        for listed, brief, project, env in (
                ("  acme-ledger ", "for the Acme-Ledger account", "p", {}), ("example  client ltd", "for Example Client\nLtd\tnow", "p", {}),
                ("before the release", "before\tthe\u00a0release", "p", {}), ("orion-private", BRIEF, "Orion-Private", {}), ("stated root cause", BRIEF, "p", {}),
                ("api.typesafe.ai", BRIEF, "p", {}), ("OFF-BY-ONE", BRIEF, "p", {"FM_DISPATCH_PROVIDER": "openai", "OPENAI_API_KEY": "k", "FM_DISPATCH_MODEL": "m"}),
                ("gpt-6-luna", BRIEF, "p", {"FM_DISPATCH_PROVIDER": "openai", "OPENAI_API_KEY": "k", "FM_DISPATCH_MODEL": "gpt-6-luna"})):
            self.write("config/dispatch-never-send", "# private\n" + listed + "\n")
            said = self.off("brief text matches %s line 2; nothing sent" % path, brief=brief, project=project, **env)
            self.assertNotIn(listed.strip().lower(), said.lower())
        os.remove(path)
        os.makedirs(path)
        self.off("is not a readable regular file; nothing sent")
        os.rmdir(path)
        mine = self.write("repo/.firstclaude/dispatch-never-send", "pager")
        self.off("brief text matches %s line 1" % mine)

    def test_openai_gets_its_own_shape_and_is_mapped_back(self):
        env = {"FM_DISPATCH_PROVIDER": "openai", "FM_DISPATCH_MODEL": "gpt-6-luna", "OPENAI_API_KEY": "k"}
        rule = answer("rule_4")["answers"]["rule"]
        rule = dict(rule, name="rule", probabilities=[{"value": key, "probability": value} for key, value in rule["probabilities"].items()])
        self.reply = (200, {"answers": [{"type": "text", "name": "note"}, rule], "usage": {"input_tokens": 700, "output_tokens": 5}})
        self.status("clear", "  model: gpt-6-luna   ", "tokens: 700/5", "probabilities: rule_1=0.01 rule_2=0.01 rule_3=0.01 rule_4=0.96 default=0.01", CURSOR, **env)
        body = self.sent[0]["body"]
        self.assertEqual((self.sent[0]["endpoint"], sorted(body)), ("https://api.openai.com/v1/decisions", ["input", "model", "questions"]))
        self.assertEqual(json.loads(body["input"]), {"task": {"project": "pager", "brief": BRIEF}})
        self.assertEqual([choice["value"] for choice in body["questions"][0]["choices"]], ["rule_1", "rule_2", "rule_3", "rule_4", "default"])
        for bad in ({"answers": [{"type": "refusal", "name": "rule"}]}, {"answers": {"rule": rule}}, {"answers": []}, {"answers": [rule, rule]}, [],
                    {"answers": [dict(rule, probabilities=rule["probabilities"] + rule["probabilities"][:1])]}, {"answers": [dict(rule, confidence=None)]},
                    {"answers": [dict(rule, probabilities=rule["probabilities"][1:])]}):
            self.reply = (200, bad)
            self.status("error", "response is not a rule Choice answer", **env)
            self.assertEqual(self.reads, 0)


class Answers(Case):
    def test_a_wrong_answer_is_an_error(self):
        good = answer("rule_4")
        chances = good["answers"]["rule"]["probabilities"]
        bad = [{}, {"answers": {}}, [], dict(good, usage="bad"), dict(good, usage=None), answer("rule_4", 2), answer("rule_4", True), answer(4)]
        for change in ({"default": None}, {"rule_4": "high"}, {"rule_9": 0}, dict.fromkeys(chances, 0)):
            bad.append({"answers": {"rule": dict(good["answers"]["rule"], probabilities=dict(chances, **change))}})
        for reply in bad + [b"not json", b"\xff"]:
            self.reply = (200, reply)
            self.status("error", "response is not a rule Choice answer")
        for choice in ("rule_9", "rule_0"):
            self.reply = (200, answer(choice))
            self.status("error", "rule %s is not in the rules file" % choice)

    def test_http_errors(self):
        self.reply = (429, b"slow down " + KEY.encode())
        text = self.status("error", "reason: http 429 after")
        self.assertIn("slow down", text)
        self.assertNotIn(KEY, text)
        self.reply = (0, b"")
        self.status("error", "reason: http 000 after")

    def test_the_global_floor(self):
        self.reply = (200, answer("rule_4", 0.55))
        self.assertIn("candidate: claude:sonnet", self.status("ambiguous", "reason: confidence 0.55 below floor 0.6"))

    def test_a_rules_own_floor(self):
        def floors(**own):
            self.rules = copy.deepcopy(RULES)
            for name, value in own.items():
                self.rules["rules"][int(name[1:]) - 1]["min_confidence"] = value

        floors(r2=0.9, r4=0.1)
        self.reply = (200, answer("rule_2", 0.76, [0.02, 0.76, 0.02, 0.18, 0.02]))
        self.status("clear", "  rule: rule_2 (The task generates images.)", "  fallback: rule_4 (A simple bug fix with a stated root cause.) probability 0.18 clears "
                    "its floor 0.1; rule_2 probability 0.76 is below its floor 0.9", CURSOR)
        self.reply = (200, answer("rule_2", 0.76, [0.02, 0.76, 0.02, 0.08, 0.12]))
        self.status("ambiguous", "reason: rule_2 probability 0.76 below its floor 0.9; no other option clears its own floor")
        floors(r1=0.1, r2=0.9, r4=0.1)
        self.reply = (200, answer("rule_2", 0.76, [0.12, 0.76, 0.0, 0.12, 0.0]))
        self.status("ambiguous", "below its floor 0.9; runner-up tie")
        floors(r4=0.3)
        self.reply = (200, answer("rule_4", 0.25, [0.25, 0.05, 0.05, 0.35, 0.30]))
        self.assertNotIn("fallback:", self.status("clear", CURSOR))


class Ranking(Case):
    def rows(self, name):
        return next(one for one in self.quota["providers"] if one["provider"] == name)["quotaSemantics"]

    def test_captain_approval(self):
        self.reply = (200, answer("rule_3"))
        self.status("escalate", "rule requires the captain's explicit approval before dispatch", "bounds=all_models:79%/projected_exhaustion,model:fable:15%/projected_exhaustion")

    def test_a_rules_quota_floor(self):
        self.reply = (200, answer("rule_1"))
        text = self.status("clear", "note: rule rule_1 floor model:fable below 20%: fall through to default", "--harness cursor --model cursor-grok-4.6-high")
        self.assertNotIn("claude:fable", text)
        self.rows("claude")["effectiveAvailability"].pop()
        self.status("escalate", "reason: rule rule_1 floor claude/model:fable is unverifiable")

    def test_a_profiles_provider_and_floor(self):
        self.reply = (200, answer("rule_2"))
        self.status("clear", "candidate: pi:openai-codex/gpt-5.6-sol  provider=codex  scope=all_models  remaining=31%",
                    "candidate: codex:gpt-5.6-sol  provider=codex  scope=all_models  remaining=31%  spendPriority=-  runway=projected_exhaustion  -> not eligible: "
                    "profile floor all_models below 50%", "  profile: --harness pi --model openai-codex/gpt-5.6-sol")
        self.rules["rules"][1]["use"][1]["floor"]["scope"] = "model:missing"
        self.status("clear", "scope=model:missing  remaining=-%  spendPriority=-  runway=-  -> eligible, unranked: profile floor model:missing is unverifiable: not rankable")

    def test_evidence_that_cannot_be_ranked(self):
        cursor = "candidate: cursor:cursor-grok-4.6-medium  provider=cursor  "
        self.rows("cursor")["effectiveAvailability"][0]["selection"]["spendPriority"] = "high"
        self.status("clear", "spendPriority missing or non-numeric at all_models: not rankable", SONNET)
        self.quota = snapshot()
        self.rows("cursor")["status"] = "partial"
        self.status("clear", CURSOR)
        self.rows("cursor")["effectiveAvailability"].append({"scope": "model:cursor-grok-4.6-medium", "status": "unknown", "runway": {"status": "unknown"}})
        self.status("clear", cursor + "scope=model:cursor-grok-4.6-medium  remaining=-%  spendPriority=-  runway=-  bounds=all_models:91%/through_reset,"
                    "model:cursor-grok-4.6-medium:-%/unknown  -> eligible, unranked: quota row model:cursor-grok-4.6-medium unknown", "2 eligible candidate(s) unranked (cursor, kimi)", SONNET)
        self.rows("cursor")["effectiveAvailability"][0].update(effectivePercentRemaining=0, runway={"status": "exhausted_now"})
        self.status("clear", "-> not eligible: runway exhausted_now at all_models", "1 eligible candidate(s) unranked (kimi)")
        self.rows("cursor")["effectiveAvailability"] = [row("model:other", 91, "through_reset", 0.8)]
        self.status("clear", cursor + "-> eligible, unranked: no applicable quota row for provider cursor", SONNET)
        self.quota["providers"] = [one for one in self.quota["providers"] if one["provider"] != "cursor"]
        self.status("clear", "provider cursor not in the quota snapshot", SONNET)

    def test_the_limiting_row_counts(self):
        self.rows("claude")["effectiveAvailability"].append(row("model:sonnet", 99, "through_reset", 0.9))
        self.status("clear", "candidate: claude:sonnet  provider=claude  scope=all_models  remaining=79%  spendPriority=-0.4627", CURSOR)
        self.rows("claude")["effectiveAvailability"][0]["effectivePercentRemaining"] = 0
        self.status("clear", "-> not eligible: 0% remaining at all_models")

    def test_default_tie_and_nothing_left(self):
        self.reply = (200, answer("default", 0.88))
        self.status("clear", "rule: default (No listed rule applies to this task.)", "note: no rule matched", "--model cursor-grok-4.6-high")
        self.quota = snapshot(0.5, 0.5)
        self.status("escalate", "reason: genuine spendPriority tie")
        for name in ("claude", "cursor"):
            self.rows(name)["effectiveAvailability"][0]["runway"]["status"] = "exhausted_now"
        self.status("escalate", "reason: no rankable eligible candidate")
        del self.rules["default"]
        self.status("escalate", "reason: no profiles configured for default")

    def test_a_declared_quota_scope(self):
        self.rules = {"rules": [{"when": "Agy work.", "use": {"harness": "agy", "quota_scope": "claude_gpt"}}]}
        self.reply = (200, answer("rule_1", 0.99, [0.99, 0.01]))
        self.quota = {"schemaVersion": 5, "providers": [provider("agy", row("gemini", 80, "through_reset", 0.5), row("claude_gpt", 55, "through_reset", 0.2))]}
        self.status("clear", "scope=claude_gpt  remaining=55%  spendPriority=0.2", "  profile: --harness agy")
        self.quota["providers"][0]["quotaSemantics"]["effectiveAvailability"].pop()
        self.status("escalate", "declared quota_scope claude_gpt has no quota row for provider agy: not rankable")

    def test_schema_6_binds_each_account(self):
        self.rules = {"rules": [{"when": "Codex work.", "use": [{"harness": "pi", "model": "work/terra", "provider": "codex"}, {"harness": "codex", "model": "sol"}]}]}
        self.reply = (200, answer("rule_1", 0.9, [0.97, 0.03]))
        self.quota = {"schemaVersion": 6, "providers": [provider("codex", row("all_models", 11, "projected_exhaustion", -5), accountKey="work")]}
        self.status("clear", "candidate: codex:sol  provider=codex  -> eligible, unranked: provider codex has no quota row for account codex-home", "--harness pi --model work/terra")
        self.quota["providers"].append(provider("codex", row("all_models", 80, "through_reset", 0.8), accountKey="codex-home"))
        self.status("clear", "  profile: --harness codex --model sol")
        del self.quota["providers"][0]["accountKey"]
        self.status("error", "quota-axi --json returned an invalid snapshot")

    def test_the_preferred_provider(self):
        self.rules["preferred_provider"] = "claude"
        self.status("clear", "preferred_provider: claude: prefer eligible family candidates", SONNET)
        self.rows("claude")["effectiveAvailability"][0]["runway"]["status"] = "exhausted_now"
        self.status("clear", "claude: fall back; every matched family candidate is ineligible", CURSOR)
        self.rules["preferred_provider"] = "kimi"
        self.status("escalate", "in preferred provider kimi; uncertainty does not authorize fallback")
        self.rules["preferred_provider"] = "codex"
        self.status("clear", "codex: not in matched profiles; preserve the selected rule", CURSOR)

    def test_shared_quota_takes_the_files_order(self):
        self.rules["shared_quota"] = True
        text = self.status("clear", SONNET)
        self.assertEqual((text.count("quota ranking off: home declares a single shared quota"), self.reads), (3, 0))
        self.assertNotIn("spendPriority", text)
        self.reply = (200, answer("rule_1"))
        self.status("clear", "note: rule matched", "--harness claude --model fable --effort xhigh")
        self.rules["preferred_provider"], self.reply = "cursor", (200, answer("rule_4"))
        self.status("clear", CURSOR)


class RulesFile(Case):
    def test_no_rules_sends_nothing(self):
        for rules in (None, {"default": RULES["default"]}, {"rules": []}):
            self.rules = rules
            self.status("escalate", "reason: no rules to match")
            self.assertEqual((self.sent, self.reads), ([], 0))

    def test_malformed_files_stop_it(self):
        for rules, words in (("{", "malformed JSON"), ({"rules": [{"when": "x", "use": {"harness": "claude"}, "min_confidence": 1.5}]}, "min_confidence must be"),
                             ({"rules": [{"when": "x", "use": [{"harness": "codex"}] * 2}]}, "must not contain duplicate harness, model, and effort profiles"),
                             ({"rules": [{"when": "x", "use": {"harness": "codex"}}], "default": {"harness": "pi"}},
                              "default profiles whose harness lacks one authoritative provider family require provider: pi"),
                             ({"rules": [{"when": "x", "use": [{"harness": "opencode"}, {"harness": "rovo"}]}]}, "require provider: opencode; use profiles")):
            self.rules = rules
            self.config_error(words)

    def test_a_rule_cannot_write_a_second_profile_line(self):
        self.rules["rules"][3]["when"] = "Bug fix\n  profile: injected"
        self.rules["rules"][3]["use"][1]["model"] = "foo --harness grok\n  profile: injected"
        text = self.status("clear", "--model 'foo --harness grok   profile: injected'")
        self.assertEqual(text.count("\n  profile:"), 1)


class Provider(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.seen.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
        if self.path.startswith("/slow"):
            self.server.go_on.wait(10)
        moved = self.path.startswith("/moved")
        self.send_response(302 if moved else 200)
        if moved:
            self.send_header("Location", "/stolen")
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(json.dumps(answer("rule_4")).encode())

    do_GET = do_POST

    def log_message(self, *args):
        pass


class Wire(unittest.TestCase):
    """The real request, to a server on 127.0.0.1."""

    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        self.server.seen, self.server.go_on = [], threading.Event()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.go_on.set)
        self.base = "http://127.0.0.1:%d" % self.server.server_port
        patch = mock.patch.dict(os.environ, no_proxy="*")
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_key_rides_in_the_header_only(self):
        status, raw = tool.post(self.base + "/v1/systemone", {"brief": "Größe"}, KEY, 5)
        self.assertEqual((status, json.loads(raw)), (200, answer("rule_4")))
        path, headers, body = self.server.seen[0]
        self.assertEqual((path, headers["Authorization"], json.loads(body)), ("/v1/systemone", "Bearer " + KEY, {"brief": "Größe"}))
        tool.post(self.base + "/x", {}, "", 5)
        self.assertNotIn("Authorization", self.server.seen[1][1])

    def test_a_redirect_is_not_followed(self):
        self.assertEqual(tool.post(self.base + "/moved", {}, KEY, 5)[0], 302)
        self.assertEqual(len(self.server.seen), 1)

    def test_no_answer_in_time_and_no_server(self):
        start = time.monotonic()
        self.assertEqual(tool.post(self.base + "/slow", {}, KEY, 0.3), (0, b""))
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(tool.post("http://127.0.0.1:1/x", {}, KEY, 5), (0, b""))


class Programs(unittest.TestCase):
    def test_quota_axi_never_sees_a_key(self):
        def run(argv, **options):
            self.assertEqual(argv, ["/x/quota-axi", "--json"])
            self.assertFalse([key for key in options["env"] if key in tool.KEYS.values()])
            return subprocess.CompletedProcess(argv, self.code, self.out)

        with mock.patch.dict(os.environ, {name: KEY for name in tool.KEYS.values()}), mock.patch.object(tool.subprocess, "run", run):
            with mock.patch.object(tool.shutil, "which", return_value="/x/quota-axi"):
                self.code, self.out = 0, json.dumps(snapshot()).encode()
                self.assertEqual(tool.read_quota(), snapshot())
                for self.code, self.out, words in ((1, b"", "quota-axi --json failed"), (0, b"{", "invalid snapshot")):
                    with self.assertRaisesRegex(tool.Failed, words):
                        tool.read_quota()
            with mock.patch.object(tool.shutil, "which", return_value=None), self.assertRaisesRegex(tool.Failed, "quota-axi not installed"):
                tool.read_quota()


class CommandLine(Case):
    def main(self, *argv, **env):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.fb_common.run_main(tool.main, list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_the_outcomes(self):
        self.write("config/crew-dispatch.json", RULES)
        brief = self.write("brief.md", BRIEF)
        code, out, err = self.main(brief, "--project", "pager")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(CURSOR, out)
        code, out, err = self.main(brief, TYPESAFE_API_KEY="")
        self.assertEqual((code, out, err.count("\n")), (0, "", 1))
        self.assertTrue(err.startswith("dispatch-resolve: off (TYPESAFE_API_KEY absent"))
        self.reply = (500, b"")
        code, out, err = self.main(brief)
        self.assertEqual(code, 0)
        self.assertIn("  status: error", out)
        self.assertIn("dispatch-resolve: error (http 500", err)
        self.assertEqual([self.main()[0], self.main(brief + "x")[0]], [2, 2])

    def test_the_probe_of_a_credential_source(self):
        with mock.patch.object(tool.lib.sys, "platform", "linux"):
            self.assertEqual(self.main("--supports-credential-source", "macos-keychain")[:2], (1, "unsupported\n"))


if __name__ == "__main__":
    unittest.main()
