# Claude Code Instructions — olympus-infra

> Part of **olympus-suite**. Suite-wide rules and the repo map come from the `olympus-suite` plugin (olympus-private marketplace); this file holds only this repo's own rules.

> Full context in `AGENTS.md`. This file covers Claude Code-specific operations.

## Running Playbooks

Atlas converge manages hosts day to day. Ansible here is run by hand: CI only validates (lint and the offline
render tests), it never applies. The roles that still matter are the Cloudflare Access role and the push
playbooks in `playbooks/push/`, run from this repo, `--check --diff` first. The inventory comes from Hermes
through `inventory/hermes.py` (needs `HERMES_INVENTORY_TOKEN`, see `inventory/README.md`).
There is no ansible-pull path any more (olympus-sdk#344).

```bash
ansible-playbook playbooks/push/<playbook>.yml --check --diff
```

Playbooks that need secrets live in the private olympus-sdk sibling repo (`../olympus-sdk/infra/`); load
secrets there with `direnv allow` and run them from that repo. For addresses, item locations and other
internal detail, see the private suite reference in olympus-sdk (docs/reference/suite-private-reference.md).

## Key Locations

| What | Where |
|---|---|
| Roles | `roles/<name>/tasks/main.yml` |
| Role defaults | `roles/<name>/defaults/main.yml` |
| Group variables (secret-bearing push, private) | olympus-sdk `infra/inventories/group_vars/` |
| Inventory (hosts, groups, vars) | Hermes, managed in IRIS (Groups, Variables); `inventory/hermes.py` reads it |
| Push playbooks | `playbooks/push/` |

## Rules

- Roles must be idempotent — running twice produces no changes on the second run
- Use `<role>_state: present|absent` pattern for toggling roles on/off
- Test with `--check --diff` before applying to production hosts
- This repo is public: no secrets or internal detail (see the suite rules)

## GitNexus

This repo has no GitNexus index on purpose: it is Ansible YAML, Jinja templates and shell, which GitNexus does not parse into code symbols (an index-only build on 2026-11-08 found none), so impact and detect_changes have nothing to analyse (olympus-sdk#836).
