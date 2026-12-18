#!/usr/bin/env python3
"""Offline tests for scripts/inventory-diff.sh (olympus-sdk#1392). The static side is a small fake inventory;
the dynamic side is inventory/hermes.py against a stub Hermes serving (a variation of) the same data.
Needs ansible-inventory and jq. Run: python3 tests/inventory-hermes/test_diff.py"""
import copy
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
DIFF = os.path.join(ROOT, "scripts", "inventory-diff.sh")
HERMES = os.path.join(ROOT, "inventory", "hermes.py")
STATIC = os.path.join(HERE, "static", "inventory.yml")
TOKEN = "test-token-not-a-secret"
SENTINEL = "sentinel-value-should-not-be-printed"


def static_document():
    out = subprocess.run(["ansible-inventory", "-i", STATIC, "--list"], capture_output=True, text=True, check=True, cwd=ROOT)
    return json.loads(out.stdout)


class Stub(BaseHTTPRequestHandler):
    doc = {}

    def do_GET(self):
        body = json.dumps(Stub.doc).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class DiffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.base = static_document()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def run_diff(self, doc, *args):
        Stub.doc = doc
        with tempfile.TemporaryDirectory() as cache:
            env = dict(os.environ, HERMES_URL=self.url, HERMES_INVENTORY_TOKEN=TOKEN, XDG_CACHE_HOME=cache)
            return subprocess.run(
                [DIFF, "--static", STATIC, *args], capture_output=True, text=True, env=env, cwd=ROOT, timeout=120
            )

    def test_equal_despite_ansible_noise(self):
        doc = copy.deepcopy(self.base)
        doc["pool"]["hosts"].reverse()
        doc["empty_group"] = {"hosts": []}
        doc["ungrouped"] = {"hosts": []}
        for vars_ in doc["_meta"]["hostvars"].values():
            vars_["ansible_local"] = {}
        out = self.run_diff(doc)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("equal (3 hosts", out.stdout)

    def test_difference_prints_paths_not_values(self):
        doc = copy.deepcopy(self.base)
        doc["_meta"]["hostvars"]["host-c"]["solo_secret_looking_value"] = "other-value"
        doc["_meta"]["hostvars"]["host-a"]["extra_var"] = "extra"
        del doc["_meta"]["hostvars"]["host-b"]["ansible_host"]
        out = self.run_diff(doc)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("changed:         _meta/hostvars/host-c/solo_secret_looking_value", out.stdout)
        self.assertIn("only in dynamic: _meta/hostvars/host-a/extra_var", out.stdout)
        self.assertIn("only in static:  _meta/hostvars/host-b/ansible_host", out.stdout)
        for text in (SENTINEL, "other-value", "192.0.2.11", "extra\n"):
            self.assertNotIn(text, out.stdout + out.stderr)

    def test_show_prints_values(self):
        doc = copy.deepcopy(self.base)
        doc["_meta"]["hostvars"]["host-c"]["solo_secret_looking_value"] = "other-value"
        out = self.run_diff(doc, "--show")
        self.assertEqual(out.returncode, 1)
        self.assertIn(SENTINEL, out.stdout)
        self.assertIn("other-value", out.stdout)

    def test_group_membership_difference(self):
        doc = copy.deepcopy(self.base)
        doc["pool"]["hosts"].remove("host-b")
        out = self.run_diff(doc)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("pool/hosts/", out.stdout)

    def test_dynamic_failure_is_a_tool_error_not_a_diff(self):
        with tempfile.TemporaryDirectory() as cache:
            env = dict(os.environ, HERMES_URL="http://127.0.0.1:1", HERMES_INVENTORY_TOKEN=TOKEN, XDG_CACHE_HOME=cache,
                       HERMES_INVENTORY_TIMEOUT="1")
            out = subprocess.run([DIFF, "--static", STATIC], capture_output=True, text=True, env=env, cwd=ROOT, timeout=120)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertNotIn(TOKEN, out.stdout + out.stderr)

    def test_static_side_is_required(self):
        out = subprocess.run([DIFF], capture_output=True, text=True, cwd=ROOT, timeout=60, check=False)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("--static PATH or --static-rev REV", out.stderr)

    def test_static_from_a_git_revision(self):
        # A throwaway repository whose first commit holds the static inventory and whose second removed it,
        # like the switch-over: --static-rev HEAD^ diffs against the inventory that is gone from the tree.
        Stub.doc = copy.deepcopy(self.base)
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as cache:
            repo = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(repo, "scripts"))
            shutil.copy(DIFF, os.path.join(repo, "scripts"))
            shutil.copytree(os.path.join(HERE, "static"), os.path.join(repo, "inventory"))
            os.rename(os.path.join(repo, "inventory", "inventory.yml"), os.path.join(repo, "inventory", "olympus.yml"))
            git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-qm", "static"], check=True)
            subprocess.run([*git, "rm", "-rq", "inventory"], check=True)
            subprocess.run([*git, "commit", "-qm", "switch-over"], check=True)
            env = dict(os.environ, HERMES_URL=self.url, HERMES_INVENTORY_TOKEN=TOKEN, XDG_CACHE_HOME=cache)
            script = os.path.join(repo, "scripts", "inventory-diff.sh")
            out = subprocess.run([script, "--static-rev", "HEAD^", "--dynamic", HERMES], capture_output=True, text=True,
                                 env=env, cwd=repo, timeout=120, check=False)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("equal (3 hosts", out.stdout)
            out = subprocess.run([script, "--static-rev", "HEAD", "--dynamic", HERMES], capture_output=True, text=True,
                                 env=env, cwd=repo, timeout=120, check=False)
            self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
            self.assertIn("cannot read the static inventory at HEAD", out.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
