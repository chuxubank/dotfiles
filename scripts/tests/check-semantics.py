#!/usr/bin/env python3

import json
import sys
from pathlib import Path, PurePath

from _testlib import capture

root = Path(sys.argv[1])
result = capture(root, ["data"])
if result.returncode != 0:
    raise SystemExit(result.stderr or f"chezmoi data failed ({result.returncode})")
data = json.loads(result.stdout)


def fail(scope, message):
    raise SystemExit(f"{scope}: {message}")


def below(path, root_path):
    parts = PurePath(path).parts
    root_parts = PurePath(root_path).parts
    return parts[: len(root_parts)] == root_parts


def check_integrations():
    scope = "integration semantics"
    owners = data["integration_owners"]
    agents = data["integration_agents"]
    tools = data["tools"]

    def check_agent_paths(owner, where, declarations):
        for agent, paths in declarations.items():
            if agent not in agents:
                fail(scope, f"{owner}.{where}: unknown agent {agent!r}")
            for path in paths:
                if not below(path, agents[agent]):
                    fail(scope, f"{owner}.{where}.{agent}: {path!r} is outside {agents[agent]!r}")

    for agent in agents:
        if agent not in tools:
            fail(scope, f"agent root references unknown tool {agent!r}")

    for owner, spec in owners.items():
        if owner not in tools:
            fail(scope, f"unknown owner {owner!r}")
        lifecycle = spec["lifecycle"]
        target_names = [target["tool"] for target in spec["targets"]]
        if len(target_names) != len(set(target_names)):
            fail(scope, f"{owner}: duplicate targets")
        unknown_targets = set(target_names) - set(agents)
        if unknown_targets:
            fail(scope, f"{owner}: unknown targets {sorted(unknown_targets)}")
        for target in spec["targets"]:
            agent = target["tool"]
            if "post_install" in target:
                check_agent_paths(owner, "post_install.move", {agent: target["post_install"]["move"].values()})
            probe = target.get("installed")
            if probe and not below(probe["path"], agents[target["tool"]]):
                fail(
                    scope,
                    f"{owner}.targets.{target['tool']}.installed.path: "
                    f"{probe['path']!r} is outside {agents[target['tool']]!r}",
                )

        cleanup = lifecycle.get("cleanup", {})
        for field in ("standalone", "json_hooks"):
            check_agent_paths(owner, f"cleanup.{field}", cleanup.get(field, {}))
        markdown = cleanup.get("markdown_refs", {})
        check_agent_paths(owner, "cleanup.markdown_refs", markdown.get("agents", {}))
        marked = cleanup.get("marked_files", {})
        check_agent_paths(
            owner,
            "cleanup.marked_files",
            {agent: [rule["path"] for rule in rules] for agent, rules in marked.items()},
        )

    print("ok integration semantics")


