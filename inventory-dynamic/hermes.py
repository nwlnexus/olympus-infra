#!/usr/bin/env python3
"""Ansible dynamic inventory served by Hermes (olympus-sdk#1392).

Usage (Ansible calls it this way):
    hermes.py --list          the whole inventory as JSON (with _meta.hostvars)
    hermes.py --host <name>   the variables of one host ({} if unknown)

Environment:
    HERMES_INVENTORY_TOKEN    bearer token with the inventory:read capability (required)
    HERMES_URL                Hermes API base URL (default https://api.nwlnexus.io)
    XDG_CACHE_HOME            cache root (default ~/.cache); the cache is
                              $XDG_CACHE_HOME/olympus-infra/inventory.json
    HERMES_INVENTORY_TIMEOUT  request timeout in seconds (default 10)
    HERMES_INVENTORY_STRICT   set to 1 to never fall back to the cache (used by scripts/inventory-diff.sh)

A successful fetch refreshes the last-good cache. When Hermes cannot be reached (network error, non-200
answer, malformed document, missing token) the cached copy is used and a one-line warning goes to stderr.
Without a cache the script exits 1. The token is never printed.

Standard library only (Python 3.8+).
"""
import argparse
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_URL = "https://api.nwlnexus.io"
PATH = "/v1/inventory/ansible"
DEFAULT_TIMEOUT = 10.0
MAX_BYTES = 64 * 1024 * 1024
USER_AGENT = "olympus-infra-inventory/1"
LOOPBACK = ("localhost", "127.0.0.1", "::1")


class FetchError(Exception):
    """The live document could not be obtained or is not a usable inventory."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the bearer token must only go to the configured URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def cache_file():
    root = os.environ.get("XDG_CACHE_HOME")
    if not root or not os.path.isabs(root):
        root = os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(root, "olympus-infra", "inventory.json")


def validate(doc):
    if not isinstance(doc, dict):
        raise FetchError("inventory document is not a JSON object")
    meta = doc.get("_meta")
    if not isinstance(meta, dict) or not isinstance(meta.get("hostvars"), dict):
        raise FetchError("inventory document has no _meta.hostvars object")
    return doc


def timeout_seconds():
    try:
        value = float(os.environ.get("HERMES_INVENTORY_TIMEOUT", DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT
    return value if value > 0 else DEFAULT_TIMEOUT


def fetch():
    token = os.environ.get("HERMES_INVENTORY_TOKEN", "").strip()
    if not token:
        raise FetchError("HERMES_INVENTORY_TOKEN is not set")
    base = os.environ.get("HERMES_URL", "").strip() or DEFAULT_URL
    parts = urllib.parse.urlsplit(base)
    if parts.scheme == "http" and parts.hostname in LOOPBACK:
        pass
    elif parts.scheme != "https" or not parts.hostname:
        raise FetchError("HERMES_URL must be an https URL (http only for loopback)")
    url = base.rstrip("/") + PATH
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            # Cloudflare's bot check refuses urllib's default User-Agent (error 1010, HTTP 403).
            "User-Agent": USER_AGENT,
        },
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout_seconds()) as resp:
            if resp.status != 200:
                raise FetchError("Hermes answered HTTP %d" % resp.status)
            raw = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise FetchError("Hermes answered HTTP %d" % exc.code) from None
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise FetchError("Hermes unreachable (%s)" % (str(reason) or type(reason).__name__)) from None
    if len(raw) > MAX_BYTES:
        raise FetchError("Hermes answer is too large")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise FetchError("Hermes answer is not valid JSON") from None
    return validate(doc)


def write_cache(doc):
    path = cache_file()
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    fd, tmp = tempfile.mkstemp(prefix=".inventory.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_cache():
    path = cache_file()
    with open(path, "r", encoding="utf-8") as handle:
        doc = validate(json.load(handle))
    return doc, max(0, int(time.time() - os.stat(path).st_mtime))


def age_text(seconds):
    if seconds < 120:
        return "%ds" % seconds
    if seconds < 7200:
        return "%dm" % (seconds // 60)
    if seconds < 172800:
        return "%dh" % (seconds // 3600)
    return "%dd" % (seconds // 86400)


def load():
    try:
        doc = fetch()
    except FetchError as exc:
        if os.environ.get("HERMES_INVENTORY_STRICT") == "1":
            sys.stderr.write("hermes inventory: %s (strict mode, cache not used)\n" % exc)
            sys.exit(1)
        try:
            doc, age = read_cache()
        except (OSError, ValueError, FetchError):
            sys.stderr.write("hermes inventory: %s and there is no usable cache at %s\n" % (exc, cache_file()))
            sys.exit(1)
        sys.stderr.write(
            "hermes inventory: WARNING %s; using the cached inventory, %s old\n" % (exc, age_text(age))
        )
        return doc
    try:
        write_cache(doc)
    except OSError as exc:
        sys.stderr.write("hermes inventory: WARNING could not write the cache (%s)\n" % exc.strerror)
    return doc


def main(argv=None):
    parser = argparse.ArgumentParser(description="Ansible dynamic inventory from Hermes")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="print the whole inventory as JSON")
    group.add_argument("--host", metavar="HOST", help="print the variables of one host")
    args = parser.parse_args(argv)
    doc = load()
    if args.list:
        out = doc
    else:
        out = doc["_meta"]["hostvars"].get(args.host, {})
    json.dump(out, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
