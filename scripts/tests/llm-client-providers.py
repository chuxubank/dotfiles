#!/usr/bin/env python3
"""Offline native rendering and Goose provider-file synchronization checks.

Each client is its own function. The checks share one home per group because
later projections read the model cache the earlier check left behind.
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import capture, context_overlay

root = Path(sys.argv[1]).resolve()
base = {
    "models": {},
    "default_providers": ["gateway", "second"],
    "providers": {
        "gateway": {
            "name": "Gateway", "base_url": "https://gateway.example",
            "api_types": ["openai-completions", "anthropic-messages"],
            "models": ["vendor/model"],
            "auth": {"path": "Test/Gateway", "field": "gateway-key"},
        },
        "second": {"base_url": "https://second.example", "models": ["another/model"]},
        "google": {"api_types": ["google-generative-ai"], "models": [], "base_url": "https://google.example"},
        "openrouter": {"base_url": "https://openrouter.example"},
    },
    "tools": {
        "aider": {"model": "gemini/native", "supported_provider_types": ["openai-completions", "anthropic-messages", "google-generative-ai", "ollama"]},
        "goose": {"model": "openrouter/vendor/model", "supported_provider_types": ["openai-completions", "anthropic-messages", "ollama"], "providers": ["openrouter"]},
        "claude-code": {"model": "opusplan", "supported_provider_types": ["anthropic-messages"]},
    },
}

def render(path, llm, home, yaml=False, enabled=True, stdin=None, tools=None, error=None, extra=None):
    source = (root / path).read_text()
    declared = {"goose": {"when": {"enabled": enabled}}}
    declared.update(tools or {})
    data = {
        "llm": llm,
        "chezmoi": {"homeDir": str(home), "stdin": stdin or "{}"},
        "host_env": "ci",
        "isDarkMode": True,
        "mcp": {"providers": [{
            "name": "fixture", "description": "Offline fixture",
            "when": {"enabled": True},
            "execution": {"type": "stdio", "cmd": "not-executed"},
        }]},
        "tools": declared,
    }
    if extra:
        data.update(extra)
    # Replace LLM/MCP data outright so no live catalogs or auth are consulted.
    template = (
        context_overlay(data, clear=("llm", "mcp", "tools"))
        + "{{- $ := $ctx -}}{{- with $ctx -}}"
        + source
        + "{{- end -}}"
    )
    result = capture(root, ["execute-template"], stdin=template, env={"CI": "true"})
    if error:
        assert result.returncode != 0 and error in result.stderr, result.stderr or result.stdout
        return result.stderr
    assert result.returncode == 0, result.stderr
    if yaml:
        # Parse as a map, wrapping lists, without requiring PyYAML on CI.
        document = "value:\n" + "\n".join("  " + line for line in result.stdout.splitlines())
        converted = "{{ (" + json.dumps(document) + " | fromYaml).value | toJson }}"
        result = capture(root, ["execute-template"], stdin=converted, env={"CI": "true"})
        assert result.returncode == 0, result.stderr
    return result.stdout

def parse_toml(text):
    template = "{{ (" + json.dumps(text) + " | fromToml) | toJson }}"
    result = capture(root, ["execute-template"], stdin=template, env={"CI": "true"})
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)

def prepare_discovery(home):
    # Shared offline models cache. Codex mutates it and restores these rows.
    model_cache = home / ".cache/llm/models/magpie.json"
    model_cache.parent.mkdir(parents=True)
    rows = [{
        "id": "auto/model@wide", "display_name": "Gateway model",
        "context_window": 500000, "max_output_tokens": 32000,
        "modalities": {"input": ["text", "image"]}, "reasoning": True,
        "reasoning_levels": ["low", "high", "xhigh"],
        "pricing": {"prompt": "0.000002", "completion": "0.000006",
                    "input_cache_read": "0.0000005", "input_cache_write": "0.000003"},
        "native_endpoints": ["/v1/responses"],
    }, {
        "id": "vendor/supported-levels", "context_length": 240000,
        "reasoning": True, "supported_reasoning_levels": [{"effort": "high"}],
        "native_endpoints": ["/v1/messages"],
    }, {"id": "vendor/bare", "native_endpoints": ["/v1/chat/completions"]}]
    model_cache.write_text(json.dumps({"data": rows}))
    discovered = {
        "models": {},
        "default_providers": ["magpie"],
        "providers": {"magpie": {
            "base_url": "https://offline.invalid", "models_cache": "magpie-models-api",
        }},
        "tools": {"pi": {}, "omp": {}},
    }
    return model_cache, rows, discovered

def check_pi_omp(home, discovered):
    for tool, path, yaml in (
        ("pi", "home/dot_pi/private_agent/models.json.tmpl", False),
        ("omp", "home/dot_omp/private_agent/models.yml.tmpl", True),
    ):
        cfg = json.loads(render(path, discovered, home, yaml=yaml))
        models = {m["id"]: m for m in cfg["providers"]["magpie"]["models"]}
        model = models["auto/model@wide"]
        assert model["id"] == "auto/model@wide" and model["name"] == "Gateway model"
        assert model["contextWindow"] == 500000, model
        assert model["maxTokens"] == 32000, model
        assert model["input"] == ["text", "image"] and model["reasoning"] is True, model
        assert model["cost"] == {"input": 2, "output": 6, "cacheRead": 0.5, "cacheWrite": 3}, model
        if tool == "pi":
            assert model["thinkingLevelMap"]["xhigh"] == "xhigh", model
            assert model["thinkingLevelMap"]["medium"] is None, model
            assert model["api"] == "openai-responses" and "baseUrl" not in model, model
            assert models["vendor/supported-levels"]["api"] == "anthropic-messages", models["vendor/supported-levels"]
            assert models["vendor/supported-levels"]["baseUrl"] == "https://offline.invalid"
            assert models["vendor/bare"]["api"] == "openai-completions" and "baseUrl" not in models["vendor/bare"]
        else:
            assert model["thinking"]["efforts"] == ["low", "high", "xhigh"], model
            assert model["api"] == "openai-completions" and "baseUrl" not in model, model
            assert models["vendor/supported-levels"]["api"] == "openai-completions"
        alternative = models["vendor/supported-levels"]
        assert alternative["contextWindow"] == 240000, alternative
        bare = models["vendor/bare"]
        assert bare["name"] == "vendor/bare" and bare["reasoning"] is False, bare
        assert bare["contextWindow"] == 128000 and bare["input"] == ["text"], bare
        assert "thinkingLevelMap" not in bare and "thinking" not in bare, bare

        # Explicit metadata overrides still win over discovery.
        overridden = copy.deepcopy(discovered)
        overridden["tools"][tool]["providers"] = {"magpie": {"model_overrides": {
            "auto/model@wide": {"limit": {"context": 300000}, "reasoning": False},
        }}}
        cfg = json.loads(render(path, overridden, home, yaml=yaml))
        model = next(m for m in cfg["providers"]["magpie"]["models"] if m["id"] == "auto/model@wide")
        assert model["contextWindow"] == 300000 and model["maxTokens"] == 32000, model
        assert model["reasoning"] is False and "thinkingLevelMap" not in model and "thinking" not in model

    # System One uses the origin even when chat uses /v1 on the same provider.
    mixed = copy.deepcopy(discovered)
    mixed["tools"]["omp"]["providers"] = {"magpie": {
        "extra_models": ["vendor/decision"],
        "model_overrides": {"vendor/decision": {"api": "typesafe"}},
    }}
    cfg = json.loads(render("home/dot_omp/private_agent/models.yml.tmpl", mixed, home, yaml=True))
    gateway = cfg["providers"]["magpie"]
    models = {m["id"]: m for m in gateway["models"]}
    judge = models["vendor/decision"]
    assert judge["kind"] == "judge" and judge["api"] == "typesafe", judge
    assert judge["baseUrl"] == "https://offline.invalid" and judge["supportsTools"] is False, judge
    assert gateway["baseUrl"] == "https://offline.invalid/v1"
    assert models["vendor/bare"]["api"] == "openai-completions"

def check_pen(home, discovered):
    # Pen is its own agent and uses Pi's per-model projection: discovered
    # protocol, base URL when it differs, and thinkingLevelMap.
    pen_llm = copy.deepcopy(discovered)
    pen_llm["tools"]["pen"] = {
        "supported_provider_types": [
            "openai-completions", "openai-responses", "anthropic-messages",
        ],
    }
    pen = json.loads(render("home/dot_pencil/models.json.tmpl", pen_llm, home))
    pi_models = json.loads(render("home/dot_pi/private_agent/models.json.tmpl", discovered, home))
    assert set(pen["providers"]) == {"magpie"}
    pen_magpie = pen["providers"]["magpie"]
    pi_magpie = pi_models["providers"]["magpie"]
    assert pen_magpie["api"] == pi_magpie["api"] == "openai-completions"
    assert pen_magpie["baseUrl"] == pi_magpie["baseUrl"]
    assert pen_magpie["apiKey"] == pi_magpie["apiKey"]
    pen_models = {m["id"]: m for m in pen_magpie["models"]}
    pi_by_id = {m["id"]: m for m in pi_magpie["models"]}
    assert set(pen_models) == set(pi_by_id)
    for model_id, model in pen_models.items():
        pi_model = pi_by_id[model_id]
        assert model["api"] == pi_model["api"], (model_id, model["api"])
        assert model.get("baseUrl") == pi_model.get("baseUrl"), model_id
        assert "thinking" not in model
    wide = pen_models["auto/model@wide"]
    assert wide["api"] == "openai-responses" and "baseUrl" not in wide
    assert wide["thinkingLevelMap"]["xhigh"] == "xhigh", wide
    assert wide["thinkingLevelMap"]["medium"] is None, wide
    levels = pen_models["vendor/supported-levels"]
    assert levels["api"] == "anthropic-messages"
    assert levels["baseUrl"] == "https://offline.invalid"
    assert pen_models["vendor/bare"]["api"] == "openai-completions"
    assert render(
        "home/dot_pencil/models.json.tmpl", discovered, home,
        tools={"pen": {"when": {"enabled": False}}},
    ) == ""

def check_compaction(home, discovered):
    # Compaction follows the fixture rules and model aliases, not a pinned id.
    compaction_llm = copy.deepcopy(discovered)
    # Pi's session-title default resolves ${grok} even when the compaction
    # rules below keep their own fixture aliases.
    compaction_llm["models"] = {
        "grok": "grok-fixture",
        "grok_primary": "grok-fixture",
        "gpt_primary": "gpt-fixture",
    }
    compaction_llm["compaction"] = {"thresholds": [
        {"match": "**/${grok_primary}*", "percent": 80},
        {"match": "**/${gpt_primary}*", "reserve_tokens": 424242},
        # Used-token trigger. The 240k fixture window is smaller, so Pi keeps
        # one token; OMP stores the fixed trigger and does not scale it.
        {"match": "**/supported-levels*", "trigger_tokens": 350000},
    ]}
    compaction_llm["tools"] = {
        "pi": {"model": "magpie/auto/model@wide"},
        "omp": {"model": "magpie/auto/model@wide"},
    }
    old_grok = "magpie/grok/grok-fixture-old@500k"
    prior_compaction = {"compaction": {
        "enabled": True,
        "reserveTokens": 32768,
        "modelThresholds": {"other/model": 65},
        "modelOverrides": {
            old_grok: {"reserveTokens": 100000, "keepRecentTokens": 4321},
            "other/model": {"reserveTokens": 12345},
        },
    }, "runtimeOnly": True}
    pi_path = "home/dot_pi/private_agent/modify_settings.json"
    pi = json.loads(render(pi_path, compaction_llm, home, stdin=json.dumps(prior_compaction)))
    assert pi["runtimeOnly"] is True
    assert "modelThresholds" not in pi["compaction"]
    assert pi["compaction"]["modelOverrides"][old_grok] == {"keepRecentTokens": 4321}
    assert "other/model" not in pi["compaction"]["modelOverrides"]
    assert pi["compaction"]["reserveTokens"] == 32768
    assert "chezmoiManagedReserves" not in pi
    gpt_overrides = {
        key: value for key, value in pi["compaction"]["modelOverrides"].items()
        if key.endswith("/gpt-fixture")
    }
    assert gpt_overrides == {"magpie/gpt-fixture": {"reserveTokens": 424242}}
    assert pi["compaction"]["modelOverrides"]["magpie/vendor/supported-levels"] == {"reserveTokens": 1}
    assert "magpie/supported-levels" not in pi["compaction"]["modelOverrides"]
    assert json.loads(render(pi_path, compaction_llm, home, stdin=json.dumps(pi))) == pi
    prior_compaction["compaction"]["modelOverrides"][old_grok].pop("keepRecentTokens")
    pi = json.loads(render(pi_path, compaction_llm, home, stdin=json.dumps(prior_compaction)))
    assert old_grok not in pi["compaction"]["modelOverrides"]
    # Migrate a live override, then retire the rules using the previous output.
    wide = "magpie/auto/model@wide"
    legacy = copy.deepcopy(prior_compaction)
    legacy["chezmoiManagedReserves"] = {wide: 650000}
    legacy["compaction"]["modelOverrides"][wide] = {"reserveTokens": 650000, "keepRecentTokens": 4321}
    legacy["compaction"]["modelOverrides"]["magpie/gpt-6.2-sol"] = {"reserveTokens": 650000, "keepRecentTokens": 9876}
    policy = copy.deepcopy(compaction_llm)
    policy["compaction"]["thresholds"].append({"match": "**/model*", "trigger_tokens": 350000})
    migrated = json.loads(render(pi_path, policy, home, stdin=json.dumps(legacy)))
    assert "chezmoiManagedReserves" not in migrated
    assert migrated["compaction"]["modelOverrides"][wide] == {"reserveTokens": 150000, "keepRecentTokens": 4321}
    assert migrated["compaction"]["modelOverrides"]["magpie/gpt-6.2-sol"] == {"keepRecentTokens": 9876}
    assert json.loads(render(pi_path, policy, home, stdin=json.dumps(migrated))) == migrated
    edited = "magpie/gpt-fixture"
    migrated["compaction"]["modelOverrides"][edited]["reserveTokens"] = 23456
    policy["compaction"]["thresholds"] = []
    retired = json.loads(render(pi_path, policy, home, stdin=json.dumps(migrated)))
    assert retired["compaction"]["modelOverrides"] == {
        wide: {"keepRecentTokens": 4321},
        "magpie/gpt-6.2-sol": {"keepRecentTokens": 9876},
    }
    assert json.loads(render(pi_path, policy, home, stdin=json.dumps(retired))) == retired
    omp_path = "home/dot_omp/private_agent/modify_config.yml"
    prior_omp = {**prior_compaction, "update": {"auto": True, "channel": "canary"}}
    omp_llm = copy.deepcopy(compaction_llm)
    omp_llm["tools"]["omp"]["disabled_providers"] = ["openrouter", "ollama", "custom-off"]
    omp_llm["tools"]["omp"]["settings"] = {
        "prewalk": {"auto": "escalate", "from": "@slow", "autoTarget": "@initial"},
        "isolation": {"backend": "auto"},
        "task": {"maxConcurrency": 5},
    }
    omp_llm["tools"]["omp"]["agent_models"] = {"task": "@task"}
    omp = json.loads(render(omp_path, omp_llm, home, yaml=True, stdin=json.dumps(prior_omp)))
    assert omp["update"] == {"auto": False, "channel": "canary"}
    assert omp["prewalk"] == {"auto": "escalate", "from": "@slow", "autoTarget": "@initial"}
    assert omp["isolation"] == {"backend": "auto"}
    assert omp["task"] == {"maxConcurrency": 5, "agentModelOverrides": {"task": "@task"}}
    assert omp["disabledProviders"] == ["openrouter", "ollama", "custom-off", "openai-codex"]
    assert omp["compaction"]["modelThresholds"] == {
        "magpie/grok-fixture*": "80%",
        "magpie/supported-levels*": "f350000",
        "magpie/vendor/supported-levels*": "f350000",
    }
    assert omp["compaction"]["modelOverrides"]["other/model"] == {"reserveTokens": 12345}
    assert omp["runtimeOnly"] is True
    assert json.loads(render(omp_path, omp_llm, home, yaml=True, stdin=json.dumps(omp))) == omp
    # Two providers advertise the same nested id through the offline catalog.
    scoped = copy.deepcopy(compaction_llm)
    scoped["providers"]["mirror"] = copy.deepcopy(scoped["providers"]["magpie"])
    scoped["default_providers"].append("mirror")
    scoped["compaction"]["thresholds"] = [
        {"match": "magpie/*/model@*", "trigger_tokens": 400000},
        {"match": "**/model*", "trigger_tokens": 350000},
        {"match": "mirror/model*", "trigger_tokens": 100000},
        {"match": "*/vendor/*levels", "percent": 75},
        {"match": "**/vendor*", "percent": 20},
        {"match": "*", "percent": 50},
    ]
    pi = json.loads(render(pi_path, scoped, home))["compaction"]["modelOverrides"]
    omp = json.loads(render(omp_path, scoped, home, yaml=True))["compaction"]["modelThresholds"]
    assert pi[wide]["reserveTokens"] == 100000 and omp[wide] == "f400000"
    assert pi["mirror/auto/model@wide"]["reserveTokens"] == 150000
    assert omp["mirror/auto/model*"] == "f350000"
    for alias in ("magpie", "mirror"):
        key = f"{alias}/vendor/supported-levels"
        assert pi[key]["reserveTokens"] == 60000 and omp[key] == "75%"
        assert omp[f"{alias}/vendor/bare"] == "50%"
        assert f"{alias}/vendor*" not in omp
    scoped["compaction"]["thresholds"][0]["match"] = "magpie/**oops/model"
    render(pi_path, scoped, home, error="** must occupy a whole segment")
    return compaction_llm

def check_codex(home, compaction_llm, model_cache, rows):
    # Codex stores Pi's trigger: the window minus the reserve, or
    # trigger_tokens itself. A percent reserve is the rest of the window.
    # An absolute reserve that consumes the window compacts at the first
    # token. A trigger past 90% of the window is clamped to that. Unmatched
    # and sub-128k entries keep Codex's own default.
    model_cache.write_text(json.dumps({"data": [
        {"id": "grok/grok-fixture@500k", "context_length": 500000, "tool_call": True,
         "reasoning": True, "reasoning_levels": ["low", "medium", "high", "xhigh"]},
        {"id": "grok-fixture", "context_length": 256000, "tool_call": True,
         "reasoning": True, "supported_reasoning_levels": [
             {"effort": "high"}, {"effort": "xhigh"}, {"effort": "nope"}]},
        {"id": "gpt-fixture", "context_length": 1000000, "tool_call": True, "reasoning": True},
        {"id": "gpt-fixture-small", "context_length": 200000, "tool_call": True},
        {"id": "vendor/deeper/gpt-fixture-small", "context_length": 200000, "tool_call": True},
        {"id": "gpt-fixture-mini", "context_length": 200000, "tool_call": True},
        {"id": "supported-levels", "context_length": 500000, "tool_call": True, "reasoning": True},
        {"id": "supported-levels-small", "context_length": 200000, "tool_call": True},
        {"id": "vendor/bare", "tool_call": False},
    ]}))
    codex_llm = copy.deepcopy(compaction_llm)
    codex_llm["compaction"]["thresholds"].insert(0, {
        "match": "magpie/**/${gpt_primary}*small", "trigger_tokens": 150000,
    })
    codex_llm["path_models"] = []
    codex_llm["tools"] = {"codex": {
        "model": "magpie/grok/grok-fixture@500k",
        "reasoning_effort": "high",
    }}
    catalog = json.loads(render(
        "home/.chezmoitemplates/llm/codex-model-catalog", codex_llm, home,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    by_slug = {m["slug"]: m for m in catalog["models"]}
    assert {m["provider"] for m in catalog["models"]} == {"magpie"}
    selected = json.loads(render(
        "home/.chezmoitemplates/llm/codex-model-catalog", codex_llm, home,
        tools={"magpie": {"when": {"enabled": True}}},
        extra={"catalogProvider": "magpie"},
    ))
    assert {m["slug"] for m in selected["models"]} == set(by_slug)
    assert {m["provider"] for m in selected["models"]} == {"magpie"}
    absent = json.loads(render(
        "home/.chezmoitemplates/llm/codex-model-catalog", codex_llm, home,
        tools={"magpie": {"when": {"enabled": True}}},
        extra={"catalogProvider": "not-a-provider"},
    ))
    assert absent["models"] == []
    def efforts(slug):
        return [level["effort"] for level in by_slug[slug]["supported_reasoning_levels"]]
    assert efforts("grok/grok-fixture@500k") == ["low", "medium", "high", "xhigh"]
    assert by_slug["grok/grok-fixture@500k"]["default_reasoning_level"] == "high"
    assert efforts("grok-fixture") == ["high", "xhigh"]
    assert by_slug["grok-fixture"]["default_reasoning_level"] == "high"
    assert efforts("gpt-fixture") == ["low", "medium", "high"]
    assert by_slug["gpt-fixture"]["default_reasoning_level"] == "high"
    # xhigh on high+max goes up to max. A model that stops at high stays there.
    # Nothing configured keeps medium, not the first listed level.
    nearest_llm = copy.deepcopy(codex_llm)
    nearest_llm["tools"]["codex"]["reasoning_effort"] = "xhigh"
    nearest = json.loads(render(
        "home/.chezmoitemplates/llm/codex-model-catalog", nearest_llm, home,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    nearest_by_slug = {m["slug"]: m for m in nearest["models"]}
    assert nearest_by_slug["grok/grok-fixture@500k"]["default_reasoning_level"] == "xhigh"
    assert nearest_by_slug["gpt-fixture"]["default_reasoning_level"] == "high"
    tie_rows = json.loads(model_cache.read_text())
    tie_rows["data"].append({
        "id": "vendor/tie", "tool_call": True, "reasoning": True,
        "reasoning_levels": ["high", "max"],
    })
    tie_rows["data"].append({
        "id": "vendor/only-xhigh", "tool_call": True, "reasoning": True,
        "reasoning_levels": ["xhigh"],
    })
    model_cache.write_text(json.dumps(tie_rows))
    tied = json.loads(render(
        "home/.chezmoitemplates/llm/codex-model-catalog", nearest_llm, home,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    tied_by_slug = {m["slug"]: m for m in tied["models"]}
    assert tied_by_slug["vendor/tie"]["default_reasoning_level"] == "max"
    assert tied_by_slug["vendor/only-xhigh"]["default_reasoning_level"] == "xhigh"
    unset = copy.deepcopy(nearest_llm)
    del unset["tools"]["codex"]["reasoning_effort"]
    unset_catalog = json.loads(render(
        "home/.chezmoitemplates/llm/codex-model-catalog", unset, home,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    unset_by_slug = {m["slug"]: m for m in unset_catalog["models"]}
    assert unset_by_slug["grok/grok-fixture@500k"]["default_reasoning_level"] == "medium"
    assert unset_by_slug["vendor/only-xhigh"]["default_reasoning_level"] == "xhigh"
    assert by_slug["vendor/bare"]["supported_reasoning_levels"] == []
    assert by_slug["grok/grok-fixture@500k"]["auto_compact_token_limit"] == 400000
    assert by_slug["grok-fixture"]["auto_compact_token_limit"] == 204800
    assert by_slug["gpt-fixture"]["auto_compact_token_limit"] == 575758
    assert by_slug["gpt-fixture-small"]["auto_compact_token_limit"] == 150000
    assert by_slug["vendor/deeper/gpt-fixture-small"]["auto_compact_token_limit"] == 150000
    assert by_slug["gpt-fixture-mini"]["auto_compact_token_limit"] == 1
    assert by_slug["supported-levels"]["auto_compact_token_limit"] == 350000
    assert by_slug["supported-levels-small"]["auto_compact_token_limit"] == 180000
    assert "auto_compact_token_limit" not in by_slug["vendor/bare"]
    assert by_slug["vendor/bare"]["context_window"] == 32768
    # Native OpenAI subscription drops model_provider and model_catalog_json so
    # Codex keeps its live built-in catalog, while preserving custom providers.
    native_llm = copy.deepcopy(codex_llm)
    native_llm["providers"]["openai"] = {"name": "OpenAI"}
    native_llm["tools"]["codex"] = {
        "model": "openai/gpt-fixture",
        "reasoning_effort": "high",
        "providers": {"openai": {"provider": "openai"}},
    }
    prior_codex = 'model_provider = "magpie"\nmodel_catalog_json = "/tmp/old.json"\n'
    native_cfg = parse_toml(render(
        "home/dot_codex/modify_private_config.toml", native_llm, home,
        stdin=prior_codex, tools={"magpie": {"when": {"enabled": True}}, "luvus": {}},
    ))
    assert native_cfg["features"]["daemon_auto_start"] is False
    without_luvus = parse_toml(render(
        "home/dot_codex/modify_private_config.toml", native_llm, home,
        stdin=prior_codex, tools={"magpie": {}, "luvus": {"when": {"enabled": False}}},
    ))
    assert "daemon_auto_start" not in without_luvus["features"]
    assert native_cfg["model"] == "gpt-fixture", native_cfg
    assert "model_provider" not in native_cfg, native_cfg
    assert "model_catalog_json" not in native_cfg, native_cfg
    assert "magpie" in native_cfg["model_providers"], native_cfg
    model_cache.write_text(json.dumps({"data": rows}))

def check_name_index(home, model_cache, rows):
    # Name-only consumers retain their existing contract.
    template = '{{ includeTemplate "llm/fetch-models" (dict "type" "openai-completions" "base_url" "https://offline.invalid" "auth_key" "" "cache_file" ' + json.dumps(str(model_cache)) + ') }}'
    names = capture(root, ["execute-template"], stdin=template)
    assert names.returncode == 0, names.stderr
    assert json.loads(names.stdout) == {row["id"]: row.get("display_name", row["id"]) for row in rows}

def check_aider(home, llm):
    # Model-scoped routing means two inherited OpenAI endpoints never overwrite
    # a single global base/key. Provider prefixes in the upstream id survive.
    settings_path = "home/private_dot_aider.model.settings.yml.tmpl"
    settings = {entry["name"]: entry["extra_params"] for entry in json.loads(render(settings_path, llm, home, yaml=True))}
    assert settings["gateway/vendor/model"]["model"] == "vendor/model"
    assert settings["gateway/vendor/model"]["api_base"] == "https://gateway.example/v1"
    assert settings["second/another/model"]["api_base"] == "https://second.example/v1"

def check_goose(home, llm):
    # Goose retains the explicitly selected native provider, not the last
    # alphabetic provider in its inherited map.
    goose_config = "home/.chezmoitemplates/agent/goose.yaml"
    cfg = json.loads(render(goose_config, llm, home, yaml=True))
    assert cfg["GOOSE_PROVIDER"] == "openrouter" and cfg["GOOSE_MODEL"] == "vendor/model"
    llm["tools"]["goose"]["model"] = "gateway/vendor/model"
    cfg = json.loads(render(goose_config, llm, home, yaml=True))
    assert cfg["GOOSE_PROVIDER"] == "custom_chezmoi_gateway"
    assert cfg["GOOSE_MODEL"] == "vendor/model"

    sync_path = "home/.chezmoiscripts/run_onchange_after_955_sync-goose-providers.py.tmpl"
    script = home / "sync.py"
    script.write_text(render(sync_path, llm, home))
    subprocess.run([sys.executable, "-W", "error", "-m", "py_compile", str(script)], check=True)
    directory = home / ".config/goose/custom_providers"
    directory.mkdir(parents=True)
    user = directory / "user.json"
    user.write_text('{"user": true}')
    subprocess.run([sys.executable, str(script)], check=True)
    gateway = json.loads((directory / "custom_chezmoi_gateway.json").read_text())
    assert gateway["engine"] == "openai"
    assert gateway["base_url"] == "https://gateway.example/v1/chat/completions"
    assert gateway["auth"] == {"command": str(home / "bin/pass-field"), "args": ["Test/Gateway", "gateway-key"]}
    assert "api_key_env" not in gateway and gateway["dynamic_models"] is True
    assert (directory / "custom_chezmoi_gateway.json").stat().st_mode & 0o777 == 0o600
    subprocess.run([sys.executable, str(script)], check=True)
    # Make a write fail: the sync exits nonzero and can be retried; user files
    # are untouched. No real Goose process or authentication command is run.
    target = directory / "custom_chezmoi_gateway.json"
    target.unlink()
    target.mkdir()
    assert subprocess.run([sys.executable, str(script)], capture_output=True).returncode != 0
    target.rmdir()
    subprocess.run([sys.executable, str(script)], check=True)
    script.write_text(render(sync_path, llm, home, enabled=False))
    subprocess.run([sys.executable, str(script)], check=True)
    assert list(directory.iterdir()) == [user]
    assert user.read_text() == '{"user": true}'

def check_claude(home, llm):
    # CC has no registry. Inheritance must not hijack a native/login model;
    # explicitly qualified models select exactly one compatible endpoint.
    cc_path = "home/dot_claude/modify_settings.json"
    cfg = json.loads(render(cc_path, llm, home))
    assert "ANTHROPIC_BASE_URL" not in cfg["env"] and cfg["model"] == "opusplan"
    native = copy.deepcopy(llm)
    native["providers"]["native"] = {"api_types": ["anthropic-messages"], "base_url": "https://native.example"}
    native["tools"]["claude-code"]["providers"] = {"iv-cc": {"provider": "native"}}
    cfg = json.loads(render(cc_path, native, home))
    assert cfg["env"]["ANTHROPIC_BASE_URL"] == "https://native.example"
    llm["tools"]["claude-code"]["model"] = "gateway/vendor/model"
    cfg = json.loads(render(cc_path, llm, home))
    assert cfg["env"]["ANTHROPIC_BASE_URL"] == "https://gateway.example"
    assert cfg["model"] == "vendor/model"
    # Switching back removes managed routing left by the selected gateway.
    llm["tools"]["claude-code"]["model"] = "opusplan"
    cfg = json.loads(render(cc_path, llm, home, stdin=json.dumps(cfg)))
    assert "ANTHROPIC_BASE_URL" not in cfg["env"]

def check_grok(home):
    # Grok's local catalog keeps every alias selectable, independent of
    # the default. Helpers stay named and never replace native session auth.
    grok_llm = {
        "models": {"grok": "grok-4.7"},
        "default_providers": ["magpie"],
        "providers": {"magpie": {
            "name": "Magpie",
            "base_url": "https://gateway.example",
            "owner": "magpie",
            "api_types": ["openai-completions", "openai-responses", "anthropic-messages", "google-generative-ai"],
            "auth": {"path": "Test/Magpie", "field": "gateway-key"},
            "models": ["grok/grok-4.7-build-fast@500k"],
        }},
        "tools": {"grok": {
            "supported_provider_types": ["openai-completions", "openai-responses"],
            "model": [
                "magpie/grok/${grok}-build-fast@500k",
                "${grok}[fast=true]",
            ],
        }},
    }
    grok_path = "home/dot_grok/modify_config.toml"
    prior = """