def check_plugin_managers():
    scope = "plugin manager semantics"
    managers = data["plugin_managers"]
    tools = data["tools"]
    plugins = data["plugins"]
    allowed = {"{source}", "{name}", "{installed}", "{ref_args}"}

    for name, manager in managers.items():
        if name not in tools:
            fail(scope, f"unknown tool {name!r}")
        if name not in plugins:
            fail(scope, f"{name}: missing plugins.{name} declaration")
        if manager.get("identity_transform") == "npm_name":
            if manager["identity"] != "source":
                fail(scope, f"{name}: npm_name identity transform requires identity: source")
            sources = [
                provider.get("source", "")
                for provider in plugins[name].get("providers", [])
            ]
            sources.extend(
                provider.get("sources", {}).get(name, "")
                for provider in plugins.get("providers", [])
                if name in provider.get("sources", {})
            )
            bad_sources = [
                source for source in sources if not source.startswith(("npm:", "git:"))
            ]
            if bad_sources:
                fail(scope, f"{name}: npm identities require npm: or git: sources: {bad_sources}")
        commands = [manager["uninstall"]]
        if manager.get("install"):
            commands.append(manager["install"])
        if manager.get("enable"):
            commands.append(manager["enable"])
        marketplace = manager.get("marketplaces")
        if marketplace:
            commands.extend([marketplace["install"], marketplace["uninstall"]])
        for command_args in commands:
            unknown = {
                token
                for token in command_args
                if token.startswith("{") and token.endswith("}") and token not in allowed
            }
            if unknown:
                fail(scope, f"{name}: unknown command placeholders {sorted(unknown)}")

    for name, spec in tools.items():
        steps = spec.get("plugin_upgrades", [])
        for step in steps:
            command_args = step.get("command")
            if not isinstance(command_args, list) or not command_args or not all(
                isinstance(arg, str) and arg for arg in command_args
            ):
                fail(scope, f"{name}: plugin upgrade command must be a nonempty argument list")
            binary = managers.get(name, {}).get(
                "binary", "claude" if name == "claude-code" else name
            )
            if command_args[0] != binary:
                fail(scope, f"{name}: plugin upgrade must invoke its own binary")
            expansion = step.get("for_each")
            if expansion not in (None, "enabled_plugins"):
                fail(scope, f"{name}: unsupported plugin upgrade expansion {expansion!r}")
            if ("{source}" in command_args) != (expansion == "enabled_plugins"):
                fail(scope, f"{name}: {{source}} requires enabled_plugins expansion")
            if any("{" in arg or "}" in arg for arg in command_args if arg != "{source}"):
                fail(scope, f"{name}: unknown plugin upgrade placeholder")

    scripts = root / "home/.chezmoiscripts"
    fixed = {
        "run_onchange_before_190_reconcile-plugins.py.tmpl",
        "run_onchange_after_200_setup-plugins.py.tmpl",
    }
    actual = {
        path.relative_to(scripts).as_posix()
        for path in scripts.rglob("*plugin*.tmpl")
    }
    if actual != fixed:
        fail(
            scope,
            f"plugin lifecycle scripts must be exactly {sorted(fixed)}, got {sorted(actual)}",
        )

    print("ok plugin manager semantics")


def check_skills():
    scope = "skills semantics"
    tools = data["tools"]
    agents = data["skills"].get("agents", [])
    seen_names = set()
    seen_dirs = set()
    for entry in agents:
        if not isinstance(entry, dict):
            fail(scope, f"agent entry must be an object with name and dir: {entry!r}")
        name = entry.get("name", "")
        rel_dir = entry.get("dir", "")
        owner = entry.get("owner") or name
        if owner not in tools:
            fail(scope, f"agent {name!r} references unknown tool {owner!r}")
        if name in seen_names:
            fail(scope, f"duplicate agent {name!r}")
        seen_names.add(name)
        if not rel_dir or rel_dir.startswith("/") or ".." in PurePath(rel_dir).parts:
            fail(scope, f"agent {name!r} has invalid home-relative dir {rel_dir!r}")
        norm_dir = PurePath(rel_dir).as_posix()
        if norm_dir == ".agents/skills":
            fail(scope, f"agent {name!r} must use a dedicated dir, not shared .agents/skills")
        if norm_dir in seen_dirs:
            fail(scope, f"agent {name!r} shares dir {norm_dir!r} with another agent")
        seen_dirs.add(norm_dir)
    for group_name, providers in (data["skills"].get("provider_groups") or {}).items():
        for provider in providers:
            overrides = provider.get("skills")
            if not overrides:
                continue
            raw_names = provider.get("name")
            patterns = raw_names if isinstance(raw_names, list) else [raw_names]
            excluded = set(provider.get("except") or [])
            has_wildcard = any(ch in pat for pat in patterns for ch in "*?[")
            source = provider.get("source", "")
            for skill_name, rule in overrides.items():
                if skill_name in excluded:
                    fail(
                        scope,
                        f"provider {source!r} ({group_name}) overrides excluded skill {skill_name!r}",
                    )
                if not has_wildcard and skill_name not in patterns:
                    fail(
                        scope,
                        f"provider {source!r} ({group_name}) overrides undeclared skill {skill_name!r}",
                    )
                for mode in ("enabled", "disabled"):
                    if mode not in rule:
                        continue
                    targets = rule[mode]
                    target_list = targets if isinstance(targets, list) else [targets]
                    for agent_name in target_list:
                        if agent_name not in seen_names:
                            fail(
                                scope,
                                f"provider {source!r} ({group_name}) skill {skill_name!r} {mode} references unknown agent {agent_name!r}",
                            )
    print("ok skills semantics")


check_integrations()
check_plugin_managers()
check_skills()
