#!/usr/bin/env python3
"""Offline checks for shared provider defaults, precedence, exclusions and policy."""

import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import capture, context_overlay

root = Path(sys.argv[1]).resolve()
fixture = {
    "models": {},
    "providers": {
        "gateway": {"base_url": "https://gateway.example", "enabled_models": ["*"]},
        "other": {"base_url": "https://other.example"},
        "off": {"when": {"enabled": False}},
        "openrouter": {},
    },
    "tools": {"fixture": {}},
}


def render(llm, tool="fixture", error=None):
    template = (
        context_overlay({"llm": llm}, clear=("llm",))
        + '{{- includeTemplate "llm/tool-config" (mergeOverwrite $ctx (dict "tool" '
        + json.dumps(tool) + ")) -}}"
    )
    result = capture(root, ["execute-template"], stdin=template)
    if error:
        assert result.returncode != 0 and error in result.stderr, result.stderr
        return None
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# Missing and empty defaults preserve opt-in behavior.
for defaults in (None, [], {}):
    data = copy.deepcopy(fixture)
    if defaults is not None:
        data["default_providers"] = defaults
    assert render(data)["providers"] == {}

# Both reference forms work without any per-tool declaration.
for defaults in (["gateway"], {"gateway": {"provider": "gateway"}}):
    data = copy.deepcopy(fixture)
    data["default_providers"] = defaults
    data["tools"]["fixture"]["enabled_models"] = ["first"]
    result = render(data)
    assert set(result["providers"]) == {"gateway"}
    assert result["enabled_models"] == ["first", "gateway/*"]

# Exercise brace alternatives, character classes and ** against a small catalog.
# zsh is already required by verify and expands this common picker glob subset.
def matched_models(patterns, catalog):
    with tempfile.TemporaryDirectory() as tmp:
        for model in catalog:
            path = Path(tmp) / model
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        commands = ["setopt NULL_GLOB"]
        for pattern in patterns:
            assert re.fullmatch(r"[a-zA-Z0-9./@_*,?{}\[\]!-]+", pattern), pattern
            commands.append(f"print -r -- {pattern}")
        output = subprocess.check_output(["zsh", "-fc", "\n".join(commands)], cwd=tmp, text=True)
        return [catalog.intersection(line.split()) for line in output.splitlines()]


data = copy.deepcopy(fixture)
data["model_floors"] = [
    {"stem": "gpt-", "min": "6"},
    {"stem": "grok-", "min": "4.7"},
    {"stem": "claude-opus-", "min": "5.2", "seps": [".", "-"]},
]
data["default_providers"] = ["gateway"]
data["tools"]["fixture"]["enabled_models"] = ["gpt-7*", "default", "gateway/claude-opus-*", "gpt-*"]
gpt = {"other/gpt-6-sol", "gateway/gpt-6", "gateway/vendor/gpt-6.2-sol", "gateway/gpt-10"}
opus = {"gateway/claude-opus-5.2", "gateway/vendor/claude-opus-5-10"}
grok = {"gateway/vendor/grok-4.7", "gateway/grok-4.10", "gateway/grok-5"}
catalog = gpt | opus | grok | {
    "default", "gateway/gpt-5.9", "gateway/grok-4.6", "gateway/claude-opus-5-1",
    "other/claude-opus-5-2", "gateway/unrelated",
}
patterns = render(data)["enabled_models"]
gateway_gpt = {model for model in gpt if model.startswith("gateway/")}
assert matched_models(patterns, catalog) == [gpt, {"default"}, opus, gateway_gpt | opus | grok]
data["model_floors"] = [{"stem": "gpt-", "min": "6.0"}]
data["tools"]["fixture"]["enabled_models"] = []
assert matched_models(render(data)["enabled_models"], catalog) == [gateway_gpt]
data["model_floors"] = [{"stem": "gpt-", "min": "6.21"}]
render(data, error="model floor")

