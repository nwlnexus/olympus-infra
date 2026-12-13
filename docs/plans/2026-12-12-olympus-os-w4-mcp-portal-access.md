# olympus-os W4: let Olympus OS sign in to the owner MCP portal (additive)

Part of the olympus-os plan (repository `nwlnexus/olympus-os`, plan `docs/plans/2026-12-12-w4-mcp-portals.md` there).
Olympus OS's MCP portal Gatekeeper is an OAuth client of the owner portal `https://mcp.nwlnexus.io/mcp`. It
registers (DCR) the redirect URI `https://os.nwlnexus.io/gatekeeper/mcpportal/oauth`, which the portal's Access
application `mcp-portal-owner` must allow.

| Task | Model | Why |
| --- | --- | --- |
| Role variable, playbook value, additive test, docs | opus | Small change on Access apps this host's own sessions use |

## Additive only

* `mcp-portal-owner`: DCR `allowed_uris` goes from `["https://claude.ai/*"]` to
  `["https://claude.ai/*", "https://os.nwlnexus.io/gatekeeper/mcpportal/oauth"]`. Localhost and loopback stay on,
  policies, session and grant lifetimes stay as they are.
* Nothing else changes: not the memory, k8s-mcp or cluster-mcp applications (the portal, not Olympus OS,
  authenticates to them through `https://mcp.nwlnexus.io/servers-callback`, which they already allow), not the
  servers, the portals, their curation, the hosts portal, policies, tokens, tunnel or DNS.

## Steps

1. Role default `cloudflare_access_mcp_owner_portal_extra_redirect_uris: []`; the owner portal entry's
   `oauth_allowed_redirect_uris` is the shared default plus these. With the default empty, every existing run and
   the recorded fixtures are unchanged.
2. The playbook sets it to the Olympus OS callback.
3. Tests: `plan_test.py` `test_olympus_os_portal_redirect_additive`: from the settled post-W3 state, `--check`
   writes nothing; the apply writes exactly one `PUT` of `mcp-portal-owner` whose body differs from the current
   object only in `allowed_uris` (the old list kept, one URI added); a re-run writes nothing.
4. Playbook header and AGENTS.md.

## Owner steps (the agent does not run these)

Dry run, read the plan (one `update` of `mcp-portal-owner`, `diff_keys` the OAuth configuration only), apply, then
check memory recall from a fresh Claude Code session. Commands: olympus-os `docs/runbooks/mcp-portal.md`.
