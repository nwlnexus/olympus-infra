# k3s role

| Mode | Vars |
|---|---|
| HA server (control-plane) | `k3s_ha: true`, `k3s_primary: true/false`, `k3s_init` (one node), `k3s_vip`, `k3s_token_op_ref`, optional `k3s_node_labels`, `k3s_etcd_snapshot_dir` |
| Agent (worker) | `k3s_agent: true`, `k3s_server_url: https://<vip>:6443`, `k3s_token_op_ref`, `k3s_node_labels`, `k3s_node_taints` |
| Single-node (legacy) | neither `k3s_ha` nor `k3s_agent` |

Labels apply at first join (config.yaml) and are reconciled on servers via kubectl.
A secondary (joining) server's config comes from `templates/config-server-join.yaml.j2`:
it also renders `tls-san`, `disable` and the marked `kubelet-arg` block, so a new server
matches the existing ones and starts with its kubelet arguments (no restart). Join new
servers with `playbooks/push/join-k3s-server.yml` only, and never re-run the role on an
existing server: the config is rewritten whole (token included) and a hand-added block
(e.g. from `playbooks/k3s-disable-traefik.yml`) would be lost at the next restart.
`k3s_cleanup_orphan_traefik_crds` (default false, opt-in) deletes traefik.io CRDs
cluster-wide from any server that runs the role; joining servers also set
`k3s_remove_disable_skip_files` (its removal notifies a k3s restart).
`tasks/node-labels.yml` retries for up to two minutes while a just-started node
registers.
etcd snapshots go to `k3s_etcd_snapshot_dir` (mount it first, e.g. QNAP NFS).
`k3s_node_ip` (per host) pins `node-ip` as a marked block in config.yaml
(`tasks/node-ip.yml`); k3s reads it only at start, so restart one server at a
time. `tasks/cni-bridge-fixer-retire.yml` removes the retired
k3s-cni-bridge-fixer. `playbooks/push/k3s-node-network.yml` runs both (and the
baseline node-network tasks) on their own, without restarting anything.
`k3s_etcd_expose_metrics` (servers, default false) writes `etcd-expose-metrics: true`
as a marked block (`tasks/etcd-metrics.yml`) so etcd serves /metrics on the node
address (port 2381), and first installs an nftables table that admits only
loopback, the pod network and the cluster nodes to that port.
`playbooks/push/k3s-etcd-metrics.yml` applies it without restarting k3s; restart
one server at a time with `scripts/k3s-health-gate.sh` between servers.

## Kubelet config drop-in

`k3s_kubelet_config` (a dict of KubeletConfiguration fields, empty by default) is written to
`/var/lib/rancher/k3s/agent/etc/kubelet.conf.d/50-olympus.conf` (`tasks/kubelet-config.yml`).
k3s starts the kubelet with `--config-dir` on that directory and writes only its own
`00-k3s-defaults.conf` there, so the drop-in overrides k3s's defaults; a `kubelet-arg` flag
still overrides both. Use it for fields with no kubelet flag, such as `imageMaximumGCAge`.
It is read at kubelet start: stage it with `playbooks/push/k3s-kubelet-config.yml` and
restart one node at a time with `scripts/k3s-health-gate.sh` between nodes; check with
`kubectl get --raw /api/v1/nodes/<node>/proxy/configz`. An empty dict removes the file.

## kube-controller-manager arguments drop-in

`k3s_controller_manager_args` (HA servers; a list, empty by default) is written to
`/etc/rancher/k3s/config.yaml.d/50-olympus-controller-manager.yaml` as
`kube-controller-manager-arg+:` (`tasks/controller-manager-args.yml`,
`templates/controller-manager-args.yaml.j2`). k3s reads `config.yaml` and then
`config.yaml.d/*.yaml` in alphabetical order; a later plain key replaces an earlier one, and
the `+` suffix appends instead, so the drop-in never replaces a list from `config.yaml`, and
`config.yaml` (it holds the token) is not touched. Do not write a plain
`kube-controller-manager-arg:` key anywhere (`tests/k3s-controller-manager` fails if one
appears in the roles, playbooks or inventory). An empty list removes the file.

The servers set `disable-force-detach-on-timeout=true` (olympus-sdk#1255 step 2;
`compute_hub` and `agent_services` group vars, which must match): the attach-detach
controller no longer force-detaches a volume 6 minutes after a pod on an unhealthy node failed
to delete. A dead node is then recovered by hand: fence it, then taint it
`node.kubernetes.io/out-of-service=nodeshutdown:NoExecute`.

