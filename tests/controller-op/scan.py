#!/usr/bin/env python3
"""Static guard: no role or playbook gives a host a 1Password token, reads one there or runs `op` there.

olympus-sdk#343 (converge spec §8.1): a host has no /etc/olympus token, no `op` CLI and no 1Password
token from first boot; every 1Password read runs on the controller with the owner's own sign-in.

Walks every task in roles/*/{tasks,handlers}/*.yml and playbooks/**/*.yml (blocks, rescue, always,
pre_tasks, post_tasks, handlers included) and fails when a task:
  1. names a 1Password token file (op-service-account-token) or a *_op_token_file variable,
  2. sets OP_SERVICE_ACCOUNT_TOKEN (or OP_CONNECT_TOKEN) in `environment`,
  3. runs the `op` CLI (argv[0] `op`, a command line starting with `op `, or a role's *_op_cmd
     wrapper) without `delegate_to: localhost`, unless it runs in a `hosts: localhost` play or in a
     role that only `hosts: localhost` plays apply (the Cloudflare API roles),
  4. installs the 1password-cli package (apt/homebrew/homebrew_cask, any state but absent),
  5. writes a file whose content is op_service_account_token.
Comments are not scanned (the YAML is parsed). Also fails when a deleted path is back.

  python3 tests/controller-op/scan.py [repo]      (exit 1 on a finding)
"""
import pathlib
import re
import sys

import yaml


class Loader(yaml.SafeLoader):
    pass


def _any_tag(loader, suffix, node):  # !unsafe, !vault and friends: keep the plain value
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


Loader.add_multi_constructor("!", _any_tag)

TOKEN_FILE = re.compile(r"op-service-account-token|_op_token_file\b")
CMD_MODULES = {"command", "shell", "raw", "ansible.builtin.command", "ansible.builtin.shell",
               "ansible.builtin.raw", "ansible.legacy.command", "ansible.legacy.shell"}
PKG_MODULES = {"apt", "ansible.builtin.apt", "package", "ansible.builtin.package",
               "community.general.homebrew", "community.general.homebrew_cask", "homebrew", "homebrew_cask"}
NESTED = ("block", "rescue", "always", "tasks", "pre_tasks", "post_tasks", "handlers")
GONE = ["playbooks/push/place-op-token.yml", "roles/op-cache", "roles/onepassword-cli",
        "roles/nfs-mounts", "roles/nas-media-mount", "roles/unifi-dns"]


def tasks_in(node):
    if isinstance(node, list):
        for item in node:
            yield from tasks_in(item)
    elif isinstance(node, dict):
        yield node
        for key in NESTED:
            if key in node:
                yield from tasks_in(node[key])


def runs_op(task):
    for mod in CMD_MODULES:
        if mod not in task:
            continue
        args = task[mod]
        if isinstance(args, str):
            return re.match(r"\s*(\S*/)?op\s", args + " ") is not None
        if isinstance(args, dict):
            argv = args.get("argv")
            if isinstance(argv, list) and argv and (str(argv[0]).rsplit("/", 1)[-1] == "op" or "_op_bin" in str(argv[0])):
                return True
            if isinstance(argv, str) and "_op_cmd" in argv:
                return True
            cmd = args.get("cmd", "")
            if isinstance(cmd, str) and re.match(r"\s*(\S*/)?op\s", cmd + " "):
                return True
    return False


def installs_op_cli(task):
    for mod in PKG_MODULES:
        args = task.get(mod)
        if not isinstance(args, dict):
            continue
        names = args.get("name", [])
        names = [names] if isinstance(names, str) else names or []
        if any("1password-cli" in str(n) for n in names) and str(args.get("state", "present")) != "absent":
            return True
    return False


ROLE_KEYS = ("include_role", "import_role", "ansible.builtin.include_role", "ansible.builtin.import_role")


def load(path):
    return yaml.load(path.read_text(), Loader=Loader)  # noqa: S506 (SafeLoader subclass)


def controller_roles(repo):
    """Roles applied only by `hosts: localhost` plays (and by at least one)."""
    applied = {}
    for path in repo.glob("playbooks/**/*.yml"):
        for play in load(path) or []:
            if not isinstance(play, dict) or "hosts" not in play:
                continue
            names = [r if isinstance(r, str) else r.get("role", r.get("name")) for r in play.get("roles", [])]
            for task in tasks_in([play.get(k, []) for k in NESTED]):
                for key in ROLE_KEYS:
                    if isinstance(task.get(key), dict):
                        names.append(task[key].get("name"))
            for name in names:
                applied.setdefault(name, set()).add(str(play["hosts"]).strip())
    return {name for name, hosts in applied.items() if hosts == {"localhost"}}


def check(repo):
    findings = []
    on_controller = controller_roles(repo)
    files = sorted(list(repo.glob("roles/*/tasks/*.yml")) + list(repo.glob("roles/*/handlers/*.yml"))
                   + list(repo.glob("playbooks/**/*.yml")))
    for path in files:
        rel = path.relative_to(repo)
        doc = load(path)
        controller_file = rel.parts[0] == "roles" and rel.parts[1] in on_controller
        localhost_plays = [p for p in (doc if isinstance(doc, list) else []) if isinstance(p, dict)
                           and str(p.get("hosts", "")).strip() == "localhost"]
        local_tasks = {id(t) for p in localhost_plays for t in tasks_in([p.get(k, []) for k in NESTED])}
        for task in tasks_in(doc):
            name = task.get("name", "<unnamed>")
            text = yaml.safe_dump({k: v for k, v in task.items() if k not in NESTED}, default_flow_style=True)
            if TOKEN_FILE.search(text):
                findings.append(f"{rel}: '{name}' names a 1Password token file")
            env = task.get("environment")
            if isinstance(env, dict) and {"OP_SERVICE_ACCOUNT_TOKEN", "OP_CONNECT_TOKEN"} & set(env):
                findings.append(f"{rel}: '{name}' sets a 1Password token in environment")
            on_ctl = controller_file or id(task) in local_tasks
            if runs_op(task) and task.get("delegate_to") != "localhost" and not on_ctl:
                findings.append(f"{rel}: '{name}' runs op without delegate_to: localhost")
            if installs_op_cli(task):
                findings.append(f"{rel}: '{name}' installs the 1Password CLI")
            if "op_service_account_token" in text:
                findings.append(f"{rel}: '{name}' uses op_service_account_token")
    for gone in GONE:
        if (repo / gone).exists():
            findings.append(f"{gone} is back (deleted in olympus-sdk#343)")
    return len(files), findings


def main():
    repo = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parents[2])
    count, findings = check(repo)
    for f in findings:
        print(f"FAIL: {f}")
    if findings:
        return 1
    print(f"PASS: {count} task files, no host-side 1Password token, op call or op CLI install")
    print(f"      controller-only roles (hosts: localhost plays): {', '.join(sorted(controller_roles(repo)))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
