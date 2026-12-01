#!/bin/sh
# Offline test of roles/baseline/files/olympus-netplan-pin-guard.sh: a fake root, `ip` and reboot.
#   sh tests/netplan-pin/run.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
guard=$here/../../roles/baseline/files/olympus-netplan-pin-guard.sh
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cat > "$tmp/ip" <<'EOF'
#!/bin/sh
case "$*" in
  "-4 -o addr show") cat "$FAKE/addr" ;;
  "-4 route show default dev "*) cat "$FAKE/route" ;;
  *) exit 2 ;;
esac
EOF
printf '#!/bin/sh\necho reboot >> "$FAKE/reboots"\n' > "$tmp/reboot"
chmod +x "$tmp/ip" "$tmp/reboot"

# fixture <name> <armed-boot-id or ""> <address> <default route>
fixture() {
  FAKE=$tmp/$1; export FAKE
  mkdir -p "$FAKE/var/lib/olympus-netplan-pin" "$FAKE/etc/netplan" "$FAKE/proc/sys/kernel/random"
  echo boot-2 > "$FAKE/proc/sys/kernel/random/boot_id"
  [ -z "$2" ] || echo "$2" > "$FAKE/var/lib/olympus-netplan-pin/armed"
  echo 192.0.2.8 > "$FAKE/var/lib/olympus-netplan-pin/node-ip"
  echo pin > "$FAKE/etc/netplan/60-k3s-lan-nic.yaml"
  echo "2: eno1    inet $3 brd 192.0.2.31 scope global eno1" > "$FAKE/addr"
  printf '%s' "$4" > "$FAKE/route"
  : > "$FAKE/reboots"
  ROOT=$FAKE IP_CMD=$tmp/ip REBOOT_CMD=$tmp/reboot TRIES=2 WAIT=0 sh "$guard" > "$FAKE/out" 2>&1
}
# expect <name> <pin: kept|rolled-back> <armed: yes|no> <reboots>
expect() {
  pin=kept; [ -e "$FAKE/etc/netplan/60-k3s-lan-nic.yaml" ] || pin=rolled-back
  armed=no; [ ! -e "$FAKE/var/lib/olympus-netplan-pin/armed" ] || armed=yes
  got="$pin $armed $(wc -l < "$FAKE/reboots" | tr -d ' ')"
  [ "$got" = "$2 $3 $4" ] || { echo "FAIL $1: want $2 $3 $4, got $got"; cat "$FAKE/out"; exit 1; }
  echo "ok   $1"
}

fixture healthy boot-1 192.0.2.8/27 'default via 192.0.2.1'
expect healthy kept no 0
fixture no-address boot-1 192.0.2.99/27 'default via 192.0.2.1'
expect no-address rolled-back no 1
fixture prefix-is-not-a-match boot-1 192.0.2.80/27 'default via 192.0.2.1'
expect prefix-is-not-a-match rolled-back no 1
fixture no-default-route boot-1 192.0.2.8/27 ''
expect no-default-route rolled-back no 1
fixture same-boot boot-2 192.0.2.99/27 ''
expect same-boot kept yes 0
fixture not-armed '' 192.0.2.99/27 ''
expect not-armed kept no 0