Stage it with `playbooks/push/k3s-controller-manager-args.yml` (`--limit <server>`,
`--check --diff` first). The play never restarts k3s; the role writes the file before the
install, so a server joined later starts with it. Restart one server at a time, the canary
first and the cluster-init node last, with `scripts/k3s-health-gate.sh` before and after each.
k3s runs the controller-manager inside `k3s server`, so the flag is not in `ps`; k3s logs
`Running kube-controller-manager --...` once per start. After the restart, check with
`--tags verify -e k3s_cm_expect_active=true` (fails unless the line logged by the current
`k3s.service` invocation carries every argument). Rollback:
`-e '{"k3s_controller_manager_args": []}'`, then restart k3s on that server.

## Kubernetes API audit log

`k3s_audit_log_enabled` (HA servers, default false) turns on kube-apiserver audit
logging (`tasks/audit-log.yml`). It writes, in this order:

1. the log directory `k3s_audit_log_dir` (default `/var/lib/rancher/k3s/server/logs`, root 0700);
2. the policy `k3s_audit_policy_path` (default `/var/lib/rancher/k3s/server/audit.yaml`,
   root 0600, from `templates/audit-policy.yaml.j2`);
3. an assert that both exist (kube-apiserver does not start without the policy file);
4. a marked `kube-apiserver-arg:` block in `/etc/rancher/k3s/config.yaml`
   (`audit-policy-file`, `audit-log-path=<dir>/audit.log`, `audit-log-maxage`,
   `audit-log-maxbackup`, `audit-log-maxsize`). The join template and the primary's
   inline config render the same block, so a new server starts with it.

This block is the only `kube-apiserver-arg` key the role writes. Do not add a second
one anywhere (another block, a hand edit or a `config.yaml.d` drop-in): a duplicated
top-level key in config.yaml silently replaces the first list. Add further API server
arguments to this block instead. `tests/k3s-join-server` fails if the key appears twice.

| Variable | Default | Meaning |
|---|---|---|
| `k3s_audit_log_enabled` | `false` | Write the policy and the flags (false removes the flags) |
| `k3s_audit_policy_path` | `/var/lib/rancher/k3s/server/audit.yaml` | Policy file |
| `k3s_audit_log_dir` | `/var/lib/rancher/k3s/server/logs` | Log directory; the log is `audit.log` there |
| `k3s_audit_log_maxage` | `7` | Days to keep rotated files |
| `k3s_audit_log_maxbackup` | `5` | Rotated files to keep |
| `k3s_audit_log_maxsize` | `100` | MB per file before rotation |
| `k3s_audit_always_log_users` | `[system:serviceaccount:atlas-system:k8s-mcp, system:serviceaccount:tailscale:operator, system:serviceaccount:atlas-system:atlas-cluster-actuator]` | Users whose every request is recorded (the operator: see below) |
| `k3s_audit_request_write_users` | `[system:serviceaccount:atlas-system:atlas-cluster-actuator]` | Machine identities whose writes to Deployments, StatefulSets, DaemonSets, Flux Kustomizations and HelmReleases are recorded at Request level, with the body; never Secrets or ConfigMaps. Empty omits the rule |
| `k3s_audit_always_log_groups` | `[olympus:agents-view]` | Groups whose every request is recorded |
| `k3s_audit_drop_lease_names` | `[plndr-cp-lock, plndr-svcs-lock]` | kube-system Leases whose get/update is never recorded, for any user (empty omits the rule) |
| `k3s_audit_discovery_drop_users` | `[system:serviceaccount:atlas-system:k8s-mcp]` | Always-logged users whose API discovery reads (`GET /api`, `/apis` and below) are not recorded (empty omits the rule) |
| `k3s_audit_drop_election_endpoints` | the NFS provisioner's lock | `{namespace, name}` Endpoints used as an election lock: get/update/patch by that namespace's ServiceAccounts not recorded |
| `k3s_audit_drop_sa_writes` | ARC runner-set listeners | `{namespace, group, resources}`: update/patch by that namespace's ServiceAccounts not recorded |
| `k3s_audit_machine_status_groups` | core, apps, batch, policy, autoscaling, networking, storage, Flux, ARC, ESO, cert-manager | API groups whose `*/status` update/patch by nodes, ServiceAccounts and the control plane is not recorded (empty omits the rules) |

Disk use per server is bounded by maxsize x (maxbackup + 1): 600 MB with the defaults.

What the policy records (first matching rule wins; Metadata = who, what, when, verb and
response code, never a body; Request adds the request body, never the response):

