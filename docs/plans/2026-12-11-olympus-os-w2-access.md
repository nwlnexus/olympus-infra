# olympus-os W2: Access application for os.nwlnexus.io

Part of the olympus-os deployment plan (repository `nwlnexus/olympus-os`, plan
`docs/plans/2026-12-11-w2-access-deploy.md` there). This repository's share: the Access application.

| Task | Model | Why |
| --- | --- | --- |
| Role entry, tests, docs | opus | Small, additive role change following an existing pattern (cluster-mcp) |

## Steps

1. Confirm `os.nwlnexus.io` is unused: no hits in this repository or olympus-gitops, `NXDOMAIN` in DNS.
2. Add `cloudflare_access_olympus_os_app` to `roles/cloudflare-access/defaults/main.yml` and append it
   to `cloudflare_access_applications`: name `olympus-os`, domain `os.nwlnexus.io`, policy prefix
   `olympus-os-`, origin `worker` (the router Worker's Custom Domain owns DNS and TLS, so no tunnel rule
   and no CNAME), no service tokens, no OAuth redirect URIs. The policy is the role's owner-only
   `olympus-os-allow-owner` from `cloudflare_access_owner_emails`.
3. Tests: `tests/cloudflare-access/render.yml` asserts the filled-in entry; `plan_test.py` checks its
   policy and app bodies, no DNS and no tunnel writes, the printed `access.issuer` / `access.audience`,
   and (`test_olympus_os_additive`) that from the pre-W2 state (memory, k8s-mcp, cluster-mcp, portals
   on) `--check` writes nothing and the apply writes exactly the `olympus-os-allow-owner` policy and the
   `olympus-os` application, then nothing on a re-run.
4. Playbook header and `AGENTS.md` mention the new app.
5. The owner runs the playbook (`--check --diff`, then apply) and copies the printed values into
   olympus-os `deployment.jsonc`.

## Not in this change

No existing application, policy, token, tunnel rule or DNS record changes. No API token change: the
existing token's Access Apps and Policies Edit covers it; it needs no DNS permission for this app.