# Defaults < ordered sets < tool, preserving nested fields, false and empty lists.
data = copy.deepcopy(fixture)
data["providers"]["gateway"]["model_overrides"] = {
    "m": {"thinking": {"mode": "effort", "efforts": ["low", "high"]}},
}
data["default_providers"] = {
    "shared": {"provider": "gateway", "headers": {"default": "kept", "winner": "default"}},
    "off": {"provider": "off"},
}
data["provider_sets"] = {
    "first": {"shared": {
        "name": "From set",
        "headers": {"winner": "first"},
        "model_overrides": {"m": {"thinking": {"efforts": ["high"]}}},
    }},
    "second": {"shared": {"headers": {"winner": "second", "second": "kept"}}},
}
data["tools"]["fixture"] = {
    "provider_sets": ["first", "second"],
    "providers": {"shared": {
        "models": False,
        "headers": {"winner": "tool"},
        "model_overrides": {"m": {"thinking": {"efforts": []}}},
    }},
}
result = render(data)
shared = result["providers"]["shared"]
assert shared["name"] == "gateway" and shared["display_name"] == "From set"
assert shared["models"] is False
assert shared["headers"] == {"default": "kept", "second": "kept", "winner": "tool"}
assert shared["model_overrides"]["m"]["thinking"] == {"mode": "effort", "efforts": []}
assert "off" not in result["providers"]

# Short tool refs also preserve inherited settings; map refs may remap an alias.
data["tools"]["fixture"]["providers"] = ["shared"]
data["providers"]["shared"] = {"base_url": "https://short.example"}
assert render(data)["providers"]["shared"]["headers"]["winner"] == "second"
data["tools"]["fixture"]["providers"] = {"shared": {"provider": "other"}}
assert render(data)["providers"]["shared"]["base_url"] == "https://other.example"

# A ref plugin follows plugins/resolve for this tool. Off, the alias is
# absent, so its picker globs and model candidates drop. An unknown name fails.
def render_plugins(llm, providers, error=None):
    template = (
        context_overlay({"llm": llm, "plugins": {"fixture": {"providers": providers}}}, clear=("llm",))
        + '{{- includeTemplate "llm/tool-config" (mergeOverwrite $ctx (dict "tool" "fixture")) -}}'
    )
    result = capture(root, ["execute-template"], stdin=template)
    if error:
        assert result.returncode != 0 and error in result.stderr, result.stderr
        return None
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


plugin = {"name": "pi-cursor-sdk", "source": "npm:pi-cursor-sdk"}
plugin_data = copy.deepcopy(fixture)
plugin_data["default_providers"] = ["other"]
plugin_data["tools"]["fixture"] = {
    "providers": {"cursor": {"provider": "gateway", "plugin": "pi-cursor-sdk"}},
    "enabled_models": ["cursor/kept", "other/*"],
    "model": ["cursor/model", "other/model"],
}
off = render_plugins(plugin_data, [{**plugin, "when": {"enabled": False}}])
assert "cursor" not in off["providers"]
assert off["enabled_models"] == ["other/*"]
assert off["model"] == "other/model"
on = render_plugins(plugin_data, [{**plugin, "when": {"enabled": True}}])
assert "cursor" in on["providers"]
assert on["enabled_models"] == ["cursor/kept", "other/*", "cursor/*"]
assert on["model"] == "cursor/model"
plugin_data["tools"]["fixture"]["providers"]["cursor"]["plugin"] = "not-a-plugin"
render_plugins(plugin_data, [{**plugin, "when": {"enabled": True}}], error='unknown plugin "not-a-plugin"')

# Exclusions win over defaults, sets and explicit tool refs. They also remove
# picker patterns and cause model/role candidate lists to take the fallback.
data["tools"]["fixture"].update({
    "exclude_providers": ["shared", "missing"],
    "providers": {"shared": {"provider": "gateway"}, "other": {"provider": "other"}},
    "enabled_models": ["shared/*", "off/*", "other/*"],
    "model": ["shared/model", "other/model"],
    "default_models": {"task": ["shared/model", "other/model"]},
})
result = render(data)
assert set(result["providers"]) == {"other"}
assert result["enabled_models"] == ["other/*"]
assert result["model"] == "other/model" and result["default_models"]["task"] == "other/model"

