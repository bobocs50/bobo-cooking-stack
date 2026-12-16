#!/usr/bin/env python3
"""Tests of the limited keys of the fake boat. python test_fb_key.py"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fb_fake_boat  # noqa: E402
import fb_land  # noqa: E402
import run_tests  # noqa: E402

FAKE = os.path.join(HERE, "fb_fake_boat.py")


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

    def make(self, boats, rights, seconds=3600):
        code, last = self.run_boat(None, "keys", "create", "--name", "k", "--boats", ",".join(boats), "--rights", ",".join(rights),
                                   "--expires-in", str(seconds), "--json")
        self.assertEqual(code, 0, last)
        return last

    def refused(self, key, status, code, *argv):
        got, last = self.run_boat(key, *argv)
        self.assertEqual((got, last.get("status"), last.get("code")), (1, status, code), last)

    def text(self, name):
        with open(os.path.join(self.fake, name), encoding="utf-8") as handle:
            return handle.read()

    def test_create_shape_and_storage(self):
        made = self.make([self.a], ["look"])
        self.assertEqual((made["event"], made["id"], made["boats"], made["rights"]), ("key", "key_0000001", [self.a], ["look"]))
        self.assertTrue(made["key"].startswith("boat_") and len(made["key"]) >= 35 and made["key"][5:].isalnum())
        self.assertNotIn(made["key"], self.text("keys.json"))
        self.assertNotIn("key", self.run_boat(None, "keys", "list", "--json")[1]["keys"][0])
        self.assertNotIn(made["key"], self.run_boat(None, "keys", "list", "--json")[1].__str__())

    def test_create_refuses_unknown_right_and_boat(self):
        self.assertEqual(self.run_boat(None, "keys", "create", "--boats", self.a, "--rights", "fly", "--expires-in", "9")[1]["status"], 400)
        self.assertEqual(self.run_boat(None, "keys", "create", "--boats", "bx_99999999", "--rights", "look", "--expires-in", "9")[1]["status"], 404)

    def test_five_rights(self):
        key = self.make([self.a], ["look", "run", "read", "write", "stop"])["key"]
        src = os.path.join(self.root, "src.txt")
        out = os.path.join(self.root, "out.txt")
        with open(src, "w") as handle:
            handle.write("hi")
        self.assertEqual(self.run_boat(key, "info", self.a, "--json")[0], 0)
        self.assertEqual([row["id"] for row in self.run_boat(key, "list", "--json")[1]["sandboxes"]], [self.a])
        code, last = self.run_boat(key, "exec", self.a, "echo yes")
        self.assertEqual((code, last["stdout"].strip()), (0, "yes"))
        self.assertEqual(self.run_boat(key, "files", "put", self.a, src, "/home/user/x.txt")[0], 0)
        self.assertEqual(self.run_boat(key, "files", "get", self.a, "/home/user/x.txt", out)[0], 0)
        with open(out) as handle:
            self.assertEqual(handle.read(), "hi")
        self.assertEqual(self.run_boat(key, "stop", self.a, "--json")[0], 0)

    def test_each_right_alone(self):
        for right, argv in (("look", ["info", "{a}"]), ("run", ["exec", "{a}", "true"]), ("read", ["files", "get", "{a}", "/home/user/x", "o"]),
                            ("write", ["files", "put", "{a}", "o", "/home/user/x"]), ("stop", ["stop", "{a}"])):
            key = self.make([self.a], [right])["key"]
            for other, other_argv in (("look", ["info", "{a}"]), ("run", ["exec", "{a}", "true"]), ("stop", ["stop", "{a}"])):
                if other != right:
                    self.refused(key, 403, "key_scope", *[word.format(a=self.a) for word in other_argv])
            self.assertNotEqual(self.run_boat(key, *[word.format(a=self.a) for word in argv])[1].get("code"), "key_scope")

    def test_other_commands_refused_and_nothing_done(self):
        key = self.make([self.a], ["look", "run", "read", "write", "stop"])["key"]
        before = self.text("boats.json")
        for argv in (["new", "--name", "X"], ["fork", self.a], ["resume", self.a], ["extend", self.a, "--ttl", "9"],
                     ["delete", self.a, "--yes"], ["snapshot", self.a, "s"], ["desktop", self.a], ["limits"], ["billing"],
                     ["keys", "create", "--boats", self.a, "--rights", "look"], ["keys", "revoke", "key_0000001"], ["keys", "list"],
                     ["delete", self.b, "--yes"], ["fork", self.b]):
            self.refused(key, 403, "key_scope", *argv)
        self.assertEqual(self.text("boats.json"), before)

    def test_boat_not_named(self):
        key = self.make([self.a], ["look", "run", "read", "write", "stop"])["key"]
        before = self.text("boats.json")
        for argv in (["info", self.b], ["exec", self.b, "true"], ["stop", self.b], ["files", "get", self.b, "/home/user/x", "o"],
                     ["files", "put", self.b, "o", "/home/user/x"], ["info", "bx_99999999"]):
            self.refused(key, 404, "sandbox_not_found", *argv)
        self.assertEqual(self.text("boats.json"), before)

    def test_list_is_filtered(self):
        key = self.make([self.b], ["look"])["key"]
        self.assertEqual([row["id"] for row in self.run_boat(key, "list", "--json")[1]["sandboxes"]], [self.b])
        self.assertEqual(len(self.run_boat(None, "list", "--json")[1]["sandboxes"]), 2)

    def test_revoke_at_once(self):
        made = self.make([self.a], ["look"])
        self.assertEqual(self.run_boat(made["key"], "info", self.a)[0], 0)
        self.assertEqual(self.run_boat(None, "keys", "revoke", made["id"], "--json"), (0, {"ok": True}))
        self.refused(made["key"], 401, "key_revoked", "info", self.a)
        self.assertEqual(self.run_boat(None, "keys", "revoke", "key_9999999")[1]["status"], 404)

    def test_unknown_key(self):
        self.refused("boat_nonsense", 401, "key_invalid", "info", self.a)

    def test_expiry_by_the_clock(self):
        key = self.make([self.a], ["look"], 100)["key"]
        self.assertEqual(self.run_boat(key, "info", self.a)[0], 0)
        with open(os.path.join(self.fake, "clock"), "w") as handle:
            handle.write("200")
        self.refused(key, 401, "key_expired", "info", self.a)
        self.assertEqual(self.run_boat(None, "info", self.a)[0], 0)

    def test_key_text_is_not_logged(self):
        key = self.make([self.a], ["look"])["key"]
        self.run_boat(key, "info", self.a)
        self.run_boat(key, "new")
        for name in os.listdir(self.fake):
            path = os.path.join(self.fake, name)
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as handle:
                    self.assertNotIn(key, handle.read(), name)
        self.assertIn('"new"', self.text("calls.jsonl"))

    def test_no_key_is_all_rights(self):
        self.assertEqual(self.run_boat(None, "extend", self.a, "--ttl", "99")[0], 0)
        self.assertEqual(self.run_boat(None, "limits")[0], 0)
        self.assertEqual(self.run_boat(None, "delete", self.b, "--yes")[0], 0)
        self.assertEqual(self.run_boat(None, "new", "--name", "C")[0], 0)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main()
    sys.exit(run_tests.in_parts(6))
