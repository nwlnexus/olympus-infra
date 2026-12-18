#!/usr/bin/env python3
"""Offline tests for inventory-dynamic/hermes.py (olympus-sdk#1392).

A stub HTTP server on 127.0.0.1 plays Hermes; the script runs as a subprocess with a temporary
XDG_CACHE_HOME. Hostnames and addresses are fake (documentation ranges). Standard library only:
    python3 tests/inventory-hermes/test_hermes.py
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "inventory-dynamic", "hermes.py")
TOKEN = "test-token-not-a-secret-0123456789"

DOC = {
    "_meta": {
        "hostvars": {
            "host-a": {"ansible_host": "192.0.2.10", "ansible_user": "ansible"},
            "host-b": {"ansible_host": "192.0.2.11"},
        }
    },
    "all": {"children": ["ungrouped", "pool"]},
    "pool": {"hosts": ["host-a", "host-b"], "vars": {"pool_flag": True}},
}


class Stub(BaseHTTPRequestHandler):
    mode = "ok"  # ok | 401 | 500 | badjson | shape | slow | redirect
    seen = []
    agents = []

    def do_GET(self):
        Stub.seen.append((self.path, self.headers.get("Authorization")))
        Stub.agents.append(self.headers.get("User-Agent"))
        mode = Stub.mode
        if mode == "slow":
            time.sleep(3)
        if mode == "401":
            return self._send(401, b'{"error":"unauthorized"}')
        if mode == "500":
            return self._send(500, b"boom")
        if mode == "badjson":
            return self._send(200, b"<html>not json")
        if mode == "shape":
            return self._send(200, json.dumps({"_meta": {"hostvars": []}}).encode())
        if mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.end_headers()
            return
        if self.path != "/v1/inventory/ansible" or self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self._send(401, b"{}")
        self._send(200, json.dumps(DOC).encode())

    def _send(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class HermesInventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Stub.mode = "ok"
        Stub.seen = []
        self._tmp = tempfile.TemporaryDirectory()
        self.cache_root = self._tmp.name
        self.cache = os.path.join(self.cache_root, "olympus-infra", "inventory.json")

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, *args, token=TOKEN, url=None, extra=None):
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": self.cache_root,
            "XDG_CACHE_HOME": self.cache_root,
            "HERMES_URL": url or self.url,
            "HERMES_INVENTORY_TIMEOUT": "1",
        }
        if token is not None:
            env["HERMES_INVENTORY_TOKEN"] = token
        env.update(extra or {})
        return subprocess.run([sys.executable, "-I", SCRIPT, *args], capture_output=True, text=True, env=env, timeout=30)

    def test_list_success_writes_cache(self):
        out = self.run_script("--list")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), DOC)
        self.assertEqual(out.stderr, "")
        self.assertEqual(Stub.seen, [("/v1/inventory/ansible", "Bearer " + TOKEN)])
        # Cloudflare refuses urllib's default User-Agent (error 1010); the script must send its own.
        self.assertEqual(Stub.agents[-1], "olympus-infra-inventory/1")
        with open(self.cache) as handle:
            self.assertEqual(json.load(handle), DOC)

    def test_cache_modes_and_atomic(self):
        self.assertEqual(self.run_script("--list").returncode, 0)
        self.assertEqual(stat.S_IMODE(os.stat(self.cache).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.cache)).st_mode), 0o700)
        self.assertEqual(os.listdir(os.path.dirname(self.cache)), ["inventory.json"])

    def test_host(self):
        out = self.run_script("--host", "host-a")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), DOC["_meta"]["hostvars"]["host-a"])

    def test_host_absent_is_empty(self):
        out = self.run_script("--host", "no-such-host")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), {})

    def test_unauthorized_without_cache_fails(self):
        Stub.mode = "401"
        out = self.run_script("--list")
        self.assertEqual(out.returncode, 1)
        self.assertEqual(out.stdout, "")
        self.assertIn("HTTP 401", out.stderr)
        self.assertIn("no usable cache", out.stderr)
        self.assertNotIn(TOKEN, out.stderr)

    def test_unauthorized_with_cache_falls_back(self):
        self.assertEqual(self.run_script("--list").returncode, 0)
        Stub.mode = "401"
        out = self.run_script("--list")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), DOC)
        self.assertEqual(len(out.stderr.strip().splitlines()), 1)
        self.assertIn("HTTP 401", out.stderr)
        self.assertRegex(out.stderr, r"cached inventory, \d+s old")
        self.assertNotIn(TOKEN, out.stderr)

    def test_timeout_falls_back_to_cache(self):
        self.assertEqual(self.run_script("--list").returncode, 0)
        Stub.mode = "slow"
        out = self.run_script("--host", "host-b")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), DOC["_meta"]["hostvars"]["host-b"])
        self.assertIn("cached inventory", out.stderr)

    def test_timeout_without_cache_fails(self):
        Stub.mode = "slow"
        out = self.run_script("--list")
        self.assertEqual(out.returncode, 1)
        self.assertIn("no usable cache", out.stderr)

    def test_server_error_bad_json_and_bad_shape_fall_back(self):
        self.assertEqual(self.run_script("--list").returncode, 0)
        for mode, text in (("500", "HTTP 500"), ("badjson", "not valid JSON"), ("shape", "_meta.hostvars")):
            Stub.mode = mode
            out = self.run_script("--list")
            self.assertEqual(out.returncode, 0, (mode, out.stderr))
            self.assertEqual(json.loads(out.stdout), DOC)
            self.assertIn(text, out.stderr)

    def test_bad_shape_does_not_overwrite_cache(self):
        self.assertEqual(self.run_script("--list").returncode, 0)
        Stub.mode = "shape"
        self.run_script("--list")
        with open(self.cache) as handle:
            self.assertEqual(json.load(handle), DOC)

    def test_missing_token_uses_cache_or_fails(self):
        out = self.run_script("--list", token=None)
        self.assertEqual(out.returncode, 1)
        self.assertIn("HERMES_INVENTORY_TOKEN is not set", out.stderr)
        self.assertEqual(Stub.seen, [])
        self.assertEqual(self.run_script("--list").returncode, 0)
        out = self.run_script("--list", token=None)
        self.assertEqual(out.returncode, 0)
        self.assertEqual(json.loads(out.stdout), DOC)
        self.assertIn("cached inventory", out.stderr)

    def test_corrupt_cache_is_no_cache(self):
        os.makedirs(os.path.dirname(self.cache), mode=0o700)
        with open(self.cache, "w") as handle:
            handle.write("{not json")
        Stub.mode = "500"
        out = self.run_script("--list")
        self.assertEqual(out.returncode, 1)
        self.assertIn("no usable cache", out.stderr)

    def test_redirect_is_not_followed(self):
        Stub.mode = "redirect"
        out = self.run_script("--list")
        self.assertEqual(out.returncode, 1)
        self.assertIn("HTTP 302", out.stderr)
        self.assertEqual(len(Stub.seen), 1)

    def test_strict_mode_ignores_cache(self):
        self.assertEqual(self.run_script("--list").returncode, 0)
        Stub.mode = "500"
        out = self.run_script("--list", extra={"HERMES_INVENTORY_STRICT": "1"})
        self.assertEqual(out.returncode, 1)
        self.assertEqual(out.stdout, "")
        self.assertIn("strict mode", out.stderr)

    def test_plain_http_to_non_loopback_is_refused_before_any_request(self):
        out = self.run_script("--list", url="http://192.0.2.1")
        self.assertEqual(out.returncode, 1)
        self.assertIn("https", out.stderr)
        self.assertNotIn(TOKEN, out.stderr)

    def test_usage_error(self):
        out = self.run_script()
        self.assertEqual(out.returncode, 2)

    def test_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))


if __name__ == "__main__":
    unittest.main(verbosity=2)