# A published model list skips a missing id and continues to the next
# candidate, including another model on the same alias. `:effort` is not part
# of the id. models: false and a missing cache do not invent an empty list.
data = copy.deepcopy(fixture)
data["default_providers"] = ["gateway", "other"]
data["providers"]["gateway"]["models"] = ["grok/kept", "cursor/next"]
data["tools"]["fixture"]["default_models"] = {"smol": [
    "gateway/grok/kept", "gateway/cursor/next", "other/model",
]}
assert render(data)["default_models"]["smol"] == "gateway/grok/kept"
data["providers"]["gateway"]["models"] = ["cursor/next"]
data["tools"]["fixture"]["default_models"]["smol"][0] = "gateway/grok/kept:low"
assert render(data)["default_models"]["smol"] == "gateway/cursor/next"
data["providers"]["gateway"]["models"] = False
assert render(data)["default_models"]["smol"] == "gateway/grok/kept:low"
cache = Path(tempfile.mkdtemp()) / "models.json"
cache.write_text(json.dumps({"data": [{"id": "cursor/next"}]}))
data = copy.deepcopy(fixture)
data["default_providers"] = ["gateway"]
data["providers"]["gateway"]["models_cache"] = "fixture-models"
data["tools"]["fixture"]["model"] = [
    "gateway/grok/kept", "gateway/cursor/next:medium", "other/absent",
]
template = (
    context_overlay({
        "llm": data,
        "path": {"cache": {"fixture-models": str(cache)}},
    }, clear=("llm",))
    + '{{- includeTemplate "llm/tool-config" (mergeOverwrite $ctx (dict "tool" "fixture")) -}}'
)
cached_result = capture(root, ["execute-template"], stdin=template)
assert cached_result.returncode == 0, cached_result.stderr
cached = json.loads(cached_result.stdout)
assert cached["model"] == "gateway/cursor/next:medium", cached["model"]
cache.unlink()
missing = capture(root, ["execute-template"], stdin=template)
assert missing.returncode == 0, missing.stderr
assert json.loads(missing.stdout)["model"] == "gateway/grok/kept"

# extra_models unions with a published cache without replacing discovery, and
# list-valued llm.models lines pick the newest release each provider serves
# (including bare scalar default_models against the selected provider).
rollout_dir = Path(tempfile.mkdtemp())
slow_cache = rollout_dir / "slow.json"
fast_cache = rollout_dir / "fast.json"
slow_cache.write_text(json.dumps({"data": [
    {"id": "claude-opus-5-5"},
    {"id": "claude-sonnet-5-5"},
]}))
fast_cache.write_text(json.dumps({"data": [
    {"id": "claude-opus-5-6"},
    {"id": "claude-sonnet-5-6"},
]}))
rollout = copy.deepcopy(fixture)
rollout["models"] = {
    "claude": {
        "opus": ["claude-opus-5-6", "claude-opus-5-5"],
        "sonnet": ["claude-sonnet-5-6", "claude-sonnet-5-5"],
    },
}
rollout["default_providers"] = {
    "slow": {
        "provider": "gateway",
        "models_cache": "slow-models",
        "extra_models": ["claude-opus-5-6"],
    },
    "fast": {
        "provider": "other",
        "models_cache": "fast-models",
    },
}
rollout["tools"]["fixture"] = {
    "model": ["slow/${claude.sonnet}", "fast/${claude.sonnet}"],
    "default_models": {
        "plan": ["slow/${claude.opus}:high"],
        "advisor": ["slow/${claude.sonnet}:medium"],
        "fast_advisor": ["fast/${claude.sonnet}:medium"],
        "opus": "${claude.opus}",
        "sonnet": "${claude.sonnet}",
    },
}
rollout_tmpl = (
    context_overlay({
        "llm": rollout,
        "path": {"cache": {
            "slow-models": str(slow_cache),
            "fast-models": str(fast_cache),
        }},
    }, clear=("llm",))
    + '{{- includeTemplate "llm/tool-config" (mergeOverwrite $ctx (dict "tool" "fixture")) -}}'
)
rollout_res = capture(root, ["execute-template"], stdin=rollout_tmpl)
assert rollout_res.returncode == 0, rollout_res.stderr
rollout_cfg = json.loads(rollout_res.stdout)
assert rollout_cfg["model"] == "slow/claude-sonnet-5-5", rollout_cfg
assert rollout_cfg["default_models"]["plan"] == "slow/claude-opus-5-6:high", rollout_cfg
assert rollout_cfg["default_models"]["advisor"] == "slow/claude-sonnet-5-5:medium", rollout_cfg
assert rollout_cfg["default_models"]["fast_advisor"] == "fast/claude-sonnet-5-6:medium", rollout_cfg
assert rollout_cfg["default_models"]["opus"] == "claude-opus-5-6", rollout_cfg
assert rollout_cfg["default_models"]["sonnet"] == "claude-sonnet-5-5", rollout_cfg

