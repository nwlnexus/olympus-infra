# Inventory

The Ansible inventory is moving out of git: Hermes serves it (managed in IRIS under Groups and Variables), so
addresses and host variables stay private and access-controlled (olympus-sdk#1392). Until the migration diff is
empty both exist side by side:

| Path | What |
|---|---|
| `inventory/olympus.yml`, `inventory/group_vars/`, `inventory/host_vars/` | The static inventory. Still the one in use; removed in the follow-up PR. |
| `inventory-dynamic/hermes.py` | The dynamic inventory script (stdlib Python 3). Not on `ansible.cfg`'s inventory path yet. |
| `scripts/inventory-diff.sh` | Normalized diff of `ansible-inventory --list`, static against dynamic. |

## Why the script sits in `inventory-dynamic/` for now

`ansible.cfg` has `inventory = inventory/`, so a script placed there would be executed as a second source, and
Ansible would also load the static `group_vars/` next to it into the dynamic hosts, which would make the diff
meaningless. The script therefore lives in `inventory-dynamic/` while the static files exist.

Switch-over (one follow-up PR, after `scripts/inventory-diff.sh` reports `equal`):

1. `git rm -r inventory/olympus.yml inventory/group_vars inventory/host_vars`
2. `git mv inventory-dynamic/hermes.py inventory/hermes.py` (update the paths in this file, the tests and
   `scripts/inventory-diff.sh` defaults).
3. `ansible.cfg` keeps `inventory = inventory/`, which now holds only the script and this README. Playbook
   commands drop `-i inventory/olympus.yml`.

## Using the Hermes inventory

```bash
export HERMES_INVENTORY_TOKEN="$(op read '<reference to the inventory token item>')"   # your secret store
ansible-inventory -i inventory-dynamic/hermes.py --list
ansible-playbook -i inventory-dynamic/hermes.py playbooks/push/<playbook>.yml --check --diff
```

`HERMES_INVENTORY_TOKEN` is an API token with the `inventory:read` capability, minted in IRIS and stored in the
owner's secret store (1Password). Never put it in a file in this repository. The script never prints it.

| Variable | Default | Meaning |
|---|---|---|
| `HERMES_INVENTORY_TOKEN` | (required) | Bearer token with `inventory:read`. |
| `HERMES_URL` | `https://api.nwlnexus.io` | Hermes API base URL. Must be `https` (plain `http` only for loopback, for tests). |
| `XDG_CACHE_HOME` | `~/.cache` | Root of the last-good cache. |
| `HERMES_INVENTORY_TIMEOUT` | `10` | Request timeout in seconds. |
| `HERMES_INVENTORY_STRICT` | unset | `1` disables the cache fallback (the diff script sets it). |

### Cache

Every successful fetch is written atomically to `$XDG_CACHE_HOME/olympus-infra/inventory.json` (directory mode
0700, file mode 0600). If Hermes cannot be used (network error, timeout, non-200 answer, invalid JSON, a document
without `_meta.hostvars`, or no token) the script prints the cached copy and one warning on stderr that names the
cache age, for example `hermes inventory: WARNING Hermes answered HTTP 503; using the cached inventory, 3h old`.
With no usable cache it exits 1 with a message. The cache holds inventory values: keep it out of backups and
shared directories.

### Day 0

Hermes has to be up before this repository can read its inventory. The order on a fresh start is Cloudflare
(Workers, D1), then Hermes, then this repository. The Workers deploy (`edge-deploy.yml` in olympus-sdk) does not
use this inventory, so there is no cycle. If Hermes is down, the last-good cache keeps playbooks usable.

## Checking the migration

```bash
scripts/inventory-diff.sh            # paths that differ, never values; exit 0 equal, 1 different, 2 error
scripts/inventory-diff.sh --show     # also the values (local use only, not for CI logs)
```

Tests: `python3 tests/inventory-hermes/test_hermes.py` and `python3 tests/inventory-hermes/test_diff.py`.