[models]
default = "magpie"

[endpoints]
models_base_url = "https://old.example/v1"

[auth]
auth_provider_command = "old"

[model.magpie]
model = "old"
api_key = "secret"

[model."grok/grok-4.7-build-fast@500k"]
model_provider = "magpie"
api_key = "secret"

[model."grok-4.7-build-fast"]
context_window = 1
temperature = 0.2

[model.custom]
temperature = 0.1

[model_providers.magpie]
base_url = "https://old.example/v1"

[auth_provider.magpie]
command = "old"
"""
    on = parse_toml(render(
        grok_path, grok_llm, home, stdin=prior,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    grok_id = "grok/grok-4.7-build-fast@500k"
    assert on["models"]["default"] == "magpie/" + grok_id
    assert "models_base_url" not in on.get("endpoints", {})
    assert "auth_provider_command" not in on.get("auth", {})
    assert on["auth_provider"]["magpie"] == {
        "command": str(home / "bin/pass-field"), "args": ["Test/Magpie", "gateway-key"],
    }
    assert "magpie" not in on["model"] and grok_id not in on["model"]
    assert on["model"]["magpie/" + grok_id]["model"] == grok_id
    assert on["model"]["magpie/" + grok_id]["auth_provider"] == "magpie"
    assert on["model_providers"]["magpie"] == {
        "base_url": "https://gateway.example/v1", "api_backend": "chat_completions",
    }
    # The retired native id must not survive as a custom proxy model.
    assert "grok-4.7-build-fast" not in on["model"]
    assert on["model"]["custom"]["temperature"] == 0.1
    off = parse_toml(render(
        grok_path, grok_llm, home, stdin=prior,
        tools={"magpie": {"when": {"enabled": False}}},
    ))
    assert off["models"]["default"] == "grok-4.7[fast=true]"
    assert "grok-4.7-build-fast" not in off["model"]
    assert "endpoints" not in off or "models_base_url" not in off["endpoints"]
    assert "auth" not in off or "auth_provider_command" not in off["auth"]
    assert "magpie" not in off["model"] and grok_id not in off["model"]
    assert "model_providers" not in off or "magpie" not in off["model_providers"]
    assert "auth_provider" not in off or "magpie" not in off["auth_provider"]
    assert off["model"]["custom"]["temperature"] == 0.1

    # Same upstream id on two providers still yields two independent rows.
    # Messages and responses use their own native backend.
    routed = copy.deepcopy(grok_llm)
    routed["default_providers"] = ["gateway", "magpie"]
    routed["providers"]["gateway"] = {
        "name": "Gateway",
        "base_url": "https://other.example",
        "api_types": ["openai-responses"],
        "auth": {"path": "Test/Gateway", "field": "gateway-key"},
        "models": ["vendor/model", grok_id],
    }
    routed["providers"]["messages"] = {
        "base_url": "https://messages.example",
        "api_types": ["anthropic-messages"],
        "models": ["vendor/model"],
        "auth": {"path": "Test/Claude", "field": "key"},
    }
    routed["default_providers"].append("messages")
    routed["tools"]["grok"]["supported_provider_types"].append("anthropic-messages")
    routed["tools"]["grok"]["model"] = [
        "gateway/vendor/model",
        "magpie/grok/${grok}-build-fast@500k",
        "${grok}[fast=true]",
    ]
    chosen = parse_toml(render(
        grok_path, routed, home, stdin=prior,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    assert chosen["models"]["default"] == "gateway/vendor/model"
    assert chosen["model_providers"]["gateway"]["base_url"] == "https://other.example/v1"
    assert chosen["model_providers"]["gateway"]["api_backend"] == "responses"
    assert chosen["model_providers"]["messages"]["api_backend"] == "messages"
    assert chosen["model_providers"]["messages"]["base_url"] == "https://messages.example/v1"
    assert chosen["model"]["messages/vendor/model"]["auth_provider"] == "messages"
    assert chosen["model"]["gateway/" + grok_id]["model_provider"] == "gateway"
    assert chosen["model"]["magpie/" + grok_id]["model_provider"] == "magpie"
    assert chosen["auth_provider"]["gateway"]["args"] == ["Test/Gateway", "gateway-key"]
    assert grok_id not in chosen["model"] and "magpie" not in chosen["model"]
    assert chosen["model"]["custom"]["temperature"] == 0.1
    # Discovery metadata survives the Grok projection, including slashed ids.
    discovered_grok = copy.deepcopy(grok_llm)
    discovered_grok["providers"]["magpie"].pop("models")
    discovered_grok["providers"]["magpie"]["models_cache"] = "magpie-models-api"
    rich = parse_toml(render(
        grok_path, discovered_grok, home, stdin=prior,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    card = rich["model"]["magpie/auto/model@wide"]
    assert card["model"] == "auto/model@wide" and card["context_window"] == 500000
    assert card["max_completion_tokens"] == 32000 and card["auth_provider"] == "magpie"
    assert "api_key" not in card

    # Host-disabled aliases (not just provider names) must be pruned too.
    aliased = copy.deepcopy(grok_llm)
    aliased["providers"]["company"] = {
        "base_url": "https://company.example", "models": ["shared/model"],
        "when": {"enabled": {"host_env": ["iv"]}},
    }
    aliased["default_provider_sets"] = ["company"]
    aliased["provider_sets"] = {"company": {"iv-codex": {"provider": "company"}}}
    stale = prior + '''
[model."iv-codex/shared/model"]
model = "shared/model"
model_provider = "iv-codex"
[model_providers.iv-codex]
base_url = "https://company.example/v1"
[auth_provider.iv-codex]
command = "old"
'''
    cleaned = parse_toml(render(
        grok_path, aliased, home, stdin=stale,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    assert "iv-codex/shared/model" not in cleaned["model"]
    assert "iv-codex" not in cleaned["model_providers"]
    assert "iv-codex" not in cleaned["auth_provider"]
    aliased["providers"]["company"]["when"] = {"enabled": True}
    registered = parse_toml(render(
        grok_path, aliased, home, stdin=stale,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    assert registered["model"]["iv-codex/shared/model"]["model"] == "shared/model"
    assert registered["model_providers"]["iv-codex"]["base_url"] == "https://company.example/v1"
    assert "magpie/" + grok_id in registered["model"]

    pooled = copy.deepcopy(routed)
    pooled["providers"]["magpie"]["enabled_models"] = ["**"]
    pooled["tools"]["grok"]["enabled_models"] = ["${grok}-build-fast*"]
    both = parse_toml(render(
        grok_path, pooled, home, stdin=prior,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    assert both["models"]["default"] == "gateway/vendor/model"
    assert "magpie/" + grok_id in both["model"]
    assert grok_id not in both["model"] and "magpie" not in both["model"]
    # Re-rendering must be idempotent and remove disabled aliases' rows.
    again = parse_toml(render(grok_path, pooled, home, stdin=render(
        grok_path, pooled, home, stdin=prior, tools={"magpie": {"when": {"enabled": True}}},
    ), tools={"magpie": {"when": {"enabled": True}}}))
    assert again == both
    disabled = parse_toml(render(grok_path, pooled, home, stdin=render(
        grok_path, pooled, home, stdin=prior, tools={"magpie": {"when": {"enabled": True}}},
    ), tools={"magpie": {"when": {"enabled": False}}}))
    assert "magpie/" + grok_id not in disabled["model"]
    assert "magpie" not in disabled["auth_provider"]
    assert "grok-4.7-build-fast" not in both["model"]

def check_pinky(home):
    # Pinky owns one OpenAI-compatible slot. Sibling service entries and
    # app-owned keys stay; the managed URL is the inference base, with /v1.
    pinky_llm = {
        "models": {},
        "default_providers": ["gateway"],
        "providers": {
            "gateway": {"base_url": "https://gateway.example", "models": ["vendor/model"]},
        },
        "tools": {"pinky": {
            "model": ["gateway/vendor/model"],
            "supported_provider_types": ["openai-completions"],
            "limits": {"steps": 500, "minutes": 60, "cost": 10},
        }},
    }
    prior = json.dumps({
        "KeepDays": 30,
        "PilotProvider": "anthropic",
        "PilotModels": {"openai-compatible": "old", "other": "kept"},
        "PilotURLs": {"other": "https://example.invalid"},
    })
    merged = json.loads(render(
        "home/private_Library/Application Support/private_Pinky/modify_private_settings.json",
        pinky_llm, home, stdin=prior,
    ))
    assert merged["PilotService"] == "openai-compatible"
    assert merged["PilotModels"] == {"openai-compatible": "vendor/model", "other": "kept"}, merged
    assert merged["PilotURLs"]["openai-compatible"] == "https://gateway.example/v1", merged
    assert merged["PilotURLs"]["other"] == "https://example.invalid"
    assert merged["KeepDays"] == 30
    assert merged["PilotProvider"] == "anthropic"
    assert merged["PilotMaxSteps"] == 500
    assert merged["PilotMaxMinutes"] == 60
    assert merged["PilotMaxCost"] == 10
    assert render(
        "home/private_Library/Application Support/private_Pinky/modify_private_settings.json",
        pinky_llm, home,
        tools={"pinky": {"when": {"enabled": False}}},
    ) == ""
    # CI skips the Magpie domain lookup. The render must succeed and leave
    # the existing settings in place instead of writing an empty URL.
    skipped = copy.deepcopy(pinky_llm)
    skipped["providers"]["gateway"] = {
        "public_scheme": "https",
        "public_prefix": "magpie",
        "public_domain": {"path": "Test/Host", "field": "domain"},
        "models": ["vendor/model"],
    }
    skipped_out = json.loads(render(
        "home/private_Library/Application Support/private_Pinky/modify_private_settings.json",
        skipped, home, stdin=prior,
    ))
    assert skipped_out["PilotModels"]["openai-compatible"] == "old"
    assert "PilotService" not in skipped_out
    assert skipped_out["PilotMaxSteps"] == 500
    assert skipped_out["PilotMaxMinutes"] == 60
    assert skipped_out["PilotMaxCost"] == 10


def check_craft(home):
    # Craft takes the protocol path from the provider type. The alias name
    # does not decide whether /v1 is appended.
    craft_llm = {
        "models": {},
        "default_providers": ["gateway", "router", "local", "claude", "gemini", "versioned"],
        "providers": {
            "gateway": {"base_url": "https://gateway.example", "models": False},
            "router": {"base_url": "https://openrouter.ai/api", "models": False},
            "local": {"api_types": ["ollama"], "base_url": "http://localhost:11434", "models": False},
            "claude": {"api_types": ["anthropic-messages"], "base_url": "https://anthropic.example", "models": False},
            "gemini": {"api_types": ["google-generative-ai"], "base_url": "https://generativelanguage.googleapis.com", "models": False},
            "versioned": {"base_url": "https://integrate.api.nvidia.com/v1", "models": False},
        },
        "tools": {"craft-agents": {"model": "gateway/vendor/model"}},
    }
    craft_path = "home/dot_craft-agent/modify_config.json"
    craft = json.loads(render(craft_path, craft_llm, home, stdin=""))
    bases = {item["slug"]: item.get("baseUrl") for item in craft["llmConnections"]}
    assert bases == {
        "gateway": "https://gateway.example/v1",
        "router": "https://openrouter.ai/api/v1",
        "local": "http://localhost:11434/v1",
        "claude": "https://anthropic.example",
        "gemini": "https://generativelanguage.googleapis.com/v1beta",
        "versioned": "https://integrate.api.nvidia.com/v1",
    }, bases
    assert craft["defaultLlmConnection"] == "gateway"
    winner = next(item for item in craft["llmConnections"] if item["slug"] == "gateway")
    assert winner["defaultModel"] == "vendor/model", winner
    assert craft["workspaces"] == []
    assert craft["activeWorkspaceId"] is None
    assert craft["activeSessionId"] is None

    # Existing state from stdin preserves unmanaged keys, per-slug createdAt,
    # and workspace fallback timestamps; map-valued models stay sorted.
    craft_llm["providers"]["gateway"]["models"] = {"z-model": "Z", "a-model": "A"}
    prior = json.dumps({
        "llmConnections": [{"slug": "gateway", "createdAt": 1700000100}],
        "workspaces": [{"id": "ws-1", "createdAt": 1700000000}],
        "activeWorkspaceId": "ws-1",
        "activeSessionId": "sess-1",
        "unmanagedFlag": True,
    })
    merged = json.loads(render(craft_path, craft_llm, home, stdin=prior))
    assert merged["unmanagedFlag"] is True
    assert merged["activeWorkspaceId"] == "ws-1"
    assert merged["activeSessionId"] == "sess-1"
    assert merged["workspaces"] == [{"id": "ws-1", "createdAt": 1700000000}]
    by_slug = {item["slug"]: item for item in merged["llmConnections"]}
    assert by_slug["gateway"]["createdAt"] == 1700000100
    assert by_slug["router"]["createdAt"] == 1700000000
    assert by_slug["gateway"]["models"] == ["a-model", "z-model"]

def check_model_cache(home):
    # Cache refresh consumes raw providers, before tool-config negotiates an alias type.
    refresh_llm = {
        "providers": {
            "google": {
                "api_types": ["google-generative-ai"],
                "base_url": "https://generativelanguage.googleapis.com",
                "auth": {"path": "Test/Google"},
                "model_caches": {"google-models-api": {"auth_field": "gemini-api-key"}},
            },
            "google-openai": {
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "auth": {"path": "Test/Google"},
                "model_caches": {"google-openai-models-api": {"auth_field": "gemini-api-key"}},
            },
            "multi": {
                "api_types": ["anthropic-messages", "openai-completions"],
                "base_url": "https://multi.example",
                "auth": {"path": "Test/Multi"},
                "model_caches": {"iv-cc-models-api": {}},
            },
        },
    }
    script = render(
        "home/.chezmoiscripts/run_onchange_after_950_refresh-llm-models.sh.tmpl",
        refresh_llm, home,
    )
    assert '"https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"' in script, script
    assert '"google-generative-ai" "Test/Google" "gemini-api-key"' in script, script
    assert '"https://multi.example/v1/models"' in script, script
    subprocess.run(["sh", "-n"], input=script, text=True, check=True)

    bindir = home / "bin"
    bindir.mkdir()
    pass_field = bindir / "pass-field"
    pass_field.write_text("#!/bin/sh\nprintf '%s' fixture-key\n")
    pass_field.chmod(0o755)
    curl = bindir / "curl"
    curl.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "with open(os.environ['CURL_LOG'], 'a') as log:\n"
        "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if os.environ.get('CURL_FAIL'):\n"
        "    print('curl: (22) The requested URL returned error: 401', file=sys.stderr)\n"
        "    sys.exit(22)\n"
        "url = sys.argv[-1]\n"
        "key = 'NATIVE_BODY' if '/v1beta/models?' in url else 'COMPAT_BODY'\n"
        "if key in os.environ:\n"
        "    print(os.environ[key]); sys.exit(0)\n"
        "if '/v1beta/models?' in url:\n"
        "    print(json.dumps({'models': [\n"
        "        {'name': 'models/gemini-kept'}, {'name': 'models/gemini-new'},\n"
        "    ]}))\n"
        "else:\n"
        "    print(json.dumps({'data': [{'id': 'vendor/fresh'}]}))\n"
    )
    curl.chmod(0o755)
    log = home / "curl-log"
    google_cache = home / ".cache/llm/models/google.json"
    google_cache.parent.mkdir(parents=True)
    google_cache.write_text(json.dumps({"models": [
        {"name": "models/gemini-kept"}, {"name": "models/gemini-old"},
    ]}))
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "CURL_LOG": str(log), "CURL_FAIL": ""}
    result = subprocess.run(["sh"], input=script, text=True, capture_output=True, env=env)
    assert result.returncode == 0 and not result.stderr, result.stderr
    assert "refresh provider=google cache=google-models-api added=1 removed=1" in result.stdout, result.stdout
    assert "+ gemini-new" in result.stdout and "- gemini-old" in result.stdout, result.stdout
    assert "gemini-kept" not in result.stdout
    assert "refresh provider=multi cache=iv-cc-models-api models=1" in result.stdout, result.stdout
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(calls) == 3, calls
    native = next(call for call in calls if "/v1beta/models?" in call[-1])
    assert native[-1].endswith("?pageSize=1000&key=fixture-key"), native
    assert "-H" not in native, native
    compatible = next(call for call in calls if "/openai/models" in call[-1])
    assert "Authorization: Bearer fixture-key" in compatible, compatible
    multi = next(call for call in calls if "multi.example" in call[-1])
    assert "Authorization: Bearer fixture-key" in multi, multi
    caches = list((home / ".cache/llm/models").glob("*.json"))
    assert len(caches) == 3, caches
    previous = {cache: cache.read_bytes() for cache in caches}
    for invalid in ("<html>temporary error</html>", '{"error":{"message":"failed"}}',
                    "{}", '{"models":null,"data":null}', '{"models":[{}],"data":[{}]}',
                    '{"models":[{"name":1}],"data":[{"id":1}]}'):
        result = subprocess.run(
            ["sh"], input=script, text=True, capture_output=True,
            env={**env, "NATIVE_BODY": invalid, "COMPAT_BODY": invalid},
        )
        assert result.returncode == 0, result.stderr
        assert result.stderr.count("preserving previous cache") == 3, result.stderr
        assert "removed=" not in result.stdout, result.stdout
        assert all(cache.read_bytes() == content for cache, content in previous.items())
        assert not list((home / ".cache/llm/models").glob(".models.*"))

    # Native Google compatibility shape and explicitly empty model lists
    # are valid and may replace the cache.
    result = subprocess.run(
        ["sh"], input=script, text=True, capture_output=True,
        env={**env, "NATIVE_BODY": '{"data":[{"id":"compat/native"}]}',
             "COMPAT_BODY": '{"data":[]}'},
    )
    assert result.returncode == 0 and not result.stderr, result.stderr
    assert json.loads(google_cache.read_text()) == {"data": [{"id": "compat/native"}]}
    for cache in caches:
        if cache != google_cache:
            assert json.loads(cache.read_text()) == {"data": []}
    result = subprocess.run(
        ["sh"], input=script, text=True, capture_output=True,
        env={**env, "NATIVE_BODY": '{"models":[]}', "COMPAT_BODY": '{"data":[]}'},
    )
    assert result.returncode == 0 and not result.stderr, result.stderr
    assert json.loads(google_cache.read_text()) == {"models": []}

    for cache in caches:
        cache.write_text("previous cache\n")
    result = subprocess.run(
        ["sh"], input=script, text=True, capture_output=True, env={**env, "CURL_FAIL": "1"},
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr.count("warning: failed to refresh provider=") == 3, result.stderr
    assert all(cache.read_text() == "previous cache\n" for cache in caches)
    assert not list((home / ".cache/llm/models").glob(".models.*"))

    # Other protocol shapes are validated by the same refresh entry point.
    helper = script.split("if ! refresh_models", 1)[0]
    for protocol, good, empty, invalid in (
        ("ollama", '{"models":[{"name":"ollama/keep"}]}', '{"models":[]}', '{"models":[{}]}'),
        ("opencode", '{"opencode":{"models":{"keep":{"name":"Keep"}}}}',
         '{"opencode":{"models":{}}}', '{"opencode":{"models":{"keep":null}}}'),
    ):
        isolated = home / f"{protocol}-fixture.json"
        isolated.write_text(good)
        command = helper + f'\nrefresh_models fixture {protocol} "{isolated}" https://example.invalid none {protocol}\n'
        result = subprocess.run(
            ["sh"], input=command, text=True, capture_output=True,
            env={**env, "COMPAT_BODY": invalid},
        )
        assert result.returncode != 0 and isolated.read_text() == good, result.stderr
        result = subprocess.run(
            ["sh"], input=command, text=True, capture_output=True,
            env={**env, "COMPAT_BODY": empty},
        )
        assert result.returncode == 0 and json.loads(isolated.read_text()) == json.loads(empty), result.stderr

    # Curl stdout/stderr can echo a key, as can the URL itself. The helper
    # must return a fallback without exposing any of them to diagnostics.
    curl.write_text(
        "#!/bin/sh\n"
        'printf "response fixture-secret\\n"\n'
        'printf "curl error fixture-secret\\n" >&2\n'
        "exit 28\n"
    )
    for label in ("", ' "label" "fixture-provider"'):
        template = (
            '{{ includeTemplate "http/get-json" (dict "url" '
            '"https://example.invalid/models?key=fixture-secret"' + label + ') }}'
        )
        result = capture(root, ["execute-template"], stdin=template, env=env)
        assert result.returncode == 0 and result.stdout.strip() == "{}", result.stdout
        assert "exit 28" in result.stderr, result.stderr
        assert "fixture-secret" not in result.stderr, result.stderr
        assert "example.invalid" not in result.stderr, result.stderr


def check_gptel(home):
    gptel_llm = {
        "models": {"gpt_primary": "gpt-fixture"},
        "default_providers": ["magpie", "gateway", "anthropic", "dotted", "ollama", "google", "login"],
        "providers": {
            "magpie": {
                "name": "Magpie",
                "base_url": "https://magpie.example/ignored",
                "api_types": ["openai-completions", "anthropic-messages"],
                "api_key": "secret-sentinel",
                "auth": {"path": "Test/Magpie", "field": "gateway-key"},
                "models_cache": "magpie-models-api",
                "owner": "magpie",
            },
            "gateway": {
                "name": "Gateway",
                "base_url": "https://gateway.example/api",
                "api_key": "secret-sentinel",
                "auth": {"path": "Test/Gateway", "field": "gateway-key"},
            },
            "anthropic": {
                "name": "Anthropic",
                "base_url": "http://anthropic.example",
                "api_types": ["anthropic-messages"],
                "auth": {"path": "Test/Anthropic", "field": "token"},
            },
            "dotted": {
                "name": "Dotted",
                "base_url": "https://dotted.example",
                "models": ["vendor.v2", "plain"],
                "auth": {"path": "Test/Dotted", "field": "k"},
            },
            "ollama": {
                "name": "Ollama",
                "base_url": "http://localhost:11434",
                "api_types": ["ollama"],
            },
            "google": {
                "name": "Gemini",
                "base_url": "https://generativelanguage.googleapis.com",
                "api_types": ["google-generative-ai"],
                "auth": {"path": "Test/Google", "field": "gemini-api-key"},
            },
            "login": {"name": "LoginOnly"},
        },
        "tools": {"gptel": {
            "supported_provider_types": [
                "openai-completions", "anthropic-messages",
                "google-generative-ai", "ollama",
            ],
            "model": ["magpie/grok/kept", "gateway/vendor/model"],
            "small_model": ["gateway/small.id"],
        }},
    }
    custom = "home/dot_config/cat-emacs/modify_custom.el"
    magpie_on = {"magpie": {"when": {"enabled": True}}}
    on = render(custom, gptel_llm, home, tools=magpie_on)
    assert '(gptel--magpie gptel-make-openai "Magpie"' in on, on
    assert ':host "magpie.example"' in on and ':protocol "https"' in on, on
    assert ':endpoint "/v1/chat/completions"' in on and "/ignored" not in on, on
    assert ':auth ("Test/Magpie" "gateway-key")' in on, on
    assert "cat/gptel-api-key-from-pass" not in on, on
    assert "cat-gptel-backends" in on and "cat-gptel-managed-backends" not in on, on
    assert "with-eval-after-load 'gptel" not in on, on
    assert 'gptel--magpie :cache ' in on and on.count("magpie.json") == 1, on
    assert ':host "gateway.example"' in on and ':endpoint "/api/v1/chat/completions"' in on, on
    assert '(gptel--anthropic gptel-make-anthropic "Anthropic"' in on, on
    assert ':host "anthropic.example"' in on and ':protocol "http"' in on, on
    assert ':endpoint "/v1/messages"' in on, on
    assert '(gptel--google gptel-make-gemini "Gemini"' in on and ':endpoint "/v1beta/models"' in on, on
    assert '("Dotted" :include "^\\\\(vendor\\\\.v2\\\\|plain\\\\)$")' in on, on
    ollama = on[on.index('(gptel--ollama gptel-make-ollama "Ollama"'):on.index(":stream t)", on.index('(gptel--ollama gptel-make-ollama "Ollama"'))]
    assert ':host "localhost:11434"' in ollama and ':endpoint "/api/chat"' in ollama, ollama
    assert ":key" not in ollama, ollama
    assert "gptel--login" not in on and "LoginOnly" not in on, on
    assert "secret-sentinel" not in on, on
    assert "Magpie:grok/kept" in on and "Gateway:small.id" in on, on
    order = ["gptel--anthropic", "gptel--dotted", "gptel--gateway", "gptel--google", "gptel--magpie", "gptel--ollama"]
    positions = [on.index(symbol) for symbol in order]
    assert positions == sorted(positions), positions
    off = render(custom, gptel_llm, home, tools={"magpie": {"when": {"enabled": False}}})
    assert "gptel--magpie" not in off and "secret-sentinel" not in off, off
    assert "Magpie:grok/kept" in off and "gptel--gateway" in off, off
    # A disabled backend keeps the menu name from the last declaration.
    renamed = copy.deepcopy(gptel_llm)
    renamed["default_provider_sets"] = ["shared"]
    renamed["provider_sets"] = {"shared": {"magpie": {"name": "Shared"}}}
    renamed["tools"]["gptel"]["providers"] = {"magpie": {"name": "Personal"}}
    off = render(custom, renamed, home, tools={"magpie": {"when": {"enabled": False}}})
    assert "Personal:grok/kept" in off and "gptel--magpie" not in off, off
    bad = copy.deepcopy(gptel_llm)
    bad["providers"]["gateway"]["headers"] = {"X-Test": "1"}
    render(custom, bad, home, tools=magpie_on, error="request headers")

def check_agy_api(home):
    # Antigravity CLI's per-provider settings files read both OpenAI-shaped
    # (Magpie) and Google-shaped caches under google-generative-ai negotiation,
    # and emit empty JSON when a provider is disabled.
    google_cache = home / ".cache/llm/models/google.json"
    google_cache.write_text(json.dumps({"models": [{
        "name": "models/gemini-3.1-pro-preview",
        "displayName": "Gemini 3.1 Pro Preview",
        "inputTokenLimit": 1048576,
        "outputTokenLimit": 65536,
        "thinking": True,
    }]}))
    agy_llm = {
        "models": {"grok_primary": "grok-4.7"},
        "default_providers": ["magpie"],
        "providers": {
            "magpie": {
                "name": "Magpie",
                "base_url": "https://gateway.example",
                "owner": "magpie",
                "api_types": ["openai-completions", "openai-responses", "anthropic-messages", "google-generative-ai"],
                "auth": {"path": "Test/Magpie", "field": "gateway-key"},
                "models_cache": "magpie-models-api",
            },
            "google": {
                "name": "Google",
                "base_url": "https://generativelanguage.googleapis.com",
                "api_types": ["google-generative-ai"],
                "auth": {"path": "Test/Google", "field": "gemini-api-key"},
                "models_cache": "google-models-api",
            },
        },
        "tools": {"agy-api": {
            "supported_provider_types": ["google-generative-ai"],
            "providers": ["google"],
            "model": ["magpie/auto/model@wide", "google/gemini-3.1-pro-preview"],
        }},
    }
    magpie_path = "home/dot_gemini/config/settings/magpie.json.tmpl"
    google_path = "home/dot_gemini/config/settings/google.json.tmpl"
    on = json.loads(render(
        magpie_path, agy_llm, home,
        tools={"magpie": {"when": {"enabled": True}}},
    ))
    assert on["modelProvider"] == "gemini", on
    card = on["customModelsConfig"]["customModels"]["auto/model@wide"]
    assert card["modelName"] == "gemini-api://models/auto/model@wide", card
    assert card["label"] == "auto/model@wide", card
    assert card["maxTokens"] == 500000, card
    assert card["toolFormatterType"] == "TOOL_FORMATTER_TYPE_NONE", card
    assert card["modelFeatures"]["supportsImages"] is True, card
    assert card["modelFeatures"]["supportsVideo"] is False, card
    assert card["modelFeatures"]["supportsThinking"] is True, card
    assert "supportsToolCalls" not in card["modelFeatures"], card
    off = json.loads(render(
        magpie_path, agy_llm, home,
        tools={"magpie": {"when": {"enabled": False}}},
    ))
    assert off == {}, off
    google = json.loads(render(
        google_path, agy_llm, home,
        tools={"magpie": {"when": {"enabled": False}}},
    ))
    gcard = google["customModelsConfig"]["customModels"]["gemini-3.1-pro-preview"]
    assert gcard["modelName"] == "gemini-api://models/gemini-3.1-pro-preview", gcard
    assert gcard["maxTokens"] == 1048576, gcard
    assert gcard["modelFeatures"]["supportsThinking"] is True, gcard


def check_extra_and_adaptive(home):
    # extra_models unions unlisted ids into discovered providers, enriches them
    # from models-dev, avoids duplicates, and derives adaptive thinking from
    # reasoning_options (effort without budget_tokens) on anthropic-messages.
    ds_file = home / ".cache/llm/data-set/models-dev.json"
    ds_file.parent.mkdir(parents=True, exist_ok=True)
    ds_file.write_text(json.dumps({
        "anthropic": {
            "id": "anthropic",
            "models": {
                "claude-opus-5-6": {
                    "id": "claude-opus-5-6",
                    "name": "Claude Opus 5.6",
                    "reasoning": True,
                    "reasoning_options": [{"type": "effort", "values": ["low", "medium", "high", "xhigh", "max"]}],
                    "modalities": {"input": ["text", "image"]},
                    "limit": {"context": 1000000, "output": 128000},
                    "cost": {"input": 4, "output": 20, "cache_read": 0.2, "cache_write": 5},
                    "tool_call": True,
                },
                "claude-sonnet-5-5": {
                    "id": "claude-sonnet-5-5",
                    "name": "Claude Sonnet 5.5",
                    "reasoning": True,
                    "reasoning_options": [{"type": "effort", "values": ["low", "medium", "high", "xhigh", "max"]}],
                    "modalities": {"input": ["text", "image"]},
                    "limit": {"context": 1000000, "output": 128000},
                    "cost": {"input": 3, "output": 15, "cache_read": 0.3, "cache_write": 3.75},
                    "tool_call": True,
                },
                "claude-opus-4-6": {
                    "id": "claude-opus-4-6",
                    "name": "Claude Opus 4.6",
                    "reasoning": True,
                    "reasoning_options": [
                        {"type": "toggle"},
                        {"type": "effort", "values": ["low", "medium", "high", "max"]},
                        {"type": "budget_tokens", "min": 1024},
                    ],
                    "modalities": {"input": ["text", "image"]},
                    "limit": {"context": 200000, "output": 64000},
                    "tool_call": True,
                },
            },
        },
        "openai": {
            "id": "openai",
            "models": {
                "gpt-6.2-sol": {
                    "id": "gpt-6.2-sol",
                    "name": "GPT-6.2 Sol",
                    "reasoning": True,
                    "reasoning_options": [{"type": "effort", "values": ["low", "medium", "high"]}],
                    "limit": {"context": 400000, "output": 128000},
                    "tool_call": True,
                },
            },
        },
    }))
    cc_cache = home / ".cache/llm/models/iv-cc.json"
    cc_cache.parent.mkdir(parents=True, exist_ok=True)
    cc_cache.write_text(json.dumps({"data": [
        {"id": "claude-sonnet-5-5"},
        {"id": "claude-opus-4-6"},
    ]}))
    codex_cache = home / ".cache/llm/models/iv-codex.json"
    codex_cache.write_text(json.dumps({"data": [{"id": "gpt-6.2-sol"}]}))
    llm_cfg = {
        "compaction": {"thresholds": []},
        "models": {
            "claude": {
                "opus": ["claude-opus-5-6", "claude-opus-4-6"],
                "sonnet": ["claude-sonnet-5-6", "claude-sonnet-5-5"],
            },
            "gpt": {"sol": "gpt-6.2-sol"},
        },
        "data_sets": {"models-dev": {"type": "models-dev", "file_path": "models-dev-api"}},
        "default_providers": {
            "iv-cc": {
                "provider": "iv",
                "type": "anthropic-messages",
                "models_cache": "iv-cc-models-api",
                "extra_models": ["claude-opus-5-6", "claude-sonnet-5-5"],
            },
            "iv-codex": {
                "provider": "iv",
                "models_cache": "iv-codex-models-api",
            },
        },
        "providers": {
            "iv": {
                "base_url": "https://offline.invalid",
                "data_set": "models-dev",
            },
        },
        "tools": {
            "pi": {},
            "omp": {},
            "pen": {"supported_provider_types": ["openai-completions", "anthropic-messages"]},
            "codex": {"model": "iv-cc/claude-opus-5-6", "reasoning_effort": "high"},
        },
    }
    for tool, path, as_yaml in (
        ("pi", "home/dot_pi/private_agent/models.json.tmpl", False),
        ("omp", "home/dot_omp/private_agent/models.yml.tmpl", True),
        ("pen", "home/dot_pencil/models.json.tmpl", False),
    ):
        cfg = json.loads(render(path, llm_cfg, home, yaml=as_yaml))
        cc_rows = cfg["providers"]["iv-cc"]["models"]
        # Duplicate extra_models entry (claude-sonnet-5-5) must appear only once.
        assert len(cc_rows) == 3, (tool, [m["id"] for m in cc_rows])
        cc = {m["id"]: m for m in cc_rows}
        codex_row = cfg["providers"]["iv-codex"]["models"][0]
        opus56 = cc["claude-opus-5-6"]
        sonnet55 = cc["claude-sonnet-5-5"]
        opus46 = cc["claude-opus-4-6"]
        assert opus56["name"] == "Claude Opus 5.6" and opus56["contextWindow"] == 1000000
        if tool == "omp":
            assert opus56["thinking"]["mode"] == "anthropic-adaptive", opus56
            assert sonnet55["thinking"]["mode"] == "anthropic-adaptive", sonnet55
            assert opus46["thinking"]["mode"] == "effort", opus46
            assert codex_row["thinking"]["mode"] == "effort", codex_row
        else:
            assert opus56.get("compat", {}).get("forceAdaptiveThinking") is True, (tool, opus56)
            assert sonnet55.get("compat", {}).get("forceAdaptiveThinking") is True, (tool, sonnet55)
            assert "forceAdaptiveThinking" not in opus46.get("compat", {}), (tool, opus46)
            assert "forceAdaptiveThinking" not in codex_row.get("compat", {}), (tool, codex_row)

    # Explicit per-model override can still disable or alter adaptive thinking.
    overridden = copy.deepcopy(llm_cfg)
    overridden["tools"]["pi"]["providers"] = {"iv-cc": {"model_overrides": {
        "claude-opus-5-6": {"compat": {"forceAdaptiveThinking": False}},
    }}}
    overridden["tools"]["omp"]["providers"] = {"iv-cc": {"model_overrides": {
        "claude-opus-5-6": {"thinking": {"mode": "effort"}},
    }}}
    pi_ov = json.loads(render("home/dot_pi/private_agent/models.json.tmpl", overridden, home))
    omp_ov = json.loads(render("home/dot_omp/private_agent/models.yml.tmpl", overridden, home, yaml=True))
    pi_56 = next(m for m in pi_ov["providers"]["iv-cc"]["models"] if m["id"] == "claude-opus-5-6")
    omp_56 = next(m for m in omp_ov["providers"]["iv-cc"]["models"] if m["id"] == "claude-opus-5-6")
    assert pi_56["compat"]["forceAdaptiveThinking"] is False, pi_56
    assert omp_56["thinking"]["mode"] == "effort", omp_56

    # codex-model-catalog also picks up extra_models enriched from models-dev.
    codex_cat = json.loads(render(
        "home/.chezmoitemplates/llm/codex-model-catalog", llm_cfg, home,
        extra={"catalogProvider": "iv-cc"},
    ))
    by_slug = {m["slug"]: m for m in codex_cat["models"]}
    assert "claude-opus-5-6" in by_slug, by_slug
    assert by_slug["claude-opus-5-6"]["display_name"] == "Claude Opus 5.6", by_slug["claude-opus-5-6"]
    assert by_slug["claude-opus-5-6"]["context_window"] == 1000000, by_slug["claude-opus-5-6"]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        model_cache, rows, discovered = prepare_discovery(home)
        check_pi_omp(home, discovered)
        check_pen(home, discovered)
        compaction_llm = check_compaction(home, discovered)
        check_codex(home, compaction_llm, model_cache, rows)
        check_name_index(home, model_cache, rows)
        llm = copy.deepcopy(base)
        check_aider(home, llm)
        check_goose(home, llm)
        check_claude(home, llm)
        check_grok(home)
        check_agy_api(home)
        check_craft(home)
        check_pinky(home)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        check_model_cache(home)
        check_gptel(home)
        check_extra_and_adaptive(home)

main()
print("ok native providers: Aider routing, Goose sync/retry/cleanup, CC deterministic selection, Grok provider pool, Craft endpoints, GPTel declared backends, model cache refresh")