# Invalid effective refs fail early, including inherited OpenRouter aliases.
data = copy.deepcopy(fixture)
data["default_providers"] = ["missing"]
render(data, error='unknown provider "missing"')
data = copy.deepcopy(fixture)
data["tools"]["fixture"]["provider_sets"] = ["missing"]
render(data, error='unknown set "missing"')
for tool in ("pi", "omp", "hermes", "opencode"):
    for ref in ({"openrouter": {"provider": "other"}}, {"router": {"provider": "openrouter"}}):
        for source in ("default", "set"):
            data = copy.deepcopy(fixture)
            data["tools"] = {tool: {}}
            if source == "default":
                data["default_providers"] = ref
            else:
                data["provider_sets"] = {"fixture": ref}
                data["tools"][tool]["provider_sets"] = ["fixture"]
            render(data, tool=tool, error="OpenRouter provider is not allowed")
            data["tools"][tool]["exclude_providers"] = list(ref)
            assert render(data, tool=tool)["providers"] == {}

# Protocol filtering is by capability, not a hard-coded provider blacklist.
# A multi-protocol gateway adapts to CC; an explicit incompatible override
# is filtered, never silently rewritten to a different protocol.
data = copy.deepcopy(fixture)
data["default_providers"] = ["gateway", "other"]
data["providers"]["gateway"]["api_types"] = ["openai-completions", "openai-responses", "anthropic-messages", "google-generative-ai"]
data["tools"]["fixture"] = {
    "supported_provider_types": ["anthropic-messages"],
    "enabled_models": ["other/*"],
}
result = render(data)
assert set(result["providers"]) == {"gateway"}
assert result["providers"]["gateway"]["type"] == "anthropic-messages"
assert result["enabled_models"] == ["gateway/*"]
# The first api_types entry is the primary when the client accepts it.
data["providers"]["gateway"]["api_types"] = ["anthropic-messages", "openai-completions"]
data["tools"]["fixture"]["supported_provider_types"] = ["openai-completions", "anthropic-messages"]
assert render(data)["providers"]["gateway"]["type"] == "anthropic-messages"
data["tools"]["fixture"]["providers"] = {"gateway": {"type": "openai-completions"}}
data["tools"]["fixture"]["supported_provider_types"] = ["anthropic-messages"]
assert render(data)["providers"] == {}

# Shared sets use the same precedence as explicit sets, with tool refs last.
data = copy.deepcopy(fixture)
data["default_provider_sets"] = ["shared"]
data["provider_sets"] = {"shared": {"alias": {"provider": "gateway", "headers": {"winner": "default"}}}}
data["tools"]["fixture"] = {"providers": {"alias": {"headers": {"winner": "tool"}}}}
assert render(data)["providers"]["alias"]["headers"] == {"winner": "tool"}
data["tools"]["fixture"]["exclude_providers"] = ["alias"]
assert render(data)["providers"] == {}
data["default_provider_sets"] = ["missing"]
render(data, error='unknown set "missing"')

