# olympus-os W11: Access application for Hermes's read-only host tools (host-mcp)

Part of the olympus-os plan (repository `nwlnexus/olympus-os`, plan `docs/plans/2026-12-13-w11-gatekeeper-mcp.md`
there; design in olympus-sdk `docs/plans/2026-12-13-w11-atlas-mcp-server.md`, step 4b). Hermes serves read-only host
tools at `https://host-mcp.nwlnexus.io/mcp` in the edge Worker, checking an Access JWT for its own application, as
`cluster-mcp` does. Olympus OS's MCP Gatekeeper (slug `mcp`) is its only OAuth client and registers (DCR) the redirect
URI `https://os.nwlnexus.io/gatekeeper/mcp/oauth`.

| Task | Model | Why |
| --- | --- | --- |
| Role entry, playbook value, guard, tests, docs | opus | Small, additive role change following an existing pattern (cluster-mcp) |

## Additive only

* New: the reusable policy `host-mcp-allow-owner` (Allow, owner e-mail) and the self-hosted application `host-mcp` on
  `host-mcp.nwlnexus.io`, Managed OAuth with DCR allowing exactly `https://os.nwlnexus.io/gatekeeper/mcp/oauth` (no
  claude.ai, no localhost or loopback).
* Origin worker, like cluster-mcp: no tunnel rule and no CNAME. DNS and TLS come from the edge Worker's custom domain
  (olympus-sdk `packages/iris/wrangler.jsonc` routes), not from this role.
* Not in any MCP portal (W11 decision D2): no MCP server, no portal entry. A guard refuses an MCP server whose URL is
  on the host-mcp domain, and any wildcard, claude.ai, localhost or loopback redirect on the application.
* Nothing else changes: not the other applications, policies, servers, portals, tokens, tunnel or DNS.

## Steps

1. Role default `cloudflare_access_host_mcp_app` (last in `cloudflare_access_applications`) with
   `cloudflare_access_host_mcp_oauth_allowed_redirect_uris: []`; the playbook sets it to the Olympus OS callback.
2. Guard in `tasks/compute-mcp.yml`.
3. Tests: `render.yml` (entry fields, owner-only policy, DCR body with the callback); `plan_test.py`
   `test_host_mcp_additive`: from the settled post-W4 state, `--check` writes nothing, the apply writes exactly the
   policy and the application (no DNS, no tunnel, no MCP object), a re-run writes nothing. Earlier additive tests
   keep their pre-W11 application list.
4. Playbook header, AGENTS.md.

## Owner steps (the agent does not run these)

Dry run (plan: `host-mcp-allow-owner` create, `host-mcp` create, everything else unchanged), apply, then copy the
printed `host-mcp: HOST_MCP_ACCESS_AUD` value into olympus-sdk `packages/iris/wrangler.jsonc` (a var, not a
secret). Commands in the PR and in olympus-os `docs/runbooks/atlas-mcp.md`.
