#!/usr/bin/env bash
# Compare the static Ansible inventory with the one Hermes serves (olympus-sdk#1392).
#
#   scripts/inventory-diff.sh [--show] [--static PATH] [--dynamic PATH]
#
# Runs `ansible-inventory --list` against both sources, normalizes the two documents and compares them.
# Exit 0: equal. Exit 1: they differ. Exit 2: a usage or tool error.
#
# By default only the differing PATHS are printed (never values), because variable values may be internal and
# CI logs are public. --show also prints the values and a unified diff of the normalized documents.
#
# Normalization: keys sorted (jq -S); `ungrouped` and the `ansible_local` fact placeholder dropped; groups with
# neither hosts nor children dropped (also from their parents' children lists, repeated until stable); host and
# child lists sorted. Lists inside variables keep their order (it can matter).
#
# The dynamic side runs with HERMES_INVENTORY_STRICT=1 so a stale cache can never make the diff look empty.
# It needs HERMES_INVENTORY_TOKEN (and HERMES_URL if not the default).
set -euo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
static="inventory/olympus.yml"
dynamic="inventory-dynamic/hermes.py"
show=0

usage() {
  sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
}

while [ $# -gt 0 ]; do
  case "$1" in
    --show) show=1 ;;
    --static) static=${2:?--static needs a path}; shift ;;
    --dynamic) dynamic=${2:?--dynamic needs a path}; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "inventory-diff: unknown argument: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

for tool in ansible-inventory jq diff; do
  command -v "$tool" >/dev/null 2>&1 || { echo "inventory-diff: $tool not found" >&2; exit 2; }
done

cd "$repo_root"
work=$(mktemp -d)
chmod 700 "$work"
trap 'rm -rf "$work"' EXIT

# shellcheck disable=SC2016  # the filter is jq code, not shell
normalize='
  def clean: del(.ungrouped)
    | with_entries(if .key == "_meta" then .value.hostvars |= map_values(del(.ansible_local)) else
        .value |= ((.hosts // []) as $h | (.children // []) as $c
          | {}
          | (if ($h | length) > 0 then .hosts = ($h | sort) else . end)
          | (if ($c | length) > 0 then .children = ($c - ["ungrouped"] | sort) else . end)) end);
  def prune:
    [to_entries[] | select(.key != "_meta" and (.value | length) > 0) | .key] as $keep
    | with_entries(select(.key == "_meta" or (.key as $k | $keep | index($k)) != null))
    | with_entries(if .key == "_meta" or (.value.children // null) == null then . else
        .value.children |= map(select(. as $c | $keep | index($c) != null))
        | (if (.value.children | length) == 0 then .value |= del(.children) else . end) end);
  clean | until(. == prune; prune)
'

dump() {
  local src=$1 out=$2
  if ! ansible-inventory -i "$src" --list >"$work/raw.json" 2>"$work/err.txt"; then
    echo "inventory-diff: ansible-inventory failed for $src:" >&2
    cat "$work/err.txt" >&2
    exit 2
  fi
  # ansible-inventory exits 0 when a source cannot be parsed (it only warns), so an empty result is an error.
  if [ "$(jq '(._meta.hostvars // {}) | length' "$work/raw.json")" -eq 0 ]; then
    echo "inventory-diff: $src produced no hosts; ansible-inventory said:" >&2
    cat "$work/err.txt" >&2
    exit 2
  fi
  jq -S "$normalize" "$work/raw.json" >"$out"
  rm -f "$work/raw.json"
}

dump "$static" "$work/static.json"
HERMES_INVENTORY_STRICT=1 dump "$dynamic" "$work/dynamic.json"

if cmp -s "$work/static.json" "$work/dynamic.json"; then
  echo "inventory-diff: equal ($(jq '._meta.hostvars | length' "$work/static.json") hosts, $(jq 'del(._meta) | length' "$work/static.json") groups)"
  exit 0
fi

# shellcheck disable=SC2016
paths='
  def flat: [tostream | select(length == 2) | {key: (.[0] | map(tostring) | join("/")), value: .[1]}] | from_entries;
  ($a[0] | flat) as $s | ($b[0] | flat) as $d
  | ([$s | keys[]] - [$d | keys[]] | sort[] | "only in static:  " + . + (if $show then "  = " + ($s[.] | tojson) else "" end)),
    ([$d | keys[]] - [$s | keys[]] | sort[] | "only in dynamic: " + . + (if $show then "  = " + ($d[.] | tojson) else "" end)),
    ([$s | keys[] | . as $k | select($d | has($k)) | select($s[$k] != $d[$k])] | sort[]
      | "changed:         " + . + (if $show then "  static=" + ($s[.] | tojson) + "  dynamic=" + ($d[.] | tojson) else "" end))
'
show_json=false
[ "$show" -eq 1 ] && show_json=true
jq -nr --slurpfile a "$work/static.json" --slurpfile b "$work/dynamic.json" --argjson show "$show_json" "$paths"
if [ "$show" -eq 1 ]; then
  diff -u --label static --label dynamic "$work/static.json" "$work/dynamic.json" || true
fi
echo "inventory-diff: DIFFERENT (static=$static dynamic=$dynamic)" >&2
exit 1
