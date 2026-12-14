#!/usr/bin/env python3
"""Offline test for roles/cloudflare-r2/tasks/find-token.yml (olympus-infra#178): a fake Cloudflare token list
with 3 pages (2 tokens per page); the bucket token is on the last page. The role must read every page."""
import json, os, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

PAGES = {1: [("a1", "other-1"), ("a2", "other-2")], 2: [("b1", "other-3"), ("b2", "other-4")], 3: [("c1", "other-5"), ("c2", "olympus-docs-publish")]}
SEEN = []

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        q = urlparse(self.path)
        page = int(parse_qs(q.query).get("page", ["1"])[0])
        SEEN.append(page)
        body = json.dumps({"success": True, "result": [{"id": i, "name": n} for i, n in PAGES.get(page, [])],
                           "result_info": {"page": page, "per_page": 2, "total_pages": 3, "count": 2, "total_count": 6}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ, ANSIBLE_FORCE_COLOR="0")
    out = subprocess.run(["ansible-playbook", "-i", here + "/inventory.yml", here + "/find-token.yml",
                          "-e", "api=http://127.0.0.1:%d" % srv.server_address[1]], capture_output=True, text=True, env=env)
    srv.shutdown()
    fails = []
    if out.returncode != 0: fails.append("playbook failed:\n" + out.stdout + out.stderr)
    if sorted(set(SEEN)) != [1, 2, 3]: fails.append("pages read: %s" % SEEN)
    for f in fails: print("FAIL", f)
    if fails: sys.exit(1)
    print("ok: pages read %s, token found on the last page" % SEEN)

main()
