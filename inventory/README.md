# Inventory

The Ansible inventory is not in git: Hermes serves it (managed in IRIS under Groups and Variables), so addresses,
host variables and 1Password item locations stay private and access-controlled (olympus-sdk#1392).

| Path | What |
|---|---|
| `inventory/hermes.py` | The dynamic inventory script (stdlib Python 3). `ansible.cfg` has `inventory = inventory/`, so every `ansible`, `ansible-playbook` and `ansible-inventory` run from this repository uses it without `-i`. |
| `scripts/inventory-diff.sh` | Normalized diff of `ansible-inventory --list`, a static inventory against Hermes. |

The static inventory (`inventory/olympus.yml`, `group_vars/`, `host_vars/`) was removed in the switch-over; git
history keeps it. A few keys took a new shape on the way into Hermes:

| Static key | Now |
|---|---|
| `ansible_ssh_private_key_file` (same everywhere) | `private_key_file` in `ansible.cfg` |
| `k3s_token_op_ref` | `k3s_join_op_item` (same meaning: a 1Password reference read on the controller) |
| `tailscale_oauth_client_secret` (a 1Password lookup) | `tailscale_oauth_op_item` + `tailscale_oauth_op_vault`; the lookup is the tailscale role default |

Role defaults hold no addresses or 1Password references either: those are inventory variables too (for example
`atlas_op_bootstrap_key_ref`, `ddclient_cf_op_item`, `eso_connect_op_item`, `litellm_*_op_ref`,
`baseline_firewall_lan_cidr`, `plex_ufw_lan_src`, `data_services_tailscale_ip`). A role that needs one and finds it
empty stops with a message.

The offline tests under `tests/` use a small fixture in `tests/fixtures/inventory/` with placeholder values.

## Using the Hermes inventory

```bash
export HERMES_INVENTORY_TOKEN="$(op read '<reference to the inventory token item>')"   # your secret store
ansible-inventory --list
ansible-playbook playbooks/push/<playbook>.yml --check --diff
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
scripts/inventory-diff.sh --static-rev <rev>          # static inventory from a git revision that still has it
scripts/inventory-diff.sh --static <path>             # or any inventory source on disk
scripts/inventory-diff.sh --static-rev <rev> --show   # also the values (local use only, not for CI logs)
```

Paths that differ are printed, never values (unless `--show`); exit 0 equal, 1 different, 2 error. `<rev>` is any
commit before the switch-over (`git log --diff-filter=D -1 --format=%h -- inventory/olympus.yml` names the
switch-over commit; use its parent, `<commit>^`). Remember the renamed keys above when reading the result.

Tests: `python3 tests/inventory-hermes/test_hermes.py` and `python3 tests/inventory-hermes/test_diff.py`.