# Exercise the repository declarations, not a duplicate opt-in table. No
# credentials/catalogs are fetched: CI suppresses pass, and only routing
# fields from tool-config are returned.
for host in ("iv", "personal", "ci"):
    template = r'''
{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" HOST) -}}
{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}
{{- $result := dict -}}
{{- range $tool, $_ := $ctx.llm.tools -}}
  {{- $cfg := includeTemplate "llm/tool-config" (mergeOverwrite (deepCopy $ctx) (dict "tool" $tool)) | fromJson -}}
  {{- $iv := dict -}}
  {{- range $alias := list "iv-codex" "iv-cc" "iv-anthropic" "iv" -}}
    {{- if hasKey $cfg.providers $alias -}}
      {{- $_ := set $iv $alias (pick (index $cfg.providers $alias) "type" "auth_field") -}}
    {{- end -}}
  {{- end -}}
  {{- $_ := set $result $tool (dict "providers" $iv "patterns" (default (list) (index $cfg "enabled_models")) "model_provider" (default "" (index $cfg "model_provider"))) -}}
{{- end -}}
{{- $result | toJson -}}
'''.replace("HOST", json.dumps(host))
    result = capture(root, ["execute-template"], stdin=template, env={"CI": "true"})
    assert result.returncode == 0, result.stderr
    for tool, cfg in json.loads(result.stdout).items():
        aliases = set(cfg["providers"])
        if tool == "pen" and host != "ci":
            assert cfg["model_provider"] == ("iv-codex" if host == "iv" else "magpie"), (host, cfg)
        if tool == "pinky" and host != "ci":
            # The saved key is for the Magpie service, so IV is never selected.
            assert cfg["model_provider"] == "magpie", (host, cfg)
        if host == "ci":
            assert not aliases, (host, tool, cfg)
            assert not any(p.startswith(("iv/", "iv-codex/", "iv-cc/", "iv-anthropic/")) for p in cfg["patterns"])
            continue
        expected = {"iv", "iv-codex", "iv-cc", "iv-anthropic"}
        if tool in ("codex", "codex-api"):
            expected.remove("iv-anthropic")
        elif tool == "claude-code":
            expected = {"iv-cc", "iv-anthropic"}
        elif tool == "agy-api":
            expected = set()
        elif tool == "pinky":
            # openai-completions only, so the Anthropic IV aliases are dropped.
            expected = {"iv", "iv-codex"}
        assert aliases == expected, (host, tool, cfg)
        if host == "personal":
            assert cfg["model_provider"] not in aliases, (host, tool, cfg)
            if tool in ("pi", "omp"):
                assert any(p.startswith(("iv/", "iv-codex/", "iv-cc/", "iv-anthropic/")) for p in cfg["patterns"]), (host, tool, cfg)
        for alias, provider in cfg["providers"].items():
            field = {"iv": "default-auth-token", "iv-anthropic": "default-auth-token", "iv-codex": "codex-auth-token", "iv-cc": "cc-auth-token"}[alias]
            assert provider["auth_field"] == field, (host, tool, alias, provider)
        if tool == "pen":
            assert cfg["providers"]["iv"]["type"] == "openai-completions"
            assert cfg["providers"]["iv-codex"]["type"] == "openai-completions"
            assert cfg["providers"]["iv-cc"]["type"] == "anthropic-messages"
            assert cfg["providers"]["iv-anthropic"]["type"] == "anthropic-messages"
        if tool in ("pi", "omp"):
            candidates = {"iv-codex/gpt-6-sol", "magpie/codex/gpt-6.2-sol", "iv-codex/gpt-5.9"}
            admitted = set().union(*matched_models(cfg["patterns"], candidates))
            assert admitted == candidates - {"iv-codex/gpt-5.9"}, (tool, admitted)
            assert not any(p in {"*", "**", alias + "/*", alias + "/**"} for alias in (*expected, "magpie") for p in cfg["patterns"]), (tool, cfg["patterns"])

print("ok LLM providers: defaults, precedence, exclusions, protocol negotiation, IV client/host matrix and picker policy")
