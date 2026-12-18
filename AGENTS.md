# olympus-infra — Agent Context

Public repo containing Ansible roles and push playbooks for the Olympus homelab.
Hosts are managed by atlas converge plus the push playbooks in `playbooks/push/`; the
ansible-pull path (pull playbooks, pull inventories, the `ansible-pull` role) was retired
in olympus-sdk#344. This repo stays public, so it holds no secrets.

Push playbooks that need secrets live in the private `olympus-sdk` sibling repo.

## Repository Structure

```text
olympus-infra/
├── roles/                    # All shared Ansible roles
│   ├── atlas                 # Atlas daemon/package management
│   ├── baseline              # Baseline host health and identity checks
│   ├── bootstrap-user        # Create ansible user, SSH keys, sudo
│   ├── tailscale             # Install + configure Tailscale
│   ├── k3s                   # Install k3s (single-node or HA)
│   ├── traefik               # Traefik ingress (Helm, for standalone hosts)
│   ├── cloudflared           # Cloudflare Tunnel daemon
│   ├── cloudflared-k8s       # cloudflared as k8s Deployment (via Helm)
│   ├── cloudflare-access     # API-only: Access apps/policies/service tokens, tunnel rules + DNS for memory.nwlnexus.io (olympus-sdk#736) and k8s-mcp.nwlnexus.io (#916), cluster-mcp + os.nwlnexus.io (Worker origins, olympus-os W2), llm.nwlnexus.io (LiteLLM, service token only, olympus-os W3), host-mcp (Worker origin, olympus-os W11), app.nwlnexus.io (IRIS, Worker origin, Heimdall only, olympus-os W12); MCP servers memory + k8s, portals owner + hosts (#923, #929)
│   ├── flux                  # Flux CD bootstrap
│   ├── eso-bootstrap         # ExternalSecret for cluster secrets
│   ├── external-dns          # external-dns Helm deployment
│   ├── cert-manager          # cert-manager Helm deployment
│   ├── data-services         # data-hub retired-service cleanup, wired networking; Postgres (retired on data-hub)
│   ├── iscsi                 # iSCSI prerequisites for QNAP-backed storage
│   ├── ollama                # Ollama (retired on data-hub 2026-10-27; kept for rollback)
│   ├── llama-server          # llama.cpp llama-server, one LaunchDaemon per model + watchdog (macOS)
│   ├── inference-server      # llama.cpp llama-server on Ubuntu (systemd, Vulkan/ROCm) for the GEEKOM A9: units, watchdog timer, TTM kernel params
│   ├── qnap-csi-bootstrap    # QNAP CSI/Trident bootstrap on the k3s primary
│   ├── homebrew              # Homebrew (macOS)
│   ├── ddclient              # Dynamic DNS client
│   ├── common                # Common OS setup (packages, sysctl, etc.)
│   └── node-prereqs          # k3s node prerequisites
├── playbooks/
│   ├── data-services.yml     # Push playbook for data-hub: data-services + llama-server
│   └── push/                 # Push playbooks (bootstrap-host, join-k3s-*, k3s ops, Cloudflare)
└── inventory/
    ├── group_vars/           # Variables per group (all.yml, data_hub.yml, etc.)
    ├── host_vars/            # Variables per host
    └── olympus.yml           # Unified push inventory: k3s, data tier, provisioning
inventory-dynamic/hermes.py   # Hermes-served dynamic inventory (olympus-sdk#1392); replaces inventory/ after migration, see inventory/README.md
```

## Managed Hosts

