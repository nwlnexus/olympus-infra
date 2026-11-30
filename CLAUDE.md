# Claude Code Instructions — olympus-infra

> Full context in `AGENTS.md`. This file covers Claude Code-specific operations.

> Push playbooks and inventories live in `../olympus-sdk/infra/`. Load secrets with `direnv allow`
> in that repo before running push commands.

## Running Playbooks

Push playbooks (from olympus-sdk):

```bash
# From olympus-sdk directory
ansible-playbook -i infra/inventories/management-hub.yml \
  -e @infra/group_vars/all.yml \
  infra/push-playbooks/management-bootstrap.yml \
  --cfg infra/management-hub-push.cfg

# Dry-run first
ansible-playbook ... --check --diff
```

Hosts are managed by atlas converge plus the push playbooks in `playbooks/push/` (run
from this repo with `-i inventory/olympus.yml`, `--check --diff` first). There is no
ansible-pull path any more (olympus-sdk#344).

## Key Locations

| What | Where |
|---|---|
| Roles | `roles/<name>/tasks/main.yml` |
| Role defaults | `roles/<name>/defaults/main.yml` |
| Group variables (push) | `../olympus-sdk/infra/inventories/group_vars/` |
| Inventory vars | `inventory/group_vars/`, `inventory/host_vars/` |
| Push playbooks | `playbooks/push/` |

## Rules

- Roles must be idempotent — running twice produces no changes on the second run
- Use `<role>_state: present|absent` pattern for toggling roles on/off
- Test with `--check --diff` before applying to production hosts
- This repo is public — never commit secrets, tokens, or private IPs

## GitNexus

This repo has no GitNexus index on purpose: it is Ansible YAML, Jinja templates and shell, which GitNexus does not parse into code symbols (an index-only build on 2026-11-08 found none), so impact and detect_changes have nothing to analyse (olympus-sdk#836).
