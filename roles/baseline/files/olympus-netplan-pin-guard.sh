#!/bin/sh
# Installed by olympus-infra (baseline role, tasks/netplan-pin.yml); run by
# olympus-netplan-pin-guard.timer a few minutes after boot. If the first boot
# with the netplan NIC pin did not bring the node's LAN address up, remove the
# pin and reboot once, so the host comes back on its previous netplan config.
# Single shot: it disarms itself before it changes anything.
# ROOT, IP_CMD, REBOOT_CMD, TRIES and WAIT exist for tests/netplan-pin.
set -u

ROOT=${ROOT:-}
IP_CMD=${IP_CMD:-ip}
REBOOT_CMD=${REBOOT_CMD:-systemctl reboot}
TRIES=${TRIES:-6}
WAIT=${WAIT:-10}

state=$ROOT/var/lib/olympus-netplan-pin
pin=$ROOT/etc/netplan/60-k3s-lan-nic.yaml

[ -e "$state/armed" ] || { echo "not armed; nothing to do"; exit 0; }
if [ "$(cat "$state/armed")" = "$(cat "$ROOT/proc/sys/kernel/random/boot_id")" ]; then
  echo "still the boot that armed the guard; nothing to do"
  exit 0
fi
node_ip=$(cat "$state/node-ip") || exit 1
[ -n "$node_ip" ] || { echo "no node-ip recorded" >&2; exit 1; }

# Healthy: the DHCP-reserved address is on a link that also has the default route.
healthy() {
  dev=$($IP_CMD -4 -o addr show | awk -v want="$node_ip" \
    '{ split($4, a, "/"); if (a[1] == want) { print $2; exit } }')
  [ -n "$dev" ] && $IP_CMD -4 route show default dev "$dev" | grep -q .
}

i=0
while [ "$i" -lt "$TRIES" ]; do
  if healthy; then
    rm -f "$state/armed" || exit 1
    echo "node address and default route are up; pin kept, guard disarmed"
    exit 0
  fi
  i=$((i + 1))
  sleep "$WAIT"
done

echo "node address or default route missing; removing the pin and rebooting" >&2
# Disarm first: if that fails (read-only filesystem), never reboot in a loop.
rm -f "$state/armed" || exit 1
[ ! -e "$state/armed" ] || exit 1
mv -f "$pin" "$state/rolled-back.yaml" || exit 1
sync
$REBOOT_CMD
