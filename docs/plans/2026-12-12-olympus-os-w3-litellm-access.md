# olympus-os W3: Access application for llm.nwlnexus.io (LiteLLM for Cloudflare OS)

Part of the olympus-os plan (repository `nwlnexus/olympus-os`, plan `docs/plans/2026-12-12-w3-models.md` there).
This repository's share: the Access application, its service token, the tunnel rule and the CNAME.

| Task | Model | Why |
| --- | --- | --- |
| Role entry, per-application keys, tests, docs | opus | Small role change following the existing pattern |

## Steps

1. Name check: `llm.nwlnexus.io` answers NXDOMAIN from the zone's Cloudflare nameserver (beth.ns.cloudflare.com)
   and 1.1.1.1, no wildcard, and no hits in olympus-gitops, olympus-infra, olympus-os or olympus-sdk. Owner chose it
   2026-12-12.
2. Two new per-application keys in `roles/cloudflare-access`:
   * `owner_policy` (default true): false builds no `<prefix>allow-owner`, so the service tokens are the only way in.
     An entry with `owner_policy: false` and no `service_token_hosts` is refused (nobody could reach it).
   * `managed_oauth` (default `cloudflare_access_managed_oauth`): off for a machine-only application, so a request
     without the token is refused instead of being offered OAuth discovery.
3. Entry `cloudflare_access_litellm_app`: `litellm` on `llm.nwlnexus.io`, tunnel rule straight to
   `http://litellm.inference.svc.cluster.local:4000` (olympus-gitops admits the cloudflared pods on 4000), proxied
   CNAME, service token `cloudflare-os-llm` (prefix `cloudflare-os-`, host `llm`) written to 1Password
   `Dev/litellm-access-tokens` fields `llm-id` / `llm-secret`, `owner_policy: false`, `managed_oauth: false`.
4. Tests: `render.yml` asserts the filled-in entry, its policies (only `litellm-service-auth` with exactly that
   token), its application (one policy, OAuth off), its tunnel rule, and the refusal of an entry with no way in.
   `plan_test.py` `test_litellm_additive`: from the settled post-W2 state, `--check` writes nothing; the apply
   writes exactly the token, the policy, the application, the tunnel configuration and the CNAME; a re-run writes
   nothing. Memory's recorded requests are unchanged.
5. Playbook header: commands through `uvx --from ansible-core`, and no more advice to strip OP_* variables.

## Owner steps (the agent does not run these)

The dry run first, read the plan (one token, one policy, one app, one tunnel rule, one CNAME), then the apply.
The printed team domain and AUD are not needed for LiteLLM.

## Done when (W3)

A request to `https://llm.nwlnexus.io/v1/models` without the service token is refused by Access; with the token
and the `cloudflare-os` LiteLLM key it answers.
