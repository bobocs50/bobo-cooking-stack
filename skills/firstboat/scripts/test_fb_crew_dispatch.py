#!/usr/bin/env python3
"""Tests for fb_crew_dispatch.py. The table ROWS is test_crew_dispatch_validation of firstmate's tests/fm-bootstrap.test.sh
(https://github.com/kunchenguid/firstmate, Copyright (c) 2026 Kun Chen, MIT License; the notice stands in fb_crew_dispatch.py):
label ^ file ^ what is wrong with it, checked with the fields of the typed resolver on.
Run `python test_fb_crew_dispatch.py` (exit 0 or 1)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fb_crew_dispatch as dispatch  # noqa: E402
from fb_common import BAD_INPUT, REFUSED, FirstboatError  # noqa: E402

ROWS = r"""
malformed dispatch config is flagged^{"rules":[^malformed JSON
unverified dispatch harness is flagged^{"rules":[{"when":"anything","use":{"harness":"spaceship"}}],"default":{"harness":"codex"}}^unverified harness: spaceship
codex Luna max effort is accepted^{"rules":[{"when":"big feature","use":{"harness":"codex","model":"gpt-5.6-luna","effort":"max"}}]}^
codex unsupported model max effort is flagged^{"rules":[{"when":"big feature","use":{"harness":"codex","model":"gpt-5","effort":"max"}}]}^invalid effort: codex:max
unsupported grok max effort is flagged^{"rules":[{"when":"deep current work","use":{"harness":"grok","model":"grok-4","effort":"max"}}]}^invalid effort: grok:max
unsupported grok xhigh effort is flagged^{"rules":[{"when":"deep current work","use":{"harness":"grok","model":"grok-4","effort":"xhigh"}}]}^invalid effort: grok:xhigh
native pi ultra is accepted^{"rules":[],"default":{"harness":"pi","model":"codex-native/gpt-6-astra","effort":"ultra","provider":"codex"}}^
native signed pi ultra is accepted^{"rules":[{"when":"native reasoning","use":{"harness":"pi-signed","model":"codex-native/gpt-6-astra","effort":"ultra","provider":"codex"}}]}^
ordinary pi ultra is refused^{"default":{"harness":"pi","model":"openai-codex/gpt-6-astra","effort":"ultra","provider":"codex"}}^invalid effort: pi:ultra
missing native model ultra is refused^{"default":{"harness":"pi","effort":"ultra","provider":"codex"}}^invalid effort: pi:ultra
empty native model ultra is refused^{"default":{"harness":"pi","model":"codex-native/","effort":"ultra","provider":"codex"}}^invalid effort: pi:ultra
codex harness ultra is refused^{"default":{"harness":"codex","model":"codex-native/gpt-6-astra","effort":"ultra"}}^invalid effort: codex:ultra
pi max effort is accepted^{"rules":[{"when":"deep coding","use":{"harness":"pi","model":"openai-codex/gpt-5.6-sol","effort":"max","provider":"codex"}}]}^
pi-signed max effort is accepted^{"rules":[{"when":"signed coding","use":{"harness":"pi-signed","model":"openai-codex/gpt-5.6-sol","effort":"max","provider":"codex"}}]}^
muse shared efforts are accepted^{"rules":[{"when":"muse low","use":{"harness":"muse","effort":"low"}},{"when":"muse medium","use":{"harness":"muse","effort":"medium"}},{"when":"muse high","use":{"harness":"muse","effort":"high"}},{"when":"muse xhigh","use":{"harness":"muse","effort":"xhigh"}},{"when":"muse max","use":{"harness":"muse","effort":"max"}}]}^
unsupported muse ultra effort is flagged^{"rules":[{"when":"muse ultra","use":{"harness":"muse","effort":"ultra"}}]}^invalid effort: muse:ultra
agy model profile is accepted^{"rules":[{"when":"agy work","use":{"harness":"agy","model":"gemini-3.8-flash-high"}}]}^
gemini profile with explicit provider is accepted^{"rules":[{"when":"gemini work","use":{"harness":"gemini","model":"gemini-3.8-flash-high","provider":"google"}}]}^
agy low medium high efforts are accepted^{"rules":[{"when":"agy low","use":{"harness":"agy","effort":"low"}},{"when":"agy medium","use":{"harness":"agy","effort":"medium"}},{"when":"agy high","use":{"harness":"agy","effort":"high"}}]}^
unsupported agy xhigh effort is flagged^{"rules":[{"when":"agy xhigh","use":{"harness":"agy","effort":"xhigh"}}]}^invalid effort: agy:xhigh
unsupported agy max effort is flagged^{"rules":[{"when":"agy max","use":{"harness":"agy","effort":"max"}}]}^invalid effort: agy:max
kiro shared efforts are accepted^{"rules":[{"when":"kiro low","use":{"harness":"kiro","effort":"low"}},{"when":"kiro medium","use":{"harness":"kiro","effort":"medium"}},{"when":"kiro high","use":{"harness":"kiro","effort":"high"}},{"when":"kiro xhigh","use":{"harness":"kiro","effort":"xhigh"}},{"when":"kiro max","use":{"harness":"kiro","effort":"max"}}]}^
unsupported kiro ultra effort is flagged^{"rules":[{"when":"kiro ultra","use":{"harness":"kiro","effort":"ultra"}}]}^invalid effort: kiro:ultra
unsupported opencode effort is flagged^{"rules":[{"when":"opencode work","use":{"harness":"opencode","model":"anthropic/claude-sonnet-4-5","effort":"high","provider":"claude"}}]}^invalid effort: opencode:high
kimi model profile is accepted^{"rules":[{"when":"kimi work","use":{"harness":"kimi","model":"kimi-code/k3"}}]}^
unsupported kimi effort is flagged^{"rules":[{"when":"kimi work","use":{"harness":"kimi","model":"kimi-code/k3","effort":"high"}}]}^invalid effort: kimi:high
cursor model profile is accepted^{"rules":[{"when":"cursor work","use":{"harness":"cursor","model":"cursor-grok-4.5-high"}}]}^
unsupported cursor effort is flagged^{"rules":[{"when":"cursor work","use":{"harness":"cursor","model":"cursor-grok-4.5-high","effort":"high"}}]}^invalid effort: cursor:high
array use with quota-balanced is accepted^{"rules":[{"when":"big feature","use":[{"harness":"claude","model":"claude-sonnet-5","effort":"high"},{"harness":"codex","model":"gpt-5.5","effort":"high"}],"select":"quota-balanced"}]}^
top-level shared_quota true is accepted^{"shared_quota":true,"rules":[{"when":"big feature","use":{"harness":"claude"}}]}^
top-level shared_quota false is accepted^{"shared_quota":false,"rules":[{"when":"big feature","use":{"harness":"claude"}}]}^
non-boolean shared_quota is flagged^{"shared_quota":"yes","rules":[{"when":"big feature","use":{"harness":"claude"}}]}^shared_quota must be true or false when present
array use without select is accepted^{"rules":[{"when":"big feature","use":[{"harness":"claude"},{"harness":"codex"}]}]}^
one-element array use is accepted^{"rules":[{"when":"focused feature","use":[{"harness":"claude"}]}]}^
default array is accepted^{"default":[{"harness":"pi","model":"anthropic/claude-sonnet-5"},{"harness":"grok"}]}^
provider-less multi-provider profile remains accepted without opt-in^{"rules":[{"when":"cross-provider work","use":{"harness":"opencode","model":"anthropic/claude-sonnet-4-5"}}],"default":{"harness":"pi","model":"anthropic/claude-sonnet-5"}}^
one-element default array is accepted^{"default":[{"harness":"codex"}]}^
empty array use is flagged^{"rules":[{"when":"big feature","use":[]}]}^each rule needs at least one use profile
array profile without harness is flagged^{"rules":[{"when":"big feature","use":[{"model":"gpt-5.5"}]}]}^each use profile needs harness
array profile with malformed model is flagged^{"rules":[{"when":"big feature","use":[{"harness":"codex","model":5}]}]}^use profile model and effort must be non-empty strings, and provider must match ^[a-z0-9]+(-[a-z0-9]+)*\z when present
resolve fields are accepted^{"rules":[{"when":"hard design","approval":"captain","floor":{"scope":"model:fable","min_percent":20,"provider":"claude"},"use":[{"harness":"pi","model":"openai-codex/gpt-5.6-sol","provider":"codex"},{"harness":"codex","model":"gpt-5.6-sol","floor":{"scope":"all_models","min_percent":50}}]}],"default":[{"harness":"pi","model":"kimi-code/k3","provider":"kimi","floor":{"scope":"all_models","min_percent":10}}]}^
rule min_confidence is accepted^{"rules":[{"when":"hard design","min_confidence":0.9,"use":{"harness":"claude"}}]}^
rule min_confidence out of range is flagged^{"rules":[{"when":"hard design","min_confidence":1.2,"use":{"harness":"claude"}}]}^min_confidence must be a number from 0 through 1 when present
non-captain approval is flagged^{"rules":[{"when":"hard design","approval":"firstmate","use":{"harness":"claude"}}]}^approval must be "captain" when present
rule floor without provider is flagged^{"rules":[{"when":"hard design","floor":{"scope":"model:fable","min_percent":20},"use":{"harness":"claude"}}]}^rule floor needs scope, min_percent 0..100, and provider matching ^[a-z0-9]+(-[a-z0-9]+)*\z
rule floor uppercase provider is flagged^{"rules":[{"when":"hard design","floor":{"scope":"model:fable","min_percent":20,"provider":"CLAUDE"},"use":{"harness":"claude"}}]}^rule floor needs scope, min_percent 0..100, and provider matching ^[a-z0-9]+(-[a-z0-9]+)*\z
rule floor out of range is flagged^{"rules":[{"when":"hard design","floor":{"scope":"model:fable","min_percent":120,"provider":"claude"},"use":{"harness":"claude"}}]}^rule floor needs scope, min_percent 0..100, and provider matching ^[a-z0-9]+(-[a-z0-9]+)*\z
empty profile provider is flagged^{"rules":[{"when":"images","use":[{"harness":"pi","model":"openai-codex/gpt-5.6-sol","provider":""}]}]}^use profile model and effort must be non-empty strings, and provider must match ^[a-z0-9]+(-[a-z0-9]+)*\z when present
whitespace profile provider is flagged^{"rules":[{"when":"images","use":[{"harness":"pi","model":"openai-codex/gpt-5.6-sol","provider":" claude"}]}]}^use profile model and effort must be non-empty strings, and provider must match ^[a-z0-9]+(-[a-z0-9]+)*\z when present
newline profile provider is flagged^{"rules":[{"when":"images","use":[{"harness":"pi","model":"openai-codex/gpt-5.6-sol","provider":"claude\n"}]}]}^use profile model and effort must be non-empty strings, and provider must match ^[a-z0-9]+(-[a-z0-9]+)*\z when present
profile floor without scope is flagged^{"rules":[{"when":"images","use":[{"harness":"codex","floor":{"min_percent":50}}]}]}^use profile floor needs scope and min_percent 0..100
profile floor provider override is flagged^{"rules":[{"when":"images","use":{"harness":"codex","floor":{"scope":"all_models","min_percent":50,"provider":"claude"}}}]}^use profile floor needs scope and min_percent 0..100
profile quota_scope empty is flagged^{"rules":[{"when":"images","use":{"harness":"agy","quota_scope":""}}]}^use profile quota_scope must be a non-empty string when present
default profile quota_scope non-string is flagged^{"default":{"harness":"agy","quota_scope":3}}^default profile quota_scope must be a non-empty string when present
unknown select is flagged^{"rules":[{"when":"big feature","use":[{"harness":"claude"},{"harness":"codex"}],"select":"mystery"}]}^unknown select: mystery
array profile codex max without Luna model is flagged^{"rules":[{"when":"big feature","use":[{"harness":"codex","effort":"max"}]}]}^invalid effort: codex:max
empty default array is flagged^{"default":[]}^default needs at least one profile
non-object default array entry is flagged^{"default":["codex"]}^each default profile must be an object
default array profile without harness is flagged^{"default":[{"model":"gpt-5.5"}]}^each default profile needs harness
default array malformed effort is flagged^{"default":[{"harness":"codex","effort":3}]}^default profile model and effort must be non-empty strings, and provider must match ^[a-z0-9]+(-[a-z0-9]+)*\z when present
default profile floor without min_percent is flagged^{"default":[{"harness":"codex","floor":{"scope":"all_models"}}]}^default profile floor needs scope and min_percent 0..100
default profile floor provider override is flagged^{"default":{"harness":"codex","floor":{"scope":"all_models","min_percent":50,"provider":"claude"}}}^default profile floor needs scope and min_percent 0..100
"""
RULES = {"rules": [{"when": "A rote rename or a typo fix.", "use": {"harness": "claude", "model": "sonnet", "effort": "low"}, "why": "cheap"},
                   {"when": "A big or ambiguous feature.", "approval": "captain",
                    "use": [{"harness": "codex", "model": "gpt-5.5"}, {"harness": "claude", "model": "opus", "effort": "xhigh"}]},
                   {"when": "Fresh news.", "use": {"harness": "grok"}},
                   {"when": "Bulk edits.", "use": {"harness": "claude", "model": "haiku"}}],
         "default": {"harness": "claude", "effort": "medium"}}


class Case(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="fb-dispatch-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.repo = os.path.join(self.home, "repo")
        self.file = os.path.join(self.home, "config", "crew-dispatch.json")
        clean = {key: value for key, value in os.environ.items() if not key.startswith(("FM_DISPATCH", "TYPESAFE", "OPENROUTER", "OPENAI"))}
        patch = mock.patch.dict(os.environ, dict(clean, FIRSTBOAT_HOME=self.home), clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, rules, path=None):
        path = path or self.file
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(rules if isinstance(rules, str) else json.dumps(rules))

    def choose(self, kind="ship", **options):
        found = dispatch.choose(kind, "demo", self.repo, lambda: "the brief", **options)
        return found["model"], found["effort"], found["dispatch"]

    def refused(self, code, words, **options):
        with self.assertRaises(FirstboatError) as caught:
            self.choose(**options)
        self.assertEqual(caught.exception.code, code)
        self.assertIn(words, str(caught.exception))
        return caught.exception


class Validation(Case):
    def test_the_table_of_firstmate(self):
        rows = [row.split("^", 2) for row in ROWS.strip().split("\n")]
        self.assertGreater(len(rows), 60)
        for label, body, wrong in rows:
            with self.subTest(label):
                self.write(body)
                try:
                    dispatch.load_rules(self.file, typed=True)
                    said = ""
                except FirstboatError as error:
                    said = str(error)
                self.assertEqual(said, "CREW_DISPATCH: invalid %s - %s" % (self.file, wrong) if wrong else "")

    def test_without_the_resolver_its_fields_are_not_checked(self):
        self.write({"rules": [{"when": "x", "approval": "firstmate", "floor": {"scope": "all_models", "min_percent": 200, "provider": "CLAUDE"},
                               "use": {"harness": "claude", "provider": "Anthropic", "floor": {"scope": "all_models"}}}]})
        dispatch.load_rules(self.file)
        for rules, words in (({"rules": [{"when": "x", "use": {"harness": "codex", "model": 5}}]}, "use profile model and effort must be non-empty strings when present"),
                             ({"default": {"harness": "codex", "effort": 3}}, "default profile model and effort must be non-empty strings when present"),
                             ({"rules": [{"when": "x", "use": {"harness": "gemini"}}]}, "unverified harness: gemini")):
            self.write(rules)
            with self.assertRaises(FirstboatError) as caught:
                dispatch.load_rules(self.file)
            self.assertTrue(str(caught.exception).endswith(" - " + words), caught.exception)

    def test_the_preferred_provider(self):
        for value in ("null", '""', "5", '"CODEX"', '"co dex"', '"codex\\n"'):
            self.write('{"preferred_provider":%s}' % value)
            with self.assertRaisesRegex(FirstboatError, "preferred_provider must be a lowercase provider ID"):
                dispatch.load_rules(self.file)
        self.write({"preferred_provider": "codex"})
        dispatch.load_rules(self.file)


class Choose(Case):
    def test_no_file_is_firstboats_own_default(self):
        self.assertEqual(self.choose(), ("sonnet", None, "firstboat's default"))
        self.assertEqual(self.choose("scout", effort="high"), ("opus", "high", "firstboat's default"))
        self.refused(BAD_INPUT, "there is no rules file", rule="1")

    def test_a_named_model_wins_over_every_rule_and_a_broken_file(self):
        self.write("{")
        self.assertEqual(self.choose(model="fable", effort="max"), ("fable", "max", "named"))
        self.refused(BAD_INPUT, "one of them", model="fable", rule="1")
        self.refused(BAD_INPUT, "malformed JSON")

    def test_rules_are_never_silently_skipped(self):
        self.write(RULES)
        error = self.refused(REFUSED, "is active: choose the rule")
        self.assertEqual([row["rule"] for row in error.extra["rules"]], ["1", "2", "3", "4", "default"])
        self.assertEqual(error.extra["rules"][1], {"rule": "2", "when": "A big or ambiguous feature.", "use": ["codex/gpt-5.5", "claude/opus/xhigh"],
                                                   "approval": "captain"})

    def test_the_resolvers_clear_answer_picks(self):
        import fb_dispatch_resolve
        self.write(dict(RULES, shared_quota=True))
        os.environ["TYPESAFE_API_KEY"] = "x"
        sent = []

        def post(choice, confidence=0.9):
            chances = {name: 0.96 if name == choice else 0.01 for name in ("rule_1", "rule_2", "rule_3", "rule_4", "default")}
            reply = json.dumps({"model": "m", "answers": {"rule": {"choice": choice, "confidence": confidence, "probabilities": chances}}}).encode()
            return mock.patch.object(fb_dispatch_resolve, "post", lambda *args: sent.append(args) or (200, reply))

        with post("rule_1"):
            self.assertEqual(self.choose(), ("sonnet", "low", "rule 1, by the resolver, of " + self.file))
            self.assertEqual(self.choose(effort="max")[:2], ("sonnet", "max"))
            self.assertEqual(self.choose(rule="2")[0], "opus", "a named rule asks nobody")
        self.assertEqual(len(sent), 2)
        with post("default"):
            self.assertEqual(self.choose()[:2], ("sonnet", "medium"))
        with post("rule_3"):
            self.refused(REFUSED, "no profile with the harness claude")
        with post("rule_2"):
            self.assertIn("captain's explicit approval", self.refused(REFUSED, "the resolver: escalate").extra["resolver"])
        with post("rule_1", 0.2):
            self.assertEqual(len(self.refused(REFUSED, "the resolver: ambiguous").extra["rules"]), 5)

    def test_the_example_of_the_page_is_a_good_file(self):
        with open(os.path.join(HERE, "..", "dispatch.md"), encoding="utf-8") as handle:
            self.write(json.loads(handle.read().split("```json\n")[1].split("```")[0]))
        self.assertEqual(self.choose(rule="2")[:2], ("opus", "xhigh"))
        self.assertEqual(self.choose(rule="default")[:2], ("sonnet", None))

    def test_the_named_rule_gives_model_and_effort(self):
        self.write(RULES)
        self.assertEqual(self.choose(rule="1"), ("sonnet", "low", "rule 1 of " + self.file))
        self.assertEqual(self.choose(rule="2")[:2], ("opus", "xhigh"), "the first claude profile of the list")
        self.assertEqual(self.choose(rule="1", effort="high")[:2], ("sonnet", "high"), "a named effort wins")
        self.assertEqual(self.choose("scout", rule="default")[:2], ("opus", "medium"), "a profile without a model: firstboat's own")
        for rule in ("0", "5", "x", "-1", "\u00b2"):
            self.refused(BAD_INPUT, "has the rules 1 to 4, and default", rule=rule)

    def test_a_profile_no_crewmate_can_start_on_is_refused(self):
        self.write(RULES)
        self.refused(REFUSED, "no profile with the harness claude", rule="3")
        self.refused(REFUSED, "names the model haiku", rule="4")

    def test_a_file_with_only_a_default_picks_by_itself(self):
        self.write({"default": [{"harness": "claude", "model": "opus", "effort": "low"}]})
        self.assertEqual(self.choose(), ("opus", "low", "default of " + self.file))
        self.write({"rules": []})
        self.assertEqual(self.choose()[:2], ("sonnet", None))

    def test_the_projects_own_file_wins(self):
        self.write({"default": {"harness": "claude", "model": "opus"}})
        self.write({"default": {"harness": "claude", "model": "fable"}}, os.path.join(self.repo, ".firstclaude", "crew-dispatch.json"))
        self.assertEqual(self.choose()[0], "fable")

    def test_check_on_the_command_line(self):
        def check():
            done = subprocess.run([sys.executable, os.path.join(HERE, "fb_crew_dispatch.py"), "check", "--repo", self.repo], capture_output=True, timeout=30)
            return done.returncode, json.loads(done.stdout)
        self.assertEqual(check(), (0, {"ok": True, "file": None, "rules": []}))
        self.write(RULES)
        self.assertEqual((check()[0], len(check()[1]["rules"])), (0, 5))
        self.write("{")
        self.assertEqual(check()[0], BAD_INPUT)


if __name__ == "__main__":
    unittest.main()
