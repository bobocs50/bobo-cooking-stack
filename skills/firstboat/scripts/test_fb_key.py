#!/usr/bin/env python3
"""Tests of the limited keys: the fake boat's `api-key` (the real words of Boat) and Client.make_key / revoke_key. python test_fb_key.py"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_boat  # noqa: E402
import fb_common  # noqa: E402
import fb_fake_boat  # noqa: E402
import fb_land  # noqa: E402
import run_tests  # noqa: E402

FAKE = os.path.join(HERE, "fb_fake_boat.py")
ALL = ["sandbox.read", "exec", "file.read", "file.write", "sandbox.stop"]


class KeyCase(unittest.TestCase):
    def setUp(self):
        if not fb_fake_boat.bash():
            self.skipTest("the fake boat needs bash to run commands")
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="fbkey"))
        self.addCleanup(lambda: self.assertTrue(fb_land.remove_folder(self.root)))
        self.fake = os.path.join(self.root, "fake")
        os.makedirs(self.fake)
        self.a, self.b = self.new("A"), self.new("B")

    def run_boat(self, key, *argv):
        env = {k: v for k, v in os.environ.items() if k != "BOAT_API_KEY"}
        env["FAKE_BOAT_DIR"] = self.fake
        if key is not None:
            env["BOAT_API_KEY"] = key
        ran = subprocess.run([sys.executable, FAKE] + list(argv), env=env, capture_output=True, text=True, timeout=60)
        lines = [json.loads(line) for line in ran.stdout.splitlines() if line.startswith("{")]
        return ran.returncode, (lines[-1] if lines else {})

    def new(self, name):
        code, last = self.run_boat(None, "new", "--name", name, "--json")
        self.assertEqual(code, 0)
        return last["id"]

    def make(self, boats, actions=ALL, ttl="1h", name="k"):
        argv = ["api-key", "create", name]
        for ident in boats:
            argv += ["--sandbox", ident]
        code, last = self.run_boat(None, *(argv + ["--actions", ",".join(actions), "--ttl", ttl, "--json"]))
        self.assertEqual(code, 0, last)
        return last

    def refused(self, key, status, code, *argv):
        got, last = self.run_boat(key, *argv)
        self.assertEqual((got, last.get("status"), last.get("code")), (1, status, code), last)

    def text(self, name):
        with open(os.path.join(self.fake, name), encoding="utf-8") as handle:
            return handle.read()

    def test_create_shape_and_storage(self):
        made = self.make([self.a], ["sandbox.read"])
        self.assertEqual((made["id"], made["name"], made["actions"]), ("key_0000001", "k", ["sandbox.read"]))
        self.assertTrue(made["secret"].startswith("boat_"))
        self.assertNotIn(made["secret"], self.text("keys.json"))
        self.assertNotIn("secret", json.dumps(self.run_boat(None, "api-key", "list", "--json")[1]))

    def test_the_old_words_are_refused(self):
        for argv in (["keys", "create", "--name", "k", "--boats", self.a, "--rights", "look", "--expires-in", "60"], ["keys", "revoke", "key_0000001"]):
            self.assertEqual(self.run_boat(None, *argv)[0], 1)    # refused, whatever the words of the refusal
            self.assertFalse(os.path.exists(os.path.join(self.fake, "keys.json")))
        self.assertEqual(self.run_boat(None, "api-key", "create", "k", "--sandbox", self.a, "--rights", "look")[1].get("status"), 400)
        self.assertEqual(self.run_boat(None, "api-key", "create", "k", "--sandbox", self.a, "--actions", "exec", "--preset", "x")[1].get("status"), 400)
        self.assertEqual(self.run_boat(None, "api-key", "create", "k", "--sandbox", self.a, "--actions", "fly", "--ttl", "1h")[1].get("status"), 400)
        self.assertEqual(self.run_boat(None, "api-key", "create", "k", "--sandbox", self.a, "--actions", "exec", "--ttl", "90")[1].get("status"), 400)
        self.assertEqual(self.run_boat(None, "api-key", "create", "k", "--sandbox", "bx_99999999", "--actions", "exec", "--ttl", "1h")[1]["status"], 404)

    def test_five_actions_work(self):
        key = self.make([self.a])["secret"]
        self.assertEqual(self.run_boat(key, "list", "--json")[0], 0)
        self.assertEqual(self.run_boat(key, "info", self.a, "--json")[0], 0)
        code, last = self.run_boat(key, "exec", self.a, "echo hi", "--json")
        self.assertEqual((code, last["stdout"].strip()), (0, "hi"))
        put = os.path.join(self.root, "put.txt")
        with open(put, "w") as handle:
            handle.write("x\n")
        self.assertEqual(self.run_boat(key, "files", "put", self.a, put, "/home/user/f.txt", "--json")[0], 0)
        self.assertEqual(self.run_boat(key, "files", "get", self.a, "/home/user/f.txt", os.path.join(self.root, "got.txt"), "--json")[0], 0)
        self.assertEqual(self.run_boat(key, "stop", self.a, "--json")[0], 0)

    def test_every_other_command_is_refused_and_nothing_is_done(self):
        key = self.make([self.a])["secret"]
        before = self.text("boats.json")
        for argv in (["new", "--name", "x"], ["fork", self.a], ["resume", self.a], ["extend", self.a, "--ttl", "60"], ["delete", self.a, "--yes"],
                     ["snapshot", self.a, "s"], ["desktop", self.a], ["api-key", "create", "z", "--actions", "exec", "--ttl", "1h"],
                     ["api-key", "revoke", "key_0000001"], ["api-key", "list"]):
            self.refused(key, 403, "api_key_action_forbidden", *argv)
        self.assertEqual(self.text("boats.json"), before)

    def test_one_action_alone(self):
        key = self.make([self.a], ["exec"])["secret"]
        self.refused(key, 403, "api_key_action_forbidden", "list")
        self.refused(key, 403, "api_key_action_forbidden", "stop", self.a)
        self.assertEqual(self.run_boat(key, "exec", self.a, "true")[0], 0)

    def test_a_boat_not_named_is_forbidden_and_the_list_is_filtered(self):
        key = self.make([self.a])["secret"]
        self.refused(key, 403, "api_key_sandbox_forbidden", "exec", self.b, "true")
        self.assertEqual([row["id"] for row in self.run_boat(key, "list", "--json")[1]["sandboxes"]], [self.a])

    def test_without_a_sandbox_the_key_reaches_every_boat(self):
        key = self.make([])["secret"]
        self.assertEqual(self.run_boat(key, "exec", self.b, "true")[0], 0)

    def test_revoke_at_once_and_unknown_key(self):
        made = self.make([self.a])
        self.assertEqual(self.run_boat(None, "api-key", "revoke", made["id"], "--json"), (0, {"ok": True}))
        self.refused(made["secret"], 401, "api_key_revoked", "list")
        self.assertEqual(self.run_boat(None, "api-key", "revoke", "key_9999999")[1]["status"], 404)
        self.refused("boat_nonsense", 401, "api_key_invalid", "list")

    def test_expiry_by_the_clock(self):
        key = self.make([self.a], ttl="1h")["secret"]
        open(os.path.join(self.fake, "clock"), "w").write("3500")
        self.assertEqual(self.run_boat(key, "list")[0], 0)
        open(os.path.join(self.fake, "clock"), "w").write("3700")
        self.refused(key, 403, "api_key_expired", "list")

    def test_the_secret_is_never_logged(self):
        made = self.make([self.a])
        self.run_boat(made["secret"], "list")
        self.assertNotIn(made["secret"], self.text("calls.jsonl"))

    def test_no_key_is_all_rights(self):
        self.assertEqual(self.run_boat(None, "extend", self.a, "--ttl", "60")[0], 0)


class ClientKeys(KeyCase):
    """Client.make_key and revoke_key: the words they send, and what they refuse."""

    def client(self):
        os.environ["BOAT_BIN"], os.environ["FAKE_BOAT_DIR"] = FAKE, self.fake
        self.addCleanup(lambda: [os.environ.pop(name, None) for name in ("BOAT_BIN", "FAKE_BOAT_DIR")])
        return fb_boat.Client()

    def test_the_argv_is_the_real_one(self):
        client = self.client()
        seen = []
        real = client._call
        client._call = lambda argv, *a, **k: (seen.append(argv), real(argv, *a, **k))[1]
        ident, secret = client.make_key("night-1", [self.a, self.b], fb_boat.fb_common and ALL, 5 * 3600 + 1)
        self.assertEqual(seen[0], ["api-key", "create", "night-1", "--sandbox", self.a, "--sandbox", self.b, "--actions", ",".join(ALL), "--ttl", "6h",
                                   "--json"])
        client.revoke_key(ident)
        self.assertEqual(seen[1], ["api-key", "revoke", ident, "--json"])
        self.assertNotIn("--yes", seen[1])
        self.assertTrue(secret.startswith("boat_"))

    def test_the_ttl_is_whole_hours_rounded_up_and_at_least_one(self):
        client = self.client()
        with mock.patch.object(client, "_call", return_value=[{"id": "k1", "secret": "s"}]) as call:
            for seconds, want in ((1, "1h"), (3600, "1h"), (3601, "2h"), (36000, "10h")):
                client.make_key("n", [self.a], ALL, seconds)
                self.assertEqual(call.call_args[0][0][call.call_args[0][0].index("--ttl") + 1], want)
        with self.assertRaises(fb_common.FirstboatError):
            client.make_key("n", [self.a], ALL, 366 * 86400)

    def test_an_empty_list_of_boats_makes_no_key_and_no_call(self):
        client = self.client()
        with mock.patch.object(client, "_call") as call:
            with self.assertRaises(fb_common.FirstboatError) as caught:
                client.make_key("n", [], ALL, 3600)
        self.assertEqual((caught.exception.code, call.called), (fb_common.BAD_INPUT, False))
        self.assertFalse(os.path.exists(os.path.join(self.fake, "keys.json")))

    def test_a_missing_id_is_found_by_the_unique_name(self):
        client = self.client()
        open(os.path.join(self.fake, "noid"), "w").write("create")
        ident, secret = client.make_key("night-x", [self.a], ALL, 3600)
        self.assertEqual(ident, "key_0000001")
        client.revoke_key(ident)

    def test_no_id_anywhere_fails_and_names_the_key(self):
        client = self.client()
        open(os.path.join(self.fake, "noid"), "w").write("all")
        with self.assertRaises(fb_common.FirstboatError) as caught:
            client.make_key("night-y", [self.a], ALL, 3600)
        self.assertIn("night-y", str(caught.exception))
        self.assertNotIn("boat_", str(caught.exception))
        self.assertEqual(caught.exception.code, fb_common.UNREACHABLE)

    def test_a_lost_answer_names_the_key(self):
        client = self.client()
        with mock.patch.object(client, "_call", side_effect=fb_boat.Unreachable("lost")):
            with self.assertRaises(fb_common.FirstboatError) as caught:
                client.make_key("night-z", [self.a], ALL, 3600)
        self.assertIn("night-z", str(caught.exception))
        self.assertIn("api-key revoke", str(caught.exception))

    def test_an_answer_without_a_secret_is_an_error_that_names_the_key(self):
        client = self.client()
        with mock.patch.object(client, "_call", return_value=[{"id": "k1"}]):
            with self.assertRaises(fb_common.FirstboatError) as caught:
                client.make_key("night-q", [self.a], ALL, 3600)
        self.assertIn("night-q", str(caught.exception))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(4))