| Host | OS | Role |
|---|---|---|
| olympus | Ubuntu on onode-030c31/0312ce/0314ac, onode-0636e4/062caa, plus naraka-01 | Single k3s HA cluster: control-plane (embedded etcd) on the five onodes, naraka-01 as a general worker (k3s agent, no taint; 4 CPUs / 127 GiB) |
| data-hub | macOS (Apple Silicon) | Native data tier and model host; **not** a k8s node |
| styx | Retired | Decommissioned October 2026; its pull playbook, inventory and host vars were removed with ansible-pull (olympus-sdk#344) |
| management-hub | Retired | Historical context only; do not add new services here |

### k3s server pools (inventory/olympus.yml)

| Group | Hosts | Notes |
|---|---|---|
| `compute_hub` | onode-030c31 (cluster-init), onode-0312ce, onode-0314ac | Default compute pool, untainted. Carries the cluster-scoped one-shot roles (1Password Connect, ESO, cloudflared-k8s, Trident bootstrap) on the primary. |
| `agent_services` | onode-0636e4 (.11), onode-062caa (.12) | HW9 (olympus-sdk#567): etcd members too (5 in all), but labelled and tainted `olympus.io/role=agent-services(:NoSchedule)`; only memory and inference are pinned there (the ARC runners stay on `compute_hub`, owner decision 2026-10-28). Bootstrapped with `playbooks/push/bootstrap-host.yml`, joined one at a time with `playbooks/push/join-k3s-server.yml`. |
| `k3s_mac_agents` | mmini-01-vm, mmini-02-vm | Linux arm64 Tart VMs on the Mac minis (olympus-sdk#694, H20). k3s agents only (never in `k3s_servers`), labelled `olympus.io/host=mac-mini` + `olympus.io/mac-host=<mac>`, tainted `olympus.io/arch=arm64:NoSchedule`. `node_ip` comes from the DHCP reservation (host_vars TODO). Bootstrapped with `bootstrap-host.yml`, joined one at a time with `playbooks/push/join-k3s-agent.yml`; runbook `docs/runbooks/2026-10-31-k3s-agent-mac-mini-vms.md`. |
| `k3s_servers` | parent of both | Every etcd member; `playbooks/push/kube-vip.yml` targets it. |
| `k3s_agents` | naraka-01 | General worker since olympus-sdk#567: no `olympus.io/role` label or taint (the old `management-hub` placement is retired, and so is its pull inventory). The ARC runner sets exclude it by hostname (4 CPUs). `join-naraka-agent.yml` refuses any other host. |

The old `compute-hub`/`management-hub` split has converged into the single
`olympus` cluster. Ansible changes should target the live `olympus` inventory
unless a legacy playbook explicitly says otherwise.

### data-hub data tier (retired)

`data-hub` runs host-native services because Apple Silicon GPU/Metal acceleration
is not available to Linux containers. After the 2026-10-20 decommission
(olympus-sdk#446) and olympus-sdk#701 the only data-tier-era service left is:

| Service | Port | Notes |
|---|---:|---|
| llama-server | 8082-8083 | Fallback behind the A9 (coder-light, embed); see "data-hub serving profile" |

PostgreSQL is retired (olympus-sdk#701, no client since 2026-06-27):
`data_services_postgres_state: absent` makes `tasks/macos-postgres-retire.yml` retire
`com.olympus.postgres` (via `tasks/macos-retire-daemon.yml`), delete
`/usr/local/bin/postgres-serve` and uninstall Homebrew `postgresql@16`. The data
directory `/opt/olympus/data/postgres` and the built-in `_postgres` account are kept.
The role default stays `present` (account, directories, LaunchDaemon). ClickHouse, Redis and the QNAP
archive NFS mount (`com.olympus.nfs._Volumes_ai-hub-data`) were unused (no data,
no clients) and are gone: `tasks/macos-legacy-cleanup.yml` boots out, disables and
deletes their LaunchDaemons (`data_services_retired_daemons`) on any host that
still has them, and keeps the data directories. Redpanda and Colima are retired
the same way (`/opt/olympus/{config,data,logs}/redpanda` and the `_redpanda` user
are removed; set `data_services_remove_redpanda_user: false` to keep the user).

Operational constraints:

- `data_services_tailscale_ip` is the host's tailnet address (see the private suite reference in olympus-sdk (docs/reference/suite-private-reference.md)); services bind to tailnet
  addresses or allow the Tailscale CGNAT range instead of public interfaces.
- Every data-hub LaunchDaemon that binds the tailnet IP (llama-server; formerly Postgres
  and LiteLLM) starts through a wrapper that waits for that address and has `KeepAlive`
  plus `ThrottleInterval`. At the 2026-07-05 boot Postgres started before tailscaled and
  bound `127.0.0.1` only, unnoticed for 3.5 months.
- Secrets are not stored in this public repo. The push wrapper in the private
  `olympus-sdk` repo passes `ds_pg_password` (only used to `initdb` a new data
  dir; unused while Postgres is `absent`). `ds_redis_password` and `ds_ch_password`
  are no longer used.
- `roles/llama-server` owns the model servers and `roles/ollama` only removes Ollama
  (see "data-hub serving profile" below).

### data-hub serving profile (llama-server)

data-hub is the fallback inference node behind the A9: the cluster LiteLLM
(olympus-gitops) routes to its llama-servers when the A9 is down. Its own LiteLLM
(`litellm_state: absent`) and the 27B instance were retired (olympus-sdk#569,
olympus-sdk#701). `roles/llama-server` owns it; `playbooks/data-services.yml` runs
`ollama`, `llama-server`, `litellm` (the last only to keep it removed) as a
second play after `data-services`. Vars live in `inventory/group_vars/data_hub.yml`
(the host is in the `data_hub` group in `inventory/olympus.yml`; before 2026-10-20 the
file was `data-hub.yml`, matched no group, and applied to nothing).

History: Ollama 0.30.11's MLX engine stopped completing generations for
`qwen3.6:27b-mlx` on 2026-10-26 (also after a restart), while its `/api/tags` probe
stayed green. The owner chose a hard cutover with no soak (olympus-sdk#588, plan
`docs/plans/2026-10-27-data-hub-llama-server-cutover.md` in olympus-sdk).

- **llama-server** (Homebrew `llama.cpp` >= 0.7.0, installed `present` and `brew pin`ned).
  One process and LaunchDaemon per model, all resident; there is no model swapper,
  because on-demand swapping is the scheduler layer that wedged Ollama.

  | Instance | Port | Model | Fallback for |
  |---|---:|---|---|
  | `qwen25-7b` | 8082 | `Qwen2.5-7B-Instruct-Q4_K_M.gguf` (`bartowski/...`) | `coder-light` |
  | `nomic-embed` | 8083 | `nomic-embed-text-v1.5.f16.gguf` (768-dim) | `memory-embed` |

  The 27B (`qwen36-27b`, :8081) was retired in olympus-sdk#701: its plist is pruned and
  `Qwen3.6-27B-Q5_K_M.gguf` is deleted through `llama_server_models_remove`. The A9 twin
  (`roles/inference-server`) runs `nomic-embed` identically, plus `qwen36-27b` (:8081),
  `qwen35-9b` (:8082, `coder-light`), `qwen36-35b-a3b` (:8084, `coder-medium`) and
  `qwen36-27b-coder` (:8085, `coder-heavy`).

  - Labels `com.olympus.llama-server.<name>`, wrappers `/usr/local/bin/llama-server-serve-<name>`,
    logs `/var/log/llama-server-<name>.{log,err}` (rotated by `/etc/newsyslog.d/llama-server.conf`).
    Each binds the tailnet address only, never `0.0.0.0`, and has no API key (tailnet only,
    parity with Ollama; the cluster LiteLLM is the client door). The wrapper waits for the
    tailnet address, then `exec sudo -Hu <service user>`.
  - Arguments are per-instance lists in group_vars (the 7B: `-np 1`, 32k context, `-fa on`,
    `--jinja`, `--metrics`, `--no-webui`, `--timeout 900`). A flag the installed
    `llama-server --help` does not know goes in `llama_server_drop_flags`.
  - Models live in `/opt/olympus/models/gguf` (run-user owned; `/opt/olympus` itself is
    left as `data-services` made it). They are downloaded from Hugging Face at pinned
    revisions with `get_url` and a sha256 (the LFS oid), only when missing; the size is
    asserted on every run, the full sha256 only with `-e llama_server_verify_checksums=true`.
  - Homebrew refuses to run as a user that does not own `/opt/homebrew` (the login user),
    so a run as `ansible` only asserts the binary and its version; install and pin
    happen in a push run as the login user. `--tags llama_server_prepare` runs only the asserts, package,
    models directory, downloads and removals, without touching a LaunchDaemon.
  - A changed wrapper or plist is reloaded (bootout, then a retried bootstrap); an
    unloaded daemon is bootstrapped; a running, unchanged one is never touched. Plists
    of instances that left the list are booted out and removed (never the watchdog).
    After a (re)start the role waits for `/health` 200 and probes: a strict
    `json_schema` chat request must return `{"ok": <bool>}`, an embedding must have 768
    values. Unchanged runs skip the probes (`llama_server_probe_mode`), so a re-run
    never queues behind a long extraction on a single slot.
  - **Watchdog** (`com.olympus.llama-server-watchdog`, `/usr/local/bin/llama-server-watchdog`,
    every 60 s, log `/var/log/llama-server-watchdog.log`): `/health` 503 means loading and
    is fine for 10 minutes. A busy chat instance must show decode progress
    (`llamacpp:requests_processing`, `llamacpp:n_decode_total` from `/metrics`, falling
    back to `/slots`); an idle one must answer a 4-token completion; the embedder must
    return 768 values. Three failed checks or three stalled minutes, at most once per
    10-minute cooldown, mean `SIGKILL` and a launchd restart, logged as
    `RESTART <name> reason=...` (also to syslog via `logger`).
- **LiteLLM** on data-hub is retired (`litellm_state: absent`: the `com.litellm.proxy`
  LaunchDaemon, `/usr/local/bin/litellm-serve`, `/opt/litellm` and the pipx package are
  removed). The cluster LiteLLM in olympus-gitops replaced it; there is no rollback to it,
  since the 27B it routed `memory-extract` and `coder-heavy` to is gone too.
- **Ollama** is retired: `ollama_state: absent` with `ollama_remove_package: true` and
  `ollama_purge_models: true` boots out `homebrew.mxcl.ollama`, uninstalls the package and
  deletes the service user's `.ollama/models`. Rollback is a push with olympus-sdk's
  `infra/rollback/data-hub-serving-ollama.yml` (`ollama_state: present`,
  `llama_server_state: absent`, `litellm_backend: ollama`, `litellm_extract_model:
  qwen2.5:7b-instruct`): it reinstalls the pinned Ollama and re-pulls `nomic-embed-text`
  and `qwen2.5:7b-instruct` (about 5 GB). A follow-up removes the Ollama role from the
  playbooks once the cutover is verified. `roles/data-services` no longer installs Ollama.

Residency budget (64 GiB unified memory; computed from the GGUF sizes):

| Item | GiB |
|---|---:|
| `Qwen2.5-7B-Instruct-Q4_K_M` weights | 4.4 |
| ...KV cache at 32k, f16: 28 layers x 4 KV heads x 128 dim = 56 KiB/token | 1.75 |
| ...compute buffers | 0.5 |
| `nomic-embed-text-v1.5` f16 weights plus KV (8k ctx, 4 slots) and buffers | 0.5 |

- Both resident: about 7 GiB. With the 27B (about 22 GiB) and Postgres (4.5 GiB) retired
  in olympus-sdk#701, the rest of the 64 GiB (macOS 8, macOS CI runner budget 16) leaves
  roughly 32 GiB for the k3s agent VM and headroom.

### Cloudflare Access for the memory gateway (olympus-sdk#736)

`roles/cloudflare-access`, run with `playbooks/push/cloudflare-access.yml` on `localhost` (API calls only;
the header there has the commands). It owns, look-up-before-create: one service token per roaming host
(`memory-<host>`, 1 year; client id/secret into the owner's password manager as `<host>-id` / `<host>-secret`; item location: see the private suite reference in olympus-sdk (docs/reference/suite-private-reference.md)), the reusable policies `memory-allow-owner` (Allow) and `memory-service-auth` (Service
Auth, exactly those tokens), the self-hosted application `memory` on the bare host with Managed OAuth
(DCR, redirect `https://claude.ai/*`), the `memory.nwlnexus.io` rule on the remotely managed `compute-hub`
tunnel (inserted first, every other rule and the catch-all kept) and its proxied CNAME. The owner e-mail is
passed with `-e` and never committed. It uses its own API token (item location: see the private suite reference in olympus-sdk (docs/reference/suite-private-reference.md); scopes in the role defaults), not the Tunnel + DNS token of `cloudflared-k8s`.
`tests/cloudflare-access` plans everything offline from fake API responses (CI). Runbook: olympus-sdk
`docs/runbooks/memory-access-service-tokens.md`.

Several applications (olympus-sdk#916): `cloudflare_access_applications` is a list, memory first (its entry
reads the single-application variables above, so existing `-e` overrides still apply) and `k8s-mcp`
(`k8s-mcp.nwlnexus.io` -> `http://k8s-mcp.atlas-system.svc.cluster.local:80`, policy `k8s-mcp-allow-owner`
only, no service tokens, Managed OAuth/DCR for claude.ai, not in the portal). Each entry gets the same tasks;
service tokens and the service-auth policy only when its `service_token_hosts` is not empty; all tunnel
rules go first in list order in one write. The play prints each application's team domain and AUD by name.
Removing an entry deletes nothing. k8s-mcp uses the same session and grant lifetimes as memory (owner-only,
read-only backend); set the per-application keys (`session_duration`, `oauth_access_token_lifetime`,
`oauth_grant_session_duration`) to tighten them. With the portal on, the memory entry must stay in the list
(asserted before any request). `tests/cloudflare-access/plan_test.py` runs the whole role against a local
fake API and requires memory's requests to equal the fixture recorded before the change, byte for byte.

Opt-in `cloudflare_access_mcp_portal_enabled` (olympus-sdk#923, off by default) adds the owner MCP server
portal: MCP server `memory` (OAuth) on the gateway's `/mcp`, portal `owner` on `mcp.nwlnexus.io` (Code Mode
off, per-user auth), an `mcp_portal` and an `mcp` Access application with `memory-allow-owner` only, the
proxied CNAME to `gateway.agents.cloudflare.com`, and the portal callbacks in the memory application's DCR
redirect URIs (merged in `compute-app.yml`, the one writer of that application). Tool curation (`forget`
off) is applied only once the server's tools have synced, i.e. on a re-run after the owner authenticates
the server in the dashboard. Needs the token permission MCP Portals Edit. Runbook: olympus-sdk
`docs/runbooks/mcp-portal.md`.

Olympus OS (nwlnexus/olympus-os W4) signs in to the owner portal with its MCP portal Gatekeeper: the playbook
sets `cloudflare_access_mcp_owner_portal_extra_redirect_uris` to `https://os.nwlnexus.io/gatekeeper/mcpportal/oauth`,
added to the owner portal application's DCR list after `https://claude.ai/*` (asserted to stay; extra URIs must be
exact https). Additive only; the memory, k8s-mcp and cluster-mcp applications are not touched.
`plan_test.py` `test_olympus_os_portal_redirect_additive` pins that the apply is one PUT of `mcp-portal-owner`.

Hermes's read-only host tools (nwlnexus/olympus-os W11) get their own application `host-mcp` on
`host-mcp.nwlnexus.io` (origin worker like cluster-mcp: no tunnel rule, no CNAME; owner only). It is in no MCP
portal; its DCR allows only `cloudflare_access_host_mcp_oauth_allowed_redirect_uris`, which the playbook sets to
Olympus OS's MCP Gatekeeper callback `https://os.nwlnexus.io/gatekeeper/mcp/oauth` (a guard refuses wildcards,
claude.ai, localhost, loopback and any MCP server on that host). The printed AUD goes to `HOST_MCP_ACCESS_AUD` in
olympus-sdk `packages/iris/wrangler.jsonc`. `plan_test.py` `test_host_mcp_additive` pins the apply to the policy
`host-mcp-allow-owner` and the application `host-mcp`.

The IRIS app (nwlnexus/olympus-os W12 follow-up) gets application `iris` on `app.nwlnexus.io` (origin worker,
owner only, no service tokens, no OAuth client, Managed OAuth off). Its only login method is Heimdall:
`cloudflare_access_iris_allowed_idps` defaults to the olympus-os login method ID. The printed AUD goes to
`APP_ACCESS_AUD` in olympus-sdk `packages/iris/wrangler.jsonc`. `auth.*` and `api.*` never get an Access
application. `plan_test.py` `test_iris_additive` pins the apply to the policy `iris-allow-owner` and the
application `iris`.

### Linux node QUIC tuning

`roles/common` sets `net.core.rmem_max` and `net.core.wmem_max` to `7500000` on
Linux hosts. These kernel parameters are global, so setting them on k3s nodes
also affects the cloudflared pods. The value matches quic-go's expected UDP
buffer ceiling and prevents intermittent tunnel control-stream failures and edge
502s caused by packet loss. `common` is not run on Darwin,
so this tuning is not applied to data-hub.

`roles/common` also raises `fs.inotify.max_user_instances` to `8192` and
`fs.inotify.max_user_watches` to `1048576`. On k3s nodes root alone holds one
inotify instance per containerd-shim, so the Ubuntu default of 128 is exhausted
and watcher-based pods (argo-events controller) crash-loop with "too many open
files".

### k3s versions

- One pin for every k3s install: `k3s_version` in `inventory/group_vars/all.yml` (an exact release, e.g. `v1.35.9+k3s1`). The `k3s` role refuses to install without one; it never upgrades an installed node (`creates:` guard).
- Upgrades go only through the system-upgrade-controller Plans in olympus-gitops (`clusters/olympus/system-upgrade/`), one minor at a time, per `docs/superpowers/plans/2026-10-04-k3s-upgrade-1.35.md`. Bump the pin here after an upgrade completes.
- Plans pin an exact `version:` (a patch release is a one-line bump). Never add `drain` or `channel` to a Plan.

### k3s node networking

Each k3s node pins its IPv4 address as `node-ip` (`k3s_node_ip` in
`inventory/host_vars/<node>.yml`, a marked block in
`/etc/rancher/k3s/config.yaml` written by `roles/k3s/tasks/node-ip.yml`).
Without it, k3s picks the node IP at start from the default route, and after a
link outage it could pick the public IPv6 address and fail the etcd membership
check. The addresses must match the router's DHCP reservations.

`roles/baseline/tasks/k8s-network.yml` (`baseline_k8s_node_network: true` on
the onodes and naraka-01) codifies the host networking:

- `/etc/cloud/cloud.cfg.d/99-disable-network-config.cfg`: cloud-init no longer
  rewrites netplan. The netplan files themselves are hand-maintained (onodes:
  one `id0` ethernet matching `en*`; naraka-01: `bond0`). On the compute_hub
  onodes `/etc/netplan/60-k3s-lan-nic.yaml` (`tasks/netplan-pin.yml`,
  `playbooks/push/k3s-netplan-pin.yml`, one node per run, effective at the next
  reboot) narrows `id0` to the NIC named in `baseline_netplan_pin_nic`, by its
  permanent MAC from facts. Keep the id `id0`: the carrier-loss drop-in is named
  after it. atlas converge manages no file in `/etc/netplan`. On a live node never
  run `netplan generate`, not even with `--root-dir` (netplan 1.1 still runs a
  daemon-reload); use `/usr/libexec/netplan/generate --root-dir <tmp>`.
- `/etc/systemd/network/05-k8s-unmanaged.network`: networkd never manages
  `veth*`, `cni0` or `flannel.*` (this replaced `k3s-cni-bridge-fixer`, which
  the k3s role now removes).
- `/etc/systemd/network/10-netplan-id0.network.d/50-carrier.conf`
  (`IgnoreCarrierLoss=10min`, onodes): a short link outage no longer drops
  the DHCP address and default route. naraka-01's `bond0` already has
  `ConfigureWithoutCarrier=yes`, which implies `IgnoreCarrierLoss=yes`.
- `systemd-networkd-wait-online.service.d/50-any-ipv4.conf`: boot waits for
  any link with a routable IPv4 address, instead of every NIC in the netplan
  file (an unplugged NIC timed it out on every boot).

**Never `networkctl reload` (or `systemctl reload systemd-networkd`) a live
node.** On systemd 255 a reload re-configures every link whose `.network`
file or drop-ins changed: it releases the DHCP lease, removes the address and
default route, and drops foreign addresses and routing rules (the kube-vip
VIP, Tailscale's rules). The networkd files take effect at the next reboot;
reboot one node at a time. Apply or check by hand with
`playbooks/push/k3s-node-network.yml`, which never restarts k3s or networkd.

## Variable Naming Conventions

Variables in `group_vars/` and `host_vars/` follow `<role>_<setting>` patterns:

```yaml
tailscale_authkey: "{{ vault_tailscale_authkey }}"
k3s_version: "v1.29.0+k3s1"
ollama_models:
  - nomic-embed-text
  - qwen3.6:27b-mlx
  - qwen2.5:7b-instruct
data_services_tailscale_ip: "<tailnet address>"
flux_version: "v2.3.0"
cloudflared_state: present   # present | absent
```

State variables (`<role>_state: present|absent`) control whether a role installs or removes.

## Adding a New Role

1. Create `roles/<name>/` with standard Ansible structure (`tasks/main.yml`, `defaults/main.yml`, etc.)
2. Add role defaults with sensible values
3. Document any required variables in `defaults/main.yml`
4. Wire into the appropriate push playbook in `playbooks/push/` (or `olympus-sdk/infra/push-playbooks/` when it needs secrets)
5. Add group/host vars as needed in `inventory/`

## Testing

Always test roles with `--check` before applying:

```bash
ansible-playbook -i inventory/olympus.yml playbook.yml --check
ansible-playbook -i inventory/olympus.yml playbook.yml --diff --check
ansible-playbook -i inventory/olympus.yml --limit data_services playbooks/data-services.yml \
  --check --diff
```

Push playbooks are run by hand (or by atlas converge for the roles it owns). Keep roles
idempotent; avoid slow package/service mutations unless the role is explicitly
opted-in by a `<role>_state` variable.

To merge without a merge command, label the PR `automerge` (`gh pr edit <n> --add-label automerge`) and `.github/workflows/automerge.yml` squash-merges it once the base branch's required checks pass (GitHub App credentials: olympus-sdk#576).

## GitNexus

This repo has no GitNexus index on purpose: it is Ansible YAML, Jinja templates and shell, which GitNexus does not parse into code symbols (an index-only build on 2026-11-08 found none), so impact and detect_changes have nothing to analyse (olympus-sdk#836).
