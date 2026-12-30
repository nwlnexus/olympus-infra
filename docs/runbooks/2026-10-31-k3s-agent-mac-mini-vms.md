---
topic: cluster
---

# Join a Mac arm64 VM to the cluster as a k3s agent

The Mac minis' VMs (mmini-01-vm, mmini-02-vm) and data-hub's (data-hub-vm, olympus-sdk#701; host label
`mac-studio` through `k3s_mac_host_label` in its host_vars) follow the same steps.

olympus-sdk#694, decision H20. Hosts: `mmini-01-vm`, `mmini-02-vm` (group `k3s_mac_agents`).
Agents only: no etcd, no control plane, never in `k3s_servers`. Each node is labelled
`olympus.io/host=mac-mini` and `olympus.io/mac-host=<mac name>` and tainted
`olympus.io/arch=arm64:NoSchedule`, so only workloads that tolerate the taint (an arm64
ARC runner scale set first) are scheduled there.

## Before the first run

1. The VM is up (Tart, bridged NIC on the .253 network) with a DHCP reservation. Set
   `k3s_node_ip` in the VM's host variables in Hermes (IRIS). The play refuses to run
   while it is empty or not an address of the VM.
2. Bootstrap the VM once (ansible user, baseline with key-only ssh and the
   `olympus-cni-ipv6-drop` unit, tailscale, atlas). The VM never gets a 1Password token or the
   `op` CLI: 1Password is read on the controller with the owner's own `op` sign-in
   (olympus-sdk#343). Dry run first, then for real; the first run connects as the owner, see the
   header of `playbooks/push/bootstrap-host.yml`:

   ```sh
   env -u OP_CONNECT_HOST -u OP_CONNECT_TOKEN -u OP_SERVICE_ACCOUNT_TOKEN uv tool run --from ansible-core ansible-playbook playbooks/push/bootstrap-host.yml --limit mmini-01-vm --tags baseline,tailscale,atlas --check --diff
   ```

3. The run stops and asks for the bootstrap key of the VM. Make it in IRIS then: "Enrol a host" on the
   Hosts page, or, for a VM that was rebuilt under the same name, "Replace machine" in its Settings. It is
   for this name only, works once and ends after an hour. atlas gets it on stdin. If the enrolment is
   refused, make a new key and re-run `--tags atlas`.

## Join (owner runs it, from olympus-infra on ai-agent-host, one VM per run)

The cluster token is read with the owner's own `op` sign-in, so the commands unset the 1Password
variables of the shell.

Health gate before:

```sh
scripts/k3s-health-gate.sh
```

Dry run (pre-checks only, renders the role, installs nothing):

```sh
env -u OP_CONNECT_HOST -u OP_CONNECT_TOKEN -u OP_SERVICE_ACCOUNT_TOKEN uv tool run --from ansible-core ansible-playbook playbooks/push/join-k3s-agent.yml --limit mmini-01-vm --check --diff
```

Join (takes an etcd snapshot on the reference server, asks for a `yes`):

```sh
env -u OP_CONNECT_HOST -u OP_CONNECT_TOKEN -u OP_SERVICE_ACCOUNT_TOKEN uv tool run --from ansible-core ansible-playbook playbooks/push/join-k3s-agent.yml --limit mmini-01-vm
```

Health gate after, with the node count raised by one in a copy of the config:

```sh
sed 's/^EXPECTED_NODE_COUNT=.*/EXPECTED_NODE_COUNT=8/' scripts/k3s-health-gate.conf > /tmp/gate-mmini.conf
scripts/k3s-health-gate.sh -c /tmp/gate-mmini.conf
```

Set the number to the current node count plus one. Then `kubectl get node mmini-01-vm --show-labels`
and `kubectl describe node mmini-01-vm | grep -A2 Taints`. Repeat for `mmini-02-vm`.

## Rollback

```sh
kubectl drain mmini-01-vm --ignore-daemonsets --delete-emptydir-data
kubectl delete node mmini-01-vm
```

Then run `/usr/local/bin/k3s-agent-uninstall.sh` on the VM.

## Notes

- k3s is pinned in the global inventory variables (`k3s_version`, Hermes); the installer picks the
  arm64 binary. Upgrades go through the system-upgrade-controller Plans in olympus-gitops, and
  those Plans need to tolerate the arm64 taint before they can upgrade these nodes.
- Labels, the taint and the kubelet reservations (`system-reserved cpu=1,memory=2Gi`,
  `kube-reserved memory=1Gi`, eviction `memory.available<1Gi`, `pod-max-pids=4096`) are in
  `/etc/rancher/k3s/config.yaml` on the VM, so they survive restarts.
- `join-naraka-agent.yml` is unchanged and still refuses every host but naraka-01.