- dropped: `/healthz*`, `/readyz*`, `/livez*`, `/metrics`, `/version`, `/openapi*`;
- dropped: API discovery reads (`GET /api`, `/api/*`, `/apis`, `/apis/*`) by the users in
  `k3s_audit_discovery_drop_users` (the Kubernetes MCP server's background discovery polling).
  Non-resource URLs never match a resource request, so every object they read is still recorded;
- Metadata for every request (reads included) by the always-logged users and groups,
  ahead of all noise rules (an empty list omits its rule). Rules match the authenticated
  user, never the impersonated one, so a group in `k3s_audit_always_log_groups` is only
  matched when it is the caller's own group. Requests through the Tailscale operator's
  API-server proxy (agent hosts impersonated as `olympus:agents-view`) arrive as the
  operator's ServiceAccount; listing that ServiceAccount here records them, with the
  group in `impersonatedUser` (it also records the operator's own reads);
- dropped: get/update/patch of the kube-system Leases in `k3s_audit_drop_lease_names`
  (the kube-vip VIP and Service elections, every few seconds), for every user: kube-vip
  uses the admin identity, which a person can also use, so it is matched by Lease name,
  not by user. Create and delete of those Leases are still recorded, and so are list and
  watch of Leases without a name (a `resourceNames` rule never matches a request without a
  name; they are recorded at Metadata);
- dropped: get/update/patch of each Endpoints election lock in
  `k3s_audit_drop_election_endpoints`, by the ServiceAccounts of its namespace only (create,
  delete and every other user are recorded); update/patch by the ServiceAccounts of a namespace
  to the resources in `k3s_audit_drop_sa_writes` (the runner-set listeners scaling their
  EphemeralRunnerSet);
- dropped: reads by `system:nodes`, and by the control plane and k3s itself
  (`system:kube-proxy`, `system:kube-controller-manager`, `system:kube-scheduler`,
  `system:apiserver`, `system:k3s-supervisor`, `system:k3s-controller`,
  `k3s-cloud-controller-manager`; one list in the template, used by every machine rule);
  `*/status` update/patch (kubelet heartbeats, controllers reporting their own status) by
  nodes, ServiceAccounts and that control-plane list, in the API groups of
  `k3s_audit_machine_status_groups` (a policy rule matches groups exactly; a status write in
  another group is recorded at Metadata); access reviews (`authorization.k8s.io`, webhook
  authorization by kubelets and aggregated APIs) asked by the same identities;
  lease get/list/watch/update/patch and all event requests, but only by nodes,
  ServiceAccounts and that control-plane list (a person touching a lease or deleting
  events falls through and is recorded);
- Metadata for Secrets, ConfigMaps, `serviceaccounts/token` and token reviews, for every
  user, ahead of every Request rule, so no body of those is ever recorded;
- dropped: other ServiceAccount reads (controller watch traffic);
- Metadata (no body) for create/update/patch/delete/deletecollection by nodes,
  ServiceAccounts and the control-plane list;
- Request (with the request body) for those writes by everyone else (people);
- Metadata for everything else.

It is on for the cluster: `k3s_audit_log_enabled: true` in the `compute_hub` and
`agent_services` group vars (every server must agree; `tests/k3s-join-server` checks it), so
a server joined later gets the same config. Stage it with `playbooks/push/k3s-audit-log.yml`
(`--limit <server>`, `--check --diff` first). The play never restarts k3s; the flags take
effect at the next restart. Restart one server at a time, the canary first, with
`scripts/k3s-health-gate.sh` before and after each.

The flags come from config.yaml, so they do not appear on the `k3s server` command line
(`pgrep -af 'k3s server'` shows no audit flag). Audit logging is active on a server when
its log exists, is non-empty and keeps growing; run this twice a minute apart and compare
the timestamps:

```sh
sudo test -s /var/lib/rancher/k3s/server/logs/audit.log && sudo stat -c '%s %Y' /var/lib/rancher/k3s/server/logs/audit.log
```

A change to the policy (the template or its variables) takes effect only when the file
is re-staged with `playbooks/push/k3s-audit-log.yml` and k3s is restarted on that server:
kube-apiserver reads the policy once, at start. Roll it out like the flags, one server
at a time with the health gate.

### What to check on the first server

- `sudo journalctl -u k3s --since -10min | grep -iE 'audit|policy'` shows no error;
- `sudo k3s kubectl get --raw /readyz` prints `ok`, and the node is Ready;
- the audit log exists, is non-empty and grows (command above);
- `scripts/k3s-health-gate.sh` passes. Only then restart the next server.

### Rollback on a server

If kube-apiserver does not come up after a restart with the flags: remove the marked
`k3s_audit_log` block (`# BEGIN/END ANSIBLE MANAGED - k3s_audit_log`) from
`/etc/rancher/k3s/config.yaml` on that server, or run the play with
`-e k3s_audit_log_enabled=false --limit <host>`; restart k3s on it and run
`scripts/k3s-health-gate.sh`. Do not restart the next server until the first is healthy.

To disable, set the flag to false and run the play: it removes the block and keeps the
policy file and the logs. A server keeps logging until its next restart (the running
kube-apiserver still has the flags), and the policy file must stay until then; delete the
file and the logs by hand after every server has been restarted, if ever needed.
